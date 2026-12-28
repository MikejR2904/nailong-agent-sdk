import json

from benchmarks.blame_replay.long_runs import (
    REDRAWS,
    Purse,
    by_halves,
    collect,
    compare,
    reading_often,
    redrawing,
    turn_by_turn,
    turn_in,
)
from benchmarks.blame_replay.long_tasks import make_long_tasks
from tests.support.agents import arun


def worked(job, slips=None):
    found = {}
    for number in range(1, job.steps + 1):
        found[number] = (slips or {}).get(number) or job.right(number, found)
    return found


def test_the_origin_is_the_turn_after_which_the_plan_is_lost():
    job = make_long_tasks(1, seed=3)[0]
    assert job.origin(worked(job)) is None and job.slips(worked(job)) == []
    slips = {2: {"figure": 1}, 7: {"gain": 999}, 12: {"count": 50, "area": 600}}
    found = worked(job, slips)
    assert job.origin(found) == 7 and job.slips(found) == [2, 7, 12]
    assert job.origin(worked(job, {2: {"figure": 1}})) is None


def test_the_reading_methods_follow_what_the_model_says():
    job = make_long_tasks(1, seed=3)[0]
    found = worked(job, {7: {"gain": 999}})
    said = iter([4, 7, 7])
    assert reading_often(job, found, lambda _: json.dumps({"turn": next(said)})) == 7
    assert turn_by_turn(job, found, lambda q: json.dumps({"mistake": "Did turn 7 " in q})) == 7

    def half(question):
        first, middle = question.split("first half, turns ")[1].split(",")[0].split(" to ")
        return json.dumps({"half": "first" if int(first) <= 7 <= int(middle) else "second"})

    assert by_halves(job, found, half) == 7
    assert turn_in(job, '{"turn": 19}') is None and turn_in(job, "no") is None


def test_redrawing_names_the_last_turn_where_it_helps():
    job = make_long_tasks(1, seed=3)[0]
    found = worked(job, {7: {"gain": 999}})
    told = redrawing(job, found, Purse(None, 0, 0).ask("reading", job))
    assert told["redrawing every turn"] == 7
    assert told["redrawn passed"][7] == REDRAWS and told["redrawn passed"][8] == 0


def test_a_slip_of_the_stand_in_is_found_through_the_real_runtime(tmp_path):
    job = make_long_tasks(4, seed=5)[3]
    purse = Purse(tmp_path, 0, 0)
    assert arun(collect(job, tmp_path, purse))["origin"] is not None
    row = arun(compare(job, tmp_path, purse))
    assert row["replay"] == row["origin"], row["summary"]
