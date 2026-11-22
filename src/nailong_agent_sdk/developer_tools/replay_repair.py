# Copyright (c) 2026 David Michael Indraputra

"""Ask whether one change at one turn would have made a run's final state pass, by running it again.

The run is replayed from its record up to a cut: every model turn before the cut is served from the
record and the tools run again in a fresh workspace. At the cut a change is made to the workspace,
and the run continues with a live model. The same is done with no change, so the answer compares
two arms run the same way: a repair is ``sufficient`` only when the changed arm passes the host's
gate clearly more often than the unchanged arm, and only when the unchanged arm reproduces the
failure. A request the model is shown that differs from the recorded one ends that replay as
diverged and counts as no success. ``sufficient`` means the change flips the outcome in these
replays; it does not say the change was the only cause.
"""

from __future__ import annotations

import tempfile
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path

from pydantic import Field

from ..agent.model import AgentModel
from ..agent.model_replay import (
    CutPointModel,
    FidelityReport,
    RecordedTurn,
    load_recorded_run,
)
from ..agent.verification import VerificationDecision, VerificationStatus
from ..foundations.contracts import StrictModel
from ..foundations.proportions import newcombe_difference, wilson_interval
from ..tools.artifacts import ArtifactStore
from ..tools.policy import SideEffectClass
from ..tools.registry import HarnessToolRegistry
from .state_repair import RepairStatus, StateGate, StateRepair

REPLAY_REPAIR_SCHEMA_VERSION = "agent-sdk-replay-repair-v1"
MANIFEST_MARKER = "replay-intervention"
_EFFECTFUL = frozenset({SideEffectClass.PROCESS, SideEffectClass.DESTRUCTIVE})

type ReplayRunner = Callable[[AgentModel, Path], Awaitable[Path]]
type Intervention = Callable[[Path], None]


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
        turn = item.response.get("turn") or {}
        calls = [turn["call"]] if "call" in turn else list(turn.get("calls") or [])
        if any(isinstance(call, dict) and call.get("id") == call_id for call in calls):
            return item.envelope.turn
    return None


async def assess_replay_repair(
    run_root: Path,
    run_id: str,
    *,
    runner: ReplayRunner,
    live_model: Callable[[], AgentModel],
    gate: StateGate,
    intervene: Intervention,
    cut: int,
    fidelity: FidelityReport | None,
    repeats: int = 5,
    success_threshold: float = 0.8,
    max_control_success: float = 0.2,
    allow_effects: bool = False,
    side_effects: Mapping[str, SideEffectClass] | None = None,
    scratch: Path | None = None,
) -> ReplayRepairReport:
    """Run the record with and without ``intervene`` at ``cut`` and compare how often each passes.

    ``runner`` runs the same task as the recorded run with the model it is given in a fresh
    directory and returns the workspace it wrote. ``fidelity`` must show the live model
    reproduces the recorded actions; without it nothing is concluded. A record that made process
    or destructive calls before the cut is not replayed unless ``allow_effects`` says the runner's
    sandbox makes that safe.
    """

    if repeats < 1:
        raise ValueError(f"repeats must be at least 1, got {repeats}.")
    recorded = load_recorded_run(run_root, run_id)
    if not recorded:
        raise ValueError(f'No model turn was recorded for run "{run_id}"; record the run first.')
    refusal = _refusal(recorded, cut, fidelity, allow_effects, side_effects)
    if refusal is not None:
        return _undecided(run_id, cut, [refusal])
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        base = Path(directory)
        control = await _arm(
            "control", base, repeats, recorded, cut, live_model, runner, gate, None
        )
        treated = await _arm(
            "treated", base, repeats, recorded, cut, live_model, runner, gate, intervene
        )
    return _conclude(run_id, cut, control, treated, success_threshold, max_control_success)


def _refusal(
    recorded: list[RecordedTurn],
    cut: int,
    fidelity: FidelityReport | None,
    allow_effects: bool,
    side_effects: Mapping[str, SideEffectClass] | None,
) -> str | None:
    if cut < 1 or cut > len(recorded):
        return f"cut {cut} is outside the {len(recorded)} recorded turn(s)."
    if fidelity is None or not fidelity.passed:
        return "replay fidelity was not established: " + (
            fidelity.summary if fidelity is not None else "no fidelity report was given."
        )
    effects = {tool.name: tool.side_effect for tool in HarnessToolRegistry.default_tools()}
    effects.update(side_effects or {})
    if allow_effects:
        return None
    risky = sorted(
        {
            name
            for item in recorded[: cut - 1]
            for name in _tools_called(item)
            if effects.get(name) in _EFFECTFUL
        }
    )
    if risky:
        return (
            f"turns before the cut called {risky}, which run processes or destroy data, and "
            "replay runs them again; pass allow_effects only when the runner's workspace is a "
            "sandbox."
        )
    return None


def _tools_called(item: RecordedTurn) -> list[str]:
    turn = item.response.get("turn") or {}
    calls = [turn["call"]] if "call" in turn else list(turn.get("calls") or [])
    return [call["name"] for call in calls if isinstance(call, dict) and "name" in call]


async def _arm(
    label: str,
    base: Path,
    repeats: int,
    recorded: list[RecordedTurn],
    cut: int,
    live_model: Callable[[], AgentModel],
    runner: ReplayRunner,
    gate: StateGate,
    intervene: Intervention | None,
) -> ReplayArm:
    passed = failed = undecided = diverged = 0
    for index in range(repeats):
        root = base / f"{label}-{index}"
        root.mkdir(parents=True)
        on_cut = (lambda path=root: intervene(path)) if intervene is not None else None
        model = CutPointModel(recorded, live_model(), cut, on_cut=on_cut)
        workspace = await runner(model, root)
        if model.divergence is not None:
            diverged += 1
            continue
        status = _status(gate(_final_state(workspace)))
        passed += status is VerificationStatus.PASS
        failed += status is VerificationStatus.FAIL
        undecided += status is VerificationStatus.UNKNOWN
    lower, upper = wilson_interval(passed, repeats)
    return ReplayArm(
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
        return _report(run_id, cut, RepairStatus.UNKNOWN, reasons, control, treated)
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
    return _report(run_id, cut, status, reasons, control, treated, (delta, low, high))


def _undecided(run_id: str, cut: int, reasons: list[str]) -> ReplayRepairReport:
    return _report(run_id, cut, RepairStatus.UNKNOWN, reasons, None, None)


def _report(
    run_id: str,
    cut: int,
    status: RepairStatus,
    reasons: list[str],
    control: ReplayArm | None,
    treated: ReplayArm | None,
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
        control=control,
        treated=treated,
        difference=difference[0] if difference else None,
        difference_lower=difference[1] if difference else None,
        difference_upper=difference[2] if difference else None,
        summary=f'Run "{run_id}", change at turn {cut}: {status.value}.{arms} ' + " ".join(reasons),
    )
