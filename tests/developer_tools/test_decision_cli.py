import json

from tests.developer_tools.test_decision_trace import Run
from tests.developer_tools.test_state_repair import Records
from tests.support.developer_tool_runs import cli


def test_verify_decisions_reports_an_undeclared_call_and_exits_negative(tmp_path):
    Run(tmp_path).write()
    done = cli("verify-decisions", tmp_path, "r1", "--required-from", "mutating")
    assert done.returncode == 1, done.stderr
    report = json.loads(done.stdout)
    assert report["verdict"] == "fail" and report["ok"] is False
    assert [item["kind"] for item in report["problems"]] == ["undeclared-call"]
    assert report["required_from_source"] == "argument"


def test_verify_decisions_without_a_class_or_ledger_event_checks_only_what_was_declared(tmp_path):
    run = Run(tmp_path)
    seen = run.observe()
    run.declare(basis=[seen])
    run.write()
    done = cli("verify-decisions", tmp_path, "r1")
    report = json.loads(done.stdout)
    assert report["required_from"] is None and report["declared"] == 1
    assert report["verdict"] == "unknown"


def test_verify_decisions_rejects_an_unknown_class(tmp_path):
    done = cli("verify-decisions", tmp_path, "r1", "--required-from", "reckless")
    assert done.returncode == 2 and "invalid choice" in done.stderr


def test_assess_repairs_names_the_restoration_that_makes_the_check_pass(tmp_path):
    records = Records(tmp_path)
    records.write("out.txt", "good")
    records.write("out.txt", "BAD value")
    done = cli("assess-repairs", tmp_path, tmp_path, "r1", "--contains", "BAD")
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["control"] == "fail"
    assert report["minimal_sufficient"] == [
        [{"path": "out.txt", "replaced_sequence": 2, "with_sequence": 1}]
    ]


def test_assess_repairs_limits_the_check_to_the_paths_given(tmp_path):
    records = Records(tmp_path)
    records.write("a.txt", "good")
    records.write("a.txt", "BAD")
    records.write("b.txt", "good")
    done = cli("assess-repairs", tmp_path, tmp_path, "r1", "--contains", "BAD", "--path", "b.txt")
    report = json.loads(done.stdout)
    assert report["control"] == "pass" and report["outcomes"] == []


def test_assess_repairs_needs_a_check(tmp_path):
    done = cli("assess-repairs", tmp_path, tmp_path, "r1")
    assert done.returncode == 2
