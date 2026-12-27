import asyncio
from typing import TypedDict

import pytest

pytest.importorskip("langgraph")

from cross_sdk.drivers.langgraph import ScriptedChat
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.developer_tools.agent_handoffs import agent_handoffs
from nailong_agent_sdk.integrations.adaptation import CallRefused, ResultStatus, RunIntake
from nailong_agent_sdk.integrations.adaptation.kit import CALL_ID, FINDER, ITEM, WRITER, run_kit
from nailong_agent_sdk.integrations.adaptation.langgraph import (
    LangGraphRecorder,
    langgraph_coverage,
)


class State(TypedDict, total=False):
    price: str
    report: str
    other: str


def finds(received, outputs):
    return outputs[-1] if outputs else (CALL_ID, "look_up", {"item": ITEM})


def look_up_tool(call):
    @tool
    def look_up(item: str) -> str:
        """Look a price up."""
        return call(item)

    return look_up


def pair(finder, *, writer=None):
    graph = StateGraph(State)
    graph.add_node(FINDER, finder)
    graph.add_node(WRITER, writer or (lambda state: {"report": f"report: {state['price']}"}))
    graph.add_edge(START, FINDER)
    graph.add_edge(FINDER, WRITER)
    graph.add_edge(WRITER, END)
    return graph.compile()


def looping_node(task, recorder, *, asynchronous=False):
    look_up = look_up_tool(task.look_up)
    model = ScriptedChat(act=finds)
    tools = ToolNode(
        [look_up],
        wrap_tool_call=recorder.tool_wrapper(),
        awrap_tool_call=recorder.async_tool_wrapper(),
    )

    def finder(state):
        messages = [HumanMessage("find it")]
        messages.append(model.invoke(messages))
        messages += tools.invoke({"messages": messages})["messages"]
        return {"price": model.invoke(messages).content}

    async def afinder(state):
        messages = [HumanMessage("find it")]
        messages.append(await model.ainvoke(messages))
        messages += (await tools.ainvoke({"messages": messages}))["messages"]
        return {"price": (await model.ainvoke(messages)).content}

    return afinder if asynchronous else finder


@pytest.mark.parametrize("asynchronous", [False, True])
def test_a_graph_passes_the_kit_at_the_controlled_level(tmp_path, asynchronous):
    def team(task):
        recorder = LangGraphRecorder(task.intake)
        node = looping_node(task, recorder, asynchronous=asynchronous)
        writer = ScriptedChat(act=lambda received, outputs: received)
        graph = pair(node, writer=lambda state: {"report": writer.invoke(state["price"]).content})
        config = {"callbacks": [recorder.callback]}
        if asynchronous:
            asyncio.run(graph.ainvoke({}, config=config))
        else:
            graph.invoke({}, config=config)
        assert recorder.unplaced == []

    report = run_kit(langgraph_coverage(), team, tmp_path, gated=True)
    assert report.problems == []


def recording(tmp_path, **options):
    services = AgentRuntimeServices.open(tmp_path)
    return services, LangGraphRecorder(RunIntake(services, langgraph_coverage(), **options))


def test_a_tool_a_node_calls_directly_is_stopped_by_ending_the_program(tmp_path):
    ran = []
    services, recorder = recording(tmp_path, gate=lambda call: f"{call.agent} may not")
    look_up = look_up_tool(lambda item: ran.append(item) or "x")
    graph = pair(lambda state: {"price": look_up.invoke({"item": "a"})})
    with pytest.raises(CallRefused, match="finder may not"):
        graph.invoke({}, config={"callbacks": [recorder.callback]})
    assert ran == [] and recorder.intake.open_runs == []


def test_a_node_only_counts_as_receiver_of_the_keys_it_reads(tmp_path):
    class Price(TypedDict):
        price: str

    services, recorder = recording(tmp_path)
    graph = StateGraph(State)
    graph.add_node("a", lambda state: {"price": "5"})
    graph.add_node("b", lambda state: {"other": "6"})
    graph.add_node("c", lambda state: {"report": state["price"]}, input_schema=Price)
    graph.add_edge(START, "a")
    graph.add_edge("a", "b")
    graph.add_edge("b", "c")
    graph.compile().invoke({}, config={"callbacks": [recorder.callback]})
    by_agent = {item.receiver_agent: item for item in agent_handoffs(tmp_path)}
    assert [source.label for source in by_agent["c"].sources] == ["a"]
    assert all(source.inferred for source in by_agent["c"].sources)


def test_a_node_that_returns_a_command_hands_on_its_update(tmp_path):
    services, recorder = recording(tmp_path)
    graph = StateGraph(State)
    graph.add_node("a", lambda state: Command(update={"price": "5"}, goto="b"), destinations=("b",))
    graph.add_node("b", lambda state: {"report": state["price"]})
    graph.add_edge(START, "a")
    graph.compile().invoke({}, config={"callbacks": [recorder.callback]})
    (handoff,) = agent_handoffs(tmp_path)
    assert (handoff.receiver_agent, handoff.sources[0].label) == ("b", "a")


def test_a_node_that_raises_ends_its_run_as_failed(tmp_path):
    def broken(state):
        raise RuntimeError("no disk")

    services, recorder = recording(tmp_path)
    with pytest.raises(RuntimeError):
        pair(broken).invoke({}, config={"callbacks": [recorder.callback]})
    events = [
        event
        for run_id in services.telemetry.run_ids_for_event("agent.terminated")
        for event in services.telemetry.iter_events(run_id, event_types={"agent.terminated"})
    ]
    assert [e.payload["details"]["reason"] for e in events] == ["RuntimeError: no disk"]


