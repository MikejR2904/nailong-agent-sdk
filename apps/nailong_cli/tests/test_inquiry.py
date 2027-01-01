import json
from types import SimpleNamespace

import pytest
from nailong_agent_sdk.starter import ToolEvent

from nailong_cli.inquiry import Cause, Expected, Inquiries, Results
from nailong_cli.lessons import Lessons
from tests.conftest import call, final, in_order, instructions_text, run_cli, tool_names
from tests.support.journals import write_as_the_program
from tests.test_lessons import draft, kept  # noqa: F401

CAUSES = [
    Cause(cause="The memory is late.", wrong_if="launch delay is usual"),
    Cause(cause="The nets are long.", wrong_if="wire delay is usual"),
]
LAUNCH = [Expected(cause="c1", at_least=80), Expected(cause="c2", at_most=60)]


class Work:
    def __init__(self, directory, **options):
        self.store = Inquiries(directory, session=lambda: "main", **options)
        self.results = Results()

    def saw(self, text, tool="run_command"):
        self.results.after_tool(ToolEvent(tool, {}, 1, SimpleNamespace(output={"stdout": text})))

    def open(self, causes=CAUSES, goal="Close timing on DMA"):
        return self.store.open(goal, "slack is 0 ps or more", causes)["id"]

    def test(self, ident, expected, value, text, **options):
        made = self.store.predict(ident, "time it", "launch delay", expected, **options)
        seen = self.results.count
        self.saw(text)
        return self.store.observe(ident, made["prediction"], value, text, self.results, seen)


@pytest.fixture
def work(tmp_path):
    return Work(tmp_path / "inquiries")


def test_a_failed_prediction_rules_a_cause_out_with_its_evidence(work):
    found = work.test(work.open(), LAUNCH, "52", "launch delay 52 ps")
    assert found["compared"]["c1"].endswith("does not") and found["compared"]["c2"].endswith("fits")
    assert found["ruled_out"] == {"c1": "The memory is late. (p1: launch delay was 52)"}
    assert "Only c2 is left" in found["next"]


def test_a_check_that_cannot_decide_is_refused_unless_the_goal_needs_it(work):
    ident = work.open()
    same = [Expected(cause="c1", at_most=9), Expected(cause="c2", at_most=9)]
    with pytest.raises(ValueError, match="cannot decide between them"):
        work.store.predict(ident, "run the tests", "failures", same)
    work.store.predict(ident, "run the tests", "failures", same, needed_for="tests must pass")
    work.store.predict(ident, "look", "x", same[:1])


def test_when_nothing_fits_a_new_cause_is_asked_for_and_an_old_one_can_come_back(work):
    ident = work.open()
    both = [Expected(cause="c1", at_least=80), Expected(cause="c2", at_most=40)]
    assert "No cause you named" in work.test(ident, both, "52", "launch 52 ps")["next"]
    with pytest.raises(ValueError, match="No cause of q-0001 is open"):
        work.store.predict(ident, "a", "b", LAUNCH)
    new = [Cause(cause="The clock is skewed.", wrong_if="skew is 0")]
    now = work.store.revise(ident, "the figure lies between", new, ["c1"], [], [], "DMA only")
    assert set(now["open_causes"]) == {"c1", "c3"} and now["learned_about_scope"] == ["DMA only"]


@pytest.mark.parametrize(
    ("tool", "value", "quote", "message"),
    [
        ("run_command", "52", "launch 99 ps", "No result holds these words"),
        ("run_command", "53", "launch 52 ps", "does not stand in the quote"),
        ("agent_helper", "52", "launch 52 ps", "answer of another agent"),
    ],
)
def test_a_result_must_come_from_a_tool_the_agent_ran(work, tool, value, quote, message):
    ident = work.open()
    work.store.predict(ident, "time it", "launch", LAUNCH)
    work.saw("launch 52 ps", tool)
    with pytest.raises(ValueError, match=message):
        work.store.observe(ident, "p1", value, quote, work.results, 0)


def test_a_result_known_before_cannot_confirm_a_prediction(work):
    ident = work.open()
    work.saw("launch 95 ps")
    work.store.predict(ident, "time it", "launch", LAUNCH)
    with pytest.raises(ValueError, match="only in an earlier result"):
        work.store.observe(ident, "p1", "95", "launch 95 ps", work.results, 1)
    work.saw("launch 95 ps")
    found = work.store.observe(ident, "p1", "95", "launch 95 ps", work.results, 1)
    assert "confirms nothing" in found["next"]
    with pytest.raises(ValueError, match=r"untested: \['c1'\]"):
        work.store.close(ident, ["c1"], "It is late.", work.results, "launch 95 ps")


