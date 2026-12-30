# Copyright (c) 2026 David Michael Indraputra

"""Record each model turn so a run can be served back from its own record.

Every turn leaves an envelope in the ledger: digests of the request and the response, the
digest of the reasoning the provider reported for it (when there was any), the model
binding, the usage the provider reported, the digest of the body the adapter sent when it reports
one, and the hash of the envelope before it. The bodies are stored by content under the run root,
so the ledger stays small and a body can be removed by retention without breaking the chain of
digests. A request body is the context the model was given, not the provider's wire format; the
list-valued parts of it are stored one item at a time, so a turn that repeats what the turn before
it showed adds only what is new. Nothing here changes what the model sees or returns.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
import zlib
from collections.abc import Callable, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import Field, TypeAdapter
from pydantic_core import to_jsonable_python

from ..foundations.atomic_io import exclusive_file_lock, replace_atomic, unique_temporary_path
from ..foundations.contracts import AgentTurn, StrictModel
from ..foundations.errors import (
    KNOWN_KEY_PATTERNS,
    AgentSdkError,
    TransientProviderError,
    mask_known_keys,
)
from ..foundations.hashing import canonical_hash, canonical_json
from .model import (
    AgentModel,
    CancellationReportingModel,
    ModelCancellationOutcome,
    ModelContext,
    ModelReasoning,
    ModelTurnResponse,
    ProviderContinuation,
    ProviderToolResult,
    ProviderToolResultConsumer,
    ProviderUsage,
    RequestDiagnostics,
    RequestDiagnosticsSource,
    StreamingAgentModel,
    WireRequestSource,
)
from .wire_log import WireExchange, wire_log

MODEL_TURN_EVENT = "model.turn-recorded"
MODEL_CALL_FAILED_EVENT = "model.call-failed"
MODEL_CALL_FAILED_SCHEMA_VERSION = "agent-sdk-model-call-failed-v1"
MAX_FAILURE_MESSAGE_CHARS = 2_000
REASONING_PRUNED_EVENT = "model.reasoning-pruned"
MODEL_TURN_DIRECTORY = ".agent-model-turns"
MODEL_TURN_SCHEMA_VERSION = "agent-sdk-model-turn-v2"
CHUNK_KEY = "__chunks__"
CHUNKED_KEYS = ("observations", "episodes", "compacted_episodes", "semantic_summaries")
BLOB_MIN_CHARS = 200
COMPRESS_MIN_BYTES = 1024
MAX_STORED_BODY_BYTES = 64 * 2**20
PIN_DIRECTORY = ".pins"
STORE_LOCK = ".lock"
COMPRESSED_SUFFIX = ".json.z"
_SHA256 = r"^[0-9a-f]{64}$"
_TURN = TypeAdapter(AgentTurn)
_CONTEXT = TypeAdapter(ModelContext)


class TextMask(StrictModel):
    """Replace what a pattern matches inside any text of a request with a fixed replacement."""

    name: str = Field(min_length=1)
    pattern: str = Field(min_length=1)
    replacement: str


class StabilityRules(StrictModel):
    """What replay ignores when it asks whether two requests are the same.

    ``volatile_keys`` are dropped wherever they occur; ``provider_owned_keys`` are dropped at the
    top of a request; ``masks`` rewrite text. The rules in force when a run was recorded are
    named by digest in every envelope, and replay refuses to compare under different rules.
    """

    volatile_keys: list[str] = Field(
        default_factory=lambda: [
            "occurrence_id",
            "written_at_utc",
            "created_at",
            "content_hash",
            "byte_count",
            "state_hash",
        ]
    )
    provider_owned_keys: list[str] = Field(default_factory=lambda: ["continuation"])
    masks: list[TextMask] = Field(
        default_factory=lambda: [
            TextMask(name="occurrence-id", pattern=r"occ-[0-9a-f]+", replacement="occ-*"),
            TextMask(
                name="timestamp",
                pattern=r"\d{4}-\d\d-\d\dT[0-9:.]+(?:[+-]\d\d:\d\d|Z)?",
                replacement="<time>",
            ),
        ]
    )

    @property
    def digest(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))

    def normalise(self, body: Any) -> Any:
        if isinstance(body, dict):
            body = {k: v for k, v in body.items() if k not in set(self.provider_owned_keys)}
        return self._walk(body, set(self.volatile_keys), _compiled(self.masks))

    def stable_digest(self, body: Any) -> str:
        return canonical_hash(self.normalise(body))

    def _walk(
        self, value: Any, keys: set[str], masks: tuple[tuple[re.Pattern[str], str], ...]
    ) -> Any:
        if isinstance(value, dict):
            return {k: self._walk(v, keys, masks) for k, v in value.items() if k not in keys}
        if isinstance(value, list):
            return [self._walk(item, keys, masks) for item in value]
        if isinstance(value, str):
            for pattern, replacement in masks:
                value = pattern.sub(replacement, value)
        return value


@lru_cache(maxsize=64)
def _compile(pattern: str, replacement: str) -> tuple[re.Pattern[str], str]:
    return re.compile(pattern), replacement


def _compiled(masks: Sequence[TextMask]) -> tuple[tuple[re.Pattern[str], str], ...]:
    return tuple(_compile(mask.pattern, mask.replacement) for mask in masks)


class RedactionRules(StrictModel):
    """Patterns removed from every text of a request and response before it is hashed or stored.

    A redacted record cannot reproduce a run that needed the removed text, and the model that is
    measured against it is shown the redacted text; the digest of the rules is in each envelope.
    """

    patterns: list[str] = Field(default_factory=list)
    replacement: str = "[redacted]"

    @property
    def digest(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))

    def apply(self, body: Any) -> Any:
        if not self.patterns:
            return body
        compiled = [_compile(pattern, self.replacement) for pattern in self.patterns]
        return _redact(body, compiled)


def _redact(value: Any, compiled: list[tuple[re.Pattern[str], str]]) -> Any:
    if isinstance(value, dict):
        return {key: _redact(item, compiled) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item, compiled) for item in value]
    if isinstance(value, str):
        for pattern, replacement in compiled:
            value = pattern.sub(replacement, value)
    return value


DEFAULT_STABILITY = StabilityRules()
NO_REDACTION = RedactionRules()


def redaction_digest(rules: RedactionRules, *, known_keys: bool = False) -> str | None:
    """What an envelope names the redaction of its turn by: None when nothing was taken out by
    rule and no known credential was found in the turn's text."""

    if known_keys:
        return canonical_hash(
            {"rules": rules.model_dump(mode="json"), "known_keys": list(KNOWN_KEY_PATTERNS)}
        )
    return rules.digest if rules.patterns else None


