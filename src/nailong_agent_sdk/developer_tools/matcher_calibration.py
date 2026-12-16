# Copyright (c) 2026 David Michael Indraputra

"""Fit the audit's word-share thresholds to pairs of texts a person or a specification labelled.

The audit matches two texts when the share of the shorter one's words found in the other reaches a
bar. The bars were chosen by hand. Here each bar is chosen from labelled pairs, with the counts at
every candidate value and a Wilson bound on precision, and the result is kept as a record whose
digest the audit reports, so a number from the audit says which thresholds produced it.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash
from ..foundations.proportions import wilson_interval
from .assumption_bench import BenchSpec, TaskResult, covers
from .assumption_match import MatchThresholds, containment, tokens

MATCHER_CALIBRATION_SCHEMA = "agent-sdk-matcher-calibration-v1"
DEFAULT_GRID = tuple(round(0.1 + 0.05 * step, 2) for step in range(19))
MIN_PER_CLASS = 20


class MatchKind(StrEnum):
    """Which threshold a pair informs."""

    COVERAGE = "coverage"
    SLOT_ALIGNED = "slot_aligned"
    GROUPING_SAME_ATOM = "same_atom"
    GROUPING_CROSS_ATOM = "cross_atom"


class LabelledPair(StrictModel):
    """Two texts and whether a person (or the specification) says they are about the same choice."""

    kind: MatchKind
    left: str = Field(min_length=1)
    right: str = Field(min_length=1)
    same: bool


class ThresholdPoint(StrictModel):
    """The counts and rates if a threshold were set at ``threshold``."""

    threshold: float
    true_positives: int = Field(ge=0)
    false_positives: int = Field(ge=0)
    false_negatives: int = Field(ge=0)
    true_negatives: int = Field(ge=0)
    precision: float | None = None
    precision_low: float | None = None
    recall: float | None = None
    f1: float | None = None


class KindCalibration(StrictModel):
    """What the pairs of one kind say about its threshold."""

    kind: MatchKind
    positives: int = Field(ge=0)
    negatives: int = Field(ge=0)
    sufficient: bool
    chosen: float | None = None
    points: list[ThresholdPoint] = Field(default_factory=list)
    note: str


class MatcherCalibration(StrictModel):
    """The thresholds to use and the evidence for each, sealed by a digest."""

    schema_version: str = MATCHER_CALIBRATION_SCHEMA
    source: str | None = None
    thresholds: MatchThresholds
    kinds: list[KindCalibration]
    min_precision: float | None = None
    digest: str = Field(min_length=64, max_length=64)

    @staticmethod
    def seal(
        thresholds: MatchThresholds,
        kinds: list[KindCalibration],
        *,
        source: str | None,
        min_precision: float | None,
    ) -> MatcherCalibration:
        body = {
            "schema_version": MATCHER_CALIBRATION_SCHEMA,
            "source": source,
            "thresholds": thresholds.model_dump(mode="json"),
            "kinds": [item.model_dump(mode="json") for item in kinds],
            "min_precision": min_precision,
        }
        return MatcherCalibration(
            source=source,
            thresholds=thresholds,
            kinds=kinds,
            min_precision=min_precision,
            digest=canonical_hash(body),
        )

    def verified(self) -> MatcherCalibration:
        """This record, or ``ValueError`` if its content no longer hashes to its digest."""

        again = MatcherCalibration.seal(
            self.thresholds, self.kinds, source=self.source, min_precision=self.min_precision
        )
        if again.digest != self.digest:
            raise ValueError(
                f"The matcher calibration records digest {self.digest[:12]} but its content "
                f"hashes to {again.digest[:12]}: it was altered after it was made."
            )
        return self


def calibrate_matcher(
    pairs: Sequence[LabelledPair],
    *,
    base: MatchThresholds | None = None,
    min_precision: float | None = None,
    grid: Sequence[float] = DEFAULT_GRID,
    min_per_class: int = MIN_PER_CLASS,
    source: str | None = None,
) -> MatcherCalibration:
    """Choose each threshold the pairs speak to, leaving the others as in ``base``.

    A pair is predicted the same when the share of the shorter text's words found in the other
    reaches the threshold. Without ``min_precision`` the threshold with the best F1 is chosen (the
    higher one on a tie); with it, the threshold with the best recall among those whose precision
    is at least that, and none if no threshold reaches it. A kind with fewer than
    ``min_per_class`` same pairs or different pairs is left at its base value and says so.
    """

    if min_precision is not None and not 0 < min_precision <= 1:
        raise ValueError("min_precision must be in (0, 1].")
    if not grid or any(not 0 < value <= 1 for value in grid):
        raise ValueError("Every grid value must be in (0, 1].")
    current = base or MatchThresholds()
    chosen: dict[str, float] = {}
    kinds: list[KindCalibration] = []
    for kind in MatchKind:
        scored = [
            (containment(tokens(item.left), tokens(item.right)), item.same)
            for item in pairs
            if item.kind is kind
        ]
        if not scored:
            continue
        result = _calibrate_kind(kind, scored, sorted(set(grid)), min_precision, min_per_class)
        kinds.append(result)
        if result.chosen is not None:
            chosen[kind.value] = result.chosen
    return MatcherCalibration.seal(
        current.model_copy(update=chosen), kinds, source=source, min_precision=min_precision
    )


def pairs_from_bench(spec: BenchSpec, results: Sequence[TaskResult]) -> list[LabelledPair]:
    """Labelled pairs from the results of a benchmark whose facts have markers.

    Within a run's results a declaration and a finding are the same when some fact's markers
    appear in both, different when each names a fact and no fact is in both, and left out when
    either names none. Two findings are labelled the same way. The labels are the markers', so
    the pairs measure the matcher against the specification author's words; pairs a person
    labelled are a better reference.
    """

    def facts(text: str) -> set[str]:
        return {item.id for item in spec.facts if covers(item, [text])}

    labelled: list[LabelledPair] = []
    for result in results:
        for declared in result.declared:
            for found in result.found:
                same = _compare(facts(declared), facts(found))
                if same is not None:
                    labelled.append(
                        LabelledPair(kind=MatchKind.COVERAGE, left=declared, right=found, same=same)
                    )
        for index, first in enumerate(result.found):
            for second in result.found[index + 1 :]:
                same = _compare(facts(first), facts(second))
                if same is not None:
                    labelled.append(
                        LabelledPair(
                            kind=MatchKind.GROUPING_CROSS_ATOM,
                            left=first,
                            right=second,
                            same=same,
                        )
                    )
    return labelled


def _compare(first: set[str], second: set[str]) -> bool | None:
    if not first or not second:
        return None
    return bool(first & second)


def _calibrate_kind(
    kind: MatchKind,
    scored: list[tuple[float, bool]],
    grid: list[float],
    min_precision: float | None,
    min_per_class: int,
) -> KindCalibration:
    positives = sum(same for _, same in scored)
    negatives = len(scored) - positives
    points = [_point(value, scored) for value in grid]
    if positives < min_per_class or negatives < min_per_class:
        return KindCalibration(
            kind=kind,
            positives=positives,
            negatives=negatives,
            sufficient=False,
            points=points,
            note=f"{positives} same and {negatives} different pairs; at least {min_per_class} of "
            "each are needed, so the threshold is left as it was.",
        )
    if min_precision is None:
        best = max(points, key=lambda item: (item.f1 or 0.0, item.threshold))
        note = f"The best F1 of {best.f1:.3f}" if best.f1 is not None else "No pair is matched"
    else:
        eligible = [item for item in points if (item.precision or 0.0) >= min_precision]
        if not eligible:
            top = max((item.precision or 0.0) for item in points)
            return KindCalibration(
                kind=kind,
                positives=positives,
                negatives=negatives,
                sufficient=True,
                points=points,
                note=f"No threshold reaches a precision of {min_precision}; the best is "
                f"{top:.3f}, so the threshold is left as it was.",
            )
        best = max(eligible, key=lambda item: (item.recall or 0.0, item.threshold))
        note = f"The best recall among thresholds with precision at least {min_precision}"
    return KindCalibration(
        kind=kind,
        positives=positives,
        negatives=negatives,
        sufficient=True,
        chosen=best.threshold,
        points=points,
        note=f"{note}, at {best.threshold}.",
    )


def _point(threshold: float, scored: list[tuple[float, bool]]) -> ThresholdPoint:
    tp = sum(share >= threshold and same for share, same in scored)
    fp = sum(share >= threshold and not same for share, same in scored)
    fn = sum(share < threshold and same for share, same in scored)
    tn = len(scored) - tp - fp - fn
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None
    low = wilson_interval(tp, tp + fp)[0] if tp + fp else None
    return ThresholdPoint(
        threshold=threshold,
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        true_negatives=tn,
        precision=precision,
        precision_low=low,
        recall=recall,
        f1=f1,
    )
