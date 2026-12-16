import json

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools import check_prov, export_prov
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from tests.agent.test_delegation_evidence import governed
from tests.agent.test_task_requirements import AGENT, options
from tests.developer_tools.test_assumption_audit import ARTIFACT, CONTENT
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat
from tests.support.developer_tool_runs import cli


def exported(tmp_path):
    turns = [
        tool_chat("c1", "write_draft", {"path": "facts.json", "content": CONTENT}),
        tool_chat("c2", "declare_support", {"artifact_id": ARTIFACT, "goal": "report totals"}),
        final_chat(),
    ]
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(turns))
    result = arun(runner.run(AGENT, task("t1"), options(record_model_turns=True)))
    assert result.status.value == "completed", result.reason
    return services, export_prov(services.run_root, "t1", services.run_root / "workspaces" / "t1")


def test_a_run_exports_turns_calls_and_artifact_versions_that_resolve(tmp_path):
    _services, document = exported(tmp_path)
    check = check_prov(document)
    assert check.ok, [item.detail for item in check.problems]
    assert "nailong:run/t1" in document["agent"]
    assert any(k.startswith("nailong:turn/") for k in document["activity"])
    assert any(k.startswith("nailong:call/") for k in document["activity"])
    versions = [k for k in document["entity"] if k.startswith("nailong:version/")]
    assert versions and document["wasGeneratedBy"]
    assert document["wasAssociatedWith"]


def test_the_export_is_deterministic_and_plain_json(tmp_path):
    services, first = exported(tmp_path)
    second = export_prov(services.run_root, "t1", services.run_root / "workspaces" / "t1")
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_a_dangling_reference_is_named():
    document = {
        "entity": {"nailong:e": {}},
        "activity": {},
        "agent": {},
        "wasGeneratedBy": {"_:1": {"prov:entity": "nailong:e", "prov:activity": "nailong:gone"}},
        "actedOnBehalfOf": {"_:2": {"prov:delegate": "nailong:a"}},
    }
    check = check_prov(document)
    assert not check.ok and check.relations == 2
    details = " ".join(item.detail for item in check.problems)
    assert 'activity "nailong:gone"' in details
    assert 'has no "prov:delegate"' not in details and 'has no "prov:responsible"' in details


def test_the_command_line_writes_the_document(tmp_path):
    services, _document = exported(tmp_path)
    out = tmp_path / "prov.json"
    done = cli(
        "export-prov",
        services.run_root,
        "t1",
        "--workspace",
        services.run_root / "workspaces" / "t1",
        "--out",
        out,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(out.read_text(encoding="utf-8"))["agent"]
    assert json.loads(done.stdout)["ok"] is True


def test_a_delegation_chain_becomes_acted_on_behalf_of_from_agent_to_organisation(tmp_path):
    _evidence, services = governed(tmp_path)
    document = export_prov(services.run_root, "t1")
    assert check_prov(document).ok
    behalf = list(document["actedOnBehalfOf"].values())
    assert len(behalf) >= 2
    delegations = [item for item in behalf if item.get("prov:type") == "nailong:delegation-receipt"]
    assert delegations
    for item in delegations:
        assert item["prov:responsible"].startswith("nailong:org/")
        assert item["prov:delegate"].startswith("nailong:agent/")
        assert item["nailong:floor"] in {"D", "M", "H"}
    assert any(item.get("prov:type") == "nailong:run-leaf" for item in behalf)


def test_an_approval_names_who_decided_it_and_the_call_it_let_through(tmp_path):
    _evidence, services = governed(tmp_path)
    services.telemetry.emit(
        "approval.consumed",
        TelemetryContext(run_id="t1", node_id="t1", task_id="t1"),
        actor=TelemetryActor(kind="test", identifier="test"),
        authority=TelemetryAuthority.SYSTEM,
        status="consumed",
        payload={
            "capability": "draft.write",
            "approval_id": "ap-1",
            "tool": "write_draft",
            "tool_call_id": "c1",
            "decided_by": "lead",
        },
    )
    document = export_prov(services.run_root, "t1")
    assert check_prov(document).ok
    assert "nailong:approver/lead" in document["agent"]
    informed = [
        item
        for item in document["wasInformedBy"].values()
        if item["prov:informant"].startswith("nailong:approval/")
    ]
    assert informed and informed[0]["prov:informed"] == "nailong:call/c1"
