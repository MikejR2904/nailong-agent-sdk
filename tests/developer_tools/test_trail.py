import json

import pytest

from nailong_agent_sdk.developer_tools import (
    TrailAnnotation,
    TrailPrediction,
    judge_trace,
    load_annotation,
    load_trace,
    run_trace,
    score_trail,
)
from nailong_agent_sdk.developer_tools.trail import TrailError
from tests.developer_tools.test_prov_export import exported
from tests.support.developer_tool_runs import cli

TRACE = {
    "trace_id": "tr1",
    "spans": [
        {
            "span_id": "s1",
            "span_name": "root",
            "span_attributes": {"input.value": "go"},
            "child_spans": [
                {"span_id": "s2", "span_name": "llm", "child_spans": [{"span_id": "s3"}]},
                {"span_id": "s4", "span_name": "tool", "attributes": {"tool.name": "search"}},
            ],
        }
    ],
}
CATEGORIES = ["Hallucination", "Tool Selection", "Formatting"]


def error(location, category):
    return TrailError(location=location, category=category)


def test_a_nested_trace_is_flattened_depth_first_with_parents():
    trace = load_trace(TRACE)
    assert [(s.span_id, s.parent_id) for s in trace.spans] == [
        ("s1", None),
        ("s2", "s1"),
        ("s3", "s2"),
        ("s4", "s1"),
    ]
    assert trace.spans[3].attributes == {"tool.name": "search"}


def test_a_malformed_trace_is_refused_by_name():
    with pytest.raises(ValueError, match='"s1" more than once'):
        load_trace({"trace_id": "t", "spans": [{"span_id": "s1"}, {"span_id": "s1"}]})
    with pytest.raises(ValueError, match='no "span_id"'):
        load_trace({"trace_id": "t", "spans": [{"span_name": "x"}]})
    with pytest.raises(ValueError, match='"trace_id"'):
        load_trace({"spans": []})
    with pytest.raises(ValueError, match='needs a string "category" and "location"'):
        load_annotation({"trace_id": "t", "errors": [{"category": "x"}]})


def test_the_judge_asks_once_per_span_with_earlier_spans_and_reads_strictly():
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        if "[s2]" in prompt.split("Step to check:")[1]:
            return json.dumps({"errors": [{"category": "Hallucination", "evidence": "made up"}]})
        if "[s3]" in prompt.split("Step to check:")[1]:
            return "I think it is fine"
        if "[s4]" in prompt.split("Step to check:")[1]:
            return json.dumps({"errors": [{"category": "Nonsense"}]})
        return '{"errors": []}'

    prediction = judge_trace(load_trace(TRACE), ask, CATEGORIES)
    assert len(prompts) == 4 and "[s1]" in prompts[1].split("Step to check:")[0]
    assert [(e.location, e.category) for e in prediction.errors] == [("s2", "Hallucination")]
    reasons = {item.span_id: item.detail for item in prediction.failures}
    assert "not JSON" in reasons["s3"] and 'names category "Nonsense"' in reasons["s4"]
    with pytest.raises(ValueError, match="at least one category"):
        judge_trace(load_trace(TRACE), ask, [])


def test_the_scores_count_locations_joint_matches_and_categories():
    gold = [
        TrailAnnotation(
            trace_id="a", errors=[error("s1", "Hallucination"), error("s2", "Formatting")]
        ),
        TrailAnnotation(trace_id="b", errors=[error("s9", "Tool Selection")]),
    ]
    predicted = [
        TrailPrediction(
            trace_id="a", errors=[error("s1", "Hallucination"), error("s2", "Tool Selection")]
        ),
        TrailPrediction(trace_id="b", errors=[error("s8", "Tool Selection")]),
        TrailPrediction(trace_id="zz"),
    ]
    score = score_trail(gold, predicted)
    assert score.gold_errors == 3 and score.predicted_errors == 3
    assert score.location_accuracy == pytest.approx(2 / 3)
    assert score.joint_accuracy == pytest.approx(1 / 3)
    by = {item.category: item for item in score.by_category}
    assert by["Hallucination"].f1 == 1.0 and by["Formatting"].f1 == 0.0
    assert by["Tool Selection"].true_positives == 1 and by["Tool Selection"].false_positives == 1
    assert score.category_f1_weighted == pytest.approx((1.0 + 0.0 + 2 / 3) / 3)
    assert score.unannotated_predictions == ["zz"]


def test_a_trace_with_no_prediction_scores_zero_and_no_gold_scores_none():
    gold = [TrailAnnotation(trace_id="a", errors=[error("s1", "Hallucination")])]
    score = score_trail(gold, [])
    assert score.location_accuracy == 0.0 and score.category_f1_weighted == 0.0
    empty = score_trail([TrailAnnotation(trace_id="a")], [])
    assert empty.location_accuracy is None and empty.category_f1_weighted is None


def test_the_command_line_scores_what_it_judged(tmp_path):
    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "tr1.json").write_text(
        json.dumps(
            {"trace_id": "tr1", "errors": [{"category": "Hallucination", "location": "s2"}]}
        ),
        encoding="utf-8",
    )
    prediction = TrailPrediction(trace_id="tr1", errors=[error("s2", "Hallucination")])
    (tmp_path / "pred.json").write_text(json.dumps([prediction.model_dump()]), encoding="utf-8")
    done = cli("score-trail", gold, tmp_path / "pred.json")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["joint_accuracy"] == 1.0


def test_a_recorded_run_reads_as_a_trace_of_turns_and_calls(tmp_path):
    services, _document = exported(tmp_path)
    trace = run_trace(services.run_root, "t1")
    ids = [item.span_id for item in trace.spans]
    assert trace.trace_id == "t1" and "turn-1" in ids and "call-c1" in ids
    assert trace.spans[0].parent_id is None and trace.spans[1].parent_id == ids[0]
    call = next(item for item in trace.spans if item.span_id == "call-c1")
    assert call.attributes["tool.name"] == "write_draft"
    prediction = judge_trace(trace, lambda _prompt: '{"errors": []}', CATEGORIES)
    assert prediction.errors == [] and prediction.failures == []
