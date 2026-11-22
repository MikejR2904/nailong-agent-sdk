from nailong_agent_sdk.tools.registry import (
    HarnessExecutionContext,
    HarnessToolExecutor,
    HarnessToolRegistry,
)
from nailong_agent_sdk.tools.requirement_support import (
    OpenQuestion,
    QuestionPolicy,
    Requirement,
    RequirementCatalog,
    SourceKind,
)
from tests.support.tools import build, call, run

CATALOG = RequirementCatalog(
    catalog_id="sales",
    request_sha256="a" * 64,
    requirements=[
        Requirement(id="q1", text="East and West only", source=SourceKind.ACCEPTANCE_CRITERIA),
        Requirement(id="q2", text="two regional totals", source=SourceKind.ACCEPTANCE_CRITERIA),
    ],
    questions=[
        OpenQuestion(
            id="u1",
            text="who wins a tie",
            policy=QuestionPolicy.MUST_ASK,
            source=SourceKind.RISK_LIST,
        )
    ],
)
FACTS = '{"East": 120, "West": 80}'


def world(tmp_path, catalog=CATALOG):
    executor, context = build(tmp_path, declared=("facts.json",), approve=("draft.write",))
    context = HarnessExecutionContext(**{**context.__dict__, "requirements": catalog})
    return HarnessToolExecutor(HarnessToolRegistry(), context), context


def written(executor, text=FACTS, path="facts.json"):
    result = run(call(executor, "write_draft", path=path, content=text))
    assert result.status == "succeeded", result.error
    return result.output["artifact_id"]


def test_giving_only_the_artifact_lists_its_atoms_the_requirements_and_the_questions(tmp_path):
    executor, _context = world(tmp_path)
    artifact_id = written(executor)
    result = run(call(executor, "declare_support", artifact_id=artifact_id))
    assert result.status == "succeeded", result.error
    output = result.output
    assert output["path"] == "facts.json"
    assert [item["atom"] for item in output["atoms"]] == ["/East", "/West"]
    assert [item["id"] for item in output["requirements"]] == ["q1", "q2"]
    assert output["questions"] == [{"id": "u1", "text": "who wins a tie", "policy": "must-ask"}]


def test_a_complete_declaration_is_acknowledged(tmp_path):
    executor, _context = world(tmp_path)
    artifact_id = written(executor)
    entries = [
        {"atom": "/East", "support": ["q1", "q2"]},
        {"atom": "/West", "support": ["q1", "q2"]},
    ]
    result = run(call(executor, "declare_support", artifact_id=artifact_id, entries=entries))
    assert result.status == "succeeded", result.error
    assert result.output["status"] == "complete" and result.output["missing"] == []
    assert result.output["atoms"] == 2 and result.output["declared"] == 2


def test_an_incomplete_declaration_names_the_atoms_still_missing(tmp_path):
    executor, _context = world(tmp_path)
    artifact_id = written(executor)
    entries = [{"atom": "/East", "support": ["q1"]}]
    result = run(call(executor, "declare_support", artifact_id=artifact_id, entries=entries))
    assert result.output["status"] == "incomplete"
    assert result.output["missing"] == ["/West"] and result.output["missing_count"] == 1


def test_assumptions_declared_with_the_entries_may_be_cited_by_them(tmp_path):
    executor, _context = world(tmp_path)
    artifact_id = written(executor)
    result = run(
        call(
            executor,
            "declare_support",
            artifact_id=artifact_id,
            entries=[
                {"atom": "/East", "support": ["q1"]},
                {"atom": "/West", "support": ["a1"]},
            ],
            assumptions=[{"id": "a1", "resolves": "u1", "text": "ties go to East"}],
        )
    )
    assert result.status == "succeeded", result.error


def test_support_that_is_not_in_the_catalog_is_rejected_with_the_valid_ids(tmp_path):
    executor, _context = world(tmp_path)
    artifact_id = written(executor)
    entries = [{"atom": "/East", "support": ["q9"]}]
    result = run(call(executor, "declare_support", artifact_id=artifact_id, entries=entries))
    assert result.status == "failed"
    assert "lists support ['q9']" in result.error and "['q1', 'q2']" in result.error


def test_an_unknown_atom_is_rejected_with_the_real_atom_ids(tmp_path):
    executor, _context = world(tmp_path)
    artifact_id = written(executor)
    entries = [{"atom": "/North", "support": ["q1"]}]
    result = run(call(executor, "declare_support", artifact_id=artifact_id, entries=entries))
    assert result.status == "failed" and "/East" in result.error


def test_an_unknown_artifact_id_is_named(tmp_path):
    executor, _context = world(tmp_path)
    result = run(call(executor, "declare_support", artifact_id="f" * 64))
    assert result.status == "failed"
    assert f'No artifact with id "{"f" * 64}" has been written in this run.' in result.error


def test_without_a_frozen_catalog_the_tool_says_so(tmp_path):
    executor, _context = world(tmp_path, catalog=None)
    artifact_id = written(executor)
    result = run(call(executor, "declare_support", artifact_id=artifact_id))
    assert result.status == "failed"
    assert "No requirement catalog was frozen for this run" in result.error


def test_an_artifact_that_cannot_be_cut_into_atoms_is_refused(tmp_path):
    executor, _context = world(tmp_path)
    artifact_id = written(executor, text='{"East": ', path="facts.json")
    result = run(call(executor, "declare_support", artifact_id=artifact_id))
    assert result.status == "failed" and "cannot be cut into atoms" in result.error


def test_a_node_cannot_declare_support_for_an_artifact_another_node_wrote(tmp_path):
    executor, context = world(tmp_path)
    artifact_id = written(executor)
    other = HarnessExecutionContext(**{**context.__dict__, "node_id": "node-2"})
    stranger = HarnessToolExecutor(HarnessToolRegistry(), other)
    result = run(call(stranger, "declare_support", artifact_id=artifact_id))
    assert result.status == "failed"
    assert 'Artifact "facts.json" was written by another run or node' in result.error


def test_the_acknowledgement_says_whether_a_goal_was_declared(tmp_path):
    executor, _context = world(tmp_path)
    artifact_id = written(executor)
    entries = [{"atom": "/East", "support": ["q1"]}]
    without = run(call(executor, "declare_support", artifact_id=artifact_id, entries=entries))
    with_goal = run(
        call(
            executor,
            "declare_support",
            artifact_id=artifact_id,
            entries=entries,
            goal="report the totals",
        )
    )
    assert without.output["goal_declared"] is False and with_goal.output["goal_declared"] is True


def test_a_goal_alone_is_a_declaration_and_not_a_request_to_list_the_atoms(tmp_path):
    executor, _context = world(tmp_path)
    artifact_id = written(executor)
    result = run(
        call(executor, "declare_support", artifact_id=artifact_id, goal="report the totals")
    )
    assert result.status == "succeeded" and result.output["goal_declared"] is True
    assert result.output["status"] == "incomplete" and result.output["missing_count"] == 2
