import asyncio

import pytest

pytest.importorskip("claude_agent_sdk")

from cross_sdk.drivers.claude_agent import SESSION, talk

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.developer_tools.agent_handoffs import agent_handoffs
from nailong_agent_sdk.integrations.adaptation import RunIntake
from nailong_agent_sdk.integrations.adaptation.claude_agent import (
    ClaudeAgentRecorder,
    claude_agent_coverage,
    claude_files,
)
from nailong_agent_sdk.integrations.adaptation.kit import (
    CALL_ID,
    FINDER,
    ITEM,
    PLANTED,
    WRITER,
    run_kit,
)


def text(value):
    return {"type": "text", "text": value}


async def spawn(program, call_id, kind, prompt, body, *, start=None):
    who = {"agent_id": f"id-{call_id}", "agent_type": kind}

    async def do():
        await program.hook("SubagentStart", **who)
        if start is not None:
            await start.wait()
        answer = await body(who)
        await program.hook(
            "SubagentStop",
            stop_hook_active=False,
            agent_transcript_path="",
            last_assistant_message=answer,
            **who,
        )
        return {"agentId": who["agent_id"], "content": [text(answer)]}, answer

    arguments = {"subagent_type": kind, "description": "x", "prompt": prompt}
    return await program.tool(call_id, "Agent", arguments, do)


def team(task):
    recorder = ClaudeAgentRecorder(task.intake)

    async def work(program, prompt):
        async def finds(who):
            async def do():
                found = task.look_up(ITEM)
                return [text(found)], found

            name = "mcp__shop__look_up"
            return await program.tool(CALL_ID, name, {"item": ITEM}, do, agent=who, parent="s1")

        async def writes(who):
            return f"report: {found}"

        found = await spawn(program, "s1", FINDER, "find it", finds)
        return await spawn(program, "s2", WRITER, f"write: {found}", writes)

    asyncio.run(talk(recorder, work))


def test_a_session_with_subagents_passes_the_kit_at_the_controlled_level(tmp_path):
    report = run_kit(claude_agent_coverage(), team, tmp_path, gated=True)
    assert report.problems == []


def recording(tmp_path, **options):
    services = AgentRuntimeServices.open(tmp_path)
    recorder = ClaudeAgentRecorder(RunIntake(services, claude_agent_coverage(), **options))
    return services, recorder


def test_subagents_of_one_type_started_together_are_tied_when_their_calls_return(tmp_path):
    _, recorder = recording(tmp_path)

    async def work(program, prompt):
        both_asked = asyncio.Event()

        def says(value):
            async def body(who):
                return value

            return body

        async def later():
            await asyncio.sleep(0.05)
            both_asked.set()

        first = spawn(program, "s1", "scout", "look left", says("left"), start=both_asked)
        second = spawn(program, "s2", "scout", "look right", says("right"), start=both_asked)
        await asyncio.gather(first, second, later())
        return "done"

    asyncio.run(talk(recorder, work))
    handoffs = {item.sender_tool_call_id: item for item in agent_handoffs(tmp_path)}
    assert set(handoffs) == {"s1", "s2"} and recorder.intake.open_runs == []
    for item in handoffs.values():
        assert str(item.message_check) == str(item.answer_check) == "pass"


def test_a_recorder_that_fails_refuses_the_call_when_a_gate_is_set(tmp_path):
    _, recorder = recording(tmp_path, gate=lambda call: None)
    recorder.intake.started = None
    given = {
        "hook_event_name": "PreToolUse",
        "session_id": SESSION,
        "tool_name": "Bash",
        "tool_input": {"command": "x"},
        "tool_use_id": "t",
    }
    answer = asyncio.run(recorder.handle(given, "t", {}))["hookSpecificOutput"]
    assert answer["permissionDecision"] == "deny"
    assert "could not be checked: TypeError" in answer["permissionDecisionReason"]
    (matcher,) = recorder.hooks()["PreToolUse"]
    assert matcher.on_failure == "block"


def test_a_failed_tool_and_a_second_prompt_are_recorded(tmp_path):
    services, recorder = recording(tmp_path)

    async def work(program, prompt):
        async def do():
            raise OSError("no such file")

        return await program.tool("t1", "Bash", {"command": "cat x"}, do)

    asyncio.run(talk(recorder, work, "first"))
    asyncio.run(talk(recorder, work, "second"))
    runs = services.telemetry.run_ids_for_event("agent.run-started")
    results = [
        services.result_journal.read(handle)["result"]
        for run_id in runs
        for handle in services.result_journal.handles_of(run_id)
    ]
    assert len(runs) == 2 and [item["error"] for item in results] == ["no such file"] * 2


def test_the_file_rule_reads_the_sdks_own_file_tools():
    file = {"content": "two\n", "startLine": 2}
    read = claude_files("Read", {"file_path": "a"}, {"type": "text", "file": file})
    assert (read.path, read.text, read.first_line) == ("a", "two\n", 1)
    assert claude_files("Write", {"file_path": "a"}, None).path == "a"
    assert claude_files("Bash", {"command": PLANTED}, None) is None
