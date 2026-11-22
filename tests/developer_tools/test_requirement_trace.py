from datetime import UTC, datetime

import pytest

from nailong_agent_sdk.agent.verification import VerificationStatus
from nailong_agent_sdk.developer_tools.requirement_trace import (
    ApprovedAssumption,
    scope_digest,
    verify_requirements,
)
from nailong_agent_sdk.developer_tools.requirement_trace import (
    RequirementProblemKind as ProblemKind,
)
from nailong_agent_sdk.foundations.contracts import ToolCall, ToolExecutionResult
from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from nailong_agent_sdk.tools.requirement_support import (
    CATALOG_DIRECTORY,
    OpenQuestion,
    QuestionPolicy,
    Requirement,
    RequirementCatalog,
    SourceKind,
    freeze_catalog,
)
from tests.developer_tools.test_attribute_root_cause import journal_call, writer

EARLY = datetime(2000, 1, 1, tzinfo=UTC)
LATE = datetime(2100, 1, 1, tzinfo=UTC)
FACTS = '{"East": 120, "West": 80}'
SUMMARY = "TOTAL=200;TOP=East"
PASS, FAIL, UNKNOWN = VerificationStatus.PASS, VerificationStatus.FAIL, VerificationStatus.UNKNOWN


def req(identifier, check_id=None):
    return Requirement(
        id=identifier,
        text=f"requirement {identifier}",
        source=SourceKind.ACCEPTANCE_CRITERIA,
        check_id=check_id,
    )


CATALOG = RequirementCatalog(
    catalog_id="sales",
    request_sha256="a" * 64,
    requirements=[req("q1", "only-ew"), req("q2", "totals"), req("q3", "summary")],
    questions=[
        OpenQuestion(
            id="u1",
            text="who wins a tie",
            policy=QuestionPolicy.MUST_ASK,
            source=SourceKind.RISK_LIST,
            approved_by="lead",
        ),
        OpenQuestion(
            id="u2",
            text="tone",
            policy=QuestionPolicy.MAY_ASSUME,
            source=SourceKind.RISK_LIST,
            approved_by="lead",
        ),
    ],
)
PREDICATES = {
    "only-ew": lambda atom, text: "North" not in text,
    "totals": lambda atom, text: True,
    "summary": lambda atom, text: atom.startswith("TOTAL="),
}


def freeze(root, catalog=CATALOG, when=EARLY, anchor=True, digest=None):
    frozen = freeze_catalog(root, "r1", catalog, now=when)
    if anchor:
        telemetry = TelemetryStore(root)
        try:
            telemetry.emit(
                "requirements.frozen",
                TelemetryContext(run_id="r1"),
                actor=TelemetryActor(kind="system", identifier="test", role="runtime"),
                authority=TelemetryAuthority.DETERMINISTIC,
                status="frozen",
                payload={"digest": digest or frozen.digest, "frozen_at": frozen.frozen_at},
            )
        finally:
            telemetry.close()
    return frozen


def write(root, path, text, call_id):
    journal_call(FileToolResultJournal(root), "r1", call_id, "write_draft", {"path": path}, {})
    return ArtifactStore(root).write_text(path, text, manifest=writer("r1", call_id))


def declare(root, version, entries, assumptions=(), call_id="d1", goal="report the totals"):
    arguments = {
        "artifact_id": version.artifact_id,
        "entries": entries,
        "assumptions": list(assumptions),
        **({"goal": goal} if goal is not None else {}),
    }
    journal_call(
        FileToolResultJournal(root), "r1", call_id, "declare_support", arguments, {"status": "ok"}
    )


def support(atom, *targets, observations=()):
    return {"atom": atom, "support": list(targets), "observations": list(observations)}


def good(root):
    facts = write(root, "facts.json", FACTS, "w1")
    declare(root, facts, [support("/East", "q1", "q2"), support("/West", "q1", "q2")], call_id="d1")
    summary = write(root, "summary.txt", SUMMARY, "w2")
    declare(root, summary, [support("p1.1", "q3")], call_id="d2")
    return facts, summary


def check(root, **options):
    return verify_requirements(root, root, "r1", predicates=PREDICATES, **options)


def kinds(report):
    return [item.kind for item in report.problems]


