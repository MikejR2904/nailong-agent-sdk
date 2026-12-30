# Copyright (c) 2026 David Michael Indraputra

"""Check that a run's recorded model turns are intact and agree with the tool-result journal.

The ledger holds one envelope per turn, chained by hash; the bodies are stored by content, a
request item by item. This check reads the chain, recomputes each envelope's hash, loads each
body and confirms it hashes to its name, reassembles each request and confirms it hashes to the
digest the envelope carries, and confirms that every tool result a recorded request shows the
model is the one the journal holds, by hash, size, call id and tool name. It also reports what the
record costs to keep. Reading only: a pass means the record is consistent with itself and the
journal, not that a provider received those requests or sent those responses.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field

from ..agent.model_recording import (
    ModelCallFailure,
    ModelTurnEnvelope,
    ModelTurnStore,
    ReasoningPruned,
)
from ..agent.model_replay import recorded_envelopes, recorded_failures, recorded_prunes
from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash, canonical_json
from ..memory.context_projection import FileToolResultJournal, ToolResultChanged
from ..observability.telemetry_store import TelemetryStore

MODEL_RECORD_SCHEMA_VERSION = "agent-sdk-model-record-v2"
MAX_PROBLEMS = 200


class ModelRecordProblemKind(StrEnum):
    LEDGER_CHAIN_BROKEN = "ledger-chain-broken"
    CHAIN_BROKEN = "chain-broken"
    ENVELOPE_ALTERED = "envelope-altered"
    BODY_MISSING = "body-missing"
    BODY_ALTERED = "body-altered"
    REQUEST_MISMATCH = "request-mismatch"
    TURN_OUT_OF_ORDER = "turn-out-of-order"
    FAILED_CALL_REQUEST_MISSING = "failed-call-request-missing"
    FAILED_CALL_REQUEST_MISMATCH = "failed-call-request-mismatch"
    RESULT_NOT_IN_JOURNAL = "result-not-in-journal"
    RESULT_ALTERED = "result-altered"
    RESULT_MISMATCH = "result-mismatch"
    REASONING_MISMATCH = "reasoning-mismatch"
    PRUNE_MISMATCH = "prune-mismatch"


class ModelRecordProblem(StrictModel):
    kind: ModelRecordProblemKind
    detail: str
    position: int = Field(ge=1)
    turn: int | None = None


class ModelRecordFootprint(StrictModel):
    """What keeping the record costs: bytes in the ledger and in the store, against the size of
    every request and response written out whole."""

    ledger_bytes: int = Field(ge=0)
    stored_bytes: int = Field(ge=0)
    logical_bytes: int = Field(ge=0)
    saved_fraction: float
    turns_with_wire_digest: int = Field(ge=0)


class ModelRecordReport(StrictModel):
    schema_version: str = MODEL_RECORD_SCHEMA_VERSION
    run_id: str
    ok: bool
    turns: int = Field(ge=0)
    failed_calls: int = Field(default=0, ge=0)
    results_checked: int = Field(ge=0)
    reasoning_turns: int = Field(default=0, ge=0)
    reasoning_opaque_turns: int = Field(default=0, ge=0)
    reasoning_pruned_turns: int = Field(default=0, ge=0)
    footprint: ModelRecordFootprint | None = None
    problems: list[ModelRecordProblem] = Field(default_factory=list)
    problems_omitted: int = Field(default=0, ge=0)
    not_examined: list[str] = Field(default_factory=list)
    summary: str


def verify_model_record(run_root: Path, run_id: str) -> ModelRecordReport:
    """Check a run's recorded turns, reading only; no recorded turn is a failure, not a pass."""

    envelopes = recorded_envelopes(run_root, run_id)
    failures = recorded_failures(run_root, run_id)
    store = ModelTurnStore(run_root, read_only=True)
    journal = (
        FileToolResultJournal(run_root, read_only=True)
        if (run_root / ".agent-tool-results").is_dir()
        else None
    )
    problems: list[ModelRecordProblem] = _ledger_problems(
        run_root, run_id, bool(envelopes) or bool(failures)
    )
    for position, failure in enumerate(failures, start=1):
        _failed_call_problems(store, failure, position, problems)
    checked = 0
    previous: str | None = None
    last_turn = 0
    stored: set[str] = set()
    prunes = recorded_prunes(run_root, run_id)
    pruned_turns: list[int] = []
    logical = ledger = 0
    for position, envelope in enumerate(envelopes, start=1):
        ledger += len(canonical_json(envelope.model_dump(mode="json")))
        if envelope.previous_sha256 is None and envelope.turn == 1:
            previous, last_turn = None, 0
        problems.extend(_envelope_problems(envelope, position, previous, last_turn))
        previous, last_turn = envelope.envelope_sha256, max(last_turn, envelope.turn)
        request = _request(store, envelope, position, problems, stored)
        response = _response(store, envelope, position, problems, stored)
        reasoning = _reasoning(store, envelope, position, problems, stored, prunes, pruned_turns)
        logical += (
            len(canonical_json(request or {}))
            + len(canonical_json(response or {}))
            + len(canonical_json(reasoning or {}))
        )
        if request is not None and journal is not None:
            checked += _results(
                request,
                journal,
                position,
                envelope.turn,
                problems,
                names=envelope.redaction_sha256 is None,
            )
    stored_bytes = sum(store.size(digest) for digest in stored if store.has(digest))
    shown = problems[:MAX_PROBLEMS]
    return ModelRecordReport(
        run_id=run_id,
        ok=bool(envelopes or failures) and not problems,
        turns=len(envelopes),
        failed_calls=len(failures),
        results_checked=checked,
        reasoning_turns=sum(item.reasoning_sha256 is not None for item in envelopes),
        reasoning_opaque_turns=sum(item.reasoning_kind == "opaque" for item in envelopes),
        reasoning_pruned_turns=len(pruned_turns),
        footprint=ModelRecordFootprint(
            ledger_bytes=ledger,
            stored_bytes=stored_bytes,
            logical_bytes=logical,
            saved_fraction=(1 - stored_bytes / logical) if logical else 0.0,
            turns_with_wire_digest=sum(item.wire_sha256 is not None for item in envelopes),
        )
        if envelopes
        else None,
        problems=shown,
        problems_omitted=len(problems) - len(shown),
        not_examined=[
            "Whether the model's response was the provider's: the ledger is hash-chained and can "
            "be checkpointed, but nothing the provider signed is recorded.",
            "Call ids and tool names of a redacted record: redaction may have rewritten them, so "
            "only the hash and size of each result are compared.",
            "Whether a recorded reasoning is the computation behind the answer: it is what the "
            "provider reported, a turn with none is one the provider reported none for or one "
            "recorded without it, and an opaque one says only that reasoning happened.",
            "Whether a request was the body the adapter sent: that is checked only against "
            "wire_sha256, which an adapter has to report, and only by an adapter that does.",
        ],
        summary=_summary(run_id, envelopes, problems, checked, len(pruned_turns), len(failures)),
    )


