# Copyright (c) 2026 David Michael Indraputra

"""Record a program built on the Claude Agent SDK through its hooks.

Pass ``hooks=recorder.hooks()`` in ``ClaudeAgentOptions``. The session is one run and every
subagent another. The hooks do not carry the model's replies, so give each message the client
yields to ``recorder.message`` to have those recorded as well.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .._utils import require_optional_module
from .coverage import Coverage, Sight, SupportLevel
from .files import FileRead, FileUse, FileWrite
from .intake import RunIntake, SentBy
from .plain import as_text, plain
from .versions import version_of

EXTRA = "claude-agent"
SPAWN_TOOLS = frozenset({"Agent", "Task"})
WRITE_ARGUMENTS = {"Write": "file_path", "Edit": "file_path", "NotebookEdit": "notebook_path"}
HOOKED = (
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "SubagentStart",
    "SubagentStop",
    "Stop",
)


def claude_agent_coverage() -> Coverage:
    return Coverage(
        framework="claude-agent-sdk",
        version=version_of("claude-agent-sdk"),
        level=SupportLevel.TRACEABLE,
        sees=[Sight.AGENTS, Sight.TOOL_RESULTS, Sight.HANDOFFS],
        gaps=[
            "The model's replies are seen only when the messages the client yields are passed to "
            "the recorder, and thinking is not recorded.",
            "Files a shell command reads or writes are not followed.",
            "Hooks run side by side, so when another hook rewrites the input of a call, the rule "
            "has judged the earlier input.",
            "When subagents of one type start together, who started which is known only when "
            "their calls return.",
        ],
    )


def claude_files(tool: str, arguments: Mapping[str, Any], output: Any) -> FileUse | None:
    """The file rule for the SDK's own Read, Write, Edit and NotebookEdit tools."""

    if tool in WRITE_ARGUMENTS:
        path = arguments.get(WRITE_ARGUMENTS[tool])
        return FileWrite(path) if isinstance(path, str) and path else None
    if tool != "Read" or not isinstance(output, Mapping):
        return None
    read = output.get("file")
    path = arguments.get("file_path")
    if not isinstance(read, Mapping) or not isinstance(path, str):
        return None
    text, first = read.get("content"), read.get("startLine", 1)
    if not isinstance(text, str) or not isinstance(first, int):
        return None
    return FileRead(path, text, max(first - 1, 0))


@dataclass
class _Spawn:
    run_id: str
    call_id: str
    tool: str
    kind: str
    prompt: str


@dataclass
class _Child:
    run_id: str
    kind: str
    spawned_by: str | None = None
    answer: str | None = None
    ended: bool = False


@dataclass
class _Session:
    run_id: str | None = None
    turns: int = 0
    spawns: dict[str, _Spawn] = field(default_factory=dict)
    children: dict[str, _Child] = field(default_factory=dict)


