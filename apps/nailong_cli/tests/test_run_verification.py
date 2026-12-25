from __future__ import annotations

from tests.conftest import call, final, run_cli

BYPASS = ["--permission-mode", "bypass", "--allow-unsandboxed"]
WRITE = call("write_file", path="notes.txt", content="first draft")


def session(project, home, lines, *turns):
    _, out, err, _ = run_cli(project, home, BYPASS, *turns, lines=lines, interactive=True)
    return out + err


def test_verify_checks_the_latest_run_including_the_file_it_wrote(project, home):
    out = session(project, home, "Write it\n/verify\n/exit\n", WRITE, final())
    assert "chain intact" in out
    assert "check(s) passed" in out and "FAILED" not in out
    assert "assurance: local" in out and "a process running as you" in out


def test_verify_reports_a_file_changed_after_the_run_wrote_it(project, home):
    session(project, home, "Write it\n/exit\n", WRITE, final())
    (project / "notes.txt").write_text("changed by hand", encoding="utf-8")
    out = session(project, home, "/verify\n/exit\n")
    assert "check(s) FAILED" in out
    assert "deliverables: 1 of 1 file(s) differ" in out and '"notes.txt"' in out


def test_verify_refuses_a_run_that_was_never_recorded(project, home):
    out = session(project, home, "Say hi\n/verify nobody-123\n/exit\n", final())
    assert 'No run "nobody-123" has a record or a checkpoint' in out
    assert "check(s) passed" not in out


def test_verify_runs_checks_each_recent_run(project, home):
    out = session(project, home, "One\nTwo\n/verify runs\n/exit\n", final("a"), final("b"))
    assert "2 of 2 recent run(s) passed." in out


def test_verify_with_no_run_yet_says_so(project, home):
    out = session(project, home, "/verify\n/exit\n")
    assert "no run to check yet." in out


def erase_run_but_keep_its_checkpoints(project):
    import sqlite3

    workspace = project / ".nailong" / "workspace"
    database = sqlite3.connect(workspace / ".agent-telemetry" / "telemetry.sqlite3")
    run_id = database.execute("SELECT run_id FROM events LIMIT 1").fetchone()[0]
    database.execute("DELETE FROM events WHERE run_id = ?", (run_id,))
    database.commit()
    database.close()
    for path in (workspace / ".agent-audit-logs").glob(f"{run_id}*"):
        path.unlink()
    return run_id


def test_verify_names_a_run_whose_record_was_erased_but_whose_checkpoint_remains(project, home):
    session(project, home, "Say hi\n/exit\n", final())
    run_id = erase_run_but_keep_its_checkpoints(project)
    out = session(project, home, "/verify runs\n/exit\n")
    assert f"run {run_id}: has a checkpoint but its record is gone" in out
    assert "was truncated after it was checkpointed" in out


def database_of(project):
    import sqlite3

    path = project / ".nailong" / "workspace" / ".agent-telemetry" / "telemetry.sqlite3"
    return sqlite3.connect(path)


def cut_newest_events(project, position, count):
    database = database_of(project)
    runs = [
        row[0]
        for row in database.execute(
            "SELECT run_id FROM events GROUP BY run_id ORDER BY MIN(rowid) ASC"
        )
    ]
    run_id = runs[position]
    database.execute(
        "DELETE FROM events WHERE run_id = ? AND sequence > "
        "(SELECT MAX(sequence) FROM events WHERE run_id = ?) - ?",
        (run_id, run_id, count),
    )
    database.commit()
    database.close()
    return run_id


def test_verify_runs_fails_a_run_whose_ending_was_cut_off(project, home):
    session(project, home, "One\nTwo\n/exit\n", final("a"), final("b"))
    run_id = cut_newest_events(project, 0, 6)
    out = session(project, home, "/verify runs\n/exit\n")
    assert f"run {run_id} (no end recorded" in out and "FAILED" in out
    assert "was truncated after it was checkpointed" in out
    assert "1 of 2 recent run(s) passed." in out


def test_plain_verify_names_an_earlier_run_with_no_recorded_end(project, home):
    session(project, home, "One\nTwo\n/exit\n", final("a"), final("b"))
    run_id = cut_newest_events(project, 0, 6)
    out = session(project, home, "/verify\n/exit\n")
    assert "1 other run(s) were not checked; /verify runs checks the recent ones." in out
    assert f"run {run_id} (no end recorded" in out


def test_verify_names_a_run_whose_events_and_checkpoints_are_gone_but_not_its_transcript(
    project, home
):
    session(project, home, "Say hi\n/exit\n", final())
    database = database_of(project)
    run_id = database.execute("SELECT run_id FROM events LIMIT 1").fetchone()[0]
    database.execute("DELETE FROM events")
    database.commit()
    database.close()
    for path in anchors(run_id):
        path.unlink()
    out = session(project, home, "/verify runs\n/exit\n")
    assert f"run {run_id}: has an audit transcript but its events are gone" in out


def anchors(run_id):
    import os
    from pathlib import Path

    found = list(Path(os.environ["NAILONG_ANCHOR_HOME"]).rglob(f"{run_id}*.checkpoints.jsonl"))
    assert found
    return found


def test_verify_says_what_the_local_checkpoints_cannot_catch(project, home):
    out = session(project, home, "Say hi\n/verify\n/exit\n", final())
    assert "assurance: local - checkpoints are kept on this machine" in out
    assert "nothing then lists the run as missing" in out
    assert "backdating" in out


def test_verify_does_not_call_a_run_removed_by_retention_a_loss(project, home):
    turns = "".join(f"Turn {number}\n" for number in range(4))
    lines = turns + "/cleanup 0.0000001\ny\n/verify runs\n/exit\n"
    out = session(project, home, lines, *[final("hi")] * 4)
    assert "Removed " in out
    assert "1 run(s) were removed by retention" in out and "FAILED" not in out
    assert "record is gone" not in out
