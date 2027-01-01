import asyncio
from types import SimpleNamespace

import pytest
from nailong_agent_sdk.starter import ToolEvent

from nailong_cli.inquiry import Cause, Expected, Inquiries, Results
from nailong_cli.lesson_finder import record_lines
from tests.conftest import call, final, in_order, instructions_text, run_cli

LATE, NETS = "late memory", "long nets"


class Work:
    """An agent whose checks take the time they are given."""

    def __init__(self, directory, **options):
        self.store = Inquiries(directory, **options)
        self.results = Results()

    def open(self, *kinds):
        causes = [Cause(cause=f"It is the {kind}.", wrong_if="no", kind=kind) for kind in kinds]
        return self.store.open("close timing", "slack is met", causes)

    def check(self, ident, measure, fits, *, seconds=10, likely=None, change=False):
        expected = [
            Expected(cause=cause, at_least=50 if held else 200, likely=likely)
            for cause, held in fits.items()
        ]
        made = self.store.predict(ident, f"run {measure}", measure, expected, "needed", change)
        seen = self.results.count
        text = f"{measure} {'x' * (seen + 1)} gives 100"
        self.results.after_tool(ToolEvent("run_command", {}, 1, SimpleNamespace(output=text)))
        self.results._took[self.results.count] = seconds
        return self.store.observe(ident, made["prediction"], "100", text, self.results, seen)

    def finish(self, ident, *causes, other="The clock."):
        self.results.after_tool(
            ToolEvent("run_command", {}, 1, SimpleNamespace(output="slack is met"))
        )
        return self.store.close(
            ident, list(causes), "Found.", self.results, "slack is met", "done", other
        )


def learn(work, times=4):
    """The launch check finds the late memory each time; the wire check fits whatever it is."""

    for number in range(times):
        real, other = ("c1", "c2") if number % 2 else ("c2", "c1")
        ident = work.open(LATE, NETS)["id"]
        work.check(ident, "wire report", {"c1": True, "c2": True}, likely=0.9)
        work.check(ident, "launch report", {"c1": real == "c1"}, likely=0.9)
        if real == "c1":
            work.check(ident, "slack after", {"c1": True}, seconds=600, change=True)
            work.store.revise(ident, "goal met", [], [], [other], [])
        else:
            work.check(ident, "slack after", {"c2": True}, seconds=600, change=True)
        work.finish(ident, real)
    return work


@pytest.fixture
def work(tmp_path):
    return learn(Work(tmp_path / "inquiries"))


def test_the_check_that_told_most_for_its_time_is_suggested_first(work):
    found = work.open(LATE, NETS)
    assert [row["check"] for row in found["try_next"]] == ["launch report"]
    assert found["try_next"][0]["tells_about"] == ["c1"]
    assert found["try_next"][0]["seconds"] == 10
    assert found["told_little_before"] == ["wire report"]
    after = work.check(found["id"], "launch report", {"c1": True})
    assert "try_next" not in after


def test_of_two_checks_that_tell_the_same_the_quick_one_comes_first(tmp_path):
    work = Work(tmp_path)
    for number in range(4):
        ident = work.open(LATE, NETS)["id"]
        for name, seconds in (("full run", 900), ("quick look", 5)):
            work.check(ident, name, {"c1": bool(number % 2)}, seconds=seconds)
            if not number % 2:
                work.store.revise(ident, "look again", [], ["c1"], [], [])
        work.check(ident, "slack after", {"c1" if number % 2 else "c2": True}, change=True)
        work.store.revise(ident, "goal met", [], [], ["c2" if number % 2 else "c1"], [])
        work.finish(ident, "c1" if number % 2 else "c2")
    names = [row["check"] for row in work.open(LATE, NETS)["try_next"]]
    assert names == ["quick look", "full run"]


def test_results_move_how_likely_a_cause_is_and_say_when_to_act(work):
    found = work.open(LATE, NETS)
    ident, before = found["id"], found["likely_by_record"]["c1"]
    after = work.check(ident, "launch report", {"c1": True})
    assert after["likely_by_record"]["c1"] > before and after["act_on"] == "c1"
    other = work.open(LATE, NETS)["id"]
    assert work.check(other, "launch report", {"c1": False})["likely_by_record"]["c1"] < before


