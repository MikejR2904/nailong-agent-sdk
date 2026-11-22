# Copyright (c) 2026 David Michael Indraputra

"""Confidence intervals for a proportion and for the difference of two."""

from __future__ import annotations

from math import sqrt

Z_95 = 1.959963984540054


def wilson_interval(successes: int, trials: int, z: float = Z_95) -> tuple[float, float]:
    """The Wilson score interval for ``successes`` of ``trials``; (0, 1) when nothing was tried."""

    if trials < 0 or successes < 0 or successes > trials:
        raise ValueError(f"Need 0 <= successes <= trials, got {successes} of {trials}.")
    if trials == 0:
        return 0.0, 1.0
    proportion = successes / trials
    denominator = 1 + z * z / trials
    centre = (proportion + z * z / (2 * trials)) / denominator
    margin = z * sqrt(proportion * (1 - proportion) / trials + z * z / (4 * trials * trials))
    margin /= denominator
    return max(0.0, centre - margin), min(1.0, centre + margin)


def newcombe_difference(
    first: tuple[int, int], second: tuple[int, int], z: float = Z_95
) -> tuple[float, float, float]:
    """The difference ``first - second`` of two proportions and its Newcombe interval.

    Each argument is ``(successes, trials)``; the interval combines the two Wilson intervals
    without assuming either proportion is far from 0 or 1.
    """

    p1, p2 = first[0] / first[1], second[0] / second[1]
    lower1, upper1 = wilson_interval(first[0], first[1], z)
    lower2, upper2 = wilson_interval(second[0], second[1], z)
    low = (p1 - p2) - sqrt((p1 - lower1) ** 2 + (upper2 - p2) ** 2)
    high = (p1 - p2) + sqrt((upper1 - p1) ** 2 + (p2 - lower2) ** 2)
    return p1 - p2, low, high
