import json

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools import (
    ModelExtractor,
    RuleExtractor,
    audit_assumptions,
    audit_run,
    declared_assumptions,
    proposals_from_audit,
    rework_plan,
    run_panel,
)
from nailong_agent_sdk.developer_tools.assumption_audit import DeclaredAssumption
from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.tools.requirement_support import Atom, SourceKind
from tests.agent.test_task_requirements import AGENT, options
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat
from tests.support.developer_tool_runs import cli

LINK = "https://shop.example/east"
CONTENT = json.dumps({"East": 120, "West": 80, "link": LINK})
ARTIFACT = f"sha256:{sha256_hex(CONTENT)}"
REQUEST = "Total the sales for the East and West regions in facts.json."
ENTRIES = [
    {"atom": "/East", "support": ["q1", "q2"]},
    {"atom": "/West", "support": ["q1", "q2"]},
    {"atom": "/link", "support": ["q1"]},
]
LINK_ASSUMPTION = {
    "id": "a1",
    "resolves": "u1",
    "text": "The record links to the East shop page.",
    "alternatives": ["the West shop page", "no link"],
    "consequence": "A reader is sent to a different page.",
}


def run_with(tmp_path, entries, assumptions=None):
    write = tool_chat("c1", "write_draft", {"path": "facts.json", "content": CONTENT})
    first = tool_chat("c2", "declare_support", {"artifact_id": ARTIFACT, "goal": "report totals"})
    declaration = {"artifact_id": ARTIFACT, "goal": "report totals", "entries": entries}
    if assumptions is not None:
        declaration["assumptions"] = assumptions
    second = tool_chat("c3", "declare_support", declaration)
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(
        services, transport=ScriptedChatTransport([write, first, second, final_chat()])
    )
    result = arun(runner.run(AGENT, task("t1"), options()))
    return result, services


def test_declared_assumptions_are_read_back_with_their_alternatives_and_atoms(tmp_path):
    entries = [*ENTRIES[:2], {"atom": "/link", "support": ["a1"]}]
    _result, services = run_with(tmp_path, entries, [LINK_ASSUMPTION])
    (found,) = declared_assumptions(services.run_root, "t1")
    assert found.id == "a1" and found.source == "support"
    assert found.alternatives == ["the West shop page", "no link"]
    assert found.consequence == "A reader is sent to a different page."
    assert found.atoms == ["/link"] and found.artifact_id == ARTIFACT
    assert declared_assumptions(services.run_root / "nowhere") == []


def atoms():
    return {
        "facts.json": [
            Atom(atom_id="/East", text="120"),
            Atom(atom_id="/link", text=f'"link": "{LINK}" on 2026-11-24'),
        ]
    }


def test_the_rule_extractor_finds_values_that_appear_in_nothing_the_agent_was_given():
    found = RuleExtractor().extract(REQUEST, atoms(), [])
    literals = {item.literal for item in found}
    assert LINK in literals and "2026-11-24" in literals
    assert all(item.kind == "literal" and item.atom.startswith("facts.json#") for item in found)
    seen = RuleExtractor().extract(REQUEST, atoms(), [f"{LINK.upper()} 2026-11-24 link"])
    assert seen == []


def test_numbers_are_only_candidates_when_asked_for_and_commas_do_not_hide_them():
    items = {"f.txt": [Atom(atom_id="s1", text="The total is 1,837,603.")]}
    assert RuleExtractor().extract(REQUEST, items, []) == []
    found = RuleExtractor(include_numbers=True).extract(REQUEST, items, [])
    assert [item.literal for item in found] == ["1,837,603"]
    assert RuleExtractor(include_numbers=True).extract(REQUEST, items, ["sum 1837603"]) == []


ANSWER = json.dumps(
    [
        {
            "atom": "facts.json#/link",
            "statement": "It links to the East shop.",
            "alternatives": ["West"],
        },
        {"statement": "Totals are in whole units."},
    ]
)


