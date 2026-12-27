# Copyright (c) 2026 David Michael Indraputra

"""Claude Agent SDK: its real client and hook protocol, with the command line program replaced.

The SDK drives a separate program that holds the agent loop. ``ScriptedProgram`` stands in for it:
it speaks the same messages over the SDK's transport interface and asks the same hooks, so the
SDK's own code decides what our hooks receive. The program's part is ours, written from the
documented hook inputs; it is not a recording of the real program. Not connected, no file rule is
given, so files are not followed.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from itertools import count
from pathlib import Path
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, Transport

from nailong_agent_sdk.integrations.adaptation.claude_agent import (
    ClaudeAgentRecorder,
    claude_agent_coverage,
    claude_files,
)

from ..outcome import Ran
from ..scenarios import Scenario, Step, World
from .common import LEAD, adapted, call_ids, lead_move, mover, runs_by_agent

SESSION = "session-1"


class ScriptedProgram(Transport):
    def __init__(self, work: Any) -> None:
        self._work = work
        self._out: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._hooks: dict[str, list[str]] = {}
        self._answers: dict[str, asyncio.Future[Any]] = {}
        self._number = count()
        self._task: asyncio.Task[Any] | None = None

    async def connect(self) -> None:
        return None

    def is_ready(self) -> bool:
        return True

    async def end_input(self) -> None:
        return None

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
        await self._out.put(None)

    async def read_messages(self) -> AsyncIterator[dict[str, Any]]:  # type: ignore[override]
        while (message := await self._out.get()) is not None:
            yield message

    async def write(self, data: str) -> None:
        message = json.loads(data)
        if message["type"] == "control_request":
            request = message["request"]
            if request["subtype"] == "initialize":
                for name, matchers in (request.get("hooks") or {}).items():
                    self._hooks[name] = [i for m in matchers for i in m["hookCallbackIds"]]
            await self._out.put(
                {
                    "type": "control_response",
                    "response": {
                        "subtype": "success",
                        "request_id": message["request_id"],
                        "response": {"hook_on_failure_supported": True, "hooks_applied": True},
                    },
                }
            )
        elif message["type"] == "control_response":
            response = message["response"]
            self._answers.pop(response["request_id"]).set_result(response)
        elif message["type"] == "user":
            self._task = asyncio.create_task(self._session(message["message"]["content"]))

    async def _session(self, prompt: str) -> None:
        try:
            await self.hook("UserPromptSubmit", prompt=prompt)
            answer = await self._work(self, prompt)
            await self.hook("Stop", stop_hook_active=False, last_assistant_message=answer)
        except Exception as error:
            answer = f"{type(error).__name__}: {error}"
        await self._out.put(
            {
                "type": "result",
                "subtype": "success",
                "duration_ms": 1,
                "duration_api_ms": 1,
                "is_error": False,
                "num_turns": 1,
                "session_id": SESSION,
                "result": answer,
            }
        )

    async def hook(self, name: str, *, call_id: str | None = None, **given: Any) -> dict[str, Any]:
        verdict: dict[str, Any] = {}
        for callback in self._hooks.get(name, []):
            request_id = f"hook-{next(self._number)}"
            self._answers[request_id] = asyncio.get_running_loop().create_future()
            waiting = self._answers[request_id]
            await self._out.put(
                {
                    "type": "control_request",
                    "request_id": request_id,
                    "request": {
                        "subtype": "hook_callback",
                        "callback_id": callback,
                        "tool_use_id": call_id,
                        "input": {
                            "session_id": SESSION,
                            "transcript_path": "",
                            "cwd": "",
                            "hook_event_name": name,
                            **given,
                        },
                    },
                }
            )
            response = await waiting
            if response["subtype"] == "error":
                raise RuntimeError(f"{name} hook failed: {response['error']}")
            verdict = response.get("response") or verdict
        return verdict

    async def says(self, *blocks: dict[str, Any], parent: str | None = None) -> None:
        await self._out.put(
            {
                "type": "assistant",
                "session_id": SESSION,
                "parent_tool_use_id": parent,
                "message": {"role": "assistant", "model": "scripted", "content": list(blocks)},
            }
        )
        await asyncio.sleep(0)

    async def tool(
        self,
        call_id: str,
        name: str,
        arguments: dict[str, Any],
        do: Any,
        *,
        agent: dict[str, str] | None = None,
        parent: str | None = None,
    ) -> str:
        """One tool call: the model's request, both hooks and the tool between them."""

        who = agent or {}
        await self.says(
            {"type": "tool_use", "id": call_id, "name": name, "input": arguments}, parent=parent
        )
        shared = {"tool_name": name, "tool_input": arguments, "tool_use_id": call_id, **who}
        verdict = await self.hook("PreToolUse", call_id=call_id, **shared)
        specific = verdict.get("hookSpecificOutput", {})
        if specific.get("permissionDecision") == "deny":
            return str(specific["permissionDecisionReason"])
        try:
            response, text = await do()
        except Exception as error:
            await self.hook("PostToolUseFailure", call_id=call_id, error=str(error), **shared)
            return f"Error: {error}"
        await self.hook("PostToolUse", call_id=call_id, tool_response=response, **shared)
        return str(text)


