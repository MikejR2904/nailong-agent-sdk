# Copyright (c) 2026 David Michael Indraputra

"""Serve a run's recorded model turns and tool results back, and measure a model against them.

``ServedModel`` returns the recorded response for each turn and refuses when the request it is
given is not the recorded one, naming where they differ; differences that the stability rules
ignore are listed, not hidden. ``CutPointModel`` serves the turns before a cut from the record and
hands the rest to a live model, and its ``wrap_executor`` serves the tool results before the cut
from the journal instead of running the tools again. ``measure_fidelity`` gives a model each
recorded request and counts how often it chooses the recorded action; replay is only as faithful
as that rate.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from pydantic import Field

from ..foundations.contracts import AgentTurn, StrictModel, ToolDefinition, ToolExecutionResult
from ..foundations.errors import AgentSdkError
from ..foundations.hashing import canonical_hash
from ..foundations.proportions import wilson_interval
from ..memory.context_projection import FileToolResultJournal
from ..observability.telemetry_store import TelemetryStore
from ..tools.tools import ToolExecutor, ToolInvocationContext
from .model import AgentModel, ModelContext, ModelTurnResponse
from .model_recording import (
    DEFAULT_STABILITY,
    MODEL_CALL_FAILED_EVENT,
    MODEL_TURN_EVENT,
    NO_REDACTION,
    REASONING_PRUNED_EVENT,
    ModelCallFailure,
    ModelTurnEnvelope,
    ModelTurnStore,
    ReasoningPruned,
    RedactionRules,
    StabilityRules,
    context_from_body,
    reasoning_from_body,
    redacted_like,
    redaction_digest,
    request_body,
    response_from_body,
)

REPLAY_DRIFT = "REPLAY_REQUEST_DRIFT"
REPLAY_EXHAUSTED = "REPLAY_EXHAUSTED"
REPLAY_TOOL_DRIFT = "REPLAY_TOOL_DRIFT"
MAX_LISTED_PATHS = 8
ALWAYS_EXECUTED = frozenset({"declare_decision"})


@dataclass(frozen=True)
class RecordedTurn:
    envelope: ModelTurnEnvelope
    request: dict[str, Any]
    response: dict[str, Any]
    reasoning: dict[str, Any] | None = None


def load_recorded_run(run_root: Path, run_id: str) -> list[RecordedTurn]:
    """The recorded turns of a run in the order the ledger recorded them, bodies verified."""

    envelopes = recorded_envelopes(run_root, run_id)
    store = ModelTurnStore(run_root, read_only=True)
    return [
        RecordedTurn(
            envelope=envelope,
            request=store.get_request(envelope.request_manifest_sha256),
            response=store.get(envelope.response_sha256),
            reasoning=(
                store.get(envelope.reasoning_sha256)
                if envelope.reasoning_sha256 is not None and store.has(envelope.reasoning_sha256)
                else None
            ),
        )
        for envelope in envelopes
    ]


def recorded_envelopes(run_root: Path, run_id: str) -> list[ModelTurnEnvelope]:
    database = run_root.resolve() / ".agent-telemetry" / "telemetry.sqlite3"
    if not database.is_file():
        return []
    telemetry = TelemetryStore(run_root.resolve(), read_only=True)
    try:
        return [
            ModelTurnEnvelope.model_validate(event.payload)
            for event in telemetry.iter_events(run_id, event_types={MODEL_TURN_EVENT})
        ]
    finally:
        telemetry.close()


def recorded_failures(run_root: Path, run_id: str) -> list[ModelCallFailure]:
    database = run_root.resolve() / ".agent-telemetry" / "telemetry.sqlite3"
    if not database.is_file():
        return []
    telemetry = TelemetryStore(run_root.resolve(), read_only=True)
    try:
        return [
            ModelCallFailure.model_validate(event.payload)
            for event in telemetry.iter_events(run_id, event_types={MODEL_CALL_FAILED_EVENT})
        ]
    finally:
        telemetry.close()


def recorded_prunes(run_root: Path, run_id: str) -> dict[int, ReasoningPruned]:
    """The reasoning bodies retention removed from a run, by turn; a later record replaces an
    earlier one for the same turn."""

    database = run_root.resolve() / ".agent-telemetry" / "telemetry.sqlite3"
    if not database.is_file():
        return {}
    telemetry = TelemetryStore(run_root.resolve(), read_only=True)
    try:
        found: dict[int, ReasoningPruned] = {}
        for event in telemetry.iter_events(run_id, event_types={REASONING_PRUNED_EVENT}):
            record = ReasoningPruned.model_validate(event.payload)
            found[record.turn] = record
        return found
    finally:
        telemetry.close()


def action_of(turn: AgentTurn) -> str:
    """What a turn does, as a digest: the calls it makes by tool and arguments, or its output.

    Call ids are left out because a model may number the same call differently.
    """

    body = turn.model_dump(mode="json")
    if body.get("type") == "tool-call":
        body = {"type": "tool-call", "calls": [_call(body["call"])]}
    elif body.get("type") == "tool-batch":
        body = {"type": "tool-batch", "calls": [_call(item) for item in body["calls"]]}
    return canonical_hash(body)


def _call(call: dict[str, Any]) -> dict[str, Any]:
    return {"name": call.get("name"), "arguments": call.get("arguments")}


def _turn_of(response: AgentTurn | ModelTurnResponse) -> AgentTurn:
    return response.turn if isinstance(response, ModelTurnResponse) else response


def differing_paths(first: Any, second: Any, prefix: str = "") -> list[str]:
    """JSON pointers to the leaves where two bodies differ, at most ``MAX_LISTED_PATHS``."""

    found: list[str] = []
    _differences(first, second, prefix, found)
    return found[:MAX_LISTED_PATHS]


def _differences(first: Any, second: Any, path: str, found: list[str]) -> None:
    if len(found) >= MAX_LISTED_PATHS:
        return
    if isinstance(first, dict) and isinstance(second, dict):
        for key in sorted(set(first) | set(second), key=str):
            _differences(first.get(key), second.get(key), f"{path}/{key}", found)
    elif isinstance(first, list) and isinstance(second, list):
        for index in range(max(len(first), len(second))):
            _differences(
                first[index] if index < len(first) else None,
                second[index] if index < len(second) else None,
                f"{path}/{index}",
                found,
            )
    elif first != second:
        found.append(path or "/")


@dataclass(frozen=True)
class IgnoredDifference:
    """Where a served request differed from the recorded one in what the rules ignore."""

    turn: int
    paths: list[str]


class ServedModel:
    """Returns the recorded response for each turn, in order, after checking the request.

    The comparison uses the stability rules and redaction the run was recorded under; a record
    made under other rules is refused when the model is built. ``ignored`` lists, per turn, the
    places where the request differed in a way the rules ignore.
    """

    def __init__(
        self,
        recorded: Sequence[RecordedTurn],
        *,
        stability: StabilityRules = DEFAULT_STABILITY,
        redaction: RedactionRules = NO_REDACTION,
    ) -> None:
        for item in recorded:
            _require_rules(item.envelope, stability, redaction)
        self._recorded = list(recorded)
        self._stability = stability
        self._redaction = redaction
        self.served = 0
        self.ignored: list[IgnoredDifference] = []

    async def next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse:
        if self.served >= len(self._recorded):
            raise AgentSdkError(
                REPLAY_EXHAUSTED,
                f"The record holds {len(self._recorded)} turn(s) and the run asked for turn "
                f"{self.served + 1} (iteration {context.iteration}).",
                {"recorded": len(self._recorded), "asked": self.served + 1},
            )
        turn = self._recorded[self.served]
        body = redacted_like(turn.envelope, self._redaction, request_body(context))
        found = self._stability.stable_digest(body)
        if found != turn.envelope.request_stable_sha256:
            where = differing_paths(
                self._stability.normalise(turn.request), self._stability.normalise(body)
            )
            raise AgentSdkError(
                REPLAY_DRIFT,
                f"Turn {self.served + 1} (iteration {context.iteration}) was given a request "
                f"that differs from the recorded one: {found[:12]} instead of "
                f"{turn.envelope.request_stable_sha256[:12]}, first at "
                f"{where or 'an unlocated place'}.",
                {
                    "turn": self.served + 1,
                    "recorded": turn.envelope.request_stable_sha256,
                    "found": found,
                    "paths": where,
                },
            )
        if canonical_hash(body) != turn.envelope.request_sha256:
            self.ignored.append(
                IgnoredDifference(turn=self.served + 1, paths=differing_paths(turn.request, body))
            )
        self.served += 1
        served = response_from_body(turn.response)
        if turn.reasoning is not None and isinstance(served, ModelTurnResponse):
            served = replace(served, reasoning=reasoning_from_body(turn.reasoning))
        return served


def _require_rules(
    envelope: ModelTurnEnvelope, stability: StabilityRules, redaction: RedactionRules
) -> None:
    if envelope.stability_rules_sha256 != stability.digest:
        raise ValueError(
            f"Turn {envelope.turn} was recorded under stability rules "
            f"{envelope.stability_rules_sha256[:12]} but these are {stability.digest[:12]}; "
            "serve it with the rules it was recorded under."
        )
    expected = redaction_digest(redaction)
    if envelope.redaction_sha256 not in {expected, redaction_digest(redaction, known_keys=True)}:
        raise ValueError(
            f"Turn {envelope.turn} was recorded with redaction "
            f"{(envelope.redaction_sha256 or 'none')[:12]} but redaction here is "
            f"{(expected or 'none')[:12]}; serve it with the redaction it was recorded under."
        )


@dataclass(frozen=True)
class ServedCall:
    """One tool call of the recorded run and the result it returned."""

    name: str
    arguments: dict[str, Any]
    result: ToolExecutionResult


def served_calls_before(
    run_root: Path, run_id: str, recorded: Sequence[RecordedTurn], cut: int
) -> tuple[list[ServedCall] | None, str | None]:
    """The calls the turns before ``cut`` made, with their journaled results, or why not.

    The journal records calls in the order they ran. They must be exactly the calls the recorded
    turns before the cut made, so a journal that does not match the turns is not served from.
    """

    if not (run_root / ".agent-tool-results").is_dir():
        return None, "the run root holds no tool-result journal."
    journal = FileToolResultJournal(run_root, read_only=True)
    wanted = [call for item in recorded[: cut - 1] for call in _calls_of(item.response)]
    entries: list[ServedCall] = []
    for handle in journal.handles_of(run_id)[: len(wanted)]:
        try:
            record = journal.read(handle)
        except (OSError, ValueError) as error:
            return None, str(error)
        call, result = record.get("call"), record.get("result")
        if not isinstance(call, dict) or not isinstance(result, dict):
            return None, f'journal entry "{handle}" is not a call with a result.'
        arguments = call.get("arguments")
        entries.append(
            ServedCall(
                name=str(call.get("name")),
                arguments=arguments if isinstance(arguments, dict) else {},
                result=ToolExecutionResult.model_validate(result),
            )
        )
    if len(entries) != len(wanted):
        return None, (
            f"the turns before the cut made {len(wanted)} call(s) but the journal holds "
            f"{len(entries)}."
        )

    def key(name: Any, arguments: Any) -> str:
        return canonical_hash({"name": name, "arguments": arguments})

    if sorted(key(c["name"], c.get("arguments") or {}) for c in wanted) != sorted(
        key(e.name, e.arguments) for e in entries
    ):
        return None, "the journal's first calls are not the calls the recorded turns made."
    return entries, None


def _calls_of(response: dict[str, Any]) -> list[dict[str, Any]]:
    turn = response.get("turn") or {}
    calls = [turn["call"]] if "call" in turn else list(turn.get("calls") or [])
    return [call for call in calls if isinstance(call, dict)]


class JournalServedExecutor:
    """Returns journaled results for the calls before the cut and runs the tools after it.

    A call before the cut is matched to the first unserved journaled call with the same tool
    and arguments; one with no match ends the replay as diverged. Tools in ``execute_anyway``
    still run, because they change the executor's own state.
    """

    def __init__(
        self,
        inner: ToolExecutor,
        model: CutPointModel,
        calls: Sequence[ServedCall],
        execute_anyway: frozenset[str] = ALWAYS_EXECUTED,
    ) -> None:
        self._inner = inner
        self._model = model
        self._unserved = list(calls)
        self._execute_anyway = execute_anyway

    @property
    def enforces_authorization(self) -> bool:
        return bool(getattr(self._inner, "enforces_authorization", False))

    @property
    def authorizer(self) -> Any:
        return getattr(self._inner, "authorizer", None)

    async def execute(
        self, tool: ToolDefinition, invocation: ToolInvocationContext
    ) -> ToolExecutionResult:
        if self._model.left_record or tool.name in self._execute_anyway:
            return await self._inner.execute(tool, invocation)
        arguments = invocation.call.arguments
        for index, item in enumerate(self._unserved):
            if item.name == tool.name and item.arguments == arguments:
                del self._unserved[index]
                return item.result
        error = AgentSdkError(
            REPLAY_TOOL_DRIFT,
            f'Before the cut the run called "{tool.name}" with arguments the record has no '
            "unserved call for.",
            {"tool": tool.name},
        )
        self._model.tool_divergence = error
        raise error


class CutPointModel:
    """Serves the turns before ``cut`` from the record and the rest from a live model.

    ``on_cut`` runs once, just before the first live turn, so a change to the world can be made
    exactly where the replay leaves the record. ``transform`` may change the context that first
    live turn is given. ``wrap_executor`` serves the journaled tool results before the cut when
    ``calls`` are given.
    """

    def __init__(
        self,
        recorded: Sequence[RecordedTurn],
        live: AgentModel,
        cut: int,
        *,
        on_cut: Callable[[], None] | None = None,
        transform: Callable[[ModelContext], ModelContext] | None = None,
        calls: Sequence[ServedCall] | None = None,
        stability: StabilityRules = DEFAULT_STABILITY,
        redaction: RedactionRules = NO_REDACTION,
    ) -> None:
        if cut < 1 or cut > len(recorded) + 1:
            raise ValueError(
                f"cut must be between 1 and {len(recorded) + 1} for a record of "
                f"{len(recorded)} turn(s), got {cut}."
            )
        self._served = ServedModel(recorded[: cut - 1], stability=stability, redaction=redaction)
        self._live = live
        self._cut = cut
        self._on_cut = on_cut
        self._transform = transform
        self._calls = calls
        self._left = False
        self.live_turns = 0
        self.model_divergence: AgentSdkError | None = None
        self.tool_divergence: AgentSdkError | None = None

    @property
    def left_record(self) -> bool:
        return self._left

    @property
    def divergence(self) -> AgentSdkError | None:
        return self.model_divergence or self.tool_divergence

    @property
    def ignored(self) -> list[IgnoredDifference]:
        return self._served.ignored

    def wrap_executor(self, inner: ToolExecutor) -> ToolExecutor:
        if self._calls is None:
            return inner
        return JournalServedExecutor(inner, self, self._calls)

    async def next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse:
        if self._served.served < self._cut - 1:
            try:
                return await self._served.next_turn(context)
            except AgentSdkError as error:
                self.model_divergence = error
                raise
        if not self._left:
            self._left = True
            if self._on_cut is not None:
                self._on_cut()
            if self._transform is not None:
                context = self._transform(context)
        self.live_turns += 1
        return await self._live.next_turn(context)


class TurnFidelity(StrictModel):
    turn: int = Field(ge=1)
    matches: int = Field(ge=0)
    repeats: int = Field(ge=1)


class FidelityReport(StrictModel):
    """How often a model chose the recorded action when given the recorded request."""

    run_id: str
    turns: int = Field(ge=0)
    repeats: int = Field(ge=1)
    matches: int = Field(ge=0)
    rate: float
    lower: float
    upper: float
    threshold: float
    passed: bool
    per_turn: list[TurnFidelity] = Field(default_factory=list)
    summary: str


async def measure_fidelity(
    run_id: str,
    recorded: Sequence[RecordedTurn],
    model: AgentModel,
    *,
    repeats: int = 3,
    threshold: float = 0.8,
) -> FidelityReport:
    """Give ``model`` each recorded request ``repeats`` times and count the recorded actions.

    The report passes when the lower bound of the 95% Wilson interval of the match rate is at
    least ``threshold``. A replay that fails this cannot be trusted to reproduce the original
    run, so a counterfactual drawn from it would not say anything about that run.
    """

    if repeats < 1:
        raise ValueError(f"repeats must be at least 1, got {repeats}.")
    if not 0 < threshold <= 1:
        raise ValueError(f"threshold must be in (0, 1], got {threshold}.")
    per_turn: list[TurnFidelity] = []
    for item in recorded:
        context = context_from_body(item.request)
        expected = action_of(_turn_of(response_from_body(item.response)))
        matches = 0
        for _ in range(repeats):
            produced = await model.next_turn(context)
            matches += action_of(_turn_of(produced)) == expected
        per_turn.append(TurnFidelity(turn=item.envelope.turn, matches=matches, repeats=repeats))
    total = len(recorded) * repeats
    hits = sum(item.matches for item in per_turn)
    lower, upper = wilson_interval(hits, total)
    rate = hits / total if total else 0.0
    passed = total > 0 and lower >= threshold
    verdict = (
        "replay is trusted."
        if passed
        else f"below the {threshold:.0%} bound, so replay is not trusted."
    )
    return FidelityReport(
        run_id=run_id,
        turns=len(recorded),
        repeats=repeats,
        matches=hits,
        rate=rate,
        lower=lower,
        upper=upper,
        threshold=threshold,
        passed=passed,
        per_turn=per_turn,
        summary=(
            f'Run "{run_id}": the model chose the recorded action {hits} of {total} time(s) '
            f"({rate:.0%}; 95% interval {lower:.0%} to {upper:.0%}); {verdict}"
        ),
    )
