from __future__ import annotations

import json
import shutil

import pytest
from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.observability.item_status import ItemState, StatusAction
from nailong_agent_sdk.starter import ModelSetup, StatusRecord

from nailong_cli.config import ConfigError, load_config
from nailong_cli.discoveries import DiscoveryStore
from nailong_cli.memory_refs import MemoryIndex
from nailong_cli.run_status import RunStatus
from nailong_cli.wiki import Wiki
from tests.conftest import call, final, run_cli, write_user_config
from tests.test_plan import REQUEST, TEAM_PLAN, draft, task
from tests.test_plan_durability import events_of, journal_of
from tests.test_sdk_features import BASE
from tests.test_task_review import with_script
from tests.test_workflow import Queue

FLAGS = ["--permission-mode", "bypass", "--allow-unsandboxed"]
ASK = f"/plan {REQUEST}\nt\n"
WRITE_PLAN = draft(
    task("write", "worker", produces=["spec"]), task("use", "explorer", needs=["spec"])
)
NO_BAD_FILE = (
    "from pathlib import Path\n"
    "sys.exit(1 if any('BAD' in p.read_text() for p in Path('.').glob('*.txt')) else 0)"
)


class Turns(Queue):
    """One script for the whole session, a turn per model call."""

    def __init__(self, *turns):
        super().__init__()
        self.turns = [ScriptedModel([turn] * 40) for turn in turns]


def session(project, home, lines, *turns):
    setup = ModelSetup(Turns(*turns), "scripted", "scripted-1")
    code, out, err, _ = run_cli(
        project, home, FLAGS, build=lambda *_: setup, lines=lines + "/exit\n", interactive=True
    )
    assert code == 0, out + err
    return out + err, setup.model.calls


def write(text, path="spec.txt"):
    return call("write_file", path=path, content=text)


def publish(claim):
    return call("discovery_publish", topic="reset", claim=claim, evidence=[{"path": "spec.txt"}])


def test_a_rejected_attempt_leaves_no_file_and_its_finding_reads_as_withdrawn(project, home):
    with_script(home, project, NO_BAD_FILE)
    out, calls = session(
        project,
        home,
        ASK + "/verify runs\n/discoveries all\n",
        WRITE_PLAN,
        write("BAD"),
        publish("reset is active high"),
        final("written"),
        write("good"),
        publish("reset is active low"),
        final("written"),
        call("discovery_list", status="all"),
        final("used"),
    )
    assert "Team finished: 2 of 2" in out
    assert (project / "spec.txt").read_text(encoding="utf-8") == "good"
    assert "[withdrawn] reset: reset is active high" in out
    assert "[proposed] reset: reset is active low" in out and "CONFLICT" not in out
    shown = repr(calls[-1].observations)
    assert "DO NOT RELY ON THIS (" in shown and "reset is active low" in shown
    assert "FAILED" not in out and "run team-" in out and "4 of 4 recent run(s) passed" in out
    assert "Copies that could not be deleted" not in out
    found = DiscoveryStore(project / ".nailong" / "discoveries", project).get("d-0001")
    listed, _ = session(project, home, f"/verify {found['producer_run_id']}\n")
    assert "FAILED" not in listed and "check(s) passed" in listed
    state = journal_of(project).load(journal_of(project).ids()[0])
    assert state.finished


def test_rewind_takes_back_what_a_team_added(project, home):
    write_user_config(home, BASE)
    (project / "spec.txt").write_text("before", encoding="utf-8")
    session(
        project, home, ASK + "/rewind 1\ny\n", WRITE_PLAN, write("after"), final("w"), final("u")
    )
    assert (project / "spec.txt").read_text(encoding="utf-8") == "before"


@pytest.mark.parametrize("answer, added", [("y", True), ("n", False)])
def test_undecided_files_are_added_only_when_the_user_says_so(project, home, answer, added):
    with_script(home, project, "sys.exit(2 if item['task'] == 'write' else 0)")
    out, _ = session(
        project, home, ASK + f"{answer}\n", WRITE_PLAN, write("maybe"), final("w"), final("u")
    )
    assert "write is not verified, so its files are not in the project: spec.txt" in out
    assert (project / "spec.txt").exists() is added
    state = journal_of(project).load(journal_of(project).ids()[0])
    assert ("write" in state.committed()) is added and state.finished is added
    assert ("Needs you" in out) is not added


def test_a_plan_with_files_left_out_runs_that_task_again_on_resume(project, home):
    with_script(home, project, "sys.exit(2 if item['task'] == 'write' else 0)")
    session(project, home, ASK + "n\n", WRITE_PLAN, write("maybe"), final("w"), final("u"))
    with_script(home, project, "sys.exit(0)")
    out, _ = session(project, home, "/plan resume\n", write("sure"), final("w"))
    assert (project / "spec.txt").read_text(encoding="utf-8") == "sure"
    assert "use already done in an earlier run: kept" in out


def test_a_verdict_changed_in_the_plan_journal_is_not_believed_on_resume(project, home):
    with_script(home, project, "sys.exit(2)")
    session(
        project,
        home,
        ASK,
        TEAM_PLAN,
        final("notes"),
        {"type": "blocked", "reason": "x"},
        {"type": "blocked", "reason": "x"},
    )
    path, events = events_of(project)
    for event in events:
        if event["event"] == "done":
            event.update(verdict="accepted", checked=True)
    path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
    out, _ = session(project, home, "/plan resume\n")
    assert "seal of line" in out and "Not verified" not in out
    out, _ = session(project, home, "/memory trust\n/plan resume\n", final("brief"))
    assert "Not verified: research, write-up" in out


