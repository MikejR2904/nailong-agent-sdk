"""Prove or reject a blamed turn by experiment, with a model that may fail by itself.

A reader of the run names a turn and says what it should have answered. The run is then replayed
from that turn many times, in pairs: once with the turn put right and once with it left as it was.
The blame is proven when putting it right clearly makes success more likely, even if the model
still often fails later on. It is rejected when it changes nothing. Pairs are added until one of
these holds or the most allowed were made.

Unlike a search by replay alone, this also works for a mistake the model makes again each time. It
is as good as the correction: one that a turn could not have known from what it was shown also
saves the run at a turn that only passed an earlier mistake on. ``redone`` guards against that: the
answers of a careful reader who was given only what the turn was shown.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path

from pydantic import Field, TypeAdapter

from ..agent.model import AgentModel
from ..agent.model_recording import response_from_body
from ..agent.model_replay import FidelityReport, action_of, load_recorded_run
from ..foundations.contracts import AgentTurn, StrictModel
from ..tools.policy import SideEffectClass
from .replay_repair import Answer, ReplayRunner, continue_from
from .state_repair import StateGate

PAIRS_AT_ONCE = 4
CHANCE_FINDING = 0.02
HOPELESS_AFTER = 8
_TURN: TypeAdapter[AgentTurn] = TypeAdapter(AgentTurn)


class ProofVerdict(StrEnum):
    PROVEN = "proven"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


class BlameProof(StrictModel):
    """``put_right`` and ``left_alone`` are how many replays passed, of how many."""

    run_id: str
    turn: int = Field(ge=1)
    verdict: ProofVerdict
    put_right: tuple[int, int] = (0, 0)
    left_alone: tuple[int, int] = (0, 0)
    by_chance: float | None = None
    summary: str


async def prove_blame(
    run_root: Path,
    run_id: str,
    turn: int,
    correction: AgentTurn,
    *,
    runner: ReplayRunner,
    live_model: Callable[[], AgentModel],
    gate: StateGate,
    fidelity: FidelityReport | None,
    redone: Sequence[AgentTurn] | None = None,
    most_pairs: int = 12,
    allow_effects: bool = False,
    side_effects: Mapping[str, SideEffectClass] | None = None,
    source_workspace: Path | None = None,
    workspace_of: Callable[[Path], Path] | None = None,
    scratch: Path | None = None,
) -> BlameProof:
    """Test ``turn`` with ``correction`` in its place, in up to ``most_pairs`` pairs of replays.

    A correction that is what the turn already did rejects the blame without a replay, and one that
    is not among ``redone`` is not tested. The other arguments are those of
    ``assess_replay_repair``.
    """

    if most_pairs < PAIRS_AT_ONCE:
        raise ValueError(f"most_pairs must be at least {PAIRS_AT_ONCE}, got {most_pairs}.")
    recorded = {item.envelope.turn: item for item in load_recorded_run(run_root, run_id)}
    if turn not in recorded:
        raise ValueError(f'Run "{run_id}" has no recorded turn {turn}; it has {len(recorded)}.')
    said = response_from_body(recorded[turn].response)
    if action_of(correction) == action_of(_TURN.validate_python(recorded[turn].response["turn"])):
        return BlameProof(
            run_id=run_id,
            turn=turn,
            verdict=ProofVerdict.REJECTED,
            summary=f"Turn {turn} already did what the correction asks, so it made no mistake.",
        )

    if redone is not None and action_of(correction) not in map(action_of, redone):
        return BlameProof(
            run_id=run_id,
            turn=turn,
            verdict=ProofVerdict.UNKNOWN,
            summary=(
                f"Doing turn {turn} again from what it was shown does not give this correction, so "
                "it would not show where the failure began."
            ),
        )

    async def replay(answer: Answer) -> tuple[int, int] | str:
        arm = await continue_from(
            run_root,
            run_id,
            runner=runner,
            live_model=live_model,
            gate=gate,
            cut=turn,
            fidelity=fidelity,
            repeats=PAIRS_AT_ONCE,
            allow_effects=allow_effects,
            side_effects=side_effects,
            source_workspace=source_workspace,
            workspace_of=workspace_of,
            scratch=scratch,
            answer=answer,
        )
        if isinstance(arm, str):
            return arm
        if arm.diverged or arm.undecided:
            return (
                f"{arm.diverged} replay(s) left the record before turn {turn} and "
                f"{arm.undecided} could not be judged."
            )
        return arm.passed, arm.runs

    right, left = (0, 0), (0, 0)
    verdict: ProofVerdict | None = None
    while verdict is None and right[1] + PAIRS_AT_ONCE <= most_pairs:
        for changed in (True, False):
            counted = await replay(correction if changed else said)
            if isinstance(counted, str):
                return BlameProof(
                    run_id=run_id,
                    turn=turn,
                    verdict=ProofVerdict.UNKNOWN,
                    put_right=right,
                    left_alone=left,
                    summary=counted,
                )
            if changed:
                right = (right[0] + counted[0], right[1] + counted[1])
            else:
                left = (left[0] + counted[0], left[1] + counted[1])
        verdict = _verdict(right, left)
    return _proof(run_id, turn, verdict or ProofVerdict.UNKNOWN, right, left)


def chance_of(more: tuple[int, int], fewer: tuple[int, int]) -> float:
    """How often chance alone gives ``more`` at least this lead (Fisher's exact test)."""

    passed, runs = more[0] + fewer[0], more[1] + fewer[1]
    ways = sum(
        math.comb(more[1], count) * math.comb(fewer[1], passed - count)
        for count in range(more[0], min(passed, more[1]) + 1)
    )
    return ways / math.comb(runs, passed)


def _verdict(right: tuple[int, int], left: tuple[int, int]) -> ProofVerdict | None:
    if chance_of(right, left) <= CHANCE_FINDING:
        return ProofVerdict.PROVEN
    if left[0] > left[1] / 2 or (right[0] <= left[0] and right[1] >= HOPELESS_AFTER):
        return ProofVerdict.REJECTED
    return None


def _proof(
    run_id: str, turn: int, verdict: ProofVerdict, right: tuple[int, int], left: tuple[int, int]
) -> BlameProof:
    told = (
        f"With turn {turn} put right {right[0]} of {right[1]} replays succeeded, and with it left "
        f"as it was {left[0]} of {left[1]}"
    )
    ending = {
        ProofVerdict.PROVEN: ", so this turn made the run fail.",
        ProofVerdict.REJECTED: ", so putting it right is not what the run needed.",
        ProofVerdict.UNKNOWN: ", which does not settle it.",
    }
    return BlameProof(
        run_id=run_id,
        turn=turn,
        verdict=verdict,
        put_right=right,
        left_alone=left,
        by_chance=chance_of(right, left),
        summary=told + ending[verdict],
    )
