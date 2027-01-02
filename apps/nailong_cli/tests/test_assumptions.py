from types import SimpleNamespace

import pytest
from nailong_agent_sdk.starter import ToolEvent

from nailong_cli.assumption_commands import Kind
from nailong_cli.assumptions import KINDS, Assumptions, KindRecord
from nailong_cli.inquiry import Cause, Expected, Inquiries
from nailong_cli.measured import Bounds, Results


class Kept:
    def __init__(self, tmp_path, name="one"):
        self.session = "main"
        self.store = Assumptions(
            tmp_path / name, tmp_path / "everywhere", session=lambda: self.session
        )
        self.results = Results()

    def state(self, text="The delay is in picoseconds", kind="units", **options):
        given = {"rework_minutes": 60, "test_minutes": 2, **options}
        return self.store.state(text, kind, "the report says ns", **given)["id"]

    def saw(self, text, tool="run_command"):
        self.results.after_tool(ToolEvent(tool, {}, 1, SimpleNamespace(output={"stdout": text})))


@pytest.fixture
def work(tmp_path):
    return Kept(tmp_path)


def test_the_reader_and_the_store_know_the_same_kinds():
    assert set(Kind.__args__) == set(KINDS)


def test_a_result_settles_it_by_comparison_and_says_what_rests_on_it(work):
    ident = work.state(
        measure="unit", holds_if=Bounds(text="ps", not_text="ns"), relied_on_by=["constraints.sdc"]
    )
    work.saw("unit ns")
    found = work.store.test(ident, "ns", "unit ns", work.results)
    assert found["status"] == "broken" and found["rests_on_it"] == ["constraints.sdc"]
    assert work.store.get(ident)["history"][0]["by"] == "comparison"
    with pytest.raises(ValueError, match="was found wrong"):
        work.store.rely(ident, ["more.v"])


def test_the_agent_cannot_overrule_the_comparison(work):
    ident = work.state(measure="slack", holds_if=Bounds(at_least=0))
    work.saw("slack -12 ps")
    assert work.store.test(ident, "-12", "slack -12 ps", work.results, holds=True)["status"] == (
        "broken"
    )


@pytest.mark.parametrize(
    ("value", "quote", "holds", "message"),
    [
        ("5", "slack 5 ps", True, "No result holds these words"),
        ("7", "slack 9 ps", True, "does not stand in the quote"),
        ("9", "slack 9 ps", None, "say in holds"),
    ],
)
def test_what_does_not_settle_one_is_refused(work, value, quote, holds, message):
    ident = work.state()
    work.saw("slack 9 ps")
    with pytest.raises(ValueError, match=message):
        work.store.test(ident, value, quote, work.results, holds=holds)


def test_a_result_seen_before_it_was_stated_is_no_test(work):
    work.saw("unit ps")
    ident = work.state()
    with pytest.raises(ValueError, match="only in an earlier result"):
        work.store.test(ident, "ps", "unit ps", work.results, seen=1, holds=True)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"kind": "luck"}, "is not a kind"),
        ({"rework_minutes": 0}, "above 0"),
        ({"measure": "slack"}, "together"),
    ],
)
def test_a_statement_that_says_too_little_is_refused(work, options, message):
    with pytest.raises(ValueError, match=message):
        work.state(**options)


def test_the_same_assumption_is_kept_once_with_all_that_rests_on_it(work):
    first = work.state(relied_on_by=["a.v"])
    assert work.state("The delay is in picoseconds.", relied_on_by=["b.v"]) == first
    assert work.store.get(first)["relied_on_by"] == ["a.v", "b.v"]
    assert work.state("The delay of the clock tree is balanced") != first


def test_the_test_that_saves_most_for_its_time_comes_first_and_poor_ones_are_left_out(work):
    dear = work.state("The netlist is the current one", "input", rework_minutes=600)
    work.state("The clock is called clk", "interface", rework_minutes=1, test_minutes=30)
    cheap = work.state("The corner is the slow one", "check", rework_minutes=30)
    assert [item["id"] for item in work.store.to_test()] == [dear, cheap]
    work.session = "another"
    assert work.store.to_test() == []


def test_kinds_that_broke_elsewhere_are_suspected_here_without_their_text(tmp_path):
    other, here = Kept(tmp_path, "other"), Kept(tmp_path, "here")
    for number in range(6):
        ident = other.state(f"Secret block{number} unit{number} is fine", "units")
        other.store.decide(ident, "broken")
        ident = other.state(f"Secret tool{number} prints{number} the truth", "tool")
        other.store.decide(ident, "held")
    record = here.store.record()
    assert record.chance("units") > record.chance("tool") + 0.2
    assert "Secret" not in here.store.kinds_journal.path.read_text("utf-8")


