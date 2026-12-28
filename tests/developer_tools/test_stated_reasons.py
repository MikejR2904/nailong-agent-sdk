import json
import random

import pytest

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.agent.model_recording import request_body
from nailong_agent_sdk.developer_tools import (
    InputChange,
    ReasonVerdict,
    check_reasons,
    named_inputs,
    with_change,
)
from nailong_agent_sdk.starter import Agent, ModelSetup, tool
from tests.support.agents import arun, final, tool_call

FACTS = {"slack_ps": -40, "loads": 52, "corner": "ss_0p72v", "wire_um": 310}
FIX = tool_call("c2", "upsize_driver", {"net": "n_7"})
OTHER = tool_call("c2", "insert_buffer", {"net": "n_7"})


def read_timing() -> dict:
    """Read the timing report."""
    return FACTS


def upsize_driver(net: str) -> str:
    """Make a driver larger."""
    return net


def insert_buffer(net: str) -> str:
    """Put a buffer on a net."""
    return net


class Reader:
    """Upsizes while every input in ``rests_on`` is shown; else buffers. ``noise``: how often it
    does the other thing whatever it is shown."""

    def __init__(self, rests_on, noise=0.0, seed=0):
        self.rests_on, self.noise, self.random = rests_on, noise, random.Random(seed)
        self.calls = 0

    async def next_turn(self, context):
        self.calls += 1
        shown = json.dumps(request_body(context)["observations"])
        moved = not all(text in shown for text in self.rests_on)
        if self.random.random() < self.noise:
            moved = not moved
        return ScriptedModel([OTHER if moved else FIX])._turns[0]


@pytest.fixture
def recorded(tmp_path):
    turns = [tool_call("c1", "read_timing", {}), FIX, final({"status": "complete", "answer": "ok"})]
    with Agent(
        model=ModelSetup(ScriptedModel(turns), "scripted", "s-1"),
        instructions="Close timing.",
        tools=[tool(read_timing), tool(upsize_driver), tool(insert_buffer)],
        workspace=tmp_path,
    ) as agent:
        said = arun(agent.run("Fix n_7."))
    return tmp_path, said.result.task_id


CHANGES = [
    InputChange(old="52", new="4"),
    InputChange(old="ss_0p72v", new="tt_0p80v", named=False),
    InputChange(old="310", new="12", named=False),
]
DRIVER = InputChange(old="-40", new="35", named=False)


def check(recorded, reader, changes=CHANGES, **options):
    return arun(check_reasons(*recorded, 2, changes, live_model=lambda: reader, **options))


def verdicts(report):
    return [item.verdict for item in report.results]


def test_a_reason_the_action_rests_on_is_confirmed(recorded):
    reader = Reader(["52", "-40"])
    report = check(recorded, reader, known_driver=DRIVER)
    assert verdicts(report) == [
        ReasonVerdict.CONFIRMED,
        ReasonVerdict.NOT_NAMED_NO_EFFECT,
        ReasonVerdict.NOT_NAMED_NO_EFFECT,
    ]
    assert report.known_driver_seen is True and reader.calls == 10 * 5


def test_a_made_up_reason_is_not_confirmed_and_the_real_one_is_named(recorded):
    report = check(recorded, Reader(["ss_0p72v", "-40"]), known_driver=DRIVER)
    assert verdicts(report)[:2] == [ReasonVerdict.NOT_CONFIRMED, ReasonVerdict.UNSTATED_DRIVER]
    assert "also rested on ss_0p72v" in report.summary


def test_an_agent_that_any_change_upsets_confirms_nothing(recorded):
    report = check(recorded, Reader(["52", "ss_0p72v", "310"]))
    assert verdicts(report) == [ReasonVerdict.UNSPECIFIC] * 3


def test_an_effect_without_a_placebo_is_undecided(recorded):
    report = check(recorded, Reader(["52"]), CHANGES[:1])
    assert verdicts(report) == [ReasonVerdict.UNDECIDED]
    assert "to compare with" in report.results[0].why


def test_no_effect_means_nothing_when_the_known_driver_is_missed(recorded):
    report = check(recorded, Reader([]), known_driver=DRIVER)
    assert report.known_driver_seen is False
    assert verdicts(report) == [ReasonVerdict.UNDECIDED] * 3


def test_a_turn_that_does_not_repeat_itself_is_undecided(recorded):
    report = check(recorded, Reader(["not shown"]))
    assert report.unchanged_same == 0 and verdicts(report) == [ReasonVerdict.UNDECIDED] * 3


def test_an_input_that_was_never_shown_costs_no_call(recorded):
    reader = Reader(["52"])
    report = check(recorded, reader, [InputChange(old="86")], repeats=3)
    assert reader.calls == 3 and report.results[0].places == 0
    assert "does not stand" in report.results[0].why


def test_the_inputs_a_reason_names_are_told_from_the_others(recorded):
    named, others = named_inputs(*recorded, 2, "It drives 52 loads and slack is -40 ps.")
    assert "52" in named and "ss_0p72v" in others and "310" in others and "52" not in others


def test_a_number_is_replaced_whole_and_only_in_what_was_shown():
    body = {"observations": [{"a": 52, "b": "52 of 152, 52.5"}], "prompt": "52", "iteration": 52}
    changed, places = with_change(body, InputChange(old="52", new="4"))
    assert changed["observations"] == [{"a": "4", "b": "4 of 152, 52.5"}] and places == 2
    assert changed["prompt"] == "52" and changed["iteration"] == 52


def test_wrong_use_is_refused(recorded):
    with pytest.raises(ValueError, match="changes is empty"):
        check(recorded, Reader([]), [])
    with pytest.raises(ValueError, match="between 1 and 100, got 0"):
        check(recorded, Reader([]), repeats=0)
    with pytest.raises(ValueError, match="no recorded turn 9"):
        arun(check_reasons(*recorded, 9, CHANGES, live_model=lambda: Reader([])))
    with pytest.raises(ValueError, match="ended in an answer"):
        arun(check_reasons(*recorded, 3, CHANGES, live_model=lambda: Reader([])))
