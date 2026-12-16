import json
import zlib

from nailong_agent_sdk.agent.model_recording import (
    COMPRESSED_SUFFIX,
    MODEL_TURN_DIRECTORY,
    ModelTurnStore,
)
from nailong_agent_sdk.agent.model_replay import recorded_envelopes
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.agent.verification import VerificationStatus
from nailong_agent_sdk.developer_tools import (
    ReasoningState,
    attribute_root_cause,
    show_reasoning,
    verify_decisions,
    verify_requirements,
)
from nailong_agent_sdk.developer_tools.attribute_failure import attribute_failure
from nailong_agent_sdk.developer_tools.reasoning_trace import (
    MAX_REF_EXCERPT_CHARS,
    ReasoningLookup,
    excerpt_of,
)
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from tests.agent import test_task_decisions as decisions
from tests.agent import test_task_requirements as requirements
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat


def reasoned(body, text):
    body["choices"][0]["message"]["reasoning_content"] = text
    return body


def copy(body):
    return json.loads(json.dumps(body))


WHY_DECLARE = "I must declare the draft first. The write_draft call targets out.txt."
WHY_WRITE = "Now I write out.txt with the word drafted, because the task asked for a draft."


def decision_run(tmp_path, with_reasoning=True):
    declare, write = copy(decisions.DECLARE), copy(decisions.WRITE)
    if with_reasoning:
        reasoned(declare, WHY_DECLARE)
        reasoned(write, WHY_WRITE)
    options = decisions.options(record_model_turns=True)
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(
        services, transport=ScriptedChatTransport([declare, write, final_chat()])
    )
    result = arun(runner.run(decisions.AGENT, task(), options))
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    return services


def test_a_decision_report_carries_the_reasoning_of_the_declaring_and_the_executing_turn(tmp_path):
    services = decision_run(tmp_path)
    report = verify_decisions(services.run_root, "t1")
    (result,) = report.decisions
    assert (
        result.declared_reasoning.turn == 1
        and "declare the draft" in result.declared_reasoning.excerpt
    )
    assert (
        result.executed_reasoning.turn == 2 and "word drafted" in result.executed_reasoning.excerpt
    )
    assert result.declared_reasoning.state is ReasoningState.REPORTED
    assert report.problems[0].reasoning.turn == 1
    assert any("enters no verdict" in item for item in report.not_examined)


def test_the_reasoning_changes_no_verdict_and_can_be_left_out(tmp_path):
    services = decision_run(tmp_path)
    with_it = verify_decisions(services.run_root, "t1")
    without = verify_decisions(services.run_root, "t1", with_reasoning=False)
    assert with_it.verdict is without.verdict
    assert [item.kind for item in with_it.problems] == [item.kind for item in without.problems]
    assert without.decisions[0].declared_reasoning is None
    assert without.problems[0].reasoning is None


def test_a_run_whose_turns_were_not_recorded_gets_no_empty_references(tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(
        services,
        transport=ScriptedChatTransport([decisions.DECLARE, decisions.WRITE, final_chat()]),
    )
    arun(runner.run(decisions.AGENT, task(), decisions.options(record_model_turns=False)))
    report = verify_decisions(services.run_root, "t1")
    assert report.decisions[0].declared_reasoning is None
    assert not any("enters no verdict" in item for item in report.not_examined)


def requirement_run(tmp_path):
    bodies = [
        requirements.write_call(),
        requirements.declare_call("c2"),
        requirements.declare_call("c3", entries=requirements.COMPLETE),
        final_chat(),
    ]
    bodies[0] = reasoned(
        copy(bodies[0]), "East and West are the only regions, so write both totals."
    )
    bodies[2] = reasoned(
        copy(bodies[2]), "Each total serves q1 and q2, so I cite both for /East and /West."
    )
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(bodies))
    result = arun(
        runner.run(requirements.AGENT, task("t1"), requirements.options(record_model_turns=True))
    )
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    return services


def test_a_requirement_report_says_why_the_agent_declared_what_it_did(tmp_path):
    services = requirement_run(tmp_path)
    workspace = services.run_root / "workspaces" / "t1"
    report = verify_requirements(
        services.run_root, workspace, "t1", predicates=requirements.PREDICATES
    )
    assert report.ok
    cited = [
        atom.declared_reasoning
        for check in report.artifacts
        for atom in check.results
        if atom.declared_reasoning is not None
    ]
    assert cited and all(item.turn == 3 for item in cited)
    assert "cite both" in cited[0].excerpt
    plain = verify_requirements(
        services.run_root,
        workspace,
        "t1",
        predicates=requirements.PREDICATES,
        with_reasoning=False,
    )
    assert all(atom.declared_reasoning is None for c in plain.artifacts for atom in c.results)


def test_a_requirement_problem_carries_the_reasoning_of_the_write_that_caused_it(tmp_path):
    services = requirement_run(tmp_path)
    workspace = services.run_root / "workspaces" / "t1"
    report = verify_requirements(
        services.run_root,
        workspace,
        "t1",
        predicates={"ew": lambda atom, text: False, "two": lambda atom, text: True},
    )
    failed = [item for item in report.problems if item.status is VerificationStatus.FAIL]
    assert failed and failed[0].reasoning is not None
    assert failed[0].reasoning.turn == 1 and "only regions" in failed[0].reasoning.excerpt


