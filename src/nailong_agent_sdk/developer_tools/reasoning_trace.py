# Copyright (c) 2026 David Michael Indraputra

"""Read the reasoning a run recorded, and find where a piece of text first entered it.

``record_model_turns`` stores, for each turn, the reasoning the provider reported beside the
request and the response. This module reads it back (``show_reasoning``) and answers one question
the record can settle without judging the reasoning: where did this text first appear, in what the
model was shown, in what it reasoned or in what it answered (``locate_text``). A value that first
appears in the model's own reasoning or answer, and in nothing it had been shown, was introduced by
the model; one that was shown first came from an input, and the report names which. Reading only.

Reasoning is the provider's report of the model's work. It is not shown to be the computation that
produced the answer, so nothing here treats a statement in it as true, and a turn with no
reasoning is reported as such rather than as a clean turn.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from ..agent.model_recording import ModelTurnEnvelope, ModelTurnStore, ReasoningPruned
from ..agent.model_replay import recorded_envelopes, recorded_prunes
from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_json

REASONING_REPORT_SCHEMA_VERSION = "agent-sdk-reasoning-report-v1"
TEXT_ORIGIN_SCHEMA_VERSION = "agent-sdk-text-origin-v1"
MAX_EXCERPT_CHARS = 240
MAX_HITS = 50
MAX_REF_EXCERPT_CHARS = 400
MAX_REFS_PER_REPORT = 50
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


class ReasoningState(StrEnum):
    REPORTED = "reported"
    OPAQUE = "opaque"
    NOT_RECORDED = "not-recorded"
    BODY_MISSING = "body-missing"
    BODY_ALTERED = "body-altered"
    PRUNED = "pruned"


class TurnReasoning(StrictModel):
    """What the record holds about the reasoning of one turn."""

    turn: int = Field(ge=1)
    state: ReasoningState
    sha256: str | None = None
    provider_field: str | None = None
    chars: int | None = Field(default=None, ge=0)
    tokens: int | None = Field(default=None, ge=0)
    withheld_blocks: int = Field(default=0, ge=0)
    text: str | None = None
    excerpt: str | None = None
    note: str | None = None


class ReasoningReport(StrictModel):
    schema_version: str = REASONING_REPORT_SCHEMA_VERSION
    run_id: str
    turns: list[TurnReasoning] = Field(default_factory=list)
    recorded_turns: int = Field(ge=0)
    summary: str


def show_reasoning(
    run_root: Path, run_id: str, *, turn: int | None = None, include_text: bool = True
) -> ReasoningReport:
    """The reasoning recorded for a run, or for one turn of it, reading only.

    A turn with no reasoning is reported with the reason the record gives: the envelope names
    none (the provider reported none, or recording was off), the body was removed, or the body no
    longer hashes to its name.
    """

    envelopes = [
        item for item in recorded_envelopes(run_root, run_id) if turn is None or item.turn == turn
    ]
    store = ModelTurnStore(run_root, read_only=True)
    prunes = recorded_prunes(run_root, run_id)
    turns = [_turn_reasoning(store, item, include_text, prunes) for item in envelopes]
    held = sum(item.state in {ReasoningState.REPORTED, ReasoningState.OPAQUE} for item in turns)
    return ReasoningReport(
        run_id=run_id,
        turns=turns,
        recorded_turns=held,
        summary=_report_summary(run_id, turn, turns, held),
    )


def _turn_reasoning(
    store: ModelTurnStore,
    envelope: ModelTurnEnvelope,
    include_text: bool,
    prunes: dict[int, ReasoningPruned] | None = None,
) -> TurnReasoning:
    if envelope.reasoning_sha256 is None:
        return TurnReasoning(
            turn=envelope.turn,
            state=ReasoningState.NOT_RECORDED,
            note="The envelope names no reasoning: the provider reported none for this turn or "
            "reasoning was not recorded.",
        )
    try:
        body = store.get(envelope.reasoning_sha256)
    except ValueError as error:
        missing = "No model-turn body" in str(error)
        marker = (prunes or {}).get(envelope.turn)
        if missing and marker is not None and marker.reasoning_sha256 == envelope.reasoning_sha256:
            return TurnReasoning(
                turn=envelope.turn,
                state=ReasoningState.PRUNED,
                sha256=envelope.reasoning_sha256,
                chars=marker.reasoning_chars,
                excerpt=marker.excerpt,
                note="Retention removed this reasoning and the ledger records it; the excerpt is "
                "its opening.",
            )
        return TurnReasoning(
            turn=envelope.turn,
            state=ReasoningState.BODY_MISSING if missing else ReasoningState.BODY_ALTERED,
            sha256=envelope.reasoning_sha256,
            note=str(error),
        )
    text = str(body.get("text", ""))
    return TurnReasoning(
        turn=envelope.turn,
        state=ReasoningState.OPAQUE if body.get("kind") == "opaque" else ReasoningState.REPORTED,
        sha256=envelope.reasoning_sha256,
        provider_field=body.get("provider_field") or None,
        chars=len(text),
        tokens=body.get("tokens"),
        withheld_blocks=int(body.get("withheld") or 0),
        text=text if include_text else None,
        note="The provider counted reasoning but returned no text."
        if body.get("kind") == "opaque"
        else None,
    )


def _report_summary(run_id: str, turn: int | None, turns: list[TurnReasoning], held: int) -> str:
    if not turns:
        which = "" if turn is None else f" for turn {turn}"
        return f'Run "{run_id}": no recorded model turn{which}.'
    pruned = sum(item.state is ReasoningState.PRUNED for item in turns)
    removed = f"; {pruned} more were pruned by retention" if pruned else ""
    return f'Run "{run_id}": {held} of {len(turns)} turn(s) carry recorded reasoning{removed}.'


class ReasoningRef(StrictModel):
    """A bounded pointer to the reasoning of one turn, to sit beside a finding.

    The excerpt is chosen without a model: the sentences of the reasoning that mention one of the
    terms asked for (a tool, a path, an id), in order, up to a character budget, or its opening
    when none does. ``chars`` and ``sha256`` name the whole; ``show-reasoning --turn`` prints it.
    """

    turn: int = Field(ge=1)
    state: ReasoningState
    sha256: str | None = None
    chars: int | None = Field(default=None, ge=0)
    tokens: int | None = Field(default=None, ge=0)
    excerpt: str | None = None
    excerpt_basis: Literal["mentions", "opening"] | None = None
    truncated: bool = False
    note: str | None = None


def excerpt_of(
    text: str, terms: Sequence[str], budget: int = MAX_REF_EXCERPT_CHARS
) -> tuple[str, Literal["mentions", "opening"], bool]:
    """The part of ``text`` to show: the sentences that mention a term, else the opening.

    Returns the excerpt, why it was chosen and whether anything was left out.
    """

    pieces = [piece.strip() for piece in _SENTENCE.split(text) if piece.strip()]
    wanted = [term for term in dict.fromkeys(terms) if term]
    chosen = [piece for piece in pieces if any(term in piece for term in wanted)]
    basis: Literal["mentions", "opening"] = "mentions" if chosen else "opening"
    source = chosen or pieces
    kept: list[str] = []
    used = 0
    clipped = False
    for piece in source:
        cost = len(piece) + (3 if kept else 0)
        if used + cost > budget:
            if not kept:
                kept.append(piece[: max(budget - 1, 1)].rstrip() + "…")
                clipped = True
            break
        kept.append(piece)
        used += cost
    return " … ".join(kept), basis, clipped or len(kept) < len(source)


class ReasoningLookup:
    """Reads the reasoning of a run root's recorded turns for the reports that cite it.

    Nothing is read until asked, a run is read once, and a run with no recorded turn yields
    nothing, so a report built without recording carries no empty references.
    """

    def __init__(self, run_root: Path) -> None:
        self._run_root = run_root
        self._runs: dict[str, dict[int, ModelTurnEnvelope]] = {}
        self._calls: dict[str, dict[str, int]] = {}
        self._prunes: dict[str, dict[int, ReasoningPruned]] = {}
        self._store: ModelTurnStore | None = None
        self.cited = 0

    def for_turn(
        self,
        run_id: str,
        turn: int | None,
        terms: Sequence[str] = (),
        budget: int = MAX_REF_EXCERPT_CHARS,
    ) -> ReasoningRef | None:
        """The reasoning ref of a turn of a run, or None when that turn was not recorded."""

        if turn is None:
            return None
        envelope = self._envelopes(run_id).get(turn)
        if envelope is None:
            return None
        found = _turn_reasoning(self._reader(), envelope, True, self._pruned(run_id))
        excerpt = basis = None
        truncated = False
        if found.text:
            excerpt, basis, truncated = excerpt_of(found.text, terms, budget)
        elif found.state is ReasoningState.PRUNED and found.excerpt:
            excerpt, basis, truncated = found.excerpt, "opening", True
        self.cited += 1
        return ReasoningRef(
            turn=turn,
            state=found.state,
            sha256=found.sha256,
            chars=found.chars,
            tokens=found.tokens,
            excerpt=excerpt,
            excerpt_basis=basis,
            truncated=truncated,
            note=found.note,
        )

    def for_call(
        self,
        run_id: str,
        call_id: str | None,
        terms: Sequence[str] = (),
        budget: int = MAX_REF_EXCERPT_CHARS,
    ) -> ReasoningRef | None:
        """The reasoning ref of the turn that issued a call, or None when no recorded turn did."""

        if call_id is None:
            return None
        return self.for_turn(run_id, self._call_turns(run_id).get(call_id), terms, budget)

    def has_record(self, run_id: str) -> bool:
        return bool(self._envelopes(run_id))

    def _reader(self) -> ModelTurnStore:
        if self._store is None:
            self._store = ModelTurnStore(self._run_root, read_only=True)
        return self._store

    def _pruned(self, run_id: str) -> dict[int, ReasoningPruned]:
        if run_id not in self._prunes:
            try:
                self._prunes[run_id] = recorded_prunes(self._run_root, run_id)
            except (OSError, ValueError):
                self._prunes[run_id] = {}
        return self._prunes[run_id]

    def _envelopes(self, run_id: str) -> dict[int, ModelTurnEnvelope]:
        if run_id not in self._runs:
            try:
                recorded = recorded_envelopes(self._run_root, run_id)
            except (OSError, ValueError):
                recorded = []
            self._runs[run_id] = {item.turn: item for item in recorded}
        return self._runs[run_id]

    def _call_turns(self, run_id: str) -> dict[str, int]:
        if run_id not in self._calls:
            found: dict[str, int] = {}
            for turn, envelope in self._envelopes(run_id).items():
                try:
                    response = self._reader().get(envelope.response_sha256)
                except ValueError:
                    continue
                body = response.get("turn") if isinstance(response, dict) else None
                for call_id in _call_ids(body):
                    found.setdefault(call_id, turn)
            self._calls[run_id] = found
        return self._calls[run_id]


def _call_ids(turn: Any) -> list[str]:
    if not isinstance(turn, dict):
        return []
    calls = [turn["call"]] if isinstance(turn.get("call"), dict) else turn.get("calls") or []
    return [
        item["id"] for item in calls if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]


class TextVenue(StrEnum):
    SHOWN = "shown"
    REASONED = "reasoned"
    ANSWERED = "answered"


class TextHit(StrictModel):
    """One place the text occurs: the turn, the venue and where in it."""

    turn: int = Field(ge=1)
    venue: TextVenue
    where: str
    excerpt: str


class TextOriginVerdict(StrEnum):
    SHOWN_FIRST = "shown-first"
    INTRODUCED_BY_MODEL = "introduced-by-model"
    NOT_FOUND = "not-found"


class TextOrigin(StrictModel):
    """Where a text first entered the run.

    ``shown-first``: it was in a request before the model used it; ``where`` names the part of
    the request. ``introduced-by-model``: the first place it occurs is the model's own reasoning
    or answer, and it was in no request up to and including that turn. ``complete`` is false when
    a turn before the first occurrence has no recorded reasoning, since the model may have
    reasoned it there.
    """

    schema_version: str = TEXT_ORIGIN_SCHEMA_VERSION
    run_id: str
    needle: str
    verdict: TextOriginVerdict
    complete: bool
    first: TextHit | None = None
    hits: list[TextHit] = Field(default_factory=list)
    turns_without_reasoning: list[int] = Field(default_factory=list)
    summary: str


def locate_text(run_root: Path, run_id: str, needle: str) -> TextOrigin:
    """Find where ``needle`` first occurs in what the model was shown, what it reasoned and what
    it answered, turn by turn; a case-sensitive substring search over the recorded bodies."""

    if not needle:
        raise ValueError("locate_text needs a non-empty text to look for.")
    store = ModelTurnStore(run_root, read_only=True)
    hits: list[TextHit] = []
    unreasoned: list[int] = []
    prunes = recorded_prunes(run_root, run_id)
    for envelope in recorded_envelopes(run_root, run_id):
        hits.extend(_request_hits(store, envelope, needle))
        reasoning = _turn_reasoning(store, envelope, True, prunes)
        if reasoning.state is ReasoningState.REPORTED and reasoning.text is not None:
            hits.extend(
                _text_hits(envelope.turn, TextVenue.REASONED, "reasoning", reasoning.text, needle)
            )
        elif reasoning.state is not ReasoningState.OPAQUE:
            unreasoned.append(envelope.turn)
        hits.extend(_answer_hits(store, envelope, needle))
    hits.sort(key=lambda item: (item.turn, _VENUE_ORDER[item.venue]))
    first = hits[0] if hits else None
    verdict = _verdict(first)
    complete = first is None or all(turn >= first.turn for turn in unreasoned)
    return TextOrigin(
        run_id=run_id,
        needle=needle,
        verdict=verdict,
        complete=complete if verdict is not TextOriginVerdict.NOT_FOUND else not unreasoned,
        first=first,
        hits=hits[:MAX_HITS],
        turns_without_reasoning=unreasoned,
        summary=_origin_summary(run_id, needle, verdict, first, unreasoned),
    )


_VENUE_ORDER = {TextVenue.SHOWN: 0, TextVenue.REASONED: 1, TextVenue.ANSWERED: 2}


def _verdict(first: TextHit | None) -> TextOriginVerdict:
    if first is None:
        return TextOriginVerdict.NOT_FOUND
    if first.venue is TextVenue.SHOWN:
        return TextOriginVerdict.SHOWN_FIRST
    return TextOriginVerdict.INTRODUCED_BY_MODEL


def _request_hits(store: ModelTurnStore, envelope: ModelTurnEnvelope, needle: str) -> list[TextHit]:
    try:
        request = store.get_request(envelope.request_manifest_sha256)
    except ValueError:
        return []
    found: list[TextHit] = []
    for key, value in request.items():
        if key == "observations" and isinstance(value, list):
            for item in value:
                label = _observation_label(item)
                found.extend(
                    _text_hits(
                        envelope.turn, TextVenue.SHOWN, f"observations/{label}", item, needle
                    )
                )
        else:
            found.extend(_text_hits(envelope.turn, TextVenue.SHOWN, key, value, needle))
    return found


def _observation_label(item: Any) -> str:
    if isinstance(item, dict):
        call = item.get("tool_call_id")
        name = item.get("tool_name")
        if isinstance(call, str):
            return f"{call}({name})" if isinstance(name, str) else call
    return "?"


def _answer_hits(store: ModelTurnStore, envelope: ModelTurnEnvelope, needle: str) -> list[TextHit]:
    try:
        response = store.get(envelope.response_sha256)
    except ValueError:
        return []
    turn = response.get("turn") if isinstance(response, dict) else None
    return _text_hits(envelope.turn, TextVenue.ANSWERED, "turn", turn, needle)


def _text_hits(turn: int, venue: TextVenue, where: str, value: Any, needle: str) -> list[TextHit]:
    text = value if isinstance(value, str) else canonical_json(value)
    index = text.find(needle)
    if index < 0:
        return []
    start = max(0, index - MAX_EXCERPT_CHARS // 2)
    excerpt = text[start : index + len(needle) + MAX_EXCERPT_CHARS // 2]
    return [TextHit(turn=turn, venue=venue, where=where, excerpt=excerpt)]


def _origin_summary(
    run_id: str,
    needle: str,
    verdict: TextOriginVerdict,
    first: TextHit | None,
    unreasoned: list[int],
) -> str:
    shown = needle if len(needle) <= 60 else needle[:57] + "..."
    if first is None:
        return f'Run "{run_id}": "{shown}" occurs in no recorded request, reasoning or answer.'
    caveat = ""
    earlier = [turn for turn in unreasoned if turn < first.turn]
    if earlier:
        caveat = (
            f" Turn(s) {earlier} before it have no recorded reasoning, so the model may have "
            "reasoned it there."
        )
    if verdict is TextOriginVerdict.SHOWN_FIRST:
        return (
            f'Run "{run_id}": "{shown}" was first shown to the model at turn {first.turn} '
            f"({first.where}).{caveat}"
        )
    return (
        f'Run "{run_id}": "{shown}" first occurs at turn {first.turn} in the model\'s '
        f"{first.venue.value} text and in nothing it had been shown up to then.{caveat}"
    )
