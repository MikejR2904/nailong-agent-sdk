import asyncio

import pytest

pytest.importorskip("agent_hooks")

import agent_hooks as hooks

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.integrations.adaptation import RunIntake, Sight, SupportLevel, only_tools
from nailong_agent_sdk.integrations.adaptation.agent_hooks import (
    AgentHooksControl,
    agent_hooks_coverage,
)

CALL = {"call_id": "c1", "name": "delete", "args": {"path": "a"}}


def host(tmp_path, gate):
    services = AgentRuntimeServices.open(tmp_path)
    intake = RunIntake(services, agent_hooks_coverage(), gate=gate)
    emitter = hooks.InterceptionEmitter()
    emitter.register(AgentHooksControl(intake), "nailong")
    build = hooks.AgentContextBuilder(agent_id="cleaner", framework="any", session_id="s")

    async def session():
        await emitter.emit(build.agent_startup(tools_registered=["delete"]))
        await emitter.emit(build.input(content="clean up"))
        try:
            await emitter.emit(build.pre_tool_call(**CALL))
            await emitter.emit(build.post_tool_call(**CALL, value="deleted"))
        finally:
            await emitter.emit(build.output(content="finished"))
            await emitter.emit(build.agent_shutdown(reason="done"))

    return services, intake, session


def results(services):
    (run,) = services.telemetry.run_ids_for_event("agent.terminated")
    journal = services.result_journal
    return [journal.read(handle)["result"] for handle in journal.handles_of(run)]


def test_a_host_that_follows_the_contract_is_stopped_by_our_rule(tmp_path):
    services, intake, session = host(tmp_path, only_tools({"cleaner": ["list"]}))
    with pytest.raises(hooks.InterceptionBlocked):
        asyncio.run(session())
    (result,) = results(services)
    assert (result["status"], result["error"]) == (
        "blocked",
        'Agent "cleaner" may not use tool "delete".',
    )


def test_an_allowed_call_is_recorded_and_the_level_stays_honest(tmp_path):
    services, intake, session = host(tmp_path, only_tools({"*": ["delete"]}))
    asyncio.run(session())
    assert [item["output"] for item in results(services)] == ["deleted"]
    assert intake.coverage.level is SupportLevel.RECORDED
    assert Sight.REFUSALS in intake.coverage.sees
