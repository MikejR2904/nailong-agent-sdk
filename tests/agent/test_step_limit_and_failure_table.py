"""What the agent is told about its steps, and what a run does about each kind of failure."""

import json

import pytest

from nailong_agent_sdk.agent.base_agent.failure_table import (
    FailureAction,
    model_turn_ending,
    rule_for,
)
from nailong_agent_sdk.agent.base_agent.types import AgentWatchdogPolicy, RunCancelled
from nailong_agent_sdk.agent.model import ScriptedModel
from nailong_agent_sdk.agent.provider_context import LAST_STEP_NOTE, volatile_context
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.foundations.errors import (
    AgentSdkError,
    InvalidModelOutputError,
    TransientProviderError,
)
from nailong_agent_sdk.starter import Agent, ModelSetup, tool


def look() -> str:
    """Look."""
    return "seen"


def run_two_steps(tmp_path):
    call = {"type": "tool-call", "call": {"id": "c1", "name": "look", "arguments": {}}}
    final = {"type": "final", "output": {"status": "complete", "answer": "done"}}
    model = ScriptedModel([call, final])
    agent = Agent(
        model=ModelSetup(model, "scripted", "scripted-1"),
        instructions="Look.",
        tools=[tool(look)],
        workspace=tmp_path / "workspace",
        max_steps=2,
    )
    assert agent.run_sync("Look.").ok
    return model.calls


def test_the_agent_sees_its_step_limit_and_a_note_at_the_last_step(tmp_path):
    first, last = (json.dumps(volatile_context(c)) for c in run_two_steps(tmp_path))
    assert "max_iterations" in first and LAST_STEP_NOTE not in first
    assert LAST_STEP_NOTE in last


@pytest.mark.parametrize(
    ("error", "action", "status"),
    [
        (RunCancelled(), FailureAction.END, AgentRunStatus.CANCELLED),
        (TransientProviderError("BUSY", "busy"), FailureAction.RETRY, AgentRunStatus.FAILED),
        (
            InvalidModelOutputError("BAD", "not JSON"),
            FailureAction.HAND_BACK,
            AgentRunStatus.FAILED,
        ),
        (AgentSdkError("X", "typed"), FailureAction.END, AgentRunStatus.FAILED),
        (KeyError("lost"), FailureAction.END, AgentRunStatus.FAILED),
    ],
)
def test_each_failure_has_one_rule(error, action, status):
    rule = rule_for(error)
    assert (rule.action, rule.status) == (action, status)
    if rule.limit is not None:
        assert hasattr(AgentWatchdogPolicy(), rule.limit)


def test_an_ending_says_what_failed_and_how_often():
    ending = model_turn_ending(InvalidModelOutputError("BAD", "not JSON"), 2, 3, 2)
    assert "3 times in a row" in ending.reason and "invalid_output_retries is 2" in ending.reason
    unknown = model_turn_ending(KeyError("lost"), 0, 1, 0)
    assert unknown.failure.code == "MODEL_TURN_UNEXPECTED_ERROR"
    assert unknown.failure.details == {"error_type": "KeyError"}
