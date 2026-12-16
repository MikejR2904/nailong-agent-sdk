# Copyright (c) 2026 David Michael Indraputra

"""Agreement between raters, estimates of what each rater gets right, and calibration of scores.

Raters are people, deterministic checks or models; a label is any hashable value, with ``None``
for a rating that is missing. Every function is deterministic: a resampling takes its seed.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from math import exp, log

from .proportions import wilson_interval

type Label = Hashable


def krippendorff_alpha(units: Sequence[Sequence[Label | None]]) -> float | None:
    """Krippendorff's alpha for nominal labels, any number of raters, missing ratings allowed.

    Each unit lists the ratings it received. Units with fewer than two ratings carry no
    information and are ignored. None when no variation exists to measure agreement against.
    """

    coincidence: dict[tuple[Label, Label], float] = {}
    for unit in units:
        values = [item for item in unit if item is not None]
        if len(values) < 2:
            continue
        weight = 1.0 / (len(values) - 1)
        for first in range(len(values)):
            for second in range(len(values)):
                if first != second:
                    key = (values[first], values[second])
                    coincidence[key] = coincidence.get(key, 0.0) + weight
    totals: dict[Label, float] = {}
    for (value, _other), amount in coincidence.items():
        totals[value] = totals.get(value, 0.0) + amount
    count = sum(totals.values())
    if count <= 1:
        return None
    observed = sum(amount for (a, b), amount in coincidence.items() if a != b) / count
    expected = sum(totals[a] * totals[b] for a in totals for b in totals if a != b) / (
        count * (count - 1)
    )
    if expected == 0:
        return None
    return 1.0 - observed / expected


def alpha_interval(
    units: Sequence[Sequence[Label | None]],
    *,
    resamples: int = 1000,
    seed: int = 0,
    confidence: float = 0.95,
) -> tuple[float, float] | None:
    """A percentile bootstrap interval for alpha, resampling units; None when alpha is undefined."""

    if resamples < 1 or not 0 < confidence < 1:
        raise ValueError("resamples must be at least 1 and confidence between 0 and 1.")
    if not units:
        return None
    generator = random.Random(seed)
    estimates: list[float] = []
    for _ in range(resamples):
        drawn = [units[generator.randrange(len(units))] for _ in units]
        value = krippendorff_alpha(drawn)
        if value is not None:
            estimates.append(value)
    if not estimates:
        return None
    estimates.sort()
    tail = (1 - confidence) / 2
    low = estimates[min(int(tail * len(estimates)), len(estimates) - 1)]
    high = estimates[min(int((1 - tail) * len(estimates)), len(estimates) - 1)]
    return low, high


def cohen_kappa(first: Sequence[Label], second: Sequence[Label]) -> float | None:
    """Cohen's kappa for two raters over the same items; None when chance agreement is 1."""

    _same_length(first, second)
    if not first:
        return None
    observed = sum(a == b for a, b in zip(first, second, strict=True)) / len(first)
    left, right = Counter(first), Counter(second)
    chance = sum(left[label] * right[label] for label in left) / (len(first) ** 2)
    if chance == 1:
        return None
    return (observed - chance) / (1 - chance)


def gwet_ac1(first: Sequence[Label], second: Sequence[Label]) -> float | None:
    """Gwet's AC1 for two raters, which stays stable when one label is far commoner than the rest.

    None with fewer than two distinct labels or no items.
    """

    _same_length(first, second)
    categories = set(first) | set(second)
    if not first or len(categories) < 2:
        return None
    observed = sum(a == b for a, b in zip(first, second, strict=True)) / len(first)
    left, right = Counter(first), Counter(second)
    shares = [(left[label] + right[label]) / (2 * len(first)) for label in categories]
    chance = sum(share * (1 - share) for share in shares) / (len(categories) - 1)
    if chance == 1:
        return None
    return (observed - chance) / (1 - chance)


def modal_share(labels: Sequence[Label]) -> float | None:
    """The share of the commonest label; near 1 means kappa will understate agreement."""

    if not labels:
        return None
    return Counter(labels).most_common(1)[0][1] / len(labels)


def mean_pairwise(ratings: Mapping[str, Sequence[Label | None]], statistic: str) -> float | None:
    """The mean of kappa or AC1 over every pair of raters, using the items both rated."""

    if statistic not in {"kappa", "ac1"}:
        raise ValueError(f'statistic must be "kappa" or "ac1", got "{statistic}".')
    function = cohen_kappa if statistic == "kappa" else gwet_ac1
    values: list[float] = []
    for left, right in combinations(sorted(ratings), 2):
        pairs = [
            (a, b)
            for a, b in zip(ratings[left], ratings[right], strict=True)
            if a is not None and b is not None
        ]
        value = function([a for a, _ in pairs], [b for _, b in pairs])
        if value is not None:
            values.append(value)
    return sum(values) / len(values) if values else None