def _ledger_problems(run_root: Path, run_id: str, recorded: bool) -> list[ModelRecordProblem]:
    if not recorded:
        return []
    database = run_root.resolve() / ".agent-telemetry" / "telemetry.sqlite3"
    if not database.is_file():
        return []
    telemetry = TelemetryStore(run_root.resolve(), read_only=True)
    try:
        broken = telemetry.chain_break(run_id)
    finally:
        telemetry.close()
    if broken is None:
        return []
    return [
        ModelRecordProblem(
            kind=ModelRecordProblemKind.LEDGER_CHAIN_BROKEN,
            detail=f"The telemetry ledger that holds these envelopes is not intact "
            f"({broken.kind}: {broken.message}), so the envelopes cannot be trusted.",
            position=1,
        )
    ]


def _envelope_problems(
    envelope: ModelTurnEnvelope, position: int, previous: str | None, last_turn: int
) -> list[ModelRecordProblem]:
    found: list[ModelRecordProblem] = []
    if envelope.previous_sha256 != previous:
        found.append(
            _problem(
                ModelRecordProblemKind.CHAIN_BROKEN,
                position,
                envelope.turn,
                _chain(previous, envelope.previous_sha256),
            )
        )
    if envelope.recomputed_sha256() != envelope.envelope_sha256:
        found.append(
            _problem(
                ModelRecordProblemKind.ENVELOPE_ALTERED,
                position,
                envelope.turn,
                "The envelope no longer hashes to the digest it carries.",
            )
        )
    if envelope.turn < last_turn:
        found.append(
            _problem(
                ModelRecordProblemKind.TURN_OUT_OF_ORDER,
                position,
                envelope.turn,
                f"Turn {envelope.turn} follows turn {last_turn}.",
            )
        )
    return found


