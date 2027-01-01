# Copyright (c) 2026 David Michael Indraputra

"""Give each attempt at a task its own copy of the project, and add its changes only once accepted.

An attempt works in a copy of the project that also holds the unmerged changes of the tasks it
depends on. When it ends, the files it changed are kept aside. Merging writes them into the project,
all or none, and only where the project still holds what the attempt started from; a file someone
else changed meanwhile is a conflict and nothing is written, unless ``combine`` joined the two edits
line by line first. A merged change can be undone while the project still holds it. With ``git`` a
copy gets a repository of its own that reads the project's history.

A file counts as unchanged while its size, time and identity on disk are what they were when it was
copied, as git does.

Not covered: folders that are left out of the copy, anything the attempt reaches outside its copy
(an absolute path, a network call), and folders named in ``link``, which the project shares.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..foundations.atomic_io import unique_temporary_path
from ..foundations.hashing import sha256_hex
from ..tools.artifacts import WRITTEN_STORES, WrittenStore
from .copy_git import add_history, join_edits
from .effects import DEFAULT_IGNORED, write_stores

MAX_COPIED_FILES = 20_000
MAX_COPIED_BYTES = 500_000_000
MERGE_TOOL = "team-merge"

type Stamp = tuple[int, int, int]


@dataclass(frozen=True)
class FileChange:
    """One file an attempt changed: its digests before and after, None where it did not exist."""

    path: str
    before: str | None
    after: str | None
    mode: int | None = None

    def payload(self) -> dict[str, Any]:
        return {"path": self.path, "before": self.before, "after": self.after}


@dataclass(frozen=True)
class MergeReport:
    """The tasks whose files were added to the project, and why any other could not be."""

    merged: dict[str, tuple[FileChange, ...]] = field(default_factory=dict)
    conflicts: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class UndoReport:
    """The files put back per task, and those left because they changed again since."""

    restored: dict[str, tuple[FileChange, ...]] = field(default_factory=dict)
    kept: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass
class _Copy:
    directory: Path
    base: dict[str, str]
    stamps: dict[str, Stamp] = field(default_factory=dict)
    project: dict[str, Stamp] = field(default_factory=dict)


@dataclass
class _Kept:
    changes: tuple[FileChange, ...]
    upstream: frozenset[str]
    approved: bool = False


class TaskFiles:
    """The separate copies of one team. ``before_write`` is told each project file about to be
    changed; ``record_writes`` is the directory the agents' tools record file versions in."""

    def __init__(
        self,
        project: Path,
        *,
        directory: Path | None = None,
        ignored: frozenset[str] = DEFAULT_IGNORED,
        link: Sequence[str] = (),
        max_files: int = MAX_COPIED_FILES,
        max_bytes: int = MAX_COPIED_BYTES,
        record_writes: Path | None = None,
        before_write: Callable[[str], None] | None = None,
        git: bool = False,
    ) -> None:
        self._project = project.resolve()
        if not self._project.is_dir():
            raise ValueError(f"The project directory {self._project} does not exist.")
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
        self._root = Path(tempfile.mkdtemp(prefix="team-", dir=directory)).resolve()
        self._blobs = self._root / "blobs"
        self._blobs.mkdir()
        self._ignored = ignored | frozenset(link)
        self._link = tuple(link)
        self._limits = (max_files, max_bytes)
        self._before_write = before_write
        self._git = shutil.which("git")
        self.has_git = git and self._git is not None and (self._project / ".git").exists()
        self._store = (
            next(iter(write_stores({"project": self._project}, record_writes).values()))
            if record_writes is not None
            else None
        )
        self._lock = threading.RLock()
        self._copies: dict[str, _Copy] = {}
        self._kept: dict[str, _Kept] = {}
        self._merged: list[tuple[str, tuple[FileChange, ...]]] = []
        self._numbers = 0
        self.written: dict[Path, WrittenStore] = {}

    def problem(self) -> str | None:
        """Why the project cannot be copied, or None."""

        try:
            self._listing(self._project)
        except (OSError, ValueError) as error:
            return str(error)
        return None

    def open(self, task: str, upstream: Iterable[str] = ()) -> Path:
        """A fresh copy for one attempt, with the unmerged changes of the ``upstream`` tasks."""

        with self._lock:
            self.finish(task)
            self._numbers += 1
            directory = self._root / f"copy-{self._numbers}"
            directory.mkdir()
            base: dict[str, str] = {}
            copy = self._copies[task] = _Copy(directory, base)
            for relative, source in self._listing(self._project).items():
                copy.project[relative] = _stamp(source)
                data = source.read_bytes()
                target = directory / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                shutil.copystat(source, target)
                base[relative] = sha256_hex(data)
            wanted = set(upstream)
            for name, kept in self._kept.items():
                if name not in wanted:
                    continue
                for change in kept.changes:
                    self._put(directory / change.path, change.after, change.mode)
                    if change.after is None:
                        base.pop(change.path, None)
                    else:
                        base[change.path] = change.after
            for name in self._link:
                if (self._project / name).is_dir():
                    _link_directory(self._project / name, directory / name)
            if self.has_git and self._git is not None:
                add_history(self._git, self._project, directory, self._root)
            copy.stamps = {name: _stamp(directory / name) for name in base}
            return directory

    def submit(self, task: str, upstream: Iterable[str] = ()) -> tuple[FileChange, ...]:
        """Keep aside what the attempt changed; the project is not touched."""

        with self._lock:
            changes = self._changes(task)
            self._settle(change.path for change in changes)
            self._kept.pop(task, None)
            if changes:
                self._kept[task] = _Kept(changes, frozenset(upstream))
            return changes

    def approve(self, task: str) -> MergeReport:
        """Add the task's changes to the project, once those of every task it built on are in;
        approving one can let others that waited for it in too."""

        with self._lock:
            if task in self._kept:
                self._kept[task].approved = True
            merged: dict[str, tuple[FileChange, ...]] = {}
            conflicts: dict[str, str] = {}
            progress = True
            while progress:
                progress = False
                for name, kept in list(self._kept.items()):
                    if not kept.approved or kept.upstream & self._kept.keys():
                        continue
                    del self._kept[name]
                    progress = True
                    problem = self._conflict(kept.changes) or self._apply(kept.changes)
                    if problem is None:
                        merged[name] = kept.changes
                        self._merged.append((name, kept.changes))
                    else:
                        conflicts[name] = problem
            return MergeReport(merged, conflicts)

    def combine(self, task: str) -> tuple[str, ...]:
        """Join the submitted changes with what the project's files hold now, where both changed
        different lines. The changes then build on the project as it is. All files or none; the
        project is not touched."""

        with self._lock:
            kept = self._kept.get(task)
            if kept is None:
                return ()
            joined: dict[str, FileChange] = {}
            for change in kept.changes:
                now = self._digest(change.path)
                if now in {change.before, change.after}:
                    continue
                data = self._joined(change, now)
                if data is None:
                    return ()
                self._keep(sha256_hex(data), data)
                joined[change.path] = FileChange(change.path, now, sha256_hex(data), change.mode)
            changes = tuple(joined.get(item.path, item) for item in kept.changes)
            self._kept[task] = _Kept(changes, kept.upstream, kept.approved)
            return tuple(sorted(joined))

    def changed_directly(self, task: str) -> tuple[str, ...]:
        """The project files that changed since the task's copy was made and not by a merge. They
        may be the task's doing, through a full path, or anyone else's."""

        with self._lock:
            copy = self._copies.get(task)
            if copy is None:
                return ()
            try:
                now = {name: _stamp(path) for name, path in self._listing(self._project).items()}
            except (OSError, ValueError):
                return ()
            names = copy.project.keys() | now.keys()
            return tuple(sorted(n for n in names if copy.project.get(n) != now.get(n)))

    def drop(self, task: str) -> tuple[FileChange, ...]:
        """Forget changes that were kept aside and not merged."""

        with self._lock:
            kept = self._kept.pop(task, None)
            return () if kept is None else kept.changes

    def undo(self, tasks: Iterable[str]) -> UndoReport:
        """Put back what the merged changes of these tasks replaced, the newest first. A file that
        no longer holds what the task wrote is left as it is and named."""

        chosen = set(tasks)
        with self._lock:
            restored: dict[str, tuple[FileChange, ...]] = {}
            kept: dict[str, tuple[str, ...]] = {}
            for entry in reversed([item for item in self._merged if item[0] in chosen]):
                name, changes = entry
                self._merged.remove(entry)
                shared = {
                    (item.path, item.after)
                    for other, others in self._merged
                    if other not in chosen
                    for item in others
                }
                mine = [
                    item
                    for item in changes
                    if self._digest(item.path) == item.after
                    and (item.path, item.after) not in shared
                ]
                back = [FileChange(item.path, item.after, item.before) for item in mine]
                left = [item.path for item in changes if item not in mine]
                problem = self._apply(back)
                if problem is not None:
                    left += [item.path for item in back]
                    back = []
                if back:
                    restored[name] = (*restored.get(name, ()), *back)
                if left:
                    kept[name] = (*kept.get(name, ()), *left)
            return UndoReport(restored, kept)

    def finish(self, task: str) -> None:
        """Delete the task's copy; what it changed and did not submit is discarded."""

        with self._lock:
            if task not in self._copies:
                return
            try:
                self._settle(change.path for change in self._changes(task))
            except (OSError, ValueError):
                pass
            finally:
                self._delete(self._copies.pop(task).directory)

    def pending(self) -> dict[str, tuple[str, ...]]:
        """The changed files per task that are not in the project."""

        with self._lock:
            return {
                name: tuple(change.path for change in kept.changes)
                for name, kept in self._kept.items()
            }

    def close(self) -> str | None:
        """Delete every copy; the path of what could not be deleted, or None."""

        with self._lock:
            for name in list(self._copies):
                self.finish(name)
            for left in list(self._root.glob("copy-*")):
                self._delete(left)
            if not any(self._root.glob("copy-*")):
                shutil.rmtree(self._root, ignore_errors=True)
            return str(self._root) if self._root.exists() else None

    def _delete(self, directory: Path) -> None:
        for name in self._link:
            _unlink_directory(directory / name)
            if os.path.isjunction(directory / name) or (directory / name).is_symlink():
                return
        shutil.rmtree(directory, onexc=_make_writable)

    def _listing(self, root: Path) -> dict[str, Path]:
        found: dict[str, Path] = {}
        total = 0
        max_files, max_bytes = self._limits
        for directory, names, files in os.walk(root):
            here = Path(directory)
            names[:] = sorted(
                name
                for name in names
                if name not in self._ignored
                and not name.startswith(".agent-")
                and not (here / name).is_symlink()
                and not os.path.isjunction(here / name)
            )
            for name in sorted(files):
                path = here / name
                if path.is_symlink():
                    continue
                total += path.stat().st_size
                found[path.relative_to(root).as_posix()] = path
                if len(found) > max_files or total > max_bytes:
                    raise ValueError(
                        f'"{root}" is too large to copy for each attempt: more than {max_files} '
                        f"files or {max_bytes} bytes outside the folders that are left out."
                    )
        return found

    def _changes(self, task: str) -> tuple[FileChange, ...]:
        copy = self._copies.get(task)
        if copy is None:
            return ()
        found: list[FileChange] = []
        now = self._listing(copy.directory)
        for relative, path in now.items():
            if copy.stamps.get(relative) == _stamp(path):
                continue
            data = path.read_bytes()
            digest = sha256_hex(data)
            before = copy.base.get(relative)
            if digest == before:
                continue
            self._keep(digest, data)
            found.append(FileChange(relative, before, digest, path.stat().st_mode & 0o777))
        found += [
            FileChange(relative, digest, None)
            for relative, digest in copy.base.items()
            if relative not in now
        ]
        return tuple(sorted(found, key=lambda item: item.path))

    def _keep(self, digest: str, data: bytes) -> None:
        blob = self._blobs / digest
        if not blob.exists():
            blob.write_bytes(data)

    def _joined(self, change: FileChange, now: str | None) -> bytes | None:
        """Both edits of one file, or None when they touch the same lines or when the content
        they started from is not known."""

        if self._git is None or now is None or change.before is None or change.after is None:
            return None
        if not (self._blobs / change.before).is_file():
            return None
        self._keep(now, (self._project / change.path).read_bytes())
        ours, base, theirs = (self._blobs / item for item in (now, change.before, change.after))
        return join_edits(self._git, ours, base, theirs)

    def _digest(self, relative: str) -> str | None:
        path = self._project / relative
        return sha256_hex(path.read_bytes()) if path.is_file() else None

    def _conflict(self, changes: Sequence[FileChange]) -> str | None:
        clashes = [
            item.path
            for item in changes
            if self._digest(item.path) not in {item.before, item.after}
            or (self._project / item.path).is_dir()
        ]
        if not clashes:
            return None
        named = []
        for path in clashes:
            other = next(
                (
                    name
                    for name, merged in reversed(self._merged)
                    if any(change.path == path for change in merged)
                ),
                None,
            )
            named.append(f'"{path}"' + (f' (also changed by task "{other}")' if other else ""))
        return f"conflict: {', '.join(named)} changed in the project after this attempt began"

    def _apply(self, changes: Sequence[FileChange]) -> str | None:
        done: list[tuple[str, bytes | None, int | None]] = []
        current = ""
        try:
            for item in changes:
                current = item.path
                target = self._project / item.path
                if self._before_write is not None:
                    self._before_write(item.path)
                old = target.read_bytes() if target.is_file() else None
                mode = target.stat().st_mode & 0o777 if old is not None else None
                if old is not None:
                    blob = self._blobs / sha256_hex(old)
                    if not blob.exists():
                        blob.write_bytes(old)
                done.append((item.path, old, mode))
                self._put(target, item.after, item.mode or mode)
        except OSError as error:
            for path, old, mode in reversed(done):
                _write(self._project / path, old, mode)
            return f'could not write "{current}": {type(error).__name__}: {error}'
        for copy in self._copies.values():
            for item in changes:
                target = self._project / item.path
                if target.is_file():
                    copy.project[item.path] = _stamp(target)
                else:
                    copy.project.pop(item.path, None)
        self._settle(item.path for item in changes)
        return None

    def _put(self, target: Path, digest: str | None, mode: int | None) -> None:
        _write(target, None if digest is None else (self._blobs / digest).read_bytes(), mode)

    def _settle(self, paths: Iterable[str]) -> None:
        """Make the project's own content the newest recorded version of each path, keeping the
        writer that produced it, so an attempt's private writes never read as the project's."""

        if self._store is None:
            return
        token = WRITTEN_STORES.set(self.written)
        try:
            for path in paths:
                history = self._store.history(path)
                if not history:
                    continue
                now = self._digest(path)
                last = history[-1]
                if (None if last.kind == "deleted" else last.sha256) == now:
                    continue
                same = next(
                    (
                        item
                        for item in reversed(history)
                        if (None if item.kind == "deleted" else item.sha256) == now
                    ),
                    None,
                )
                manifest = {"tool": MERGE_TOOL} if same is None else dict(same.manifest)
                if now is None:
                    self._store.record_deletion(path, manifest=manifest)
                else:
                    kind = "file" if same is None else same.kind
                    self._store.register_existing(path, kind=kind, manifest=manifest)
        finally:
            WRITTEN_STORES.reset(token)


def _make_writable(action: Callable[..., Any], path: str, error: BaseException) -> None:
    """Git keeps its objects read-only, which stops Windows from deleting them."""

    try:
        os.chmod(path, stat.S_IWRITE)
        action(path)
    except OSError:
        return


def _stamp(path: Path) -> Stamp:
    found = path.stat()
    return (found.st_size, found.st_mtime_ns, found.st_ino)


def _write(target: Path, data: bytes | None, mode: int | None) -> None:
    if data is None:
        target.unlink(missing_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = unique_temporary_path(target)
    try:
        temporary.write_bytes(data)
        if mode is not None:
            temporary.chmod(mode)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _link_directory(source: Path, target: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(source), str(target))
    else:
        target.symlink_to(source, target_is_directory=True)


def _unlink_directory(target: Path) -> None:
    if os.path.isjunction(target):
        os.rmdir(target)
    elif target.is_symlink():
        target.unlink()
