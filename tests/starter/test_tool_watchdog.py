import asyncio
import threading
import time

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.foundations.detached import abandoned_calls
from nailong_agent_sdk.starter import Agent, ModelSetup, tool


def scripted(*turns):
    return ModelSetup(ScriptedModel(list(turns)), "scripted", "scripted-1")


def call(name, ident):
    return {"type": "tool-call", "call": {"id": ident, "name": name, "arguments": {}}}


def final():
    return {"type": "final", "output": {"status": "complete", "answer": "done"}}


def test_a_timed_out_tool_is_reported_to_the_agent_and_holds_back_only_what_changes_things(
    tmp_path,
):
    release = threading.Event()
    ran = []
    still_running = []

    @tool
    def slow() -> str:
        """Block until released."""
        release.wait(10)
        ran.append("slow finished")
        return "late"

    @tool
    def writes() -> str:
        """Change something."""
        ran.append("writes ran")
        return "ok"

    @tool(read_only=True)
    def looks() -> str:
        """Read something."""
        still_running.extend(item.label for item in abandoned_calls())
        ran.append("looks ran")
        return "ok"

    setup = scripted(
        call("slow", "c1"), call("writes", "c2"), call("looks", "c3"), call("slow", "c4"), final()
    )
    agent = Agent(
        model=setup,
        instructions="Help.",
        tools=[slow, writes, looks],
        workspace=tmp_path / "w",
        tool_timeout_seconds=0.3,
    )
    try:
        answer = asyncio.run(agent.run("Go"))
        assert answer.ok, answer.reason
        assert still_running == ["slow"] and ran == ["looks ran"]
        failed = [
            entry.payload["result"]["error"]
            for entry in agent.services.audit_logs.iter_entries(answer.result.task_id)
            if entry.event_type.endswith("tool-result")
            and entry.payload["result"]["status"] == "failed"
        ]
        assert "still running in the background" in failed[0]
        assert 'Tool "writes" was not started' in failed[1]
        assert 'Tool "slow" was not started' in failed[2]
    finally:
        release.set()
        agent.close()
    deadline = time.monotonic() + 5
    while abandoned_calls() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert abandoned_calls() == [] and ran == ["looks ran", "slow finished"]


def test_a_tool_started_while_an_abandoned_one_runs_is_refused_with_the_reason(tmp_path):
    release = threading.Event()

    @tool
    def slow() -> str:
        """Block until released."""
        release.wait(10)
        return "late"

    @tool
    def after() -> str:
        """Run afterwards."""
        return "ok"

    async def scenario():
        try:
            await asyncio.wait_for(slow.run({}), 0.2)
        except TimeoutError:
            pass
        return await after.run({})

    try:
        result = asyncio.run(scenario())
    finally:
        release.set()
    assert result.status == "failed"
    assert 'Tool "after" was not started' in result.error and "slow" in result.error
