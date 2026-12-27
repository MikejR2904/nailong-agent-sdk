from __future__ import annotations

import json
from pathlib import Path

import pytest
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.observability.item_status import ItemState, StatusAction
from nailong_agent_sdk.starter import ModelSetup, StatusRecord, ToolEvent

from nailong_cli.attempts import stay_in_copy
from nailong_cli.config import ConfigError, load_config
from nailong_cli.run_status import RunStatus
from tests.conftest import call, final, instructions_text, run_cli, write_user_config
from tests.test_plan import TEAM_PLAN
from tests.test_sdk_features import BASE
from tests.test_task_review import review, with_script
from tests.test_task_status import ASK, FLAGS, WRITE_PLAN, Turns, session, write

OWN_MODEL = "Checked only by the workers' own model: "


def test_a_check_by_the_workers_own_model_is_called_that(project, home):
    write_user_config(home, BASE + "task_review = true\n")
    turns = (TEAM_PLAN, final("notes"), review("accepted"), final("brief"), review("accepted"))
    out, _ = session(project, home, ASK, *turns)
    assert OWN_MODEL + "research, write-up." in out and "task_review_model" in out


def test_another_model_can_review(project, home):
    write_user_config(home, BASE + 'task_review = true\ntask_review_model = "other-2"\n')
    workers = ModelSetup(Turns(TEAM_PLAN, final("notes"), final("brief")), "scripted", "one-1")
    reviewer = ModelSetup(Turns(review("accepted"), review("accepted")), "scripted", "other-2")

    def build(config, environ):
        return reviewer if config.model == "other-2" else workers

    code, out, err, _ = run_cli(
        project, home, FLAGS, build=build, lines=ASK + "/exit\n", interactive=True
    )
    assert code == 0 and "Team finished: 2 of 2" in out, out + err
    assert OWN_MODEL not in out and len(reviewer.model.calls) == 2


def test_the_command_is_given_what_the_answer_leaves_out_and_counts_as_a_program(project, home):
    seen = project.parent / "seen.json"
    body = (
        f"open({str(seen)!r}, 'a').write(json.dumps(item) + '\\n')\n"
        "sys.exit(1 if any(r['why'] == 'failed' for r in item['unmentioned_results']) else 0)"
    )
    with_script(home, project, body)
    missing = call("read_file", path="missing_7.txt")
    out, _ = session(
        project,
        home,
        ASK,
        WRITE_PLAN,
        missing,
        final("all is fine"),
        write("good"),
        final("written"),
        final("used"),
    )
    items = [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]
    shown = items[0]["unmentioned_results"]
    assert [(item["tool"], item["why"]) for item in shown] == [("read_file", "failed")]
    assert "write failed; trying again" in out and "Team finished: 2 of 2" in out
    assert OWN_MODEL not in out and items[1]["joined_files"] == [] and items[1]["suspected"] is None


@pytest.mark.parametrize(
    "tool, arguments, refused",
    [
        ("run_command", {"command": "type {real}\\spec.txt"}, True),
        ("run_command", {"command": "cat '{posix}/spec.txt'"}, True),
        ("run_command", {"command": "cd {posix}"}, True),
        ("run_command", {"command": "cat {copy}/spec.txt"}, False),
        ("run_command", {"command": "ls {posix}-other"}, False),
        ("run_command", {"command": "cat spec.txt"}, False),
        ("write_file", {"path": "{real}/x", "content": "x"}, True),
        ("write_file", {"path": "x", "content": "root = {posix}/src"}, False),
        ("apply_patch", {"patch": "*** Update File: {posix}/x\n+a"}, True),
        ("apply_patch", {"patch": "*** Update File: x\n+see {posix}/x"}, False),
        ("notes_write", {"text": "the project is {posix}"}, False),
        ("mcp__files__write", {"target": {"at": "{real}/x"}}, True),
    ],
)
def test_a_call_that_names_the_project_by_its_full_path_is_refused(
    tmp_path, tool, arguments, refused
):
    real, copy = tmp_path / "proj", tmp_path / "proj" / "copies" / "1"
    names = {"{real}": str(real), "{posix}": real.as_posix(), "{copy}": copy.as_posix()}

    def filled(value):
        if isinstance(value, dict):
            return {key: filled(item) for key, item in value.items()}
        for name, path in names.items():
            value = value.replace(name, path)
        return value

    found = stay_in_copy(real, copy)(ToolEvent(tool, filled(arguments), 1))
    assert (found is not None) is refused
    assert not refused or "its own copy" in found


