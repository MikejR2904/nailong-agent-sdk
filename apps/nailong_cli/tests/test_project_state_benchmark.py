import sys
from pathlib import Path

REPOSITORY = str(Path(__file__).resolve().parents[3])
sys.path.append(REPOSITORY)
try:
    from benchmarks.project_state.handover import Job, one
finally:
    sys.path.remove(REPOSITORY)


def test_after_a_kill_a_new_conversation_knows_what_was_done_and_what_is_left(monkeypatch):
    monkeypatch.chdir(REPOSITORY)
    row = one(Job(seed=1, killed=True, others=20), "with")
    assert [name for name, right in row["facts"].items() if not right] == []
    assert row["tokens"] <= 1_600
