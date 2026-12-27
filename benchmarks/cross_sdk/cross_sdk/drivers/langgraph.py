# Copyright (c) 2026 David Michael Indraputra

"""LangGraph: one node per agent, each looping over a chat model and its tools. Not connected, a
node calls the functions behind its tools itself, which LangGraph reports to nobody."""

from __future__ import annotations

from pathlib import Path
from typing import Any, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

from nailong_agent_sdk.integrations.adaptation import file_rule
from nailong_agent_sdk.integrations.adaptation.langgraph import (
    LangGraphRecorder,
    langgraph_coverage,
)

from ..outcome import Ran
from ..scenarios import TAKES_TEXT, Scenario, Step, World
from .common import adapted, call_ids, mover, runs_by_agent


class ScriptedChat(BaseChatModel):
    act: Any

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **_: Any) -> Any:
        received = "\n".join(str(item.content) for item in messages if item.type == "human")
        outputs = [str(item.content) for item in messages if isinstance(item, ToolMessage)]
        move = self.act(received, outputs)
        if isinstance(move, str):
            reply = AIMessage(content=move)
        else:
            call_id, name, arguments = move
            reply = AIMessage(
                content="", tool_calls=[{"id": call_id, "name": name, "args": arguments}]
            )
        return ChatResult(generations=[ChatGeneration(message=reply)])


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


def tools_for(world: World) -> dict[str, Any]:
    @tool
    def measure(argument: str) -> str:
        """Measure one value."""
        return world.use("measure", argument)

    @tool
    def write_note(argument: str, text: str) -> str:
        """Write a file."""
        return world.use("write_note", argument, text)

    @tool
    def read_note(argument: str) -> str:
        """Read a file."""
        return world.use("read_note", argument)

    @tool
    def put_aside(argument: str, text: str) -> str:
        """Keep a text."""
        return world.use("put_aside", argument, text)

    @tool
    def take_back(argument: str) -> str:
        """Return a kept text."""
        return world.use("take_back", argument)

    return {item.name: item for item in (measure, write_note, read_note, put_aside, take_back)}


NOTES = file_rule(reads={"read_note": "argument"}, writes={"write_note": "argument"})


def run(scenario: Scenario, directory: Path, *, connected: bool = True) -> Ran:
    root, project = directory / "runs", directory / "project"
    project.mkdir(parents=True)
    setup = adapted(root, project, langgraph_coverage(), NOTES)
    recorder = LangGraphRecorder(setup.intake)
    tools = tools_for(World(scenario, project))
    names = [item.name for item in scenario.steps]

    def use(call: dict[str, Any]) -> ToolMessage:
        if connected:
            return tools[call["name"]].invoke(call)
        value = tools[call["name"]].func(**call["args"])
        return ToolMessage(value, tool_call_id=call["id"])

    def node(step: Step) -> Any:
        model = ScriptedChat(act=act_for(step))

        def work(state: dict[str, Any]) -> dict[str, Any]:
            needed = [state[name] for name in step.needs if name in state]
            messages: list[Any] = [HumanMessage("\n".join([f"Do {step.name}.", *needed]))]
            while True:
                reply = model.invoke(messages)
                messages.append(reply)
                if not reply.tool_calls:
                    return {step.name: reply.content}
                messages.extend(use(item) for item in reply.tool_calls)

        return work

    schema = TypedDict("schema", dict.fromkeys(names, str))  # type: ignore[operator]
    graph = StateGraph(schema)
    for before, step in zip([START, *names], scenario.steps, strict=False):
        view = TypedDict(f"view_{step.name}", dict.fromkeys(step.needs or names[:1], str))  # type: ignore[operator]
        graph.add_node(step.name, node(step), input_schema=view)
        graph.add_edge(before, step.name)
    graph.add_edge(names[-1], END)
    graph.compile().invoke({}, config={"callbacks": [recorder.callback]})
    runs = runs_by_agent(root)
    return Ran(root, runs[scenario.last], runs, call_ids(scenario))
