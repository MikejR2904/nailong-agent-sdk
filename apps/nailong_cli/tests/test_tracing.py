import json

import pytest

from nailong_cli.inquiry import Cause, Inquiries
from nailong_cli.lessons import Case, LessonDraft, Lessons
from nailong_cli.past_errors import PastErrors
from nailong_cli.recall import Recall
from nailong_cli.run_status import RunStatus
from tests.conftest import call, final, in_order, run_cli, write_user_config
from tests.support.journals import write_as_the_program
from tests.test_plan import REQUEST, TEAM_PLAN
from tests.test_recall import Store, turn
from tests.test_sdk_features import BASE
from tests.test_task_status import session

ASK = f"/plan {REQUEST}\nt\n"
FIELDS = {
    "cause": "Weak cells are slow.",
    "signs": "Many levels of logic.",
    "do": "Use 47 strong cells.",
    "limits": "Not tried above 1 GHz.",
}


def seed(project):
    folder = project / ".nailong" / "lessons"
    folder.mkdir(parents=True, exist_ok=True)
    cases = [
        {"session": "old", "turn": number, "quote": "strong cells closed it", "runs": []}
        for number in (1, 2)
    ]
    events = [
        {"event": "proposed", "id": "l-0001", "by": "main", **FIELDS, "cases": cases},
        {"event": "accepted", "id": "l-0001", "note": ""},
    ]
    dated = [{"at": "2026-12-27", **event} for event in events]
    write_as_the_program(folder / "journal.jsonl", "lessons", dated)


def talk(project, home, *turns, lines):
    code, out, err, setup = run_cli(
        project, home, [], build=in_order(*turns), lines=lines + "/exit\n", interactive=True
    )
    assert code == 0, out + err
    return out + err, setup.model.calls


def causes(lesson="l-0001"):
    return [
        {"cause": "The cells are weak.", "wrong_if": "cell delay is usual", "lesson": lesson},
        {"cause": "The nets are long.", "wrong_if": "wire delay is usual"},
    ]


def reads(project):
    path = project / ".nailong" / "status" / "reads.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_turn_that_built_on_a_lesson_found_wrong_is_marked(project, home):
    seed(project)
    out, calls = talk(
        project,
        home,
        call("recall_search", query="weak cells"),
        final("Nothing to do."),
        call("inquiry_open", goal="Close timing", done_when="slack is 0", causes=causes()),
        final("I would use strong cells."),
        final("Fine."),
        lines="Look\nClose timing\n/lessons failed l-0001 crowded block got worse\nGo on\n",
    )
    shown, used = reads(project)
    assert shown["shown"] == ["lesson:l-0001"] and "used" not in shown
    assert used["used"] == ["lesson:l-0001"]
    assert "built on it: " in out and " turn 2" in out
    assert "shown to 1 more run(s) that did not say they used it" in out
    told = calls[-1].task.model_dump_json()
    assert "turn 2: lesson l-0001 was found wrong: crowded block got worse" in told
    assert "turn 1: lesson" not in told


def test_a_lesson_followed_without_saying_so_is_named_as_likely_used(project, home):
    seed(project)
    out, _ = talk(
        project,
        home,
        call("recall_search", query="weak cells"),
        final("I would use 47 strong cells."),
        lines="Look\n/lessons failed l-0001 crowded block got worse\n",
    )
    assert "likely used without saying so" in out and " turn 1 (" in out
    assert "did not say they used it" not in out


def test_a_finding_in_the_instructions_is_named_as_the_origin(project, home):
    (project / "clock.txt").write_text("clock = 47 MHz\n", encoding="utf-8")
    evidence = [{"path": "clock.txt", "quote": "clock = 47 MHz"}]
    talk(
        project,
        home,
        call("discovery_publish", topic="clock", claim="The clock is 47 MHz.", evidence=evidence),
        final("Published."),
        lines="Look\n/discoveries accept d-0001 yes\n",
    )
    answer = final("It runs at 47 MHz.")
    out, _ = talk(project, home, answer, lines="How fast?\n/trace 47 MHz\n")
    assert "It was already in memory: discovery:d-0001." in out
    assert reads(project)[-1]["shown"] == ["discovery:d-0001"]


def test_a_run_that_tested_the_lesson_itself_is_not_in_doubt(tmp_path, monkeypatch):
    status = RunStatus(tmp_path, tmp_path / "status")
    seed(tmp_path)
    lessons = Lessons(tmp_path / ".nailong" / "lessons", Recall(tmp_path, status))
    store = Inquiries(tmp_path / "inquiries", lessons=lessons, status=status)
    now = {"run": "r-1"}
    for module in ("inquiry", "lessons", "run_status"):
        monkeypatch.setattr(f"nailong_cli.{module}.producing_run", lambda: now["run"])
    store.open("Close timing", "slack is 0", [Cause(**item) for item in causes()])
    now["run"] = "r-2"
    lessons.used("l-0001")
    now["run"] = "r-3"
    lessons.outcome("l-0001", False, "it got worse", ["r-1", "r-3"])
    assert lessons.built_on("l-0001") == {"r-1", "r-2", "r-3"}
    assert lessons.doubtful() == {"r-2": "lesson l-0001 was found wrong: it got worse"}


