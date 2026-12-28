# Copyright (c) 2026 David Michael Indraputra

"""Hold an explanation of a failure against the run it explains.

Whoever explains a failure, a model or a person, puts it as a ``CauseClaim``: the turn, the words in
it that were wrong, what should have been done, the words of the result that came out wrong, and
quotes that show it. ``check_cause`` reads the recorded turns and says which parts hold. Did that
turn write those words? Was it the first to, or had an earlier turn handed them over? Is every quote
where the claim says? Do values lead from the mistake to the result? ``cause_feedback`` puts what
did not hold into words for whoever weighs the explanation. Sending them back to a model for a
second try did not give better reasons on 30 real failures.

A supported claim is one the records do not contradict. It is not proof that the turn caused the
failure: for that, change the turn and run again with ``assess_replay_repair``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field

from ..agent.model_recording import ModelTurnStore
from ..agent.model_replay import recorded_envelopes
from ..foundations.contracts import StrictModel

SHORTEST_QUOTE = 3
_SHOWN = (
    "task",
    "prompt",
    "observations",
    "episodes",
    "compacted_episodes",
    "semantic_summaries",
    "project_state",
)
_PLAIN = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "*": None, "`": None})
_VALUE = re.compile(
    r"https?://[^\s\"'<>)\]]+|[^\W_][\w.\-/]*\d[\w.\-/]*|\d|[A-Z][a-z]+(?: [A-Z][a-z]+)+"
)


class CausePart(StrEnum):
    WRITTEN = "written"
    FIRST = "first"
    EVIDENCE = "evidence"
    KNOWABLE = "knowable"
    RESULT = "result"
    REACHES = "reaches"


class CauseStatus(StrEnum):
    SUPPORTED = "supported"
    INCOMPLETE = "incomplete"
    HANDED_OVER = "handed-over"
    CONTRADICTED = "contradicted"


class CauseEvidence(StrictModel):
    """Words that stand in what turn ``turn`` was shown, wrote or got back, and what they show."""

    turn: int = Field(ge=1)
    text: str = Field(min_length=SHORTEST_QUOTE)
    shows: str = ""


class CauseClaim(StrictModel):
    turn: int = Field(ge=1)
    mistake: str = Field(min_length=1)
    wrong_text: str = Field(min_length=SHORTEST_QUOTE)
    should_have: str = Field(min_length=1)
    result_text: str = Field(min_length=1)
    evidence: list[CauseEvidence] = Field(default_factory=list)


class CauseFinding(StrictModel):
    """One part of the claim. ``holds`` is None when the records cannot tell."""

    part: CausePart
    holds: bool | None
    turn: int | None = None
    detail: str


class CauseReport(StrictModel):
    run_id: str
    claim: CauseClaim
    status: CauseStatus
    first_turn: int | None = None
    path: list[int] = Field(default_factory=list)
    findings: list[CauseFinding]
    summary: str


@dataclass(frozen=True)
class _Turn:
    number: int
    shown: str
    wrote: str


def check_cause(run_root: Path, run_id: str, claim: CauseClaim) -> CauseReport:
    """Say which parts of ``claim`` the recorded turns of the run bear out, reading only."""

    turns = _turns(run_root, run_id)
    at = {turn.number: turn for turn in turns}
    if claim.turn not in at:
        detail = f'run "{run_id}" has no recorded turn {claim.turn}; it has {len(turns)} turns'
        missing = CauseFinding(part=CausePart.WRITTEN, holds=False, turn=claim.turn, detail=detail)
        return CauseReport(
            run_id=run_id,
            claim=claim,
            status=CauseStatus.CONTRADICTED,
            findings=[missing],
            summary=_summary(claim, CauseStatus.CONTRADICTED, None, [missing]),
        )
    written, first_turn = _written(turns, at[claim.turn], claim.wrong_text)
    result, end = _result(turns, claim)
    findings = [*written, *_evidence(at, claim), result]
    path: list[int] = []
    if written[0].holds and end is not None:
        path, reaches = _path(turns, claim, end)
        findings.append(reaches)
    status = _status(findings)
    return CauseReport(
        run_id=run_id,
        claim=claim,
        status=status,
        first_turn=first_turn,
        path=path,
        findings=findings,
        summary=_summary(claim, status, first_turn, findings),
    )


def cause_feedback(report: CauseReport) -> str:
    """What did not hold, one line each, for whoever made the claim. Empty when all of it held."""

    return "\n".join(
        f"- {finding.part.value}: {finding.detail}"
        for finding in report.findings
        if finding.holds is not True
    )


def _turns(run_root: Path, run_id: str) -> list[_Turn]:
    store = ModelTurnStore(run_root, read_only=True)
    found = []
    for envelope in recorded_envelopes(run_root, run_id):
        request = store.get_request(envelope.request_manifest_sha256)
        answer = store.get(envelope.response_sha256)
        found.append(
            _Turn(
                envelope.turn,
                _flat(_strings([request.get(name) for name in _SHOWN])),
                _flat(_strings(answer.get("turn"))),
            )
        )
    return found


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value.replace("\\n", "\n").replace('\\"', '"')
    elif isinstance(value, int | float) and not isinstance(value, bool):
        yield str(value)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _flat(texts: Iterator[str] | Sequence[str]) -> str:
    return " ".join(" ".join(texts).split())


def _holds(text: str, quote: str) -> bool:
    wanted = _flat([quote]).translate(_PLAIN)
    before, after = (
        (r"(?<!\w)" if wanted[:1].isalnum() else ""),
        (r"(?!\w)" if wanted[-1:].isalnum() else ""),
    )
    return (
        re.search(before + re.escape(wanted) + after, text.translate(_PLAIN), re.IGNORECASE)
        is not None
    )


def _written(turns: list[_Turn], named: _Turn, quote: str) -> tuple[list[CauseFinding], int | None]:
    writers = [turn.number for turn in turns if _holds(turn.wrote, quote)]
    if named.number not in writers:
        where = f"turn {writers[0]} wrote them first" if writers else "no turn wrote them"
        detail = f'turn {named.number} did not write the words "{quote}"; {where}'
        missing = CauseFinding(
            part=CausePart.WRITTEN, holds=False, turn=named.number, detail=detail
        )
        return [missing], writers[0] if writers else None
    written = CauseFinding(
        part=CausePart.WRITTEN,
        holds=True,
        turn=named.number,
        detail=f'turn {named.number} wrote the words "{quote}"',
    )
    if writers[0] < named.number:
        detail = f"turn {writers[0]} had written the same words before turn {named.number}"
        first = CauseFinding(part=CausePart.FIRST, holds=False, turn=writers[0], detail=detail)
    elif _holds(named.shown, quote):
        detail = (
            f"turn {named.number} was shown these words by a tool or the task and repeated them"
        )
        first = CauseFinding(part=CausePart.FIRST, holds=None, turn=named.number, detail=detail)
    else:
        detail = f"turn {named.number} was the first to bring these words in"
        first = CauseFinding(part=CausePart.FIRST, holds=True, turn=named.number, detail=detail)
    return [written, first], writers[0]


def _evidence(at: dict[int, _Turn], claim: CauseClaim) -> list[CauseFinding]:
    if not claim.evidence:
        detail = "the claim quotes nothing from the run to show that the words were wrong"
        return [CauseFinding(part=CausePart.EVIDENCE, holds=None, detail=detail)]
    findings = []
    seen_in_time = False
    for item in claim.evidence:
        turn, after = at.get(item.turn), at.get(item.turn + 1)
        held = turn is not None and (
            _holds(turn.shown, item.text)
            or _holds(turn.wrote, item.text)
            or (after is not None and _holds(after.shown, item.text))
        )
        others = [
            number
            for number, other in at.items()
            if _holds(other.wrote, item.text) or _holds(other.shown, item.text)
        ]
        if held:
            detail = f'"{item.text}" stands in turn {item.turn}'
        elif others:
            detail = (
                f'"{item.text}" is not in turn {item.turn}; it first stands in turn {others[0]}'
            )
        else:
            detail = f'"{item.text}" stands nowhere in the run'
        findings.append(
            CauseFinding(part=CausePart.EVIDENCE, holds=held, turn=item.turn, detail=detail)
        )
        seen_in_time |= held and _holds(at[claim.turn].shown, item.text)
    if all(finding.holds for finding in findings):
        detail = (
            f"turn {claim.turn} had been shown some of this evidence when it wrote"
            if seen_in_time
            else f"none of this evidence had been shown to turn {claim.turn} when it wrote"
        )
        findings.append(
            CauseFinding(part=CausePart.KNOWABLE, holds=seen_in_time or None, detail=detail)
        )
    return findings


def _result(turns: list[_Turn], claim: CauseClaim) -> tuple[CauseFinding, int | None]:
    holding = [turn.number for turn in turns if _holds(turn.wrote, claim.result_text)]
    if not holding or holding[-1] < claim.turn:
        where = f"it was last written in turn {holding[-1]}" if holding else "no turn wrote it"
        detail = f'"{claim.result_text}" is not in the result after turn {claim.turn}; {where}'
        return CauseFinding(part=CausePart.RESULT, holds=False, detail=detail), None
    detail = f'turn {holding[-1]} wrote the result "{claim.result_text}"'
    found = CauseFinding(part=CausePart.RESULT, holds=True, turn=holding[-1], detail=detail)
    return found, holding[-1]


def _path(turns: list[_Turn], claim: CauseClaim, end: int) -> tuple[list[int], CauseFinding]:
    if end == claim.turn:
        detail = f"turn {end} made the mistake and wrote the result"
        return [end], CauseFinding(part=CausePart.REACHES, holds=True, turn=end, detail=detail)
    earlier = {
        value
        for turn in turns
        if turn.number <= claim.turn
        for value in _VALUE.findall(
            turn.shown if turn.number == claim.turn else f"{turn.shown} {turn.wrote}"
        )
    }
    carried = set(_VALUE.findall(_flat([claim.wrong_text]))) - earlier
    if not carried:
        detail = "the wrong words bring in no new number or name to follow to the result"
        return [], CauseFinding(part=CausePart.REACHES, holds=None, detail=detail)
    came_from: dict[int, int] = {}
    source = dict.fromkeys(carried, claim.turn)
    known: set[str] = set()
    for turn in turns:
        values = set(_VALUE.findall(turn.wrote))
        if turn.number > claim.turn:
            used = [source[value] for value in values if value in source]
            if used:
                came_from[turn.number] = max(used)
                for value in values - known:
                    source.setdefault(value, turn.number)
        known |= values | set(_VALUE.findall(turn.shown))
    if end not in came_from:
        detail = f"no value leads from the wrong words of turn {claim.turn} to turn {end}"
        return [], CauseFinding(part=CausePart.REACHES, holds=False, turn=end, detail=detail)
    path = [end]
    while path[-1] != claim.turn:
        path.append(came_from[path[-1]])
    path.reverse()
    detail = "values lead from the mistake to the result through turns " + ", ".join(map(str, path))
    return path, CauseFinding(part=CausePart.REACHES, holds=True, turn=end, detail=detail)


def _status(findings: list[CauseFinding]) -> CauseStatus:
    failed = {finding.part for finding in findings if finding.holds is False}
    if failed & {CausePart.WRITTEN, CausePart.EVIDENCE, CausePart.RESULT}:
        return CauseStatus.CONTRADICTED
    if CausePart.FIRST in failed:
        return CauseStatus.HANDED_OVER
    if all(finding.holds for finding in findings):
        return CauseStatus.SUPPORTED
    return CauseStatus.INCOMPLETE


def _summary(
    claim: CauseClaim, status: CauseStatus, first_turn: int | None, findings: list[CauseFinding]
) -> str:
    held = sum(finding.holds is True for finding in findings)
    told = {
        CauseStatus.SUPPORTED: f"The records bear out what the claim says of turn {claim.turn}.",
        CauseStatus.INCOMPLETE: "Nothing contradicts the claim, but part of it is open.",
        CauseStatus.HANDED_OVER: f"Turn {first_turn}, not {claim.turn}, wrote the words first.",
        CauseStatus.CONTRADICTED: "The records contradict the claim.",
    }[status]
    return f"{told} {held} of {len(findings)} parts hold."
