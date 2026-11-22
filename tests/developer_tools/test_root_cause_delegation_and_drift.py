import json

from nailong_agent_sdk.agent.references import ApprovedInputsGate
from nailong_agent_sdk.developer_tools.attribute_root_cause import (
    CauseKind,
    FaultClass,
    attribute_root_cause,
)
from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from tests.developer_tools.test_attribute_root_cause_decisions import (
    attribute_write,
    gated,
    kinds,
    written_run,
)
from tests.support.developer_tool_runs import cli


def delegate(root, orchestration_id="orch-1", **fields):
    payload = {
        "delegator_role": "owner",
        "agent_identity": "agent-r0",
        "profile_id": "p1",
        "capability_ids": ["draft.write"],
        "expanded_capability_ids": [],
        "expanded_paths": [],
        "authorized_by": None,
        **fields,
    }
    telemetry = TelemetryStore(root)
    try:
        telemetry.emit(
            "orchestration.delegated",
            TelemetryContext(run_id=orchestration_id),
            actor=TelemetryActor(kind="system", identifier="test", role="orchestrator"),
            authority=TelemetryAuthority.DETERMINISTIC,
            status="prepared",
            payload=payload,
        )
    finally:
        telemetry.close()


def write_candidate(analysis):
    return next(c for c in analysis.candidates if c.kind is CauseKind.DEFECTIVE_WRITE)


def test_a_write_by_a_worker_with_more_than_its_delegator_names_who_authorized_it(tmp_path):
    written_run(tmp_path, stored="BAD total", sent="BAD total")
    delegate(
        tmp_path,
        expanded_capability_ids=["filesystem.delete"],
        expanded_paths=["constraints"],
        authorized_by="lead.engineer",
    )
    analysis = attribute_write(tmp_path, orchestration_ids=["orch-1"])
    item = write_candidate(analysis)
    assert item.delegation.delegator_role == "owner" and item.delegation.profile_id == "p1"
    assert item.delegation.expanded_capability_ids == ["filesystem.delete"]
    assert item.delegation.authorized_by == "lead.engineer"
    note = next(line for line in item.evidence if "beyond the delegator grant" in line)
    assert "filesystem.delete" in note and "lead.engineer" in note


def test_a_worker_within_its_delegators_grant_is_tied_to_the_delegation_without_a_warning(tmp_path):
    written_run(tmp_path, stored="BAD total", sent="BAD total")
    delegate(tmp_path)
    item = write_candidate(attribute_write(tmp_path, orchestration_ids=["orch-1"]))
    assert item.delegation.expanded_capability_ids == []
    assert not any("beyond the delegator grant" in line for line in item.evidence)


def test_a_write_by_another_worker_is_not_tied_to_the_delegation(tmp_path):
    written_run(tmp_path, stored="BAD total", sent="BAD total")
    delegate(tmp_path, agent_identity="agent-someone-else")
    assert (
        write_candidate(attribute_write(tmp_path, orchestration_ids=["orch-1"])).delegation is None
    )


def test_without_orchestration_ids_no_delegation_is_read(tmp_path):
    written_run(tmp_path, stored="BAD total", sent="BAD total")
    delegate(tmp_path, expanded_capability_ids=["filesystem.delete"])
    assert write_candidate(attribute_write(tmp_path)).delegation is None


def test_an_orchestration_with_no_delegation_event_is_listed_as_not_examined(tmp_path):
    written_run(tmp_path, stored="BAD total", sent="BAD total")
    analysis = attribute_write(tmp_path, orchestration_ids=["orch-9"])
    assert any(
        'Orchestration "orch-9" recorded no delegation event' in line
        for line in analysis.not_examined
    )


def gate_run(root, run_id, approved, version="v3"):
    (root / "top.sdc").write_bytes(b"changed")
    gate = ApprovedInputsGate(
        root, {"top.sdc": sha256_hex(approved)}, origin="design-review", version=version
    )
    gated(root, run_id, gate.verify)


def drift(analysis):
    return [c for c in analysis.candidates if c.kind is CauseKind.REFERENCE_DRIFT]


def test_the_same_reference_label_checked_against_different_bytes_is_drift(tmp_path):
    gate_run(tmp_path, "g1", "clock 10")
    gate_run(tmp_path, "g2", "clock 12")
    analysis = attribute_root_cause(tmp_path, "g1", include_verdicts=True, related_runs=["g2"])
    (item,) = drift(analysis)
    assert item.subject == "g" and item.fault_class is FaultClass.REFERENCE
    assert "design-review v3 with 2 different contents" in item.summary
    assert "in g1" in item.summary and "in g2" in item.summary


def test_the_same_reference_in_two_runs_is_not_drift(tmp_path):
    gate_run(tmp_path, "g1", "clock 10")
    gate_run(tmp_path, "g2", "clock 10")
    analysis = attribute_root_cause(tmp_path, "g1", include_verdicts=True, related_runs=["g2"])
    assert drift(analysis) == []


def test_a_reference_whose_version_changed_with_its_bytes_is_not_drift(tmp_path):
    gate_run(tmp_path, "g1", "clock 10", version="v3")
    gate_run(tmp_path, "g2", "clock 12", version="v4")
    analysis = attribute_root_cause(tmp_path, "g1", include_verdicts=True, related_runs=["g2"])
    assert drift(analysis) == []


def test_one_run_alone_cannot_show_drift(tmp_path):
    gate_run(tmp_path, "g1", "clock 10")
    assert drift(attribute_root_cause(tmp_path, "g1", include_verdicts=True)) == []


def test_drift_is_not_looked_for_unless_verdicts_are_included(tmp_path):
    gate_run(tmp_path, "g1", "clock 10")
    gate_run(tmp_path, "g2", "clock 12")
    analysis = attribute_root_cause(tmp_path, "g1", related_runs=["g2"])
    assert CauseKind.REFERENCE_DRIFT not in kinds(analysis)


def test_drift_ranks_with_the_other_reference_facts_above_the_rejection(tmp_path):
    gate_run(tmp_path, "g1", "clock 10")
    gate_run(tmp_path, "g2", "clock 12")
    analysis = attribute_root_cause(tmp_path, "g1", include_verdicts=True, related_runs=["g2"])
    order = kinds(analysis)
    assert order.index(CauseKind.REFERENCE_DRIFT) < order.index(CauseKind.VERIFICATION_REJECTED)


def test_the_command_reads_an_orchestrations_delegations(tmp_path):
    written_run(tmp_path, stored="BAD total", sent="BAD total")
    delegate(tmp_path, expanded_capability_ids=["filesystem.delete"], authorized_by="lead")
    done = cli(
        "attribute-root-cause",
        tmp_path,
        "r1",
        "--workspace",
        tmp_path,
        "--artifact",
        "out.txt",
        "--artifact-contains",
        "BAD",
        "--related-run",
        "r0",
        "--orchestration",
        "orch-1",
    )
    assert done.returncode == 1, done.stderr
    report = json.loads(done.stdout)
    tied = [c["delegation"] for c in report["candidates"] if c["delegation"] is not None]
    assert tied and tied[0]["authorized_by"] == "lead"
