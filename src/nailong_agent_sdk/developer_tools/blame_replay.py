# Copyright (c) 2026 David Michael Indraputra

"""Ask whether a failure goes away when the blamed turn is put right, by running the run again.

``assess_blame`` replays a recorded run up to the blamed turn. In one arm the turn answers as it
did, in the other it gives a corrected answer, and in both a live model goes on from there. The
host's gate judges what each replay wrote. A late turn that only passed a mistake on can also be
put right, so the same test is run on every earlier turn a correction is given for: when one of
those also makes the failure go away, the failure began there or before.

Leaving a turn as it was also tells something. When the live model goes on from there and succeeds,
the run was still sound after that turn, so the failure began later. ``locate_failure`` uses this
alone and needs no correction: it searches for the turn after which going on no longer succeeds
although going on from just before it does. It finds a one-off mistake, and not one the model makes
again each time.

The test is as good as the correction. One that hands over the final answer fixes any turn, so it
is refused when the caller says what the answer is. Where two mistakes each suffice to fail the
run, correcting either one alone does not fix it, and neither is confirmed.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from enum import StrEnum
from pathlib import Path

from pydantic import Field, TypeAdapter

from ..agent.model import AgentModel
from ..agent.model_recording import context_from_body, response_from_body
from ..agent.model_replay import FidelityReport, RecordedTurn, action_of, load_recorded_run
from ..foundations.contracts import AgentTurn, StrictModel
from ..tools.policy import SideEffectClass
from .cause_claim import _flat, _holds, _strings
from .replay_repair import (
    ReplayArm,
    ReplayRepairReport,
    ReplayRunner,
    assess_replay_repair,
    continue_from,
)
from .state_repair import RepairStatus, StateGate

SOUND, SPOILT = 0.8, 0.2
_TURN: TypeAdapter[AgentTurn] = TypeAdapter(AgentTurn)


class BlameVerdict(StrEnum):
    FIXES = "fixes"
    BEGAN_EARLIER = "began-earlier"
    BEGAN_LATER = "began-later"
    DOES_NOT_FIX = "does-not-fix"
    UNKNOWN = "unknown"


class BlameTrial(StrictModel):
    """The replays with one turn put right, against the replays with it left as it was."""

    turn: int = Field(ge=1)
    replay: ReplayRepairReport


class BlameReport(StrictModel):
    """``untested`` are the earlier turns no correction was given for. The failure may have begun
    in one of them even when the verdict is ``fixes``."""

    run_id: str
    turn: int = Field(ge=1)
    verdict: BlameVerdict
    began_at: int | None = None
    trials: list[BlameTrial] = Field(default_factory=list)
    untested: list[int] = Field(default_factory=list)
    summary: str


class TurningPoint(StrictModel):
    """``began_at`` is the turn after which going on no longer succeeds. ``passed_after`` tells how
    many replays passed when the record stood up to and including a turn; 0 is a fresh start."""

    run_id: str
    began_at: int | None = None
    passed_after: dict[int, ReplayArm] = Field(default_factory=dict)
    summary: str


async def locate_failure(
    run_root: Path,
    run_id: str,
    *,
    runner: ReplayRunner,
    live_model: Callable[[], AgentModel],
    gate: StateGate,
    fidelity: FidelityReport | None,
    repeats: int = 5,
    allow_effects: bool = False,
    side_effects: Mapping[str, SideEffectClass] | None = None,
    source_workspace: Path | None = None,
    workspace_of: Callable[[Path], Path] | None = None,
    scratch: Path | None = None,
) -> TurningPoint:
    """Search a failed run for the turn that spoilt it, by halving, without any correction.

    It takes ``repeats`` replays for a fresh start and for each halving. The other arguments are
    those of ``assess_replay_repair``. A run that was put right and spoilt again has more than one
    such turn, and one of them is named.
    """

    turns = len(load_recorded_run(run_root, run_id))
    if not turns:
        raise ValueError(f'No model turn was recorded for run "{run_id}"; record the run first.')
    passed: dict[int, ReplayArm] = {}
    sound, spoilt, after = 0, turns, 0
    while True:
        arm = await continue_from(
            run_root,
            run_id,
            runner=runner,
            live_model=live_model,
            gate=gate,
            cut=after + 1,
            fidelity=fidelity,
            repeats=repeats,
            allow_effects=allow_effects,
            side_effects=side_effects,
            source_workspace=source_workspace,
            workspace_of=workspace_of,
            scratch=scratch,
        )
        if isinstance(arm, str):
            return TurningPoint(run_id=run_id, passed_after=passed, summary=arm)
        passed[after] = arm
        told = f"Going on after turn {after} passed {arm.passed} of {arm.runs} time(s)"
        if after == 0:
            told = f"A fresh start passed {arm.passed} of {arm.runs} time(s)"
        if arm.diverged or SPOILT < arm.rate < SOUND or (after == 0 and arm.rate < SOUND):
            told += ", so the turn that spoilt the run cannot be told."
            return TurningPoint(run_id=run_id, passed_after=passed, summary=told)
        if arm.rate >= SOUND:
            sound = after
        else:
            spoilt = after
        if spoilt - sound == 1:
            break
        after = (sound + spoilt) // 2
    return TurningPoint(
        run_id=run_id,
        began_at=spoilt,
        passed_after=passed,
        summary=f"Going on after turn {sound} succeeds and after turn {spoilt} it no longer does.",
    )


async def assess_blame(
    run_root: Path,
    run_id: str,
    turn: int,
    corrections: Mapping[int, AgentTurn],
    *,
    runner: ReplayRunner,
    live_model: Callable[[], AgentModel],
    gate: StateGate,
    fidelity: FidelityReport | None,
    answer: str | None = None,
    repeats: int = 5,
    allow_effects: bool = False,
    side_effects: Mapping[str, SideEffectClass] | None = None,
    source_workspace: Path | None = None,
    workspace_of: Callable[[Path], Path] | None = None,
    scratch: Path | None = None,
) -> BlameReport:
    """Replay the run with ``turn`` put right, then with each earlier corrected turn put right.

    ``corrections`` maps a turn to what it should have answered; it must hold one for ``turn``.
    Earlier turns are only tried once correcting ``turn`` has made the failure go away. Each turn
    tried costs two times ``repeats`` replays. The other arguments are those of
    ``assess_replay_repair``.
    """

    recorded = {item.envelope.turn: item for item in load_recorded_run(run_root, run_id)}
    if turn not in corrections:
        raise ValueError(f"corrections has no answer for the blamed turn {turn}.")
    for number, correction in corrections.items():
        _check_correction(run_id, recorded, number, correction, answer)

    async def trial(number: int) -> BlameTrial:
        said = response_from_body(recorded[number].response)
        report = await assess_replay_repair(
            run_root,
            run_id,
            runner=runner,
            live_model=live_model,
            gate=gate,
            intervene=None,
            cut=number,
            fidelity=fidelity,
            repeats=repeats,
            allow_effects=allow_effects,
            side_effects=side_effects,
            source_workspace=source_workspace,
            workspace_of=workspace_of,
            scratch=scratch,
            answers=(said, corrections[number]),
        )
        return BlameTrial(turn=number, replay=report)

    trials = [await trial(turn)]
    if trials[0].replay.status is RepairStatus.SUFFICIENT:
        trials += [await trial(number) for number in sorted(corrections) if number < turn]
    return _judge(run_id, turn, trials, [number for number in recorded if number < turn])


def _check_correction(
    run_id: str,
    recorded: Mapping[int, RecordedTurn],
    number: int,
    correction: AgentTurn,
    answer: str | None,
) -> None:
    if number not in recorded:
        raise ValueError(
            f'Run "{run_id}" has no recorded turn {number}; it has {len(recorded)} turns.'
        )
    body = recorded[number].response
    if action_of(correction) == action_of(_TURN.validate_python(body["turn"])):
        raise ValueError(f"The correction for turn {number} is what the turn already did.")
    if answer is None:
        return
    given = _flat(_strings(correction.model_dump(mode="json")))
    shown = _flat(_strings(context_from_body(recorded[number].request).observations))
    if _holds(given, answer) and not _holds(shown, answer):
        raise ValueError(
            f'The correction for turn {number} hands over the answer "{answer}", which the turn '
            "had not been shown. It would fix any turn, so it says nothing about this one."
        )


def _judge(run_id: str, turn: int, trials: list[BlameTrial], earlier: list[int]) -> BlameReport:
    tried = {trial.turn: trial.replay.status for trial in trials}
    recovered = [trial.turn for trial in trials if _sound_after(trial)]
    fixing = [number for number, status in tried.items() if status is RepairStatus.SUFFICIENT]
    open_turns = sorted(
        number
        for number, status in tried.items()
        if status is RepairStatus.UNKNOWN and number not in recovered
    )
    began_at: int | None = None
    if tried[turn] is RepairStatus.NOT_SUFFICIENT:
        verdict = BlameVerdict.DOES_NOT_FIX
        told = f"Putting turn {turn} right does not make the failure go away."
    elif turn in recovered:
        verdict = BlameVerdict.BEGAN_LATER
        told = f"Going on after turn {turn} as it was succeeds, so the failure began later."
    elif tried[turn] is RepairStatus.UNKNOWN:
        verdict = BlameVerdict.UNKNOWN
        told = f"The replays do not settle turn {turn}: " + " ".join(trials[0].replay.reasons)
    elif min(fixing) < turn:
        verdict, began_at = BlameVerdict.BEGAN_EARLIER, min(fixing)
        told = (
            f"Putting turn {turn} right makes the failure go away, but so does putting turn "
            f"{began_at} right, so turn {turn} only passed the mistake on."
        )
    elif open_turns:
        verdict = BlameVerdict.UNKNOWN
        told = (
            f"Putting turn {turn} right makes the failure go away, but the replays do not settle "
            f"whether it began earlier, at turn(s) {_listed(open_turns)}."
        )
    else:
        verdict, began_at = BlameVerdict.FIXES, turn
        told = f"Putting turn {turn} right makes the failure go away."
    untested = [number for number in earlier if number not in tried]
    if verdict in {BlameVerdict.FIXES, BlameVerdict.BEGAN_EARLIER}:
        untested = [number for number in untested if began_at is None or number < began_at]
        if untested:
            told += f" Turn(s) {_listed(untested)} came before it and were not tested."
    return BlameReport(
        run_id=run_id,
        turn=turn,
        verdict=verdict,
        began_at=began_at,
        trials=trials,
        untested=untested,
        summary=told,
    )


def _sound_after(trial: BlameTrial) -> bool:
    control = trial.replay.control
    return control is not None and not control.diverged and control.rate >= SOUND


def _listed(turns: list[int]) -> str:
    return ", ".join(map(str, turns))
