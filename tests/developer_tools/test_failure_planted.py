"""Reading runs with one planted error, on small made-up rows."""

from __future__ import annotations

import json

from benchmarks.trace_elephant.planted_score import fit
from benchmarks.trace_elephant.whowhen_pro import Planted, convert


def _read(framework: str, entries: list[dict], answer: dict) -> Planted:
    user = {"kind": "user", "content": "the task"}
    return convert(
        {
            "id": "one",
            "framework": framework,
            "benchmark": "math",
            "task": json.dumps({"query": "the task", "answer": 7}),
            "trajectory": json.dumps([user, *entries, {"kind": "final_answer", "content": "8"}]),
            "ground_truth": json.dumps({"mode": "R.2"} | answer),
        }
    )


def test_the_marks_that_give_the_answer_away_are_never_read():
    secret = {"is_injected": True, "is_replayed": False, "phase": ["injected"], "is_live": True}
    turn = {"agent_id": "a", "role": "Expert", "output": "8"} | secret
    ledger = {"kind": "agent", "agent": "orchestrator", "round": 1, "position": 0, "output": "go"}
    runs = [
        _read(
            "debate",
            [{"kind": "round", "round": 0, "turns": [turn]}],
            {"agents": ["a"], "round": 0},
        ),
        _read(
            "magentic-one",
            [ledger | secret | {"injection_via": "x"}],
            {"agent": "o", "step": "1.0"},
        ),
    ]
    for run in runs:
        assert run.right == {1} and run.truth == "7"
        assert not any(word in repr(run.turns) for word in ("inject", "replay", "live"))


def test_steps_are_counted_as_the_authors_count_them():
    step = {"kind": "action", "reasoning": "sum", "code": "print(8)", "observation": "8"}
    entries = [{"kind": "planning", "plan": "add"}, *(step | {"step_number": at} for at in (1, 2))]
    run = _read("smolagents", entries, {"agent": None, "step": 2})
    assert run.right == {3} and run.turns[2].calls == [("python", "print(8)")]
    assert run.turns[2].shown == ["the task", "add", "sum", "8"]
    said = {"agent_id": "a", "role": "assistant", "output": "x"}
    talk = [said | {"round": at // 2, "position": at % 2} for at in range(4)]
    assert _read("mathchat", talk, {"agent": "a", "round": 1, "position": 1}).right == {3}


def test_a_round_and_a_second_accepted_reading_count_as_right():
    turns = [{"agent_id": name, "role": "Expert", "output": "x"} for name in ("a", "b")]
    entries = [{"kind": "round", "round": at, "turns": turns} for at in (0, 1)]
    assert _read("dylan", entries, {"agents": ["b"], "round": 1}).right == {3, 4}
    chain = [("node_0", "author"), ("node_1", "critic"), ("node_1", "rewriter"), ("out", "sink")]
    entries = [{"agent_id": who, "role": role, "stage": "s", "output": "x"} for who, role in chain]
    other = [{"agent_name": "node_1", "step_coord": "1.1", "mode": "C.3"}]
    answer = {"agent": "node_1", "round": 1, "position": 0, "accepted_predictions": other}
    assert _read("macnet", entries, answer).right == {2, 3}


def test_the_ranker_learns_from_runs_where_more_than_one_turn_is_right():
    rows = [{"plain": 1.0}, {"plain": 1.0, "odd": 1.0}, {"plain": 1.0, "odd": 1.0}]
    ranker = fit([(rows, frozenset({2, 3}))] * 5)
    assert ranker.weights["odd"] > 0 and ranker.pick(rows) in (2, 3)
