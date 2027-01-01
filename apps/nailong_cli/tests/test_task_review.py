from __future__ import annotations

import sys

import pytest
from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.starter import HeldCall, ModelSetup, TaskOutcome, TeamControl
from nailong_agent_sdk.tools.policy import SideEffectClass

from nailong_cli.config import ConfigError, load_config
from nailong_cli.journal import Journal
from nailong_cli.live_commands import LIVE_COMMANDS
from nailong_cli.task_review import held
from tests.conftest import call, final, run_cli, write_user_config
from tests.support.journals import PLAN
from tests.test_plan import REQUEST, TEAM_PLAN
from tests.test_plan_durability import events_of, journal_of, run
from tests.test_sdk_features import BASE
from tests.test_workflow import Queue

ASK = f"/plan {REQUEST}\nt\n/exit\n"


def review(verdict, reason="because", wrong=()):
    output = {"verdict": verdict, "reason": reason, "wrong_inputs": list(wrong)}
    return {"type": "final", "output": output}


class Steps(Queue):
    """A queue whose turns also serve the later steps of a run."""

    def __init__(self, *turns):
        super().__init__()
        self.turns = [ScriptedModel([turn] * 3) for turn in turns]


def with_script(home, project, body, extra=""):
    script = project.parent / "judge.py"
    script.write_text(f"import json, sys\nitem = json.load(sys.stdin)\n{body}\n", encoding="utf-8")
    command = f'"{sys.executable}" "{script}"'.replace("\\", "/")
    write_user_config(home, BASE + f"task_check = '{command}'\n{extra}")


def test_a_command_rejects_a_result_and_the_task_is_tried_again(project, home):
    with_script(home, project, "print('no source named')\nsys.exit('BAD' in item['answer'])")
    turns = (TEAM_PLAN, final("BAD"), final("notes ok"), final("brief"))
    code, out, _, calls = run(project, home, ASK, *turns)
    assert code == 0 and "Team finished: 2 of 2" in out and "own word" not in out
    assert "no source named" in calls[2].task.model_dump_json()
    _, events = events_of(project)
    assert next(e for e in events if e["event"] == "retry")["reason"] == "no source named"
    assert [e["verdict"] for e in events if e["event"] == "done"] == ["accepted", "accepted"]


def test_the_reviewer_is_asked_with_the_request_and_can_blame_an_earlier_task(project, home):
    write_user_config(home, BASE + "task_review = true\n")
    turns = (
        TEAM_PLAN,
        final("BAD notes"),
        review("accepted"),
        final("brief on BAD notes"),
        review("rejected", "the notes are about another tool", ["research"]),
        final("good notes"),
        review("accepted"),
        final("good brief"),
        review("accepted"),
    )
    code, out, err, calls = run(project, home, ASK, *turns)
    assert code == 0 and "Team finished: 2 of 2" in out, out + err
    assert "research withdrawn" in out and "it reached write-up" in out
    assert REQUEST in calls[2].task.model_dump_json()
    _, events = events_of(project)
    contained = next(e for e in events if e["event"] == "contained")
    assert contained["task"] == "research" and contained["reached"] == ["write-up"]
    state = journal_of(project).load(journal_of(project).ids()[0])
    assert state.committed() == {"research": "good notes", "write-up": "good brief"}


def test_a_command_waits_for_a_verified_result_and_the_user_is_told(project, home):
    with_script(home, project, "sys.exit(2 if item['task'] == 'research' else 0)")
    turns = (
        TEAM_PLAN,
        final("maybe"),
        call("run_command", command="git push"),
        final("brief, not pushed"),
    )
    setup = ModelSetup(Steps(*turns), "scripted", "scripted-1")
    code, out, _, _ = run_cli(
        project, home, [], build=lambda *_: setup, lines=ASK, interactive=True
    )
    calls = setup.model.calls
    assert code == 0 and "research is not verified: task_check exited with 2" in out
    assert "write-up was not allowed to use run_command" in out
    assert "Not verified: research" in out
    assert "is held" in repr(calls[3])
    state = journal_of(project).load(journal_of(project).ids()[0])
    kept = state.results(state.keys)
    assert kept["research"].verdict == "unknown" and kept["research"].run_id
    assert kept["write-up"].checked


