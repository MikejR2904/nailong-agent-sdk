"""The design that judges every turn and follows mistakes back, on small made-up runs."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.trace_elephant import judged
from benchmarks.trace_elephant.ask import Asker
from benchmarks.trace_elephant.judged import Case, Judgement, first_cause, last_line, links, take
from benchmarks.trace_elephant.signs import Seen


def _seen(said: str, result: str = "", agent: str = "Coder") -> Seen:
    return Seen(agent, said, [], [], [result] if result else [])


def _own(*turns: int, **more: dict[int, int]) -> Judgement:
    return Judgement(dict.fromkeys(turns, "own"), **more)


def test_a_turn_is_linked_to_the_one_that_first_brought_in_its_value():
    seen = [
        _seen("look up task 7", "the page says 1843"),
        _seen("I will check with Ada Lovelace"),
        _seen("Ada Lovelace wrote it in 1843"),
    ]
    assert links(seen, "solve task 7") == [[], [], [1, 2]]


def test_the_first_lasting_mistake_that_leads_to_the_end_is_named():
    used = [[], [], [2], [], [3]]
    assert first_cause(_own(1, 2, 3), used)[0] == 2
    assert first_cause(_own(1, 2, 3, repaired={2: 4}), used)[0] == 3
    assert first_cause(_own(1, relied={5: 1}), used)[0] == 1


def test_the_rule_loosens_only_when_nothing_is_left():
    used = [[], [], [2]]
    assert first_cause(_own(1), used) == (1, "wrong by itself, not repaired")
    assert first_cause(_own(1, repaired={1: 2}), used) == (1, "wrong by itself")
    assert first_cause(Judgement({1: "sound", 2: "harmless"}), used)[0] is None


def test_only_turns_of_the_window_and_links_that_run_forward_are_taken():
    judgement = Judgement()
    given = {
        "verdicts": {"3": "own", "turn 4": "inherited", "9": "own", "5": "odd"},
        "from": {"4": 3, "3": 4},
        "repaired": {"3": 5, "5": 3, "4": 9},
    }
    take(judgement, given, 3, 5)
    assert judgement == Judgement({3: "own", 4: "inherited"}, {4: 3}, {3: 5})


def test_the_last_json_with_the_wanted_name_is_read():
    answer = 'so {"goals": ["a"]} then {"verdicts": {"1": "own"}, "from": {}} {broken'
    assert last_line(answer, "verdicts") == {"verdicts": {"1": "own"}, "from": {}}
    assert last_line(answer, "failure") is None


def test_every_turn_is_in_exactly_one_window():
    assert judged.windows(["x" * 9_000] * 5) == [(1, 2), (3, 4), (5, 5)]
    assert judged.windows(["x"] * 65) == [(1, 30), (31, 60), (61, 65)]
    assert judged.windows(["x" * 50_000]) == [(1, 1)]


def test_a_long_run_carries_its_mistakes_forward_and_never_shows_the_label(tmp_path: Path):
    asked: list[str] = []

    class Fake(Asker):
        def _send(self, question: str) -> dict:
            asked.append(question)
            if "HOW THE RUN ENDED" in question:
                said = '{"failure": "wrong year", "goals": ["find the year"]}'
            elif "TURNS 1 TO 30" in question:
                said = json.dumps({"verdicts": {"2": "own"}, "from": {}, "repaired": {}})
            elif judged.SHORTER in question:
                said = json.dumps({"verdicts": {"31": "inherited"}, "from": {"31": 2}})
            else:
                said = "no line of JSON"
            return {"usage": {"cost": 0.0}, "choices": [{"message": {"content": said}}]}

    case = Case("the task", "1843", [_seen("work")] * 31, [[]] * 31)
    found = judged.judge(case, Fake("m", tmp_path / "ledger.jsonl", 1.0))
    assert found == Judgement({2: "own", 31: "inherited"}, {31: 2})
    assert len(asked) == 4 and "turn 2: own" in asked[-1]
    assert "find the year" in asked[1] and "wrong year" in asked[1]
