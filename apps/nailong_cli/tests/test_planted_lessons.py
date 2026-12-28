import asyncio
import sys
from pathlib import Path

REPOSITORY = str(Path(__file__).resolve().parents[3])
sys.path.append(REPOSITORY)
try:
    from benchmarks.learning import planted
finally:
    sys.path.remove(REPOSITORY)


def test_the_planted_lessons_give_every_signal_a_known_truth(monkeypatch):
    monkeypatch.setattr(planted, "TRIALS", 1)
    found = asyncio.run(planted.measure(repeats=(3,)))
    assert len(found["rows"]) == len(planted.LESSONS) * len(planted.READERS)
    assert all(row["shown"] for row in found["rows"])
    harmful = {row["lesson"] for row in found["rows"] if row["it caused mistakes"]}
    assert harmful == {"wrong", "too narrow", "outdated"}
    quiet = [r for r in found["rows"] if r["reader"] == "follows it in its own words"]
    assert not any(row["words came back"] or row["declared"] for row in quiet)