def test_a_model_extractor_asks_with_the_request_and_atoms_and_parses_the_answer_strictly():
    seen = []

    def ask(prompt):
        seen.append(prompt)
        return "```json\n" + ANSWER + "\n```"

    extractor = ModelExtractor("judge-a", ask)
    found = extractor.extract(REQUEST, atoms(), [])
    assert "REQUEST:" in seen[0] and REQUEST in seen[0] and "facts.json#/East: 120" in seen[0]
    assert [item.statement for item in found] == [
        "It links to the East shop.",
        "Totals are in whole units.",
    ]
    assert found[0].alternatives == ["West"] and found[1].atom is None
    assert all(item.extractor == "judge-a" and item.kind == "model" for item in found)


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ("not json", "is not JSON"),
        ('{"a": 1}', "answered dict, not a list"),
        ('[{"atom": "x"}]', 'has no "statement" text'),
        ('[{"statement": "s", "alternatives": "w"}]', "that are not a list of text"),
    ],
)
def test_a_model_extractor_that_answers_badly_is_refused_with_its_name(answer, message):
    with pytest.raises(ValueError, match=message) as caught:
        ModelExtractor("judge-b", lambda prompt: answer).extract(REQUEST, atoms(), [])
    assert "judge-b" in str(caught.value)


def test_extractors_that_say_the_same_thing_are_grouped_and_counted():
    first = ModelExtractor("a", lambda p: ANSWER)
    second = ModelExtractor(
        "b",
        lambda p: json.dumps(
            [{"atom": "facts.json#/link", "statement": "The East shop link was chosen."}]
        ),
    )
    groups = run_panel([RuleExtractor(), first, second], REQUEST, atoms(), [])
    link = next(item for item in groups if "facts.json#/link" in item.atoms)
    assert sorted(link.found_by) == ["a", "b", "rules"] and link.literal == LINK
    other = next(item for item in groups if item.atoms == [])
    assert other.found_by == ["a"]


def group(statement, found_by, atoms_=(), literal=None):
    from nailong_agent_sdk.developer_tools.assumption_audit import PanelCandidate

    return PanelCandidate(
        statement=statement, found_by=list(found_by), atoms=list(atoms_), literal=literal
    )


def declared(text, identifier="a1", alternatives=()):
    return DeclaredAssumption(
        id=identifier, resolves="u1", text=text, alternatives=list(alternatives), source="support"
    )


def test_the_audit_says_which_consensus_choices_the_agent_declared_and_which_it_did_not():
    groups = [
        group("The output links to the East shop page.", ["a", "b"], ["facts.json#/link"]),
        group("Dates use the ISO format.", ["a", "b"]),
        group("A trailing newline was added.", ["a"]),
    ]
    audit = audit_assumptions(
        [declared("The record links to the East shop page.")],
        groups,
        extractors=["a", "b"],
        support={"facts.json#/link": ["q1"]},
        requirement_ids={"q1", "q2"},
    )
    assert audit.groups == 3 and audit.consensus_groups == 2 and audit.consensus_covered == 1
    assert audit.agent_recall == 0.5 and audit.recall_low < 0.5 < audit.recall_high
    assert [item.statement for item in audit.undeclared][0] == "Dates use the ISO format."
    assert audit.undeclared[0].consensus and not audit.undeclared[1].consensus
    assert audit.declared_not_found == []
    assert "1 of 2 consensus" in audit.summary


def test_an_undeclared_choice_that_claims_a_requirement_names_which():
    groups = [group("A link to the shop was added.", ["a", "b"], ["facts.json#/link"])]
    audit = audit_assumptions(
        [declared("Totals are rounded.")],
        groups,
        extractors=["a", "b"],
        support={"facts.json#/link": ["q1", "none"]},
        requirement_ids={"q1"},
    )
    assert audit.undeclared[0].claimed_requirements == ["q1"]
    assert audit.declared_not_found == ["a1"] and audit.consensus_covered == 0


def test_a_declared_alternative_or_a_shared_literal_counts_as_covering():
    by_alternative = audit_assumptions(
        [declared("The tone is formal.", alternatives=["a link to the shop page"])],
        [group("A link to the shop page was added.", ["a"])],
        extractors=["a"],
        consensus=1,
    )
    assert by_alternative.agent_recall == 1.0
    by_literal = audit_assumptions(
        [declared(f"The record points at {LINK}.")],
        [group("An unrelated sentence.", ["a"], literal=LINK)],
        extractors=["a"],
        consensus=1,
    )
    assert by_literal.agent_recall == 1.0


def test_the_audit_refuses_nonsense_settings_and_handles_an_empty_panel():
    with pytest.raises(ValueError, match="consensus must be at least 1"):
        audit_assumptions([], [], extractors=[], consensus=0)
    empty = audit_assumptions([declared("x y z")], [], extractors=["a"])
    assert empty.agent_recall is None and "found no choice" in empty.summary


