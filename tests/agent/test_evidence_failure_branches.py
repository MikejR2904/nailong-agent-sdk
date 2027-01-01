import time

import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent.continuity import COMPLETED_EVENT, HEARTBEAT_EVENT, INTENT_EVENT  # noqa: E402
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer  # noqa: E402
from nailong_agent_sdk.observability.telemetry_models import (  # noqa: E402
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.tools.approval_plan import (  # noqa: E402
    PLAN_APPROVED_EVENT,
    ApprovalPlan,
    PlanStep,
    approve_plan,
)
from nailong_agent_sdk.tools.delegation_receipts import DELEGATION_ACCEPTED_EVENT  # noqa: E402
from nailong_agent_sdk.tools.sandbox_profile import SANDBOX_PROFILE_EVENT, SandboxProfile  # noqa: E402
from tests.agent import test_approval_plan_evidence as plans  # noqa: E402
from tests.agent import test_delegation_evidence as delegation  # noqa: E402
from tests.agent import test_run_continuity as continuity  # noqa: E402
from tests.support.chat_provider import final_chat  # noqa: E402
from tests.tools.test_delegation_receipts import root, scope, write  # noqa: E402

CONTEXT = TelemetryContext(run_id="t1", node_id="t1", task_id="t1")
ACTOR = TelemetryActor(kind="test", identifier="test")


def put(services, event_type, payload):
    services.telemetry.emit(
        event_type,
        CONTEXT,
        actor=ACTOR,
        authority=TelemetryAuthority.SYSTEM,
        status="recorded",
        payload=payload,
    )


def second_plan(**fields):
    return ApprovalPlan(
        plan_id="p2",
        created_by="agent",
        steps=[PlanStep(id="drafts", tool="write_draft", targets=["out/*.txt"], max_calls=2)],
        **fields,
    )


def approval_event(services, chosen, decision):
    put(
        services,
        PLAN_APPROVED_EVENT,
        {"plan": chosen.model_dump(mode="json"), "decision": decision.model_dump(mode="json")},
    )


def plan_findings(evidence, services):
    return delegation.verify(evidence, services)["approval-plans"]


def test_an_approval_that_names_another_plan_and_one_made_on_other_text_are_each_found(tmp_path):
    evidence, services, _chosen = plans.governed(tmp_path)
    chosen = second_plan()
    good = approve_plan(chosen, "lead")
    approval_event(services, chosen, good.model_copy(update={"plan_sha256": "a" * 64}))
    found = plan_findings(evidence, services)
    assert not found.ok and "the approval names plan aaaaaaaaaaaa" in found.detail
    other = second_plan().model_copy(update={"plan_id": "p3"})
    approval_event(
        services,
        other,
        approve_plan(other, "lead").model_copy(update={"rendered_sha256": "b" * 64}),
    )
    assert (
        "the approver saw text other than the plan's rendering"
        in plan_findings(evidence, services).detail
    )


def test_a_plan_approved_by_someone_whose_key_was_never_registered_is_found(tmp_path):
    public = Ed25519Signer.generate("someone-else").public_key_hex
    evidence, services, _chosen = plans.governed(tmp_path, keys={"someone-else": public})
    found = plan_findings(evidence, services)
    assert not found.ok and 'no key is registered for "lead"' in found.detail


def test_a_plan_approval_that_cannot_be_read_is_reported(tmp_path):
    evidence, services, _chosen = plans.governed(tmp_path)
    put(services, PLAN_APPROVED_EVENT, {"plan": {}, "decision": {}})
    found = plan_findings(evidence, services)
    assert not found.ok and "is not a plan approval" in found.detail


def test_a_use_recorded_before_its_plan_was_approved_is_found(tmp_path):
    evidence, services, _chosen = plans.governed(tmp_path)
    chosen = second_plan()
    plans.add_event(services, plans.use(chosen, "drafts"))
    approval_event(services, chosen, approve_plan(chosen, "lead"))
    found = plan_findings(evidence, services)
    assert not found.ok and "before it was approved" in found.detail


def test_a_use_after_the_plan_expired_is_found(tmp_path):
    evidence, services, _chosen = plans.governed(tmp_path)
    chosen = second_plan(expires_at_utc="2020-01-01T00:00:00+00:00")
    approval_event(services, chosen, approve_plan(chosen, "lead"))
    plans.add_event(services, plans.use(chosen, "drafts"))
    found = plan_findings(evidence, services)
    assert not found.ok and "used after plan expired at 2020-01-01" in found.detail


def test_an_approval_event_that_is_not_an_approval_is_reported(tmp_path):
    evidence, services = delegation.governed(tmp_path)
    put(services, "approval.granted", {"kind": "granted"})
    found = delegation.verify(evidence, services)["approval-signatures"]
    assert not found.ok and "is not an approval event" in found.detail


def test_a_delegation_chain_that_cannot_be_read_is_reported(tmp_path):
    evidence, services = delegation.governed(tmp_path)
    put(services, DELEGATION_ACCEPTED_EVENT, {"chain": "nope", "leaf_sha256": "0" * 64})
    found = delegation.verify(evidence, services)["delegation-chain"]
    assert not found.ok and "the chain cannot be read" in found.detail


def test_a_recorded_leaf_digest_that_is_not_the_chains_is_found(tmp_path):
    evidence, services = delegation.governed(tmp_path)
    chain = root(scope=scope(paths=["out/*"], max_calls=2), nonce="00000011")
    put(
        services,
        DELEGATION_ACCEPTED_EVENT,
        {"chain": [chain.model_dump(mode="json")], "leaf_sha256": "0" * 64, "cross_org_hops": 1},
    )
    found = delegation.verify(evidence, services)["delegation-chain"]
    assert not found.ok and "the recorded leaf digest is not the chain's" in found.detail


def test_more_calls_than_the_last_receipt_allows_are_found_from_the_journal(tmp_path):
    bodies = [write("c1", "out/a.txt"), write("c2", "out/b.txt"), final_chat()]
    evidence, services = delegation.governed(tmp_path, bodies=bodies)
    narrow = root(scope=scope(paths=["out/*"], max_calls=1), nonce="00000012")
    put(
        services,
        DELEGATION_ACCEPTED_EVENT,
        {
            "chain": [narrow.model_dump(mode="json")],
            "leaf_sha256": narrow.digest,
            "cross_org_hops": 1,
        },
    )
    found = delegation.verify(evidence, services)["delegation-chain"]
    assert not found.ok and "2 call(s) ran under a delegation of 1" in found.detail


def test_a_journal_that_cannot_be_read_is_reported_by_the_checks_that_need_it(tmp_path):
    evidence, services = delegation.governed(tmp_path, write_ahead_calls=True)
    for item in (tmp_path / "run" / ".agent-tool-results").glob("result-*.json"):
        item.unlink()
        break
    found = delegation.verify(evidence, services)
    assert not found["write-ahead-calls"].ok
    assert "the journal cannot be read" in found["write-ahead-calls"].detail


def first_run(tmp_path, **settings):
    profile, services = continuity.run(tmp_path, write_ahead_calls=False, heartbeat_seconds=None)
    return continuity.evidence(tmp_path / "strict", **settings), services


def test_an_outcome_recorded_before_its_intent_is_found(tmp_path):
    profile, services = first_run(tmp_path)
    continuity.emit(services, COMPLETED_EVENT, {"tool_call_id": "c9", "result_sha256": "1" * 64})
    continuity.emit(services, INTENT_EVENT, {"tool_call_id": "c9", "arguments_sha256": "2" * 64})
    found = continuity.verified(profile, services)["write-ahead-calls"]
    assert not found.ok and 'call "c9" has an outcome before its intent' in found.detail


def test_a_call_that_succeeded_with_no_intent_is_found_once_any_call_has_one(tmp_path):
    profile, services = first_run(tmp_path)
    continuity.emit(services, INTENT_EVENT, {"tool_call_id": "c9", "arguments_sha256": "2" * 64})
    continuity.emit(services, COMPLETED_EVENT, {"tool_call_id": "c9", "result_sha256": "1" * 64})
    found = continuity.verified(profile, services)["write-ahead-calls"]
    assert not found.ok and 'call "c1" succeeded with no intent written ahead' in found.detail


def test_a_sandbox_declaration_that_cannot_be_read_or_does_not_match_its_digest_is_found(tmp_path):
    profile, services = first_run(tmp_path)
    continuity.emit(services, SANDBOX_PROFILE_EVENT, {"profile": {"kind": "bogus"}})
    profile_ok = SandboxProfile.native()
    continuity.emit(
        services,
        SANDBOX_PROFILE_EVENT,
        {"profile": profile_ok.model_dump(mode="json"), "profile_sha256": "0" * 64},
    )
    found = continuity.verified(profile, services)["sandbox-profile"]
    assert not found.ok
    assert "the profile cannot be read" in found.detail
    assert "the recorded digest is not the profile's" in found.detail


def test_records_that_continue_after_the_beats_stopped_are_found(tmp_path):
    profile, services = first_run(tmp_path, heartbeat_max_gap_seconds=1e-9)
    continuity.emit(
        services, HEARTBEAT_EVENT, {"beat": 1, "interval_seconds": 0.05, "final": False}
    )
    time.sleep(0.05)
    continuity.emit(services, INTENT_EVENT, {"tool_call_id": "late", "arguments_sha256": "3" * 64})
    found = continuity.verified(profile, services)["heartbeat"]
    assert (
        not found.ok
        and "records continue" in found.detail
        and "after the last beat" in found.detail
    )


def verdict(services, **fields):
    put(
        services,
        "agent.verification-completed",
        {"details": {"gate_id": "g1", "verdict": "pass", "passed": True, **fields}},
    )


def test_a_required_calibration_that_cannot_be_checked_is_reported_each_way(tmp_path):
    profile, services = continuity.run(tmp_path)
    verdict(services)
    verdict(services, evidence={"calibration": {"sha256": "c" * 64}})
    strict = continuity.evidence(tmp_path / "s", require_calibrated_verifiers=True)
    found = continuity.verified(strict, services)["verifier-calibration"]
    assert not found.ok
    assert "calibration_directory or calibration_requirements is not set" in found.detail
    loose = continuity.evidence(tmp_path / "l")
    again = continuity.verified(loose, services)["verifier-calibration"]
    assert not again.ok and "no calibration_directory is configured" in again.detail


def test_a_verdict_that_cites_a_calibration_nobody_stored_is_found(tmp_path):
    profile, services = continuity.run(tmp_path)
    verdict(services, evidence={"calibration": {"sha256": "d" * 64}})
    directory = tmp_path / "calibrations"
    directory.mkdir()
    configured = continuity.evidence(tmp_path / "c", calibration_directory=directory)
    found = continuity.verified(configured, services)["verifier-calibration"]
    assert not found.ok and "No calibration record" in found.detail
