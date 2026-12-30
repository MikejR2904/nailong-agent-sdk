# Copyright (c) 2026 David Michael Indraputra

"""Ask whether one change at one turn would have made a run's final state pass, by running it again.

The run is replayed from its record up to a cut: every model turn before the cut is served from the
record, and, when the journal allows, so is every tool result, so the tools do not run again and
nothing they read from outside can differ. At the cut the workspace is rebuilt to what the run had
written by then, one change is made to it, and the run continues with a live model. The same is
done with no change, so the answer compares two arms run the same way: a repair is ``sufficient``
only when the changed arm passes the host's gate clearly more often than the unchanged arm, and
only when the unchanged arm reproduces the failure. A request the model is shown that differs from
the recorded one ends that replay as diverged and counts as no success. ``sufficient`` means the
change flips the outcome in these replays; it does not say the change was the only cause.
"""

from __future__ import annotations

import tempfile
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import Field

from ..agent.model import AgentModel, ModelContext, ModelTurnResponse
from ..agent.model_recording import DEFAULT_STABILITY, NO_REDACTION, RedactionRules, StabilityRules
from ..agent.model_replay import (
    CutPointModel,
    FidelityReport,
    RecordedTurn,
    ServedCall,
    load_recorded_run,
    served_calls_before,
)
from ..agent.verification import VerificationDecision, VerificationStatus
from ..foundations.contracts import AgentTurn, StrictModel
from ..foundations.proportions import newcombe_difference, wilson_interval
from ..tools.artifacts import ArtifactStore
from ..tools.policy import SideEffectClass
from ..tools.registry import HarnessToolRegistry
from .state_repair import RepairStatus, StateGate, StateRepair

REPLAY_REPAIR_SCHEMA_VERSION = "agent-sdk-replay-repair-v2"
MANIFEST_MARKER = "replay-intervention"
_EFFECTFUL = frozenset({SideEffectClass.PROCESS, SideEffectClass.DESTRUCTIVE})

type ReplayRunner = Callable[[AgentModel, Path], Awaitable[Path]]
type Intervention = Callable[[Path], None]
type Answer = AgentTurn | ModelTurnResponse


class ReplayArm(StrictModel):
    label: str
    runs: int = Field(ge=0)
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)
    undecided: int = Field(ge=0)
    diverged: int = Field(ge=0)
    rate: float
    lower: float
    upper: float


class ReplayRepairReport(StrictModel):
    schema_version: str = REPLAY_REPAIR_SCHEMA_VERSION
    run_id: str
    cut: int = Field(ge=1)
    status: RepairStatus
    reasons: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    tools_served: bool = False
    ignored_differences: int = Field(default=0, ge=0)
    control: ReplayArm | None = None
    treated: ReplayArm | None = None
    difference: float | None = None
    difference_lower: float | None = None
    difference_upper: float | None = None
    summary: str


class RestoreArtifact:
    """Put ``content`` at ``path`` in the replay workspace as a new version, at the cut."""

    def __init__(self, workspace_of: Callable[[Path], Path], path: str, content: bytes) -> None:
        self._workspace_of = workspace_of
        self._path = path
        self._content = content

    def __call__(self, root: Path) -> None:
        store = ArtifactStore(self._workspace_of(root))
        store.write_text(
            self._path,
            self._content.decode("utf-8"),
            manifest={"run_id": MANIFEST_MARKER, "tool": MANIFEST_MARKER},
        )


@dataclass(frozen=True)
class ReplayPlan:
    """What a caller supplies to replay a run: how to run the task, which model continues it, the
    gate on the final state, where a replay's workspace is and the change to try."""

    runner: ReplayRunner
    live_model: Callable[[], AgentModel]
    gate: StateGate
    workspace_of: Callable[[Path], Path]
    intervene: Intervention
    side_effects: Mapping[str, SideEffectClass] | None = None


def restoration_from(
    workspace: Path, repair: StateRepair, workspace_of: Callable[[Path], Path]
) -> RestoreArtifact:
    """The change that puts back version ``with_sequence`` of the repair's path."""

    store = ArtifactStore(workspace, read_only=True)
    versions = {item.sequence: item for item in store.history(repair.path)}
    if repair.with_sequence not in versions:
        raise ValueError(f'"{repair.path}" has no version with sequence {repair.with_sequence}.')
    return RestoreArtifact(
        workspace_of, repair.path, store.read_bytes(versions[repair.with_sequence].sha256)
    )


def turn_of_call(recorded: list[RecordedTurn], call_id: str) -> int | None:
    """The turn whose response made the call, or None when no recorded turn did."""

    for item in recorded:
        if any(call.get("id") == call_id for call in _calls(item)):
            return item.envelope.turn
    return None


