import json

import pytest

from nailong_agent_sdk.developer_tools.attribute_root_cause import (
    CauseKind,
    attribute_root_cause,
)
from nailong_agent_sdk.developer_tools.state_repair import RepairStatus
from tests.developer_tools.test_attribute_root_cause import (
    bad_content,
    failed_run,
    journal_call,
)
from tests.developer_tools.test_state_repair import Records, gate
from tests.support.developer_tool_runs import cli

SUFFICIENT, NOT_SUFFICIENT = RepairStatus.SUFFICIENT, RepairStatus.NOT_SUFFICIENT


def analyse(root, paths=("out.txt",), **options):
    return attribute_root_cause(
        root,
        "r1",
        workspace=root,
        artifact_checks=dict.fromkeys(paths, bad_content),
        state_gate=gate,
        **options,
    )


def write_candidates(analysis):
    return [item for item in analysis.candidates if item.kind is CauseKind.DEFECTIVE_WRITE]


def test_a_write_whose_restoration_makes_the_gate_pass_is_marked_sufficient(tmp_path):
    failed_run(tmp_path)
    records = Records(tmp_path)
    records.write("out.txt", "good")
    records.write("out.txt", "BAD value")
    analysis = analyse(tmp_path)
    (candidate,) = write_candidates(analysis)
    assert candidate.counterfactual is SUFFICIENT and candidate.repair_sets == [["out.txt"]]
    assert analysis.primary.counterfactual is SUFFICIENT and analysis.causal_confirmed is True
    assert analysis.repair_report.control.value == "fail"


def test_a_write_that_a_later_overwrite_makes_irrelevant_is_not_sufficient(tmp_path):
    failed_run(tmp_path)
    records = Records(tmp_path)
    records.write("out.txt", "good")
    records.write("out.txt", "BAD value")
    records.write("out.txt", "BAD again")
    analysis = analyse(tmp_path)
    (candidate,) = write_candidates(analysis)
    assert candidate.counterfactual is NOT_SUFFICIENT
    assert candidate.sufficient_alternatives == [3] and candidate.repair_sets == [["out.txt"]]
    assert analysis.causal_confirmed is False


def test_two_writes_that_each_matter_are_joint_and_neither_alone_confirms(tmp_path):
    failed_run(tmp_path)
    records = Records(tmp_path)
    for path in ("a.txt", "b.txt"):
        records.write(path, "good")
        records.write(path, "BAD")
    analysis = analyse(tmp_path, paths=("a.txt", "b.txt"))
    found = {item.subject: item for item in write_candidates(analysis)}
    assert {item.counterfactual for item in found.values()} == {NOT_SUFFICIENT}
    assert all(item.repair_sets == [["a.txt", "b.txt"]] for item in found.values())
    assert analysis.causal_confirmed is False
    assert [[r.path for r in family] for family in analysis.repair_report.minimal_sufficient] == [
        ["a.txt", "b.txt"]
    ]


def test_without_a_state_gate_nothing_is_replayed_and_nothing_is_confirmed(tmp_path):
    failed_run(tmp_path)
    records = Records(tmp_path)
    records.write("out.txt", "good")
    records.write("out.txt", "BAD value")
    analysis = attribute_root_cause(
        tmp_path, "r1", workspace=tmp_path, artifact_checks={"out.txt": bad_content}
    )
    (candidate,) = write_candidates(analysis)
    assert candidate.counterfactual is None and candidate.repair_sets == []
    assert analysis.repair_report is None and analysis.causal_confirmed is False


def test_a_gate_needs_a_workspace_and_an_artifact_check(tmp_path):
    failed_run(tmp_path)
    with pytest.raises(ValueError, match="state_gate tests restoring"):
        attribute_root_cause(tmp_path, "r1", state_gate=gate)
    with pytest.raises(ValueError, match="state_gate tests restoring"):
        attribute_root_cause(tmp_path, "r1", workspace=tmp_path, state_gate=gate)


def test_a_path_defective_from_its_first_version_has_nothing_to_restore_and_says_so(tmp_path):
    failed_run(tmp_path)
    Records(tmp_path).write("out.txt", "BAD")
    analysis = analyse(tmp_path)
    assert analysis.repair_report is None
    assert any("no restoration was tried" in note for note in analysis.not_examined)
    assert write_candidates(analysis)[0].counterfactual is None


def test_a_read_followed_by_a_write_leaves_the_counterfactual_unknown(tmp_path):
    failed_run(tmp_path)
    records = Records(tmp_path)
    records.write("out.txt", "good")
    bad = records.write("out.txt", "BAD value")
    journal_call(records.journal, "r2", "x1", "read_artifact", {"artifact_id": bad.artifact_id}, {})
    journal_call(records.journal, "r2", "x2", "write_draft", {"path": "z.txt", "content": "r"}, {})
    analysis = analyse(tmp_path)
    (candidate,) = write_candidates(analysis)
    assert candidate.counterfactual is RepairStatus.UNKNOWN
    assert analysis.causal_confirmed is False


def test_the_command_line_marks_the_write_and_confirms_only_when_restoring_it_passes(tmp_path):
    failed_run(tmp_path)
    records = Records(tmp_path)
    records.write("out.txt", "good")
    records.write("out.txt", "BAD value")
    done = cli(
        "attribute-root-cause",
        tmp_path,
        "r1",
        "--workspace",
        tmp_path,
        "--artifact",
        "out.txt",
        "--artifact-contains",
        "BAD",
        "--assess-repairs",
    )
    report = json.loads(done.stdout)
    write = next(item for item in report["candidates"] if item["kind"] == "defective-write")
    assert write["counterfactual"] == "sufficient" and report["causal_confirmed"] is True


def test_the_command_line_needs_an_artifact_check_for_the_flag(tmp_path):
    failed_run(tmp_path)
    done = cli("attribute-root-cause", tmp_path, "r1", "--assess-repairs")
    assert done.returncode == 3 and "needs an artifact check" in done.stderr