def refused(reason, wrong):
    output = {"verdict": "rejected", "reason": reason, "wrong_inputs": [], "wrong_text": [wrong]}
    return {"type": "final", "output": output}


def test_a_refused_result_becomes_an_error_with_the_lesson_it_came_from(project, home):
    seed(project)
    write_user_config(home, BASE + "task_review = true\n")
    accepted = {
        "type": "final",
        "output": {"verdict": "accepted", "reason": "fine", "wrong_inputs": []},
    }
    out, calls = session(
        project,
        home,
        ASK + "Look back\n",
        TEAM_PLAN,
        call("recall_search", query="weak cells"),
        final("Use 47 strong cells."),
        refused("47 strong cells do not fit in this block", "47 strong cells"),
        final("Spread the block first."),
        accepted,
        final("brief"),
        accepted,
        call("recall_search", query="strong cells fit block"),
        final("seen"),
    )
    assert "The wrong text was already in memory: lesson:l-0001" in out
    assert "/lessons failed l-0001" in out
    (error,) = PastErrors(project / ".nailong" / "errors").listing()
    assert error["began_in"] == ["lesson:l-0001"] and error["wrong_text"] == ["47 strong cells"]
    assert error["fix"] == "Spread the block first." and error["fixed_by"] != error["run_id"]
    assert "found_wrong_before" in repr(calls[-1].observations)


def test_a_result_withdrawn_after_use_is_kept_with_what_it_reached(project, home):
    seed(project)
    write_user_config(home, BASE + "task_review = true\n")
    accepted = {"verdict": "accepted", "reason": "fine", "wrong_inputs": []}
    blaming = refused("47 strong cells do not fit in this block", "47 strong cells")
    blaming["output"]["wrong_inputs"] = ["research"]
    good = {"type": "final", "output": accepted}
    out, _ = session(
        project,
        home,
        ASK,
        TEAM_PLAN,
        call("recall_search", query="weak cells"),
        final("Use 47 strong cells."),
        good,
        final("The brief says 47 strong cells."),
        blaming,
        final("Spread the block first."),
        good,
        final("brief"),
        good,
    )
    assert "Team finished: 2 of 2" in out
    errors = {item["task"]: item for item in PastErrors(project / ".nailong" / "errors").listing()}
    assert errors["research"]["reached"] == ["write-up"]
    assert errors["research"]["began_in"] == ["lesson:l-0001"]
    assert errors["research"]["fix"] == "Spread the block first."


def test_the_user_can_trace_a_wrong_text_to_what_was_remembered(project, home):
    seed(project)
    out, _ = talk(
        project,
        home,
        call("recall_search", query="weak cells"),
        final("Use 47 strong cells."),
        lines="How?\n/trace 47 strong cells\n/trace never said this\n",
    )
    assert "It was already in memory: lesson:l-0001. If the lesson is wrong" in out
    assert "its answer does not hold the text" in out


class Cleared:
    def __init__(self):
        self.right = set()

    def of(self, run):
        return None

    def cleared(self, run):
        return run in self.right


@pytest.fixture
def kept(tmp_path):
    status = Cleared()
    recall = Recall(tmp_path, None)
    said = {"mon": "Strong cells made it worse.", "tue": "A team worked on this (plan-1)."}
    recall._store = Store(
        **{name: [turn("Close timing", text, run=name, hash=name)] for name, text in said.items()}
    )
    lessons = Lessons(tmp_path / "lessons", recall)
    lessons.errors = PastErrors(tmp_path / "errors", status)
    for number in (1, 2):
        lessons.errors.record(
            plan=f"plan-{number}",
            request="Close timing",
            task="fix",
            reason="strong cells do not fit in a crowded block",
            run_id=f"bad-{number}",
        )
    return lessons, status


def propose(lessons, *cases):
    return lessons.propose(LessonDraft(**FIELDS, cases=[Case(**case) for case in cases]))


def test_errors_support_a_lesson_until_the_result_is_found_right(kept):
    lessons, status = kept
    errors = [{"error": f"e-000{n}", "quote": "do not fit in a crowded block"} for n in (1, 2)]
    ident = propose(lessons, *errors)["id"]
    lessons.accept(ident)
    assert lessons.search("timing")[0]["seen_in"] == ["error e-0001", "error e-0002"]
    status.right.add("bad-2")
    assert lessons.get(ident)["withdrawn_because"] == "e-0002 was no error after all"
    with pytest.raises(ValueError, match="was taken back"):
        propose(lessons, *errors)


def test_an_error_and_the_turn_of_its_plan_are_one_case(kept):
    lessons, _ = kept
    error = {"error": "e-0001", "quote": "do not fit in a crowded block"}
    own_turn = {"session": "tue", "turn": 1, "quote": "A team worked on this"}
    with pytest.raises(ValueError, match="got 1"):
        propose(lessons, error, own_turn)
    other = {"session": "mon", "turn": 1, "quote": "Strong cells made it worse"}
    assert propose(lessons, error, other)["status"] == "proposed"
    with pytest.raises(ValueError, match="not in error e-0001"):
        propose(lessons, {**error, "quote": "something it never said"}, other)
