import json

import pytest

from benchmarks.blame_replay.long_runs import Purse, collect, findings_of
from benchmarks.blame_replay.long_tasks import STEPS, make_long_tasks
from benchmarks.blame_replay.together import examine, final_turn, prover, score, wrong_turn
from nailong_agent_sdk.developer_tools import ProofVerdict
from nailong_agent_sdk.developer_tools.blame_proof import _verdict, chance_of
from tests.support.agents import arun


def test_the_chance_of_a_lead_is_fishers():
    assert chance_of((4, 4), (0, 4)) == pytest.approx(1 / 70)
    assert chance_of((0, 4), (0, 4)) == 1


@pytest.mark.parametrize(
    ("right", "left", "verdict"),
    [
        ((4, 4), (0, 4), ProofVerdict.PROVEN),
        ((3, 4), (0, 4), None),
        ((5, 12), (0, 12), ProofVerdict.PROVEN),
        ((0, 8), (0, 8), ProofVerdict.REJECTED),
        ((4, 4), (3, 4), ProofVerdict.REJECTED),
        ((3, 12), (0, 12), None),
    ],
)
def test_a_blame_is_settled_only_by_a_clear_difference(right, left, verdict):
    assert _verdict(right, left) is verdict


class Reader(Purse):
    """A reader that first blames ``first`` and names the origin once that is ruled out. The model
    that goes on makes the mistake of ``again`` every time, unless it is put right."""

    def __init__(self, folder, first, again):
        super().__init__(folder, 0, 0)
        self.first, self.again, self.found = first, again, {}

    def ask(self, method, job, effort=""):
        if method in {"run", "again"}:
            sound = super().ask("sound", job)

            def slipping(question):
                if f"\nSTEP {self.again}\n" in question:
                    return json.dumps({"gain": 999})
                return sound(question)

            return slipping

        def read(question):
            turn = job.origin(self.found) if "ruled out" in question else self.first
            if "Look at turn" in question:
                turn = int(question.split("Look at turn ")[1].split(" ")[0])
            return json.dumps({"turn": turn, "corrected": job.right(turn, self.found)})

        return read


def test_the_replays_reject_a_wrong_blame_and_prove_a_mistake_made_every_time(tmp_path):
    job = make_long_tasks(1, seed=3)[0]
    purse = Reader(tmp_path, first=8, again=7)
    assert arun(collect(job, tmp_path, purse))["origin"] == 7
    purse.found = findings_of(tmp_path / "runs" / job.name)
    row = arun(examine(job, tmp_path, purse))
    assert [(item["turn"], item["verdict"]) for item in row["tried"]] == [
        (8, "rejected"),
        (7, "proven"),
    ]
    assert row["tried"][1]["put right"] == (4, 4) and row["tried"][1]["left alone"] == (0, 4)
    assert row["wrong blame"]["verdict"] == "rejected"
    told = score([row])
    assert told["reader alone right"] == 0 and told["together right"] == 1
    assert told["proven and right"] == told["proven"] == 1


def test_a_blame_that_was_not_settled_still_counts_as_the_guess():
    assert final_turn([]) is None
    assert final_turn([{"turn": 3, "verdict": "unknown"}]) == 3
    assert final_turn([{"turn": 3, "verdict": "rejected"}, {"turn": 5, "verdict": "unknown"}]) == 5
    assert final_turn([{"turn": 3, "verdict": "rejected"}, {"turn": 5, "verdict": "rejected"}]) == 3


def test_a_wrong_blame_is_never_the_origin():
    for job in make_long_tasks(6, seed=3):
        for origin in range(1, STEPS + 1):
            assert wrong_turn(job, origin) != origin


def test_a_correction_the_turn_could_not_have_known_is_not_tested(tmp_path):
    job = make_long_tasks(1, seed=3)[0]
    purse = Reader(tmp_path, first=8, again=7)
    arun(collect(job, tmp_path, purse))
    found, _, prove = arun(prover(job, tmp_path, purse))
    sound = {}
    for number in range(1, 9):
        sound[number] = job.right(number, sound)
    fooled = arun(prove(8, sound[8]))
    assert fooled.verdict is ProofVerdict.PROVEN
    guarded = arun(prove(8, sound[8], [job.right(8, found)]))
    assert guarded.verdict is ProofVerdict.UNKNOWN and guarded.put_right == (0, 0)
    assert "does not give this correction" in guarded.summary
