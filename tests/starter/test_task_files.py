import asyncio
import os
import subprocess
from types import SimpleNamespace

import pytest

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.agent.evidence_profile import verify_local_run
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.starter import (
    Agent,
    ModelSetup,
    StatusRecord,
    TaskFiles,
    TaskVerdict,
    TeamControl,
    dev_tools,
)
from nailong_agent_sdk.starter.agent import Answer
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from tests.starter.test_team_run import calls, plan, says


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.txt").write_text("one", encoding="utf-8")
    (root / "gone.txt").write_text("old", encoding="utf-8")
    return root


def tree(root):
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.parts
    }


class Editors:
    """Stand in for agents that edit their copy: each task has one edit per attempt."""

    def __init__(self, edits, waits=None):
        self.edits = edits
        self.waits = waits or {}
        self.prompts = {}
        self.seen = {}

    def __call__(self, role, task, directory):
        turn = len(self.prompts.setdefault(task.id, []))
        edits = self.edits.get(task.id, [{}])
        edit = edits[min(turn, len(edits) - 1)]
        return SimpleNamespace(
            run=lambda prompt: self._run(task.id, prompt, edit, directory), close=lambda: None
        )

    async def _run(self, name, prompt, edit, directory):
        self.prompts[name].append(prompt)
        self.seen.setdefault(name, []).append(tree(directory))
        for path, text in edit.items():
            if text is None:
                (directory / path).unlink()
            else:
                (directory / path).parent.mkdir(parents=True, exist_ok=True)
                (directory / path).write_text(text, encoding="utf-8")
        for step in self.waits.get(name, []):
            await step()
        run = SimpleNamespace(task_id=f"{name}-{len(self.prompts[name])}")
        return Answer("completed", {"answer": f"{name} {sorted(edit)}"}, None, 1, run)


def team(project, proposal, workers, *, files=None, **options):
    files = files or TaskFiles(project, directory=project.parent / "copies")
    try:
        return asyncio.run(proposal.run_team(workers, files=files, **options))
    finally:
        assert files.close() is None


def holds_no_bad_text(review):
    return not any("BAD" in text for text in tree(review.directory).values())


def test_a_rejected_attempt_leaves_the_project_unchanged(project):
    before = tree(project)
    edit = {"src/a.txt": "BAD", "new/deep.txt": "BAD", "gone.txt": None}
    seen = []

    def check(review):
        seen.append(tree(project))
        return holds_no_bad_text(review)

    result = team(project, plan(a=[]), Editors({"a": [edit]}), check=check)
    assert not result.ok and seen == [before] and tree(project) == before
    workers = Editors({"a": [edit, {"src/a.txt": "two"}]})
    result = team(project, plan(a=[]), workers, check=check, attempts=2)
    assert result.ok and tree(project) == {**before, "src/a.txt": "two"}
    assert workers.seen["a"][1] == before
    assert "None of its file changes were kept" in workers.prompts["a"][1]


def test_accepted_changes_are_added_removed_and_seen_by_the_next_task(project):
    workers = Editors({"a": [{"src/a.txt": "two", "gone.txt": None, "new/n.txt": "n"}]})
    result = team(project, plan(a=[], b=["a"]), workers, check=holds_no_bad_text)
    assert result.ok and tree(project) == {"src/a.txt": "two", "new/n.txt": "n"}
    assert workers.seen["b"] == [tree(project)]


def both_at_once():
    here = []

    async def meet():
        here.append(1)
        for _ in range(500):
            if len(here) >= 2:
                return
            await asyncio.sleep(0.01)
        raise AssertionError("the other task never started")

    return meet


@pytest.mark.parametrize("attempts", [1, 2])
def test_two_accepted_tasks_that_edit_one_file_are_reported_as_a_conflict(project, attempts):
    meet = both_at_once()
    edits = {"a": [{"src/a.txt": "from a"}], "b": [{"src/a.txt": "from b", "b.txt": "b"}]}
    workers = Editors(edits, waits={"a": [meet], "b": [meet]})
    result = team(
        project, plan(a=[], b=[]), workers, check=lambda r: True, max_parallel=2, attempts=attempts
    )
    if attempts == 1:
        loser = next(name for name, item in result.outcomes.items() if item.status == "failed")
        winner = "b" if loser == "a" else "a"
        reason = result.outcomes[loser].reason
        assert f'"src/a.txt" (also changed by task "{winner}")' in reason
        assert tree(project)["src/a.txt"] == f"from {winner}"
        assert ("b.txt" in tree(project)) == (winner == "b")
        return
    assert result.ok
    again = next(name for name, turns in workers.prompts.items() if len(turns) == 2)
    assert "conflict" in workers.prompts[again][1]
    assert tree(project)["src/a.txt"] == f"from {again}"


