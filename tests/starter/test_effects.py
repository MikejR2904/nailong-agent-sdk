import asyncio
import threading
import time
from pathlib import Path

import pytest

from nailong_agent_sdk.starter import EffectRecorder, Toolbox, dev_tools, tool
from nailong_agent_sdk.starter.effects import EFFECT_KIND
from nailong_agent_sdk.starter.tools import FunctionTool
from nailong_agent_sdk.tools.artifacts import DELETED_KIND, ArtifactStore
from tests.support.tools import invocation


def shell_like(project: Path):
    def run(command: str) -> str:
        verb, _, path = command.partition(" ")
        target = project / path
        if verb == "make":
            target.write_text("built\n", encoding="utf-8")
        elif verb == "rm":
            target.unlink()
        return "ok"

    return tool(run, description="Run a command.")


def box(project, workspace, *extra, reports=None, max_files=50_000):
    recorder = EffectRecorder({"project": project}, workspace, max_files=max_files)
    return Toolbox(
        [shell_like(project), *extra],
        effects=recorder,
        on_effects=(lambda report, context: reports.append(report))
        if reports is not None
        else None,
    )


def call(toolbox, name, call_id, **arguments):
    definition = next(item for item in toolbox.definitions if item.name == name)
    return asyncio.run(toolbox.execute(definition, invocation(name, arguments, call_id)))


def test_a_file_a_command_creates_is_a_version_written_by_that_call(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()
    reports = []
    toolbox = box(project, workspace, reports=reports)
    assert call(toolbox, "run", "c1", command="make out.txt").status == "succeeded"
    [version] = ArtifactStore(workspace, read_only=True).history("out.txt")
    assert version.kind == EFFECT_KIND and version.manifest["tool_call_id"] == "c1"
    assert reports[0].recorded == ("out.txt",) and reports[0].complete


def test_a_file_a_command_deletes_gets_a_deleted_version(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()
    (project / "old.txt").write_text("x", encoding="utf-8")
    reports = []
    toolbox = box(project, workspace, reports=reports)
    call(toolbox, "run", "c1", command="rm old.txt")
    [version] = ArtifactStore(workspace, read_only=True).history("old.txt")
    assert version.kind == DELETED_KIND and version.size_bytes == 0
    assert version.manifest["tool_call_id"] == "c1" and reports[0].deleted == ("old.txt",)


def test_a_write_the_tool_recorded_itself_is_not_recorded_twice(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()
    writes = [
        item
        for item in dev_tools(
            project, allow_commands=False, approve_writes=False, record_writes=workspace
        )
        if isinstance(item, FunctionTool)
    ]
    reports = []
    toolbox = box(project, workspace, *writes, reports=reports)
    call(toolbox, "write_file", "w1", path="a.txt", content="one")
    history = ArtifactStore(workspace, read_only=True).history("a.txt")
    assert [item.kind for item in history] == ["file"]
    assert reports[0].recorded == () and reports[0].already_recorded == 1


def test_read_only_calls_are_not_watched(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()

    def peek() -> str:
        (project / "sneaky.txt").write_text("x", encoding="utf-8")
        return "seen"

    reports = []
    toolbox = box(
        project, workspace, tool(peek, description="Peek.", read_only=True), reports=reports
    )
    call(toolbox, "peek", "p1")
    assert reports == []


def test_a_tree_larger_than_the_limit_is_reported_incomplete_and_deletes_nothing(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()
    for index in range(3):
        (project / f"f{index}.txt").write_text("x", encoding="utf-8")
    reports = []
    toolbox = box(project, workspace, reports=reports, max_files=2)
    call(toolbox, "run", "c1", command="rm f0.txt")
    assert not reports[0].complete and reports[0].deleted == ()


def test_ignored_directories_and_the_record_directory_are_not_watched(tmp_path):
    project = tmp_path / "project"
    workspace = project / ".nailong" / "workspace"
    (project / ".git").mkdir(parents=True)
    reports = []
    toolbox = box(project, workspace, reports=reports)
    call(toolbox, "run", "c1", command="make .git/index")
    assert reports[0].recorded == ()


def test_files_a_failing_tool_left_behind_are_recorded(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()

    async def half(name: str) -> str:
        """Write half of the work and break."""
        (project / name).write_text("half\n", encoding="utf-8")
        await asyncio.sleep(5)
        return "ok"

    reports = []
    toolbox = box(project, workspace, tool(half), reports=reports)
    definition = next(item for item in toolbox.definitions if item.name == "half")

    async def stopped():
        request = invocation("half", {"name": "half.txt"}, "c1")
        await asyncio.wait_for(toolbox.execute(definition, request), 0.3)

    with pytest.raises(TimeoutError):
        asyncio.run(stopped())
    [version] = ArtifactStore(workspace, read_only=True).history("half.txt")
    assert version.manifest["tool_call_id"] == "c1" and reports[0].recorded == ("half.txt",)


def test_files_a_thread_writes_after_its_call_was_given_up_are_recorded(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()
    begun, release = threading.Event(), threading.Event()

    def late(name: str) -> str:
        """Write only once released."""
        begun.set()
        release.wait(10)
        (project / name).write_text("late\n", encoding="utf-8")
        return "ok"

    toolbox = box(project, workspace, tool(late))
    definition = next(item for item in toolbox.definitions if item.name == "late")

    async def stopped():
        request = invocation("late", {"name": "late.txt"}, "c1")
        work = asyncio.create_task(toolbox.execute(definition, request))
        assert await asyncio.to_thread(begun.wait, 30)
        work.cancel()
        await work

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(stopped())
    release.set()
    end = time.monotonic() + 10
    found = []
    while not found and time.monotonic() < end:
        time.sleep(0.02)
        found = ArtifactStore(workspace).history("late.txt")
    assert found[0].manifest["tool_call_id"] == "c1"
