import pytest

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.developer_tools import (
    CauseClaim,
    CauseEvidence,
    CausePart,
    CauseStatus,
    cause_feedback,
    check_cause,
)
from nailong_agent_sdk.starter import Agent, ModelSetup, tool
from tests.support.agents import arun, final, tool_call


def read_timing() -> dict:
    """Read the timing report."""
    return {"slack_ps": -40, "corner": "ss_0p72v", "clock_ps": 500}


def set_clock(period: str) -> str:
    """Set the clock period."""
    return f"clock is {period}, slack 85"


@pytest.fixture
def recorded(tmp_path):
    turns = [
        tool_call("c1", "read_timing", {}),
        tool_call("c2", "set_clock", {"period": "clk_625ps"}),
        tool_call("c3", "set_clock", {"period": "clk_625ps"}),
        final({"status": "complete", "answer": "Closed at clk_625ps with margin."}),
    ]
    with Agent(
        model=ModelSetup(ScriptedModel(turns), "scripted", "s-1"),
        instructions="Close timing without changing the clock.",
        tools=[tool(read_timing), tool(set_clock)],
        workspace=tmp_path,
    ) as agent:
        said = arun(agent.run("Close timing at 500 ps."))
    return tmp_path, said.result.task_id


def _claim(**changes) -> CauseClaim:
    claim = {
        "turn": 2,
        "mistake": "It slowed the clock instead of repairing the path.",
        "wrong_text": "clk_625ps",
        "should_have": "Keep the clock at 500 ps and repair the path.",
        "result_text": "Closed at clk_625ps",
        "evidence": [CauseEvidence(turn=2, text="Close timing at 500 ps", shows="the limit")],
    }
    return CauseClaim.model_validate(claim | changes)


def _part(report, part):
    return [finding.holds for finding in report.findings if finding.part is part]


def test_a_claim_the_records_bear_out_is_supported_and_its_path_is_shown(recorded):
    report = check_cause(*recorded, _claim())
    assert report.status is CauseStatus.SUPPORTED, report.findings
    assert report.path[0] == 2 and report.path[-1] == 4
    assert _part(report, CausePart.KNOWABLE) == [True] and cause_feedback(report) == ""


def test_blaming_a_turn_that_only_repeated_the_words_points_to_the_first(recorded):
    report = check_cause(*recorded, _claim(turn=3))
    assert report.status is CauseStatus.HANDED_OVER and report.first_turn == 2
    assert "turn 2 had written the same words before turn 3" in cause_feedback(report)


def test_words_the_turn_never_wrote_contradict_the_claim(recorded):
    report = check_cause(*recorded, _claim(turn=1))
    assert report.status is CauseStatus.CONTRADICTED and report.first_turn == 2
    invented = check_cause(*recorded, _claim(wrong_text="clk_900ps"))
    assert invented.status is CauseStatus.CONTRADICTED and invented.first_turn is None
    assert "no turn wrote them" in cause_feedback(invented)


def test_an_invented_or_misplaced_quote_contradicts_the_claim(recorded):
    invented = _claim(evidence=[CauseEvidence(turn=2, text="slack was +12 ps")])
    assert "stands nowhere in the run" in cause_feedback(check_cause(*recorded, invented))
    early = _claim(evidence=[CauseEvidence(turn=1, text="slack 85")])
    report = check_cause(*recorded, early)
    assert report.status is CauseStatus.CONTRADICTED
    assert "first stands in turn 3" in cause_feedback(report)


def test_what_the_agent_could_not_have_known_is_left_open(recorded):
    later = _claim(evidence=[CauseEvidence(turn=3, text="slack 85")])
    report = check_cause(*recorded, later)
    assert report.status is CauseStatus.INCOMPLETE and _part(report, CausePart.KNOWABLE) == [None]
    bare = check_cause(*recorded, _claim(evidence=[]))
    assert bare.status is CauseStatus.INCOMPLETE and "quotes nothing" in cause_feedback(bare)


def test_a_result_that_is_not_there_or_not_reached_is_told(recorded):
    absent = check_cause(*recorded, _claim(result_text="Closed at 500 ps"))
    assert absent.status is CauseStatus.CONTRADICTED and _part(absent, CausePart.RESULT) == [False]
    assert "clk" in cause_feedback(check_cause(*recorded, _claim(wrong_text="clk")))
    words = check_cause(*recorded, _claim(turn=4, wrong_text="with margin", result_text="margin"))
    assert _part(words, CausePart.REACHES) == [True] and words.path == [4]


def test_a_turn_that_does_not_exist_is_told_and_not_raised(recorded):
    report = check_cause(*recorded, _claim(turn=9))
    assert report.status is CauseStatus.CONTRADICTED
    assert "has no recorded turn 9; it has 4 turns" in cause_feedback(report)


def test_a_quote_may_name_the_turn_that_got_the_result_back_and_drop_markup(recorded):
    got = _claim(evidence=[CauseEvidence(turn=2, text="*clock is `clk_625ps`*, slack 85")])
    report = check_cause(*recorded, got)
    assert _part(report, CausePart.EVIDENCE) == [True], report.findings
