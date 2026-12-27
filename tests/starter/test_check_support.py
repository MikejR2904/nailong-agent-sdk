import asyncio
from types import SimpleNamespace

import pytest

from nailong_agent_sdk.agent.evidence_profile import verify_local_run
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from nailong_agent_sdk.observability.item_status import STATUS_EVENT, status_entry
from nailong_agent_sdk.starter import (
    Independence,
    ReviewReply,
    StatusRecord,
    TaskVerdict,
    TeamControl,
    check_all,
    checked_by,
    kinds_of_support,
    review_with,
    tool,
)
from nailong_agent_sdk.starter.check_basis import CheckBasis, support_of
from nailong_agent_sdk.starter.unmentioned import unmentioned_results
from tests.starter.test_team_run import Workers, plan, says, scripted, team


def called(call_id, name, **arguments):
    return {"type": "tool-call", "call": {"id": call_id, "name": name, "arguments": arguments}}


def verdict_reply(verdict):
    return {"type": "final", "output": {"verdict": verdict, "reason": "r", "wrong_inputs": []}}


@pytest.mark.parametrize(
    "basis, expected",
    [
        (CheckBasis("model", "r", ("M-1",)), Independence.SAME_MODEL),
        (CheckBasis("model", "r", ("m-2", "m-1")), Independence.SAME_MODEL),
        (CheckBasis("model", "r", ("m-2",)), Independence.OTHER_MODEL),
        (CheckBasis("model", "r"), Independence.UNDECLARED),
        (CheckBasis("program", "tests"), Independence.PROGRAM),
        (CheckBasis("human", "me"), Independence.HUMAN),
        (CheckBasis("undeclared", "f"), Independence.UNDECLARED),
    ],
)
def test_a_check_is_placed_by_how_it_differs_from_the_worker(basis, expected):
    assert [item.independence for item in support_of([basis], ["m-1"])] == [expected]


def test_checks_of_one_kind_and_checks_by_the_workers_model_add_no_support():
    bases = [CheckBasis("model", str(n), (name,)) for n, name in enumerate(["m-1", "m-2", "m-3"])]
    support = support_of([*bases, CheckBasis("program", "tests")], ["m-1"])
    assert kinds_of_support(support) == (Independence.PROGRAM, Independence.OTHER_MODEL)
    assert kinds_of_support(support[:1]) == ()
    assert support_of([bases[1]], [])[0].independence is Independence.UNDECLARED


def test_a_review_by_the_workers_own_model_is_recorded_as_such(tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "runs")

    def structured():
        return scripted(tmp_path, "reviewer", verdict_reply("accepted"), output=ReviewReply)

    with StatusRecord(services) as record:
        result = team(
            plan(a=[]),
            lambda role, item: scripted(tmp_path, "a", says("done")),
            check=check_all(review_with(structured), checked_by("program", lambda item: True)),
            record=record,
        )
    support = result.outcomes["a"].support
    assert [item.independence for item in support] == [
        Independence.SAME_MODEL,
        Independence.PROGRAM,
    ]
    assert support[0].basis.run_id and kinds_of_support(support) == (Independence.PROGRAM,)
    events = services.telemetry.iter_events(record.run_id, event_types={STATUS_EVENT})
    checks = [status_entry(event).checks for event in events][-1]
    assert [item["independence"] for item in checks] == ["the same model", "a program"]
    assert all(item.ok for item in verify_local_run(services, record.run_id).findings)


def test_an_acceptance_by_the_host_counts_as_a_person():
    control = TeamControl()
    result = team(plan(a=[]), Workers({}), check=lambda item: None, control=control)
    assert result.outcomes["a"].support[0].independence is Independence.UNDECLARED
    control.settle("a")
    assert kinds_of_support(control.outcome("a").support) == (Independence.HUMAN,)


@pytest.mark.parametrize(
    "answers, verdict, asked",
    [((True, True), "accepted", 2), ((True, None), "unknown", 2), ((False, True), "rejected", 1)],
)
def test_several_checks_accept_only_together(answers, verdict, asked):
    seen = []
    checks = [
        checked_by("program", lambda item, n=n: seen.append(n) or answers[n], name=f"check {n}")
        for n in range(2)
    ]
    outcome = team(plan(a=[]), Workers({}), check=check_all(*checks)).outcomes["a"]
    assert (outcome.verdict or "rejected") == verdict and len(seen) == asked


