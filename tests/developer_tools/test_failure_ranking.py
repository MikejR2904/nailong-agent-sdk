"""The parts that learn from two sets of labelled failures, on small made-up runs."""

from __future__ import annotations

import json
import math

import pytest

from benchmarks.trace_elephant import lean
from benchmarks.trace_elephant.ask import Asker, LimitReached
from benchmarks.trace_elephant.both_sets import fit, parts
from benchmarks.trace_elephant.picker import question, read, together, verdict
from benchmarks.trace_elephant.records import Label, Turn
from benchmarks.trace_elephant.signs import signs
from benchmarks.trace_elephant.whowhen import convert


def _ledger(progress: str, speaker: str) -> str:
    return json.dumps(
        {
            "is_request_satisfied": {"reason": "", "answer": False},
            "is_progress_being_made": {"reason": "", "answer": progress == "yes"},
            "next_speaker": {"reason": "", "answer": speaker},
        }
    )


def _run() -> list[Turn]:
    said = [_ledger("yes", "WebSurfer"), "I assume it is 12", _ledger("no", "Coder")]
    shown = [["the task"], ["the task", said[0]], ["the task", said[0], said[1], "404 not found"]]
    agents = ["Orchestrator", "WebSurfer", "Orchestrator"]
    return [
        Turn(number, agent, texts, text, [])
        for number, (agent, texts, text) in enumerate(zip(agents, shown, said, strict=True), 1)
    ]


def _row(name: str, dataset: str, asked: str, step: int) -> dict:
    label = Label("captain-x", name, "A", step, "", None, 3)
    described = [{"plain": 1.0}, {"plain": 1.0, "odd": 1.0}, {"plain": 1.0, "end": 1.0}]
    return {"label": label, "dataset": dataset, "question": asked, "features": described}


def test_a_message_of_the_terminal_is_shown_and_is_no_step():
    history = [
        {"role": "human", "content": "q"},
        {"role": "Orchestrator (thought)", "content": "plan"},
        {"role": "user", "name": "Computer_terminal", "content": "exitcode: 1"},
        {"role": "assistant", "name": "Coder", "content": "again"},
    ]
    run = {"question": "q", "history": history, "mistake_agent": "Coder", "mistake_step": "3"}
    about, steps = convert(run)
    assert [step["agent_name"] for step in steps] == ["Orchestrator", "Coder"]
    assert about["mistake_step"] == 2
    assert steps[1]["input"]["messages"][-1]["content"] == "exitcode: 1"
    assert convert(run | {"mistake_step": "2"})[0]["mistake_step"] == 0


def test_signs_say_what_kind_of_turn_it_was_and_what_came_back():
    rows = signs(_run(), "the task")
    assert rows[0]["k ledger"] == 1.0 and rows[0]["L then noprog"] == 1.0
    assert rows[1]["said assume"] == 1.0 and rows[1]["got notfound"] == 1.0
    assert rows[2]["L first noprog"] == 1.0 and "L noprog" not in rows[0]


def test_the_set_being_scored_counts_more_than_the_other():
    rows = [_row(f"t{i}", "TraceElephant", f"q{i}", 2) for i in range(6)]
    rows += [_row(f"w{i}", "Who&When", f"r{i}", 3) for i in range(6)]
    assert fit(rows, "TraceElephant").pick(rows[0]["features"]) == 2
    assert fit(rows, "Who&When").pick(rows[0]["features"]) == 3


def test_no_question_is_both_learned_from_and_scored():
    rows = [_row(f"t{i}", "TraceElephant", f"q{i % 4}", 2) for i in range(8)]
    rows += [_row(f"w{i}", "Who&When", f"q{i}", 2) for i in range(8)]
    jobs = parts(rows, "TraceElephant")
    assert sum(len(asked) for _, asked, _ in jobs) == 8
    for known, asked, _ in jobs:
        assert not {row["question"] for row in known} & {row["question"] for row in asked}


def test_the_question_holds_the_candidates_and_the_answer_only_when_given():
    asked = question(_run(), [1, 2], "the task")
    assert "CORRECT ANSWER" not in asked and "candidate turn (1, 2)" in asked
    assert "--- turn 2, WebSurfer" in asked and "RESULT: 404 not found" in asked
    assert "CORRECT ANSWER\n42" in question(_run(), [1, 2], "the task", "42")


def test_the_model_can_overturn_the_ranker_and_silence_cannot():
    scores = [math.log(0.5), math.log(0.3), math.log(0.2)]
    given = read('It guessed. {"1": 5, "2": 90, "3": 5}', [1, 2, 3])
    assert given == {1: 5.0, 2: 90.0, 3: 5.0}
    assert verdict(together(scores, given), ["A", "B", "A"]) == (2, "B")
    assert read("no idea", [1, 2, 3]) is None and read('{"1": "x"}', [1]) is None
    assert verdict(together(scores, None), ["A", "B", "A"]) == (1, "A")


def test_the_agent_is_the_one_whose_turns_add_up_to_most():
    scores = [math.log(0.4), math.log(0.35), math.log(0.25)]
    assert verdict(scores, ["A", "B", "B"]) == (1, "B")


def test_an_answer_is_paid_for_once_and_the_limit_holds_over_restarts(tmp_path, monkeypatch):
    sent = []

    def send(self, asked):
        sent.append(asked)
        return {"usage": {"cost": 0.02}, "choices": [{"message": {"content": "yes"}}]}

    monkeypatch.setattr(Asker, "_send", send)
    ledger = tmp_path / "ledger.jsonl"
    assert Asker("m", ledger, 0.03).ask("one") == "yes"
    again = Asker("m", ledger, 0.03)
    assert again.ask("one") == "yes" and sent == ["one"]
    with pytest.raises(LimitReached, match="spent 0.0200 of 0.03 dollars"):
        again.ask("two")
    assert sent == ["one"]


def test_a_long_run_sends_more_candidates_in_the_same_room():
    short, long = _long(10), _long(60)
    few, many = (lean.candidates([0.0] * len(run)) for run in (short, long))
    assert (len(few), len(many)) == (8, 20)
    asked = [lean.question(short, few, "t"), lean.question(long, many, "t")]
    assert asked[0].count("--- turn") == 8 and asked[1].count("--- turn") == 20
    assert "1. A: (in full below)" in asked[1] and "60. A: word" in asked[1]
    assert len(asked[1]) < len(asked[0]) + 60 * (lean.LINE + 20) + 20 * 60


def _long(length: int) -> list[Turn]:
    return [Turn(number, "A", [], "word " * 2_000, []) for number in range(1, length + 1)]
