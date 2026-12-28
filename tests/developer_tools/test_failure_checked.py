import json

from benchmarks.trace_elephant.checked import FAILED, LOOK, read_claim, second_question

CLAIM = {
    "turn": 2,
    "mistake": "It took a guess for a fact.",
    "wrong_text": "probably 40",
    "should_have": "Open the page.",
    "result_text": "40",
    "evidence": [{"turn": 1, "text": "How many are there", "shows": "the task"}],
}


def test_a_claim_is_read_out_of_the_text_around_it():
    claim = read_claim(f"```json\n{json.dumps(CLAIM)}\n```")
    assert claim is not None and claim.turn == 2 and claim.evidence[0].turn == 1
    assert read_claim("no object") is None and read_claim('{"turn": 0}') is None


def test_the_two_second_tries_differ_only_in_what_did_not_hold():
    claim = read_claim(json.dumps(CLAIM))
    told = second_question("ASKED", claim, "- first: turn 1 had written them")
    plain = second_question("ASKED", claim, None)
    failed = FAILED.format(feedback="- first: turn 1 had written them")
    assert told.replace(failed, LOOK) == plain and "turn 1 had written them" not in plain
