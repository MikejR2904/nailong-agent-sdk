# Copyright (c) 2026 David Michael Indraputra

"""Rank texts by the words of a question: rare words count more, and a long text gains nothing from
being long (BM25). The project state, the wiki and the search over earlier conversations use it."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping

_WORD = re.compile(r"\w+")
_PART = re.compile(r"[a-z]+|\d+")
SATURATION = 1.2
LENGTH_WEIGHT = 0.75


def words(text: str) -> list[str]:
    """The words of a text in lower case, without a plural s; ``run_id`` also counts as its
    parts."""

    found = []
    for word in _WORD.findall(text.lower()):
        parts = _PART.findall(word)
        for item in [word, *(parts if len(parts) > 1 else [])]:
            if len(item) > 1:
                plural = len(item) > 3 and item.endswith("s") and not item.endswith("ss")
                found.append(item[:-1] if plural else item)
    return found


def rank(query: str, texts: Mapping[str, str]) -> list[tuple[str, float]]:
    """The keys of the texts that share a word with the query, the best first, with their score."""

    asked = set(words(query))
    counts = {key: Counter(words(text)) for key, text in texts.items()}
    if not asked or not counts:
        return []
    average = sum(count.total() for count in counts.values()) / len(counts) or 1.0
    holding = {word: sum(word in count for count in counts.values()) for word in asked}
    scored = []
    for key, count in counts.items():
        length = 1 - LENGTH_WEIGHT + LENGTH_WEIGHT * count.total() / average
        score = 0.0
        for word in asked & count.keys():
            rarity = math.log(1 + (len(counts) - holding[word] + 0.5) / (holding[word] + 0.5))
            score += rarity * count[word] * (SATURATION + 1) / (count[word] + SATURATION * length)
        if score > 0:
            scored.append((key, round(score, 3)))
    return sorted(scored, key=lambda item: (-item[1], item[0]))


def best_passage(query: str, text: str, size: int) -> str:
    """The part of a text, as it is written, that answers the query best."""

    if len(text) <= size:
        return text
    step = max(1, size // 2)
    windows = {f"{start:09d}": text[start : start + size] for start in range(0, len(text), step)}
    ranked = rank(query, windows)
    start = int(ranked[0][0]) if ranked else 0
    end = min(len(text), start + size)
    return ("..." if start else "") + text[start:end] + ("..." if end < len(text) else "")


__all__ = ["best_passage", "rank", "words"]
