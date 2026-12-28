import json
from types import SimpleNamespace

from benchmarks.blame_replay.long_tasks import make_long_tasks, tasks_of
from benchmarks.blame_replay.method import judged, score, settle
from nailong_agent_sdk.developer_tools import ProofVerdict
from tests.support.agents import arun


def failed_run():
    job, found = make_long_tasks(1, seed=3)[0], {}
    for number in range(1, job.steps + 1):
        found[number] = {"gain": 999} if number == 7 else job.right(number, found)
    return job, found


def reader(job, found, turns):
    """Names ``turns`` one after the other, each with a finding that differs from the run's."""

    left = iter(turns)

    def ask(question):
        turn = next(left)
        said = job.right(turn, found)
        return json.dumps({"turn": turn, "corrected": said if said != found[turn] else wrong(said)})

    return ask


def wrong(finding):
    return {name: value + 1 if isinstance(value, int) else value for name, value in finding.items()}


def careful(job, found):
    """Does a step rightly, and sees which of two findings is right."""

    def ask(question):
        number = int(question.split("\nSTEP ")[1].split("\n")[0])
        right = job.right(number, found)
        if "\nA: " in question:
            first = json.loads(question.split("\nA: ")[1].split("\n")[0])
            return json.dumps({"right": "A" if first == right else "B"})
        return json.dumps(right)

    return ask


def proves(origin):
    async def prove(turn, finding, redone=None):
        verdict = ProofVerdict.PROVEN if turn == origin else ProofVerdict.REJECTED
        return SimpleNamespace(verdict=verdict, put_right=(4, 4), left_alone=(0, 4))

    return prove


def test_a_wrong_blame_falls_and_the_reader_finds_the_origin_the_next_time():
    job, found = failed_run()
    ask = careful(job, found)
    tried = arun(settle(job, found, reader(job, found, [8, 7]), ask, proves(7)))
    assert [(row["turn"], row["verdict"], row["by"]) for row in tried] == [
        (8, "rejected", "redoing"),
        (7, "proven", "replaying"),
    ]


def test_a_right_blame_survives_a_model_that_repeats_the_mistake():
    job, found = failed_run()

    def stubborn(question):
        return careful(job, found)(question) if "\nA: " in question else json.dumps(found[7])

    assert judged(job, found, 7, job.right(7, found), stubborn) == 3
    tried = arun(settle(job, found, reader(job, found, [7]), stubborn, proves(7)))
    assert tried[-1]["verdict"] == "proven" and tried[-1]["votes for the reader"] == 3


def test_the_score_compares_the_first_answer_with_the_last():
    row = {
        "origin": 7,
        "method": 7,
        "reading with long thought": 8,
        "reading three times": 7,
        "turn by turn": None,
        "tried": [{"turn": 8, "verdict": "rejected"}, {"turn": 7, "verdict": "proven"}],
    }
    told = score([row])
    assert told["right turn"]["method"] == 1
    assert told["right turn"]["reading with long thought"] == 0
    assert told["proven and right"] == told["blames that fell"] == 1
    assert told["right blames that fell"] == 0


def test_longer_tasks_have_more_steps_and_the_old_ones_stay_the_same():
    assert tasks_of("7", 2) == make_long_tasks(2, seed=7)
    longer = tasks_of("12x8", 1)[0]
    assert longer.steps == 34 and longer.kind(34) == "plan" and longer.kind(29) == "delay"