@dataclass(frozen=True)
class DawidSkene:
    """The fit of the Dawid-Skene model: class priors, each rater's confusion matrix and the
    posterior over each item's true class. ``confusion[rater][true][said]`` is a probability."""

    classes: tuple[Label, ...]
    priors: dict[Label, float]
    confusion: dict[str, dict[Label, dict[Label, float]]]
    posteriors: dict[str, dict[Label, float]]
    iterations: int
    converged: bool
    anchored: frozenset[str] = field(default_factory=frozenset)


def dawid_skene(
    votes: Mapping[str, Mapping[str, Label]],
    classes: Sequence[Label],
    *,
    anchors: Mapping[str, Label] | None = None,
    iterations: int = 100,
    tolerance: float = 1e-6,
    smoothing: float = 0.5,
) -> DawidSkene:
    """Estimate each rater's confusion matrix and each item's true class by EM.

    ``votes[item][rater]`` is the label a rater gave. ``anchors`` fixes the true class of the items
    that have a gold label, which pins the classes to their meaning and is the only way a panel
    mostly worse than chance can be resolved. The model treats raters as independent given the
    true class; judges built on the same model break that assumption, so check their agreement
    first and prefer fewer, more different raters.
    """

    if len(classes) < 2:
        raise ValueError("dawid_skene needs at least two classes.")
    if iterations < 1 or smoothing < 0:
        raise ValueError("iterations must be at least 1 and smoothing non-negative.")
    anchored = dict(anchors or {})
    unknown = {value for value in anchored.values() if value not in classes}
    if unknown:
        raise ValueError(f"Anchors name labels outside the classes: {sorted(map(str, unknown))}.")
    items = sorted(votes)
    raters = sorted({rater for item in items for rater in votes[item]})
    posteriors = {item: _initial(votes[item], classes, anchored.get(item)) for item in items}
    priors: dict[Label, float] = {}
    confusion: dict[str, dict[Label, dict[Label, float]]] = {}
    converged, used = False, 0
    for used in range(1, iterations + 1):
        priors, confusion = _maximise(votes, posteriors, classes, raters, smoothing)
        updated = {
            item: _expect(votes[item], classes, priors, confusion, anchored.get(item))
            for item in items
        }
        shift = max(
            (abs(updated[item][c] - posteriors[item][c]) for item in items for c in classes),
            default=0.0,
        )
        posteriors = updated
        if shift < tolerance:
            converged = True
            break
    return DawidSkene(
        classes=tuple(classes),
        priors=priors,
        confusion=confusion,
        posteriors=posteriors,
        iterations=used,
        converged=converged,
        anchored=frozenset(anchored),
    )


def _initial(
    ballots: Mapping[str, Label], classes: Sequence[Label], anchor: Label | None
) -> dict[Label, float]:
    if anchor is not None:
        return {c: 1.0 if c == anchor else 0.0 for c in classes}
    counts = Counter(ballots.values())
    total = sum(counts[c] for c in classes)
    if total == 0:
        return {c: 1.0 / len(classes) for c in classes}
    return {c: counts[c] / total for c in classes}


def _maximise(
    votes: Mapping[str, Mapping[str, Label]],
    posteriors: Mapping[str, Mapping[Label, float]],
    classes: Sequence[Label],
    raters: Sequence[str],
    smoothing: float,
) -> tuple[dict[Label, float], dict[str, dict[Label, dict[Label, float]]]]:
    mass = {c: sum(posteriors[item][c] for item in votes) + smoothing for c in classes}
    total = sum(mass.values())
    priors = {c: mass[c] / total for c in classes}
    confusion: dict[str, dict[Label, dict[Label, float]]] = {}
    for rater in raters:
        table = {c: {said: smoothing for said in classes} for c in classes}
        for item, ballots in votes.items():
            said = ballots.get(rater)
            if said is None or said not in classes:
                continue
            for c in classes:
                table[c][said] += posteriors[item][c]
        confusion[rater] = {
            c: {said: row[said] / sum(row.values()) for said in classes} for c, row in table.items()
        }
    return priors, confusion


