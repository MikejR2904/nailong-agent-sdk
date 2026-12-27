# Copyright (c) 2026 David Michael Indraputra

"""What git adds to a task's own copy of the project: the history to read, and joining two edits."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

MAX_JOINED_BYTES = 2_000_000
GIT_SECONDS = 30
_SETTINGS = ("core.autocrlf", "core.eol", "core.filemode", "user.name", "user.email")
_OTHER_REPOSITORY = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")


def add_history(git: str, project: Path, directory: Path, scratch: Path) -> bool:
    """Give a copy a repository of its own that borrows the project's objects. It has no remote,
    no hooks and no shared branch, so nothing done in it reaches the project. The copy works
    without one too, so a failure only leaves it out."""

    place = scratch / f"{directory.name}-git"
    clone = ["clone", "-q", "--shared", "--no-checkout", "--template=", str(project), str(place)]
    done = _run([git, *clone], scratch)
    if done is None or done.returncode != 0:
        shutil.rmtree(place, ignore_errors=True)
        return False
    _run([git, "-C", str(place), "remote", "remove", "origin"], scratch)
    for key in _SETTINGS:
        value = _run([git, "-C", str(project), "config", "--get", key], scratch)
        if value is not None and value.returncode == 0:
            text = value.stdout.decode("utf-8", errors="replace").strip()
            _run([git, "-C", str(place), "config", key, text], scratch)
    os.replace(place / ".git", directory / ".git")
    place.rmdir()
    _run([git, "-C", str(directory), "reset", "-q", "--mixed"], scratch)
    return True


def join_edits(git: str, ours: Path, base: Path, theirs: Path) -> bytes | None:
    """Both edits of one text file, or None when they touch the same lines."""

    for path in (ours, base, theirs):
        data = path.read_bytes()
        if len(data) > MAX_JOINED_BYTES or b"\0" in data:
            return None
    command = [git, "merge-file", "-p", "-q", str(ours), str(base), str(theirs)]
    done = _run(command, ours.parent)
    return done.stdout if done is not None and done.returncode == 0 else None


def _run(command: list[str], directory: Path) -> subprocess.CompletedProcess[bytes] | None:
    settings = {key: value for key, value in os.environ.items() if key not in _OTHER_REPOSITORY}
    settings |= {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(
            command,
            cwd=directory,
            env=settings,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=GIT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