def test_only_inquiries_with_a_proven_end_that_still_stand_are_counted(tmp_path):
    work = Work(tmp_path / "a")
    for _ in range(4):
        ident = work.open(LATE, NETS)["id"]
        work.check(ident, "launch report", {"c1": True})
        work.store.close(ident, ["c1"], "Late.", work.results, "", "no proof", "The clock.")
    assert work.store.experience().table() == [] and "try_next" not in work.open(LATE, NETS)
    withdrawn = learn(Work(tmp_path / "b", withdrawn=lambda runs: "wrong"))
    assert withdrawn.store.experience().finished == 4
    for state in (states := withdrawn.store.listing()):
        state["runs"].add("run-1")
    withdrawn.store.listing = lambda: states
    assert withdrawn.store.experience().finished == 0


def test_stated_certainty_is_compared_with_what_came_out(tmp_path):
    work = Work(tmp_path)
    ident = work.open(LATE, NETS)["id"]
    for number in range(5):
        found = work.check(ident, "launch report", {"c1": number == 0}, likely=0.9)
        assert ("surprise" in found) is (number > 0)
        work.store.revise(ident, "again", [], ["c1"] if number else [], [], [], "x")
    expected = [Expected(cause="c1", at_least=1, likely=0.85)]
    made = work.store.predict(ident, "run it", "launch report", expected, "needed")
    assert "called about 90% likely held 1 of 5 times" in made["your_certainty_before"]
    certainty = work.store.experience().certainty()
    assert certainty["levels"] == [{"said": 0.9, "held": 1, "of": 5}]
    assert certainty["brier"] == pytest.approx(0.65)


def test_a_conclusion_is_held_against_what_the_record_knows(work):
    ident = work.open("slow cells", NETS)["id"]
    work.check(ident, "cell report", {"c1": True})
    with pytest.raises(ValueError) as refused:
        work.store.close(ident, ["c1"], "Slow.", work.results, "", "x")
    said = str(refused.value)
    assert f'No cause named here is a "{LATE}"' in said and NETS not in said
    assert "No test that fitted c1 ruled out another cause" in said
    close = work.store.close
    with pytest.raises(ValueError, match="must differ"):
        close(ident, ["c1"], "Slow.", work.results, "", "x", "It is the slow cells.")
    with pytest.raises(ValueError, match="against_it must be copied"):
        close(ident, ["c1"], "Slow.", work.results, "", "x", "A late memory", "launch is 3")
    done = close(ident, ["c1"], "Slow.", work.results, "", "x", "A late memory", "gives 100")
    assert "could_also_be" not in done


def test_a_check_that_missed_a_cause_before_does_not_settle_it(tmp_path):
    work = Work(tmp_path)
    for _ in range(3):
        ident = work.open(LATE, NETS)["id"]
        work.check(ident, "launch report", {"c1": False})
        work.store.revise(ident, "the fix helped", [], ["c1"], [], [])
        work.check(ident, "slack after", {"c1": True}, change=True)
        work.finish(ident, "c1")
    ident = work.open(LATE, NETS)["id"]
    found = work.check(ident, "launch report", {"c1": False})
    assert found["not_certain"] == [
        "c1 was ruled out by launch report, which missed this kind of cause 3 of 3 times before."
    ]


def test_names_that_differ_in_a_figure_are_different_checks(tmp_path):
    from nailong_cli.investigating import check_of

    assert check_of("Slack of path 3") != check_of("slack of path 4")
    assert check_of("Slack, of path 3") == check_of("slack of  path 3")


def test_the_time_a_person_takes_to_approve_is_not_the_time_of_the_check():
    results = Results()
    event = ToolEvent("run_command", {}, 1, SimpleNamespace(output="x"), call_id="a")

    async def slow(request):
        await asyncio.sleep(0.3)
        return True

    results.before_tool(event)
    assert asyncio.run(results.timed(slow)(SimpleNamespace(call_id="a"))) is True
    results.after_tool(event)
    assert results.seconds(0, 1) < 0.25 and results.timed(None) is None


def test_the_person_sees_what_was_learned_about_checks(work):
    lines = "\n".join(record_lines(work.store.experience()))
    assert f"launch report for {LATE}: held 2 of 2 times when it was the cause" in lines
    assert "called about 90% likely" in lines and "Brier score over" in lines


def test_the_agent_is_told_the_kinds_of_causes_found_before(project, home):
    learn(Work(project / ".nailong" / "inquiries"))
    build = in_order(call("read_file", path="a.txt"), final("ok"))
    code, out, err, setup = run_cli(
        project, home, [], build=build, lines="Hi\n/inquiries record\n/exit\n", interactive=True
    )
    assert code == 0, err
    assert f"{LATE}; {NETS}" in instructions_text(setup.model.calls[0])
    assert "a change for any cause: held 4 of 4 times" in out
