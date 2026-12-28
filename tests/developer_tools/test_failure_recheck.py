import json

from benchmarks.trace_elephant.recheck import last_standing, named, score, settle, sound
from benchmarks.trace_elephant.records import Turn


def run_of(count):
    return [
        Turn(number, "solver", [f"shown {number}"], f"did {number}", [])
        for number in range(1, count + 1)
    ]


def judge(mistaken):
    """Finds only the turn ``mistaken`` at fault."""

    return lambda question, draw: json.dumps({"mistake": f"did {mistaken}" in question})


def test_a_blame_found_sound_goes_on_to_the_next():
    order = [3, 1, 2]
    tried = settle("add", run_of(3), judge(1), lambda fallen: order[len(fallen)])
    assert tried == [(3, True), (1, False)] and last_standing(tried) == 1


def test_when_every_blame_falls_the_first_stands():
    order = [3, 1, 2, 4]
    tried = settle("add", run_of(4), judge(9), lambda fallen: order[len(fallen)])
    assert len(tried) == 4 and last_standing(tried) == 3
    assert last_standing([]) is None


def test_the_judge_does_not_see_later_turns_and_silence_is_no_verdict():
    seen = []
    assert sound("add", run_of(3)[1], lambda question, _: seen.append(question) or "") is None
    assert "did 2" in seen[0] and "did 3" not in seen[0] and "shown 2" in seen[0]


def test_the_reader_is_told_which_turns_were_found_sound():
    asked = []

    def ask(question, draw):
        asked.append(question)
        return 'It is {"turn": 2}' if draw == 2 else '{"turn": 9}'

    assert named("add", run_of(3), ask, [3]) == 2
    assert "found sound: turn 3" in asked[0]


def test_the_score_counts_what_judging_again_changed():
    rows = [
        {"right": [1], "tried": [(3, True), (1, False)]},
        {"right": [2], "tried": [(2, True), (1, False)]},
        {"right": [2], "tried": [(2, False)]},
    ]
    told = score(rows)
    assert (told["gained"], told["lost"]) == (1, 1)
    assert told["right turn, first blame"] == told["right turn, after judging again"] == 2
    assert told["right blames found sound"] == 1 and told["wrong blames found sound"] == 1