def _failed_call_problems(
    store: ModelTurnStore,
    failure: ModelCallFailure,
    position: int,
    problems: list[ModelRecordProblem],
) -> None:
    try:
        body = store.get_request(failure.request_manifest_sha256)
    except ValueError as error:
        problems.append(
            _problem(
                ModelRecordProblemKind.FAILED_CALL_REQUEST_MISSING,
                position,
                failure.turn,
                f"The request of the failed call at turn {failure.turn} cannot be read: {error}",
            )
        )
        return
    if canonical_hash(body) != failure.request_sha256:
        problems.append(
            _problem(
                ModelRecordProblemKind.FAILED_CALL_REQUEST_MISMATCH,
                position,
                failure.turn,
                f"The stored request of the failed call at turn {failure.turn} does not hash to "
                "the digest the record carries.",
            )
        )


def _request(
    store: ModelTurnStore,
    envelope: ModelTurnEnvelope,
    position: int,
    problems: list[ModelRecordProblem],
    stored: set[str],
) -> dict[str, Any] | None:
    try:
        names = store.request_digests(envelope.request_manifest_sha256)
        body = store.get_request(envelope.request_manifest_sha256)
    except ValueError as error:
        kind = (
            ModelRecordProblemKind.BODY_MISSING
            if "No model-turn body" in str(error)
            else ModelRecordProblemKind.BODY_ALTERED
        )
        problems.append(_problem(kind, position, envelope.turn, str(error)))
        return None
    stored.update(names)
    if canonical_hash(body) != envelope.request_sha256:
        problems.append(
            _problem(
                ModelRecordProblemKind.REQUEST_MISMATCH,
                position,
                envelope.turn,
                "The stored items reassemble to a request that does not hash to the digest the "
                "envelope carries.",
            )
        )
        return None
    return body


def _response(
    store: ModelTurnStore,
    envelope: ModelTurnEnvelope,
    position: int,
    problems: list[ModelRecordProblem],
    stored: set[str],
) -> dict[str, Any] | None:
    try:
        body = store.get(envelope.response_sha256)
    except ValueError as error:
        kind = (
            ModelRecordProblemKind.BODY_MISSING
            if "No model-turn body" in str(error)
            else ModelRecordProblemKind.BODY_ALTERED
        )
        problems.append(_problem(kind, position, envelope.turn, str(error)))
        return None
    stored.add(envelope.response_sha256)
    return body if isinstance(body, dict) else None


def _reasoning(
    store: ModelTurnStore,
    envelope: ModelTurnEnvelope,
    position: int,
    problems: list[ModelRecordProblem],
    stored: set[str],
    prunes: dict[int, ReasoningPruned],
    pruned_turns: list[int],
) -> dict[str, Any] | None:
    if envelope.reasoning_sha256 is None:
        return None
    try:
        body = store.get(envelope.reasoning_sha256)
    except ValueError as error:
        marker = prunes.get(envelope.turn)
        if "No model-turn body" in str(error) and marker is not None:
            if marker.reasoning_sha256 == envelope.reasoning_sha256:
                pruned_turns.append(envelope.turn)
            else:
                problems.append(
                    _problem(
                        ModelRecordProblemKind.PRUNE_MISMATCH,
                        position,
                        envelope.turn,
                        "The ledger records the removal of reasoning "
                        f"{marker.reasoning_sha256[:12]}, but the envelope names "
                        f"{envelope.reasoning_sha256[:12]}.",
                    )
                )
            return None
        kind = (
            ModelRecordProblemKind.BODY_MISSING
            if "No model-turn body" in str(error)
            else ModelRecordProblemKind.BODY_ALTERED
        )
        problems.append(_problem(kind, position, envelope.turn, f"Reasoning: {error}"))
        return None
    stored.add(envelope.reasoning_sha256)
    if not isinstance(body, dict) or (
        body.get("kind") != envelope.reasoning_kind
        or len(str(body.get("text", ""))) != envelope.reasoning_chars
    ):
        problems.append(
            _problem(
                ModelRecordProblemKind.REASONING_MISMATCH,
                position,
                envelope.turn,
                "The stored reasoning is not of the kind and length the envelope records.",
            )
        )
        return None
    return body


