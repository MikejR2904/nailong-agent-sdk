# Copyright (c) 2026 David Michael Indraputra

"""What an older turn of a session is reduced to: its conclusion and the thinking that led to it.

A turn may take pages to reach something that fits in a sentence. Once it is no longer one of the
last turns, the model is sent a note in its place: what was concluded, why, what was tried and ruled
out, what is still open and what the user asked for in their own words. A turn that left nothing of
use is noted as empty and takes almost no room. The turn itself stays in the session, so nothing is
lost by a note that misses something.

A note is written by a model, so ``checked_note`` holds it against the turn before it is kept.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from pydantic import Field

from ..foundations.contracts import StrictModel

NOTE_FIELD_CHARS = 500
NOTE_LIST_ITEMS = 6
NOTE_ITEM_CHARS = 240
_FIGURE = re.compile(r"\d+(?:[.,]\d+)*")


class TurnNote(StrictModel):
    """The use of one turn. All of it empty says that the turn left nothing worth keeping."""

    concluded: str = Field(
        default="", description="What was found, decided or done, with the names and figures."
    )
    because: str = Field(
        default="", description="The reasoning that led there, in one or two sentences."
    )
    ruled_out: list[str] = Field(
        default_factory=list,
        description="What was tried or considered and dropped, each with why.",
    )
    still_open: list[str] = Field(
        default_factory=list, description="What is unfinished, uncertain or waiting for an answer."
    )
    user_said: list[str] = Field(
        default_factory=list,
        description="Limits and wishes that still hold, copied word for word from the user.",
    )

    def __bool__(self) -> bool:
        return any(self.model_dump().values())

    def payload(self) -> dict[str, str | list[str]]:
        return {name: value for name, value in self.model_dump().items() if value}

    def text(self) -> str:
        lines = [self.concluded] if self.concluded else []
        if self.because:
            lines.append(f"Because: {self.because}")
        for label, items in (
            ("Ruled out", self.ruled_out),
            ("Still open", self.still_open),
            ("The user said", self.user_said),
        ):
            lines += [f"{label}: {item}" for item in items]
        return "\n".join(lines)


def checked_note(
    note: TurnNote, prompt: str, sources: Sequence[str], *, must_keep: Sequence[str] = ()
) -> TurnNote:
    """The note as it may be kept. A figure that is in none of ``sources`` raises ``ValueError``.
    A quotation the user did not write is left out, and ``must_keep`` is added to the quotations.
    Long fields are cut."""

    said = _flat(prompt)
    known = set(_FIGURE.findall(" ".join([prompt, *sources])))
    written = " ".join([note.concluded, note.because, *note.ruled_out, *note.still_open])
    strange = [item for item in dict.fromkeys(_FIGURE.findall(written)) if item not in known]
    if strange:
        raise ValueError(f"The note has figures that the turn does not: {', '.join(strange)}.")
    quoted = [item for item in note.user_said if _flat(item) and _flat(item) in said]
    return TurnNote(
        concluded=_cut(note.concluded, NOTE_FIELD_CHARS),
        because=_cut(note.because, NOTE_FIELD_CHARS),
        ruled_out=_items(note.ruled_out),
        still_open=_items(note.still_open),
        user_said=list(dict.fromkeys([*must_keep, *_items(quoted)])),
    )


def _items(values: Sequence[str]) -> list[str]:
    kept = [_cut(value, NOTE_ITEM_CHARS) for value in values if value.strip()]
    return kept[:NOTE_LIST_ITEMS]


def _cut(text: str, limit: int) -> str:
    clean = text.strip()
    return clean if len(clean) <= limit else f"{clean[:limit]}...(cut)"


def _flat(text: str) -> str:
    return " ".join(text.split()).casefold()