def test_a_project_does_not_count_its_own_twice_and_a_changed_verdict_replaces_the_old(tmp_path):
    other, here = Kept(tmp_path, "other"), Kept(tmp_path, "here")
    ident = other.state()
    other.store.decide(ident, "broken")
    other.store.decide(ident, "held")
    assert here.store.record().elsewhere["units"] == [0, 1]
    assert other.store.record().elsewhere["units"] == [0, 0]
    other.store.decide(ident, "accepted")
    assert here.store.record().elsewhere["units"] == [0, 0]


def test_own_counts_outweigh_those_of_others_in_time():
    elsewhere = [(f"p{number % 3}", "tool", True) for number in range(30)]
    assert KindRecord([], elsewhere).chance("tool") > 0.8
    assert KindRecord([("tool", False)] * 30, elsewhere).chance("tool") < 0.2


def test_how_far_kinds_carry_over_is_learned_from_how_well_projects_foretell_each_other():
    alike = [
        (f"p{project}", kind, kind == "units")
        for project in range(4)
        for kind in ("units", "tool")
        for _ in range(8)
    ]
    unlike = [
        (f"p{project}", kind, (kind == "units") == (project % 2 == 0))
        for project in range(4)
        for kind in ("units", "tool")
        for _ in range(8)
    ]
    assert KindRecord([], []).carries_over == 0.5
    assert KindRecord([], alike).carries_over > 0.9
    assert KindRecord([], unlike).carries_over < 0.2


def test_runs_that_relied_on_a_broken_one_are_in_doubt_but_not_the_one_that_tested_it(
    work, monkeypatch
):
    run = {"now": "run-1"}
    monkeypatch.setattr("nailong_cli.assumptions.producing_run", lambda: run["now"])
    ident = work.state()
    run["now"] = "run-2"
    work.store.rely(ident, ["late.v"])
    run["now"] = "run-3"
    work.store.rely(ident)
    work.saw("unit ns")
    work.store.test(ident, "ns", "unit ns", work.results, holds=False)
    assert set(work.store.doubtful()) == {"run-1", "run-2"}
    assert ident in work.store.doubtful()["run-1"]
    work.store.decide(ident, "open")
    assert work.store.doubtful() == {}


def test_the_files_that_rest_on_a_broken_one_are_kept_as_they_were(tmp_path):
    (tmp_path / "a.v").write_text("x", "utf-8")
    store = Assumptions(tmp_path / "kept", tmp_path / "all", project=tmp_path)
    given = {"rework_minutes": 1, "test_minutes": 1, "relied_on_by": ["a.v", "../b", "REQ-1"]}
    ident = store.state("It is fast", "other", "it is slow", **given)["id"]
    store.decide(ident, "held")
    store.decide(ident, "broken")
    held, broken = store.get(ident)["history"]
    assert "files" not in held and list(broken["files"]) == ["a.v"]


def inquiry(tmp_path, work):
    store = Inquiries(tmp_path / "q", session=lambda: "main", assumptions=work.store)
    causes = [Cause(cause="Late memory", wrong_if="a"), Cause(cause="Long nets", wrong_if="b")]
    return store, store.open("Close timing", "slack is 0", causes)


def surprise(store, work, ident):
    expected = [Expected(cause="c1", at_least=80), Expected(cause="c2", at_most=40)]
    made = store.predict(ident, "time it", "launch", expected)
    seen = work.results.count
    work.saw("launch 52 ps")
    return store.observe(ident, made["prediction"], "52", "launch 52 ps", work.results, seen)


def test_when_no_cause_fits_what_was_taken_for_granted_is_questioned(tmp_path, work):
    store, opened = inquiry(tmp_path, work)
    asked = surprise(store, work, opened["id"])["taken_for_granted"]
    assert "assumption_state" in asked["do"] and "untested" not in asked
    ident = work.state()
    asked = surprise(
        store,
        work,
        store.open(
            "Close timing again",
            "slack is 0",
            [Cause(cause="Late memory", wrong_if="a"), Cause(cause="Long nets", wrong_if="b")],
        )["id"],
    )["taken_for_granted"]
    assert [item["id"] for item in asked["untested"]] == [ident]


def test_an_inquiry_is_told_what_was_assumed_on_its_subject(tmp_path, work):
    ident = work.state("Timing is measured at the slow corner", "check")
    _, opened = inquiry(tmp_path, work)
    assert [item["id"] for item in opened["assumptions_on_this"]] == [ident]
