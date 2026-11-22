import pytest

from nailong_agent_sdk.developer_tools.decision_trace import (
    DecisionProblemKind as Kind,
)
from nailong_agent_sdk.developer_tools.decision_trace import decision_scope_digest
from nailong_agent_sdk.developer_tools.requirement_trace import ApprovedAssumption
from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.tools.decision_declaration import DecisionDeclaration
from nailong_agent_sdk.tools.requirement_support import (
    OpenQuestion,
    QuestionPolicy,
    Requirement,
    RequirementCatalog,
    SourceKind,
    freeze_catalog,
)
from tests.developer_tools.test_decision_trace import PASS, UNKNOWN, Run, kinds

CATALOG = RequirementCatalog(
    catalog_id="timing",
    request_sha256="a" * 64,
    requirements=[Requirement(id="q1", text="meet 100 MHz", source=SourceKind.ACCEPTANCE_CRITERIA)],
    questions=[
        OpenQuestion(
            id="u1",
            text="may the clock period change",
            policy=QuestionPolicy.MUST_ASK,
            source=SourceKind.RISK_LIST,
            approved_by="lead",
        ),
        OpenQuestion(
            id="u2",
            text="counter width",
            policy=QuestionPolicy.MAY_ASSUME,
            source=SourceKind.RISK_LIST,
            approved_by="lead",
        ),
    ],
)
RELAX = {"id": "a1", "resolves": "u1", "text": "the period may be 12 ns"}
WIDTH = {"id": "a2", "resolves": "u2", "text": "16 bits hold 0 to 999"}


@pytest.fixture
def run(tmp_path):
    freeze_catalog(tmp_path, "r1", CATALOG)
    return Run(tmp_path)


def declared(run, **fields):
    seen = run.observe()
    run.declare(basis=[seen], **fields)
    run.write()


def check(run, **options):
    return run.check(workspace=run.root, **options)


def test_a_decision_serving_a_catalog_requirement_with_a_may_assume_choice_passes(run):
    declared(run, serves=["q1"], assumes=[WIDTH])
    report = check(run)
    assert report.verdict is PASS, report.problems


def test_a_requirement_or_question_the_catalog_lacks_fails(run):
    declared(run, serves=["q9"], assumes=[{**WIDTH, "resolves": "u9"}])
    assert set(kinds(check(run))) == {Kind.UNKNOWN_REQUIREMENT, Kind.UNKNOWN_QUESTION}


def test_a_must_ask_assumption_needs_an_approval_bound_to_its_text_and_decision(run):
    declared(run, serves=["q1"], assumes=[RELAX])
    assert kinds(check(run)) == [Kind.UNAPPROVED_ASSUMPTION]
    good = ApprovedAssumption(
        text_sha256=sha256_hex(RELAX["text"]),
        scope_sha256=decision_scope_digest("d1"),
        approved_by="lead",
    )
    assert check(run, approvals={"a1": good}).verdict is PASS
    other = good.model_copy(update={"scope_sha256": decision_scope_digest("d2")})
    assert kinds(check(run, approvals={"a1": other})) == [Kind.APPROVAL_STALE]


def test_without_a_workspace_the_links_are_undetermined(run):
    declared(run, serves=["q1"])
    report = run.check()
    assert report.verdict is UNKNOWN and kinds(report) == [Kind.NO_CATALOG]


def test_a_declaration_cannot_list_a_requirement_or_assumption_twice():
    base = {
        "id": "d1",
        "goal": "g",
        "conclusion": {"subject": "s", "value": "v"},
        "action": {"tool": "write_draft"},
    }
    with pytest.raises(ValueError, match="lists requirements twice"):
        DecisionDeclaration.model_validate({**base, "serves": ["q1", "q1"]})
    with pytest.raises(ValueError, match="declares assumptions twice"):
        DecisionDeclaration.model_validate({**base, "assumes": [WIDTH, WIDTH]})
