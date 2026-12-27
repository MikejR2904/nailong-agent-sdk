import json

import pytest

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.developer_tools import runs_behind
from nailong_agent_sdk.starter import StatusRecord, TaskFiles, TaskVerdict
from nailong_agent_sdk.starter.redo_origin import suggest_origin, usable_quotes
from tests.developer_tools.test_trace_impact import stored
from tests.starter.test_task_files import Editors, project  # noqa: F401
from tests.starter.test_team_run import Workers, plan, team

CHAIN = {"a": ["the clock is 10 MHz", "the clock is 100 MHz"]}


def carries(name):
    return [f"{name} built for 10 MHz", f"{name} built for 100 MHz"]


def last_task_check(quotes=("10 MHz",), blames=("b",), confirms=True, seen=None):
    """Only the last task's check notices, and it blames the task right before it."""

    def check(review):
        if seen is not None:
            seen.append((review.task.id, review.suspected, review.directory))
        if review.suspected is not None:
            return (
                confirms
                if confirms is None
                else TaskVerdict("rejected" if confirms else "accepted", "the request says 100")
            )
        if review.task.id == "c" and "10 MHz" in review.text:
            return TaskVerdict("rejected", "wrong clock", blames, quotes)
        return True

    return check


def chained():
    return Workers({**CHAIN, "b": carries("b"), "c": carries("c")})


def test_a_redo_starts_where_the_quoted_text_first_appears():
    workers = chained()
    seen = []
    result = team(plan(a=[], b=["a"], c=["b"]), workers, check=last_task_check(seen=seen))
    assert result.ok and [item.task for item in result.containments] == ["a"]
    assert set(result.containments[0].reached) == {"b", "c"}
    assert "already in the answer" in result.containments[0].reason
    assert "the request says 100" in result.containments[0].reason
    assert [(item.task, item.seen_in, item.verdict) for item in result.suggestions] == [
        ("a", "c", "confirmed")
    ]
    asked = next(why for name, why, _ in seen if why)
    assert "wrong clock" in asked and "10 MHz" not in result.text


@pytest.mark.parametrize(
    "options, suggested",
    [
        ({"confirms": False}, ["not confirmed"]),
        ({"confirms": None}, ["undecided"]),
        ({"quotes": ()}, []),
        ({"quotes": ("5 GHz",)}, []),
        ({"quotes": ("0 MHz",)}, []),
    ],
)
def test_without_the_checks_agreement_the_task_it_blamed_is_redone(options, suggested):
    result = team(plan(a=[], b=["a"], c=["b"]), chained(), check=last_task_check(**options))
    assert result.containments[0].task == "b"
    assert [item.verdict for item in result.suggestions][:1] == suggested


def test_a_rejection_that_blames_no_one_can_still_lead_to_an_earlier_task():
    check = last_task_check(blames=())
    result = team(plan(a=[], b=["a"], c=["b"]), chained(), check=check)
    assert result.ok and result.containments[0].task == "a"


def test_a_blamed_task_on_another_branch_is_redone_too():
    workers = Workers({**CHAIN, "b": carries("b"), "c": carries("c"), "d": ["bad", "good"]})
    result = team(
        plan(a=[], b=["a"], d=[], c=["b", "d"]), workers, check=last_task_check(blames=("b", "d"))
    )
    assert [item.task for item in result.containments] == ["a", "d"]
    assert result.ok and len(workers.prompts["d"]) == 2


def test_words_of_the_request_and_very_short_quotes_are_not_followed():
    assert usable_quotes(["10", "a  period\nof 7", "the Clock"], "Use the clock") == (
        "a period of 7",
    )


def test_the_evidence_is_asked_when_no_answer_holds_the_text():
    asked = []

    def behind(run_id, quotes):
        asked.append((run_id, quotes))
        return ["a-1", "someone else"]

    runs = {"a": "a-1", "b": "b-1", "c": "c-1"}
    texts = {"a": "see the file", "b": "used the file"}
    found = suggest_origin("c", ("10 MHz",), ["a", "b"], texts, runs, behind)
    assert found.task == "a" and "recorded evidence" in found.reason
    assert asked == [("c-1", ("10 MHz",))]
    assert suggest_origin("c", ("10 MHz",), ["b"], texts, runs, behind) is None


def test_evidence_that_cannot_be_followed_is_named_and_the_blame_stands():
    def behind(run_id, quotes):
        raise OSError("no records")

    workers = Workers({"b": ["b", "b2"], "c": carries("c")})
    result = team(plan(a=[], b=["a"], c=["b"]), workers, check=last_task_check(), behind=behind)
    assert result.ok and result.containments[0].task == "b"
    assert "OSError: no records" in result.suggestions[0].reason


def test_the_report_leads_through_files_to_the_run_that_wrote_the_text(tmp_path):
    stored(tmp_path)
    behind = runs_behind(tmp_path, tmp_path)
    assert "r1" in behind("r2", ("BAD",)) and behind("r2", ("never said",)) == []
    assert behind("nobody", ("BAD",)) == []


def test_a_suspect_is_judged_in_a_copy_as_it_left_the_project(project, tmp_path):  # noqa: F811
    services = AgentRuntimeServices.open(tmp_path / "runs")
    held = []

    def check(review):
        if review.suspected:
            held.append(sorted(path.name for path in review.directory.glob("*.v")))
            return TaskVerdict("rejected", "agreed")
        if review.task.id == "c" and len(held) == 0:
            return TaskVerdict("rejected", "wrong", ("b",), ("a ['a.v']",))
        return True

    workers = Editors({name: [{f"{name}.v": name}] for name in "abc"})
    files = TaskFiles(project, directory=tmp_path / "copies")
    with StatusRecord(services) as record:
        result = team(
            plan(a=[], b=["a"], c=["b"]), workers, check=check, files=files, record=record
        )
    assert files.close() is None and held == [["a.v", "b.v"]]
    assert result.ok and result.containments[0].task == "a"
    events = services.telemetry.iter_events(record.run_id, event_types={"status.suggested"})
    payloads = [(event.status, event.payload) for event in events]
    assert payloads[0][0] == "confirmed" and payloads[0][1]["item"] == "a"
    assert payloads[0][1]["run_id"] == "a-1" and json.dumps(payloads[0][1]["said"]) == '"agreed"'