def test_a_run_where_everything_is_accounted_for_and_checked_passes(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    report = check(tmp_path)
    assert report.verdict is PASS and report.ok and report.problems == []
    assert report.coverage == {"q1": 2, "q2": 2, "q3": 1}
    assert [item.status for item in report.artifacts] == [PASS, PASS]
    assert "3 of 3 atom(s) in 2 artifact(s) were accounted for" in report.summary


def test_without_predicates_the_links_are_declared_but_untestable_so_the_verdict_is_unknown(
    tmp_path,
):
    freeze(tmp_path)
    good(tmp_path)
    report = verify_requirements(tmp_path, tmp_path, "r1")
    assert report.verdict is UNKNOWN and not report.ok
    assert set(kinds(report)) == {ProblemKind.NO_PREDICATE}
    assert all(item.status is UNKNOWN for item in report.problems)


def test_an_atom_nobody_accounted_for_is_a_violation_naming_it(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", '{"East": 120, "West": 80, "North": 5}', "w1")
    declare(tmp_path, facts, [support("/East", "q1"), support("/West", "q1", "q2")])
    report = check(tmp_path)
    undeclared = next(item for item in report.problems if item.kind is ProblemKind.UNDECLARED_ATOM)
    assert report.verdict is FAIL and undeclared.atom_id == "/North"
    assert undeclared.path == "facts.json" and undeclared.writer.tool_call_id == "w1"


def test_an_atom_declared_to_serve_nothing_is_the_unrequested_extra(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    chart = write(tmp_path, "chart.txt", "A bar chart of every region.", "w3")
    declare(tmp_path, chart, [support("p1.1", "none")], call_id="d3")
    report = check(tmp_path)
    extra = next(item for item in report.problems if item.kind is ProblemKind.NO_SUPPORT)
    assert report.verdict is FAIL and extra.path == "chart.txt"


def test_an_artifact_with_no_declaration_at_all_is_reported_once(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    write(tmp_path, "notes.md", "Some notes. More notes.", "w3")
    report = check(tmp_path)
    missing = [item for item in report.problems if item.kind is ProblemKind.NO_DECLARATION]
    assert [item.path for item in missing] == ["notes.md"] and "2 atom(s)" in missing[0].detail


def test_a_requirement_nothing_serves_is_uncovered(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    declare(tmp_path, facts, [support("/East", "q1", "q2"), support("/West", "q1", "q2")])
    report = check(tmp_path, paths=["facts.json"])
    uncovered = [item for item in report.problems if item.kind is ProblemKind.UNCOVERED_REQUIREMENT]
    assert [item.requirement_id for item in uncovered] == ["q3"]
    assert report.verdict is FAIL


def test_support_that_names_nothing_in_the_catalog_is_a_violation(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    declare(tmp_path, facts, [support("/East", "q9"), support("/West", "q1")])
    report = check(tmp_path, paths=["facts.json"])
    assert ProblemKind.UNKNOWN_TARGET in kinds(report)


def test_a_predicate_that_rejects_the_atom_is_a_violation_tied_to_the_writer(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", '{"East": 120, "North": 5}', "w1")
    declare(tmp_path, facts, [support("/East", "q1"), support("/North", "q1")])
    report = check(tmp_path, paths=["facts.json"])
    failed = [item for item in report.problems if item.kind is ProblemKind.PREDICATE_FAILED]
    assert len(failed) == 2 and failed[0].requirement_id == "q1"
    assert failed[0].writer.tool_call_id == "w1" and failed[0].run_id == "r1"


def test_a_later_declaration_for_the_same_atom_replaces_the_earlier_one(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    declare(tmp_path, facts, [support("/East", "none"), support("/West", "q1", "q2")], call_id="d1")
    declare(tmp_path, facts, [support("/East", "q1", "q2")], call_id="d2")
    report = check(tmp_path, paths=["facts.json"])
    assert ProblemKind.NO_SUPPORT not in kinds(report)


def test_a_declaration_the_tool_would_have_refused_is_ignored(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    journal_call(
        FileToolResultJournal(tmp_path),
        "r1",
        "d1",
        "declare_support",
        {"artifact_id": facts.artifact_id, "entries": [{"atom": "/East", "support": []}]},
        {"status": "ok"},
    )
    assert ProblemKind.NO_DECLARATION in kinds(check(tmp_path, paths=["facts.json"]))


def test_a_declaration_the_tool_failed_on_is_ignored(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    arguments = {"artifact_id": facts.artifact_id, "entries": [support("/East", "q1")]}
    FileToolResultJournal(tmp_path).record_for_run(
        "r1",
        ToolCall(id="d2", name="declare_support", arguments=arguments),
        ToolExecutionResult(status="failed", error="refused"),
    )
    assert ProblemKind.NO_DECLARATION in kinds(check(tmp_path, paths=["facts.json"]))


def assumed_run(root, text="ties go to East"):
    freeze(root)
    facts = write(root, "facts.json", FACTS, "w1")
    assumption = {"id": "a1", "resolves": "u1", "text": text}
    declare(root, facts, [support("/East", "q1", "q2"), support("/West", "a1")], [assumption])
    return facts


def scoped(facts):
    return [(facts.artifact_id, "/West")]


def test_an_assumption_that_must_be_asked_and_was_not_approved_is_a_violation(tmp_path):
    assumed_run(tmp_path)
    report = check(tmp_path, paths=["facts.json"])
    problem = next(i for i in report.problems if i.kind is ProblemKind.UNAPPROVED_ASSUMPTION)
    assert problem.assumption_id == "a1" and report.assumption_scope == {"a1": 1}


def test_an_approval_bound_to_the_text_and_the_dependent_atoms_is_accepted(tmp_path):
    facts = assumed_run(tmp_path)
    ok = ApprovedAssumption(
        text_sha256=sha256_hex("ties go to East"),
        scope_sha256=scope_digest(scoped(facts)),
        approved_by="lead",
    )
    report = check(tmp_path, paths=["facts.json"], approvals={"a1": ok})
    assert ProblemKind.UNAPPROVED_ASSUMPTION not in kinds(report)
    assert ProblemKind.APPROVAL_STALE not in kinds(report)


def test_an_approval_of_different_text_is_stale(tmp_path):
    facts = assumed_run(tmp_path, text="ties go to West")
    old = ApprovedAssumption(
        text_sha256=sha256_hex("ties go to East"),
        scope_sha256=scope_digest(scoped(facts)),
        approved_by="lead",
    )
    report = check(tmp_path, paths=["facts.json"], approvals={"a1": old})
    assert ProblemKind.APPROVAL_STALE in kinds(report)


def test_an_approval_given_for_other_atoms_is_stale(tmp_path):
    facts = assumed_run(tmp_path)
    other = ApprovedAssumption(
        text_sha256=sha256_hex("ties go to East"),
        scope_sha256=scope_digest([(facts.artifact_id, "/East")]),
        approved_by="lead",
    )
    report = check(tmp_path, paths=["facts.json"], approvals={"a1": other})
    stale = next(i for i in report.problems if i.kind is ProblemKind.APPROVAL_STALE)
    assert "different text or for different atoms" in stale.detail and "lead" in stale.detail


def test_an_assumption_the_agent_may_settle_needs_no_approval(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    tone = {"id": "a2", "resolves": "u2", "text": "plain tone"}
    declare(tmp_path, facts, [support("/East", "q1", "q2"), support("/West", "a2")], [tone])
    assert ProblemKind.UNAPPROVED_ASSUMPTION not in kinds(check(tmp_path, paths=["facts.json"]))


def test_an_assumption_nothing_depends_on_is_a_phantom(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    tone = {"id": "a2", "resolves": "u2", "text": "plain tone"}
    declare(tmp_path, facts, [support("/East", "q1", "q2"), support("/West", "q1", "q2")], [tone])
    phantom = next(
        i
        for i in check(tmp_path, paths=["facts.json"]).problems
        if i.kind is ProblemKind.PHANTOM_ASSUMPTION
    )
    assert phantom.assumption_id == "a2"


def test_a_cited_observation_the_run_never_recorded_is_a_violation(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    declare(
        tmp_path,
        facts,
        [
            support("/East", "q1", "q2", observations=["no-such-handle"]),
            support("/West", "q1", "q2"),
        ],
    )
    assert ProblemKind.OBSERVATION_MISSING in kinds(check(tmp_path, paths=["facts.json"]))


def test_a_cited_observation_that_came_after_the_write_is_a_violation(tmp_path):
    freeze(tmp_path)
    journal = FileToolResultJournal(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    late = journal_call(journal, "r1", "c5", "read_file", {"path": "x"}, {"content": "East 120"})
    declare(
        tmp_path,
        facts,
        [support("/East", "q1", "q2", observations=[late.handle_id]), support("/West", "q1", "q2")],
    )
    assert ProblemKind.OBSERVATION_AFTER_WRITE in kinds(check(tmp_path, paths=["facts.json"]))


def test_a_cited_observation_that_holds_the_value_grounds_the_atom(tmp_path):
    freeze(tmp_path)
    journal = FileToolResultJournal(tmp_path)
    early = journal_call(
        journal, "r1", "c0", "read_file", {"path": "sales.csv"}, {"content": "East,120"}
    )
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    declare(
        tmp_path,
        facts,
        [
            support("/East", "q1", "q2", observations=[early.handle_id]),
            support("/West", "q1", "q2"),
        ],
    )
    assert ProblemKind.UNGROUNDED not in kinds(check(tmp_path, paths=["facts.json"]))


def test_a_cited_observation_without_the_value_leaves_the_atom_ungrounded_not_false(tmp_path):
    freeze(tmp_path)
    journal = FileToolResultJournal(tmp_path)
    early = journal_call(
        journal, "r1", "c0", "read_file", {"path": "s.csv"}, {"content": "South,9"}
    )
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    declare(
        tmp_path,
        facts,
        [
            support("/East", "q1", "q2", observations=[early.handle_id]),
            support("/West", "q1", "q2"),
        ],
    )
    report = check(tmp_path, paths=["facts.json"])
    ungrounded = next(i for i in report.problems if i.kind is ProblemKind.UNGROUNDED)
    assert ungrounded.status is UNKNOWN
    violations = [i.kind for i in report.problems if i.status is FAIL]
    assert violations == [ProblemKind.UNCOVERED_REQUIREMENT]


def test_without_a_frozen_catalog_nothing_can_be_checked(tmp_path):
    good(tmp_path)
    report = check(tmp_path)
    assert report.verdict is UNKNOWN and kinds(report) == [ProblemKind.CATALOG_MISSING]


def test_an_edited_catalog_stops_the_check_with_a_violation(tmp_path):
    freeze(tmp_path)
    path = next((tmp_path / CATALOG_DIRECTORY).glob("*.json"))
    path.write_text(path.read_text("utf-8").replace("requirement q1", "something easier"), "utf-8")
    good(tmp_path)
    report = check(tmp_path)
    assert report.verdict is FAIL and kinds(report) == [ProblemKind.CATALOG_ALTERED]


def test_a_ledger_digest_that_differs_from_the_stored_catalog_is_a_violation(tmp_path):
    freeze(tmp_path, digest="b" * 64)
    good(tmp_path)
    assert ProblemKind.CATALOG_ALTERED in kinds(check(tmp_path))


def test_a_catalog_not_anchored_in_the_ledger_is_undetermined(tmp_path):
    freeze(tmp_path, anchor=False)
    good(tmp_path)
    report = check(tmp_path)
    anchor = next(i for i in report.problems if i.kind is ProblemKind.CATALOG_NOT_ANCHORED)
    assert anchor.status is UNKNOWN and report.verdict is UNKNOWN


def test_a_catalog_frozen_after_the_run_wrote_something_is_a_violation(tmp_path):
    good(tmp_path)
    freeze(tmp_path, when=LATE)
    late = next(i for i in check(tmp_path).problems if i.kind is ProblemKind.CATALOG_FROZEN_LATE)
    assert "before the catalog was frozen" in late.detail and late.status is FAIL


def test_an_artifact_that_cannot_be_cut_into_atoms_is_undetermined(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    write(tmp_path, "broken.json", '{"a": ', "w9")
    report = check(tmp_path, paths=["broken.json"])
    assert ProblemKind.UNSEGMENTABLE in kinds(report)
    assert next(i for i in report.artifacts if i.path == "broken.json").status is UNKNOWN


def test_by_default_every_artifact_a_tool_call_wrote_is_checked(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    assert {item.path for item in check(tmp_path).artifacts} == {"facts.json", "summary.txt"}


def test_a_workspace_without_artifacts_is_refused_naming_the_directory(tmp_path):
    with pytest.raises(ValueError, match="holds no .agent-artifacts directory"):
        verify_requirements(tmp_path, tmp_path, "r1")


def test_support_declared_without_a_goal_is_a_violation_naming_the_artifact(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    declare(
        tmp_path,
        facts,
        [support("/East", "q1", "q2"), support("/West", "q1", "q2")],
        goal=None,
    )
    report = check(tmp_path, paths=["facts.json"])
    missing = next(i for i in report.problems if i.kind is ProblemKind.NO_GOAL)
    assert missing.path == "facts.json" and missing.status is FAIL
    assert missing.writer.tool_call_id == "w1"
    assert report.artifacts[0].status is FAIL and report.artifacts[0].goal is None


def test_the_goal_the_agent_declared_is_kept_on_the_artifact_check(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    entries = [support("/East", "q1", "q2"), support("/West", "q1", "q2")]
    declare(tmp_path, facts, entries, goal="report the two regional totals")
    report = check(tmp_path, paths=["facts.json"])
    assert ProblemKind.NO_GOAL not in kinds(report)
    assert report.artifacts[0].goal == "report the two regional totals"


def test_a_later_goal_replaces_an_earlier_one(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    entries = [support("/East", "q1", "q2"), support("/West", "q1", "q2")]
    declare(tmp_path, facts, entries, goal="first", call_id="d1")
    declare(tmp_path, facts, [], goal="second", call_id="d2")
    assert check(tmp_path, paths=["facts.json"]).artifacts[0].goal == "second"


def test_a_goal_given_in_a_separate_call_satisfies_the_check(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    entries = [support("/East", "q1", "q2"), support("/West", "q1", "q2")]
    declare(tmp_path, facts, entries, goal=None, call_id="d1")
    declare(tmp_path, facts, [], goal="late goal", call_id="d2")
    assert ProblemKind.NO_GOAL not in kinds(check(tmp_path, paths=["facts.json"]))
