import json

from benchmarks.blame_replay.real_model import (
    diagnosis,
    examine_all,
    finding_in,
    json_in,
    perfect,
    summary,
)
from benchmarks.blame_replay.tasks import (
    ASIDE,
    COUNT,
    MISSING,
    PLAN,
    WORST,
    make_tasks,
    read,
    write,
)
from tests.support.agents import arun


def test_every_planted_mistake_spoils_the_plan_and_the_slip_never_does():
    jobs = make_tasks(12)
    assert [job.origin for job in jobs[:6]] == [WORST, WORST, MISSING, MISSING, COUNT, COUNT]
    for job in jobs:
        right = job.right(PLAN)
        assert job.right(PLAN, {job.origin: job.planted(job.origin)}) != right
        assert job.right(PLAN, {ASIDE: job.planted(ASIDE)}) == right
        assert job.planted(ASIDE) != job.right(ASIDE)


def test_a_finding_survives_being_written_and_odd_answers_are_refused():
    finding = {"case": "slow cold", "value": 152}
    assert read(write(finding)) == finding
    assert finding_in(json_in('```{"count": "8.0", "total": 40}```'), ("count", "total")) == {
        "count": 8,
        "total": 40,
    }
    assert finding_in({"count": "about 8"}, ("count",)) is None
    assert finding_in({"total": 3}, ("count",)) is None and json_in("none") is None


def test_a_diagnosis_keeps_only_corrections_that_change_something():
    job = make_tasks(1)[0]
    found = {1: job.right(1), 2: {"figure": 7}}
    said = {"began": 2, "why": "x", "corrected": {"1": job.right(1), "2": {"figure": 9}, "8": {}}}
    kept = diagnosis(job, found, lambda _: json.dumps(said))
    assert kept["began"] == 2 and kept["corrected"] == {2: {"figure": 9}}
    assert diagnosis(job, found, lambda _: "no")["began"] is None


def test_with_a_stand_in_that_blames_the_plan_the_replays_find_the_origin(tmp_path):
    jobs = make_tasks(5)[4:]
    rows = arun(examine_all(jobs, perfect(jobs), tmp_path))
    report = summary(rows)
    assert report["failed as planned"] == report["replay trusted"] == 1, rows
    assert report["origin named by the model alone"] == 0
    assert report["origin after replaying"] == 1
    assert report["origin located without a correction"] == 1
    assert report["harmless slip cleared"] == 1
