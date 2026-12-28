"""The last stage, which compares only the likeliest turns, on small made-up runs."""

from __future__ import annotations

import math

from benchmarks.trace_elephant.closest import closest, question, settle, unsure
from benchmarks.trace_elephant.picker import verdict
from benchmarks.trace_elephant.signs import Seen


def test_only_an_unsure_run_is_compared_and_only_its_first_three_turns():
    scores = [math.log(share) for share in (0.1, 0.3, 0.05, 0.35, 0.2)]
    assert unsure(scores) and closest(scores) == [2, 4, 5]
    assert not unsure([math.log(0.8), math.log(0.2)]) and not unsure([0.0])


def test_the_three_turns_are_shown_in_full_and_the_rest_shortened():
    seen = [Seen("Coder", "word " * 700, [], [], ["result " * 200]) for _ in range(6)]
    asked = question(seen, [2, 4, 5], "the task", "1843")
    assert asked.count("IN FULL") == 3 and asked.count("RESULT:") == 3
    assert "CORRECT ANSWER\n1843" in asked and "turns 2, 4, 5" in asked
    outside, between = (len(asked.split(f"\n{turn}. ")[1].split("\n")[0]) for turn in (1, 3))
    assert outside < 140 < between < 440
    assert "CORRECT ANSWER" not in question(seen, [2, 4, 5], "the task", None)


def test_the_comparison_can_change_the_order_but_not_name_a_fourth_turn():
    scores = [math.log(share) for share in (0.15, 0.3, 0.2, 0.35)]
    agents = ["A", "B", "C", "D"]
    assert verdict(settle(scores, {2: 90.0, 3: 5.0, 4: 5.0}), agents)[0] == 2
    assert settle(scores, {2: 0.0, 3: 0.0, 4: 100.0})[0] == -math.inf
    assert settle(scores, None) == scores == settle(scores, {2: 0.0, 3: 0.0, 4: 0.0})
