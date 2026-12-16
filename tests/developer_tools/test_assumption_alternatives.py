import json

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools.decision_trace import DecisionProblemKind, verify_decisions
from nailong_agent_sdk.developer_tools.requirement_trace import (
    ApprovedAssumption,
    RequirementProblemKind,
    scope_digest,
    verify_requirements,
)
from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.tools.requirement_support import assumption_digest
from tests.agent import test_task_decisions as decisions
from tests.agent.test_task_requirements import CATALOG, PREDICATES
from tests.developer_tools.test_assumption_audit import (
    ARTIFACT,
    ENTRIES,
    LINK_ASSUMPTION,
    run_with,
)
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat

SUPPORT = [*ENTRIES[:2], {"atom": "/link", "support": ["a1"]}]
OPTION_FIELDS = {"alternatives", "consequence"}
BARE = {k: v for k, v in LINK_ASSUMPTION.items() if k not in OPTION_FIELDS}


def kinds(report):
    return [item.kind for item in report.problems]


def check(services, **fields):
    workspace = services.run_root / "workspaces" / "t1"
    return verify_requirements(
        services.run_root, workspace, "t1", predicates=PREDICATES, with_reasoning=False, **fields
    )


def test_the_digest_covers_the_alternatives_only_when_there_are_some():
    assert assumption_digest("a tie goes east", []) == sha256_hex("a tie goes east")
    with_options = assumption_digest("a tie goes east", ["west"])
    assert with_options != sha256_hex("a tie goes east")
    assert with_options != assumption_digest("a tie goes east", ["west", "split"])
    assert with_options == assumption_digest("a tie goes east", ["west"])


def test_an_assumption_with_no_alternative_fails_only_when_alternatives_are_required(tmp_path):
    _result, services = run_with(tmp_path, SUPPORT, [BARE])
    assert RequirementProblemKind.NO_ALTERNATIVES not in kinds(check(services))
    strict = check(services, require_alternatives=True)
    (found,) = [
        item for item in strict.problems if item.kind is RequirementProblemKind.NO_ALTERNATIVES
    ]
    assert found.assumption_id == "a1" and "names no alternative" in found.detail


def test_an_assumption_that_names_its_alternatives_passes_the_requirement(tmp_path):
    _result, services = run_with(tmp_path, SUPPORT, [LINK_ASSUMPTION])
    assert RequirementProblemKind.NO_ALTERNATIVES not in kinds(
        check(services, require_alternatives=True)
    )


def test_an_approval_of_the_bare_text_goes_stale_once_the_options_are_shown(tmp_path):
    _result, services = run_with(tmp_path, SUPPORT, [LINK_ASSUMPTION])
    scope = scope_digest([(ARTIFACT, "/link")])
    bare = ApprovedAssumption(
        text_sha256=sha256_hex(LINK_ASSUMPTION["text"]), scope_sha256=scope, approved_by="lead"
    )
    full = ApprovedAssumption(
        text_sha256=assumption_digest(LINK_ASSUMPTION["text"], LINK_ASSUMPTION["alternatives"]),
        scope_sha256=scope,
        approved_by="lead",
    )
    stale = check(services, approvals={"a1": bare})
    assert RequirementProblemKind.APPROVAL_STALE in kinds(stale)
    held = check(services, approvals={"a1": full})
    assert RequirementProblemKind.APPROVAL_STALE not in kinds(held)
    assert RequirementProblemKind.UNAPPROVED_ASSUMPTION not in kinds(held)


def decision_run(tmp_path, assumption):
    declare = decisions.tool_chat(
        "d1",
        "declare_decision",
        {
            "id": "w1",
            "goal": "save the draft",
            "conclusion": {"subject": "draft", "value": "ready"},
            "action": {"tool": "write_draft", "arguments": {"path": "out.txt"}},
            "serves": ["q1"],
            "assumes": [assumption],
        },
    )
    options = decisions.options(
        requirements=CATALOG.model_dump(mode="json"),
        builtin_tools=["declare_decision", "declare_support"],
        permissions={
            "capabilities": ["draft.write", "decisions.declare", "requirements.declare"],
            "approved_capabilities": ["draft.write"],
        },
    )
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(
        services, transport=ScriptedChatTransport([declare, decisions.WRITE, final_chat()])
    )
    result = arun(runner.run(decisions.AGENT, task(), options))
    assert result.status.value == "completed", result.reason
    return services


def test_a_declared_decision_is_held_to_the_same_rule(tmp_path):
    bare = {"id": "a1", "resolves": "u1", "text": "Tie goes east."}
    services = decision_run(tmp_path / "bare", bare)
    workspace = services.run_root / "workspaces" / "t1"
    loose = verify_decisions(services.run_root, "t1", workspace=workspace, with_reasoning=False)
    assert DecisionProblemKind.NO_ALTERNATIVES not in [item.kind for item in loose.problems]
    strict = verify_decisions(
        services.run_root,
        "t1",
        workspace=workspace,
        with_reasoning=False,
        require_alternatives=True,
    )
    assert DecisionProblemKind.NO_ALTERNATIVES in [item.kind for item in strict.problems]
    full = {**bare, "alternatives": ["west"], "consequence": "The larger region changes."}
    again = decision_run(tmp_path / "full", full)
    ok = verify_decisions(
        again.run_root,
        "t1",
        workspace=again.run_root / "workspaces" / "t1",
        with_reasoning=False,
        require_alternatives=True,
    )
    assert DecisionProblemKind.NO_ALTERNATIVES not in [item.kind for item in ok.problems]
    assert json.dumps(full)
