import asyncio
import threading
from types import SimpleNamespace

import pytest

from benchmarks.containment.planted_errors import measure
from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.developer_tools import runs_reached
from nailong_agent_sdk.starter import (
    Agent,
    ModelSetup,
    ReviewReply,
    TaskOutcome,
    TaskVerdict,
    TeamControl,
    review_with,
    tool,
)
from nailong_agent_sdk.starter.agent import Answer
from nailong_agent_sdk.starter.planner import (
    DraftTask,
    PlanDraft,
    PlannerError,
    PlanProposal,
    Role,
    choose_architecture,
    compile_draft,
)
from nailong_agent_sdk.tools.policy import SideEffectClass

ROLES = (Role("worker", "does the work"),)
REQUEST = "design the reset block"


def plan(**needs):
    """plan(a=[], b=["a"]) is two tasks where b needs what a produces."""
    drafts = [
        DraftTask(
            id=name,
            role="worker",
            instructions=f"do {name}",
            done_when="it is done",
            produces=[f"r_{name}"],
            needs=[f"r_{parent}" for parent in parents],
        )
        for name, parents in needs.items()
    ]
    compiled, tasks = compile_draft(PlanDraft(rationale="r", tasks=drafts), REQUEST, ROLES)
    return PlanProposal(REQUEST, "r", tasks, compiled, choose_architecture(tasks), ROLES)


class Workers:
    """Stands in for agents: each task gives its next scripted answer, optionally after a wait."""

    def __init__(self, replies, waits=None):
        self.replies = replies
        self.waits = waits or {}
        self.prompts = {}
        self.cancelled = []

    def __call__(self, role, task):
        turns = self.prompts.setdefault(task.id, [])
        answers = self.replies.get(task.id, [f"{task.id} ok"])
        text = answers[min(len(turns), len(answers) - 1)]
        return SimpleNamespace(
            run=lambda prompt: self._run(task.id, prompt, text), close=lambda: None
        )

    async def _run(self, name, prompt, text):
        self.prompts[name].append(prompt)
        try:
            for step in self.waits.get(name, []):
                await step() if callable(step) else await asyncio.sleep(step)
        except asyncio.CancelledError:
            self.cancelled.append(name)
            raise
        run = SimpleNamespace(task_id=f"{name}-{len(self.prompts[name])}")
        return Answer("completed", {"answer": text}, None, 1, run)


def team(proposal, workers, **options):
    return asyncio.run(proposal.run_team(workers, **options))


def not_bad(review):
    return "BAD" not in review.text


def test_a_rejected_result_is_tried_again_before_any_other_task_sees_it():
    workers = Workers({"a": ["BAD", "good"]})
    result = team(plan(a=[], b=["a"]), workers, check=not_bad, attempts=2)
    assert result.ok and result.unchecked == () and result.outcomes["a"].text == "good"
    assert "BAD" not in workers.prompts["b"][0] and "rejected the result" in workers.prompts["a"][1]


def test_only_the_results_the_host_picks_are_checked():
    seen, asked = [], []

    def pick(task, run_id, work):
        asked.append((task.id, run_id))
        return task.id == "a"

    def check(review):
        seen.append(review.task.id)
        return TaskVerdict("accepted")

    result = team(plan(a=[], b=["a"]), Workers({}), check=check, should_check=pick)
    assert seen == ["a"] and [name for name, _ in asked] == ["a", "b"]
    assert result.outcomes["a"].verdict == "accepted"
    left_out = result.outcomes["b"]
    assert left_out.status == "completed" and left_out.verdict is None and not left_out.checked


def test_a_check_is_shown_the_original_request_and_what_the_task_was_given():
    seen = []
    team(plan(a=[], b=["a"]), Workers({}), check=lambda review: seen.append(review) or True)
    assert [item.request for item in seen] == [REQUEST, REQUEST]
    assert seen[1].inputs == {"a": "a ok"} and seen[1].run_id == "b-1"


@pytest.mark.parametrize(
    "check, reason",
    [
        (lambda review: None, "could not decide"),
        (lambda review: 1 / 0, "ZeroDivisionError"),
        (lambda review: 7, "it returned int"),
        (lambda review: TaskVerdict("rejected", "x", ("ghost",)), "blamed ['ghost']"),
    ],
)
def test_a_check_that_cannot_decide_is_never_an_acceptance(check, reason):
    workers = Workers({})
    result = team(plan(a=[], b=["a"]), workers, check=check)
    assert result.unverified == ("a", "b") == result.unchecked
    assert reason in result.outcomes["a"].reason
    assert "## a (not verified:" in workers.prompts["b"][0]


