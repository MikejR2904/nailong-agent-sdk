# Copyright (c) 2026 David Michael Indraputra

"""Check that a run's recorded model turns are intact and agree with the tool-result journal.

The ledger holds one envelope per turn, chained by hash; the bodies are stored by content. This
check reads the chain, recomputes each envelope's hash, loads each body and confirms it hashes to
its name, and confirms that every tool result a recorded request shows the model is the one the
journal holds. Reading only: a pass means the record is internally consistent and matches the
journal, not that the requests are what a provider adapter finally sent.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field

from ..agent.model_recording import ModelTurnStore
from ..agent.model_replay import recorded_envelopes
from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash
from ..memory.context_projection import FileToolResultJournal

MODEL_RECORD_SCHEMA_VERSION = "agent-sdk-model-record-v1"
MAX_PROBLEMS = 200


class ModelRecordProblemKind(StrEnum):
    CHAIN_BROKEN = "chain-broken"
    ENVELOPE_ALTERED = "envelope-altered"
    BODY_MISSING = "body-missing"
    BODY_ALTERED = "body-altered"
    TURN_OUT_OF_ORDER = "turn-out-of-order"
    RESULT_NOT_IN_JOURNAL = "result-not-in-journal"
    RESULT_ALTERED = "result-altered"


class ModelRecordProblem(StrictModel):
    kind: ModelRecordProblemKind
    detail: str
    position: int = Field(ge=1)
    turn: int | None = None


class ModelRecordReport(StrictModel):
    schema_version: str = MODEL_RECORD_SCHEMA_VERSION
    run_id: str
    ok: bool
    turns: int = Field(ge=0)
    results_checked: int = Field(ge=0)
    problems: list[ModelRecordProblem] = Field(default_factory=list)
    problems_omitted: int = Field(default=0, ge=0)
    not_examined: list[str] = Field(default_factory=list)
    summary: str


def verify_model_record(run_root: Path, run_id: str) -> ModelRecordReport:
    """Check a run's recorded turns, reading only; no recorded turn is a failure, not a pass."""

    envelopes = recorded_envelopes(run_root, run_id)
    store = ModelTurnStore(run_root, read_only=True)
    journal = (
        FileToolResultJournal(run_root, read_only=True)
        if (run_root / ".agent-tool-results").is_dir()
        else None
    )
    problems: list[ModelRecordProblem] = []
    checked = 0
    previous: str | None = None
    last_turn = 0
    for position, envelope in enumerate(envelopes, start=1):
        if envelope.previous_sha256 != previous:
            problems.append(
                _problem(
                    ModelRecordProblemKind.CHAIN_BROKEN,
                    position,
                    envelope.turn,
                    _chain(previous, envelope.previous_sha256),
                )
            )
        if envelope.recomputed_sha256() != envelope.envelope_sha256:
            problems.append(
                _problem(
                    ModelRecordProblemKind.ENVELOPE_ALTERED,
                    position,
                    envelope.turn,
                    "The envelope no longer hashes to the digest it carries.",
                )
            )
        if envelope.turn < last_turn:
            problems.append(
                _problem(
                    ModelRecordProblemKind.TURN_OUT_OF_ORDER,
                    position,
                    envelope.turn,
                    f"Turn {envelope.turn} follows turn {last_turn}.",
                )
            )
        previous, last_turn = envelope.envelope_sha256, max(last_turn, envelope.turn)
        request = _body(
            store, envelope.request_sha256, "request", position, envelope.turn, problems
        )
        _body(store, envelope.response_sha256, "response", position, envelope.turn, problems)
        if request is not None and journal is not None:
            checked += _results(request, journal, position, envelope.turn, problems)
    shown = problems[:MAX_PROBLEMS]
    return ModelRecordReport(
        run_id=run_id,
        ok=bool(envelopes) and not problems,
        turns=len(envelopes),
        results_checked=checked,
        problems=shown,
        problems_omitted=len(problems) - len(shown),
        not_examined=[
            "Whether a request is the byte-for-byte payload a provider adapter sent: the record "
            "holds the context the model was given, not the adapter's wire format.",
            "Whether the model's response was the provider's: nothing signs it.",
        ],
        summary=_summary(run_id, envelopes, problems, checked),
    )


def _body(
    store: ModelTurnStore,
    digest: str,
    label: str,
    position: int,
    turn: int,
    problems: list[ModelRecordProblem],
) -> dict[str, Any] | None:
    if not store.has(digest):
        problems.append(
            _problem(
                ModelRecordProblemKind.BODY_MISSING,
                position,
                turn,
                f"The {label} body {digest[:12]} is not in the store.",
            )
        )
        return None
    try:
        body = store.get(digest)
    except ValueError as error:
        problems.append(_problem(ModelRecordProblemKind.BODY_ALTERED, position, turn, str(error)))
        return None
    return body if isinstance(body, dict) else None


def _results(
    request: dict[str, Any],
    journal: FileToolResultJournal,
    position: int,
    turn: int,
    problems: list[ModelRecordProblem],
) -> int:
    checked = 0
    for observation in request.get("observations", []):
        handle = (
            ((observation.get("result") or {}).get("handle"))
            if isinstance(observation, dict)
            else None
        )
        if not isinstance(handle, dict) or not isinstance(handle.get("handle_id"), str):
            continue
        identifier, expected = handle["handle_id"], handle.get("content_hash")
        checked += 1
        try:
            payload = journal.read(identifier)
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
        if canonical_hash(payload) != expected:
            problems.append(
                _problem(
                    ModelRecordProblemKind.RESULT_ALTERED,
                    position,
                    turn,
                    f'Result "{identifier}" no longer hashes to what the request showed the model.',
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
    run_id: str, envelopes: list[Any], problems: list[ModelRecordProblem], checked: int
) -> str:
    if not envelopes:
        return f'Run "{run_id}": no model turn was recorded, so there is nothing to verify.'
    state = "intact" if not problems else f"{len(problems)} problem(s)"
    return (
        f'Run "{run_id}": {len(envelopes)} recorded turn(s), {state}; {checked} tool result(s) '
        "shown to the model matched the journal."
    )
