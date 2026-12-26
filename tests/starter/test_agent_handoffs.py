import asyncio
import contextvars
import threading

import pytest

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.agent.verification import VerificationStatus
from nailong_agent_sdk.developer_tools.agent_handoffs import agent_handoffs
from nailong_agent_sdk.developer_tools.attribute_lineage import (
    InputKind,
    OriginKind,
    attribute_lineage,
)
from nailong_agent_sdk.foundations.hashing import canonical_json, sha256_hex
from nailong_agent_sdk.starter import Agent, ModelSetup, tool
from nailong_agent_sdk.starter.handoffs import AnswerSource, answers_given
from nailong_agent_sdk.tools.artifacts import ArtifactStore


def says(text):
    return {"type": "final", "output": {"status": "complete", "answer": text}}


def calls(call_id, name, /, **arguments):
    return {"type": "tool-call", "call": {"id": call_id, "name": name, "arguments": arguments}}


def agent(root, name, turns, tools=()):
    return Agent(
        model=ModelSetup(ScriptedModel(turns), "script", "script"),
        instructions="work",
        tools=list(tools),
        workspace=root,
        max_steps=6,
        name=name,
    )


def run(built, prompt):
    try:
        return asyncio.run(built.run(prompt))
    finally:
        built.close()


def lead_and_helper(root, helper_turns, *, task="find the value", tools=()):
    helper = agent(root, "helper", helper_turns, tools)
    asks = helper.as_tool(name="ask_helper", description="Ask.", read_only=True)
    lead = agent(root, "lead", [calls("c1", "ask_helper", task=task), says("done")], [asks])
    answer = run(lead, "go")
    helper.close()
    return answer.result.task_id


def trace(root, run_id):
    ArtifactStore(root).write_text("seed.txt", "clean")
    return attribute_lineage(
        root,
        root,
        run_id,
        lambda path, content: b"BAD" in content,
        is_defective_result=lambda name, arguments, result: "BAD" in canonical_json(result),
    )


def test_a_helper_run_records_who_asked_it_and_both_sides_agree(tmp_path):
    lead = lead_and_helper(tmp_path, [says("the value is 7")])
    (handoff,) = agent_handoffs(tmp_path)
    assert (handoff.sender_run_id, handoff.sender_tool_call_id) == (lead, "c1")
    assert (handoff.sender_agent, handoff.receiver_agent) == ("lead", "helper")
    assert handoff.message_sha256 == sha256_hex("find the value")
    assert handoff.answer_status == "completed"
    assert handoff.message_check is handoff.answer_check is VerificationStatus.PASS
    assert agent_handoffs(tmp_path, ["someone-else"]) == []


def test_a_run_nobody_handed_over_records_no_handoff(tmp_path):
    run(agent(tmp_path, "solo", [says("done")]), "go")
    assert agent_handoffs(tmp_path) == []


def test_a_bad_answer_is_traced_into_the_helper_that_gave_it(tmp_path):
    lead = lead_and_helper(tmp_path, [says("the value is BAD")])
    result = trace(tmp_path, lead)
    (handoff,) = agent_handoffs(tmp_path)
    assert result.origin_kind is OriginKind.AGENT_MESSAGE
    assert result.origin_run_id == handoff.receiver_run_id
    assert result.origin_input.kind is InputKind.AGENT_ANSWER
    assert [hop.run_id for hop in result.hops] == [lead]
    assert "began in its own output" in result.origin_reason


def test_the_trace_goes_through_the_helper_to_the_tool_that_misled_it(tmp_path):
    @tool(read_only=True)
    def lookup(name: str) -> str:
        """Look a value up."""
        return "BAD 7"

    turns = [calls("h1", "lookup", name="supply"), says("the value is BAD")]
    lead = lead_and_helper(tmp_path, turns, tools=[lookup])
    result = trace(tmp_path, lead)
    assert result.origin_kind is OriginKind.EXTERNAL_INPUT
    assert result.origin_input.tool_call_id == "h1"
    assert result.origin_run_id.startswith("helper-") and len(result.hops) == 2


def test_a_helper_that_was_told_the_bad_value_is_not_blamed_for_repeating_it(tmp_path):
    lead = lead_and_helper(tmp_path, [says("BAD confirmed")], task="confirm BAD")
    result = trace(tmp_path, lead)
    assert result.origin_kind is OriginKind.NONE
    assert "both the arguments and the result" in result.origin_reason


def test_a_task_started_with_earlier_answers_is_traced_to_the_run_that_gave_the_bad_one(tmp_path):
    first = run(agent(tmp_path, "first", [says("all fine")]), "one")
    second = run(agent(tmp_path, "second", [says("value BAD")]), "two")
    given = [
        AnswerSource("one", first.result.task_id, first.text),
        AnswerSource("two", second.result.task_id, second.text),
    ]
    with answers_given(given):
        last = run(agent(tmp_path, "last", [says("report")]), f"{first.text}\n{second.text}")
    (handoff,) = agent_handoffs(tmp_path)
    assert handoff.sender_run_id is None and handoff.message_check is VerificationStatus.UNKNOWN
    assert [item.answer_check for item in handoff.sources] == [VerificationStatus.PASS] * 2
    result = trace(tmp_path, last.result.task_id)
    assert result.origin_kind is OriginKind.AGENT_MESSAGE
    assert result.origin_run_id == second.result.task_id


def test_named_answers_belong_to_the_run_they_were_given_to_and_not_to_its_helpers(tmp_path):
    with answers_given([AnswerSource("old", None, "kept from an earlier session")]):
        lead_and_helper(tmp_path, [says("fine")])
    by_agent = {item.receiver_agent: item for item in agent_handoffs(tmp_path)}
    assert [item.label for item in by_agent["lead"].sources] == ["old"]
    assert by_agent["lead"].sources[0].answer_check is VerificationStatus.UNKNOWN
    assert by_agent["helper"].sources == []


@pytest.mark.parametrize("copied", [True, False])
def test_a_thread_keeps_the_link_only_when_it_carries_the_context(tmp_path, copied):
    helper = agent(tmp_path, "helper", [says("fine")])

    @tool(read_only=True)
    def start(task: str) -> str:
        """Start a helper in a thread."""
        work = lambda: asyncio.run(helper.run(task))  # noqa: E731
        target = (lambda c=contextvars.copy_context(): c.run(work)) if copied else work
        thread = threading.Thread(target=target)
        thread.start()
        thread.join()
        return "started"

    run(agent(tmp_path, "lead", [calls("c1", "start", task="x"), says("done")], [start]), "go")
    helper.close()
    assert len(agent_handoffs(tmp_path)) == int(copied)