def test_the_command_decides_first_and_the_reviewer_only_when_it_cannot(project, home):
    body = "print(json.dumps({'verdict': 'accepted', 'reason': 'ok'}) if item['task'] == "
    body += "'research' else 'unsure'); sys.exit(0 if item['task'] == 'research' else 3)"
    with_script(home, project, body, "task_review = true\n")
    turns = (TEAM_PLAN, final("notes"), final("brief"), review("accepted"))
    code, out, err, calls = run(project, home, ASK, *turns)
    assert code == 0 and "Team finished: 2 of 2" in out, out + err
    assert len(calls) == 4 and "Not verified" not in out


def test_what_is_held_is_what_rewind_cannot_undo(project, home):
    write_user_config(home, BASE + 'task_safe_commands = ["pytest*"]\n')
    config = load_config(project, home=home)

    def holds(tool, effect=None, **arguments):
        return held(config, HeldCall(tool, effect, arguments))

    assert not holds("edit_file", SideEffectClass.MUTATING) and not holds("apply_patch")
    assert not holds("agent_helper") and not holds("todo_write")
    assert not holds("run_command", command="git status")
    assert not holds("run_command", command="pytest -q")
    assert holds("run_command", command="pytest -q && git push")
    assert holds("start_background", command="deploy") and holds("mcp_mail_send")


def test_a_project_cannot_set_the_command_and_bad_settings_are_named(project, home):
    write_user_config(home, BASE)
    path = project / ".nailong" / "config.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text('task_check = "evil"\ntask_safe_commands = ["*"]\n', encoding="utf-8")
    config = load_config(project, home=home)
    assert config.task_check == "" and config.task_safe_commands == ()
    path.unlink()
    for line, words in [
        ("task_check = 3", "task_check must be"),
        ('task_review = "yes"', "task_review must be"),
        ('task_safe_commands = "x"', "task_safe_commands must be"),
    ]:
        write_user_config(home, BASE + line + "\n")
        with pytest.raises(ConfigError, match=words):
            load_config(project, home=home)


class Lines:
    def __init__(self, team):
        self.team, self.said = team, []
        self.console = self
        self.live = self

    def line(self, text=""):
        self.said.append(text)

    def agents(self):
        return []


def test_typed_accept_and_reject_reach_the_running_team():
    sent = []
    team = TeamControl()
    team.reject = lambda task, why: sent.append((task, why))
    team.accept = lambda task: sent.append(task)
    team.outcome = lambda task: TaskOutcome("completed", "x", verdict="unknown")
    state = Lines(team)
    LIVE_COMMANDS["reject"](state, ["research", "wrong", "tool"])
    LIVE_COMMANDS["accept"](state, ["research"])
    assert sent == [("research", "wrong tool"), "research"] and "accepted" in state.said[-1]
    LIVE_COMMANDS["reject"](state, ["research"])
    LIVE_COMMANDS["accept"](state, [])
    assert all("Usage" in text for text in state.said[-2:])
    for name, arguments in (("reject", ["a", "b"]), ("accept", ["a"])):
        with pytest.raises(ValueError, match="No /plan team is running"):
            LIVE_COMMANDS[name](Lines(None), arguments)


def test_a_journal_line_for_a_withdrawn_result_resets_what_it_reached(project, home):
    write_user_config(home, BASE)
    run(project, home, ASK, TEAM_PLAN, final("notes"), final("brief"))
    path, events = events_of(project)
    event = {"event": "contained", "task": "research", "reached": ["write-up"], "redone": True}
    Journal(path, PLAN).append({"at": events[0]["at"], **event})
    assert journal_of(project).load(path.stem).committed() == {}