def failing_run(tmp_path):
    ghost = reasoned(tool_chat("g1", "ghost", {"path": "a.txt"}), "I will call ghost on a.txt now.")
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport([ghost, final_chat()]))
    arun(runner.run(decisions.AGENT, task(), decisions.options(record_model_turns=True)))
    return services


def test_a_failure_names_the_turn_behind_it_and_what_the_model_said_then(tmp_path):
    services = failing_run(tmp_path)
    failure = attribute_failure(services.run_root, "t1")
    decision = failure.terminal_decision or failure.first_error_decision
    assert decision is not None and decision.reasoning is not None
    assert decision.reasoning.turn == decision.iteration
    assert "ghost" in decision.reasoning.excerpt
    assert decision.reasoning.excerpt_basis == "mentions"
    bare = attribute_failure(services.run_root, "t1", with_reasoning=False)
    assert (bare.terminal_decision or bare.first_error_decision).reasoning is None


def test_the_root_cause_carries_it_without_changing_the_ranking(tmp_path):
    services = failing_run(tmp_path)
    with_it = attribute_root_cause(services.run_root, "t1", assume_fault=True)
    without = attribute_root_cause(services.run_root, "t1", assume_fault=True, with_reasoning=False)
    assert [(c.kind, c.subject) for c in with_it.candidates] == [
        (c.kind, c.subject) for c in without.candidates
    ]
    primary = with_it.primary or with_it.candidates[0]
    assert primary.decision.reasoning is not None
    assert any("does not enter the ranking" in item for item in with_it.not_examined)


def test_the_excerpt_prefers_sentences_that_mention_a_term_and_is_bounded():
    text = (
        "First I looked around. The path a.txt is missing. Then I tried b.txt. Finally I gave up."
    )
    excerpt, basis, truncated = excerpt_of(text, ["a.txt", "b.txt"], 400)
    assert basis == "mentions" and excerpt == "The path a.txt is missing. … Then I tried b.txt."
    opening, basis, _ = excerpt_of(text, ["zzz"], 400)
    assert basis == "opening" and opening.startswith("First I looked")
    long = "word " * 400
    clipped, _basis, cut = excerpt_of(long, [], 120)
    assert len(clipped) <= 121 and cut
    assert MAX_REF_EXCERPT_CHARS == 400


def test_the_lookup_reads_each_run_once_and_finds_the_turn_of_a_call(tmp_path):
    services = decision_run(tmp_path)
    lookup = ReasoningLookup(services.run_root)
    assert lookup.has_record("t1") and not lookup.has_record("nobody")
    assert lookup.for_call("t1", "c1").turn == 2
    assert lookup.for_call("t1", "no-such-call") is None
    assert lookup.for_turn("t1", 99) is None


LONG_THOUGHT = (
    "The table lists four regions and the request names two of them, so I must filter. "
    "I add the East rows, then the West rows, then compare the totals to pick the larger. "
) * 40


def test_long_reasoning_is_stored_deflated_and_reads_back_whole(tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "service")
    declare = reasoned(copy(decisions.DECLARE), LONG_THOUGHT)
    runner = AgentTaskRunner(
        services,
        transport=ScriptedChatTransport([declare, decisions.WRITE, final_chat()]),
    )
    arun(runner.run(decisions.AGENT, task(), decisions.options(record_model_turns=True)))
    envelope = recorded_envelopes(services.run_root, "t1")[0]
    store = services.run_root / MODEL_TURN_DIRECTORY
    packed = store / f"{envelope.reasoning_sha256}{COMPRESSED_SUFFIX}"
    assert packed.is_file() and not (store / f"{envelope.reasoning_sha256}.json").exists()
    assert packed.stat().st_size < len(LONG_THOUGHT) / 4
    shown = show_reasoning(services.run_root, "t1", turn=1).turns[0]
    assert shown.state is ReasoningState.REPORTED and shown.text == LONG_THOUGHT
    from nailong_agent_sdk.developer_tools.model_record import verify_model_record

    assert verify_model_record(services.run_root, "t1").ok


def test_a_deflated_body_that_was_changed_or_truncated_is_found(tmp_path):
    store = ModelTurnStore(tmp_path)
    body = {"kind": "reported", "text": LONG_THOUGHT}
    digest = store.put(body, compress=True)
    packed = tmp_path / MODEL_TURN_DIRECTORY / f"{digest}{COMPRESSED_SUFFIX}"
    assert store.has(digest) and store.size(digest) == packed.stat().st_size
    assert store.get(digest) == body
    packed.write_bytes(zlib.compress(json.dumps({"kind": "reported", "text": "other"}).encode()))
    try:
        store.get(digest)
    except ValueError as error:
        assert "no longer hashes to its name" in str(error)
    else:
        raise AssertionError("an altered body was accepted")
    packed.write_bytes(packed.read_bytes()[:20])
    try:
        store.get(digest)
    except ValueError as error:
        assert "cannot be read" in str(error)
    else:
        raise AssertionError("a truncated body was accepted")


def test_short_bodies_and_uncompressed_puts_stay_plain_and_a_body_is_stored_once(tmp_path):
    store = ModelTurnStore(tmp_path)
    small = store.put({"text": "short"}, compress=True)
    big = store.put({"text": LONG_THOUGHT})
    again = store.put({"text": LONG_THOUGHT}, compress=True)
    directory = tmp_path / MODEL_TURN_DIRECTORY
    assert (directory / f"{small}.json").is_file() and (directory / f"{big}.json").is_file()
    assert big == again and not (directory / f"{big}{COMPRESSED_SUFFIX}").exists()
