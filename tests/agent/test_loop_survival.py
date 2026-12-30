import asyncio

import pytest

from nailong_agent_sdk.agent.base_agent import AgentWatchdogPolicy, BaseAgent
from nailong_agent_sdk.agent.model import FailoverAgentModel, ProviderUsage
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.verification import VerificationDecision, VerificationGateRegistry
from nailong_agent_sdk.foundations.contracts import (
    AgentRunStatus,
    ToolExecutionResult,
)
from nailong_agent_sdk.foundations.errors import (
    AgentSdkError,
    InvalidModelOutputError,
    TransientProviderError,
)
from tests.support.agents import (
    TURN_ADAPTER,
    FnExecutor,
    agent,
    arun,
    definition,
    final,
    ok,
    results_of,
    task,
    tool,
    tool_call,
)

BUSY = TransientProviderError("PROVIDER_BUSY", "The provider is busy.")


class Sequence:
    def __init__(self, *turns):
        self.turns = list(turns)
        self.contexts = []

    async def next_turn(self, context):
        self.contexts.append(context)
        turn = self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]
        if isinstance(turn, Exception):
            raise turn
        return TURN_ADAPTER.validate_python(turn)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    async def at_once(self, *_args, **_kwargs):
        return None

    monkeypatch.setattr(BaseAgent, "_sleep_before_retry", at_once)


def run_model(*turns, **options):
    model = Sequence(*turns)
    subject = BaseAgent(
        options.pop("definition_", definition(max_iterations=2)),
        model,
        require_tool_authorization=False,
        **options,
    )
    return arun(subject.run(task())), model


def gate(*decisions):
    pending = list(decisions)
    registry = VerificationGateRegistry()
    registry.register_callable("check", lambda _ctx: pending.pop(0))
    return registry


def rejected(reason="the sum is wrong"):
    return VerificationDecision(False, reason)


def kinds(result):
    return [event.type for event in result.events]


def test_a_busy_provider_costs_no_step():
    result, model = run_model(BUSY, BUSY, BUSY, BUSY, final())
    assert result.status is AgentRunStatus.COMPLETED and result.iterations == 1
    assert len(model.contexts) == 5 and kinds(result).count("model-turn-retrying") == 4


def test_a_provider_that_stays_busy_ends_the_run_with_its_own_error():
    result, model = run_model(BUSY, watchdog_policy=AgentWatchdogPolicy(transient_retries=3))
    assert result.status is AgentRunStatus.FAILED and result.failure.code == "PROVIDER_BUSY"
    assert "failed 4 time(s) in a row" in result.reason and len(model.contexts) == 4


def test_the_count_of_busy_answers_starts_again_after_a_good_turn():
    result, _ = run_model(
        BUSY,
        BUSY,
        tool_call("c1", "x"),
        BUSY,
        BUSY,
        final(),
        definition_=definition(tools=[tool("x")]),
        tool_executor=FnExecutor(lambda _t, _c: ok()),
        watchdog_policy=AgentWatchdogPolicy(transient_retries=2),
    )
    assert result.status is AgentRunStatus.COMPLETED and result.iterations == 2


def test_a_rejected_answer_is_given_back_with_the_reason_and_can_be_corrected():
    subject, model = agent(
        [final(), final({"status": "complete", "sum": 4})],
        definition_=definition(gate="check"),
        verification_gates=gate(rejected(), VerificationDecision(True)),
    )
    result = arun(subject.run(task()))
    assert result.status is AgentRunStatus.COMPLETED and result.output["sum"] == 4
    assert "output-rejected" in kinds(result)
    seen = [o.message for o in model.calls[1].observations if o.kind == "agent-error"]
    assert "rejected (VERIFICATION_GATE_REJECTED): the sum is wrong" in seen[0]


@pytest.mark.parametrize(("corrections", "calls"), [(0, 1), (1, 2), (2, 3)])
def test_the_corrections_are_counted_and_then_the_rejection_stands(corrections, calls):
    result, model = run_model(
        final(),
        definition_=definition(gate="check", max_iterations=9),
        verification_gates=gate(*[rejected()] * 9),
        watchdog_policy=AgentWatchdogPolicy(verification_corrections=corrections),
    )
    assert result.failure.code == "VERIFICATION_GATE_REJECTED" and len(model.contexts) == calls


def test_a_rejection_on_the_last_step_is_the_reason_the_run_ended():
    result, _ = run_model(
        final(),
        definition_=definition(gate="check", max_iterations=1),
        verification_gates=gate(rejected()),
    )
    assert result.failure.code == "VERIFICATION_GATE_REJECTED"


def test_a_check_that_could_not_decide_is_not_sent_back_to_the_agent():
    result, model = run_model(
        final(),
        definition_=definition(gate="check"),
        verification_gates=gate(VerificationDecision.undetermined("no reference file")),
    )
    assert result.status is AgentRunStatus.FAILED and len(model.contexts) == 1


def test_a_run_out_of_steps_says_what_its_last_step_ended_with():
    result, _ = run_model(InvalidModelOutputError("REPLY_EMPTY", "The reply was empty."))
    assert "The last step ended with: REPLY_EMPTY: The reply was empty." in result.reason


@pytest.mark.parametrize("name", ["transient_retries", "verification_corrections"])
def test_a_negative_limit_is_refused_by_name(name):
    with pytest.raises(ValueError, match=f"{name} must not be negative"):
        AgentWatchdogPolicy(**{name: -1})


