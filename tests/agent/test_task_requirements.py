import json

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskOptionError, TaskRunOptions
from nailong_agent_sdk.developer_tools.requirement_trace import verify_requirements
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.tools.core import core_tool_definitions
from nailong_agent_sdk.tools.requirement_support import (
    OpenQuestion,
    QuestionPolicy,
    Requirement,
    RequirementCatalog,
    SourceKind,
    load_frozen_catalog,
)
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

ENDPOINT = {
    "base_url": "http://127.0.0.1:9/v1",
    "api_key": "sk-live-0123456789abcdef",
    "allow_insecure_http": True,
}
BUILTIN = {item.name: item for item in core_tool_definitions()}
AGENT = definition(tools=[BUILTIN["write_draft"], BUILTIN["declare_support"]], max_iterations=8)
FACTS = '{"East": 120, "West": 80}'
ARTIFACT = f"sha256:{sha256_hex(FACTS)}"
CATALOG = RequirementCatalog(
    catalog_id="sales",
    request_sha256="a" * 64,
    requirements=[
        Requirement(
            id="q1", text="East and West only", source=SourceKind.ACCEPTANCE_CRITERIA, check_id="ew"
        ),
        Requirement(
            id="q2", text="two totals", source=SourceKind.ACCEPTANCE_CRITERIA, check_id="two"
        ),
    ],
    questions=[
        OpenQuestion(
            id="u1",
            text="who wins a tie",
            policy=QuestionPolicy.MUST_ASK,
            source=SourceKind.RISK_LIST,
            approved_by="lead",
        )
    ],
)
PREDICATES = {"ew": lambda atom, text: "North" not in text, "two": lambda atom, text: True}


def options(**overrides):
    base = {
        "model_endpoint": ENDPOINT,
        "permissions": {
            "capabilities": ["draft.write", "requirements.declare"],
            "approved_capabilities": ["draft.write"],
        },
        "builtin_tools": ["write_draft", "declare_support"],
        "declared_output_paths": ["facts.json"],
        "requirements": CATALOG.model_dump(mode="json"),
    }
    return TaskRunOptions.model_validate({**base, **overrides})


def run_scripted(tmp_path, bodies, **overrides):
    services = AgentRuntimeServices.open(tmp_path / "service")
    subject = AgentTaskRunner(services, transport=ScriptedChatTransport(bodies))
    result = arun(subject.run(AGENT, task("t1"), options(**overrides)))
    return result, services


def write_call():
    return tool_chat("c1", "write_draft", {"path": "facts.json", "content": FACTS})


def declare_call(call_id, **arguments):
    arguments = {"goal": "report the totals", **arguments}
    return tool_chat(call_id, "declare_support", {"artifact_id": ARTIFACT, **arguments})


COMPLETE = [
    {"atom": "/East", "support": ["q1", "q2"]},
    {"atom": "/West", "support": ["q1", "q2"]},
]


def test_a_run_that_declares_support_for_everything_it_wrote_passes_the_check(tmp_path):
    bodies = [
        write_call(),
        declare_call("c2"),
        declare_call("c3", entries=COMPLETE),
        final_chat(),
    ]
    result, services = run_scripted(tmp_path, bodies)
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    workspace = services.run_root / "workspaces" / "t1"
    report = verify_requirements(services.run_root, workspace, "t1", predicates=PREDICATES)
    assert report.problems == [] and report.ok
    assert report.coverage == {"q1": 2, "q2": 2}


def test_the_catalog_is_frozen_before_the_first_write_and_recorded_in_the_ledger(tmp_path):
    result, services = run_scripted(tmp_path, [write_call(), final_chat()])
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    workspace = services.run_root / "workspaces" / "t1"
    frozen = load_frozen_catalog(workspace, "t1")
    assert frozen.digest == CATALOG.digest
    (event,) = [
        e for e in services.telemetry.iter_events("t1") if e.event_type == "requirements.frozen"
    ]
    assert event.payload["digest"] == frozen.digest and event.payload["requirements"] == 2
    assert event.payload["questions"] == 1 and event.payload["frozen_at"] == frozen.frozen_at


def test_a_run_that_wrote_but_declared_nothing_fails_the_check(tmp_path):
    result, services = run_scripted(tmp_path, [write_call(), final_chat()])
    workspace = services.run_root / "workspaces" / "t1"
    report = verify_requirements(services.run_root, workspace, "t1", predicates=PREDICATES)
    kinds = {item.kind.value for item in report.problems}
    assert "no-declaration" in kinds and not report.ok


def test_a_declaration_that_leaves_an_atom_out_is_reported_by_the_tool_and_the_check(tmp_path):
    partial = [{"atom": "/East", "support": ["q1", "q2"]}]
    bodies = [write_call(), declare_call("c2", entries=partial), final_chat()]
    result, services = run_scripted(tmp_path, bodies)
    workspace = services.run_root / "workspaces" / "t1"
    report = verify_requirements(services.run_root, workspace, "t1", predicates=PREDICATES)
    undeclared = [item for item in report.problems if item.kind.value == "undeclared-atom"]
    assert [item.atom_id for item in undeclared] == ["/West"]


def test_a_second_run_cannot_replace_the_frozen_catalog_with_a_different_one(tmp_path):
    run_scripted(tmp_path, [write_call(), final_chat()])
    other = CATALOG.model_copy(update={"catalog_id": "changed"}).model_dump(mode="json")
    with pytest.raises(TaskOptionError, match="was already frozen with catalog digest"):
        run_scripted(tmp_path, [write_call(), final_chat()], requirements=other)


def test_requirements_need_the_declare_tool_and_its_capability():
    with pytest.raises(ValidationError) as excinfo:
        options(builtin_tools=["write_draft"], permissions={"capabilities": ["draft.write"]})
    message = str(excinfo.value)
    assert 'builtin_tools must list "declare_support"' in message
    assert 'permissions.capabilities must grant "requirements.declare"' in message


def test_requirements_need_permissions_at_all():
    with pytest.raises(ValidationError, match="requirements require permissions"):
        TaskRunOptions.model_validate(
            {"model_endpoint": ENDPOINT, "requirements": CATALOG.model_dump(mode="json")}
        )


def test_a_catalog_in_the_options_is_validated():
    bad = CATALOG.model_dump(mode="json")
    bad["requirements"] = []
    with pytest.raises(ValidationError, match="requirements"):
        options(requirements=bad)


def test_the_options_round_trip_through_json_with_the_catalog():
    text = options().model_dump_json()
    assert json.loads(text)["requirements"]["catalog_id"] == "sales"
    assert TaskRunOptions.model_validate_json(text).requirements == CATALOG
