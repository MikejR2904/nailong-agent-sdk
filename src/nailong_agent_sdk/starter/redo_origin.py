# Copyright (c) 2026 David Michael Indraputra

"""Suggest which earlier task a mistake came from, so a redo starts where it began.

The task a check blames is often only the last one that carried the mistake. When the check quotes
the wrong text, the earliest result that already holds it is the better place to start. The quote
is looked for in the answers of the earlier tasks, and then by ``Behind``, which can follow files
and tool results through the recorded evidence. A suggestion only starts a redo once the check,
asked about that task on its own, rejects it too.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

OriginVerdict = Literal["confirmed", "not confirmed", "undecided"]
Behind = Callable[[str, tuple[str, ...]], Iterable[str]]
MIN_QUOTE_CHARS = 3


@dataclass(frozen=True)
class OriginSuggestion:
    """``task`` is where the mistake seems to begin; ``verdict`` is what the check then said of it,
    with its own words in ``said``."""

    task: str
    seen_in: str
    reason: str
    verdict: OriginVerdict = "undecided"
    said: str | None = None


def usable_quotes(quotes: Iterable[str], request: str) -> tuple[str, ...]:
    """The quotes worth following: long enough, and not simply words of the request."""

    asked = _plain(request)
    kept = (" ".join(quote.split()) for quote in quotes)
    return tuple(
        dict.fromkeys(q for q in kept if len(q) >= MIN_QUOTE_CHARS and not _holds(asked, q))
    )


def suggest_origin(
    seen_in: str,
    quotes: tuple[str, ...],
    order: Sequence[str],
    answers: Mapping[str, str],
    runs: Mapping[str, str | None],
    behind: Behind | None,
) -> OriginSuggestion | None:
    """The earliest task before ``seen_in`` the quoted text leads to. ``order`` lists the tasks
    ``seen_in`` depends on, the earliest first, and ``runs`` the run of each task."""

    if not quotes:
        return None
    for name in order:
        plain = _plain(answers.get(name, ""))
        quote = next((item for item in quotes if _holds(plain, item)), None)
        if quote is not None:
            return OriginSuggestion(
                name, seen_in, f'the wrong text "{quote}" is already in the answer of "{name}"'
            )
    run_id = runs.get(seen_in)
    if behind is None or run_id is None:
        return None
    found = set(behind(run_id, quotes))
    for name in order:
        if runs.get(name) in found:
            return OriginSuggestion(
                name, seen_in, f'the recorded evidence leads from the wrong text back to "{name}"'
            )
    return None


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


def _holds(plain: str, quote: str) -> bool:
    """Whether the text has the quote as whole words, so "10" is not found in "100"."""

    return re.search(rf"(?<!\w){re.escape(quote.casefold())}(?!\w)", plain) is not None
