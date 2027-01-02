"""What passes between the main agent, its helpers, the planner and a team, beside the task text.

A helper or a planner starts with an empty head. What the user pinned, what the project's files say
and what was agreed a moment ago hold for it too, so it is told. What it did comes back as it was
recorded, next to what it says it did.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict

from nailong_agent_sdk.starter import TaskOutcome, TeamResult, TurnNote, WorkRecord

from .environment import environment_note
from .memory import memory_text, nested_note

if TYPE_CHECKING:
    from .config import CliConfig
    from .factory import Parts
    from .state import ReplState

CONVERSATION_CHARS = 8_000


class HistoryRoom(TypedDict):
    history_turns: int
    history_chars: int


HELPER_NOTE = (
    "Another agent handed you one task and reads only your final answer, with the files you "
    "changed and how your commands ended. Put everything it needs in that answer: what you found "
    "with its source, what must hold in the original words, and what is not done, not certain or "
    "still failing."
)
TASK_NOTE = (
    " It knows the pinned rules and the project's notes and nothing of this conversation: give it "
    "the goal, the paths, every limit in the user's own words, and what to return."
)


def standing_guidance(parts: Parts) -> str:
    """The user's pinned rules and the project's notes, for an agent that is not the main one."""

    nested = nested_note(parts.config.project)
    pieces = [
        parts.pins.text() if parts.pins is not None else "",
        memory_text(parts.memory) if parts.memory else "",
        nested or "",
        parts.project_state.agreed() if parts.project_state is not None else "",
    ]
    return "\n\n".join(piece for piece in pieces if piece)


def helper_instructions(own: str, parts: Parts) -> str:
    place = environment_note(parts.config.project, sandboxed=bool(parts.sandbox_kwargs))
    pieces = [own, HELPER_NOTE, standing_guidance(parts), place]
    return "\n\n".join(piece for piece in pieces if piece)


def said_before(state: ReplState, limit: int = CONVERSATION_CHARS) -> str:
    """The conversation so far, the newest turns first in line for the room there is."""

    digest = state.session.history()
    turns = []
    room = limit
    for turn in reversed(digest["turns"]):
        text = f"Turn {turn['turn']}. The user said: {turn['prompt']}\nThe agent answered: "
        text += turn["answer"] if "answer" in turn else _noted(turn)
        if len(text) > room:
            text = f"{text[:room]}... (cut; recall_read reads turn {turn['turn']} in full)"
        turns.append(text)
        room -= len(text)
        if room <= 0:
            break
    pieces = [*reversed(turns)]
    if "summary" in digest and room > 0:
        pieces.insert(0, f"Summary of the turns before: {digest['summary']['text'][:room]}")
    notice = state.doubts.notice(state)
    if pieces and notice is not None:
        pieces.append(notice)
    pieces += inquiry_lines(state)
    pieces += assumption_lines(state)
    return "\n\n".join(pieces)


def inquiry_lines(state: ReplState) -> list[str]:
    """What the agent is still finding out, for a planner: which work is pruned and which is not."""

    inquiries = state.parts.inquiries
    lines = []
    for item in inquiries.now() if inquiries is not None else []:
        pieces = [
            f"Inquiry {item['id']}, not finished. Goal: {item['goal']}",
            f"The plan must have a task that checks this: {item['done_when']}",
            *(f"Learned about the scope: {text}" for text in item.get("learned_about_scope", ())),
            *(f"Still possible cause: {text}" for text in item["open_causes"].values()),
            *(f"Ruled out, plan no work on it: {text}" for text in item["ruled_out"].values()),
        ]
        lines.append("\n".join(pieces))
    return lines


def assumption_lines(state: ReplState) -> list[str]:
    """What a plan would build on and nobody has tested, the most costly first."""

    kept = state.parts.assumptions
    return [
        f"Taken for granted and not tested: {item['assumption']} Wrong if: {item['wrong_if']} "
        "Plan a task that tests it before the tasks that build on it."
        for item in (kept.to_test() if kept is not None else [])
    ]


def _noted(turn: dict[str, Any]) -> str:
    note = turn["note"]
    text = note if isinstance(note, str) else TurnNote.model_validate(note).text()
    return f"(in short; recall_read reads turn {turn['turn']} in full) {text}"


def remember_team(
    state: ReplState, request: str, plan_id: str, result: TeamResult, outcomes: dict[str, Any]
) -> None:
    """Keep what a team did as a turn of the conversation, so the next message can build on it."""

    ended = "completed" if result.ok else "incomplete"
    pieces = [f"A team of agents worked on this ({plan_id})."]
    files: dict[str, None] = {}
    commands = {}
    for name, outcome in outcomes.items():
        pieces.append(f"## {name} ({_how(outcome)})\n{outcome.text or outcome.reason or ''}")
        files.update(dict.fromkeys(outcome.work.files))
        commands.update({str(item): item for item in outcome.work.commands})
    work = WorkRecord(tuple(files), tuple(commands.values()))
    state.session.add_turn(
        f"/plan {request}",
        "\n\n".join(pieces),
        status=ended,
        run_ids=[item.run_id for item in outcomes.values() if item.run_id],
        work=work,
    )
    kept = state.parts.project_state
    if kept is not None and kept.room:
        kept.quietly(lambda: kept.began(plan_id, request))
        kept.quietly(lambda: kept.ended(plan_id, ended, work))


def _how(outcome: TaskOutcome) -> str:
    if outcome.status != "completed":
        return f"{outcome.status}: {outcome.reason}" if outcome.text else outcome.status
    if outcome.verdict == "unknown":
        return f"completed, not verified: {outcome.reason}"
    return "completed, accepted by a check" if outcome.checked else "completed, not checked"


def unsaid_lines(record: WorkRecord, answer: str) -> list[str]:
    return [
        f'The last run of "{item.command}" ended with {item.ended}, and the answer does not say so.'
        for item in record.unsaid(answer)
    ]


def history_room(config: CliConfig) -> HistoryRoom:
    """How much of the conversation goes with each message: at four characters a token, a quarter
    of the context."""

    return {"history_turns": 200, "history_chars": max(8_000, config.context_tokens)}


__all__ = [
    "TASK_NOTE",
    "helper_instructions",
    "history_room",
    "remember_team",
    "said_before",
    "standing_guidance",
    "unsaid_lines",
]
