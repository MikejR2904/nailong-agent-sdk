# Copyright (c) 2026 David Michael Indraputra

"""Record the file effects of calls that do not record their own writes.

A command, an MCP tool or any host tool can change files without going through an artifact
store. Around each call that may write, the recorder takes a snapshot of the size and
modification time of every file in its roots, and after the call records each file that changed
or appeared as a version of kind ``effect`` and each file that disappeared as a ``deleted``
version, with the running call as writer. A file whose newest version already holds the same
bytes was recorded by the tool itself and is skipped.

What this establishes is an upper bound: a change seen during a call is attributed to it, so a
background process that writes while another call runs is attributed to that call. A change that
keeps both size and modification time is not seen. A tree with more files than the limit is
scanned only up to it, and the report says the snapshot was incomplete.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from ..tools.artifacts import DELETED_KIND, ArtifactStore
from .core_tools import PRIMARY_ROOT
from .tools import writer_manifest

EFFECT_KIND = "effect"
MAX_WATCHED_FILES = 50_000
DEFAULT_IGNORED = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".nailong",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)

type Stat = tuple[int, int]


@dataclass(frozen=True)
class Snapshot:
    """The size and modification time of every watched file, per root."""

    files: dict[str, dict[str, Stat]]
    complete: bool


@dataclass(frozen=True)
class EffectReport:
    """What one call changed that it had not recorded itself."""

    tool: str
    recorded: tuple[str, ...] = ()
    deleted: tuple[str, ...] = ()
    already_recorded: int = 0
    complete: bool = True
    errors: tuple[str, ...] = field(default=())


def write_stores(roots: Mapping[str, Path], record_writes: Path) -> dict[str, ArtifactStore]:
    """One artifact store per root: the main root's under ``record_writes``, an added root's
    under ``record_writes/roots/<name>``, each tracking files in its root."""

    directory = record_writes.resolve()
    return {
        name: ArtifactStore(
            directory if name == PRIMARY_ROOT else directory / "roots" / name, files_root=path
        )
        for name, path in roots.items()
    }


class EffectRecorder:
    """Snapshot roots before a call and record what changed after it."""

    def __init__(
        self,
        roots: Mapping[str, Path],
        record_writes: Path,
        *,
        ignored: frozenset[str] = DEFAULT_IGNORED,
        max_files: int = MAX_WATCHED_FILES,
        notify: Callable[[EffectReport], None] | None = None,
    ) -> None:
        if max_files < 1:
            raise ValueError(f"max_files must be at least 1, got {max_files}.")
        self._roots = {name: path.resolve() for name, path in roots.items()}
        self._stores = write_stores(self._roots, record_writes)
        self._record_dir = record_writes.resolve()
        self._ignored = ignored
        self._max_files = max_files
        self._notify = notify

    def snapshot(self) -> Snapshot:
        files: dict[str, dict[str, Stat]] = {}
        remaining = self._max_files
        complete = True
        for name, root in self._roots.items():
            seen, remaining, whole = self._scan(root, remaining)
            files[name] = seen
            complete = complete and whole
        return Snapshot(files, complete)

    def record(self, before: Snapshot, tool_name: str) -> EffectReport:
        after = self.snapshot()
        recorded: list[str] = []
        deleted: list[str] = []
        errors: list[str] = []
        already = 0
        for name, root in self._roots.items():
            store = self._stores[name]
            old, new = before.files.get(name, {}), after.files.get(name, {})
            for relative, stat in sorted(new.items()):
                if old.get(relative) == stat:
                    continue
                label = relative if name == PRIMARY_ROOT else f"{name}:{relative}"
                try:
                    if self._record_change(store, root, relative, tool_name):
                        recorded.append(label)
                    else:
                        already += 1
                except (OSError, ValueError) as error:
                    errors.append(f"{label}: {type(error).__name__}: {error}")
            if not (before.complete and after.complete):
                continue
            for relative in sorted(set(old) - set(new)):
                label = relative if name == PRIMARY_ROOT else f"{name}:{relative}"
                try:
                    if self._record_removal(store, relative, tool_name):
                        deleted.append(label)
                    else:
                        already += 1
                except (OSError, ValueError) as error:
                    errors.append(f"{label}: {type(error).__name__}: {error}")
        report = EffectReport(
            tool=tool_name,
            recorded=tuple(recorded),
            deleted=tuple(deleted),
            already_recorded=already,
            complete=before.complete and after.complete,
            errors=tuple(errors),
        )
        if self._notify is not None:
            self._notify(report)
        return report

    def _scan(self, root: Path, remaining: int) -> tuple[dict[str, Stat], int, bool]:
        seen: dict[str, Stat] = {}
        for directory, subdirectories, names in os.walk(root):
            here = Path(directory)
            subdirectories[:] = sorted(
                item
                for item in subdirectories
                if item not in self._ignored
                and not item.startswith(".agent-")
                and (here / item).resolve() != self._record_dir
            )
            for item in sorted(names):
                if remaining <= 0:
                    return seen, remaining, False
                path = here / item
                try:
                    status = path.stat()
                except OSError:
                    continue
                seen[path.relative_to(root).as_posix()] = (status.st_size, status.st_mtime_ns)
                remaining -= 1
        return seen, remaining, True

    @staticmethod
    def _record_change(store: ArtifactStore, root: Path, relative: str, tool_name: str) -> bool:
        content = (root / relative).read_bytes()
        history = store.history(relative)
        if history and history[-1].sha256 == hashlib.sha256(content).hexdigest():
            return False
        store.register_existing(relative, kind=EFFECT_KIND, manifest=writer_manifest(tool_name))
        return True

    @staticmethod
    def _record_removal(store: ArtifactStore, relative: str, tool_name: str) -> bool:
        history = store.history(relative)
        if history and history[-1].kind == DELETED_KIND:
            return False
        store.record_deletion(relative, manifest=writer_manifest(tool_name))
        return True
