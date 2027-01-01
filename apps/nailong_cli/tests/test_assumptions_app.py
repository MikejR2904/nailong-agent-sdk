import json
from types import SimpleNamespace

from nailong_cli.handing_over import assumption_lines
from tests.conftest import call, final, instructions_text, tool_names
from tests.test_inquiry import go
from tests.test_lessons import kept  # noqa: F401

STATED = {
    "text": "The delays are in picoseconds",
    "kind": "units",
    "wrong_if": "the report gives ns",
    "rework_minutes": 90,
    "test_minutes": 1,
    "measure": "unit",
    "holds_if": {"text": "ps", "not_text": "ns"},
    "relied_on_by": ["constraints.sdc"],
}


def test_the_agent_is_asked_to_look_for_what_it_takes_for_granted(project, home):
    _, calls = go(project, home, final("ok"), lines="Hi\n")
    assert "ask what you take for granted" in instructions_text(calls[0])
    assert {"assumption_state", "assumption_rely", "assumption_test"} <= set(tool_names(calls[0]))


def test_one_that_breaks_in_a_later_turn_marks_the_earlier_turn(project, home):
    (project / "report.txt").write_text("unit ns\n", encoding="utf-8")
    out, calls = go(
        project,
        home,
        call("assumption_state", **STATED),
        final("The constraints are written."),
        call("read_file", path="report.txt"),
        call("assumption_test", id="a-0001", value="ns", quote="unit ns"),
        final("The unit was wrong."),
        final("Going on."),
        lines="Write constraints\nCheck the report\nGo on\n/assumptions\n/assumptions a-0001\n"
        "/assumptions record\n/memory\n",
    )
    (waiting,) = calls[2].task.input["assumptions_worth_testing"]
    assert waiting["id"] == "a-0001" and waiting["saves_minutes"] > 0
    assert "constraints.sdc" in str(calls[4].observations)
    told = calls[5].task.input
    assert "assumptions_worth_testing" not in told
    assert "turn 1: assumption a-0001 was wrong" in told["found_wrong_since"]
    assert "turn 2" not in told["found_wrong_since"]
    assert "a-0001 [broken]" in out and "broken by comparison: unit: ns" in out
    assert "units (units, scales, number formats): wrong 1 of 1 here" in out
    shared = home / ".nailong" / "assumptions" / "journal.jsonl"
    assert "picoseconds" not in shared.read_text("utf-8")
    kinds = [
        json.loads(line)["event_type"]
        for path in (project / ".nailong" / "events").glob("run-*.jsonl")
        for line in path.read_text("utf-8").splitlines()
    ]
    assert kinds.index("assumption.stated") < kinds.index("assumption.settled")


def test_a_second_reader_finds_what_the_agent_did_not_say(project, home):
    row = {
        "text": "The slow corner is the worst one",
        "kind": "check",
        "quote": "timing closes at the slow corner",
        "wrong_if": "another corner has less slack",
        "rework_minutes": 120,
        "test_minutes": 5,
    }
    made_up = {**row, "text": "The clock is ideal", "quote": "we use an ideal clock"}
    out, calls = go(
        project,
        home,
        final("All timing closes at the slow corner with 37 ps."),
        {"type": "final", "output": {"assumptions": [row, made_up]}},
        lines="Close timing\n/assumptions find\n/assumptions a-0001\n"
        "/assumptions broke a-0001 The fast corner fails hold\n",
    )
    assert not tool_names(calls[1])
    assert "a-0001 [check] The slow corner is the worst one" in out
    assert "not added: The clock is ideal (its quote is not in these turns)" in out
    assert "in nothing the agent was given: 37" in out
    assert "found by the reader" in out and "a-0001 is broken now" in out


def test_a_conclusion_names_what_it_rests_on_and_nobody_tested(project, home):
    causes = [
        {"cause": "The memory is late.", "wrong_if": "launch is usual"},
        {"cause": "The nets are long.", "wrong_if": "wires are usual"},
    ]
    expected = [{"cause": "c1", "at_least": 80}, {"cause": "c2", "at_most": 60}]
    (project / "report.txt").write_text("launch delay 52 ps\n", encoding="utf-8")
    out, calls = go(
        project,
        home,
        call("assumption_state", **STATED),
        call("inquiry_open", goal="Close timing", done_when="slack is 0", causes=causes),
        call(
            "inquiry_predict",
            id="q-0001",
            check="time it",
            measure="launch delay",
            expected=expected,
        ),
        call("read_file", path="report.txt"),
        call(
            "inquiry_observe",
            id="q-0001",
            prediction="p1",
            value="52",
            quote="launch delay 52 ps",
        ),
        call(
            "inquiry_close",
            id="q-0001",
            conclusion="The nets are long.",
            causes=["c2"],
            left_open="the slack",
        ),
        call(
            "inquiry_close",
            id="q-0001",
            conclusion="The nets are long.",
            causes=["c2"],
            left_open="the slack",
            other_cause="The clock is skewed.",
        ),
        final("Done."),
        lines="Close timing\n/assumptions a-0001\n",
    )
    assert "a-0001 was taken for granted and not tested" in str(calls[6].observations[-1])
    assert "rests_on_untested" in str(calls[7].observations[-1])
    assert "inquiry:q-0001" in out


def test_the_planner_is_told_to_test_what_it_would_build_on():
    item = {"assumption": "The bus is 64 bits.", "wrong_if": "the port is 32"}
    parts = SimpleNamespace(assumptions=SimpleNamespace(to_test=lambda: [item]))
    (text,) = assumption_lines(SimpleNamespace(parts=parts))
    assert "The bus is 64 bits." in text and "before the tasks that build on it" in text