def test_the_goal_counts_as_reached_only_with_proof_and_nothing_left_unsaid(work):
    ident = work.open()
    work.test(ident, LAUNCH[:1], "-3.5", "launch -3.5 ps")
    work.store.revise(ident, "misread the unit", [], ["c1"], [], [])
    work.test(ident, LAUNCH[:1], "1,095", "launch 1,095 ps")
    with pytest.raises(ValueError, match="copied from the result"):
        work.store.close(ident, ["c1"], "Late.", work.results, "slack is 4 ps", "c2 is small")
    work.saw("slack 4 ps")
    with pytest.raises(ValueError, match=r"Still open: causes \['c2'\]"):
        work.store.close(ident, ["c1"], "Late.", work.results, "slack 4 ps")
    with pytest.raises(ValueError, match="try to prove yourself wrong"):
        work.store.close(ident, ["c1"], "Late.", work.results, "slack 4 ps", "c2 is small")
    rest = ("slack 4 ps", "c2 is small", "A wrong unit")
    done = work.store.close(ident, ["c1"], "Late.", work.results, *rest)
    assert done["could_also_be"] == "A wrong unit"
    assert done["goal_reached"] and done["causes_found"] == ["The memory is late."]
    with pytest.raises(ValueError, match="is closed"):
        work.store.predict(ident, "a", "b", LAUNCH)


def test_a_later_inquiry_starts_from_what_helped_before(tmp_path):
    bad = []
    work = Work(tmp_path, withdrawn=lambda runs: "wrong" if bad else None)
    ident = work.open()
    work.test(ident, LAUNCH, "52", "launch 52 ps")
    work.store.close(ident, ["c2"], "Long nets.", work.results, other_cause="The clock.")
    again = work.store.open("Close timing on FIR", "slack is 0", CAUSES)
    (earlier,) = again["earlier_inquiries"]
    assert earlier["checks_that_decided"] == [
        "time it: launch delay 52; ruled out The memory is late."
    ]
    assert [item["id"] for item in work.store.now()] == ["q-0002"]
    assert not work.store.owned_by("task").now()
    bad.append(1)
    assert "earlier_inquiries" not in work.store.open("Close timing on AES", "slack", CAUSES)


def test_a_lesson_learns_from_the_prediction_it_led_to(kept, tmp_path):  # noqa: F811
    lessons, _, _ = kept
    lessons.accept(lessons.propose(draft())["id"])
    work = Work(tmp_path / "inquiries", lessons=lessons)
    causes = [CAUSES[0].model_copy(update={"lesson": "l-0001"}), CAUSES[1]]
    work.test(work.open(causes), LAUNCH, "95", "launch 95 ps")
    assert lessons.get("l-0001")["outcomes"][0]["held"] is True
    work.test(work.open(causes), LAUNCH, "50", "launch 50 ps")
    assert lessons.get("l-0001")["status"] == "disputed"
    with pytest.raises(ValueError, match="no lesson"):
        work.open([CAUSES[0].model_copy(update={"lesson": "l-9"}), CAUSES[1]])
    assert isinstance(lessons, Lessons)


def go(project, home, *turns, lines, argv=()):
    build = in_order(*turns)
    code, out, err, setup = run_cli(
        project, home, list(argv), build=build, lines=lines + "/exit\n", interactive=True
    )
    assert code == 0, err
    return out + err, setup.model.calls