def test_a_result_found_wrong_later_is_redone_with_only_the_tasks_it_reached():
    def check(review):
        if review.task.id == "c" and "BAD" in review.inputs["b"]:
            return TaskVerdict("rejected", "b used the wrong reset", ("a",))
        return True

    workers = Workers({"a": ["BAD", "good"], "b": ["BAD too", "fixed"]})
    result = team(plan(a=[], b=["a"], c=["b", "a"], other=[]), workers, check=check)
    (contained,) = result.containments
    assert result.ok and contained.task == "a" and contained.redone
    assert contained.reached == ("b", "c") and "other" in contained.kept
    assert {name: len(item) for name, item in workers.prompts.items()} == {
        "a": 2,
        "b": 2,
        "c": 2,
        "other": 1,
    }
    assert "found wrong" in workers.prompts["a"][1] and "wrong reset" in workers.prompts["b"][1]


def test_a_result_that_stays_wrong_fails_once_its_redos_are_used():
    def check(review):
        return review.task.id != "b" or TaskVerdict("rejected", "still wrong", ("a",))

    result = team(plan(a=[], b=["a"]), Workers({}), check=check, redos=1)
    assert [item.redone for item in result.containments] == [True, False]
    assert result.outcomes["a"].status == "failed" and result.outcomes["b"].status == "skipped"
    assert "withdrawn after 1 redo(s)" in result.outcomes["a"].reason


@pytest.mark.parametrize("from_thread", [False, True])
def test_the_host_can_withdraw_a_result_while_others_run(from_thread):
    control = TeamControl()

    async def raise_the_alarm():
        if workers.cancelled:
            return
        if from_thread:
            alarm = threading.Thread(target=control.reject, args=("a", "the spec says otherwise"))
            alarm.start()
            alarm.join()
        else:
            control.reject("a", "the spec says otherwise")
        await asyncio.sleep(5)

    workers = Workers({}, {"b": [raise_the_alarm], "slow": [0.05]})
    result = team(plan(a=[], b=["a"], slow=[]), workers, control=control)
    assert result.ok and workers.cancelled == ["b"]
    assert result.containments[0].stopped == ("b",) and len(workers.prompts["slow"]) == 1
    with pytest.raises(ValueError, match="no team is running"):
        control.reject("a", "late")


def test_runs_that_only_shared_a_file_are_reached_through_the_host():
    control = TeamControl()

    async def alarm():
        if len(workers.prompts["b"]) == 1:
            control.reject("a", "wrong")
            await asyncio.sleep(0.02)

    workers = Workers({}, {"b": [alarm]})
    proposal = plan(a=[], b=["a"], reader=[])
    linked = {"a-1": ["reader-1"]}
    result = team(proposal, workers, control=control, reached=lambda run: linked.get(run, []))
    assert result.containments[0].reached == ("b", "reader") and len(workers.prompts["reader"]) == 2

    def broken(run):
        raise OSError("disk gone")

    workers.prompts.clear()
    result = team(proposal, workers, control=control, reached=broken)
    assert result.containments[0].reached == ("b",)
    assert "OSError: disk gone" in result.containments[0].note


def scripted(tmp_path, name, *turns, **options):
    model = ModelSetup(ScriptedModel(list(turns)), "script", "script")
    return Agent(model=model, instructions="w", workspace=tmp_path, name=name, **options)


def says(text):
    return {"type": "final", "output": {"status": "complete", "answer": text}}


def calls(name, **arguments):
    return {"type": "tool-call", "call": {"id": "c1", "name": name, "arguments": arguments}}