def materialize_workspace(source: Path, target: Path, run_id: str, call_ids: frozenset[str]) -> int:
    """Write into ``target`` every version the calls ``call_ids`` of ``run_id`` wrote in ``source``.

    Versions are written in the order they were originally written, with their original manifests,
    so the target holds what the run had written by the cut. Returns how many were written.
    """

    store = ArtifactStore(source, read_only=True)
    versions = sorted(
        (
            version
            for path in store.paths()
            for version in store.history(path)
            if version.manifest.get("tool_call_id") in call_ids
            and version.manifest.get("agent_run_id") == run_id
        ),
        key=lambda version: version.sequence,
    )
    destination = ArtifactStore(target)
    for version in versions:
        destination.write_text(
            version.relative_path,
            store.read_bytes(version.sha256).decode("utf-8"),
            manifest=dict(version.manifest),
        )
    return len(versions)


async def assess_replay_repair(
    run_root: Path,
    run_id: str,
    *,
    runner: ReplayRunner,
    live_model: Callable[[], AgentModel],
    gate: StateGate,
    intervene: Intervention | None,
    cut: int,
    fidelity: FidelityReport | None,
    repeats: int = 5,
    success_threshold: float = 0.8,
    max_control_success: float = 0.2,
    allow_effects: bool = False,
    side_effects: Mapping[str, SideEffectClass] | None = None,
    source_workspace: Path | None = None,
    workspace_of: Callable[[Path], Path] | None = None,
    stability: StabilityRules = DEFAULT_STABILITY,
    redaction: RedactionRules = NO_REDACTION,
    scratch: Path | None = None,
    answers: tuple[Answer, Answer] | None = None,
) -> ReplayRepairReport:
    """Run the record with and without ``intervene`` at ``cut`` and compare how often each passes.

    ``runner`` runs the same task as the recorded run in a fresh directory with the model it is
    given and returns the workspace it wrote; to have the tool results before the cut served from
    the journal, it passes ``model.wrap_executor`` to ``AgentTaskRunner.run`` as
    ``tool_executor_wrapper``. Serving needs ``source_workspace`` (where the recorded run wrote)
    and ``workspace_of`` (where a replay's workspace is under its directory); without them the
    tools run again and a tool that reads the outside world can make the replay diverge.
    ``fidelity`` must show the live model reproduces the recorded actions; without it nothing is
    concluded. A record that made process or destructive calls before the cut is not replayed
    unless ``allow_effects`` says the runner's sandbox makes that safe. ``answers`` are what turn
    ``cut`` answers in the unchanged and in the changed replay, in place of asking the live model;
    it goes on from there in both.
    """

    notes: list[str] = []
    setup = _prepare(
        run_root,
        run_id,
        runner,
        live_model,
        gate,
        cut,
        fidelity,
        repeats,
        allow_effects,
        side_effects,
        source_workspace,
        workspace_of,
        stability,
        redaction,
        notes,
    )
    if isinstance(setup, str):
        return _report(run_id, cut, RepairStatus.UNKNOWN, [setup], [], False, 0)
    with tempfile.TemporaryDirectory(dir=scratch, ignore_cleanup_errors=True) as directory:
        base = Path(directory)
        control, control_ignored = await _arm(
            "control", base, repeats, setup, None, answers[0] if answers else None
        )
        treated, treated_ignored = await _arm(
            "treated", base, repeats, setup, intervene, answers[1] if answers else None
        )
    return _conclude(
        run_id,
        cut,
        control,
        treated,
        success_threshold,
        max_control_success,
        notes,
        setup.calls is not None,
        control_ignored + treated_ignored,
    )


async def continue_from(
    run_root: Path,
    run_id: str,
    *,
    runner: ReplayRunner,
    live_model: Callable[[], AgentModel],
    gate: StateGate,
    cut: int,
    fidelity: FidelityReport | None,
    repeats: int = 5,
    allow_effects: bool = False,
    side_effects: Mapping[str, SideEffectClass] | None = None,
    source_workspace: Path | None = None,
    workspace_of: Callable[[Path], Path] | None = None,
    scratch: Path | None = None,
    answer: Answer | None = None,
    paired: bool = False,
) -> ReplayArm | str:
    """How often the run passes when the turns before ``cut`` stand and a live model takes over.

    ``answer`` is what turn ``cut`` answers in place of asking the live model. The other arguments
    are those of ``assess_replay_repair``. A text says why nothing was replayed. ``paired`` is for a
    caller who compares this with replays that leave the turn as it was: they show by themselves
    whether the failure comes back, so no fidelity report is asked for.
    """

    setup = _prepare(
        run_root,
        run_id,
        runner,
        live_model,
        gate,
        cut,
        fidelity,
        repeats,
        allow_effects,
        side_effects,
        source_workspace,
        workspace_of,
        DEFAULT_STABILITY,
        NO_REDACTION,
        [],
        paired,
    )
    if isinstance(setup, str):
        return setup
    with tempfile.TemporaryDirectory(dir=scratch, ignore_cleanup_errors=True) as directory:
        arm, _ = await _arm(f"from turn {cut}", Path(directory), repeats, setup, None, answer)
    return arm