def test_a_file_changed_past_the_copy_is_named(project, home):
    (project / "spec.txt").write_text("old", encoding="utf-8")
    target = project / "direct.txt"
    script = project.parent / "judge.py"
    with_script(home, project, f"open({str(target)!r}, 'a').write('x')")
    assert script.is_file()
    out, _ = session(project, home, ASK, WRITE_PLAN, write("good"), final("w"), final("u"))
    assert "While write ran, these files changed in the project itself" in out
    assert "direct.txt" in out and "spec.txt. If" not in out


def test_the_size_limits_and_shared_folders_are_settings(project, home):
    write_user_config(home, BASE + "task_copy_files = 1\n")
    (project / "one.txt").write_text("1", encoding="utf-8")
    (project / "two.txt").write_text("2", encoding="utf-8")
    out, _ = session(project, home, ASK, WRITE_PLAN, write("x"), final("w"), final("u"))
    assert "Tasks edit the project directly" in out and "raise task_copy_files" in out
    for line, words in [
        ("task_copy_files = 0", "task_copy_files must be"),
        ('task_shared_folders = ["../up"]', "task_shared_folders must be"),
        ('task_shared_folders = "data"', "task_shared_folders must be"),
        ("task_review_model = 3", "task_review_model must be"),
    ]:
        write_user_config(home, BASE + line + "\n")
        with pytest.raises(ConfigError, match=words):
            load_config(project, home=home)
    write_user_config(home, BASE)
    path = project / ".nailong" / "config.toml"
    path.write_text('task_shared_folders = ["data"]\n', encoding="utf-8")
    assert load_config(project, home=home).task_shared_folders == ()


def withdraw(project: Path, home: Path, run_id: str) -> None:
    workspace = load_config(project, home=home).workspace
    services = AgentRuntimeServices.open(workspace)
    with StatusRecord(services) as record:
        record.note(
            "t", run_id, ItemState.WITHDRAWN, StatusAction.WITHDRAWN, by="host", reason="bad probe"
        )
    services.telemetry.close()
    services.audit_logs.close()
    status = RunStatus(workspace, project / ".nailong" / "status")
    status.keep(record.run_id)
    status.close()


def again(project, home, lines, *turns):
    setup = ModelSetup(Turns(*turns), "scripted", "scripted-1")
    code, out, err, _ = run_cli(
        project,
        home,
        [*FLAGS, "--continue"],
        build=lambda *_: setup,
        lines=lines + "/exit\n",
        interactive=True,
    )
    assert code == 0, out + err
    return out + err, setup.model.calls


def test_a_withdrawal_reaches_the_conversation_its_summary_and_the_starting_prompt(project, home):
    write_user_config(home, BASE)
    (project / "a.txt").write_text("x", encoding="utf-8")
    finding = {"topic": "clock", "claim": "The clock is 10 MHz.", "evidence": [{"path": "a.txt"}]}
    session(
        project,
        home,
        "Find the clock\n/discoveries accept d-0001 ok\nUnrelated\n",
        call("discovery_publish", **finding),
        final("published"),
        final("nothing to do with it"),
    )
    _, calls = again(project, home, "What is it?\n/compact\n", final("10 MHz"), final("Clock: 10."))
    assert (
        "10 MHz" in instructions_text(calls[0]) and "found_wrong_since" not in calls[0].task.input
    )
    reads = project / ".nailong" / "status" / "reads.jsonl"
    maker = json.loads(reads.read_text(encoding="utf-8").splitlines()[0])["of"][0]
    withdraw(project, home, maker)
    out, calls = again(
        project, home, "Go on\nMore\n/compact\n", final("ok"), final("ok"), final("Summary.")
    )
    assert out.count("used a result that was withdrawn since") == 1 and "Turn 1, 3" in out
    notice = calls[0].task.input["found_wrong_since"]
    assert "turn 1: withdrawn: bad probe" in notice and "turn 3" in notice
    assert "turn 2" not in notice and "10 MHz" not in instructions_text(calls[0])
    assert "found_wrong_since" in calls[1].task.input
    last = calls[2].task.input["conversation"][-1]
    assert last["role"] == "notice" and "bad probe" in last["text"]
