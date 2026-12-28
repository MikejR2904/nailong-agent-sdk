import json

from benchmarks.trace_elephant.paths import described, examine, make, tally
from benchmarks.trace_elephant.signs import Seen


def case():
    seen = [
        Seen("planner", "Find the report", [], [], ["report-2021 found"]),
        Seen("reader", "I read report-2021 and the total is 41", [], [], []),
        Seen("writer", "The total in report-2021 is 41", [], [], []),
    ]
    return make(seen, [0.1, 0.5, 0.2], "What is the total?", "42")


PATHS = {
    "1": {"wrong": None},
    "2": {"wrong": "41 instead of 42", "from": None, "used_by": [3, 1], "reached_end": True},
    "3": {"wrong": "repeats 41", "from": 2, "used_by": [], "corrected_by": 1},
}


def test_a_path_says_what_was_wrong_who_used_it_and_whether_it_was_put_right():
    lines = described(case(), PATHS).splitlines()
    assert lines[0].startswith("- turn 1 brought in nothing wrong.")
    assert "its own error" in lines[1] and "Relied on by turns 3." in lines[1]
    assert "Never put right. It shaped the end." in lines[1]
    assert "taken over from turn 2" in lines[2] and "Never put right" in lines[2]


def test_the_records_add_who_reused_the_text():
    assert case().reused == {1: [2, 3], 2: [3], 3: []}
    assert "Text reused by turns 2, 3." in described(case(), {})
    assert "turn 2: not judged." in described(case(), {})


def test_both_last_questions_differ_only_in_the_paths():
    asked = []

    def ask(question):
        asked.append(question)
        if "Trace the errors" in question:
            return json.dumps({"paths": PATHS})
        return json.dumps({"1": 0, "2": 90 if "HOW THE ERRORS" in question else 40, "3": 10})

    found = examine(case(), ask)
    assert found["with paths"][2] == 90 and found["without paths"][2] == 40
    assert len(asked) == 3 and asked[1].replace(found["paths"], "") == asked[2]


def test_an_unreadable_answer_is_asked_for_once_more_and_then_left_open():
    asked = []
    found = examine(case(), lambda question: asked.append(question) or "I cannot say")
    assert len(asked) == 6 and not found["traced"]
    assert found["with paths"] is None and found["without paths"] is None


def test_the_tally_counts_gains_and_losses_on_the_same_runs():
    def row(marked, picker, without, with_paths):
        turns = {
            "turn picker": picker,
            "turn without paths": without,
            "turn with paths": with_paths,
        }
        return {"marked": marked} | turns

    told = tally([row(2, 2, 3, 2), row(5, 5, 5, 4), row(7, 1, 7, 7)])
    assert told["right turn"] == {"picker": 2, "without paths": 2, "with paths": 2}
    assert told["within one turn"] == {"picker": 2, "without paths": 3, "with paths": 3}
    assert told["with paths against without paths"] == {"gained": 1, "lost": 1, "by chance": 1.0}