def test_blame_for_a_task_that_gave_nothing_is_still_refused_inside_check_all():
    check = check_all(lambda item: TaskVerdict("rejected", "x", ("nobody",)))
    assert team(plan(a=[]), Workers({}), check=check).outcomes["a"].verdict == "unknown"
    with pytest.raises(ValueError, match="at least one check"):
        check_all()


@tool
def measure(what: str) -> str:
    """Measure something."""
    if what == "broken":
        raise ValueError("probe_7 is not connected")
    return {
        "delay": "path_delay = 4.21 ns over the whole corner sweep of the block",
        "slack": "warning: setup slack violated at reg_q17\nall other paths meet timing",
        "area": "0 errors, 0 warnings; total cell area is 1882.5 square units in this block",
    }[what]


def reviewed(tmp_path, answer, *whats):
    seen = []
    turns = [called(f"c{n}", "measure", what=what) for n, what in enumerate(whats)]
    team(
        plan(a=[]),
        lambda role, item: scripted(
            tmp_path, "a", *turns, says(answer), tools=[measure], recoverable_refusals=True
        ),
        check=lambda review: seen.append(review) or True,
    )
    return seen[0]


def test_the_check_sees_the_results_the_answer_leaves_out(tmp_path):
    review = reviewed(tmp_path, "The delay is 4.21 ns.", "delay", "area", "slack", "broken")
    assert [(item.why, item.arguments) for item in review.unmentioned] == [
        ("failed", "what: broken"),
        ("warning", "what: slack"),
        ("left out", "what: area"),
    ]
    assert "probe_7" in review.unmentioned[0].excerpt
    assert "reg_q17" in review.unmentioned[1].excerpt
    assert "meet timing" not in review.unmentioned[1].excerpt


def test_a_result_the_answer_repeats_is_not_listed(tmp_path):
    review = reviewed(tmp_path, "Slack is violated at reg_q17.", "slack")
    assert review.unmentioned == () and review.unmentioned_problem is None


def test_only_the_last_of_equal_calls_counts_and_the_rest_are_counted(tmp_path):
    state = {"runs": 0}

    @tool
    def tests_run(suite: str) -> str:
        """Run tests."""
        state["runs"] += 1
        return "1 failed: test_x9" if state["runs"] == 1 else "all good"

    agent = scripted(
        tmp_path,
        "a",
        called("1", "tests_run", suite="s"),
        called("2", "tests_run", suite="s"),
        called("3", "measure", what="slack"),
        called("4", "measure", what="area"),
        says("fine"),
        tools=[tests_run, measure],
    )
    answer = asyncio.run(agent.run("go"))
    journal = FileToolResultJournal(agent.services.run_root, read_only=True)
    found = unmentioned_results(journal, answer.result.task_id, answer.text, limit=1)
    assert [item.arguments for item in found.results] == ["what: slack"] and found.omitted == 1
    with pytest.raises(ValueError, match="limit must be at least 1"):
        unmentioned_results(journal, answer.result.task_id, "", limit=0)
    agent.close()


def test_records_that_cannot_be_read_are_named_and_do_not_fail_the_task(monkeypatch, tmp_path):
    def broken(*args, **kwargs):
        raise OSError("disk gone")

    monkeypatch.setattr("nailong_agent_sdk.starter.team_checks.unmentioned_results", broken)
    assert reviewed(tmp_path, "x", "delay").unmentioned_problem == "OSError: disk gone"


def test_a_reviewing_agent_is_given_the_results_and_is_told_to_look(tmp_path):
    asked = []

    def reviewer():
        async def run(prompt, *, input):
            asked.append((prompt, input))
            reply = ReviewReply(verdict="rejected", reason="r", wrong_text=["4.21"])
            return SimpleNamespace(ok=True, output=reply, reason=None)

        return SimpleNamespace(run=run, close=lambda: None)

    result = team(
        plan(a=[]),
        lambda role, item: scripted(
            tmp_path, "a", called("1", "measure", what="slack"), says("ok"), tools=[measure]
        ),
        check=review_with(reviewer),
    )
    prompt, material = asked[0]
    assert "unmentioned_results" in prompt
    assert material["unmentioned_results"][0]["why"] == "warning"
    assert result.outcomes["a"].status == "failed"