def test_two_tasks_that_edit_different_files_both_go_in(project):
    meet = both_at_once()
    workers = Editors({"a": [{"x": "x"}], "b": [{"y": "y"}]}, waits={"a": [meet], "b": [meet]})
    result = team(project, plan(a=[], b=[]), workers, max_parallel=2)
    assert result.ok and tree(project)["x"] == "x" and tree(project)["y"] == "y"


def test_an_edit_the_user_made_meanwhile_is_kept(project):
    async def user_edits():
        (project / "src" / "a.txt").write_text("the user's", encoding="utf-8")

    workers = Editors({"a": [{"src/a.txt": "two"}]}, waits={"a": [user_edits]})
    result = team(project, plan(a=[]), workers, check=lambda review: True)
    assert not result.ok and "conflict" in result.outcomes["a"].reason
    assert tree(project)["src/a.txt"] == "the user's"


def blames_a(review):
    text = tree(review.directory).get("src/a.txt", "")
    if review.task.id == "b" and text == "BAD":
        return TaskVerdict("rejected", "a is wrong", ("a",))
    return True


def test_a_result_withdrawn_after_it_was_merged_is_put_back(project):
    workers = Editors({"a": [{"src/a.txt": "BAD", "extra.txt": "x"}, {"src/a.txt": "two"}]})
    result = team(project, plan(a=[], b=["a"]), workers, check=blames_a)
    assert result.ok and tree(project) == {"src/a.txt": "two", "gone.txt": "old"}
    assert workers.seen["a"][1]["src/a.txt"] == "one"
    assert "so the project does not hold them" in workers.prompts["a"][1]


def test_what_a_reached_task_added_is_put_back_first_and_later_edits_are_named(project):
    control = TeamControl()

    async def alarm():
        if control.containments:
            return
        (project / "extra.txt").write_text("the user's", encoding="utf-8")
        control.reject("a", "wrong clock")
        await asyncio.sleep(0.01)

    edits = {
        "a": [{"src/a.txt": "BAD", "extra.txt": "x"}, {"src/a.txt": "two"}],
        "b": [{"src/a.txt": "BAD and more"}, {"b.txt": "b"}],
    }
    workers = Editors(edits, waits={"c": [alarm]})
    result = team(project, plan(a=[], b=["a"], c=["b"]), workers, control=control)
    assert result.ok and result.containments[0].left == ("extra.txt",)
    assert tree(project) == {
        "src/a.txt": "two", "gone.txt": "old", "extra.txt": "the user's", "b.txt": "b"
    }  # fmt: skip
    assert "extra.txt" in workers.prompts["a"][1]


def test_undecided_changes_wait_and_are_seen_only_by_the_tasks_that_build_on_them(project):
    before = tree(project)

    def check(review):
        return None if review.task.id == "a" else True

    workers = Editors({"a": [{"src/a.txt": "maybe"}], "b": [{"b.txt": "b"}]})
    result = team(project, plan(a=[], b=["a"], c=[]), workers, check=check)
    assert result.unmerged == {"a": ("src/a.txt",), "b": ("b.txt",)}
    assert tree(project) == before
    assert workers.seen["b"][0]["src/a.txt"] == "maybe"
    assert workers.seen["c"][0]["src/a.txt"] == "one"


def test_accepting_an_undecided_result_adds_it_and_what_waited_for_it(project):
    control = TeamControl()

    async def accept():
        control.accept("a")
        await asyncio.sleep(0.01)

    def check(review):
        return None if review.task.id == "a" else True

    edits = {"a": [{"src/a.txt": "maybe"}], "b": [{"src/a.txt": "maybe, more"}]}
    workers = Editors(edits, waits={"c": [accept]})
    result = team(project, plan(a=[], b=["a"], c=["b"]), workers, check=check, control=control)
    assert result.ok and not result.unmerged
    assert tree(project)["src/a.txt"] == "maybe, more"


