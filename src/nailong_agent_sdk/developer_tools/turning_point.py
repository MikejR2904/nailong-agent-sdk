"""Belief about the turn after which a run could no longer succeed.

Going on from a point before that turn succeeds with some unknown chance, and from a point after it
with a lower one. Each replay tells which side it likely started on. Neither chance is assumed
known, so a model that often fails by itself needs more replays and is not mistaken for a spoilt
run. Turn 0 stands for a run that had little chance from the start.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

NEVER_HAD_A_CHANCE = 0.1
_BEFORE = (0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95)
_AFTER = {0.0: 0.7, 0.05: 0.15, 0.1: 0.1, 0.2: 0.05}
_CHANCES = [
    (before, after, weight)
    for before in _BEFORE
    for after, weight in _AFTER.items()
    if before - after >= 0.15 - 1e-9
]

type Belief = list[list[float]]


class TurnSearch:
    """``suspicion`` weighs the turns 1, 2, ... before any replay was made."""

    def __init__(self, suspicion: Sequence[float]) -> None:
        if not suspicion or min(suspicion) <= 0:
            raise ValueError(f"suspicion needs a weight above 0 for each turn, got {suspicion}.")
        self.turns = len(suspicion)
        share = (1 - NEVER_HAD_A_CHANCE) / sum(suspicion)
        weights = [NEVER_HAD_A_CHANCE, *(share * weight for weight in suspicion)]
        self._belief = _scaled([[weight * chance[2] for chance in _CHANCES] for weight in weights])

    def saw(self, after: int, passed: bool) -> None:
        """Take in one replay that let the turns up to ``after`` stand."""

        self._belief = _scaled(_updated(self._belief, after, passed))

    def chances(self) -> dict[int, float]:
        """How likely each turn is the one that spoilt the run; they add up to 1."""

        rows = [sum(row) for row in self._belief]
        whole = sum(rows)
        return {turn: row / whole for turn, row in enumerate(rows)}

    def next_after(self) -> int:
        """Where one more replay tells the most for the turns it has to run."""

        rows = [
            (
                sum(row),
                sum(value * chance[0] for value, chance in zip(row, _CHANCES, strict=True)),
                sum(value * chance[1] for value, chance in zip(row, _CHANCES, strict=True)),
            )
            for row in self._belief
        ]
        now = _doubt([whole for whole, _, _ in rows])

        def worth(after: int) -> float:
            passed = [
                sound if after < turn else spoilt for turn, (_, sound, spoilt) in enumerate(rows)
            ]
            failed = [whole - share for (whole, _, _), share in zip(rows, passed, strict=True)]
            left = sum(passed) * _doubt(passed) + sum(failed) * _doubt(failed)
            return (now - left) / (self.turns - after + 1)

        return max(range(self.turns), key=worth)


def suspicion_of(turns: int, mismatches: Mapping[int, tuple[int, int]]) -> list[float]:
    """Weights from ``mismatches``: how often, of how many tries, the model did something else when
    asked for the turn again. A turn it seldom repeats is more likely a mistake made once."""

    weights = []
    for turn in range(1, turns + 1):
        other, tries = mismatches.get(turn, (0, 0))
        weights.append((other + 0.1) / (tries + 0.2))
    return weights


def _updated(belief: Belief, after: int, passed: bool) -> Belief:
    updated = []
    for turn, row in enumerate(belief):
        side = 0 if after < turn else 1
        updated.append(
            [
                value * (chance[side] if passed else 1 - chance[side])
                for value, chance in zip(row, _CHANCES, strict=True)
            ]
        )
    return updated


def _scaled(belief: Belief) -> Belief:
    whole = sum(map(sum, belief))
    return [[value / whole for value in row] for row in belief]


def _doubt(shares: Sequence[float]) -> float:
    whole = sum(shares)
    return -sum(share / whole * math.log(share / whole) for share in shares if share > 0)
