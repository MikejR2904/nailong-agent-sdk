"""What a turn leaves behind when it is stopped before the agent can report.

A budget or a time limit can end a turn between two steps. Where the work stands is then taken from
the record. That asks no model, so it also works when nothing is left to spend."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nailong_agent_sdk.agent.model_recording import ModelTurnStore
from nailong_agent_sdk.agent.model_replay import recorded_envelopes
from nailong_agent_sdk.starter import WorkRecord

if TYPE_CHECKING:
    from .state import ReplState

SHOWN_CHARS = 1_500
REPORT = "Where it stands, from the record:"
FINISH_NOW = (
    "[From the Nailong program, not from the user] The budget for this work is nearly used up: "
    "about {calls} more model call(s) fit into it. Start nothing new. Give your final answer now: "
    "what is done and which tool result shows it, what is not done or not certain, and what you "
    "would do next."
)


def finish_now(calls: int) -> str:
    return FINISH_NOW.format(calls=calls)


def is_finish_now(message: str) -> bool:
    return message.startswith(FINISH_NOW[:40])


def where_it_stands(state: ReplState) -> str:
    """The files, the commands, the open inquiries and the agent's last words, or nothing."""

    turn = state.session.turns[-1] if state.session.turns else {}
    work = WorkRecord.of(turn.get("work"))
    lines = [*work.lines(), *(f"Still failing: {item}" for item in work.failures())]
    inquiries = state.parts.inquiries
    for item in inquiries.now() if inquiries is not None else []:
        lines.append(f"Not finished, {item['id']}: {item['goal']}")
        lines += [f"  Still possible: {cause}" for cause in item["open_causes"].values()]
        lines += [f"  Ruled out: {cause}" for cause in item["ruled_out"].values()]
    if words := last_words(state.config.workspace, turn.get("run_id")):
        lines.append(f"The agent's last words, not checked: {words}")
    if not lines:
        return ""
    return f"{REPORT}\n" + "\n".join(f"- {line}" for line in lines)


def last_words(run_root: Path, run_id: str | None) -> str:
    """What the agent last wrote beside its tool calls in a recorded run."""

    if not run_id:
        return ""
    store = ModelTurnStore(run_root, read_only=True)
    for envelope in reversed(recorded_envelopes(run_root, run_id)):
        if not store.has(envelope.response_sha256):
            continue
        if words := _written(store.get(envelope.response_sha256)):
            cut = len(words) > SHOWN_CHARS
            return f"{words[:SHOWN_CHARS]}... (cut)" if cut else words
    return ""


def _written(response: Mapping[str, Any]) -> str:
    state = (response.get("continuation") or {}).get("state") or {}
    blocks = state.get("assistant_content")
    if isinstance(blocks, list):
        parts = [item.get("text") for item in blocks if item.get("type") == "text"]
        return " ".join(" ".join(part for part in parts if part).split())
    extra = state.get("assistant_extra") or {}
    return " ".join(str(extra.get("content") or state.get("assistant_text") or "").split())


__all__ = ["REPORT", "finish_now", "is_finish_now", "last_words", "where_it_stands"]