def test_the_agent_predicts_looks_and_picks_it_up_in_the_next_turn(project, home):
    (project / "timing.txt").write_text("launch delay 52 ps\n", encoding="utf-8")
    causes = [item.model_dump() for item in CAUSES]
    out, calls = go(
        project,
        home,
        call("inquiry_open", goal="Close timing", done_when="slack is 0", causes=causes),
        call(
            "inquiry_predict",
            id="q-0001",
            action="read timing.txt",
            measure="launch delay",
            expected=[item.model_dump() for item in LAUNCH],
        ),
        call("read_file", path="timing.txt"),
        call(
            "inquiry_observe",
            id="q-0001",
            prediction="p1",
            value="52",
            quote="launch delay 52 ps",
        ),
        final("The memory is not the cause."),
        final("Going on."),
        lines="Close timing\nGo on\n/inquiries\n/inquiries q-0001\n",
    )
    assert "c1 [ruled out] The memory is late. (p1: launch delay was 52)" in out
    assert "from read_file" in out
    (waiting,) = calls[5].task.input["unfinished_inquiries"]
    assert list(waiting["open_causes"]) == ["c2"]
    assert "write with inquiry_predict" in instructions_text(calls[0])
    kinds = [
        json.loads(line)["event_type"]
        for path in (project / ".nailong" / "events").glob("run-*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    assert kinds.index("inquiry.predicted") < kinds.index("inquiry.observed")


def test_planning_can_weigh_causes_before_anything_is_changed(project, home):
    _, calls = go(project, home, final("ok"), lines="Hi\n", argv=["--permission-mode", "plan"])
    assert {"inquiry_open", "inquiry_predict"} <= set(tool_names(calls[0]))


def test_the_planner_is_told_what_is_ruled_out_and_what_must_be_checked(work):
    from nailong_cli.handing_over import inquiry_lines

    ident = work.open()
    work.test(ident, LAUNCH, "52", "launch 52 ps")
    (text,) = inquiry_lines(SimpleNamespace(parts=SimpleNamespace(inquiries=work.store)))
    assert "plan no work on it: The memory is late." in text
    assert "must have a task that checks this: slack is 0 ps or more" in text


def words(text, not_text=""):
    return Expected(cause="c1", text=text, not_text=not_text)


@pytest.mark.parametrize(
    ("expected", "result", "said", "ruled_out"),
    [
        (words("all three tests pass"), "TEST-001 PASS TEST-002 PASS", "cannot be told", False),
        (words("PASS"), "TEST-001 PASS TEST-002 PASS", "fits", False),
        (words("error"), "finished with 0 errors", "cannot be told", False),
        (words("errors"), "finished with 0 errors", "cannot be told", False),
        (words("PASS", "FAIL"), "TEST-001 FAIL", "does not", True),
        (words("PASS", "FAIL"), "TEST-001 PASS TEST-002 FAIL", "cannot be told", False),
        (words("PASS", "FAIL"), "TEST-001 PASS, no FAIL", "fits", False),
        (words("", "FAIL"), "TEST-001 PASS", "cannot be told", False),
    ],
)
def test_words_that_are_missing_rule_nothing_out(work, expected, result, said, ruled_out):
    ident = work.open()
    found = work.test(ident, [expected], "TEST-001" if "TEST" in result else "0", result)
    assert said in found["compared"]["c1"]
    assert ("c1" in found["ruled_out"]) is ruled_out
    if said == "cannot be told":
        assert "rules nothing out" in found["next"]


def test_words_against_a_cause_count_wherever_they_stand_in_the_result(work):
    ident = work.open()
    made = work.store.predict(ident, "run it", "tests", [words("PASS", "FAIL")])
    work.saw("TEST-001 PASS\nTEST-002 FAIL")
    found = work.store.observe(ident, made["prediction"], "PASS", "TEST-001 PASS", work.results, 0)
    assert "cannot be told" in found["compared"]["c1"]


def test_a_quote_with_two_figures_that_decide_differently_is_refused(work):
    ident = work.open()
    with pytest.raises(ValueError, match="also holds 52, which would decide otherwise than 95"):
        work.test(ident, LAUNCH, "95", "setup time 95 ps, launch delay 52 ps")
    found = work.store.observe(ident, "p1", "95", "setup time 95 ps", work.results, 0)
    assert found["check_this"] == 'The quote does not name "launch delay".'


def test_an_undecided_result_does_not_touch_the_lesson_behind_the_cause(kept, tmp_path):  # noqa: F811
    lessons, _, _ = kept
    lessons.accept(lessons.propose(draft())["id"])
    work = Work(tmp_path / "inquiries", lessons=lessons)
    causes = [CAUSES[0].model_copy(update={"lesson": "l-0001"}), CAUSES[1]]
    work.test(work.open(causes), [words("the memory was late")], "95", "launch 95 ps")
    work.test(work.open(causes), LAUNCH, "50", "slack 50 ps")
    assert lessons.get("l-0001")["outcomes"] == []


def test_a_cause_that_an_older_version_ruled_out_for_missing_words_is_open_again(work):
    ident = work.open()
    work.test(ident, [words("it passes")], "PASS", "PASS")
    journal = work.store.journal
    events = journal.read()
    events[-1]["fits"] = {"c1": False}
    write_as_the_program(journal.path, "inquiries", events)
    assert set(work.store.brief(work.store.get(ident))["open_causes"]) == {"c1", "c2"}
