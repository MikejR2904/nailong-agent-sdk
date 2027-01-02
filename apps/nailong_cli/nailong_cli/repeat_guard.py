"""Stopping the agent from doing the same thing twice when nothing has changed in between."""

from __future__ import annotations

import json
import weakref

from nailong_agent_sdk.starter import ToolEvent

from .console import Console

READ_ONLY = frozenset({"read_file", "glob", "grep"})
IDENTICAL_WRITES = frozenset({"write_file"})
WHOLE_OR_NOTHING = frozenset({"write_file", "edit_file"})
LEAVES_FILES_ALONE = READ_ONLY | {
    "assumption_rely",
    "assumption_state",
    "assumption_test",
    "discovery_list",
    "discovery_read",
    "inquiry_close",
    "inquiry_observe",
    "inquiry_open",
    "inquiry_predict",
    "inquiry_revise",
    "knowledge_search",
    "memory_status",
    "notes_read",
    "project_open",
    "project_propose",
    "project_settle",
    "project_state_read",
    "read_document",
    "recall_read",
    "recall_search",
    "search_document",
    "todo_write",
    "use_skill",
    "web_fetch",
    "web_search",
    "wiki_read",
    "wiki_search",
}


class RepeatGuard:
    """Refuses a repeated read while its first result is still in front of the model.

    Any tool not known to leave files alone makes every read worth repeating. So does the arrival
    of ``visible_chars`` of later results, after which the first one may have been compacted away.
    Agents that work at the same time each get their own from ``for_agent``: what one has read, the
    others have not, but what one changes, all may read again.
    """

    def __init__(self, console: Console | None = None, *, visible_chars: int | None = None) -> None:
        self._console = console
        self._visible = visible_chars
        self._done: dict[str, tuple[int, int]] = {}
        self._step = 0
        self._chars = 0
        self._family: weakref.WeakSet[RepeatGuard] = weakref.WeakSet([self])

    def for_agent(self) -> RepeatGuard:
        guard = RepeatGuard(self._console, visible_chars=self._visible)
        guard._family = self._family
        self._family.add(guard)
        return guard

    def attach(self, console: Console) -> None:
        for guard in tuple(self._family):
            guard._console = console

    def new_turn(self) -> None:
        for guard in tuple(self._family):
            guard._done.clear()
            guard._step = 0
            guard._chars = 0

    def before_tool(self, event: ToolEvent) -> str | None:
        if event.tool not in READ_ONLY | IDENTICAL_WRITES:
            return None
        earlier = self._done.get(_key(event))
        if earlier is None:
            return None
        step, chars = earlier
        if self._visible is not None and self._chars - chars > self._visible:
            return None
        if self._console is not None:
            self._console.line(
                self._console.style(
                    f"  ↺ skipped a repeated {event.tool} (same as step {step})", "dim"
                )
            )
        what = (
            "wrote exactly this file" if event.tool in IDENTICAL_WRITES else "made this exact call"
        )
        return (
            f"You already {what} at step {step} and it succeeded, and nothing has changed since "
            "then. Use that result instead of repeating it. If you need more of a file, read a "
            "different range with offset and limit, or search it with grep."
        )

    def after_tool(self, event: ToolEvent) -> None:
        self._step += 1
        result = event.result
        worked = result is not None and result.status == "succeeded"
        if event.tool not in LEAVES_FILES_ALONE | (frozenset() if worked else WHOLE_OR_NOTHING):
            for guard in tuple(self._family):
                guard._done.clear()
        if result is None or not worked:
            return
        self._chars += len(str(result.output))
        if event.tool in READ_ONLY | IDENTICAL_WRITES:
            self._done[_key(event)] = (self._step, self._chars)


def _key(event: ToolEvent) -> str:
    return event.tool + json.dumps(event.arguments, sort_keys=True, default=str)