def use_builtin(world: World, tool: str, argument: str, text: str) -> tuple[str, dict[str, Any]]:
    path = str(world.directory / argument)
    if tool == "write_note":
        return "Write", {"file_path": path, "content": text + "\n"}
    if tool == "read_note":
        return "Read", {"file_path": path}
    arguments = {"argument": argument, **({"text": text} if tool == "put_aside" else {})}
    return f"mcp__world__{tool}", arguments


def response_of(tool: str, arguments: dict[str, Any], text: str) -> Any:
    if tool == "write_note":
        return {"type": "create", "filePath": arguments["file_path"]}
    if tool == "read_note":
        content = text.removesuffix("\n")
        return {
            "type": "text",
            "file": {"filePath": arguments["file_path"], "content": content, "startLine": 1},
        }
    return [{"type": "text", "text": text}]


async def subagent(
    program: ScriptedProgram, world: World, step: Step, prompt: str, parent: str
) -> str:
    who = {"agent_id": f"agent-{step.name}", "agent_type": step.name}
    await program.hook("SubagentStart", **who)
    outputs: list[str] = []
    move_of = mover(step)
    while not isinstance(move := move_of(prompt, outputs), str):
        call, text = move
        name, arguments = use_builtin(world, call.tool, call.argument, text)

        async def do(
            tool: str = call.tool,
            argument: str = call.argument,
            text: str = text,
            arguments: dict[str, Any] = arguments,
        ) -> tuple[Any, str]:
            result = world.use(tool, argument, text)
            return response_of(tool, arguments, result), result

        call_id = f"{step.name}-c{len(outputs)}"
        outputs.append(await program.tool(call_id, name, arguments, do, agent=who, parent=parent))
    await program.says({"type": "text", "text": move}, parent=parent)
    await program.hook(
        "SubagentStop",
        stop_hook_active=False,
        agent_transcript_path="",
        last_assistant_message=move,
        **who,
    )
    return move


def run(scenario: Scenario, directory: Path, *, connected: bool = True) -> Ran:
    root, project = directory / "runs", directory / "project"
    project.mkdir(parents=True)
    setup = adapted(root, project, claude_agent_coverage(), claude_files if connected else None)
    recorder = ClaudeAgentRecorder(setup.intake, agent=LEAD)
    world = World(scenario, project)

    async def work(program: ScriptedProgram, prompt: str) -> str:
        answers: list[str] = []
        while not isinstance(move := lead_move(scenario, answers), str):
            step, message = move
            call_id = f"lead-{step.name}"

            async def do(
                step: Step = step, message: str = message, call_id: str = call_id
            ) -> tuple[Any, str]:
                text = await subagent(program, world, step, message, call_id)
                content = [{"type": "text", "text": text}]
                return {"agentId": f"agent-{step.name}", "content": content}, text

            arguments = {"subagent_type": step.name, "description": "part", "prompt": message}
            answers.append(await program.tool(call_id, "Agent", arguments, do))
        await program.says({"type": "text", "text": move})
        return move

    asyncio.run(talk(recorder, work))
    runs = runs_by_agent(root)
    return Ran(root, runs[LEAD], runs, call_ids(scenario))


async def talk(recorder: ClaudeAgentRecorder, work: Any, prompt: str = "Prepare it.") -> str:
    options = ClaudeAgentOptions(hooks=recorder.hooks())
    answer = ""
    async with ClaudeSDKClient(options=options, transport=ScriptedProgram(work)) as client:
        await client.query(prompt, session_id=SESSION)
        async for message in client.receive_response():
            recorder.message(message)
            answer = getattr(message, "result", None) or answer
    return answer
