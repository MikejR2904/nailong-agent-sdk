import pytest

from nailong_cli.lessons import Case, LessonDraft, Lessons
from nailong_cli.recall import Recall
from nailong_cli.run_status import Withdrawal
from tests.conftest import call, final, in_order, instructions_text, run_cli, tool_names
from tests.test_recall import Store, turn

LESSON = {
    "cause": "Memory outputs come late.",
    "signs": "The path starts at a memory.",
    "do": "Launch earlier; stronger cells do not help.",
    "limits": "Not tried above 1 GHz.",
}
ANSWERS = {
    "mon": "On the DMA path early_launch closed timing.",
    "tue": "On the FIR path early_launch closed timing as well.",
}
CASES = [
    {"session": "mon", "turn": 1, "quote": "DMA path early_launch closed timing"},
    {"session": "tue", "turn": 1, "quote": "FIR path  EARLY_launch closed timing"},
]


class Status:
    def __init__(self):
        self.bad = set()

    def of(self, run):
        return Withdrawal("withdrawn", "it was wrong", "e-1") if run in self.bad else None

    def note_read(self, producers, *, shown=(), used=()):
        pass


@pytest.fixture
def kept(tmp_path):
    status = Status()
    recall = Recall(tmp_path, status)
    recall._store = Store(
        **{
            name: [turn("Close timing", text, run=name, hash=f"h-{name}")]
            for name, text in ANSWERS.items()
        },
        copy=[turn("Close timing", ANSWERS["mon"], run="copy", hash="h-copy")],
    )
    recall.lessons = Lessons(tmp_path / "lessons", recall)
    return recall.lessons, recall, status


def draft(cases=CASES, **changes):
    return LessonDraft(**{**LESSON, **changes}, cases=[Case(**case) for case in cases])


def test_a_lesson_is_found_only_once_a_person_accepted_it(kept):
    lessons, recall, _ = kept
    assert lessons.propose(draft())["status"] == "proposed"
    assert "lessons" not in recall.search("timing")
    assert lessons.propose(draft())["duplicate"] is True
    lessons.accept("l-0001")
    (found,) = recall.search("closed timing")["lessons"]
    assert found["cause"] == LESSON["cause"] and found["seen_in"] == ["mon turn 1", "tue turn 1"]
    assert recall.search("words that nothing here shares")["lessons"] == [found]


@pytest.mark.parametrize(
    ("cases", "message"),
    [
        (CASES[:1], "got 1. One case is a finding"),
        ([CASES[0], {**CASES[0], "session": "copy"}], "got 1. One case is a finding"),
        ([CASES[0], {**CASES[1], "quote": "it was never said here"}], "quote is not in turn 1"),
        ([CASES[0], {**CASES[1], "turn": 4}], r"has 1 turn\(s\), not turn 4"),
        ([CASES[0], {**CASES[1], "quote": "short"}], "must be 12 to 300"),
    ],
)
def test_a_lesson_without_two_real_cases_is_refused(kept, cases, message):
    with pytest.raises(ValueError, match=message):
        kept[0].propose(draft(cases))


def test_a_lesson_must_say_where_it_stops(kept):
    with pytest.raises(ValueError, match="limits must be 1 to 600"):
        kept[0].propose(draft(limits=" "))


def test_a_lesson_falls_with_a_case_it_rests_on(kept):
    lessons, recall, status = kept
    lessons.accept(lessons.propose(draft())["id"])
    status.bad.add("tue")
    assert "lessons" not in recall.search("timing")
    assert lessons.get("l-0001")["withdrawn_because"] == "withdrawn: it was wrong"
    with pytest.raises(ValueError, match="cannot support a lesson: withdrawn"):
        lessons.propose(draft(cause="Another cause."))


def test_a_lesson_that_failed_is_shown_with_the_case_and_can_be_replaced(kept):
    lessons, recall, _ = kept
    lessons.accept(lessons.propose(draft())["id"])
    lessons.outcome("l-0001", True, "AES path closed.")
    failed = lessons.outcome("l-0001", False, "NOC path: no gain, it crosses regions.")
    assert failed["status"] == "disputed" and failed["held_since"] == 1
    (shown,) = recall.search("timing")["lessons"]
    assert shown["failed_since"] == ["NOC path: no gain, it crosses regions."]
    better = lessons.propose(draft(limits="Not when the path crosses regions."))["id"]
    lessons.accept(better, replaces="l-0001")
    assert [item["id"] for item in recall.search("timing")["lessons"]] == [better]
    with pytest.raises(ValueError, match="only accepted ones count"):
        lessons.outcome("l-0001", True, "x")


def go(project, home, *turns, lines, argv=()):
    build = in_order(*turns)
    code, out, err, setup = run_cli(
        project, home, list(argv), build=build, lines=lines + "/exit\n", interactive=True
    )
    assert code == 0, err
    return out + err, setup.model.calls


def test_lessons_are_found_across_sessions_decided_by_the_user_and_used(project, home):
    for name, text in ANSWERS.items():
        go(project, home, final(text), lines="Close timing\n", argv=["-n", name])
    made_up = {**LESSON, "cause": "Made up.", "cases": [CASES[0]]}
    found = {"lessons": [{**LESSON, "cases": CASES}, made_up]}
    out, calls = go(
        project,
        home,
        {"type": "final", "output": found},
        call("recall_search", query="AES starts at a memory"),
        call("lesson_outcome", id="l-0001", held=True, what="AES closed."),
        final("Launched earlier."),
        lines="/lessons find\n/lessons accept l-0001\nClose AES timing\n/lessons l-0001\n",
    )
    texts = [case["text"] for case in calls[0].task.input["cases"]]
    assert len(texts) == 2 and not tool_names(calls[0])
    assert "not kept: Made up." in out and "1 lesson(s) proposed" in out
    assert "Memory outputs come late." in str(calls[2].observations)
    assert "held: AES closed." in out
    assert "report with lesson_outcome" in instructions_text(calls[1])


def test_plan_mode_can_read_lessons_and_not_write_them(project, home):
    _, calls = go(project, home, final("ok"), lines="Hi\n", argv=["--permission-mode", "plan"])
    assert not {"lesson_propose", "lesson_outcome"} & set(tool_names(calls[0]))


def test_a_hit_on_the_question_also_shows_how_the_answer_ended(tmp_path):
    recall = Recall(tmp_path)
    recall._store = Store(main=[turn("The ZEBRA bus is slow", "Long story. " * 90 + "FIXED IT.")])
    (hit,) = recall.search("zebra slow")["found"]
    assert hit["said_by"] == "user" and hit["answer_ended"].endswith("FIXED IT.")