def redacted_like(envelope: ModelTurnEnvelope, rules: RedactionRules, body: Any) -> Any:
    """``body`` redacted the way the turn of ``envelope`` was when it was recorded."""

    body = rules.apply(body)
    masked = envelope.redaction_sha256 == redaction_digest(rules, known_keys=True)
    return mask_known_keys(body) if masked else body


class ModelTurnEnvelope(StrictModel):
    """What the ledger keeps of one model turn; the bodies are in the store, named by digest."""

    schema_version: str = MODEL_TURN_SCHEMA_VERSION
    run_id: str = Field(min_length=1)
    turn: int = Field(ge=1)
    request_sha256: str = Field(pattern=_SHA256)
    request_manifest_sha256: str = Field(pattern=_SHA256)
    request_stable_sha256: str = Field(pattern=_SHA256)
    stability_rules_sha256: str = Field(pattern=_SHA256)
    redaction_sha256: str | None = Field(default=None, pattern=_SHA256)
    response_sha256: str = Field(pattern=_SHA256)
    reasoning_sha256: str | None = Field(default=None, pattern=_SHA256)
    reasoning_kind: Literal["reported", "opaque"] | None = None
    reasoning_chars: int | None = Field(default=None, ge=0)
    wire_sha256: str | None = Field(default=None, pattern=_SHA256)
    wire_exchanges: list[WireExchange] | None = None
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
        left_out = {"envelope_sha256"}
        if self.reasoning_sha256 is None:
            left_out |= {"reasoning_sha256", "reasoning_kind", "reasoning_chars"}
        if self.wire_exchanges is None:
            left_out.add("wire_exchanges")
        return canonical_hash(self.model_dump(mode="json", exclude=left_out))


