import asyncio

import pytest

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.agent.verification import VerificationStatus
from nailong_agent_sdk.developer_tools.agent_handoffs import agent_handoffs
from nailong_agent_sdk.starter import (
    Agent,
    CommandRun,
    ModelSetup,
    WorkRecord,
    dev_tools,
    tool,
    work_record,
)

ENDS = {"pytest": 1, "ruff check": 0}


def run_command(command: str) -> dict:
    return {"exit_code": ENDS[command], "outcome": "exit-nonzero", "output": ""}


def final(answer="done"):
    return {"type": "final", "output": {"status": "complete", "answer": answer}}


def call(name, number=1, **arguments):
    return {
        "type": "tool-call",
        "call": {"id": f"c-{name}-{number}", "name": name, "arguments": arguments},
    }


def agent_with(workspace, project, *turns, **options):
    setup = ModelSetup(ScriptedModel(list(turns)), "scripted", "scripted-1")
    tools = [
        *dev_tools(project, approve_writes=False, allow_commands=False, record_writes=workspace),
        tool(run_command, description="Run it."),
    ]
    return Agent(model=setup, instructions="Work.", tools=tools, workspace=workspace, **options)


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


def test_a_run_is_recorded_by_what_it_did_and_not_by_what_it_says(tmp_path, project):
    turns = [
        call("write_file", path="src/a.py", content="x"),
        call("run_command", command="pytest"),
        call("run_command", 2, command="ruff check"),
        final("All tests pass."),
    ]
    with agent_with(tmp_path / "ws", project, *turns) as agent:
        answer = agent.run_sync("Fix it.")
        record = work_record(agent.services, answer.result.task_id)
    assert record.files == ("src/a.py",) and record.problem is None
    assert [str(item) for item in record.commands] == ["pytest (exit 1)", "ruff check (exit 0)"]
    assert [item.command for item in record.unsaid(answer.text)] == ["pytest"]
    assert WorkRecord.of(record.payload()).lines() == record.lines()


def commands(*pairs):
    return WorkRecord(commands=tuple(CommandRun(text, code) for text, code in pairs))


@pytest.mark.parametrize(
    ("record", "failed"),
    [
        (commands(("pytest tests/a.py", 1), ("cd app && python -m pytest -q", 0)), []),
        (commands(("pytest", 0), ("pytest -q", 2)), ["pytest -q"]),
        (commands(("npm run build", 1), ("npm run test", 0)), ["npm run build"]),
        (commands(("grep -n x a.py", 1), ("findstr x a.py", 1), ("git diff --quiet", 1)), []),
        (
            commands(
                ("grep -n x missing.py", 2),
            ),
            ["grep -n x missing.py"],
        ),
        (commands(("C:\\tools\\pytest.exe -q", 1), ("X=1 pytest", 0)), []),
        (WorkRecord(commands=(CommandRun("make", None, "timed-out"),)), ["make"]),
    ],
)
def test_a_failure_stands_until_the_same_program_succeeds(record, failed):
    assert [item.command for item in record.failures()] == failed


@pytest.mark.parametrize(
    ("answer", "silent"),
    [
        ("All tests pass.", True),
        ("Done, no errors and zero failed tests.", True),
        ("I fixed the failing import, and everything works.", True),
        ("Two tests still fail.", False),
        ("The suite does not pass yet.", False),
        ("pytest ended with exit code 1.", False),
        ("I could not run the build.", False),
    ],
)
def test_an_answer_that_admits_a_failure_is_not_flagged(answer, silent):
    assert bool(commands(("pytest", 1)).unsaid(answer)) is silent


def test_the_next_turn_is_told_what_failed_and_was_not_said(tmp_path, project):
    turns = [call("run_command", command="pytest"), final("All tests pass.")]
    with agent_with(tmp_path / "ws", project, *turns) as agent:
        session = agent.session("main")
        session.run_sync("Fix it.")
        (turn,) = session.history()["turns"]
        assert session.turns[0]["not_said"] == ["pytest (exit 1)"]
    assert turn["failed_and_not_said_in_the_answer"] == ["pytest (exit 1)"]
    assert "pytest (exit 1)" in turn["what_was_done"][0]


def test_an_agent_tool_reports_its_work_and_a_failed_one_what_it_left_behind(tmp_path, project):
    helper = [call("write_file", path="b.py", content="x"), final("Wrote b.")]
    told = []
    with agent_with(tmp_path / "h1", project, *helper) as agent:
        (hand,) = [
            agent.as_tool(name="h", description="d", report_work=True, on_answer=told.append)
        ]
        result = asyncio.run(hand.run({"task": "t"}))
    assert result.output == {"answer": "Wrote b.", "work": {"files_changed": ["b.py"]}}
    assert [item.status for item in told] == ["completed"]
    stuck = [
        call("write_file", path="c.py", content="x"),
        call("run_command", command="pytest"),
        call("run_command", 2, command="ruff check"),
    ]
    with agent_with(tmp_path / "h2", project, *stuck, max_steps=2) as agent:
        hand = agent.as_tool(name="h", description="d")
        result = asyncio.run(hand.run({"task": "t"}))
    assert result.status == "failed" and "Files changed: c.py" in result.error
    assert "pytest (exit 1)" in result.error


def test_the_work_of_an_agent_that_was_called_counts_for_the_caller(tmp_path, project):
    nested = {"answer": "ok", "work": commands(("pytest", 1)).payload() | {"files_changed": ["d"]}}

    def agent_x(task: str) -> dict:
        return nested

    setup = ModelSetup(ScriptedModel([call("agent_x", task="t"), final()]), "s", "s-1")
    with Agent(
        model=setup,
        instructions="W",
        tools=[tool(agent_x, description="x")],
        workspace=tmp_path / "w",
    ) as agent:
        answer = agent.run_sync("Go.")
        record = work_record(agent.services, answer.result.task_id)
    assert record.files == ("d",) and [str(c) for c in record.commands] == ["pytest (exit 1)"]


def test_a_reported_answer_is_still_compared_with_what_the_helper_said(tmp_path, project):
    root = tmp_path / "shared"
    turns = [call("write_file", path="b.py", content="x"), final("Wrote b.")]
    with agent_with(root, project, *turns) as helper:
        setup = ModelSetup(ScriptedModel([call("h", task="t"), final()]), "s", "s-1")
        hand = helper.as_tool(name="h", description="d", report_work=True)
        with Agent(model=setup, instructions="W", tools=[hand], workspace=root) as caller:
            caller.run_sync("Go.")
    (link,) = agent_handoffs(root)
    assert link.sender_tool == "h" and link.answer_check is VerificationStatus.PASS
