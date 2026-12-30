# Copyright (c) 2026 David Michael Indraputra

"""Sessions: continue a conversation across runs and processes, or fork it."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..agent.base_agent.types import CancellationToken
from ..foundations.contracts import SkillContext
from ..memory.context_projection import ContextProjectionPolicy
from .session_store import SessionStore, validate_session_id
from .turn_notes import TurnNote
from .work_record import WORK_KEY, WorkRecord, work_record

if TYPE_CHECKING:
    from .agent import Agent, Answer

DEFAULT_HISTORY_TURNS = 200
SMALLEST_HISTORY_CHARS = 8_000
DEFAULT_WHOLE_TURNS = 2
_PROMPT_CHARS = 600
_ANSWER_CHARS = 1_200
_STORED_ANSWER_CHARS = 100_000
_TOOL_CHARS = 160
_TOOLS_PER_TURN = 8
NOTE_WORTH_CHARS = 1_200
_EMPTY_PROMPT_CHARS = 160


def history_room(context: ContextProjectionPolicy | None) -> int:
    """How many characters of earlier turns fit well in a context: about a quarter of it."""

    policy = context or ContextProjectionPolicy()
    return max(SMALLEST_HISTORY_CHARS, policy.context_token_budget)


class Session:
    def __init__(
        self,
        agent: Agent,
        store: SessionStore,
        session_id: str,
        history_turns: int,
        history_chars: int,
        whole_turns: int = DEFAULT_WHOLE_TURNS,
    ) -> None:
        if history_turns < 1 or history_chars < 1:
            raise ValueError("history_turns and history_chars must each be at least 1.")
        if whole_turns < 0:
            raise ValueError(f"whole_turns must be at least 0, got {whole_turns}.")
        self._agent = agent
        self._store = store
        self._history_turns = history_turns
        self._history_chars = history_chars
        self._whole_turns = whole_turns
        self.id = session_id

    @property
    def turns(self) -> list[dict[str, Any]]:
        return [record for record in self._store.records(self.id) if record["kind"] == "turn"]

    @property
    def forked_from(self) -> dict[str, Any] | None:
        return self._store.records(self.id)[0].get("forked_from")

    @property
    def summary(self) -> dict[str, Any] | None:
        summaries = [r for r in self._store.records(self.id) if r["kind"] == "summary"]
        return summaries[-1] if summaries else None

    def history(self) -> dict[str, Any]:
        """What the model is given of the earlier turns. The last ``whole_turns`` are sent word for
        word, also when a summary covers them, up to half of ``history_chars`` between them. An
        older one with a note is sent as its note. One without is sent whole while there is room;
        else it is cut and ``cut_characters`` says by how much."""

        summary = self.summary
        covered = summary["upto"] if summary else 0
        all_turns = self.turns
        notes = self.notes
        whole = {record["number"] for record in all_turns[-self._whole_turns :]}
        whole = whole if self._whole_turns else set()
        wanted = [r for r in all_turns if r["number"] > covered or r["number"] in whole]
        turns = wanted[-self._history_turns :]
        omitted = sum(record["number"] > covered for record in wanted) - sum(
            record["number"] > covered for record in turns
        )
        kept: list[tuple[dict[str, Any], dict[str, Any]]] = []
        used = len(summary["text"]) if summary else 0
        room = self._history_chars // (2 * self._whole_turns) if self._whole_turns else 0
        for record in reversed(turns):
            note = None if record["number"] in whole else notes.get(record["number"])
            if note is not None:
                entry = _noted_turn(record, note)
            else:
                entry = _digest_turn(record, room if record["number"] in whole else 0)
            size = _size(entry)
            if kept and used + size > self._history_chars:
                omitted += record["number"] > covered
                continue
            kept.append((record, entry))
            used += size
        sent = []
        for record, entry in kept:
            if "cut_characters" in entry:
                full = _digest_turn(record, 2 * (len(record["prompt"]) + len(record["answer"])))
                more = _size(full) - _size(entry)
                if used + more <= self._history_chars:
                    entry, used = full, used + more
            sent.append(entry)
        sent.reverse()
        digest: dict[str, Any] = {
            "note": "A bounded digest of earlier turns of this session, oldest first.",
            "omitted_turns": omitted,
            "turns": sent,
        }
        if summary:
            digest["summary"] = {"covers_turns": covered, "text": summary["text"]}
        return digest

    @property
    def notes(self) -> dict[int, TurnNote]:
        """What each noted turn comes down to, by its number."""

        return notes_in(self._store.records(self.id))

    def turns_to_note(self) -> list[dict[str, Any]]:
        """The turns that are sent at length though they are not among the last: no summary covers
        them, they have no note, and one would be shorter."""

        noted = self.notes
        older = self.turns[: -self._whole_turns] if self._whole_turns else self.turns
        summary = self.summary
        covered = summary["upto"] if summary else 0
        return [
            record
            for record in older
            if record["number"] > covered
            and record["number"] not in noted
            and len(record["prompt"]) + len(record["answer"]) >= NOTE_WORTH_CHARS
        ]

    def add_notes(self, notes: Mapping[int, TurnNote], *, run_id: str | None = None) -> None:
        """Keep a note for each turn number; ``run_id`` names the agent run that wrote them."""

        self._store.add_notes(
            self.id, {number: dict(note.payload()) for number, note in notes.items()}, run_id
        )

    def uncompacted_turns(self) -> list[dict[str, Any]]:
        summary = self.summary
        covered = summary["upto"] if summary else 0
        return [record for record in self.turns if record["number"] > covered]

    def compact(self, summary: str, upto: int | None = None, *, run_id: str | None = None) -> int:
        """Store a summary of the earlier turns; ``run_id`` names the agent run that wrote it."""
        turns = self.turns
        covers = len(turns) if upto is None else upto
        self._store.add_summary(self.id, summary, covers, run_id)
        return covers

    async def run(
        self,
        prompt: str,
        *,
        input: dict[str, Any] | None = None,
        criteria: Sequence[str] = (),
        skills: Sequence[SkillContext] = (),
        images: Sequence[Path | dict[str, str]] = (),
        cancellation: CancellationToken | None = None,
    ) -> Answer:
        digest = self.history()
        task_input = dict(input or {})
        if digest["turns"] or "summary" in digest:
            task_input["session_history"] = digest
        answer = await self._agent.run(
            prompt,
            input=task_input,
            criteria=criteria,
            skills=skills,
            images=images,
            session=self.id,
            cancellation=cancellation,
        )
        work = work_record(self._agent.services, answer.result.task_id)
        self._store.append(self.id, _turn_record(prompt, answer, work))
        return answer

    def add_turn(
        self,
        prompt: str,
        answer: str,
        *,
        status: str = "completed",
        run_ids: Sequence[str] = (),
        steps: int = 0,
        work: WorkRecord | None = None,
    ) -> None:
        """Add a turn that other agents did, such as a team, so that the next turn knows of it.
        ``run_ids`` names the runs its answer came from."""

        self._store.append(
            self.id,
            {
                "prompt": prompt,
                "status": status,
                "answer": _clip(answer, _STORED_ANSWER_CHARS),
                "steps": steps,
                "run_id": run_ids[0] if run_ids else None,
                "run_ids": list(run_ids),
                "tools": [],
                **_work_of(work or WorkRecord(), answer),
            },
        )

    def run_sync(
        self,
        prompt: str,
        *,
        input: dict[str, Any] | None = None,
        criteria: Sequence[str] = (),
        skills: Sequence[SkillContext] = (),
    ) -> Answer:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.run(prompt, input=input, criteria=criteria, skills=skills))
        raise RuntimeError(
            "Session.run_sync was called inside a running event loop; use `await session.run(...)`."
        )

    def fork(self, name: str | None = None, at_turn: int | None = None) -> Session:
        target = validate_session_id(name) if name else f"{self.id}-fork-{uuid.uuid4().hex[:6]}"
        self._store.fork(self.id, target, self._agent.name, at_turn)
        return Session(
            self._agent,
            self._store,
            target,
            self._history_turns,
            self._history_chars,
            self._whole_turns,
        )

    def verify(self) -> int:
        return self._store.verify(self.id)


def notes_in(records: Sequence[Mapping[str, Any]]) -> dict[int, TurnNote]:
    """The latest note of each turn in a session's records."""

    return {
        int(number): TurnNote.model_validate(note)
        for record in records
        if record["kind"] == "notes"
        for number, note in record["notes"].items()
    }