@pytest.mark.parametrize(
    "effect, resolved, ran",
    [
        (SideEffectClass.PROCESS, False, False),
        (None, False, False),
        (SideEffectClass.MUTATING, False, True),
        (SideEffectClass.DESTRUCTIVE, True, True),
    ],
)
def test_calls_that_cannot_be_undone_wait_for_a_verified_result(tmp_path, effect, resolved, ran):
    done = []
    control = TeamControl()

    @tool(side_effect=effect)
    def publish(target: str) -> str:
        """Send it out."""
        done.append(target)
        return "sent"

    def factory(role, item):
        if item.id == "a":
            return scripted(tmp_path, "a", says("maybe"))
        if resolved:
            control.accept("a")
        turns = [calls("publish", target="x"), says("finished")]
        return scripted(tmp_path, "b", *turns, tools=[publish], recoverable_refusals=True)

    result = team(
        plan(a=[], b=["a"]),
        factory,
        control=control,
        check=lambda review: None if review.task.id == "a" else True,
    )
    assert result.ok and bool(done) is ran
    assert result.outcomes["b"].held == (() if ran else ("publish",))
    assert result.unverified == (() if resolved else ("a",))


def test_an_agent_can_review_with_the_request_in_front_of_it(tmp_path):
    reply = {"verdict": "rejected", "reason": "the request says synchronous", "wrong_inputs": ["a"]}
    models = []

    def reviewer():
        turns = [{"type": "final", "output": {**accept, **(reply if len(models) == 1 else {})}}]
        agent = scripted(tmp_path / "review", "reviewer", *turns, output=ReviewReply)
        models.append(agent._model)
        return agent

    accept = {"verdict": "accepted", "reason": "matches", "wrong_inputs": []}
    result = team(plan(a=[], b=["a"]), Workers({}), check=review_with(reviewer))
    assert result.ok and result.containments[0].task == "a" and len(models) == 4
    assert REQUEST in models[1].calls[0].task.model_dump_json()


def test_a_review_that_breaks_leaves_the_result_unknown(tmp_path):
    blocked = {"type": "blocked", "reason": "no idea"}
    check = review_with(lambda: scripted(tmp_path, "r", blocked, output=ReviewReply))
    result = team(plan(a=[]), Workers({}), check=check)
    assert result.unverified == ("a",) and "no idea" in result.outcomes["a"].reason


def test_an_unverified_result_from_an_earlier_run_stays_unverified():
    kept = TaskOutcome("completed", "maybe", reason="no way to tell", verdict="unknown")
    workers = Workers({})
    result = team(plan(a=[], b=["a"]), workers, completed={"a": kept})
    assert result.unverified == ("a",) and "a" not in workers.prompts
    assert "not verified: no way to tell" in workers.prompts["b"][0]


def test_a_task_may_use_a_result_and_what_was_built_from_it():
    for proposal in (plan(a=[], b=["a"], c=["a", "b"]), plan(a=[], z=["a"], c=["a", "z"])):
        assert team(proposal, Workers({})).ok


def test_two_tasks_may_use_the_same_result_side_by_side():
    result = team(plan(a=[], b=["a"], c=["a"], d=["b", "c"]), Workers({}))
    assert result.ok and result.order == ("a", "b", "c", "d")


def test_a_real_agent_is_stopped_at_its_next_step_and_runs_again(tmp_path):
    control = TeamControl()
    ran = []

    @tool
    def look(topic: str) -> str:
        """Look something up."""
        if not ran:
            control.reject("a", "wrong source")
        ran.append(topic)
        return "found"

    def factory(role, item):
        if item.id == "a":
            return scripted(tmp_path, "a", says("notes"))
        turns = [calls("look", topic="x"), says("finished")]
        return scripted(tmp_path, "b", *turns, tools=[look], approve=lambda request: True)

    events = []
    result = team(
        plan(a=[], b=["a"]),
        factory,
        control=control,
        on_task=lambda event, item, answer: events.append((event, item.id, answer is not None)),
    )
    assert result.ok and len(ran) == 2 and result.containments[0].stopped == ("b",)
    assert ("stopped", "b", True) in events and ("contained", "a", False) in events


def test_the_planted_error_measurement_runs():
    table = asyncio.run(measure(4))["settings"]
    assert table["no check"]["wrong_at_end"] >= 1 and table["catches 100%"]["clean"] == 1


def test_bad_options_are_named():
    for options, words in [({"redos": -1}, "redos"), ({"max_parallel": 0}, "max_parallel")]:
        with pytest.raises(PlannerError, match=words):
            team(plan(a=[]), Workers({}), **options)


def test_live_file_links_come_from_the_records(tmp_path):
    from tests.developer_tools.test_trace_impact import stored

    stored(tmp_path)
    reached = runs_reached(tmp_path, tmp_path)
    assert sorted(reached("r1")) == ["r2", "r3", "r4"] and reached("nobody") == []
