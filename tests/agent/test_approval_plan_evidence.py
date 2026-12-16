from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.tools.approval_plan import ApprovalPlan, PlanStep, approve_plan
from tests.agent.test_task_preapprovals import BUILTIN, ENDPOINT
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

AGENT = definition(tools=[BUILTIN["write_draft"]], max_iterations=8)


def plan(max_calls=2):
    return ApprovalPlan(
        plan_id="p1",
        created_by="agent",
        steps=[
            PlanStep(id="drafts", tool="write_draft", targets=["out/*.txt"], max_calls=max_calls)
        ],
    )


def governed(tmp_path, *, signer=None, keys=None, max_calls=2):
    tmp_path.mkdir(parents=True, exist_ok=True)
    key = tmp_path / "writer.key"
    key.write_text(Ed25519Signer.generate("ops").private_key_hex(), encoding="utf-8")
    approver_files = {}
    for who, public in (keys or {}).items():
        path = tmp_path / f"{who}.pub"
        path.write_text(public, encoding="utf-8")
        approver_files[who] = path
    evidence = EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="ops",
            checkpoint_directory=tmp_path / "anchors",
            require_recorder=False,
            approver_public_keys=approver_files,
        )
    )
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=evidence)
    chosen = plan(max_calls)
    decision = approve_plan(chosen, "lead", signer=signer)
    options = TaskRunOptions.model_validate(
        {
            "model_endpoint": ENDPOINT,
            "permissions": {"capabilities": ["draft.write"]},
            "declared_output_paths": ["out/a.txt", "out/b.txt"],
            "approval_plan": chosen.model_dump(mode="json"),
            "plan_approval": decision.model_dump(mode="json"),
        }
    )
    bodies = [
        tool_chat("c1", "write_draft", {"path": "out/a.txt", "content": "x"}),
        tool_chat("c2", "write_draft", {"path": "out/b.txt", "content": "y"}),
        final_chat(),
    ]
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(bodies))
    arun(runner.run(AGENT, task(), options))
    return evidence, services, chosen


def use(chosen, step, kind="consumed", tool="write_draft"):
    return {"kind": kind, "plan_sha256": chosen.digest, "plan_step": step, "tool": tool}


def add_event(services, payload):
    services.telemetry.emit(
        f"approval.{payload['kind']}",
        TelemetryContext(run_id="t1", node_id="t1", task_id="t1"),
        actor=TelemetryActor(kind="test", identifier="test"),
        authority=TelemetryAuthority.SYSTEM,
        status="recorded",
        payload={"run_id": "t1", "node_id": "t1", "capability": "draft.write", **payload},
    )


def verify(evidence, services):
    services.audit_logs.close()
    reopened = AgentRuntimeServices.open(services.run_root, evidence=evidence)
    try:
        report = evidence.verify(reopened, "t1")
    finally:
        reopened.telemetry.close()
        reopened.audit_logs.close()
    return {item.check: item for item in report.findings}


def test_a_run_whose_calls_stayed_inside_its_plan_passes_the_plan_check(tmp_path):
    evidence, services, _plan = governed(tmp_path)
    finding = verify(evidence, services)["approval-plans"]
    assert finding.ok, finding.detail
    assert "1 plan(s) approved; 2 call(s) used" in finding.detail


def test_a_signed_plan_passes_with_the_approvers_key_and_a_wrong_or_missing_signature_fails(
    tmp_path,
):
    lead = Ed25519Signer.generate("lead")
    evidence, services, _plan = governed(tmp_path, signer=lead, keys={"lead": lead.public_key_hex})
    assert verify(evidence, services)["approval-plans"].ok
    unsigned_evidence, unsigned_services, _ = governed(
        tmp_path / "unsigned", keys={"lead": lead.public_key_hex}
    )
    finding = verify(unsigned_evidence, unsigned_services)["approval-plans"]
    assert not finding.ok and "is not signed" in finding.detail
    other = Ed25519Signer.generate("lead")
    forged_evidence, forged_services, _ = governed(
        tmp_path / "forged", signer=other, keys={"lead": lead.public_key_hex}
    )
    assert "does not match" in verify(forged_evidence, forged_services)["approval-plans"].detail


def test_a_use_that_cites_no_approved_plan_a_missing_step_or_too_many_calls_is_found(tmp_path):
    evidence, services, chosen = governed(tmp_path / "a")
    add_event(
        services,
        {"kind": "consumed", "plan_sha256": "f" * 64, "plan_step": "drafts", "tool": "write_draft"},
    )
    assert "which no event approved" in verify(evidence, services)["approval-plans"].detail
    second, other, chosen = governed(tmp_path / "b")
    add_event(
        other,
        {
            "kind": "consumed",
            "plan_sha256": chosen.digest,
            "plan_step": "ghost",
            "tool": "write_draft",
        },
    )
    assert 'names step "ghost"' in verify(second, other)["approval-plans"].detail
    third, crowded, chosen = governed(tmp_path / "c", max_calls=2)
    add_event(
        crowded,
        {
            "kind": "consumed",
            "plan_sha256": chosen.digest,
            "plan_step": "drafts",
            "tool": "write_draft",
        },
    )
    assert "at most 2" in verify(third, crowded)["approval-plans"].detail


def test_a_call_of_another_tool_under_a_step_is_found(tmp_path):
    evidence, services, chosen = governed(tmp_path)
    add_event(
        services,
        {
            "kind": "used",
            "plan_sha256": chosen.digest,
            "plan_step": "drafts",
            "tool": "run_command",
        },
    )
    detail = verify(evidence, services)["approval-plans"].detail
    assert 'tool "run_command" ran under step "drafts"' in detail


def test_a_run_with_no_plan_has_no_plan_finding(tmp_path):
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
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=evidence)
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport([final_chat()]))
    options = TaskRunOptions.model_validate({"model_endpoint": ENDPOINT})
    arun(runner.run(definition(), task(), options))
    assert "approval-plans" not in verify(evidence, services)
