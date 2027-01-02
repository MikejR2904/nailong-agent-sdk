import json

import pytest
from nailong_agent_sdk.foundations.contracts import ToolExecutionResult
from nailong_agent_sdk.starter import ToolEvent, WorkRecord

from nailong_cli.journal import JournalChanged
from nailong_cli.project_state import ProjectState
from nailong_cli.run_status import Withdrawal
from tests.conftest import call, final, in_order, run_cli, tool_names

LINES = "\n/exit\n"


class Status:
    def __init__(self, *bad):
        self.bad = bad
        self.given = []

    def of(self, run):
        return Withdrawal("withdrawn", "it was wrong", "e-1") if run in self.bad else None

    def note_given(self, run, producers, *, shown=()):
        self.given.append((run, tuple(producers), tuple(shown)))


class Kept(ProjectState):
    """The state of one project, with the conversation of now settable."""

    def __init__(self, project, here="monday", **more):
        self.here = here
        super().__init__(project / ".state", project, session=lambda: self.here, **more)


def todo(text, status="pending"):
    return {"content": text, "status": status}


def work(files=(), **commands):
    rows = [{"command": name, "exit_code": code, "ended": ""} for name, code in commands.items()]
    return WorkRecord.of({"files_changed": list(files), "commands": rows})


def test_what_an_agent_proposes_counts_only_when_a_person_accepts_it(project):
    kept = Kept(project)
    made = kept.propose("decision", "Use a ring bus.", "lower latency")
    assert made["status"] == "proposed" and kept.agreed() == ""
    assert "decisions" not in kept.view().given and kept.view().given["proposed"]
    with pytest.raises(ValueError, match="only a person decides"):
        kept.settle(made["id"], "done")
    kept.decide(made["id"], "accepted")
    assert kept.view().given["decisions"][0]["text"] == "Use a ring bus."
    assert "ring bus" in kept.agreed()
    assert kept.propose("decision", "use a RING bus")["id"] == made["id"]


def test_a_rejected_decision_is_not_proposed_again_and_an_accepted_one_can_be_replaced(project):
    kept = Kept(project)
    first = kept.propose("decision", "Use a mesh")
    kept.decide(first["id"], "rejected", "too large")
    with pytest.raises(ValueError, match="too large"):
        kept.propose("decision", "use a mesh")
    old = kept.propose("decision", "Use a ring", by="person")
    with pytest.raises(ValueError, match="only an accepted"):
        kept.propose("decision", "Use a bus", replaces=first["id"])
    new = kept.propose("decision", "Use a bus", replaces=old["id"])
    assert kept.get(old["id"])["status"] == "accepted"
    kept.decide(new["id"], "accepted")
    assert kept.get(old["id"])["status"] == "replaced"


def test_tasks_go_on_in_another_conversation_by_their_words(project):
    kept = Kept(project)
    kept.tasks([todo("Write the fifo", "completed"), todo("Test the arbiter", "in_progress")])
    kept.here = "tuesday"
    left = kept.view().given["tasks_left"]
    assert [(row["text"], row["status"]) for row in left] == [("Test the arbiter", "in_progress")]
    kept.tasks([todo("test the  arbiter", "completed")])
    assert "tasks_left" not in kept.view().given
    assert len(kept.entries()) == 2


def test_a_task_that_a_later_list_lacks_is_left_out_and_still_found(project):
    kept = Kept(project)
    kept.tasks([todo("Port the driver"), todo("Draw the logo")])
    kept.tasks([todo("Draw the logo")])
    assert [row["text"] for row in kept.view().given["tasks_left"]] == ["Draw the logo"]
    assert kept.lookup("driver")["entries"][0]["status"] == "left out"
    kept.here = "tuesday"
    kept.tasks([todo("Something else")])
    assert len(kept.view().given["tasks_left"]) == 2


def test_files_are_held_against_what_is_there_now(project):
    kept = Kept(project)
    for name in ("same.v", "edited.v", "lost.v"):
        (project / name).write_text("one")
    kept.began("r1", "write them")
    kept.ended("r1", "completed", work(["same.v", "edited.v", "lost.v", "gone.v (deleted)"]))
    (project / "edited.v").write_text("two, longer")
    (project / "lost.v").unlink()
    assert kept.view().given["files"] == [
        "same.v (as written)",
        "edited.v (changed since)",
        "lost.v (missing now)",
        "gone.v (deleted)",
    ]


def test_an_entry_says_when_a_file_it_rests_on_changed(project):
    kept = Kept(project)
    (project / "spec.md").write_text("8 ports")
    with pytest.raises(ValueError, match="Not a file of this project: nothing.md"):
        kept.propose("decision", "x", files=["nothing.md"])
    made = kept.propose("decision", "Eight ports", files=["spec.md"], by="person")
    (project / "spec.md").write_text("16 ports now")
    assert "spec.md" in kept.view().given["decisions"][0]["check_again"]
    kept.decide(made["id"], "accepted", "still right")
    assert "check_again" not in kept.view().given["decisions"][0]


def test_what_was_withdrawn_is_marked_and_its_finished_task_is_open_again(project, monkeypatch):
    monkeypatch.setattr("nailong_cli.project_state.producing_run", lambda: "bad")
    status = Status()
    kept = Kept(project, status=status)
    made = kept.propose("decision", "Clock at 200 MHz")
    kept.decide(made["id"], "accepted")
    kept.tasks([todo("Close timing", "completed")])
    assert "tasks_left" not in kept.view().given
    status.bad = ("bad",)
    given = kept.view().given
    assert given["decisions"][0]["text"].startswith("DO NOT RELY ON THIS (withdrawn: it was wrong)")
    assert "its result was withdrawn" in given["tasks_left"][0]["status"]
    assert kept.agreed() == ""
    kept.decide(made["id"], "accepted", "measured again")
    assert kept.view().given["decisions"][0]["text"] == "Clock at 200 MHz"


