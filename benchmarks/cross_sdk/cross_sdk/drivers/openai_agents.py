# Copyright (c) 2026 David Michael Indraputra

"""OpenAI Agents SDK: a manager that uses every other agent as a tool. Not connected, the other
agents are not given the hooks."""

from __future__ import annotations

import asyncio
import json
from itertools import count
from pathlib import Path
from typing import Any

from agents import Agent, Model, ModelResponse, RunConfig, Runner, Usage, function_tool
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

from nailong_agent_sdk.integrations.adaptation import file_rule
from nailong_agent_sdk.integrations.adaptation.openai_agents import (
    OpenAIAgentsRecorder,
    openai_agents_coverage,
)

from ..outcome import Ran
from ..scenarios import TAKES_TEXT, Scenario, Step, World
from .common import LEAD, adapted, call_ids, lead_move, mover, runs_by_agent

_NUMBER = count()


class ScriptedResponses(Model):
    def __init__(self, act: Any) -> None:
        self._act = act

    async def get_response(
        self, system_instructions: Any, input: Any, *_: Any, **__: Any
    ) -> ModelResponse:  # noqa: A002
        items = [{"role": "user", "content": input}] if isinstance(input, str) else input
        received = "\n".join(str(item["content"]) for item in items if item.get("role") == "user")
        outputs = [
            str(item["output"]) for item in items if item.get("type") == "function_call_output"
        ]
        move = self._act(received, outputs)
        if isinstance(move, str):
            text = ResponseOutputText(text=move, type="output_text", annotations=[])
            reply: Any = ResponseOutputMessage(
                id=f"m{next(_NUMBER)}",
                content=[text],
                role="assistant",
                status="completed",
                type="message",
            )
        else:
            call_id, name, arguments = move
            reply = ResponseFunctionToolCall(
                arguments=json.dumps(arguments), call_id=call_id, name=name, type="function_call"
            )
        return ModelResponse(output=[reply], usage=Usage(), response_id=None)

    def stream_response(self, *_: Any, **__: Any) -> Any:
        raise NotImplementedError("The scripted model does not stream.")


def act_for(step: Step) -> Any:
    move_of = mover(step)

    def act(received: str, outputs: list[str]) -> Any:
        move = move_of(received, outputs)
        if isinstance(move, str):
            return move
        call, text = move
        arguments = {"argument": call.argument}
        if call.tool in TAKES_TEXT:
            arguments["text"] = text
        return f"{step.name}-c{len(outputs)}", call.tool, arguments

    return act


def tools_for(world: World) -> list[Any]:
    @function_tool
    def measure(argument: str) -> str:
        """Measure one value."""
        return world.use("measure", argument)

    @function_tool
    def write_note(argument: str, text: str) -> str:
        """Write a file."""
        return world.use("write_note", argument, text)

    @function_tool
    def read_note(argument: str) -> str:
        """Read a file."""
        return world.use("read_note", argument)

    @function_tool
    def put_aside(argument: str, text: str) -> str:
        """Keep a text."""
        return world.use("put_aside", argument, text)

    @function_tool
    def take_back(argument: str) -> str:
        """Return a kept text."""
        return world.use("take_back", argument)

    return [measure, write_note, read_note, put_aside, take_back]


NOTES = file_rule(reads={"read_note": "argument"}, writes={"write_note": "argument"})


def run(scenario: Scenario, directory: Path, *, connected: bool = True) -> Ran:
    root, project = directory / "runs", directory / "project"
    project.mkdir(parents=True)
    setup = adapted(root, project, openai_agents_coverage(), NOTES)
    recorder = OpenAIAgentsRecorder(setup.intake)
    tools = tools_for(World(scenario, project))
    quiet = RunConfig(tracing_disabled=True)

    def lead(received: str, outputs: list[str]) -> Any:
        move = lead_move(scenario, outputs)
        if isinstance(move, str):
            return move
        step, message = move
        return f"lead-{step.name}", f"ask_{step.name}", {"input": message}

    helpers = [
        Agent(name=step.name, model=ScriptedResponses(act_for(step)), tools=tools).as_tool(
            f"ask_{step.name}",
            f"Ask {step.name}.",
            hooks=recorder.hooks if connected else None,
            run_config=quiet,
        )
        for step in scenario.steps
    ]
    top = Agent(name=LEAD, model=ScriptedResponses(lead), tools=helpers)
    asyncio.run(
        Runner.run(top, "Prepare the report.", hooks=recorder.hooks, run_config=quiet, max_turns=20)
    )
    runs = runs_by_agent(root)
    return Ran(root, runs[LEAD], runs, call_ids(scenario))