def test_a_failed_write_leaves_nothing_half_done(project, monkeypatch):
    files = TaskFiles(project, directory=project.parent / "copies")
    copy = files.open("a")
    (copy / "src" / "a.txt").write_text("two", encoding="utf-8")
    (copy / "zz.txt").write_text("z", encoding="utf-8")
    files.submit("a")
    real = os.replace

    def refuse(source, target):
        if str(target).endswith("zz.txt") and "project" in str(target):
            raise PermissionError("locked")
        return real(source, target)

    monkeypatch.setattr(os, "replace", refuse)
    before = tree(project)
    report = files.approve("a")
    assert 'could not write "zz.txt": PermissionError: locked' in report.conflicts["a"]
    assert tree(project) == before
    monkeypatch.undo()
    assert files.close() is None


def test_a_linked_folder_is_shared_and_survives_the_copy(project):
    (project / ".venv").mkdir()
    (project / ".venv" / "lib.txt").write_text("installed", encoding="utf-8")
    (project / "node_modules").mkdir()
    (project / "node_modules" / "m.txt").write_text("m", encoding="utf-8")
    files = TaskFiles(project, directory=project.parent / "copies", link=(".venv",))
    copy = files.open("a")
    assert (copy / ".venv" / "lib.txt").read_text(encoding="utf-8") == "installed"
    assert not (copy / "node_modules").exists()
    assert files.submit("a") == ()
    files.finish("a")
    assert not copy.exists()
    assert (project / ".venv" / "lib.txt").is_file() and files.close() is None
    assert (project / ".venv" / "lib.txt").is_file()


def test_a_folder_link_inside_the_project_is_not_followed(project):
    outside = project.parent / "outside"
    outside.mkdir()
    (outside / "o.txt").write_text("o", encoding="utf-8")
    if os.name == "nt":
        command = ["cmd", "/c", "mklink", "/J", str(project / "way"), str(outside)]
        subprocess.run(command, check=True, capture_output=True)
    else:
        (project / "way").symlink_to(outside, target_is_directory=True)
    files = TaskFiles(project, directory=project.parent / "copies")
    copy = files.open("a")
    assert not (copy / "way").exists() and files.submit("a") == ()
    assert files.close() is None and (outside / "o.txt").is_file()


def test_a_project_too_large_to_copy_is_named_and_a_large_result_fails_its_attempt(project):
    files = TaskFiles(project, directory=project.parent / "copies", max_files=1)
    assert "too large to copy" in files.problem()
    files.close()
    files = TaskFiles(project, directory=project.parent / "copies", max_files=3)
    assert files.problem() is None
    many = {f"f{number}": "x" for number in range(5)}
    result = team(project, plan(a=[]), Editors({"a": [many]}), files=files)
    assert "could not be collected" in result.outcomes["a"].reason
    with pytest.raises(ValueError, match="does not exist"):
        TaskFiles(project / "missing")


def test_a_real_agents_writes_keep_their_writer_and_every_run_still_verifies(project):
    runs = project.parent / "runs"
    services = AgentRuntimeServices.open(runs)
    turns = {
        "a": [("src/a.txt", "BAD"), ("src/a.txt", "two")],
    }
    count = []

    def factory(role, task, directory):
        path, text = turns["a"][len(count)]
        count.append(1)
        script = [calls("write_file", path=path, content=text), says("written")]
        return Agent(
            model=ModelSetup(ScriptedModel(script), "scripted", "scripted-1"),
            instructions="write",
            tools=dev_tools(
                directory, allow_commands=False, approve_writes=False, record_writes=runs
            ),
            workspace=runs,
            name="writer",
        )

    files = TaskFiles(project, directory=project.parent / "copies", record_writes=runs)
    with StatusRecord(services) as record:
        result = asyncio.run(
            plan(a=[]).run_team(
                factory, files=files, record=record, check=holds_no_bad_text, attempts=2
            )
        )
        files.close()
    assert result.ok and tree(project)["src/a.txt"] == "two"
    history = ArtifactStore(runs, read_only=True, files_root=project).history("src/a.txt")
    assert history[-1].manifest["agent_run_id"] == result.outcomes["a"].run_id
    for run_id in {*services.telemetry.run_ids_for_event("agent.terminated")}:
        report = verify_local_run(services, run_id)
        assert report.ok, [item for item in report.findings if not item.ok]
    services.audit_logs.close()