def test_a_failed_command_stays_until_it_passes_in_any_conversation(project):
    kept = Kept(project)
    kept.began("r1", "test")
    kept.ended("r1", "completed", work(**{"pytest -q": 1}))
    assert "pytest -q" in kept.view().given["still_failing"][0]
    kept.here = "tuesday"
    kept.began("r2", "fix")
    kept.ended("r2", "completed", work(**{"pytest -q": 0}))
    assert "still_failing" not in kept.view().given


def test_a_turn_without_an_end_is_cut_off_once_its_program_is_gone(project, monkeypatch):
    kept = Kept(project)
    kept.began("r1", "build it all")
    kept.here = "tuesday"
    assert "may still be running" in kept.view().given["turns_cut_off"][0]["ended"]
    assert kept.catch_up(lambda run: work()) == []
    monkeypatch.setattr("nailong_cli.project_state.pid_alive", lambda pid: False)
    (project / "half.v").write_text("half")
    assert kept.catch_up(lambda run: work(["half.v"])) == ["r1"]
    given = kept.view().given
    assert given["turns_cut_off"][0]["asked"] == "build it all"
    assert given["files"][0].startswith("half.v (written by a turn that was cut off")
    assert kept.catch_up(lambda run: work()) == []


def test_a_file_edited_after_its_turn_was_cut_off_is_not_taken_for_the_turns_own(project):
    kept = Kept(project)
    done = ToolExecutionResult(status="succeeded", output={})
    kept.began("r1", "write")
    for name in ("mine.v", "edited.v"):
        (project / name).write_text("// one")
        kept.after_tool(ToolEvent("write_file", {"path": name}, 1, done))
    (project / "edited.v").write_text("// by a person")
    kept.ended("r1", "cut off", work())
    assert kept.view().given["files"] == ["mine.v (as written)", "edited.v (changed since)"]


def test_a_large_state_keeps_to_its_room_and_gives_what_the_message_is_about(project):
    kept = Kept(project, room=900)
    wanted = kept.propose("decision", "The crossbar arbiter is round robin", by="person")
    for number in range(40):
        kept.propose("decision", f"Option {number} is set to " + "on and off " * 20, by="person")
    kept.tasks([todo("Test the arbiter")])
    view = kept.view("change the crossbar arbiter")
    assert view.tokens <= 900
    assert wanted["id"] in view.idents and view.given["tasks_left"]
    shown = len(view.given["decisions"])
    assert view.given["left_out"]["decisions"] == 41 - shown > 0
    assert kept.lookup("option 13")["entries"][0]["text"].startswith("Option 13 ")


def test_a_state_someone_else_changed_is_not_used_and_does_not_stop_the_work(project):
    said = []
    kept = Kept(project, say=said.append)
    kept.propose("goal", "Tape out", by="person")
    path = kept.journal.path
    path.write_text(path.read_text().replace("Tape out", "Give up"))
    assert kept.view().given == {}
    kept.quietly(lambda: kept.tasks([todo("x")]))
    assert "was not updated" in said[0]
    with pytest.raises(JournalChanged):
        kept.propose("goal", "x")


def given_to(model_call):
    return model_call.task.input.get("project_now", {})


def test_a_new_conversation_goes_on_where_the_last_one_stopped(project, home):
    first = in_order(
        call("todo_write", items=[todo("Write a.txt", "completed"), todo("Write b.txt")]),
        call("write_file", path="a.txt", content="x"),
        call("project_propose", kind="decision", text="Names are lower case"),
        call("notes_write", title="plan", text="b is next"),
        final("Half done."),
    )
    lines = "Build both\n/state accept p-0003\n/state goal Two files\n/state" + LINES
    argv = ["-n", "monday", "--permission-mode", "accept-edits"]
    code, out, err, _ = run_cli(project, home, argv, build=first, lines=lines, interactive=True)
    assert code == 0, err
    assert "Proposed decision: Names are lower case  (/state accept p-0003" in out
    assert "p-0003 is accepted now" in out and "a.txt: as written" in out
    (project / "a.txt").write_text("changed by hand")
    second = in_order(final("ok"))
    run_cli(project, home, [], build=second, lines="Go on" + LINES, interactive=True)
    given = given_to(second.setup.model.calls[0])
    assert given["goals"][0]["text"] == "Two files"
    assert given["decisions"][0]["text"] == "Names are lower case"
    assert given["tasks_left"] == [{"id": "p-0002", "text": "Write b.txt", "status": "pending"}]
    assert given["files"] == ["a.txt (changed since)"]
    assert "note (notes_read): plan" in given["open_elsewhere"]
    assert given["last_turns"][0]["conversation"] == "monday"
    assert "project_state_read" in tool_names(second.setup.model.calls[0])


def test_it_can_be_turned_off_and_an_empty_one_takes_no_room(project, home):
    build = in_order(final("ok"))
    run_cli(project, home, [], build=build, lines="Hi" + LINES, interactive=True)
    assert "project_now" not in build.setup.model.calls[0].task.input
    path = project / ".nailong" / "config.toml"
    path.write_text("project_state_tokens = 0\n" + path.read_text())
    build = in_order(call("todo_write", items=[todo("x")]), final("ok"))
    run_cli(project, home, [], build=build, lines="Hi" + LINES, interactive=True)
    assert "project_propose" not in tool_names(build.setup.model.calls[0])
    lines = (project / ".nailong" / "project" / "journal.jsonl").read_text().splitlines()
    assert [json.loads(line)["event"] for line in lines] == ["began", "ended"]
