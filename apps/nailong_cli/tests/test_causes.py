"""A refused task with two planted mistakes: found by replay, kept, and turned into a lesson."""

import json
import re

import pytest
from nailong_agent_sdk.agent.model import _AGENT_TURN_ADAPTER
from nailong_agent_sdk.starter import ModelSetup

from nailong_cli.lessons import Lessons
from nailong_cli.past_errors import PastErrors
from nailong_cli.recall import Recall
from tests.conftest import run_cli, write_user_config
from tests.test_plan import REQUEST, draft, task
from tests.test_sdk_features import BASE

FILES = {"clock.txt": 5, "load.txt": 7, "old_clock.txt": 50, "old_load.txt": 70}
RIGHT = ["clock.txt", "load.txt"]
OLD = ["old_clock.txt", "old_load.txt"]
FLAGS = ["--permission-mode", "bypass", "--allow-unsandboxed"]
LESSON = {
    "cause": "A superseded file was read in place of the one in force.",
    "signs": "Two files hold the same figure and one is named old.",
    "do": "Read the file in force.",
    "limits": "Seen once.",
}


class Office:
    """Every agent of the session. The one that reads files takes ``first`` in its first run and
    the right files afterwards, or the old ones each time without a lesson when ``careless``."""

    def __init__(self, first, careless=False, writer=False):
        self.first, self.careless = first, careless
        roles = ("explorer", "worker")
        self.role, self.other = reversed(roles) if writer else roles
        self.steps = 0
        self.asked = []

    async def next_turn(self, context):
        body = context.task.model_dump_json()
        name = context.task.scope.label
        self.asked.append(name)
        return _AGENT_TURN_ADAPTER.validate_python(self.answer(name, body, context))

    def answer(self, name, body, context):
        if name == "reviewer":
            good = "The sum is 12." in body
            verdict = "accepted" if good else "rejected"
            return out(verdict=verdict, reason="the sum is off", wrong_inputs=[], wrong_text=[])
        if name == "failure-reader":
            faults = [
                {"turn": at + 1, "what": f"It read {old}", "corrected": {"path": right}}
                for at, (old, right) in enumerate(zip(OLD, RIGHT, strict=True))
            ]
            return out(faults=faults)
        if name == "lesson-finder":
            case = {"error": "e-0001", "quote": "the sum is off"}
            return out(lessons=[{**LESSON, "cases": [case]}])
        if name != "nailong":
            return draft(
                task("add", self.role, produces=["sum"]), task("tell", self.other, needs=["sum"])
            )
        self.steps += 1
        at = context.iteration - 1
        if at == len(RIGHT):
            seen = re.findall(r"figure (\d+)", repr(context.observations) + repr(context.episodes))
            return out(status="complete", answer=f"The sum is {sum(map(int, set(seen)))}.")
        wrong = self.careless and "superseded" not in repr(context.prompt)
        start = self.steps <= 3 and not self.careless
        path = (self.first if start else OLD if wrong else RIGHT)[at]
        arguments = {"path": path}
        return {
            "type": "tool-call",
            "call": {"id": f"c-{at}", "name": "read_file", "arguments": arguments},
        }


def out(**fields):
    return {"type": "final", "output": fields}


@pytest.fixture
def talk(project, home):
    write_user_config(home, BASE + "task_review = true\ntask_attempts = 1\n")
    for name, value in FILES.items():
        (project / name).write_text(f"figure {value}\n", encoding="utf-8")

    def say(office, lines):
        setup = ModelSetup(office, "scripted", "scripted-1")
        code, said, err, _ = run_cli(
            project,
            home,
            FLAGS,
            build=lambda *_: setup,
            lines=lines + "/exit\n",
            interactive=True,
        )
        assert code == 0, said + err
        return said + err

    return say


PLAN = f"/plan {REQUEST}\nt\n"


def kept(project):
    return PastErrors(project / ".nailong" / "errors")


def test_two_mistakes_are_proven_together_kept_and_drafted_as_a_lesson(talk, project):
    said = talk(Office(OLD), PLAN + "/causes e-0001\ny\n/causes\n/lessons accept l-0001\n")
    error = kept(project).get("e-0001")
    assert error["decided_by"] == [1, 2], said
    assert "together; putting one right was not enough" in error["cause"]
    assert "proven cause: The run failed because of turn 1" in said
    assert "l-0001 [proposed] A superseded file" in said
    assert "l-0001 is accepted" in said
    said = talk(Office(RIGHT, careless=True), "/lessons try l-0001\ny\n/lessons l-0001\n")
    assert "failed 0 of 5 time(s) with lesson:l-0001 and 5 of 5 without" in said
    assert "tried on e-0001" in said


def test_one_mistake_is_named_alone_and_the_harmless_reading_is_cleared(talk, project):
    said = talk(Office([OLD[0], RIGHT[1]]), PLAN + "/causes e-0001\ny\n")
    assert kept(project).get("e-0001")["decided_by"] == [1], said


def test_nothing_is_done_without_a_yes(talk, project):
    office = Office(OLD)
    said = talk(office, PLAN + "/causes e-0001\nn\n")
    assert "Cancelled." in said and "failure-reader" not in office.asked
    assert "cause" not in kept(project).get("e-0001")


def test_a_task_that_may_change_things_is_not_done_again(talk):
    office = Office(OLD, writer=True)
    said = talk(office, PLAN + "/causes e-0001\n")
    assert "role worker may change files or run commands" in said
    assert "failure-reader" not in office.asked


def test_an_error_without_a_proven_cause_is_no_lesson_by_itself(talk, project):
    talk(Office(OLD), PLAN)
    lessons = Lessons(project / ".nailong" / "lessons", Recall(project, None))
    lessons.errors = kept(project)
    assert not lessons._proven("e-0001")
    lessons.errors.explained("e-0001", "Turn 1 decided the outcome.", [1])
    assert lessons._proven("e-0001")
    assert json.dumps(lessons.errors.search("superseded sum"))
