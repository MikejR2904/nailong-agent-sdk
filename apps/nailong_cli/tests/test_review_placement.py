import json
from types import SimpleNamespace

import pytest
from nailong_agent_sdk.starter import CommandRun, ModelSetup, WorkRecord

from nailong_cli.config import ConfigError, load_config
from nailong_cli.task_review import should_check, why_check
from tests.conftest import call, final, run_cli, write_user_config
from tests.test_plan import TEAM_PLAN
from tests.test_plan_durability import run
from tests.test_sdk_features import BASE
from tests.test_task_review import ASK, Steps, review, with_script


def plan(**parents):
    tasks = [SimpleNamespace(id=name, depends_on=needs) for name, needs in parents.items()]
    return SimpleNamespace(tasks=tasks)


@pytest.fixture
def state(project, home):
    write_user_config(home, BASE)
    lessons = SimpleNamespace(doubtful=lambda: {"r-bad": "lesson l-1 was found wrong: it failed"})
    return SimpleNamespace(
        config=load_config(project, home=home), parts=SimpleNamespace(lessons=lessons)
    )


def ran(command, code=0):
    return WorkRecord(commands=(CommandRun(command, code),))


def test_the_results_that_could_do_most_harm_are_picked(state):
    assert state.config.task_review == "auto"
    tasks = plan(a=[], b=["a"], c=["a"], d=["b"])
    first, middle = tasks.tasks[0], tasks.tasks[1]

    def why(task, work=WorkRecord(), run_id=None):  # noqa: B008
        return why_check(state, tasks, task, run_id, work)

    assert why(first) == "b, c build on it"
    assert why(tasks.tasks[3]) == "nothing after it would show a mistake"
    assert why(middle) is None and why(middle, ran("git status")) is None
    assert "cannot be undone: git push" in why(middle, ran("git push"))
    assert "a command failed: ls (exit 2)" in why(middle, ran("ls", 2))
    assert "cannot be read: files" in why(middle, WorkRecord(problem="files: gone"))
    assert why(middle, run_id="r-bad") == "lesson l-1 was found wrong: it failed"


def test_only_the_last_of_two_ordinary_results_costs_a_second_call(project, home):
    write_user_config(home, BASE)
    turns = (TEAM_PLAN, final("notes"), final("brief"), review("accepted"))
    code, out, err, calls = run(project, home, ASK, *turns)
    assert code == 0 and "Team finished: 2 of 2" in out, out + err
    assert len(calls) == 4 and "checking research" not in out
    assert "answers of research; they were accepted on the workers' own word" in out


def test_a_risky_result_is_checked_before_the_next_task_uses_it(project, home):
    write_user_config(home, BASE)
    swapped = json.dumps(TEAM_PLAN).replace('"worker"', '"x"').replace('"explorer"', '"worker"')
    writer = json.loads(swapped.replace('"x"', '"explorer"'))
    turns = (
        writer,
        call("run_command", command="python --version"),
        final("notes"),
        review("accepted"),
        final("brief"),
        review("accepted"),
    )
    setup = ModelSetup(Steps(*turns), "scripted", "scripted-1")
    lines = ASK.replace("t\n/exit", "t\ny\n/exit")
    code, out, err, _ = run_cli(
        project, home, [], build=lambda *_: setup, lines=lines, interactive=True
    )
    assert code == 0 and "Team finished: 2 of 2" in out, out + err
    assert "checking research: it ran something that cannot be undone: python" in out
    assert len(setup.model.calls) == 6


def test_with_a_command_the_reviewer_is_asked_only_about_risky_ones(project, home):
    with_script(home, project, "sys.exit(3)")
    turns = (TEAM_PLAN, final("notes"), final("brief"), review("accepted"))
    code, out, _, calls = run(project, home, ASK, *turns)
    assert code == 0 and len(calls) == 4 and "Not verified: research." in out


def test_false_turns_it_off_and_other_words_are_refused(project, home, state):
    assert should_check(state, plan(a=[])) is not None
    write_user_config(home, BASE + "task_review = false\n")
    state.config = load_config(project, home=home)
    assert should_check(state, plan(a=[])) is None
    write_user_config(home, BASE + 'task_review = "sometimes"\n')
    with pytest.raises(ConfigError, match="true, false or \"auto\", not 'sometimes'"):
        load_config(project, home=home)
