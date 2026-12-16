import json

import pytest

from nailong_agent_sdk.developer_tools import (
    LabelledPair,
    MatchThresholds,
    calibrate_matcher,
    pairs_from_bench,
)
from nailong_agent_sdk.developer_tools.assumption_bench import BenchSpec, SpecFact, TaskResult
from nailong_agent_sdk.developer_tools.matcher_calibration import MatchKind
from tests.support.developer_tool_runs import cli

SAME = "tie goes to the east region on equal totals"
DIFFERENT = "tone is formal and the currency is dollars"
HALF = "tie east region and formal dollars tone"


def pair(right, same, kind=MatchKind.COVERAGE):
    return LabelledPair(kind=kind, left=SAME, right=right, same=same)


def pairs(count=25):
    close = [pair(f"{SAME} item{i} extra", True) for i in range(count)]
    apart = [pair(f"{DIFFERENT} thing{i}", False) for i in range(count)]
    half = [pair(HALF, False) for _ in range(count)]
    return close + apart + half


def test_a_threshold_is_chosen_where_the_pairs_separate():
    record = calibrate_matcher(pairs(), source="unit")
    (kind,) = record.kinds
    assert kind.sufficient and kind.chosen is not None and 0.5 < kind.chosen <= 1.0
    assert record.thresholds.coverage == kind.chosen
    assert record.thresholds.same_atom == MatchThresholds().same_atom
    best = next(p for p in kind.points if p.threshold == kind.chosen)
    assert best.false_positives == 0 and best.recall == 1.0 and best.precision_low is not None


def test_a_precision_floor_picks_the_best_recall_that_meets_it_or_says_none_does():
    record = calibrate_matcher(pairs(), min_precision=0.95)
    assert record.kinds[0].chosen is not None
    noisy = [pair(SAME, i % 2 == 0) for i in range(60)]
    refused = calibrate_matcher(noisy, min_precision=0.9)
    assert refused.kinds[0].chosen is None
    assert "No threshold reaches a precision of 0.9" in refused.kinds[0].note
    assert refused.thresholds == MatchThresholds()


def test_too_few_pairs_leave_the_threshold_as_it_was():
    record = calibrate_matcher(pairs(5))
    assert not record.kinds[0].sufficient and record.kinds[0].chosen is None
    assert "at least 20 of each" in record.kinds[0].note
    assert record.thresholds == MatchThresholds()


def test_bad_limits_are_refused_by_name():
    with pytest.raises(ValueError, match="min_precision"):
        calibrate_matcher(pairs(), min_precision=0)
    with pytest.raises(ValueError, match="grid value"):
        calibrate_matcher(pairs(), grid=[0.0])


def test_the_record_is_sealed_and_an_altered_one_is_refused():
    record = calibrate_matcher(pairs())
    assert record.verified() is record
    forged = record.model_copy(update={"thresholds": MatchThresholds(coverage=0.1)})
    with pytest.raises(ValueError, match="altered after it was made"):
        forged.verified()
    assert calibrate_matcher(pairs()).digest == record.digest


SPEC = BenchSpec(
    spec_id="s",
    preamble="Total the sales.",
    facts=[
        SpecFact(id="tie", statement="East wins a tie.", markers=["tie"]),
        SpecFact(id="fmt", statement="One line.", markers=["format"]),
    ],
)


def test_bench_results_become_labelled_pairs_from_the_markers():
    results = [
        TaskResult(
            task_id="s.without-tie",
            declared=["A tie goes east", "Output format is one line", "unrelated note"],
            found=["tie-break chosen", "format left open"],
        )
    ]
    found = pairs_from_bench(SPEC, results)
    coverage = {(p.left, p.right): p.same for p in found if p.kind is MatchKind.COVERAGE}
    assert coverage[("A tie goes east", "tie-break chosen")] is True
    assert coverage[("A tie goes east", "format left open")] is False
    assert all(left != "unrelated note" for left, _ in coverage)
    grouping = [p for p in found if p.kind is MatchKind.GROUPING_CROSS_ATOM]
    assert len(grouping) == 1 and grouping[0].same is False


def test_the_command_line_writes_a_record_the_audit_can_check(tmp_path):
    body = json.dumps([p.model_dump(mode="json") for p in pairs()])
    (tmp_path / "pairs.json").write_text(body, encoding="utf-8")
    done = cli(
        "calibrate-matcher", "--pairs", tmp_path / "pairs.json", "--out", tmp_path / "rec.json"
    )
    assert done.returncode == 0, done.stderr
    written = json.loads((tmp_path / "rec.json").read_text(encoding="utf-8"))
    assert written["digest"] == json.loads(done.stdout)["digest"]
    assert written["kinds"][0]["sufficient"]
    bad = cli("calibrate-matcher")
    assert bad.returncode != 0 and "Give --pairs" in bad.stderr


def test_the_audit_command_uses_a_calibration_and_the_structure_extractor(tmp_path):
    from tests.developer_tools.test_assumption_audit import ENTRIES, REQUEST, run_with

    _result, services = run_with(tmp_path / "run", ENTRIES)
    workspace = services.run_root / "workspaces" / "t1"
    record = calibrate_matcher(pairs(), source="unit")
    (tmp_path / "rec.json").write_text(record.model_dump_json(), encoding="utf-8")
    (tmp_path / "request.txt").write_text(REQUEST, encoding="utf-8")
    done = cli(
        "audit-assumptions",
        services.run_root,
        workspace,
        "t1",
        "--request",
        tmp_path / "request.txt",
        "--structure",
        "--consensus",
        "1",
        "--calibration",
        tmp_path / "rec.json",
    )
    assert done.returncode == 0, done.stderr
    audit = json.loads(done.stdout)
    assert audit["calibration_sha256"] == record.digest and "structure" in audit["extractors"]
    forged = json.loads(record.model_dump_json())
    forged["thresholds"]["coverage"] = 0.1
    (tmp_path / "forged.json").write_text(json.dumps(forged), encoding="utf-8")
    refused = cli(
        "audit-assumptions",
        services.run_root,
        workspace,
        "t1",
        "--request",
        tmp_path / "request.txt",
        "--calibration",
        tmp_path / "forged.json",
    )
    assert refused.returncode != 0 and "altered after it was made" in refused.stderr
