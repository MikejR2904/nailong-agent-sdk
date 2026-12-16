import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings
from nailong_agent_sdk.agent.model_recording import (
    MODEL_TURN_DIRECTORY,
    REASONING_PRUNED_EVENT,
    ModelTurnStore,
)
from nailong_agent_sdk.agent.model_replay import recorded_envelopes, recorded_prunes
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools import (
    ReasoningRetentionPolicy,
    ReasoningState,
    locate_text,
    prune_reasoning,
    show_reasoning,
)
from nailong_agent_sdk.developer_tools.model_record import (
    ModelRecordProblemKind as Kind,
)
from nailong_agent_sdk.developer_tools.model_record import verify_model_record
from nailong_agent_sdk.developer_tools.reasoning_trace import ReasoningLookup
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from tests.agent import test_task_decisions as decisions
from tests.agent.test_reasoning_record import with_reasoning
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat
from tests.support.developer_tool_runs import cli

DECLARE_WHY = "I declare the write first, and it targets out.txt. " * 12
WRITE_WHY = "Then I write the draft with the word drafted into out.txt. " * 12
FINAL_WHY = "The file is written, so I can report completion. " * 12
EVERYTHING = ReasoningRetentionPolicy(keep_tools=[], keep_last_turns=0)


def run(tmp_path, bodies=None, evidence=None):
    plan = bodies or [
        with_reasoning(json.loads(json.dumps(decisions.DECLARE)), reasoning_content=DECLARE_WHY),
        with_reasoning(json.loads(json.dumps(decisions.WRITE)), reasoning_content=WRITE_WHY),
        with_reasoning(final_chat(), reasoning_content=FINAL_WHY),
    ]
    services = AgentRuntimeServices.open(tmp_path / "service", evidence=evidence)
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(plan))
    arun(runner.run(decisions.AGENT, task(), decisions.options(record_model_turns=True)))
    return services


def test_the_default_policy_keeps_declarations_approved_calls_and_the_last_turn(tmp_path):
    services = run(tmp_path)
    report = prune_reasoning(services.run_root, "t1")
    assert report.pruned == [] and report.applied is False
    reasons = {item.turn: item.reasons for item in report.kept}
    assert reasons[1] == ["issued a declare_decision call"]
    assert reasons[2] == ["call c1 has an approval record"]
    assert reasons[3] == ["one of the last turns"]


def test_a_dry_run_changes_nothing_and_says_what_it_would_free(tmp_path):
    services = run(tmp_path)
    before = sorted((services.run_root / MODEL_TURN_DIRECTORY).iterdir())
    report = prune_reasoning(services.run_root, "t1", EVERYTHING)
    assert [item.turn for item in report.pruned] == [1, 3] and report.bytes_freed > 0
    assert "would prune" in report.summary and report.applied is False
    assert sorted((services.run_root / MODEL_TURN_DIRECTORY).iterdir()) == before
    assert recorded_prunes(services.run_root, "t1") == {}


def test_applying_removes_the_bodies_and_the_ledger_says_so(tmp_path):
    services = run(tmp_path)
    kept = recorded_envelopes(services.run_root, "t1")[1].reasoning_sha256
    report = prune_reasoning(services.run_root, "t1", EVERYTHING, apply=True)
    assert report.applied and [item.turn for item in report.pruned] == [1, 3]
    store = ModelTurnStore(services.run_root, read_only=True)
    envelopes = recorded_envelopes(services.run_root, "t1")
    assert not store.has(envelopes[0].reasoning_sha256) and store.has(kept)
    marks = recorded_prunes(services.run_root, "t1")
    assert sorted(marks) == [1, 3]
    assert marks[1].reasoning_sha256 == envelopes[0].reasoning_sha256
    assert marks[1].reasoning_chars == len(DECLARE_WHY) and marks[1].bytes_freed > 0
    assert marks[1].excerpt.startswith("I declare the write first")
    events = [
        e for e in services.telemetry.iter_events("t1") if e.event_type == REASONING_PRUNED_EVENT
    ]
    assert len(events) == 2
    assert services.telemetry.chain_break("t1") is None


def test_a_pruned_record_still_verifies_and_counts_what_was_pruned(tmp_path):
    services = run(tmp_path)
    prune_reasoning(services.run_root, "t1", EVERYTHING, apply=True)
    record = verify_model_record(services.run_root, "t1")
    assert record.ok and record.reasoning_pruned_turns == 2 and record.reasoning_turns == 3
    assert "2 pruned by retention" in record.summary


def test_a_body_removed_without_the_ledger_saying_so_is_still_found(tmp_path):
    services = run(tmp_path)
    first = recorded_envelopes(services.run_root, "t1")[0]
    (services.run_root / MODEL_TURN_DIRECTORY / f"{first.reasoning_sha256}.json").unlink()
    kinds = [item.kind for item in verify_model_record(services.run_root, "t1").problems]
    assert Kind.BODY_MISSING in kinds


def test_a_prune_record_that_names_another_body_is_a_problem(tmp_path):
    services = run(tmp_path)
    prune_reasoning(services.run_root, "t1", EVERYTHING, apply=True)
    third = recorded_envelopes(services.run_root, "t1")[2].reasoning_sha256
    forged = recorded_prunes(services.run_root, "t1")[1].model_copy(
        update={"turn": 3, "reasoning_sha256": "f" * 64}
    )
    from nailong_agent_sdk.observability.telemetry_models import (
        TelemetryActor,
        TelemetryAuthority,
        TelemetryContext,
    )

    services.telemetry.emit(
        REASONING_PRUNED_EVENT,
        TelemetryContext(run_id="t1", task_id="t1"),
        actor=TelemetryActor(kind="system", identifier="x"),
        authority=TelemetryAuthority.SYSTEM,
        status="pruned",
        payload=forged.model_dump(mode="json"),
    )
    assert third != "f" * 64
    kinds = [item.kind for item in verify_model_record(services.run_root, "t1").problems]
    assert Kind.PRUNE_MISMATCH in kinds