def _prepare(
    run_root: Path,
    run_id: str,
    runner: ReplayRunner,
    live_model: Callable[[], AgentModel],
    gate: StateGate,
    cut: int,
    fidelity: FidelityReport | None,
    repeats: int,
    allow_effects: bool,
    side_effects: Mapping[str, SideEffectClass] | None,
    source_workspace: Path | None,
    workspace_of: Callable[[Path], Path] | None,
    stability: StabilityRules,
    redaction: RedactionRules,
    notes: list[str],
    paired: bool = False,
) -> _Setup | str:
    if repeats < 1:
        raise ValueError(f"repeats must be at least 1, got {repeats}.")
    recorded = load_recorded_run(run_root, run_id)
    if not recorded:
        raise ValueError(f'No model turn was recorded for run "{run_id}"; record the run first.')
    refusal = _refusal(recorded, cut, fidelity, allow_effects, side_effects, paired)
    if refusal is not None:
        return refusal
    calls = _calls_to_serve(run_root, run_id, recorded, cut, source_workspace, workspace_of, notes)
    call_ids = frozenset(
        str(call["id"]) for item in recorded[: cut - 1] for call in _calls(item) if "id" in call
    )
    return _Setup(
        recorded=recorded,
        cut=cut,
        live_model=live_model,
        runner=runner,
        gate=gate,
        calls=calls,
        stability=stability,
        redaction=redaction,
        materialize=(
            (
                lambda root: materialize_workspace(
                    source_workspace, workspace_of(root), run_id, call_ids
                )
            )
            if calls is not None and source_workspace is not None and workspace_of is not None
            else None
        ),
    )


class _AnswersFirst:
    """Gives one fixed answer, then leaves every later turn to the live model."""

    def __init__(self, answer: Answer, live: AgentModel) -> None:
        self._answer: Answer | None = answer
        self._live = live

    async def next_turn(self, context: ModelContext) -> Answer:
        answer, self._answer = self._answer, None
        return answer if answer is not None else await self._live.next_turn(context)


@dataclass(frozen=True)
class _Setup:
    recorded: list[RecordedTurn]
    cut: int
    live_model: Callable[[], AgentModel]
    runner: ReplayRunner
    gate: StateGate
    calls: list[ServedCall] | None
    stability: StabilityRules
    redaction: RedactionRules
    materialize: Callable[[Path], int] | None


def _calls_to_serve(
    run_root: Path,
    run_id: str,
    recorded: list[RecordedTurn],
    cut: int,
    source_workspace: Path | None,
    workspace_of: Callable[[Path], Path] | None,
    notes: list[str],
) -> list[ServedCall] | None:
    if source_workspace is None or workspace_of is None:
        notes.append(
            "Tool results before the cut were not served from the journal (no source workspace "
            "or workspace location was given), so those tools ran again."
        )
        return None
    calls, reason = served_calls_before(run_root, run_id, recorded, cut)
    if calls is None:
        notes.append(f"Tool results before the cut were not served from the journal: {reason}")
    return calls


def _refusal(
    recorded: list[RecordedTurn],
    cut: int,
    fidelity: FidelityReport | None,
    allow_effects: bool,
    side_effects: Mapping[str, SideEffectClass] | None,
    paired: bool,
) -> str | None:
    if cut < 1 or cut > len(recorded):
        return f"cut {cut} is outside the {len(recorded)} recorded turn(s)."
    if not paired and (fidelity is None or not fidelity.passed):
        return "replay fidelity was not established: " + (
            fidelity.summary if fidelity is not None else "no fidelity report was given."
        )
    effects = {tool.name: tool.side_effect for tool in HarnessToolRegistry.default_tools()}
    effects.update(side_effects or {})
    if allow_effects:
        return None
    risky = sorted(
        {
            str(call["name"])
            for item in recorded[: cut - 1]
            for call in _calls(item)
            if effects.get(str(call.get("name"))) in _EFFECTFUL
        }
    )
    if risky:
        return (
            f"turns before the cut called {risky}, which run processes or destroy data, and "
            "replay may run them again; pass allow_effects only when the runner's workspace is a "
            "sandbox."
        )
    return None


def _calls(item: RecordedTurn) -> list[dict[str, object]]:
    turn = item.response.get("turn") or {}
    calls = [turn["call"]] if "call" in turn else list(turn.get("calls") or [])
    return [call for call in calls if isinstance(call, dict)]


