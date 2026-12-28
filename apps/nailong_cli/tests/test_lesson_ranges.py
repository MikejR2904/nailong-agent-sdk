import pytest

from nailong_cli.inquiry import Cause, Inquiries
from nailong_cli.lessons import Case, LessonDraft, Lessons, Tested
from nailong_cli.recall import Recall
from tests.test_recall import Store, turn

LOADS = Tested(name="Loads", low=86, high=120)


@pytest.fixture
def lessons(tmp_path):
    recall = Recall(tmp_path)
    recall._store = Store(
        mon=[turn("Net with 86 loads", "clone_driver closed it.", run="mon", hash="1")],
        tue=[turn("Net with 120 loads", "clone_driver closed it too.", run="tue", hash="2")],
    )
    return Lessons(tmp_path / "lessons", recall)


def learn(lessons, *tested):
    draft = LessonDraft(
        cause="A wide net is not buffered.",
        signs="The net drives many loads.",
        do="Use clone_driver.",
        limits="Below 86 loads it is not known.",
        cases=[Case(session=day, turn=1, quote="clone_driver closed it") for day in ("mon", "tue")],
        tested=list(tested),
    )
    ident = lessons.propose(draft)["id"]
    lessons.accept(ident)
    return ident


def test_a_range_holds_only_values_the_cases_tested(lessons):
    with pytest.raises(ValueError, match="loads ends at 40, which none of the cases"):
        learn(lessons, Tested(name="loads", low=40, high=120))
    with pytest.raises(ValueError, match="low 120 above high"):
        learn(lessons, Tested(name="loads", low=120, high=86))
    ident = learn(lessons, LOADS)
    assert lessons.search("wide net")[0]["tested_for"] == "loads 86 to 120"
    assert lessons.get(f"lesson:{ident}")["tested"]["loads"]["low"] == 86


def test_a_case_outside_the_range_is_called_untested_and_not_false(lessons):
    ident = learn(lessons, LOADS)
    with pytest.raises(ValueError, match="was tested for loads 86 to 120. Give values"):
        lessons.compare(ident, None)
    assert lessons.compare(ident, {"loads": 100}) == []
    assert lessons.compare(ident, {"loads": 52}) == [
        "loads 52 is below the tested 86 to 120: untested there, not false"
    ]
    assert lessons.compare(ident, {}) == ["loads not given, so the tested range was not checked"]


def test_a_failure_outside_marks_a_limit_and_one_inside_disputes(lessons):
    ident = learn(lessons, LOADS)
    beyond = lessons.outcome(ident, False, "FIR got nothing.", values={"loads": 30})
    assert beyond["status"] == "accepted" and "failed_since" not in beyond
    assert beyond["does_not_hold_beyond"] == [
        "loads 30 is below the tested 86 to 120: FIR got nothing."
    ]
    held = lessons.outcome(ident, True, "AES closed.", values={"LOADS": 52})
    assert held["tested_for"] == "loads 52 to 120"
    inside = lessons.outcome(ident, False, "NOC got worse.", values={"loads": 60})
    assert inside["status"] == "disputed" and inside["failed_since"] == ["NOC got worse."]


def test_a_failure_that_later_successes_surround_disputes_after_all(lessons):
    ident = learn(lessons, LOADS)
    lessons.outcome(ident, False, "FIR got nothing.", values={"loads": 60})
    assert lessons.get(ident)["status"] == "accepted"
    lessons.outcome(ident, True, "AES closed.", values={"loads": 50})
    assert lessons.get(ident)["status"] == "disputed"


def test_a_failure_without_a_figure_disputes(lessons):
    ident = learn(lessons, LOADS)
    assert lessons.outcome(ident, False, "It got worse.")["status"] == "disputed"


def test_an_inquiry_warns_when_it_takes_a_lesson_past_its_test(lessons, tmp_path):
    ident = learn(lessons, LOADS)
    store = Inquiries(tmp_path / "inquiries", lessons=lessons)
    causes = [
        Cause(cause="The net is wide.", wrong_if="no gain", lesson=ident, values={"loads": 52}),
        Cause(cause="The cells are weak.", wrong_if="no gain"),
    ]
    opened = store.open("Close timing", "slack is 0", causes)
    assert opened["lessons_used_outside_their_test"] == {
        ident: ["loads 52 is below the tested 86 to 120: untested there, not false"]
    }
    causes[0].values = {"loads": 90}
    assert "lessons_used_outside_their_test" not in store.open("Close it", "slack is 0", causes)
    causes[0].values = None
    with pytest.raises(ValueError, match="Give values for this case"):
        store.open("Close it", "slack is 0", causes)
