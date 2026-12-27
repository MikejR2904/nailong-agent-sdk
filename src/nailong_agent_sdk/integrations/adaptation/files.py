# Copyright (c) 2026 David Michael Indraputra

"""Say which calls of another SDK read or write a file, so its data can be followed.

The tracing tools follow a file by the text a read returned and the version a write left. A tool
of another SDK has its own name and result shape, so the adapter or the caller supplies a rule
that turns one finished call into a ``FileRead`` or a ``FileWrite``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...foundations.text import split_lines

READ_CALL = "read_file"
WRITE_CALL = "write_file"


@dataclass(frozen=True)
class FileRead:
    """``text`` as the call returned it, starting at line ``first_line`` counted from 0."""

    path: str
    text: str
    first_line: int = 0


@dataclass(frozen=True)
class FileWrite:
    path: str


type FileUse = FileRead | FileWrite
type FileRule = Callable[[str, Mapping[str, Any], Any], FileUse | None]


def file_rule(
    *, reads: Mapping[str, str] | None = None, writes: Mapping[str, str] | None = None
) -> FileRule:
    """A rule for tools that name the file in one argument: ``reads`` and ``writes`` map a tool
    name to that argument. A read must return the file's text and nothing else."""

    read_argument = dict(reads or {})
    write_argument = dict(writes or {})

    def rule(tool: str, arguments: Mapping[str, Any], output: Any) -> FileUse | None:
        name = read_argument.get(tool) or write_argument.get(tool)
        path = arguments.get(name) if name is not None else None
        if not isinstance(path, str) or not path:
            return None
        if tool in write_argument:
            return FileWrite(path)
        return FileRead(path, output) if isinstance(output, str) else None

    return rule


def inside(workspace: Path, path: str) -> str | None:
    """The path relative to the workspace, or None when it lies outside."""

    given = Path(path)
    target = (given if given.is_absolute() else workspace / given).resolve()
    if not target.is_relative_to(workspace.resolve()):
        return None
    return target.relative_to(workspace.resolve()).as_posix()


def read_output(use: FileRead) -> dict[str, Any]:
    """The result shape in which our own file tool returns a window of lines."""

    return {
        "lines": [
            {"line": number, "text": text}
            for number, text in enumerate(split_lines(use.text), start=use.first_line + 1)
        ],
        "offset": use.first_line,
    }