class ModelCallFailure(StrictModel):
    """What the ledger keeps of a model call that returned no turn: the request it was given (by
    digest, the body is in the store), who it went to, how long it took and how it ended."""

    schema_version: str = MODEL_CALL_FAILED_SCHEMA_VERSION
    run_id: str = Field(min_length=1)
    turn: int = Field(ge=1)
    request_sha256: str = Field(pattern=_SHA256)
    request_manifest_sha256: str = Field(pattern=_SHA256)
    provider: str | None = None
    model: str | None = None
    binding_sha256: str | None = Field(default=None, pattern=_SHA256)
    wire_sha256: str | None = Field(default=None, pattern=_SHA256)
    wire_exchanges: list[WireExchange] | None = None
    error_type: str = Field(min_length=1)
    error_code: str | None = None
    message: str
    retryable: bool = False
    retry_after_seconds: float | None = Field(default=None, ge=0)
    details: dict[str, Any] | None = None
    elapsed_seconds: float = Field(ge=0)
    usage: dict[str, Any] | None = None


class ReasoningPruned(StrictModel):
    """What the ledger keeps of a reasoning body that retention removed.

    It names the digest, kind and length of what was removed and keeps a bounded excerpt, so a
    record that is missing the body can be told from one that was tampered with: the envelope's
    digest must be the one named here.
    """

    run_id: str = Field(min_length=1)
    turn: int = Field(ge=1)
    reasoning_sha256: str = Field(pattern=_SHA256)
    reasoning_kind: Literal["reported", "opaque"]
    reasoning_chars: int = Field(ge=0)
    excerpt: str | None = None
    bytes_freed: int = Field(ge=0)
    policy_sha256: str = Field(pattern=_SHA256)