async def _arm(
    label: str,
    base: Path,
    repeats: int,
    setup: _Setup,
    intervene: Intervention | None,
    answer: Answer | None,
) -> tuple[ReplayArm, int]:
    passed = failed = undecided = diverged = ignored = 0
    for index in range(repeats):
        root = base / f"{label}-{index}"
        root.mkdir(parents=True)
        model = CutPointModel(
            setup.recorded,
            setup.live_model() if answer is None else _AnswersFirst(answer, setup.live_model()),
            setup.cut,
            on_cut=_at_cut(root, setup.materialize, intervene),
            calls=setup.calls,
            stability=setup.stability,
            redaction=setup.redaction,
        )
        workspace = await setup.runner(model, root)
        if model.divergence is not None:
            diverged += 1
            continue
        status = _status(setup.gate(_final_state(workspace)))
        passed += status is VerificationStatus.PASS
        failed += status is VerificationStatus.FAIL
        undecided += status is VerificationStatus.UNKNOWN
        ignored += len(model.ignored)
    lower, upper = wilson_interval(passed, repeats)
    arm = ReplayArm(
        label=label,
        runs=repeats,
        passed=passed,
        failed=failed,
        undecided=undecided,
        diverged=diverged,
        rate=passed / repeats,
        lower=lower,
        upper=upper,
    )
    return arm, ignored


def _at_cut(
    root: Path, materialize: Callable[[Path], int] | None, intervene: Intervention | None
) -> Callable[[], None]:
    def act() -> None:
        if materialize is not None:
            materialize(root)
        if intervene is not None:
            intervene(root)

    return act


def _final_state(workspace: Path) -> dict[str, bytes]:
    store = ArtifactStore(workspace, read_only=True)
    return {path: store.read_bytes(store.history(path)[-1].sha256) for path in store.paths()}


def _status(result: VerificationDecision | VerificationStatus | bool) -> VerificationStatus:
    if isinstance(result, VerificationDecision):
        return result.status
    if isinstance(result, VerificationStatus):
        return result
    return VerificationStatus.PASS if result else VerificationStatus.FAIL


def _conclude(
    run_id: str,
    cut: int,
    control: ReplayArm,
    treated: ReplayArm,
    threshold: float,
    max_control_success: float,
    notes: list[str],
    tools_served: bool,
    ignored: int,
) -> ReplayRepairReport:
    reasons: list[str] = []
    for arm in (control, treated):
        if arm.diverged:
            reasons.append(
                f"{arm.diverged} of {arm.runs} {arm.label} replay(s) were shown a request that "
                "differs from the recorded one and counted as no success."
            )
    if control.rate > max_control_success:
        reasons.append(
            f"the unchanged replay passed {control.passed} of {control.runs} time(s), so it does "
            "not reproduce the failure and nothing can be concluded about a change."
        )
        return _report(
            run_id,
            cut,
            RepairStatus.UNKNOWN,
            reasons,
            notes,
            tools_served,
            ignored,
            control,
            treated,
        )
    delta, low, high = newcombe_difference(
        (treated.passed, treated.runs), (control.passed, control.runs)
    )
    if low > 0 and treated.rate >= threshold:
        status = RepairStatus.SUFFICIENT
    elif treated.upper < threshold:
        status = RepairStatus.NOT_SUFFICIENT
    else:
        status = RepairStatus.UNKNOWN
        reasons.append(
            f"the changed replay passed {treated.passed} of {treated.runs} time(s); the interval "
            f"({treated.lower:.0%} to {treated.upper:.0%}) neither clears nor excludes the "
            f"{threshold:.0%} bar, so more runs are needed."
        )
    return _report(
        run_id,
        cut,
        status,
        reasons,
        notes,
        tools_served,
        ignored,
        control,
        treated,
        (delta, low, high),
    )


def _report(
    run_id: str,
    cut: int,
    status: RepairStatus,
    reasons: list[str],
    notes: list[str],
    tools_served: bool,
    ignored: int,
    control: ReplayArm | None = None,
    treated: ReplayArm | None = None,
    difference: tuple[float, float, float] | None = None,
) -> ReplayRepairReport:
    arms = (
        f" The unchanged replay passed {control.passed} of {control.runs} and the changed one "
        f"{treated.passed} of {treated.runs}."
        if control is not None and treated is not None
        else ""
    )
    return ReplayRepairReport(
        run_id=run_id,
        cut=max(cut, 1),
        status=status,
        reasons=reasons,
        notes=notes,
        tools_served=tools_served,
        ignored_differences=ignored,
        control=control,
        treated=treated,
        difference=difference[0] if difference else None,
        difference_lower=difference[1] if difference else None,
        difference_upper=difference[2] if difference else None,
        summary=f'Run "{run_id}", change at turn {cut}: {status.value}.{arms} ' + " ".join(reasons),
    )