def runs_of(turn: dict[str, Any]) -> tuple[str, ...]:
    """The runs a turn of a session came from."""

    several = turn.get("run_ids")
    if several:
        return tuple(str(run_id) for run_id in several)
    return (str(turn["run_id"]),) if turn.get("run_id") else ()


def _work_of(work: WorkRecord, answer: str) -> dict[str, Any]:
    body: dict[str, Any] = {WORK_KEY: work.payload()} if work else {}
    unsaid = [str(item) for item in work.unsaid(answer)]
    return {**body, "not_said": unsaid} if unsaid else body


def _turn_record(prompt: str, answer: Answer, work: WorkRecord) -> dict[str, Any]:
    return {
        "prompt": prompt,
        "status": answer.status,
        "answer": _clip(answer.text if answer.ok else (answer.reason or ""), _STORED_ANSWER_CHARS),
        "steps": answer.steps,
        "run_id": answer.result.task_id,
        "tools": [_clip(episode.summary, _TOOL_CHARS) for episode in answer.result.episodes],
        **_work_of(work, answer.text if answer.ok else (answer.reason or "")),
    }


def _digest_turn(record: dict[str, Any], room: int) -> dict[str, Any]:
    tools = record.get("tools", [])
    prompt, answer = record["prompt"], record["answer"]
    for_prompt = max(_PROMPT_CHARS, room - min(len(answer), room // 2))
    for_answer = max(_ANSWER_CHARS, room - min(len(prompt), room // 2))
    entry = {
        "turn": record["number"],
        "prompt": _clip(prompt, for_prompt),
        "status": record["status"],
        "answer": _clip(answer, for_answer),
        "tools_used": tools[:_TOOLS_PER_TURN],
        "more_tools": max(0, len(tools) - _TOOLS_PER_TURN),
    }
    cut = max(0, len(prompt) - for_prompt) + max(0, len(answer) - for_answer)
    if cut:
        entry["cut_characters"] = cut
    return {**entry, **_what_happened(record)}


def _noted_turn(record: dict[str, Any], note: TurnNote) -> dict[str, Any]:
    prompt = record["prompt"]
    return {
        "turn": record["number"],
        "prompt": _clip(prompt, _PROMPT_CHARS if note else _EMPTY_PROMPT_CHARS),
        "status": record["status"],
        "note": note.payload() if note else "Nothing in this turn was worth keeping.",
        "characters_in_full": len(prompt) + len(record["answer"]),
        **_what_happened(record),
    }


def _what_happened(record: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    did = WorkRecord.of(record.get(WORK_KEY)).lines()
    if did:
        found["what_was_done"] = did
    if record.get("not_said"):
        found["failed_and_not_said_in_the_answer"] = record["not_said"]
    return found


def _size(entry: dict[str, Any]) -> int:
    return len(json.dumps(entry, separators=(",", ":")))


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]}...(truncated)"
