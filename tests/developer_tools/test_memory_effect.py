import json

import pytest

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.agent.model_recording import context_from_body, response_from_body
from nailong_agent_sdk.agent.model_replay import load_recorded_run
from nailong_agent_sdk.developer_tools.memory_effect import (
    EffectVerdict,
    WithoutMemory,
    instructed_memory,
    memory_effect,
    memory_uses,
    recorded_turn,
    without_memory,
)
from nailong_agent_sdk.developer_tools.redo_report import memory_origins, trace_text
from nailong_agent_sdk.starter import Agent, ModelSetup, tool
from tests.support.agents import arun, final, tool_call

LESSONS = [
    {"memory_ref": "lesson:l-1", "do": "Clone the driver above 86 loads."},
    {"memory_ref": "lesson:l-2", "do": "Launch the clock early for a memory."},
]
KNOWN = "Known:\n- clock: The slow corner is ss_0p72v. [discovery:d-1]\n- reset: Active low. [x]"


def says(text):
    return final({"status": "complete", "answer": text})


def recall_search(query: str) -> dict:
    """Search past work."""
    return {"lessons": LESSONS, "found": []}


def run(root, answer, model=None):
    turns = [tool_call("c1", "recall_search", {"query": "slow net"}), says(answer)]
    with Agent(
        model=ModelSetup(model or ScriptedModel(turns), "scripted", "s-1"),
        instructions=KNOWN,
        tools=[tool(recall_search)],
        workspace=root,
    ) as agent:
        said = arun(agent.run("Close timing."))
    return said


def test_it_names_each_item_shown_and_the_words_that_came_back(tmp_path):
    said = run(tmp_path, "It has 90 loads, above 86, so clone the driver above 86 loads.")
    uses = {item.memory_ref: item for item in memory_uses(tmp_path, said.result.task_id)}
    assert list(uses) == ["discovery:d-1", "lesson:l-1", "lesson:l-2"]
    assert uses["discovery:d-1"].turn == 1 and uses["lesson:l-1"].turn == 2
    assert "86" in uses["lesson:l-1"].words
    assert "clone the driver above" in uses["lesson:l-1"].words
    assert not uses["lesson:l-2"].left_a_trace and not uses["discovery:d-1"].left_a_trace


def test_a_lesson_followed_in_other_words_leaves_no_trace(tmp_path):
    said = run(tmp_path, "I duplicate the buffer.")
    assert not any(item.left_a_trace for item in memory_uses(tmp_path, said.result.task_id))


def test_an_item_is_taken_out_of_every_place_a_request_holds_it(tmp_path):
    said = run(tmp_path, "done")
    body = load_recorded_run(tmp_path, said.result.task_id)[1].request
    assert json.dumps(body).count("Clone the driver") >= 2
    left = without_memory(body, ["lesson:l-1", "discovery:d-1"])
    text = json.dumps(left)
    assert "Clone the driver" not in text and "ss_0p72v" not in text
    assert "Launch the clock early" in text and "Active low" in text
    assert context_from_body(left).iteration == 2


def test_an_item_cut_short_at_the_end_of_a_text_is_taken_out_too():
    text = '{"lessons":[{"memory_ref":"lesson:l-2","do":"b"},{"memory_ref":"lesson:l-1","do":"us'
    assert without_memory(text, ["lesson:l-1"]).endswith('"do":"b"},')
    assert without_memory("nothing here", ["lesson:l-1"]) == "nothing here"


def turn_of(body):
    return response_from_body({"turn": body})


class Reader:
    """Fails exactly when the lesson is in front of it, unless it does not listen."""

    def __init__(self, listens=True):
        self.listens = listens

    async def next_turn(self, context):
        if not context.observations:
            return turn_of(tool_call("c1", "recall_search", {"query": "slow net"}))
        told = "86 loads" in json.dumps(context.observations[0].result.preview)
        return turn_of(says("wrong" if told and self.listens else "right"))


def effect(tmp_path, reader, refs=("lesson:l-1",), wrong="wrong", repeats=8):
    number = iter(range(100))

    async def rerun(model):
        with Agent(
            model=ModelSetup(model, "scripted", "s-1"),
            instructions=KNOWN,
            tools=[tool(recall_search)],
            workspace=tmp_path / str(next(number)),
        ) as agent:
            said = await agent.run("Close timing.")
        return said.text == wrong

    return arun(memory_effect(refs, rerun=rerun, live_model=reader, repeats=repeats))


def test_leaving_the_item_out_tells_a_cause_from_a_bystander(tmp_path):
    caused = effect(tmp_path / "a", Reader)
    assert caused.verdict is EffectVerdict.CAUSED and caused.shown_with == 8
    assert (caused.failed_with, caused.failed_without) == (8, 0)
    ignored = effect(tmp_path / "b", lambda: Reader(listens=False))
    assert ignored.verdict is EffectVerdict.NO_DIFFERENCE_SEEN
    assert "a smaller effect is not ruled out" in ignored.summary
    helped = effect(tmp_path / "c", Reader, wrong="right")
    assert helped.verdict is EffectVerdict.PREVENTED


def test_one_recorded_turn_can_be_asked_again_instead_of_the_whole_task(tmp_path):
    said = run(tmp_path, "wrong")
    again = recorded_turn(
        tmp_path, said.result.task_id, lambda turn: turn.output["answer"] == "wrong"
    )
    found = arun(memory_effect(["lesson:l-1"], rerun=again, live_model=Reader, repeats=8))
    assert found.verdict is EffectVerdict.CAUSED and found.failed_without == 0
    with pytest.raises(ValueError, match="has no recorded turn 9"):
        recorded_turn(tmp_path, said.result.task_id, lambda turn: None, turn=9)


def test_an_item_that_was_never_shown_is_not_acquitted(tmp_path):
    found = effect(tmp_path, Reader, refs=("lesson:l-9",), repeats=2)
    assert found.verdict is EffectVerdict.UNDECIDED and "No run was shown it" in found.summary
    with pytest.raises(ValueError, match="refs is empty"):
        effect(tmp_path, Reader, refs=())


def test_a_trace_names_a_finding_that_stood_in_the_instructions(tmp_path):
    said = run(tmp_path, "The corner is ss_0p72v.")
    wrong = ("SS_0p72v",)
    (tmp_path / ".agent-artifacts").mkdir(exist_ok=True)
    report = trace_text(tmp_path, tmp_path, said.result.task_id, wrong)
    assert memory_origins(report) == []
    assert memory_origins(report, tmp_path, wrong) == ["discovery:d-1"]
    assert instructed_memory(tmp_path, [said.result.task_id, "no-such-run"], wrong) == [
        "discovery:d-1"
    ]


def test_the_model_without_an_item_counts_the_turns_it_changed(tmp_path):
    said = run(tmp_path, "done")
    turns = load_recorded_run(tmp_path, said.result.task_id)
    model = WithoutMemory(ScriptedModel([says("x")] * 2), ["lesson:l-1"])
    for item in turns:
        arun(model.next_turn(context_from_body(item.request)))
    assert model.removed == 1