class ClaudeAgentRecorder:
    def __init__(self, intake: RunIntake, *, agent: str = "main") -> None:
        self.intake = intake
        self.unplaced: list[str] = []
        self._agent = agent
        self._sessions: dict[str, _Session] = {}
        self._lock = threading.RLock()

    def hooks(self) -> dict[str, list[Any]]:
        sdk = require_optional_module("claude_agent_sdk", EXTRA)
        blocking = {"on_failure": "block"} if self.intake.gated and _can_block(sdk) else {}
        return {
            name: [
                sdk.HookMatcher(hooks=[self.handle], **(blocking if name == "PreToolUse" else {}))
            ]
            for name in HOOKED
        }

    async def handle(self, given: Any, tool_use_id: str | None, context: Any) -> dict[str, Any]:
        name = given["hook_event_name"]
        with self._lock:
            session = self._sessions.setdefault(given["session_id"], _Session())
            if name == "UserPromptSubmit":
                self._prompted(session, str(given["prompt"]))
            elif name == "SubagentStart":
                self._child_started(session, given)
            elif name == "SubagentStop":
                self._child_stopped(session, given)
            elif name == "Stop":
                self._stopped(session, given.get("last_assistant_message"))
            elif name == "PreToolUse":
                try:
                    return self._before(session, given)
                except Exception as error:
                    if not self.intake.gated:
                        raise
                    return _denied(
                        f"The call could not be checked: {type(error).__name__}: {error}"
                    )
            elif name in {"PostToolUse", "PostToolUseFailure"}:
                self._after(session, given)
        return {}

    def message(self, message: Any) -> None:
        """Take one message the client yielded; everything but the model's own is ignored."""

        if type(message).__name__ != "AssistantMessage":
            return
        with self._lock:
            session = self._sessions.get(message.session_id or "")
            if session is None or session.run_id is None:
                self.unplaced.append("model reply outside every session")
                return
            run_id: str | None = session.run_id
            if message.parent_tool_use_id is not None:
                run_id = next(
                    (
                        child.run_id
                        for child in session.children.values()
                        if child.spawned_by == message.parent_tool_use_id
                    ),
                    None,
                )
            if run_id is None or run_id not in self.intake.open_runs:
                self.unplaced.append("model reply of a subagent not yet linked or already ended")
                return
            calls = [
                (block.id, block.name, block.input)
                for block in message.content
                if type(block).__name__ == "ToolUseBlock"
            ]
            texts = [block.text for block in message.content if type(block).__name__ == "TextBlock"]
            self.intake.turn(run_id, calls=calls, text="\n".join(texts) if texts else None)

    def _prompted(self, session: _Session, prompt: str) -> None:
        if session.run_id is not None:
            self._stopped(session, None)
        session.run_id = self.intake.started(
            self._agent, task=prompt, given=self.intake.answers_in(prompt)
        )

    def _run_of(self, session: _Session, given: Mapping[str, Any]) -> str:
        agent_id = given.get("agent_id")
        if agent_id is not None:
            child = session.children.get(str(agent_id))
            if child is None:
                child = self._child_started(session, given)
            return child.run_id
        if session.run_id is None:
            session.run_id = self.intake.started(self._agent)
        return session.run_id

    def _before(self, session: _Session, given: Mapping[str, Any]) -> dict[str, Any]:
        run_id = self._run_of(session, given)
        tool, arguments, call_id = given["tool_name"], given["tool_input"], given["tool_use_id"]
        reason = self.intake.ask(run_id, call_id, tool, arguments)
        if reason is not None:
            return _denied(reason)
        if tool in SPAWN_TOOLS:
            session.spawns[call_id] = _Spawn(
                run_id,
                call_id,
                tool,
                str(arguments.get("subagent_type") or "general-purpose"),
                str(arguments.get("prompt") or ""),
            )
        return {}

    def _child_started(self, session: _Session, given: Mapping[str, Any]) -> _Child:
        kind = str(given.get("agent_type") or "subagent")
        waiting = [item for item in session.spawns.values() if item.kind == kind]
        spawn = waiting[0] if len(waiting) == 1 else None
        run_id = self.intake.started(kind, task=spawn.prompt if spawn is not None else "")
        child = _Child(run_id, kind)
        session.children[str(given["agent_id"])] = child
        if spawn is not None:
            self._link(session, child, spawn)
        return child

    def _link(self, session: _Session, child: _Child, spawn: _Spawn) -> None:
        self.intake.handed(
            child.run_id,
            spawn.prompt,
            sent_by=SentBy(spawn.run_id, spawn.call_id, spawn.tool, "prompt"),
            given=self.intake.answers_in(spawn.prompt),
        )
        child.spawned_by = spawn.call_id
        session.spawns.pop(spawn.call_id, None)

    def _child_stopped(self, session: _Session, given: Mapping[str, Any]) -> None:
        child = session.children.get(str(given["agent_id"]))
        if child is None or child.ended:
            return
        child.answer = given.get("last_assistant_message")
        if child.spawned_by is not None:
            self._end(child)

    def _end(self, child: _Child) -> None:
        self.intake.finished(child.run_id, child.answer)
        child.ended = True

    def _after(self, session: _Session, given: Mapping[str, Any]) -> None:
        run_id = self._run_of(session, given)
        tool, call_id = given["tool_name"], given["tool_use_id"]
        failed = given["hook_event_name"] == "PostToolUseFailure"
        output = None if failed else given["tool_response"]
        if tool in SPAWN_TOOLS:
            output = self._returned(session, call_id, plain(output))
        self.intake.result(
            run_id,
            call_id,
            tool,
            given["tool_input"],
            output=output,
            error=as_text(given.get("error") or "failed") if failed else None,
        )

    def _returned(self, session: _Session, call_id: str, output: Any) -> Any:
        """The answer of the subagent as text, after tying the call to the subagent it names."""

        spawn = session.spawns.get(call_id)
        child = (
            session.children.get(str(output.get("agentId"))) if isinstance(output, dict) else None
        )
        if spawn is not None and child is not None and child.spawned_by is None and not child.ended:
            self._link(session, child, spawn)
            if child.answer is not None:
                self._end(child)
        session.spawns.pop(call_id, None)
        return _answer_text(output)

    def _stopped(self, session: _Session, answer: Any) -> None:
        for child in session.children.values():
            if not child.ended and child.answer is not None:
                self._end(child)
        if session.run_id is not None:
            self.intake.finished(session.run_id, answer)
            session.run_id = None


def _denied(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"Refused: {reason}",
        }
    }


def _answer_text(output: Any) -> Any:
    content = output.get("content") if isinstance(output, dict) else output
    if isinstance(content, list) and content:
        texts = [item.get("text") for item in content if isinstance(item, dict)]
        if all(isinstance(text, str) for text in texts):
            return "\n".join(str(text) for text in texts)
    return content if isinstance(content, str) else output


def _can_block(sdk: Any) -> bool:
    return "on_failure" in getattr(sdk.HookMatcher, "__dataclass_fields__", {})
