import json

import pytest

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools import (
    ModelExtractor,
    RuleExtractor,
    audit_run,
    estimate_families,
    run_panel,
)
from nailong_agent_sdk.developer_tools.assumption_audit import PanelCandidate, audit_assumptions
from nailong_agent_sdk.tools.requirement_support import RequirementCatalog
from tests.agent.test_task_requirements import AGENT, CATALOG, options
from tests.developer_tools.test_assumption_audit import (
    ARTIFACT,
    CONTENT,
    LINK,
    REQUEST,
    atoms,
)
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat
from tests.support.developer_tool_runs import cli

SAME = json.dumps([{"atom": "facts.json#/link", "statement": "The East shop link was chosen."}])


def panel(**families):
    extractors = [
        ModelExtractor(name, lambda _p: SAME, family=family) for name, family in families.items()
    ]
    return run_panel(extractors, REQUEST, atoms(), [])


def test_extractors_of_one_family_count_once_toward_a_consensus():
    (group,) = panel(a="same-model", b="same-model")
    assert sorted(group.found_by) == ["a", "b"] and group.independent == 1
    (apart,) = panel(a="one", b="two")
    assert apart.independent == 2


def test_a_mapping_overrides_the_family_an_extractor_declares():
    extractors = [ModelExtractor(n, lambda _p: SAME, family=n) for n in ("a", "b")]
    (group,) = run_panel(extractors, REQUEST, atoms(), [], {"b": "a"})
    assert group.independent == 1


def test_the_audit_asks_for_independent_families_and_reports_them():
    (together,) = panel(a="m", b="m")
    (apart,) = panel(a="m", b="n")
    shared = audit_assumptions([], [together], extractors=["a", "b"], families={"a": "m", "b": "m"})
    assert shared.consensus_groups == 0 and shared.families == {"a": "m", "b": "m"}
    assert shared.undeclared[0].independent == 1 and not shared.undeclared[0].consensus
    separate = audit_assumptions([], [apart], extractors=["a", "b"])
    assert separate.consensus_groups == 1 and separate.undeclared[0].independent == 2


def group(*names):
    return PanelCandidate(statement="s", found_by=list(names))


def test_extractors_that_raise_the_same_false_alarms_are_one_family():
    shared = [[group("a", "b") for _ in range(6)]]
    assert estimate_families(shared) == {"a": "a", "b": "a"}
    mixed = [[group("a", "b")] * 3 + [group("a")] * 4 + [group("b")] * 4 + [group("c")] * 5]
    assert estimate_families(mixed) == {"a": "a", "b": "b", "c": "c"}


def test_a_pair_with_too_little_evidence_stays_apart_and_bad_limits_are_refused():
    assert estimate_families([[group("a", "b")] * 2]) == {"a": "a", "b": "b"}
    with pytest.raises(ValueError, match="agreement must be in"):
        estimate_families([], agreement=0)
    chained = [[group("a", "b")] * 5 + [group("b", "c")] * 5]
    assert estimate_families(chained, agreement=0.4)["c"] == "a"


def catalog_run(tmp_path, stated, other):
    text = f"Link the East shop at {LINK}"
    catalog = {
        "catalog_id": "sales",
        "request_sha256": "a" * 64,
        "requirements": [
            {
                "id": "q1",
                "text": text if stated else "East and West only",
                "source": "acceptance-criteria",
                "check_id": "ew",
            },
            {
                "id": "q2",
                "text": text if other else "two totals",
                "source": "brainstorm",
                "check_id": "two",
            },
        ],
        "questions": [item.model_dump(mode="json") for item in CATALOG.questions],
    }
    RequirementCatalog.model_validate(catalog)
    turns = [
        tool_chat("c1", "write_draft", {"path": "facts.json", "content": CONTENT}),
        tool_chat("c2", "declare_support", {"artifact_id": ARTIFACT, "goal": "report totals"}),
        final_chat(),
    ]
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(turns))
    arun(runner.run(AGENT, task("t1"), options(requirements=catalog)))
    return services, services.run_root / "workspaces" / "t1"


def test_a_stated_requirement_makes_its_values_given_and_a_proposed_one_does_not(tmp_path):
    def run(services, workspace, **fields):
        return audit_run(
            services.run_root,
            workspace,
            "t1",
            [RuleExtractor()],
            request_text=REQUEST,
            consensus=1,
            **fields,
        )

    stated, workspace = catalog_run(tmp_path / "a", stated=True, other=False)
    assert run(stated, workspace, with_journal=False).undeclared == []
    off = run(stated, workspace, with_journal=False, with_catalog=False)
    assert [item.literal for item in off.undeclared] == [LINK]
    proposed, workspace = catalog_run(tmp_path / "b", stated=False, other=True)
    assert [item.literal for item in run(proposed, workspace, with_journal=False).undeclared] == [
        LINK
    ]


def test_the_command_line_estimates_families(tmp_path):
    panels = [[group("a", "b").model_dump() for _ in range(6)]]
    (tmp_path / "panels.json").write_text(json.dumps(panels), encoding="utf-8")
    done = cli("estimate-extractor-families", tmp_path / "panels.json")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"a": "a", "b": "a"}