def _expect(
    ballots: Mapping[str, Label],
    classes: Sequence[Label],
    priors: Mapping[Label, float],
    confusion: Mapping[str, Mapping[Label, Mapping[Label, float]]],
    anchor: Label | None,
) -> dict[Label, float]:
    if anchor is not None:
        return {c: 1.0 if c == anchor else 0.0 for c in classes}
    scores = {}
    for c in classes:
        score = log(priors[c])
        for rater, said in ballots.items():
            if said in classes:
                score += log(confusion[rater][c][said])
        scores[c] = score
    peak = max(scores.values())
    weights = {c: exp(scores[c] - peak) for c in classes}
    total = sum(weights.values())
    return {c: weights[c] / total for c in classes}


def error_correlation(first: Sequence[bool], second: Sequence[bool]) -> float | None:
    """The phi coefficient between two raters' error indicators over the same items.

    High values mean the two fail together, so they are not independent evidence. None when either
    never errs or always errs.
    """

    _same_length(first, second)
    n11 = sum(a and b for a, b in zip(first, second, strict=True))
    n10 = sum(a and not b for a, b in zip(first, second, strict=True))
    n01 = sum(b and not a for a, b in zip(first, second, strict=True))
    n00 = sum(not a and not b for a, b in zip(first, second, strict=True))
    denominator = (n11 + n10) * (n01 + n00) * (n11 + n01) * (n10 + n00)
    if denominator == 0:
        return None
    return (n11 * n00 - n10 * n01) / denominator**0.5


def brier_score(scores: Sequence[float], outcomes: Sequence[bool]) -> float | None:
    """The mean squared gap between a probability and what happened."""

    _same_length(scores, outcomes)
    _in_unit_interval(scores)
    if not scores:
        return None
    return sum((s - float(o)) ** 2 for s, o in zip(scores, outcomes, strict=True)) / len(scores)


@dataclass(frozen=True)
class ReliabilityBin:
    low: float
    high: float
    count: int
    mean_score: float
    rate: float


def reliability_bins(
    scores: Sequence[float], outcomes: Sequence[bool], bins: int = 10
) -> list[ReliabilityBin]:
    """Per bin of score, how often the outcome held; empty bins are left out."""

    _same_length(scores, outcomes)
    _in_unit_interval(scores)
    if bins < 1:
        raise ValueError("bins must be at least 1.")
    grouped: dict[int, list[tuple[float, bool]]] = {}
    for score, outcome in zip(scores, outcomes, strict=True):
        grouped.setdefault(min(int(score * bins), bins - 1), []).append((score, outcome))
    return [
        ReliabilityBin(
            low=index / bins,
            high=(index + 1) / bins,
            count=len(items),
            mean_score=sum(s for s, _ in items) / len(items),
            rate=sum(o for _, o in items) / len(items),
        )
        for index, items in sorted(grouped.items())
    ]


def expected_calibration_error(
    scores: Sequence[float], outcomes: Sequence[bool], bins: int = 10
) -> float | None:
    """The count-weighted mean gap between a bin's mean score and its observed rate."""

    found = reliability_bins(scores, outcomes, bins)
    total = sum(item.count for item in found)
    if total == 0:
        return None
    return sum(item.count * abs(item.mean_score - item.rate) for item in found) / total


def accept_threshold(
    scores: Sequence[float],
    truth_passes: Sequence[bool],
    *,
    max_false_accept: float,
    min_accepted: int = 1,
) -> float | None:
    """The lowest score at which accepting keeps the upper bound on false accepts at the limit.

    A false accept is an item accepted whose truth is a failure. The bound is the Wilson upper
    limit of the false-accept share among the accepted items. The threshold is chosen on the data
    given, so it should be checked on items held out from it. None when no threshold qualifies.
    """

    _same_length(scores, truth_passes)
    _in_unit_interval(scores)
    if not 0 < max_false_accept < 1 or min_accepted < 1:
        raise ValueError("max_false_accept must be in (0, 1) and min_accepted at least 1.")
    for candidate in sorted(set(scores)):
        accepted = [ok for s, ok in zip(scores, truth_passes, strict=True) if s >= candidate]
        if len(accepted) < min_accepted:
            break
        wrong = sum(not ok for ok in accepted)
        if wilson_interval(wrong, len(accepted))[1] <= max_false_accept:
            return candidate
    return None


def _same_length(first: Sequence[object], second: Sequence[object]) -> None:
    if len(first) != len(second):
        raise ValueError(
            f"Both sequences need the same number of items, got {len(first)} and {len(second)}."
        )


def _in_unit_interval(scores: Sequence[float]) -> None:
    bad = [item for item in scores if not 0.0 <= item <= 1.0]
    if bad:
        raise ValueError(f"Scores must be probabilities in [0, 1]; got {bad[0]}.")
