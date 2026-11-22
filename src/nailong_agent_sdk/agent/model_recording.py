# Copyright (c) 2026 David Michael Indraputra

"""Record each model turn so a run can be served back from its own record.

Every turn leaves an envelope in the ledger: digests of the request and the response, the model
binding, the usage the provider reported and the hash of the envelope before it. The bodies are
stored by content under the run root, so the ledger stays small and a body can be removed by
retention without breaking the chain of digests. A request body is the context the model was
given (task, prompt, observations, projection, binding), not the bytes a provider adapter sent;
nothing here changes what the model sees or returns.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from pydantic import Field, TypeAdapter
from pydantic_core import to_jsonable_python

from ..foundations.atomic_io import replace_atomic, unique_temporary_path
from ..foundations.contracts import AgentTurn, StrictModel
from ..foundations.hashing import canonical_hash, canonical_json
from .model import (
    AgentModel,
    CancellationReportingModel,
    ModelCancellationOutcome,
    ModelContext,
    ModelStreamListener,
    ModelTurnResponse,
    ProviderContinuation,
    ProviderToolResult,
    ProviderToolResultConsumer,
    ProviderUsage,
    RequestDiagnostics,
    RequestDiagnosticsSource,
    StreamingAgentModel,
)

MODEL_TURN_EVENT = "model.turn-recorded"
MODEL_TURN_DIRECTORY = ".agent-model-turns"
MODEL_TURN_SCHEMA_VERSION = "agent-sdk-model-turn-v1"
_SHA256 = r"^[0-9a-f]{64}$"
VOLATILE_KEYS = frozenset(
    {"occurrence_id", "written_at_utc", "created_at", "content_hash", "byte_count", "state_hash"}
)
PROVIDER_OWNED_KEYS = frozenset({"continuation"})
_OCCURRENCE = re.compile(r"occ-[0-9a-f]+")
_TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\dT[0-9:.]+(?:[+-]\d\d:\d\d|Z)?")
_TURN = TypeAdapter(AgentTurn)
_CONTEXT = TypeAdapter(ModelContext)


class ModelTurnEnvelope(StrictModel):
    """What the ledger keeps of one model turn; the bodies are in the store, named by digest."""

    schema_version: str = MODEL_TURN_SCHEMA_VERSION
    run_id: str = Field(min_length=1)
    turn: int = Field(ge=1)
    request_sha256: str = Field(pattern=_SHA256)
    request_stable_sha256: str = Field(pattern=_SHA256)
    response_sha256: str = Field(pattern=_SHA256)
    provider: str | None = None
    model: str | None = None
    binding_sha256: str | None = Field(default=None, pattern=_SHA256)
    usage: dict[str, Any] | None = None
    previous_sha256: str | None = Field(default=None, pattern=_SHA256)
    envelope_sha256: str = Field(pattern=_SHA256)

    @staticmethod
    def seal(**fields: Any) -> ModelTurnEnvelope:
        draft = ModelTurnEnvelope(**fields, envelope_sha256="0" * 64)
        return draft.model_copy(update={"envelope_sha256": draft.recomputed_sha256()})

    def recomputed_sha256(self) -> str:
        body = self.model_dump(mode="json", exclude={"envelope_sha256"})
        return canonical_hash(body)


class ModelTurnStore:
    """Bodies stored by the SHA-256 of their canonical JSON, written once."""

    def __init__(self, root: Path, *, read_only: bool = False) -> None:
        self._directory = root / MODEL_TURN_DIRECTORY
        self._read_only = read_only

    def put(self, body: Any) -> str:
        if self._read_only:
            raise PermissionError("This model-turn store was opened read-only.")
        text = canonical_json(body)
        digest = canonical_hash(body)
        path = self._path(digest)
        if path.is_file():
            return digest
        self._directory.mkdir(parents=True, exist_ok=True)
        temporary = unique_temporary_path(path)
        temporary.write_text(text, encoding="utf-8")
        replace_atomic(temporary, path)
        return digest

    def get(self, digest: str) -> Any:
        path = self._path(digest)
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise ValueError(
                f'No model-turn body "{digest[:12]}" is stored under {path.parent}.'
            ) from error
        if canonical_hash(body) != digest:
            raise ValueError(
                f'Model-turn body "{digest[:12]}" no longer hashes to its name: the stored body '
                "was changed."
            )
        return body

    def has(self, digest: str) -> bool:
        return self._path(digest).is_file()

    def _path(self, digest: str) -> Path:
        return self._directory / f"{digest}.json"


def request_body(context: ModelContext) -> dict[str, Any]:
    """The context a model was given, without the trace parent that differs between runs."""

    body = to_jsonable_python(context)
    body["trace_parent"] = None
    return body


def request_digest(context: ModelContext) -> str:
    return canonical_hash(request_body(context))


def stable_digest(body: Any) -> str:
    """The digest of a request body with what differs on every execution taken out.

    Removed: the keys in ``VOLATILE_KEYS`` (an occurrence id, a write or creation time and the
    hash and size derived from them), occurrence ids and timestamps inside text, and the
    provider's own continuation state, which depends on which adapter served the turn and whose
    meaning is already in the observations. Replay compares this digest and the envelope keeps the
    exact one as the record of what the model was shown.
    """

    if isinstance(body, dict):
        body = {key: value for key, value in body.items() if key not in PROVIDER_OWNED_KEYS}
    return canonical_hash(_without_volatile(body))


def _without_volatile(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _without_volatile(item) for key, item in value.items() if key not in VOLATILE_KEYS
        }
    if isinstance(value, list):
        return [_without_volatile(item) for item in value]
    if isinstance(value, str):
        return _TIMESTAMP.sub("<time>", _OCCURRENCE.sub("occ-*", value))
    return value


def context_from_body(body: dict[str, Any]) -> ModelContext:
    return _CONTEXT.validate_python(body)


def response_body(response: AgentTurn | ModelTurnResponse) -> dict[str, Any]:
    if isinstance(response, ModelTurnResponse):
        return {
            "wrapped": True,
            "turn": to_jsonable_python(response.turn),
            "continuation": to_jsonable_python(response.continuation),
            "usage": to_jsonable_python(response.usage),
        }
    return {"wrapped": False, "turn": to_jsonable_python(response)}


def response_from_body(body: dict[str, Any]) -> AgentTurn | ModelTurnResponse:
    turn = _TURN.validate_python(body["turn"])
    if not body.get("wrapped"):
        return turn
    continuation = body.get("continuation")
    usage = body.get("usage")
    return ModelTurnResponse(
        turn=turn,
        continuation=ProviderContinuation(**continuation) if continuation else None,
        usage=ProviderUsage(**usage) if usage else None,
    )


class RecordingModel:
    """Wraps a model and records every turn it takes; everything else passes through."""

    def __init__(
        self,
        inner: AgentModel,
        store: ModelTurnStore,
        run_id: str,
        emit: Callable[[dict[str, Any]], None],
    ) -> None:
        self._inner = inner
        self._store = store
        self._run_id = run_id
        self._emit = emit
        self._previous: str | None = None
        self.envelopes: list[ModelTurnEnvelope] = []

    async def next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse:
        request = self._store.put(request_body(context))
        response = await self._inner.next_turn(context)
        self._record(context, request, response)
        return response

    def _record(
        self, context: ModelContext, request: str, response: AgentTurn | ModelTurnResponse
    ) -> None:
        binding = context.model_binding
        usage = response.usage if isinstance(response, ModelTurnResponse) else None
        envelope = ModelTurnEnvelope.seal(
            run_id=self._run_id,
            turn=context.iteration,
            request_sha256=request,
            request_stable_sha256=stable_digest(request_body(context)),
            response_sha256=self._store.put(response_body(response)),
            provider=binding.provider if binding else None,
            model=binding.model if binding else None,
            binding_sha256=canonical_hash(to_jsonable_python(binding)) if binding else None,
            usage=to_jsonable_python(usage) if usage is not None else None,
            previous_sha256=self._previous,
        )
        self._previous = envelope.envelope_sha256
        self.envelopes.append(envelope)
        self._emit(envelope.model_dump(mode="json"))


class _Streaming:
    _inner: Any
    _store: ModelTurnStore
    _record: Any

    async def stream_turn(
        self, context: ModelContext, on_delta: ModelStreamListener
    ) -> AgentTurn | ModelTurnResponse:
        request = self._store.put(request_body(context))
        response = await self._inner.stream_turn(context, on_delta)
        self._record(context, request, response)
        return response


class _ToolResults:
    _inner: Any

    async def accept_tool_results(
        self, continuation: ProviderContinuation, results: Sequence[ProviderToolResult]
    ) -> ProviderContinuation:
        return await self._inner.accept_tool_results(continuation, results)


class _Cancellation:
    _inner: Any

    def cancellation_outcome(self, task_id: str) -> ModelCancellationOutcome | None:
        return self._inner.cancellation_outcome(task_id)


class _Diagnostics:
    _inner: Any

    def request_diagnostics(self, task_id: str) -> RequestDiagnostics | None:
        return self._inner.request_diagnostics(task_id)


_CAPABILITIES: tuple[tuple[type, type], ...] = (
    (StreamingAgentModel, _Streaming),
    (ProviderToolResultConsumer, _ToolResults),
    (CancellationReportingModel, _Cancellation),
    (RequestDiagnosticsSource, _Diagnostics),
)


def record_model_turns(
    inner: AgentModel,
    store: ModelTurnStore,
    run_id: str,
    emit: Callable[[dict[str, Any]], None],
) -> RecordingModel:
    """Wrap ``inner`` so it records every turn and still has exactly the optional capabilities
    (streaming, provider tool results, cancellation reports, request diagnostics) it had."""

    mixins = tuple(mixin for protocol, mixin in _CAPABILITIES if isinstance(inner, protocol))
    wrapper = type("RecordingModel", (*mixins, RecordingModel), {})
    return wrapper(inner, store, run_id, emit)
