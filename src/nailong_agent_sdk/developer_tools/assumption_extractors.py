# Copyright (c) 2026 David Michael Indraputra

"""Two more extractors for the assumption audit: one that reads the shape of the output, and one
that reads what the agent said while deciding.

The value extractor sees what is written. These see what is added and what was weighed: a field
or column the request never mentions, and a sentence of the agent's own recorded reasoning that
says it is assuming, defaulting or guessing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from ..tools.requirement_support import Atom
from .assumption_audit import Candidate
from .assumption_match import tokens
from .reasoning_trace import ReasoningState, show_reasoning
from .typed_values import extract_values, slot_of

MAX_CUE_CHARS = 300
_CUE = re.compile(
    r"\b(?:"
    r"i(?:'ll|\s+will|'m going to|\s+am going to)\s+(?:assume|go with|pick|choose|default|just)"
    r"|assum(?:e|es|ed|ing|ption)\b"
    r"|by default|defaults? to|not specified|isn't specified|is not specified"
    r"|(?:does not|doesn't|did not|didn't)\s+(?:say|specify|state|mention|tell)"
    r"|unclear|ambiguous|arbitrar(?:y|ily)|for simplicity|no way to know|guess(?:ing)?"
    r")",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


class StructuralExtractor:
    """Finds fields and columns the output adds that neither the request nor anything the agent
    was given mentions.

    A field, a column or a key is a choice about the shape of the answer. It is listed when no
    word of its name, and no value it holds, is in the request or the given texts. One finding is
    made for each name in each artifact, with how many more atoms carry it, so a column of a
    hundred rows is one choice. A name with no word of three letters (an array index) is not
    examined. A generic name that nobody would write down still appears, so this finds candidates
    for a person, not assumptions.
    """

    def __init__(self, *, name: str = "structure", family: str | None = None) -> None:
        self.name = name
        self.family = family or name

    def extract(
        self, request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]
    ) -> list[Candidate]:
        context = "\n".join([request_text, *given])
        words = tokens(context)
        known = {item.key for item in extract_values(context)}
        found: list[Candidate] = []
        for path, atoms in artifacts.items():
            seen: dict[str, list[Atom]] = {}
            for atom in atoms:
                slot = slot_of(atom.atom_id)
                if slot is not None:
                    seen.setdefault(slot, []).append(atom)
            for slot, items in seen.items():
                name_words = tokens(slot)
                if not name_words or name_words & words:
                    continue
                if any(
                    tokens(item.text) & words or {v.key for v in extract_values(item.text)} & known
                    for item in items
                ):
                    continue
                first = items[0]
                more = f" (and {len(items) - 1} more)" if len(items) > 1 else ""
                found.append(
                    Candidate(
                        statement=f'The output has "{slot}" with value "{first.text[:60]}"{more}, '
                        "a name and value that neither the request nor anything the agent was "
                        "given mentions.",
                        extractor=self.name,
                        kind="structure",
                        atom=f"{path}#{first.atom_id}",
                        slot=slot,
                    )
                )
        return found


class ReasoningCueExtractor:
    """Finds sentences of the agent's recorded reasoning where it says it is assuming, defaulting,
    guessing or that the request does not say.

    The sentences come from the reasoning a run recorded (``from_run``) or are passed in. The
    finding is the agent's own words, so it is evidence of a choice weighed, not of what the
    output holds; it belongs to the family ``agent-reasoning``, which is the agent's own account
    and not independent of what it declared.
    """

    def __init__(
        self,
        passages: Sequence[tuple[int, str]],
        *,
        name: str = "reasoning-cues",
        family: str = "agent-reasoning",
    ) -> None:
        self.name = name
        self.family = family
        self._passages = list(passages)

    @classmethod
    def from_run(
        cls, run_root: Path, run_id: str, *, name: str = "reasoning-cues"
    ) -> ReasoningCueExtractor:
        """The extractor over the reasoning a run recorded; turns with none are skipped."""

        report = show_reasoning(Path(run_root), run_id, include_text=True)
        passages = [
            (item.turn, item.text)
            for item in report.turns
            if item.state is ReasoningState.REPORTED and item.text
        ]
        return cls(passages, name=name)

    def extract(
        self, request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]
    ) -> list[Candidate]:
        found: list[Candidate] = []
        seen: set[str] = set()
        for turn, text in self._passages:
            for sentence in _SENTENCE.split(text):
                clean = " ".join(sentence.split())
                if not clean or not _CUE.search(clean) or clean.lower() in seen:
                    continue
                seen.add(clean.lower())
                found.append(
                    Candidate(
                        statement=f"In its reasoning at turn {turn} the agent says: "
                        f'"{clean[:MAX_CUE_CHARS]}"',
                        extractor=self.name,
                        kind="reasoning",
                    )
                )
        return found
