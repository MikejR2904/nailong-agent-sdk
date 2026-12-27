import pytest

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.integrations.adaptation import (
    Coverage,
    Given,
    ResultStatus,
    RunIntake,
    Sight,
    SupportLevel,
    every,
)
from nailong_agent_sdk.observability.item_status import ItemState

COVERAGE = Coverage(
    framework="by-hand",
    level=SupportLevel.TRACEABLE,
    sees=[Sight.AGENTS, Sight.TOOL_RESULTS, Sight.HANDOFFS],
)


def chain(tmp_path):
    """a -> b -> c, and d apart from them."""

    services = AgentRuntimeServices.open(tmp_path)
    status = ResultStatus(services)
    intake = RunIntake(services, COVERAGE, gate=every(status.gate()))
    runs = {}
    for name, sources in (("a", ""), ("b", "a"), ("c", "b"), ("d", "")):
        run = intake.started(name, given=[Given(runs[item]) for item in sources])
        intake.result(run, f"{name}1", "read", {}, output="x")
        intake.finished(run, f"the answer of {name}")
        runs[name] = run
    return services, intake, status, runs


def test_a_withdrawn_result_reaches_every_run_that_used_it(tmp_path):
    services, _, status, runs = chain(tmp_path)
    for name in "abcd":
        status.accept(runs[name], by="reviewer")
    reached = status.withdraw(runs["a"], by="reviewer", reason="the source was wrong")
    assert set(reached) == {runs["b"], runs["c"]}
    assert status.of(runs["a"]).entry.state is ItemState.WITHDRAWN
    assert "the source was wrong" in status.why_not(runs["c"])
    assert status.why_not(runs["d"]) is None
    status.close()
    assert services.telemetry.verify_run_chain(status.record_id)
    assert AgentRuntimeServices.open(tmp_path) is not None


def test_nothing_is_accepted_while_it_rests_on_something_withdrawn(tmp_path):
    _, _, status, runs = chain(tmp_path)
    status.withdraw(runs["a"], by="reviewer", reason="wrong")
    with pytest.raises(ValueError, match='rests on "a"'):
        status.accept(runs["b"], by="reviewer")


def test_a_run_already_going_is_stopped_once_what_it_was_given_is_withdrawn(tmp_path):
    _, intake, status, runs = chain(tmp_path)
    going = intake.started("e", given=[Given(runs["d"])])
    assert intake.ask(going, "e1", "send", {}) is None
    status.withdraw(runs["d"], by="reviewer", reason="wrong")
    assert "withdrawn: wrong" in intake.ask(going, "e2", "send", {})
    apart = intake.started("f")
    assert intake.ask(apart, "f1", "send", {}) is None


def test_the_record_keeps_what_was_judged(tmp_path):
    services, _, status, runs = chain(tmp_path)
    status.accept(runs["b"], by="reviewer", reason="fine")
    entry = status.of(runs["b"]).entry
    assert entry.rests_on == {"a": runs["a"]} and set(entry.seen) == {"answer"}
