import os
import subprocess

import pytest

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.starter import StatusRecord, TaskFiles
from tests.starter.test_task_files import Editors, both_at_once, project, team, tree  # noqa: F401
from tests.starter.test_team_run import plan

LINES = [f"line {n}" for n in range(12)]


def edited(*numbers):
    return "\n".join(f"{text} edited" if n in numbers else text for n, text in enumerate(LINES))


def git(directory, *arguments):
    names = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    done = subprocess.run(
        ["git", *names, *arguments], cwd=directory, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.fixture
def shared(project):  # noqa: F811
    (project / "s.txt").write_text(edited(), encoding="utf-8")
    return project


def side_by_side(shared, first, second, check, **options):
    meet = both_at_once()
    workers = Editors(
        {"a": [{"s.txt": first}], "b": [{"s.txt": second}]}, waits={"a": [meet], "b": [meet]}
    )
    result = team(shared, plan(a=[], b=[]), workers, check=check, max_parallel=2, **options)
    return result, workers


def test_edits_to_different_lines_are_joined_and_checked_together(shared):
    seen = []

    def check(review):
        seen.append((review.combined, tree(review.directory)["s.txt"]))
        return True

    result, workers = side_by_side(shared, edited(1), edited(9), check)
    assert result.ok and tree(shared)["s.txt"] == edited(1, 9)
    assert seen[-1] == (("s.txt",), edited(1, 9))
    assert sorted(item.combined for item in result.outcomes.values()) == [(), ("s.txt",)]
    assert [len(turns) for turns in workers.prompts.values()] == [1, 1]


def test_joined_files_that_fail_the_check_are_not_added(shared):
    refused = []

    def check(review):
        refused.extend(review.combined)
        return not review.combined

    result, workers = side_by_side(shared, edited(1), edited(9), check, attempts=2)
    assert result.ok and refused == ["s.txt"]
    assert sorted(len(turns) for turns in workers.prompts.values()) == [1, 2]
    assert result.changed_directly == {}


def test_edits_to_the_same_line_are_still_a_conflict(shared):
    result, _ = side_by_side(
        shared, edited(1), edited(1).replace("1 edited", "1 other"), lambda review: True
    )
    failed = [item for item in result.outcomes.values() if item.status == "failed"]
    assert len(failed) == 1 and "conflict" in failed[0].reason


def test_a_change_made_in_the_project_itself_is_reported(shared, tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "runs")

    async def past_the_copy():
        (shared / "gone.txt").write_text("reached", encoding="utf-8")
        (shared / "extra.txt").write_text("new", encoding="utf-8")

    workers = Editors({"a": [{"mine.txt": "m"}]}, waits={"a": [past_the_copy]})
    with StatusRecord(services) as record:
        result = team(shared, plan(a=[], b=["a"]), workers, record=record)
    assert result.ok and result.changed_directly == {"a": ("extra.txt", "gone.txt")}
    events = services.telemetry.iter_events(record.run_id, event_types={"status.files"})
    notes = [event for event in events if event.status == "changed-directly"]
    assert "extra.txt, gone.txt" in notes[0].payload["reason"]
    assert notes[0].payload["run_id"] == "a-1"


def test_a_same_size_edit_is_seen(shared):
    files = TaskFiles(shared, directory=shared.parent / "copies")
    copy = files.open("a")
    (copy / "s.txt").write_text(edited().replace("line 0", "LINE 0"), encoding="utf-8")
    assert [change.path for change in files.submit("a")] == ["s.txt"]
    assert files.close() is None


@pytest.fixture
def repository(shared):
    git(shared, "init", "-q", "-b", "main")
    git(shared, "add", "-A")
    git(shared, "commit", "-q", "-m", "first")
    return shared


def test_a_copy_can_read_the_history_and_its_commits_stay_in_it(repository):
    (repository / "s.txt").write_text(edited(3), encoding="utf-8")
    before = git(repository, "status", "--porcelain")
    head = git(repository, "rev-parse", "HEAD")
    files = TaskFiles(repository, directory=repository.parent / "copies", git=True)
    copy = files.open("a")
    assert files.has_git and git(copy, "log", "--format=%s") == "first"
    assert git(copy, "status", "--porcelain") == before.strip() and git(copy, "remote") == ""
    (copy / "made.txt").write_text("new", encoding="utf-8")
    git(copy, "add", "-A")
    git(copy, "commit", "-q", "-m", "in the copy")
    git(copy, "branch", "other")
    assert [change.path for change in files.submit("a")] == ["made.txt"]
    files.approve("a")
    assert (repository / "made.txt").exists() and git(repository, "rev-parse", "HEAD") == head
    assert git(repository, "branch", "--format=%(refname:short)") == "main"
    assert files.close() is None


def test_a_worker_is_told_what_its_commits_are_worth(repository):
    files = TaskFiles(repository, directory=repository.parent / "copies", git=True)
    workers = Editors({"a": [{"x": "x"}]})
    assert team(repository, plan(a=[]), workers, files=files).ok
    assert "Commits you make in the copy are not kept" in workers.prompts["a"][0]


def test_a_project_without_git_gets_a_plain_copy(shared):
    files = TaskFiles(shared, directory=shared.parent / "copies", git=True)
    assert not files.has_git and not os.path.exists(files.open("a") / ".git")
    assert files.close() is None
