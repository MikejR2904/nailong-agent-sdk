"""A person's no, a rule's no and a stop are recorded as what they are, not as errors."""

import asyncio

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.developer_tools.diagnose import diagnose_run
from nailong_agent_sdk.foundations.contracts import AgentFailure
from nailong_agent_sdk.starter import Agent, CancelToken, ModelSetup, Refusal, tool
from tests.support.agents import final, tool_call

BUDGET = AgentFailure(code="BUDGET_USED_UP", message="The budget of 1 is used up.")


@tool
def act() -> str:
    """Do it."""
    return "done"


@tool
def breaks() -> str:
    """Do it badly."""
    raise ValueError("it broke")


def agent(root, *turns, tools=(act, breaks), **options):
    model = ScriptedModel([*turns, final({"status": "complete", "answer": "done"})])
    return Agent(
        model=ModelSetup(model, "scripted", "scripted-1"),
        instructions="x",
        tools=list(tools),
        workspace=root,
        recoverable_refusals=True,
        **options,
    ), model


def diagnosed(root, running, **options):
    with running:
        answer = asyncio.run(running.run("go", **options))
    return answer, diagnose_run(root, answer.result.task_id)


def test_a_persons_no_is_not_the_first_error(tmp_path):
    @tool(needs_approval=True)
    def risky() -> str:
        """Do something risky."""
        return "done"

    running, _ = agent(
        tmp_path,
        tool_call("a", "risky"),
        tool_call("b", "breaks"),
        tools=(risky, breaks),
        approve=lambda request: Refusal("Not now."),
    )
    _, found = diagnosed(tmp_path, running)
    assert (found.first_problem.code, found.first_problem.severity) == ("CALL_DECLINED", "warning")
    assert found.first_error.subject == "breaks" and "Not now." in found.first_problem.message


def test_a_hook_that_refuses_a_call_is_not_an_error_and_the_model_sees_what_it_saw(tmp_path):
    running, _ = agent(
        tmp_path,
        tool_call("a", "act"),
        before_tool=[lambda event: "You did this already."],
    )
    answer, found = diagnosed(tmp_path, running)
    assert answer.ok and found.first_error is None
    assert (found.first_problem.code, found.first_problem.severity) == ("CALL_REFUSED", "warning")


def test_a_stop_says_who_or_what_stopped_the_run_between_steps(tmp_path):
    token = CancelToken()
    token.cancel(BUDGET)
    token.cancel(AgentFailure(code="LATER", message="Too late."))
    running, _ = agent(tmp_path, tool_call("a", "act"))
    answer, found = diagnosed(tmp_path, running, cancellation=token)
    assert found.verdict == "cancelled" and found.terminal.code == "BUDGET_USED_UP"
    assert "The budget of 1 is used up." in found.terminal.message
    assert answer.result.failure.code == "BUDGET_USED_UP"


def test_a_stop_during_a_tool_call_names_the_reason_and_the_call(tmp_path):
    token = CancelToken()

    @tool
    async def slow() -> str:
        """Take long."""
        token.cancel(BUDGET)
        await asyncio.sleep(30)
        return "done"

    running, _ = agent(tmp_path, tool_call("a", "slow"), tools=(slow,))
    _, found = diagnosed(tmp_path, running, cancellation=token)
    assert found.terminal.code == "BUDGET_USED_UP" and found.terminal.subject == "slow"
    assert found.first_error is None


def test_a_stop_without_a_reason_ends_as_before(tmp_path):
    token = CancelToken()
    token.cancel()
    running, _ = agent(tmp_path, tool_call("a", "act"))
    _, found = diagnosed(tmp_path, running, cancellation=token)
    assert found.verdict == "cancelled" and found.terminal.code is None
