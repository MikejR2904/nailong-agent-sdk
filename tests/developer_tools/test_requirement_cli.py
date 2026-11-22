import json

from nailong_agent_sdk.developer_tools.attribute_root_cause import (
    CauseBasis,
    CauseKind,
    attribute_root_cause,
)
from nailong_agent_sdk.developer_tools.requirement_trace import scope_digest
from nailong_agent_sdk.foundations.hashing import sha256_hex
from tests.developer_tools.test_attribute_root_cause import failed_run
from tests.developer_tools.test_requirement_trace import (
    FACTS,
    PREDICATES,
    check,
    declare,
    freeze,
    good,
    support,
    write,
)
from tests.support.developer_tool_runs import cli


def run_cli(tmp_path, *extra):
    return cli("verify-requirements", tmp_path, tmp_path, "r1", *extra)


def test_the_command_reports_untestable_links_without_predicates_and_exits_negative(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    done = run_cli(tmp_path)
    assert done.returncode == 1, done.stderr
    report = json.loads(done.stdout)
    assert report["verdict"] == "unknown" and report["ok"] is False
    assert {item["kind"] for item in report["problems"]} == {"no-predicate"}


def test_the_command_checks_only_the_paths_it_is_given(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    done = run_cli(tmp_path, "--path", "summary.txt")
    report = json.loads(done.stdout)
    assert [item["path"] for item in report["artifacts"]] == ["summary.txt"]


def test_the_command_reads_assumption_approvals_from_a_file(tmp_path):
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", FACTS, "w1")
    assumption = {"id": "a1", "resolves": "u1", "text": "ties go to East"}
    declare(tmp_path, facts, [support("/East", "q1", "q2"), support("/West", "a1")], [assumption])
    bare = json.loads(run_cli(tmp_path, "--path", "facts.json").stdout)
    assert "unapproved-assumption" in {item["kind"] for item in bare["problems"]}
    approval = {
        "a1": {
            "text_sha256": sha256_hex("ties go to East"),
            "scope_sha256": scope_digest([(facts.artifact_id, "/West")]),
            "approved_by": "lead",
        }
    }
    path = tmp_path / "approvals.json"
    path.write_text(json.dumps(approval), encoding="utf-8")
    approved = json.loads(run_cli(tmp_path, "--path", "facts.json", "--approvals", path).stdout)
    assert "unapproved-assumption" not in {item["kind"] for item in approved["problems"]}


def test_an_approvals_file_that_is_not_an_object_is_an_operational_error(tmp_path):
    freeze(tmp_path)
    good(tmp_path)
    path = tmp_path / "approvals.json"
    path.write_text("[1, 2]", encoding="utf-8")
    done = run_cli(tmp_path, "--approvals", path)
    assert done.returncode == 3
    assert "must hold a JSON object mapping assumption ids to approvals" in done.stderr


def test_a_workspace_without_artifacts_is_an_operational_error_naming_it(tmp_path):
    done = run_cli(tmp_path)
    assert done.returncode == 3 and "holds no .agent-artifacts directory" in done.stderr


def test_a_requirement_violation_becomes_a_ranked_candidate_tied_to_the_writing_call(tmp_path):
    failed_run(tmp_path)
    freeze(tmp_path)
    facts = write(tmp_path, "facts.json", '{"East": 120, "North": 5}', "w1")
    declare(tmp_path, facts, [support("/East", "q1", "q2"), support("/North", "q1", "q2")])
    report = check(tmp_path, paths=["facts.json"])
    analysis = attribute_root_cause(tmp_path, "r1", requirement_report=report)
    item = next(c for c in analysis.candidates if c.kind is CauseKind.REQUIREMENT_VIOLATION)
    assert item.basis is CauseBasis.CHECKED_EXACT and item.writer.tool_call_id == "w1"
    assert "fails the check of requirement" in item.summary
    assert analysis.primary.kind is CauseKind.REQUIREMENT_VIOLATION
    assert [c.rank for c in analysis.candidates] == list(range(1, len(analysis.candidates) + 1))


def test_a_check_that_could_not_decide_adds_no_candidate(tmp_path):
    failed_run(tmp_path)
    freeze(tmp_path)
    good(tmp_path)
    from nailong_agent_sdk.developer_tools.requirement_trace import verify_requirements

    report = verify_requirements(tmp_path, tmp_path, "r1")
    analysis = attribute_root_cause(tmp_path, "r1", requirement_report=report)
    assert CauseKind.REQUIREMENT_VIOLATION not in [c.kind for c in analysis.candidates]


def test_a_passing_report_adds_no_candidate(tmp_path):
    failed_run(tmp_path)
    freeze(tmp_path)
    good(tmp_path)
    report = check(tmp_path)
    assert report.ok and PREDICATES
    analysis = attribute_root_cause(tmp_path, "r1", requirement_report=report)
    assert CauseKind.REQUIREMENT_VIOLATION not in [c.kind for c in analysis.candidates]