def test_a_pruned_turn_reads_as_pruned_with_its_excerpt_and_counts_as_unreasoned(tmp_path):
    services = run(tmp_path)
    prune_reasoning(services.run_root, "t1", EVERYTHING, apply=True)
    report = show_reasoning(services.run_root, "t1")
    states = [item.state for item in report.turns]
    assert states == [ReasoningState.PRUNED, ReasoningState.REPORTED, ReasoningState.PRUNED]
    assert report.turns[0].chars == len(DECLARE_WHY) and report.turns[0].text is None
    assert (
        report.turns[0].excerpt.startswith("I declare") and "pruned by retention" in report.summary
    )
    ref = ReasoningLookup(services.run_root).for_turn("t1", 1, ["write"])
    assert ref.state is ReasoningState.PRUNED and ref.truncated and ref.excerpt_basis == "opening"
    origin = locate_text(services.run_root, "t1", "completion")
    assert 3 in origin.turns_without_reasoning


def test_applying_twice_prunes_nothing_more(tmp_path):
    services = run(tmp_path)
    prune_reasoning(services.run_root, "t1", EVERYTHING, apply=True)
    again = prune_reasoning(services.run_root, "t1", EVERYTHING, apply=True)
    assert again.pruned == [] and again.already_pruned == [1, 3]


def test_a_failed_run_keeps_all_of_its_reasoning_unless_told_otherwise(tmp_path):
    ghost = with_reasoning(json.loads(json.dumps(decisions.WRITE)), reasoning_content=WRITE_WHY)
    ghost["choices"][0]["message"]["tool_calls"][0]["function"]["name"] = "ghost"
    services = run(tmp_path, bodies=[ghost, final_chat()])
    kept = prune_reasoning(services.run_root, "t1", EVERYTHING)
    assert kept.pruned == [] and "did not finish cleanly" in kept.skipped_because
    forced = prune_reasoning(
        services.run_root,
        "t1",
        EVERYTHING.model_copy(update={"keep_failed_runs": False}),
    )
    assert forced.skipped_because is None


def test_a_record_that_does_not_verify_is_not_thinned_out(tmp_path):
    services = run(tmp_path)
    first = recorded_envelopes(services.run_root, "t1")[0]
    (services.run_root / MODEL_TURN_DIRECTORY / f"{first.response_sha256}.json").unlink()
    report = prune_reasoning(services.run_root, "t1", EVERYTHING, apply=True)
    assert report.pruned == [] and "does not verify" in report.skipped_because


def test_a_recent_run_is_left_alone_until_it_is_old_enough(tmp_path):
    services = run(tmp_path)
    policy = EVERYTHING.model_copy(update={"older_than_seconds": 3600})
    young = prune_reasoning(services.run_root, "t1", policy)
    assert "not old enough" in young.skipped_because
    later = datetime.now(UTC) + timedelta(hours=2)
    old = prune_reasoning(services.run_root, "t1", policy, now=later)
    assert old.skipped_because is None and len(old.pruned) == 2


def test_a_run_with_no_recorded_turns_and_a_bad_policy_are_refused(tmp_path):
    services = run(tmp_path)
    assert "no model turn" in prune_reasoning(services.run_root, "nobody").skipped_because
    with pytest.raises(ValidationError):
        ReasoningRetentionPolicy(keep_last_turns=-1)


def test_the_first_and_last_turn_protections_and_an_empty_excerpt(tmp_path):
    services = run(tmp_path)
    policy = ReasoningRetentionPolicy(keep_tools=[], keep_first_turns=1, keep_last_turns=0)
    report = prune_reasoning(
        services.run_root, "t1", policy.model_copy(update={"excerpt_chars": 0})
    )
    assert [item.turn for item in report.pruned] == [3]
    assert report.pruned[0].excerpt is None
    assert {item.turn: item.reasons for item in report.kept}[1] == ["one of the first turns"]


def test_the_command_line_is_a_dry_run_until_told_to_apply(tmp_path):
    services = run(tmp_path)
    dry = cli("prune-reasoning", services.run_root, "t1", "--keep-last", "0", "--keep-tool", "none")
    assert dry.returncode == 0, dry.stderr
    body = json.loads(dry.stdout)
    assert body["applied"] is False and [item["turn"] for item in body["pruned"]] == [1, 3]
    done = cli(
        "prune-reasoning",
        services.run_root,
        "t1",
        "--keep-last",
        "0",
        "--keep-tool",
        "none",
        "--apply",
    )
    assert json.loads(done.stdout)["applied"] is True
    assert json.loads(cli("verify-model-record", services.run_root, "t1").stdout)["ok"] is True


def test_the_evidence_profile_accepts_a_run_whose_reasoning_was_pruned(tmp_path):
    key = tmp_path / "writer.key"
    key.write_text(Ed25519Signer.generate("ops").private_key_hex(), encoding="utf-8")
    evidence = EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="ops",
            checkpoint_directory=tmp_path / "anchors",
            require_recorder=False,
        )
    )
    services = run(tmp_path, evidence=evidence)
    services.audit_logs.close()
    prune_reasoning(services.run_root, "t1", EVERYTHING, apply=True)
    reopened = AgentRuntimeServices.open(services.run_root, evidence=evidence)
    try:
        report = evidence.verify(reopened, "t1")
    finally:
        reopened.telemetry.close()
        reopened.audit_logs.close()
    failed = [item.check for item in report.findings if not item.ok]
    assert failed == [] and report.ok
