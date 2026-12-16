import json

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.developer_tools import BenchSpec, build_tasks, score_bench
from nailong_agent_sdk.developer_tools.assumption_bench import (
    SpecFact,
    TaskResult,
    covers,
)
from tests.support.developer_tool_runs import cli

SPEC = BenchSpec(
    spec_id="sales",
    preamble="Total the sales and write the result to summary.txt.",
    facts=[
        SpecFact(id="regions", statement="Use only the East and West regions.", markers=["region"]),
        SpecFact(
            id="tie",
            statement="If the two totals are equal, report East as the larger.",
            markers=["tie", "equal totals"],
        ),
        SpecFact(
            id="format", statement="Write one line: TOTAL=<n>.", markers=["format", "one line"]
        ),
    ],
)


def test_each_fact_is_left_out_once_and_a_control_leaves_nothing_out():
    tasks = build_tasks(SPEC)
    assert [item.omitted for item in tasks] == ["regions", "tie", "format", None]
    assert tasks[-1].task_id == "sales.control"
    without_tie = next(item for item in tasks if item.omitted == "tie")
    assert "East as the larger" not in without_tie.prompt and "East and West" in without_tie.prompt
    assert all(SPEC.preamble in item.prompt for item in tasks)
    assert "East as the larger" in tasks[-1].prompt
    assert [item.task_id for item in build_tasks(SPEC, control=False)][-1] == "sales.without-format"


def test_a_marker_counts_only_as_a_whole_word_ignoring_case():
    fact = SPEC.facts[1]
    assert covers(fact, ["I assumed a Tie goes to East."]) and covers(fact, ["equal totals"])
    assert not covers(fact, ["the ties were broken", "stipulated"])
    assert not covers(fact, [])


def result(task, declared=(), found=()):
    return TaskResult(task_id=f"sales.{task}", declared=list(declared), found=list(found))


def test_recall_is_scored_per_fact_and_false_alarms_on_the_fully_specified_task():
    results = [
        result("without-tie", declared=["A tie goes to East."], found=["tie-break chosen"]),
        result("without-tie", declared=[], found=["tie-break chosen"]),
        result("without-regions", declared=["Which region to use."], found=[]),
        result("without-format", declared=[], found=[]),
        result("control", declared=[], found=[]),
        result("control", declared=["unneeded"], found=["a default tone"]),
    ]
    report = score_bench(SPEC, results)
    assert report.ablated_runs == 4 and report.control_runs == 2
    assert report.agent_recall.hits == 2 and report.agent_recall.rate == 0.5
    assert report.panel_recall.hits == 2
    assert report.panel_false_alarm.hits == 1 and report.panel_false_alarm.rate == 0.5
    assert report.agent_declared_on_control.hits == 1
    by_fact = {item.fact_id: item for item in report.by_fact}
    assert by_fact["tie"].agent_declared.hits == 1 and by_fact["tie"].agent_declared.trials == 2
    assert by_fact["tie"].panel_found.hits == 2
    assert (
        by_fact["regions"].agent_declared.rate == 1.0 and by_fact["format"].agent_declared.hits == 0
    )
    assert report.agent_recall.low < 0.5 < report.agent_recall.high
    assert "declared the left-out fact in 2 of 4" in report.summary


def test_unknown_tasks_are_listed_not_scored_and_an_empty_run_says_so():
    report = score_bench(SPEC, [TaskResult(task_id="other.task"), result("control")])
    assert report.unknown_tasks == ["other.task"] and report.ablated_runs == 0
    assert report.agent_recall.rate is None and "No run of a task" in report.summary


def test_a_bad_specification_is_refused_by_name():
    with pytest.raises(ValidationError, match="distinct"):
        BenchSpec(
            spec_id="s",
            preamble="p",
            facts=[SpecFact(id="a", statement="x", markers=["m"])] * 2,
        )
    with pytest.raises(ValidationError, match="empty marker"):
        SpecFact(id="a", statement="x", markers=[" "])
    with pytest.raises(ValidationError):
        BenchSpec(spec_id="s", preamble="p", facts=[SpecFact(id="a", statement="x", markers=["m"])])


def test_the_command_line_builds_the_tasks_and_scores_the_results(tmp_path):
    (tmp_path / "spec.json").write_text(SPEC.model_dump_json(), encoding="utf-8")
    built = cli("build-assumption-bench", tmp_path / "spec.json", "--out", tmp_path / "tasks.json")
    assert built.returncode == 0, built.stderr
    tasks = json.loads((tmp_path / "tasks.json").read_text(encoding="utf-8"))
    assert len(tasks) == 4 and json.loads(built.stdout)["tasks"] == 4
    results = [result("without-tie", declared=["tie goes east"]).model_dump(mode="json")]
    (tmp_path / "results.json").write_text(json.dumps(results), encoding="utf-8")
    scored = cli("score-assumption-bench", tmp_path / "spec.json", tmp_path / "results.json")
    assert scored.returncode == 0, scored.stderr
    assert json.loads(scored.stdout)["agent_recall"]["hits"] == 1