def with_services(tmp_path, turns, **options):
    services = AgentRuntimeServices.open(tmp_path)
    model = Sequence(*turns)
    subject = services.create_agent(
        definition(tools=[tool("x")]), model, require_tool_authorization=False, **options
    )
    result = arun(subject.run(task()))
    entries = [e.payload for e in services.audit_logs.iter_entries("t1") if "result" in e.payload]
    events = list(services.telemetry.iter_events("t1"))
    services.audit_logs.close()
    services.telemetry.close()
    return result, model, entries, events


def test_a_tool_that_times_out_is_reported_recorded_and_survived(tmp_path):
    async def slow(_tool, _context):
        await asyncio.sleep(5)

    result, model, entries, events = with_services(
        tmp_path,
        [tool_call("c1", "x"), final()],
        tool_executor=FnExecutor(slow),
        watchdog_policy=AgentWatchdogPolicy(tool_call_timeout_seconds=0.1),
    )
    assert result.status is AgentRunStatus.COMPLETED
    shown = results_of(model.contexts[1])["c1"]
    assert "exceeded" in shown.message
    (entry,) = [item for item in entries if item.get("tool_call_id") == "c1"]
    assert entry["result"]["failure"]["code"] == "WATCHDOG_TOOL_TIMEOUT"
    ended = [e for e in events if e.event_type == "agent.tool-completed"]
    assert "WATCHDOG_TOOL_TIMEOUT" in str([e.payload for e in ended])


def test_the_deadline_of_the_run_still_ends_it_during_a_tool():
    async def slow(_tool, _context):
        await asyncio.sleep(5)

    result, model = run_model(
        tool_call("c1", "x"),
        definition_=definition(tools=[tool("x")]),
        tool_executor=FnExecutor(slow),
        watchdog_policy=AgentWatchdogPolicy(run_deadline_seconds=0.2),
    )
    assert result.failure.code == "WATCHDOG_TOOL_TIMEOUT" and len(model.contexts) == 1


def test_a_hook_that_breaks_after_a_call_leaves_the_result_and_the_run_standing(tmp_path):
    async def broken(_context, _result):
        raise RuntimeError("disk full")

    result, model, entries, events = with_services(
        tmp_path,
        [tool_call("c1", "x"), final()],
        tool_executor=FnExecutor(lambda _t, _c: ok({"written": "a.txt"})),
        post_tool_hooks=[broken],
    )
    assert result.status is AgentRunStatus.COMPLETED
    assert results_of(model.contexts[1])["c1"].result.status == "succeeded"
    assert entries[0]["result"]["output"] == {"written": "a.txt"}
    (failed,) = [e for e in events if e.event_type == "agent.post-tool-hook-failed"]
    assert "raised RuntimeError: disk full" in str(failed.payload)


def test_a_hook_that_takes_too_long_does_not_change_the_result():
    async def stuck(_context, _result):
        await asyncio.sleep(5)

    result, _ = run_model(
        tool_call("c1", "x"),
        final(),
        definition_=definition(tools=[tool("x")]),
        tool_executor=FnExecutor(lambda _t, _c: ok()),
        post_tool_hooks=[stuck],
        watchdog_policy=AgentWatchdogPolicy(tool_call_timeout_seconds=0.1),
    )
    assert result.status is AgentRunStatus.COMPLETED
    assert kinds(result).count("post-tool-hook-failed") == 1


def test_a_hook_can_end_the_run_on_purpose_after_the_result_is_recorded(tmp_path):
    async def stop(_context, _result):
        raise AgentSdkError("BUDGET_SPENT", "The budget is spent.")

    result, _model, entries, _events = with_services(
        tmp_path,
        [tool_call("c1", "x"), final()],
        tool_executor=FnExecutor(lambda _t, _c: ToolExecutionResult(status="succeeded")),
        post_tool_hooks=[stop],
    )
    assert result.status is AgentRunStatus.FAILED and result.failure.code == "BUDGET_SPENT"
    assert 'Tool "x" succeeded, and then its post-tool hook ended the run' in result.reason
    assert entries[0]["result"]["status"] == "succeeded"


def test_the_tokens_of_a_reply_that_could_not_be_used_are_counted(tmp_path):
    spent = ProviderUsage(input_tokens=100, output_tokens=7)
    unusable = InvalidModelOutputError("REPLY_CUT", "The reply was cut.", usage=spent)
    services = AgentRuntimeServices.open(tmp_path)
    subject = services.create_agent(
        definition(), Sequence(unusable, final()), require_tool_authorization=False
    )
    result = arun(subject.run(task()))
    counted = {
        item.metric_id: item.value
        for item in services.telemetry.list_metrics("t1")
        if item.value is not None
    }
    services.audit_logs.close()
    services.telemetry.close()
    assert result.status is AgentRunStatus.COMPLETED
    assert counted["model.provider_input_tokens"] == 100
    assert counted["model.provider_output_tokens"] == 7


def test_a_failover_names_the_tokens_each_failed_attempt_used():
    spent = ProviderUsage(input_tokens=100, output_tokens=7)
    unusable = InvalidModelOutputError("REPLY_CUT", "The reply was cut.", usage=spent)
    model = FailoverAgentModel([Sequence(unusable), Sequence(final())])
    subject = BaseAgent(definition(), model, require_tool_authorization=False)
    assert arun(subject.run(task())).status is AgentRunStatus.COMPLETED
    assert [item.usage for item in model.attempts] == [spent]
