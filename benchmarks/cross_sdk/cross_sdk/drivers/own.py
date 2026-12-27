# Copyright (c) 2026 David Michael Indraputra

"""Our own agent loop: a lead that calls every other agent as a tool."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from nailong_agent_sdk.foundations.contracts import FinalTurn, ToolCall, ToolCallTurn
from nailong_agent_sdk.observability.telemetry_models import DecisionSource, TelemetryAuthority
from nailong_agent_sdk.starter import Agent, Decision, ModelSetup, dev_tools, tool

from ..outcome import Ran
from ..scenarios import Scenario, Step, World
from .common import LEAD, call_ids, lead_move, mover, runs_by_agent

_FILES = {"write_note": "write_file", "read_note": "read_file"}


class _Scripted:
    def __init__(self, act: Any) -> None:
        self._act = act

    async def next_turn(self, context: Any) -> Any:
        outputs = [
            str(item.result.model_dump(mode="json")) + item.message
            for item in context.observations
            if item.kind == "tool-result" and item.result is not None
        ]
        move = self._act(context.task.instructions, outputs)
        if isinstance(move, str):
            return FinalTurn(output={"status": "complete", "answer": move})
        call_id, name, arguments = move
        return ToolCallTurn(call=ToolCall(id=call_id, name=name, arguments=arguments))


def run(scenario: Scenario, directory: Path) -> Ran:
    root, project = directory / "runs", directory / "project"
    project.mkdir(parents=True)
    world = World(scenario, project)
    person = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="host")

    def build(name: str, act: Any, tools: list[Any]) -> Agent:
        return Agent(
            model=ModelSetup(_Scripted(act), "scripted", "scripted"),
            instructions="Do your part.",
            tools=tools,
            approve=lambda request: Decision(True, person),
            workspace=root,
            max_steps=12,
            name=name,
        )

    @tool(read_only=True)
    def measure(argument: str) -> str:
        """Measure one value."""
        return world.use("measure", argument)

    @tool(read_only=True)
    def put_aside(argument: str, text: str) -> str:
        """Keep a text."""
        return world.use("put_aside", argument, text)

    @tool(read_only=True)
    def take_back(argument: str) -> str:
        """Return a kept text."""
        return world.use("take_back", argument)

    files = dev_tools(project, allow_commands=False, record_writes=root)
    tools = [*files, measure, put_aside, take_back]
    helpers = {item.name: build(item.name, _act(item), tools) for item in scenario.steps}
    asks = [
        helper.as_tool(name=f"ask_{name}", description=f"Ask {name}.", read_only=True)
        for name, helper in helpers.items()
    ]

    def lead(received: str, outputs: list[str]) -> Any:
        move = lead_move(scenario, outputs)
        if isinstance(move, str):
            return move
        step, message = move
        return f"lead-{step.name}", f"ask_{step.name}", {"task": message}

    top = build(LEAD, lead, asks)
    try:
        asyncio.run(top.run("Prepare the report."))
    finally:
        for item in [top, *helpers.values()]:
            item.close()
    runs = runs_by_agent(root)
    return Ran(root, runs[LEAD], runs, call_ids(scenario))


def _act(step: Step) -> Any:
    move_of = mover(step)

    def act(received: str, outputs: list[str]) -> Any:
        move = move_of(received, outputs)
        if isinstance(move, str):
            return move
        call, text = move
        name = _FILES.get(call.tool, call.tool)
        arguments = {"path" if name in _FILES.values() else "argument": call.argument}
        if call.tool == "write_note":
            arguments["content"] = text + "\n"
        elif call.tool == "put_aside":
            arguments["text"] = text
        return f"{step.name}-c{len(outputs)}", name, arguments

    return act