class ModelTurnStore:
    """Bodies stored by the SHA-256 of their canonical JSON, written once.

    A body put with ``compress`` and at least ``COMPRESS_MIN_BYTES`` long is stored deflated when
    that is smaller, under the same name with the suffix ``.json.z``. The name is still the hash
    of the canonical JSON, so a read checks the same digest whichever form the body was kept in.
    A deflated body is read at most ``MAX_STORED_BODY_BYTES`` long, so a small damaged file cannot
    be made to expand without limit before its digest is checked.
    """

    def __init__(self, root: Path, *, read_only: bool = False) -> None:
        self._directory = root / MODEL_TURN_DIRECTORY
        self._read_only = read_only
        self._pin_file = self._directory / PIN_DIRECTORY / f"{uuid.uuid4().hex}.pins"

    def put(self, body: Any, *, compress: bool = False) -> str:
        if self._read_only:
            raise PermissionError("This model-turn store was opened read-only.")
        with self._locked():
            return self._put(body, compress)

    def _locked(self) -> Any:
        self._directory.mkdir(parents=True, exist_ok=True)
        return exclusive_file_lock(
            self._directory / STORE_LOCK, timeout_code="MODEL_TURN_STORE_LOCK_TIMEOUT"
        )

    def _put(self, body: Any, compress: bool) -> str:
        digest = canonical_hash(body)
        self._pin_file.parent.mkdir(exist_ok=True)
        with self._pin_file.open("a", encoding="ascii") as stream:
            stream.write(f"{digest}\n")
        if self.has(digest):
            return digest
        data = canonical_json(body).encode("utf-8")
        if compress and len(data) >= COMPRESS_MIN_BYTES:
            packed = zlib.compress(data, 6)
            if len(packed) < len(data):
                self._write(self._packed_path(digest), packed)
                return digest
        self._write(self._path(digest), data)
        return digest

    def get(self, digest: str) -> Any:
        path = self._path(digest)
        try:
            if path.is_file():
                body = json.loads(path.read_text(encoding="utf-8"))
            else:
                body = json.loads(self._inflate(digest))
        except FileNotFoundError as error:
            raise ValueError(
                f'No model-turn body "{digest[:12]}" is stored under {path.parent}.'
            ) from error
        except (zlib.error, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(
                f'Model-turn body "{digest[:12]}" no longer hashes to its name: the stored body '
                f"cannot be read ({type(error).__name__})."
            ) from error
        if canonical_hash(body) != digest:
            raise ValueError(
                f'Model-turn body "{digest[:12]}" no longer hashes to its name: the stored body '
                "was changed."
            )
        return body

    def _inflate(self, digest: str) -> bytes:
        stream = zlib.decompressobj()
        data = stream.decompress(self._packed_path(digest).read_bytes(), MAX_STORED_BODY_BYTES)
        if stream.unconsumed_tail:
            raise ValueError(
                f'Model-turn body "{digest[:12]}" no longer hashes to its name: the stored body '
                f"expands past the {MAX_STORED_BODY_BYTES}-byte limit and cannot be read."
            )
        if not stream.eof:
            raise zlib.error("the deflated stream ends before its last block")
        return data

    def has(self, digest: str) -> bool:
        return self._path(digest).is_file() or self._packed_path(digest).is_file()

    def size(self, digest: str) -> int:
        path = self._path(digest)
        return (path if path.is_file() else self._packed_path(digest)).stat().st_size

    def remove(self, digest: str) -> int:
        """Delete a body in either form; returns the bytes freed (0 when none was stored)."""

        if self._read_only:
            raise PermissionError("This model-turn store was opened read-only.")
        freed = 0
        for path in (self._path(digest), self._packed_path(digest)):
            if path.is_file():
                freed += path.stat().st_size
                path.unlink()
        return freed

    def release_pins(self) -> None:
        if not self._pin_file.is_file():
            return
        with self._locked():
            self._pin_file.unlink(missing_ok=True)

    def sweep(
        self,
        candidates: set[str],
        referenced: Callable[[], set[str]],
        stale_after_seconds: float,
    ) -> tuple[int, int]:
        with self._locked():
            keep = referenced() | self._pinned(stale_after_seconds)
            removed = freed = 0
            for digest in candidates - keep:
                size = self.remove(digest)
                removed += bool(size)
                freed += size
            return removed, freed

    def _pinned(self, stale_after_seconds: float) -> set[str]:
        found: set[str] = set()
        for path in (self._directory / PIN_DIRECTORY).glob("*.pins"):
            if time.time() - path.stat().st_mtime > stale_after_seconds:
                path.unlink(missing_ok=True)
                continue
            found.update(path.read_text(encoding="ascii").split())
        return found

    def _write(self, path: Path, data: bytes) -> None:
        temporary = unique_temporary_path(path)
        temporary.write_bytes(data)
        replace_atomic(temporary, path)

    def put_request(self, body: dict[str, Any]) -> tuple[str, str]:
        """Store a request in parts; returns its digest and the digest of its manifest.

        The list-valued keys in ``CHUNKED_KEYS`` are stored one item at a time and any other
        value of at least ``BLOB_MIN_CHARS`` characters as one part, so what a turn repeats from
        the turn before it is stored once. The manifest names the parts.
        """

        if self._read_only:
            raise PermissionError("This model-turn store was opened read-only.")
        with self._locked():
            return self._put_parts(body)

    def _put_parts(self, body: dict[str, Any]) -> tuple[str, str]:
        manifest: dict[str, Any] = {}
        chunks: dict[str, Any] = {}
        for key, value in body.items():
            if key in CHUNKED_KEYS and isinstance(value, list):
                chunks[key] = [self._put(item, False) for item in value]
                manifest[key] = None
            elif len(canonical_json(value)) >= BLOB_MIN_CHARS:
                chunks[key] = self._put(value, False)
                manifest[key] = None
            else:
                manifest[key] = value
        manifest[CHUNK_KEY] = chunks
        return canonical_hash(body), self._put(manifest, False)

    def get_request(self, manifest_sha256: str) -> dict[str, Any]:
        manifest = self.get(manifest_sha256)
        body = dict(manifest)
        for key, parts in (body.pop(CHUNK_KEY, None) or {}).items():
            body[key] = (
                [self.get(digest) for digest in parts]
                if isinstance(parts, list)
                else self.get(parts)
            )
        return body

    def request_digests(self, manifest_sha256: str) -> list[str]:
        """The manifest and every item it names, each once."""

        manifest = self.get(manifest_sha256)
        names = [manifest_sha256]
        for parts in (manifest.get(CHUNK_KEY) or {}).values():
            names.extend(parts if isinstance(parts, list) else [parts])
        return list(dict.fromkeys(names))

    def _path(self, digest: str) -> Path:
        return self._directory / f"{digest}.json"

    def _packed_path(self, digest: str) -> Path:
        return self._directory / f"{digest}{COMPRESSED_SUFFIX}"


def request_body(context: ModelContext) -> dict[str, Any]:
    """The context a model was given, without the trace parent that differs between runs."""

    body = to_jsonable_python(context)
    body["trace_parent"] = None
    return body


def request_digest(context: ModelContext) -> str:
    return canonical_hash(request_body(context))


def stable_digest(body: Any, rules: StabilityRules = DEFAULT_STABILITY) -> str:
    return rules.stable_digest(body)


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


def reasoning_body(reasoning: ModelReasoning) -> dict[str, Any]:
    """The reasoning of one turn as stored: its text, whether the provider reported it or
    withheld it, the provider field it came from and what the provider counted."""

    return {
        "kind": reasoning.kind,
        "provider_field": reasoning.provider_field,
        "withheld": reasoning.withheld,
        "tokens": reasoning.tokens,
        "text": reasoning.text,
    }


def reasoning_from_body(body: dict[str, Any]) -> ModelReasoning:
    return ModelReasoning(
        text=body.get("text", ""),
        kind=body.get("kind", "reported"),
        provider_field=body.get("provider_field", ""),
        withheld=body.get("withheld", 0),
        tokens=body.get("tokens"),
    )


class RecordingModel:
    """Wraps a model and records every turn it takes; everything else passes through.

    ``overhead_seconds`` holds, per turn, the time spent recording rather than waiting for the
    model.
    """

    def __init__(
        self,
        inner: AgentModel,
        store: ModelTurnStore,
        run_id: str,
        emit: Callable[[dict[str, Any]], None],
        *,
        stability: StabilityRules = DEFAULT_STABILITY,
        redaction: RedactionRules = NO_REDACTION,
        record_reasoning: bool = True,
        emit_failure: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._inner = inner
        self._record_reasoning = record_reasoning
        self._emit_failure = emit_failure
        self._store = store
        self._run_id = run_id
        self._emit = emit
        self._stability = stability
        self._redaction = redaction
        self._masked = False
        self._previous: str | None = None
        self.envelopes: list[ModelTurnEnvelope] = []
        self.overhead_seconds: list[float] = []

    async def next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse:
        pending = self._begin(context)
        return await self._guarded(context, pending, self._inner.next_turn(context))

    async def _guarded(
        self,
        context: ModelContext,
        pending: tuple[dict[str, Any], str, str, float],
        call: Any,
    ) -> AgentTurn | ModelTurnResponse:
        started = time.perf_counter()
        with wire_log(self._run_id) as sent:
            try:
                response = cast(AgentTurn | ModelTurnResponse, await call)
            except (Exception, asyncio.CancelledError) as error:
                elapsed = time.perf_counter() - started
                self._failed(context, pending, error, elapsed, sent.exchanges)
                raise
        self._finish(context, pending, response, sent.exchanges)
        return response

    def _failed(
        self,
        context: ModelContext,
        pending: tuple[dict[str, Any], str, str, float],
        error: BaseException,
        elapsed: float,
        exchanges: list[WireExchange],
    ) -> None:
        if self._emit_failure is None:
            return
        _body, logical, manifest, _spent = pending
        binding = context.model_binding
        code = getattr(error, "code", None)
        message = (
            "the call was cancelled before the provider answered"
            if isinstance(error, asyncio.CancelledError)
            else str(error) or type(error).__name__
        )
        details = getattr(error, "details", None)
        redacted = mask_known_keys(
            self._redaction.apply(
                {
                    "message": message[:MAX_FAILURE_MESSAGE_CHARS],
                    "details": to_jsonable_python(details, fallback=str) if details else None,
                }
            )
        )
        retry_after = getattr(error, "retry_after_seconds", None)
        wire = (
            self._inner.wire_request_sha256(context.task.id)
            if isinstance(self._inner, WireRequestSource)
            else None
        )
        try:
            record = ModelCallFailure(
                run_id=self._run_id,
                turn=context.iteration,
                request_sha256=logical,
                request_manifest_sha256=manifest,
                provider=binding.provider if binding else None,
                model=binding.model if binding else None,
                binding_sha256=canonical_hash(to_jsonable_python(binding)) if binding else None,
                wire_sha256=wire,
                wire_exchanges=exchanges or None,
                error_type=type(error).__name__,
                error_code=code if isinstance(code, str) else None,
                message=redacted["message"],
                retryable=isinstance(error, TransientProviderError),
                retry_after_seconds=retry_after if isinstance(retry_after, int | float) else None,
                details=redacted["details"],
                elapsed_seconds=elapsed,
                usage=(
                    to_jsonable_python(error.usage)
                    if isinstance(error, AgentSdkError) and error.usage is not None
                    else None
                ),
            )
            self._emit_failure(record.model_dump(mode="json"))
        except Exception as recording_error:
            error.add_note(
                f"The failed call could not be recorded: {type(recording_error).__name__}: "
                f"{recording_error}"
            )

    def _begin(self, context: ModelContext) -> tuple[dict[str, Any], str, str, float]:
        started = time.perf_counter()
        body, self._masked = self._cleaned(request_body(context))
        logical, manifest = self._store.put_request(body)
        return body, logical, manifest, time.perf_counter() - started

    def _cleaned(self, body: Any) -> tuple[Any, bool]:
        """A body as it is stored, and whether a known credential was masked in it."""

        redacted = self._redaction.apply(body)
        masked = mask_known_keys(redacted)
        return masked, bool(masked != redacted)

    def _finish(
        self,
        context: ModelContext,
        pending: tuple[dict[str, Any], str, str, float],
        response: AgentTurn | ModelTurnResponse,
        exchanges: list[WireExchange],
    ) -> None:
        started = time.perf_counter()
        body, logical, manifest, spent = pending
        binding = context.model_binding
        usage = response.usage if isinstance(response, ModelTurnResponse) else None
        reasoning, masked = (
            self._cleaned(reasoning_body(response.reasoning))
            if self._record_reasoning
            and isinstance(response, ModelTurnResponse)
            and response.reasoning is not None
            else (None, False)
        )
        answer, answer_masked = self._cleaned(response_body(response))
        wire = (
            self._inner.wire_request_sha256(context.task.id)
            if isinstance(self._inner, WireRequestSource)
            else None
        )
        envelope = ModelTurnEnvelope.seal(
            run_id=self._run_id,
            turn=context.iteration,
            request_sha256=logical,
            request_manifest_sha256=manifest,
            request_stable_sha256=self._stability.stable_digest(body),
            stability_rules_sha256=self._stability.digest,
            redaction_sha256=redaction_digest(
                self._redaction, known_keys=self._masked or masked or answer_masked
            ),
            response_sha256=self._store.put(answer),
            reasoning_sha256=None
            if reasoning is None
            else self._store.put(reasoning, compress=True),
            reasoning_kind=None if reasoning is None else reasoning["kind"],
            reasoning_chars=None if reasoning is None else len(reasoning["text"]),
            wire_sha256=wire,
            wire_exchanges=exchanges or None,
            provider=binding.provider if binding else None,
            model=binding.model if binding else None,
            binding_sha256=canonical_hash(to_jsonable_python(binding)) if binding else None,
            usage=to_jsonable_python(usage) if usage is not None else None,
            previous_sha256=self._previous,
        )
        self._previous = envelope.envelope_sha256
        self.envelopes.append(envelope)
        self._emit(envelope.model_dump(mode="json"))
        self.overhead_seconds.append(spent + time.perf_counter() - started)


class _Streaming:
    _inner: Any
    _begin: Any
    _guarded: Any

    async def stream_turn(self, context: ModelContext, on_delta: Any) -> Any:
        pending = self._begin(context)
        return await self._guarded(context, pending, self._inner.stream_turn(context, on_delta))


class _ToolResults:
    _inner: Any

    async def accept_tool_results(
        self, continuation: ProviderContinuation, results: Sequence[ProviderToolResult]
    ) -> ProviderContinuation:
        return cast(
            ProviderContinuation, await self._inner.accept_tool_results(continuation, results)
        )


class _Cancellation:
    _inner: Any

    def cancellation_outcome(self, task_id: str) -> ModelCancellationOutcome | None:
        return cast(ModelCancellationOutcome | None, self._inner.cancellation_outcome(task_id))


class _Diagnostics:
    _inner: Any

    def request_diagnostics(self, task_id: str) -> RequestDiagnostics | None:
        return cast(RequestDiagnostics | None, self._inner.request_diagnostics(task_id))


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
    *,
    stability: StabilityRules = DEFAULT_STABILITY,
    redaction: RedactionRules = NO_REDACTION,
    record_reasoning: bool = True,
    emit_failure: Callable[[dict[str, Any]], None] | None = None,
) -> RecordingModel:
    """Wrap ``inner`` so it records every turn and still has exactly the optional capabilities
    (streaming, provider tool results, cancellation reports, request diagnostics) it had.
    With ``record_reasoning`` the reasoning a provider reports for a turn is stored with it."""

    mixins = tuple(mixin for protocol, mixin in _CAPABILITIES if isinstance(inner, protocol))
    wrapper = type("RecordingModel", (*mixins, RecordingModel), {})
    return cast(
        RecordingModel,
        wrapper(
            inner,
            store,
            run_id,
            emit,
            stability=stability,
            redaction=redaction,
            record_reasoning=record_reasoning,
            emit_failure=emit_failure,
        ),
    )
