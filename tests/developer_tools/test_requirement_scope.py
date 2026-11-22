import pytest

from nailong_agent_sdk.developer_tools.requirement_trace import (
    RequirementProblemKind as ProblemKind,
)
from nailong_agent_sdk.developer_tools.requirement_trace import verify_requirements
from nailong_agent_sdk.foundations.hashing import canonical_hash
from nailong_agent_sdk.tools.requirement_support import (
    Requirement,
    RequirementCatalog,
    SourceKind,
)
from tests.developer_tools.test_requirement_trace import (
    FAIL,
    PASS,
    UNKNOWN,
    declare,
    freeze,
    kinds,
    support,
    write,
)

FACTS = '{"East": 120, "West": 80, "Other": 5000}'
PREDICATES = {
    "bounded": lambda atom, text: int(atom) <= 1000,
    "totals": lambda atom, text: True,
}


def catalog(applies_to=(), check_id="bounded"):
    return RequirementCatalog(
        catalog_id="sales",
        request_sha256="a" * 64,
        requirements=[
            Requirement(
                id="q1",
                text="every total is at most 1000",
                source=SourceKind.ACCEPTANCE_CRITERIA,
                check_id=check_id,
                applies_to=list(applies_to),
            ),
            Requirement(
                id="q2",
                text="facts.json holds the totals",
                source=SourceKind.ACCEPTANCE_CRITERIA,
                check_id="totals",
            ),
        ],
    )


def run(root, applies_to=(), predicates=PREDICATES, check_id="bounded"):
    freeze(root, catalog(applies_to, check_id))
    facts = write(root, "facts.json", FACTS, "w1")
    declare(
        root,
        facts,
        [support("/East", "q1", "q2"), support("/West", "q1", "q2"), support("/Other", "q2")],
    )
    return verify_requirements(root, root, "r1", predicates=predicates)


def test_without_a_scope_an_atom_kept_away_from_a_requirement_escapes_its_check(tmp_path):
    assert run(tmp_path).verdict is PASS


def test_a_scoped_requirement_checks_every_atom_whatever_it_was_declared_to_serve(tmp_path):
    report = run(tmp_path, applies_to=["*.json"])
    failed = [item for item in report.problems if item.kind is ProblemKind.PREDICATE_FAILED]
    assert report.verdict is FAIL and [item.atom_id for item in failed] == ["/Other"]
    assert failed[0].requirement_id == "q1" and failed[0].writer.tool_call_id == "w1"
    assert "whether or not it was declared to serve it" in failed[0].detail


def test_a_scope_that_matches_no_written_path_checks_nothing(tmp_path):
    assert run(tmp_path, applies_to=["reports/*.md"]).verdict is PASS


def test_a_scoped_requirement_whose_check_is_not_registered_is_untestable(tmp_path):
    report = run(tmp_path, applies_to=["*.json"], predicates={"totals": PREDICATES["totals"]})
    assert report.verdict is UNKNOWN
    unscoped = [item for item in report.problems if item.path == "facts.json"]
    assert ProblemKind.NO_PREDICATE in kinds(report) and unscoped


def test_a_scope_needs_a_check():
    with pytest.raises(ValueError, match="names no check_id"):
        Requirement(id="q1", text="t", source=SourceKind.ACCEPTANCE_CRITERIA, applies_to=["*.json"])


def test_a_catalog_without_scopes_keeps_the_digest_it_had_before_scopes_existed():
    plain = catalog()
    dumped = plain.model_dump(mode="json")
    for item in dumped["requirements"]:
        item.pop("applies_to")
        item.pop("gate_id")
    assert plain.digest == canonical_hash(dumped)
    assert catalog(["*.json"]).digest != plain.digest
