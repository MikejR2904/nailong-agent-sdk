import asyncio

import pytest

pytest.importorskip("agents")

from agents import Agent, RunConfig, Runner, function_tool
from cross_sdk.drivers.openai_agents import ScriptedResponses

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.developer_tools.agent_handoffs import RunText, agent_handoffs
from nailong_agent_sdk.integrations.adaptation import CallRefused, RunIntake, refusal_in
from nailong_agent_sdk.integrations.adaptation.kit import (
    CALL_ID,
    FINDER,
    ITEM,
    PLANTED,
    REFUSAL,
    WRITER,
    run_kit,
)
from nailong_agent_sdk.integrations.adaptation.openai_agents import (
    OpenAIAgentsRecorder,
    openai_agents_coverage,
)

QUIET = RunConfig(tracing_disabled=True)


def finds(received, outputs):
    return outputs[-1] if outputs else (CALL_ID, "look_up", {"item": ITEM})


def repeats(received, outputs):
    return outputs[-1] if outputs else received


def look_up_tool(call):
    @function_tool
    def look_up(item: str) -> str:
        """Look a price up."""
        return call(item)

    return look_up


def run(agent, recorder, prompt="go"):
    return asyncio.run(Runner.run(agent, prompt, hooks=recorder.hooks, run_config=QUIET))


def one_after_the_other(task):
    recorder = OpenAIAgentsRecorder(task.intake)
    finder = Agent(name=FINDER, model=ScriptedResponses(finds), tools=[look_up_tool(task.look_up)])
    writer = Agent(name=WRITER, model=ScriptedResponses(repeats))
    found = run(recorder.guarded(finder), recorder).final_output
    run(writer, recorder, f"write: {found}")


def by_handoff(task):
    recorder = OpenAIAgentsRecorder(task.intake)

    def finds_and_hands_over(received, outputs):
        return ("h1", "transfer_to_writer", {}) if outputs else finds(received, outputs)

    writer = Agent(name=WRITER, model=ScriptedResponses(lambda received, outputs: outputs[0]))
    finder = Agent(
        name=FINDER,
        model=ScriptedResponses(finds_and_hands_over),
        tools=[look_up_tool(task.look_up)],
        handoffs=[writer],
    )
    run(recorder.guarded(finder), recorder)


def as_tools(task):
    recorder = OpenAIAgentsRecorder(task.intake)

    def leads(received, outputs):
        moves = [
            ("l1", "ask_finder", {"input": "find it"}),
            ("l2", "ask_writer", {"input": f"write: {(outputs or [''])[-1]}"}),
        ]
        return outputs[-1] if len(outputs) == 2 else moves[len(outputs)]

    finder = Agent(name=FINDER, model=ScriptedResponses(finds), tools=[look_up_tool(task.look_up)])
    writer = Agent(name=WRITER, model=ScriptedResponses(repeats))
    asks = [
        helper.as_tool(f"ask_{helper.name}", "Ask.", hooks=recorder.hooks, run_config=QUIET)
        for helper in (recorder.guarded(finder), writer)
    ]
    run(Agent(name="lead", model=ScriptedResponses(leads), tools=asks), recorder)


@pytest.mark.parametrize("team", [one_after_the_other, as_tools])
def test_a_team_passes_the_kit_at_the_controlled_level(tmp_path, team):
    assert run_kit(openai_agents_coverage(), team, tmp_path, gated=True).problems == []


def test_a_conversation_handed_over_is_one_run_per_agent(tmp_path):
    report = run_kit(openai_agents_coverage(), by_handoff, tmp_path)
    assert [item for item in report.problems if "model turns" not in item] == []
    (handoff,) = agent_handoffs(tmp_path / "plain")
    assert (handoff.sender_agent, handoff.sender_tool) == (FINDER, "transfer_to_writer")
    assert not handoff.sources[0].inferred
    passed_on = RunText(tmp_path / "plain").answer(handoff.sources[0].run_id)
    assert PLANTED in passed_on


def recording(tmp_path, **options):
    services = AgentRuntimeServices.open(tmp_path)
    intake = RunIntake(services, openai_agents_coverage(), **options)
    return services, OpenAIAgentsRecorder(intake)


def test_without_the_guard_the_hooks_stop_the_call_by_ending_the_run(tmp_path):
    ran = []
    services, recorder = recording(tmp_path, gate=lambda call: REFUSAL)
    agent = Agent(name="solo", model=ScriptedResponses(finds), tools=[look_up_tool(ran.append)])
    with pytest.raises(Exception, match=REFUSAL) as stopped:
        run(agent, recorder)
    assert refusal_in(stopped.value).call.tool == "look_up"
    assert ran == [] and len(recorder.failed(stopped.value)) == 1
    assert recorder.intake.open_runs == []


def test_a_handoff_can_be_refused_before_the_next_agent_starts(tmp_path):
    started = []
    services, recorder = recording(
        tmp_path, gate=lambda call: "no" if call.tool.startswith("transfer_to") else None
    )
    writer = Agent(name=WRITER, model=ScriptedResponses(lambda *seen: started.append(1) or "x"))
    finder = Agent(
        name=FINDER,
        model=ScriptedResponses(lambda *seen: ("h1", "transfer_to_writer", {})),
        handoffs=[writer],
    )
    with pytest.raises(CallRefused, match="transfer_to_writer"):
        run(finder, recorder)
    assert started == []


def test_the_same_agent_used_twice_at_once_stays_two_runs(tmp_path):
    services, recorder = recording(tmp_path)
    helper = Agent(name="helper", model=ScriptedResponses(repeats))

    async def both():
        await asyncio.gather(
            *(
                Runner.run(helper, f"say the number {n}", hooks=recorder.hooks, run_config=QUIET)
                for n in range(6)
            )
        )

    asyncio.run(both())
    texts = RunText(tmp_path)
    runs = services.telemetry.run_ids_for_event("agent.run-started")
    assert len(runs) == 6 and all(texts.task(item) == texts.answer(item) for item in runs)
