# Copyright (c) 2026 David Michael Indraputra

"""How a finding is compared with another finding and with a declaration, in layers.

The comparison is on plain values so it can be fitted and tested apart from the audit: a finding is
a ``Features`` (its key words, the canonical value it states if any, the atom and the slot it sits
in), a declaration is its text. Two findings are the same choice when they state one value, or sit
in one atom and share enough words, or share more words when the atoms differ or are unknown. A
declaration covers a finding when it holds the value, or names the finding's slot and shares fewer
words, or shares enough words; and it conflicts with a finding when it names the slot but states a
different value of the same kind.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import Field

from ..foundations.contracts import StrictModel
from .typed_values import extract_values

_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = frozenset(
    "the and for that with this from are was were not but can will has have its into than then "
    "when what which who how all any each one use used using http https www com org".split()
)
_SUFFIXES = ("ing", "ed", "es", "s", "ly")


class MatchThresholds(StrictModel):
    """The shares of words two texts must have in common, by the evidence available.

    ``same_atom`` and ``cross_atom`` group two findings, and ``coverage`` lets a declaration cover
    a finding. ``slot_aligned`` replaces ``coverage`` when the declaration also names the slot the
    finding sits in. Each is the share of the shorter side's words found in the other.
    """

    same_atom: float = Field(default=0.4, gt=0, le=1)
    cross_atom: float = Field(default=0.6, gt=0, le=1)
    coverage: float = Field(default=0.5, gt=0, le=1)
    slot_aligned: float = Field(default=0.3, gt=0, le=1)


class Coverage(StrEnum):
    """What a declaration does with a finding."""

    COVERED = "covered"
    CONFLICT = "conflict"
    NONE = "none"


class Layer(StrEnum):
    """Which comparison decided: the value, the slot with a lower bar, or the words alone."""

    VALUE = "value"
    SLOT = "slot"
    WORDS = "words"
    NONE = "none"


class Verdict(StrictModel):
    """Whether a declaration covers a finding, by which comparison, and what it states instead."""

    coverage: Coverage
    layer: Layer
    declared_values: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class Features:
    """What is compared about one finding."""

    tokens: frozenset[str]
    canonical: str | None = None
    atom: str | None = None
    slot: str | None = None
    literal: str | None = None


def stem(word: str) -> str:
    """The word without a common ending or a silent final e, so inflected forms meet."""

    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    if word.endswith("e") and len(word) >= 4:
        return word[:-1]
    return word


def tokens(text: str) -> frozenset[str]:
    """The stemmed lower-case words of three or more characters that are not stop words."""

    return frozenset(stem(word) for word in _WORD.findall(text.lower()) if word not in _STOP)


def containment(first: frozenset[str] | set[str], second: frozenset[str] | set[str]) -> float:
    """The shared words as a share of the smaller set; 0 when either is empty."""

    if not first or not second:
        return 0.0
    return len(first & second) / min(len(first), len(second))


def similarity(first: Features, second: Features, thresholds: MatchThresholds) -> float:
    """How alike two findings are, 0 when they are not the same choice.

    The same canonical value is 1 whatever the atoms; two different values of a kind are 0. Findings
    in different atoms are 0. Otherwise the shared share of key words, if it reaches the bar for
    two findings in one atom, or the higher bar when either atom is unknown.
    """

    if first.canonical and second.canonical:
        return 1.0 if first.canonical == second.canonical else 0.0
    if first.atom and second.atom and first.atom != second.atom:
        return 0.0
    needed = (
        thresholds.same_atom if first.atom and first.atom == second.atom else thresholds.cross_atom
    )
    share = containment(first.tokens, second.tokens)
    return share if share >= needed else 0.0


def cluster(features: Sequence[Features], thresholds: MatchThresholds) -> list[list[int]]:
    """The indices of findings that are the same choice, as the connected sets of a graph that
    joins every pair with a similarity above 0.

    The sets do not depend on the order of the findings, each set is sorted and the sets are
    ordered by their first index. A chain of pairs joins a set, so two findings can share one
    without being alike when a third sits between them.
    """

    parent = list(range(len(features)))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i in range(len(features)):
        for j in range(i + 1, len(features)):
            if similarity(features[i], features[j], thresholds) > 0:
                low, high = sorted((root(i), root(j)))
                parent[high] = low
    sets: dict[int, list[int]] = {}
    for index in range(len(features)):
        sets.setdefault(root(index), []).append(index)
    return sorted(sets.values(), key=lambda members: members[0])


def judge(body: str, finding: Features, thresholds: MatchThresholds) -> Verdict:
    """Whether the text of a declaration (with its alternatives and consequence) covers a finding.

    Layers, in order: the value (the literal is in the text, or the text states the same canonical
    value), then a conflict (the text names the finding's slot and states values of the same kind,
    none of them the finding's), then the words with the lower ``slot_aligned`` bar if the slot is
    named, then the words with the ``coverage`` bar.
    """

    lowered = body.lower()
    stated = extract_values(body)
    keys = {item.key for item in stated}
    if finding.literal and finding.literal.lower() in lowered:
        return Verdict(coverage=Coverage.COVERED, layer=Layer.VALUE)
    if finding.canonical and finding.canonical in keys:
        return Verdict(coverage=Coverage.COVERED, layer=Layer.VALUE)
    body_tokens = tokens(body)
    named = (
        bool(finding.slot)
        and tokens(finding.slot or "") <= body_tokens
        and bool(tokens(finding.slot or ""))
    )
    if finding.canonical and named:
        kind = finding.canonical.split(":", 1)[0]
        others = sorted({item.key for item in stated if item.kind.value == kind})
        if others:
            return Verdict(coverage=Coverage.CONFLICT, layer=Layer.SLOT, declared_values=others)
    share = containment(finding.tokens, body_tokens)
    if named and share >= thresholds.slot_aligned:
        return Verdict(coverage=Coverage.COVERED, layer=Layer.SLOT)
    if share >= thresholds.coverage:
        return Verdict(coverage=Coverage.COVERED, layer=Layer.WORDS)
    return Verdict(coverage=Coverage.NONE, layer=Layer.NONE)