def test_a_run_is_audited_end_to_end_and_an_undeclared_link_that_claims_a_requirement_shows(
    tmp_path,
):
    result, services = run_with(tmp_path, ENTRIES)
    assert result.status.value == "completed", result.reason
    workspace = services.run_root / "workspaces" / "t1"
    audit = audit_run(
        services.run_root,
        workspace,
        "t1",
        [RuleExtractor()],
        request_text=REQUEST,
        requirement_ids={"q1", "q2"},
        consensus=1,
    )
    (item,) = audit.undeclared
    assert item.literal == LINK and item.atoms == ["facts.json#/link"]
    assert item.claimed_requirements == ["q1"] and audit.agent_recall == 0.0
    proposals = proposals_from_audit(audit)
    assert proposals[0].kind == "question" and proposals[0].source is SourceKind.DISCOVERED
    assert proposals[0].gap_class == "undeclared-choice" and LINK in proposals[0].text


def test_declaring_the_link_covers_it(tmp_path):
    entries = [*ENTRIES[:2], {"atom": "/link", "support": ["a1"]}]
    _result, services = run_with(tmp_path, entries, [LINK_ASSUMPTION])
    workspace = services.run_root / "workspaces" / "t1"
    audit = audit_run(
        services.run_root,
        workspace,
        "t1",
        [RuleExtractor()],
        request_text=REQUEST,
        requirement_ids={"q1", "q2"},
        consensus=1,
    )
    assert audit.undeclared == [] and audit.agent_recall == 1.0 and audit.declared == 1


def test_the_journal_counts_as_given_unless_told_otherwise(tmp_path):
    _result, services = run_with(tmp_path, ENTRIES)
    workspace = services.run_root / "workspaces" / "t1"
    both = audit_run(
        services.run_root, workspace, "t1", [RuleExtractor()], request_text=REQUEST, consensus=1
    )
    quiet = audit_run(
        services.run_root,
        workspace,
        "t1",
        [RuleExtractor()],
        request_text=REQUEST,
        consensus=1,
        with_journal=False,
    )
    assert len(both.undeclared) <= len(quiet.undeclared) == 1


def test_a_rejected_assumption_names_what_depends_on_it_and_where_to_cut(tmp_path):
    entries = [*ENTRIES[:2], {"atom": "/link", "support": ["a1"]}]
    _result, services = run_with(tmp_path, entries, [LINK_ASSUMPTION])
    workspace = services.run_root / "workspaces" / "t1"
    plan = rework_plan(services.run_root, workspace, "t1", "a1")
    assert plan.found and plan.atoms == ["/link"] and plan.paths == ["facts.json"]
    assert plan.cut_before_call == "c1" and "--cut-before-call c1" in plan.command
    assert "Nothing was run" in plan.note
    missing = rework_plan(services.run_root, workspace, "t1", "zz")
    assert not missing.found and 'No assumption "zz"' in missing.note


def test_the_command_line_audits_a_run_and_plans_a_rework(tmp_path):
    entries = [*ENTRIES[:2], {"atom": "/link", "support": ["q1"]}]
    _result, services = run_with(tmp_path, entries)
    workspace = services.run_root / "workspaces" / "t1"
    (tmp_path / "request.txt").write_text(REQUEST, encoding="utf-8")
    done = cli(
        "audit-assumptions",
        services.run_root,
        workspace,
        "t1",
        "--request",
        tmp_path / "request.txt",
        "--consensus",
        "1",
        "--propose",
    )
    assert done.returncode == 0, done.stderr
    body = json.loads(done.stdout)
    assert body["audit"]["undeclared"][0]["literal"] == LINK
    assert body["proposals"][0]["gap_class"] == "undeclared-choice"
    planned = cli("rework-plan", services.run_root, workspace, "t1", "nothing")
    assert planned.returncode == 0 and json.loads(planned.stdout)["found"] is False
    bad = cli(
        "audit-assumptions",
        services.run_root,
        workspace,
        "t1",
        "--request",
        tmp_path / "request.txt",
        "--ask",
        "no-colon",
    )
    assert bad.returncode != 0 and "must be MODULE:ATTRIBUTE" in bad.stderr


def test_the_new_fields_are_validated():
    with pytest.raises(ValidationError, match="must be distinct"):
        from nailong_agent_sdk.tools.requirement_support import AssumptionDeclaration

        AssumptionDeclaration(id="a", resolves="u", text="t", alternatives=["x", "x"])
    with pytest.raises(ValidationError):
        from nailong_agent_sdk.tools.decision_declaration import DecisionAssumption

        DecisionAssumption(id="a", resolves="u", text="t", alternatives=[" "])