def test_tasks_can_share_the_project_and_a_large_one_is_named(project, home):
    write_user_config(home, BASE + 'task_files = "shared"\n')
    session(project, home, ASK, WRITE_PLAN, write("BAD"), final("w"), final("u"))
    assert (project / "spec.txt").is_file()
    write_user_config(home, BASE + "task_copy_files = 1\n")
    (project / "other.txt").write_text("o", encoding="utf-8")
    out, _ = session(project, home, ASK, WRITE_PLAN, write("two"), final("w"), final("u"))
    assert "Tasks edit the project directly" in out and "too large to copy" in out
    write_user_config(home, BASE + 'task_files = "elsewhere"\n')
    with pytest.raises(ConfigError, match="task_files must be one of separate, shared"):
        load_config(project, home=home)


@pytest.fixture
def shared(tmp_path):
    root = tmp_path / "proj"
    (root / ".nailong").mkdir(parents=True)
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    status = RunStatus(root / "ws", root / ".nailong" / "status")
    found = DiscoveryStore(root / ".nailong" / "discoveries", root)
    wiki = Wiki(root / ".nailong" / "wiki", root)
    index = MemoryIndex(root, wiki, found)
    wiki.attach(index)
    found.run_status = wiki.run_status = status
    services = AgentRuntimeServices.open(root / "ws")
    yield found, wiki, index, status, services
    status.close()
    services.telemetry.close()
    services.audit_logs.close()


def by_run(monkeypatch, run_id):
    for module in ("discoveries", "wiki", "run_status"):
        monkeypatch.setattr(f"nailong_cli.{module}.producing_run", lambda: run_id)


def withdraw(services, run_id, action=StatusAction.WITHDRAWN):
    state = ItemState.WITHDRAWN if action is StatusAction.WITHDRAWN else ItemState.UNKNOWN
    with StatusRecord(services) as record:
        record.note("t", run_id, state, action, by="host", reason="wrong clock")
    return record.run_id


def test_a_withdrawn_finding_leaves_the_knowledge_until_the_user_accepts_it_again(
    shared, monkeypatch
):
    found, _, _, _, services = shared
    by_run(monkeypatch, "run-1")
    found.publish("clock", "The clock is 10 MHz.", [{"path": "a.py"}])
    found.accept("d-0001", "ok")
    assert "10 MHz" in found.projection()
    withdraw(services, "run-1")
    assert found.projection() == "" and found.listing("accepted") == []
    seen = found.get("d-0001")
    assert (seen["status"], seen["withdrawn_because"]) == ("withdrawn", "wrong clock")
    with pytest.raises(ValueError, match="only the user can accept it now"):
        found.accept("d-0001", "ok", by="main")
    by_run(monkeypatch, "run-2")
    again = found.publish("clock", "The clock is 10 MHz.", [{"path": "a.py"}])
    assert again["id"] == "d-0002"
    found.reject("d-0002", "same as the first")
    by_run(monkeypatch, None)
    found.accept("d-0001", "measured it")
    assert "10 MHz" in found.projection()
    withdraw(services, "run-1", StatusAction.REACHED)
    assert found.get("d-0001")["status"] == "unverified" and found.projection() == ""


def test_a_page_is_withdrawn_with_its_run_or_with_what_it_cites_until_written_again(
    shared, monkeypatch
):
    found, wiki, index, _, services = shared
    by_run(monkeypatch, "run-1")
    found.publish("clock", "The clock is 10 MHz.", [{"path": "a.py"}])
    wiki.write("own", "# Own\nThe clock.", "new")
    by_run(monkeypatch, "run-2")
    wiki.write("cites", "# Cites\nThe clock.", "new", sources=["discovery:d-0001"])
    wiki.write("far", "# Far\nThe clock.", "new", sources=["wiki:cites"])
    wiki.write("clean", "# Clean\nThe clock.", "new", sources=["a.py"])
    assert not wiki.stale_pages()
    withdraw(services, "run-1")
    assert set(wiki.stale_pages()) == {"own", "cites", "far"}
    assert "withdrawn_because" in wiki.read("far") and wiki.read("far")["stale"]
    hits = {hit["page"]: "withdrawn_because" in hit for hit in wiki.search("clock")}
    assert hits == {"own": True, "cites": True, "far": True, "clean": False}
    assert "wrong clock" in index.describe("wiki:own")["withdrawn_because"]
    wiki.write("own", "# Own\nMeasured.", "checked", base_revision=1)
    assert wiki.withdrawn("own") is None


def test_a_withdrawal_outlives_the_record_that_was_cleaned_up(shared):
    found, _, _, status, services = shared
    status.keep(withdraw(services, "run-1"))
    status.close()
    services.telemetry.close()
    shutil.rmtree(services.run_root / ".agent-telemetry")
    assert status.of("run-1").reason == "wrong clock"
    assert status.of("run-2") is None and status.of(None) is None


def test_a_run_that_was_shown_a_finding_is_reached_by_its_withdrawal(shared, monkeypatch):
    found, _, _, status, _ = shared
    by_run(monkeypatch, "run-1")
    found.publish("clock", "The clock is 10 MHz.", [{"path": "a.py"}])
    status.note_read(["run-1"])
    by_run(monkeypatch, "run-2")
    status.note_read(row.get("producer_run_id") for row in found.listing())
    assert status.readers(["run-1"]) == {"run-2"} and status.readers(["run-2"]) == set()
