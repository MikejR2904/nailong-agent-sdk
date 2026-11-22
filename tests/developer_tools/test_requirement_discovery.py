from nailong_agent_sdk.developer_tools.requirement_trace import (
    MAX_DISCOVERED,
    RequirementProblemKind,
    discover_open_questions,
)
from nailong_agent_sdk.tools.requirement_support import (
    OpenQuestion,
    QuestionPolicy,
    Requirement,
    RequirementCatalog,
    SourceKind,
)
from tests.developer_tools.test_requirement_trace import (
    CATALOG,
    FACTS,
    check,
    declare,
    freeze,
    good,
    support,
    write,
)


def kinds(report):
    return [item.kind for item in report.problems]


def test_an_atom_declared_to_serve_nothing_is_offered_as_an_open_question(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    chart = write(tmp_path, "chart.txt", "A bar chart of every region.", "w3")
    declare(tmp_path, chart, [support("p1.1", "none")], call_id="d3")
    found = discover_open_questions(check(tmp_path))
    assert [item.id for item in found] == ["d1"]
    assert found[0].kind == "question" and found[0].source is SourceKind.DISCOVERED
    assert '"A bar chart of every region."' in found[0].text and "chart.txt p1.1" in found[0].text
    assert "nothing in the request asks for it" in found[0].text


def test_an_atom_that_was_never_declared_is_offered_too(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", '{"East": 120, "West": 80, "North": 5}', "w1")
    declare(tmp_path, facts, [support("/East", "q1"), support("/West", "q1", "q2")])
    found = discover_open_questions(check(tmp_path, paths=["facts.json"]))
    assert (
        len(found) == 1 and "/North" in found[0].text and found[0].gap_class == "undeclared-choice"
    )


def test_a_run_where_everything_is_accounted_for_offers_nothing(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    assert discover_open_questions(check(tmp_path)) == []


def test_the_same_text_is_offered_once(tmp_path):
    freeze(tmp_path)
    notes = write(tmp_path, "notes.md", "Same line.\n\nSame line.", "w3")
    declare(tmp_path, notes, [support("p1.1", "none"), support("p2.1", "none")], call_id="d3")
    assert len(discover_open_questions(check(tmp_path, paths=["notes.md"]))) == 1


def test_discovery_is_capped(tmp_path):
    freeze(tmp_path)
    many = write(tmp_path, "many.csv", "h\n" + "\n".join(f"item{n}" for n in range(80)), "w3")
    entries = [support(f"{n}:h", "none") for n in range(1, 81)]
    declare(tmp_path, many, entries, call_id="d3")
    assert len(discover_open_questions(check(tmp_path, paths=["many.csv"]))) == MAX_DISCOVERED


def proposed_catalog(approver=None):
    return RequirementCatalog(
        catalog_id="sales",
        request_sha256="a" * 64,
        requirements=[
            Requirement(
                id="q1",
                text="East and West only",
                source=SourceKind.DECOMPOSITION,
                check_id="only-ew",
                approved_by=approver,
            ),
            *CATALOG.requirements[1:],
        ],
        questions=[
            OpenQuestion(
                id="u1",
                text="who wins a tie",
                policy=QuestionPolicy.MUST_ASK,
                source=SourceKind.RISK_LIST,
                approved_by=approver,
            )
        ],
    )


def test_a_model_proposed_item_nobody_approved_is_a_violation(tmp_path):
    freeze(tmp_path, catalog=proposed_catalog())
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    declare(tmp_path, facts, [support("/East", "q1", "q2"), support("/West", "q1", "q2")])
    report = check(tmp_path, paths=["facts.json"])
    unapproved = [i for i in report.problems if i.kind is RequirementProblemKind.UNAPPROVED_ITEM]
    assert sorted(i.requirement_id for i in unapproved) == ["q1", "u1"]
    assert "came from decomposition and no person approved it" in unapproved[0].detail


def test_an_approved_model_proposed_item_is_not_a_violation(tmp_path):
    freeze(tmp_path, catalog=proposed_catalog(approver="lead"))
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    declare(tmp_path, facts, [support("/East", "q1", "q2"), support("/West", "q1", "q2")])
    report = check(tmp_path, paths=["facts.json"])
    assert RequirementProblemKind.UNAPPROVED_ITEM not in kinds(report)


def test_an_item_the_owner_wrote_needs_no_approver(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    assert RequirementProblemKind.UNAPPROVED_ITEM not in kinds(check(tmp_path))