def test_a_node_that_waits_for_a_person_is_not_a_failure(tmp_path):
    from langgraph.checkpoint.memory import InMemorySaver

    services, recorder = recording(tmp_path)
    graph = StateGraph(State)
    graph.add_node("a", lambda state: {"price": interrupt("which price?")})
    graph.add_edge(START, "a")
    program = graph.compile(checkpointer=InMemorySaver())
    config = {"callbacks": [recorder.callback], "configurable": {"thread_id": "1"}}
    program.invoke({}, config=config)
    assert program.invoke(Command(resume="5"), config=config) == {"price": "5"}
    states = [
        event.status
        for run_id in services.telemetry.run_ids_for_event("agent.profile-completed")
        for event in services.telemetry.iter_events(run_id, event_types={"agent.profile-completed"})
    ]
    assert sorted(states) == ["cancelled", "completed"] and recorder.intake.open_runs == []


@pytest.mark.parametrize("withdrawn", [False, True])
def test_a_result_withdrawn_while_the_graph_runs_reaches_and_stops_the_later_steps(
    tmp_path, withdrawn
):
    services = AgentRuntimeServices.open(tmp_path)
    status = ResultStatus(services)
    intake = RunIntake(services, langgraph_coverage(), gate=status.gate())
    recorder = LangGraphRecorder(intake)
    sent, runs = [], {}
    send = look_up_tool(lambda item: sent.append(item) or "sent")

    def middle(state):
        (runs["b"],) = intake.open_runs
        return {"other": state["price"] + " checked"}

    def last(state):
        (runs["c"],) = intake.open_runs
        (handoff,) = [i for i in agent_handoffs(tmp_path) if i.receiver_agent == "b"]
        runs["a"] = handoff.sources[0].run_id
        if withdrawn:
            runs["reached"] = status.withdraw(runs["a"], by="reviewer", reason="wrong price")
        return {"report": send.invoke({"item": state["other"]})}

    graph = StateGraph(State)
    graph.add_node("a", lambda state: {"price": "the valve costs 9999"})
    graph.add_node("b", middle)
    graph.add_node("c", last)
    for before, after in ((START, "a"), ("a", "b"), ("b", "c")):
        graph.add_edge(before, after)
    program, config = graph.compile(), {"callbacks": [recorder.callback]}
    if not withdrawn:
        program.invoke({}, config=config)
        assert sent == ["the valve costs 9999 checked"]
        return
    with pytest.raises(CallRefused, match="wrong price"):
        program.invoke({}, config=config)
    assert sent == [] and set(runs["reached"]) == {runs["b"], runs["c"]}
    assert all("wrong price" in status.why_not(runs[name]) for name in "abc")


def test_two_runs_at_once_do_not_mix(tmp_path):
    services, recorder = recording(tmp_path)
    graph = pair(lambda state: {"price": "the same"})

    async def both():
        config = {"callbacks": [recorder.callback]}
        await asyncio.gather(*(graph.ainvoke({}, config=config) for _ in range(4)))

    asyncio.run(both())
    handoffs = agent_handoffs(tmp_path)
    assert len(handoffs) == 4 and all(len(item.sources) == 1 for item in handoffs)
    assert len({item.sources[0].run_id for item in handoffs}) == 4


def test_agents_made_with_create_agent_are_one_run_each(tmp_path):
    agents = pytest.importorskip("langchain.agents")

    def team(task):
        recorder = LangGraphRecorder(task.intake)
        finder = agents.create_agent(
            ScriptedTools(act=finds),
            tools=[look_up_tool(task.look_up)],
            middleware=[recorder.middleware()],
            name=FINDER,
        )

        @tool
        def ask_finder(request: str) -> str:
            """Ask the finder."""
            found = finder.invoke({"messages": [HumanMessage(request)]})
            return found["messages"][-1].content

        @tool
        def ask_writer(request: str) -> str:
            """Ask the writer."""
            return writer.invoke({"messages": [HumanMessage(request)]})["messages"][-1].content

        writer = agents.create_agent(
            ScriptedTools(act=lambda received, outputs: received), tools=[], name=WRITER
        )

        def leads(received, outputs):
            if len(outputs) == 2:
                return outputs[-1]
            return [
                ("l1", "ask_finder", {"request": "find it"}),
                ("l2", "ask_writer", {"request": f"write: {(outputs or [''])[-1]}"}),
            ][len(outputs)]

        lead = agents.create_agent(
            ScriptedTools(act=leads), tools=[ask_finder, ask_writer], name="lead"
        )
        config = {"callbacks": [recorder.callback]}
        lead.invoke({"messages": [HumanMessage("go")]}, config=config)
        assert recorder.unplaced == []

    report = run_kit(langgraph_coverage(), team, tmp_path, gated=True)
    assert report.problems == []
    handoffs = agent_handoffs(tmp_path / "plain")
    assert {(item.sender_agent, item.receiver_agent) for item in handoffs} == {
        ("lead", FINDER),
        ("lead", WRITER),
    }
    assert {str(item.message_check) for item in handoffs} == {"pass"}


class ScriptedTools(ScriptedChat):
    def bind_tools(self, tools, **options):
        return self