def _results(
    request: dict[str, Any],
    journal: FileToolResultJournal,
    position: int,
    turn: int,
    problems: list[ModelRecordProblem],
    *,
    names: bool = True,
) -> int:
    checked = 0
    for observation in request.get("observations", []):
        if not isinstance(observation, dict):
            continue
        handle = (observation.get("result") or {}).get("handle")
        if not isinstance(handle, dict) or not isinstance(handle.get("handle_id"), str):
            continue
        identifier = handle["handle_id"]
        checked += 1
        try:
            payload = journal.read(identifier)
        except ToolResultChanged as error:
            problems.append(
                _problem(ModelRecordProblemKind.RESULT_ALTERED, position, turn, str(error))
            )
            continue
        except (OSError, ValueError, KeyError):
            problems.append(
                _problem(
                    ModelRecordProblemKind.RESULT_NOT_IN_JOURNAL,
                    position,
                    turn,
                    f'The request shows result "{identifier}", which the journal does not hold.',
                )
            )
            continue
        if canonical_hash(payload) != handle.get("content_hash") or len(
            canonical_json(payload).encode("utf-8")
        ) != handle.get("byte_count"):
            problems.append(
                _problem(
                    ModelRecordProblemKind.RESULT_ALTERED,
                    position,
                    turn,
                    f'Result "{identifier}" no longer hashes to what the request showed the model.',
                )
            )
            continue
        call = payload.get("call") if isinstance(payload, dict) else None
        if (
            names
            and isinstance(call, dict)
            and (
                call.get("id") != observation.get("tool_call_id")
                or call.get("name") != observation.get("tool_name")
            )
        ):
            problems.append(
                _problem(
                    ModelRecordProblemKind.RESULT_MISMATCH,
                    position,
                    turn,
                    f'Result "{identifier}" is the journal\'s record of call "{call.get("id")}" '
                    f"({call.get('name')}), but the request showed it as call "
                    f'"{observation.get("tool_call_id")}" ({observation.get("tool_name")}).',
                )
            )
    return checked


def _problem(
    kind: ModelRecordProblemKind, position: int, turn: int, detail: str
) -> ModelRecordProblem:
    return ModelRecordProblem(kind=kind, detail=detail, position=position, turn=turn)


def _chain(expected: str | None, found: str | None) -> str:
    return (
        f"The envelope names {found[:12] if found else 'no predecessor'} as its predecessor but "
        f"the one before it is {expected[:12] if expected else 'none (it is the first)'}."
    )


def _summary(
    run_id: str,
    envelopes: list[ModelTurnEnvelope],
    problems: list[ModelRecordProblem],
    checked: int,
    pruned: int = 0,
    failed: int = 0,
) -> str:
    if not envelopes and not failed:
        return f'Run "{run_id}": no model turn was recorded, so there is nothing to verify.'
    state = "intact" if not problems else f"{len(problems)} problem(s)"
    calls = f"; {failed} failed call(s) recorded with their request" if failed else ""
    return (
        f'Run "{run_id}": {len(envelopes)} recorded turn(s), {state}; {checked} tool result(s) '
        "shown to the model matched the journal; "
        f"{sum(item.reasoning_sha256 is not None for item in envelopes)} turn(s) carry reasoning"
        f"{f' ({pruned} pruned by retention)' if pruned else ''}{calls}."
    )
