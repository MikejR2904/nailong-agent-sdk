import json

import pytest

from benchmarks.safeguards.faults import FAULTS
from benchmarks.safeguards.workload import ALL
from benchmarks.trace_elephant.learned import features, fit
from benchmarks.trace_elephant.records import bring_in, labels, turns
from benchmarks.trace_elephant.rules import signals


def message(role, text):
    return {"role": role, "content": text}


def step(number, agent, shown, said="", call=None):
    calls = [
        {"id": f"c{number}", "function": {"name": name, "arguments": arguments}}
        for name, arguments in ([call] if call else [])
    ]
    answer = {"content": said, "tool_calls": calls or None}
    return {
        "step_id": number,
        "agent_name": agent,
        "input": {"messages": shown},
        "output": {"choices": [{"message": answer}]},
        "tool_logs": None,
    }


@pytest.fixture
def data(tmp_path):
    asked = [message("user", "Which bird is it?")]
    failed = [*asked, message("tool", "Traceback (most recent call last): boom")]
    edit = json.dumps({"command": "create", "path": "/testbed/src/bird.py"})
    steps = [
        step(1, "Surfer", asked, call=("search", '{"q": "bird"}')),
        step(2, "Surfer", failed, call=("editor", edit)),
        step(3, "Surfer", failed, call=("search", '{"q": "bird"}')),
        step(4, "Writer", failed, said="## ANSWER\nA rockhopper\n"),
    ]
    for name, mistake in (("run_a", "4"), ("run_b", "none")):
        folder = tmp_path / "data" / "demo-runs" / name
        folder.mkdir(parents=True)
        about = {"mistake_agent": "Writer", "mistake_step": mistake, "mistake_reason": "SECRET"}
        (folder / "trace_metadata.json").write_text(json.dumps(about), encoding="utf-8")
        (folder / "step_records.json").write_text(json.dumps(steps), encoding="utf-8")
    return tmp_path


def test_a_foreign_run_is_read_back_from_our_records_without_its_label(data):
    [(source, label)], unusable = labels(data / "data")
    assert (label.step, label.agent, unusable) == (4, "Writer", ["run_b"])
    root = data / "records"
    run = turns(root, bring_in(source, root))
    assert [turn.agent for turn in run] == ["Surfer"] * 3 + ["Writer"]
    stored = [path.read_bytes() for path in root.rglob("*") if path.is_file()]
    assert not any(b"SECRET" in content for content in stored)


def test_each_rule_names_the_turn_it_is_about(data):
    [(source, _)], _ = labels(data / "data")
    root = data / "records"
    run_id = bring_in(source, root)
    found = signals(root, run_id, turns(root, run_id))
    assert found == {"ANSWER": 4, "REPEAT": 1, "FAILED": 1, "EDIT": 2}


def test_the_ranker_learns_what_marked_turns_have_in_common(data):
    [(source, _)], _ = labels(data / "data")
    root = data / "records"
    run = turns(root, bring_in(source, root))
    rows = features(run, {"FAILED": 1, "EDIT": 2}, "swe-bench")
    assert rows[1]["EDIT here"] == 1.0 and rows[1]["command create"] == 1.0
    assert rows[3]["answers"] == 1.0 and "answers" not in rows[0]
    assert fit([(rows, 2)] * 3, penalty=0.1).pick(rows) == 2
    assert fit([(rows, 4)] * 3, penalty=0.1).pick(rows) == 4


@pytest.mark.parametrize(
    ("fault", "guard"),
    [
        ("history rewritten and resealed", "anchor"),
        ("source of a wrong value", "model_turns"),
        ("file a command left behind", "command_effects"),
        ("write approved by a model", "approval_rule"),
    ],
)
def test_a_fault_is_found_with_its_safeguard_and_missed_without(tmp_path, fault, guard):
    assert FAULTS[fault](tmp_path / "on", ALL)
    assert FAULTS[fault](tmp_path / "off", ALL.without(guard)) == []
