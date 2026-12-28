import sys

import pytest

from nailong_cli.agent_files import BackgroundAgents, BackgroundRun
from nailong_cli.claims import ArtifactClaims
from nailong_cli.cost import Spending
from nailong_cli.live import LiveWork
from tests.conftest import call, final, in_order, instructions_text, run_cli, write_user_config
from tests.test_plan import TEAM_PLAN
from tests.test_plan_durability import ACCEPTED
from tests.test_workflow import BASE

FIXER = '[agents.fixer]\ndescription = "Fixes."\ninstructions = "FIXER-ROLE"\ntools = "%s"\n'
FAILS = f'"{sys.executable}" -c "raise SystemExit(3)"'
EDITS = ["--permission-mode", "accept-edits"]


def helped(project, home, *turns, extra="", lines="Go\n", tools="edit", argv=EDITS):
    write_user_config(home, BASE + extra + FIXER % tools)
    build = in_order(*turns)
    code, out, err, setup = run_cli(
        project, home, list(argv), build=build, lines=lines + "/exit\n", interactive=True
    )
    assert code == 0, err
    return out + err, setup.model.calls


def writes(path="a.txt"):
    return call("write_file", path=path, content="new")


HANDED = call("agent_fixer", task="t")


def test_your_hooks_hold_for_a_helper(project, home):
    hook = '[[hooks]]\nevent = "pre_tool"\ntool = "write_file"\ncommand = "exit 1"\n'
    helped(project, home, HANDED, writes(), final("h"), final("m"), extra=hook)
    assert not (project / "a.txt").exists()


def test_a_deny_rule_for_reading_holds_for_a_helper(project, home):
    (project / "vault").mkdir()
    (project / "vault" / "key.txt").write_text("SECRET-9", encoding="utf-8")
    rule = '[[rules]]\naction = "deny"\ntool = "read_file"\npattern = "vault/*"\n'
    _, calls = helped(
        project,
        home,
        HANDED,
        call("read_file", path="vault/key.txt"),
        final("h"),
        final("m"),
        extra=rule,
    )
    assert "SECRET-9" not in str(calls[2].observations)
    assert "deny rule" in str(calls[2].observations)


def test_rewind_undoes_what_a_helper_changed(project, home):
    (project / "a.txt").write_text("old", encoding="utf-8")
    helped(project, home, HANDED, writes(), final("h"), final("m"), lines="Go\n/rewind 1\ny\n")
    assert (project / "a.txt").read_text(encoding="utf-8") == "old"


def test_a_helper_knows_the_pins_and_the_project_notes(project, home):
    (project / "AGENTS.md").write_text("NOTE-77: use tabs.", encoding="utf-8")
    _, calls = helped(
        project, home, HANDED, final("h"), final("m"), lines="/remember Never push to main.\nGo\n"
    )
    told = instructions_text(calls[1])
    assert "FIXER-ROLE" in told and "NOTE-77" in told and "Never push to main." in told


def test_the_caller_sees_what_the_helper_did_beside_what_it_said(project, home):
    _, calls = helped(project, home, HANDED, writes(), final("All good."), final("m"))
    seen = str(calls[3].observations)
    assert "All good." in seen and "'files_changed': ['a.txt']" in seen


def test_every_answer_of_a_helper_is_counted_as_spending(project, home, monkeypatch):
    counted = []
    monkeypatch.setattr(Spending, "add", lambda self, answer: counted.append(answer.text))
    helped(project, home, HANDED, final("h"), final("m"))
    assert counted == ["h", "m"]


def test_a_helper_may_not_edit_a_file_another_agent_holds(project, home):
    ArtifactClaims(project / ".nailong" / "claims", project).claim("task-a", "a.txt")
    _, calls = helped(project, home, HANDED, writes(), final("h"), final("m"))
    assert not (project / "a.txt").exists()
    assert "being edited by task-a" in str(calls[2].observations)


def test_you_are_told_when_the_last_run_failed_and_the_answer_does_not_say_so(project, home):
    def go(answer):
        return helped(
            project,
            home,
            call("run_command", command=FAILS),
            final(answer),
            final("next"),
            lines="Fix it\nAnd now?\n",
            argv=["--allow", "run_command"],
        )

    out, calls = go("All tests pass.")
    assert "Check this: The last run of" in out and "ended with exit 3" in out
    assert "failed_and_not_said_in_the_answer" in calls[2].task.model_dump_json()
    out, _ = go("The tests still fail.")
    assert "Check this" not in out


def test_the_planner_and_each_worker_know_the_rules_and_the_conversation(project, home):
    (project / "AGENTS.md").write_text("NOTE-77: use tabs.", encoding="utf-8")
    build = in_order(
        final("We agreed on the ZEBRA bus."),
        TEAM_PLAN,
        final("NOTES-1"),
        final("BRIEF-2"),
        ACCEPTED,
        final("It wrote a brief."),
    )
    code, _, err, setup = run_cli(
        project,
        home,
        [],
        build=build,
        lines="Which bus?\n/plan do what we discussed\nt\nWhat did the team do?\n/exit\n",
        interactive=True,
    )
    assert code == 0, err
    calls = setup.model.calls
    assert "NOTE-77" in instructions_text(calls[1])
    for number in (1, 2, 3):
        assert "We agreed on the ZEBRA bus." in calls[number].task.instructions
    assert "write-up needs notes from you" in calls[2].task.instructions
    (_, team) = calls[5].task.input["session_history"]["turns"]
    assert team["prompt"] == "/plan do what we discussed"
    assert "NOTES-1" in team["answer"] and "BRIEF-2" in team["answer"]


def test_a_finished_background_run_is_announced_until_its_answer_is_read():
    agents = BackgroundAgents(lambda name: None, LiveWork(), {"scout"})
    agents._runs["agent-1"] = BackgroundRun("agent-1", "scout", "look", 0.0, "done", "found it")
    agents._runs["agent-2"] = BackgroundRun("agent-2", "scout", "look", 0.0)
    assert [item["run"] for item in agents.uncollected()] == ["agent-1"]
    assert agents.running() == ["agent-2 [scout]"]
    assert agents.result("agent-1", 0)["answer"] == "found it" and agents.uncollected() == []


@pytest.mark.parametrize("tools", ["edit"])
def test_a_long_first_message_still_binds_the_next_turn(project, home, tools):
    rule = "x" * 2_000 + " Never touch the PADS file."
    _, calls = helped(project, home, final("ok"), final("ok"), lines=f"{rule}\nGo on\n")
    assert "Never touch the PADS file." in calls[1].task.model_dump_json()
