# Copyright (c) 2026 David Michael Indraputra

"""What a run did, read from its records and not from its answer: the files it changed and how the
commands it ran ended.

An answer is what an agent says happened. The next turn, the next agent and the user also need what
did happen, above all a command that failed and that the answer leaves out.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..memory.context_projection import FileToolResultJournal
from ..tools.artifact_locations import STORES_DECLARED_EVENT, ArtifactStoreLocation
from ..tools.artifacts import DELETED_KIND, ArtifactStore

if TYPE_CHECKING:
    from ..agent.runtime import AgentRuntimeServices

WORK_KEY = "work"
MAX_FILES = 40
MAX_COMMANDS = 20
MAX_COMMAND_CHARS = 200
SHOWN_FILES = 12
SHOWN_COMMANDS = 6
_SEPARATOR = re.compile(r"&&|\|\||;|\n")
_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")
_RUNNERS = frozenset(
    {
        "bun",
        "bunx",
        "cargo",
        "docker",
        "dotnet",
        "git",
        "go",
        "just",
        "make",
        "node",
        "npm",
        "npx",
        "pipenv",
        "pnpm",
        "poetry",
        "py",
        "python",
        "python3",
        "uv",
        "yarn",
    }
)
_STOPPED = frozenset({"timed-out", "cancelled", "resource-limit"})
_STEPS = frozenset({"run", "-m", "exec"})
_ONE_IS_AN_ANSWER = frozenset(
    {"[", "cmp", "diff", "egrep", "fgrep", "findstr", "git diff", "git grep", "grep", "rg", "test"}
    | {"where", "which"}
)
_ADMITS = re.compile(
    r"\b(?:errors?|fail(?:s|ed|ing|ures?)?|exit(?:ed)?(?: code| status)? [1-9]\d*|broken|breaks|"
    r"time(?:d )?out|crash\w*|could not|couldn't|cannot|can't|unable|"
    r"(?:not|n't) (?:pass|work|complete|finish|succeed|run|build)\w*)\b",
    re.IGNORECASE,
)
_CLEARED = re.compile(
    r"\b(?:0|no|zero|without)\s+(?:\w+\s+)?(?:errors?|failures?|fail(?:ed|ing)?)\b"
    r"|\b(?:fixed|fixes|resolved|solved|repaired|corrected)\b[^.;\n]*",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CommandRun:
    """The last run of one command. ``exit_code`` is None when it was stopped, and then
    ``outcome`` says how."""

    command: str
    exit_code: int | None
    outcome: str = ""

    @property
    def failed(self) -> bool:
        if self.exit_code == 1 and _program(self.command) in _ONE_IS_AN_ANSWER:
            return False
        return self.exit_code != 0

    @property
    def ended(self) -> str:
        if self.exit_code is None:
            return self.outcome or "did not finish"
        return f"exit {self.exit_code}"

    def __str__(self) -> str:
        return f"{self.command} ({self.ended})"


@dataclass(frozen=True)
class WorkRecord:
    """``problem`` says why part of the record could not be read; the rest still holds."""

    files: tuple[str, ...] = ()
    commands: tuple[CommandRun, ...] = ()
    problem: str | None = None

    def __bool__(self) -> bool:
        return bool(self.files or self.commands or self.problem)

    def failures(self) -> tuple[CommandRun, ...]:
        """The commands that ended badly and that no later run of the same program made good. A
        later run on fewer files counts, so this can miss a failure; it does not invent one."""

        last = {_program(item.command): item for item in self.commands}
        return tuple(item for item in last.values() if item.failed)

    def unsaid(self, answer: str) -> tuple[CommandRun, ...]:
        """Those failures, when nothing in the answer says that something failed. It compares
        words, so it is a reason to look and not a verdict."""

        return () if _ADMITS.search(_CLEARED.sub("", answer)) else self.failures()

    def lines(self) -> list[str]:
        """The record in short, for a prompt."""

        found = []
        if self.files:
            found.append(f"Files changed: {_some(self.files, SHOWN_FILES)}")
        if self.commands:
            shown = [str(item) for item in self.commands[-SHOWN_COMMANDS:]]
            left = len(self.commands) - len(shown)
            earlier = f" (and {left} earlier)" if left else ""
            found.append(f"Commands run, last result of each: {'; '.join(shown)}{earlier}")
        if self.problem:
            found.append(f"Part of its record could not be read: {self.problem}")
        return found

    def payload(self) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if self.files:
            body["files_changed"] = list(self.files)
        if self.commands:
            body["commands"] = [
                {"command": item.command, "ended": item.ended, "exit_code": item.exit_code}
                for item in self.commands
            ]
        if self.problem:
            body["problem"] = self.problem
        return body

    @classmethod
    def of(cls, body: Any) -> WorkRecord:
        """The record a payload holds; an empty one when it holds none."""

        if not isinstance(body, Mapping):
            return cls()
        files = body.get("files_changed")
        commands = body.get("commands")
        problem = body.get("problem")
        return cls(
            tuple(str(name) for name in files) if isinstance(files, list) else (),
            tuple(
                CommandRun(
                    str(item.get("command")), item.get("exit_code"), str(item.get("ended", ""))
                )
                for item in commands
                if isinstance(item, Mapping)
            )
            if isinstance(commands, list)
            else (),
            None if problem is None else str(problem),
        )


def work_record(services: AgentRuntimeServices, run_id: str) -> WorkRecord:
    """What one run did, with the work of agents it called that reported theirs."""

    files: dict[str, None] = {}
    commands: dict[str, CommandRun] = {}
    problems: list[str] = []
    try:
        for name in _files_written(services, run_id):
            files[name] = None
    except (OSError, ValueError) as error:
        problems.append(f"files: {type(error).__name__}: {error}")
    try:
        journal = FileToolResultJournal(services.run_root, read_only=True)
        for handle in journal.handles_of(run_id):
            record = journal.read(handle)
            _add_call(record.get("call"), record.get("result"), files, commands)
    except (OSError, ValueError) as error:
        problems.append(f"commands: {type(error).__name__}: {error}")
    return WorkRecord(
        tuple(files)[:MAX_FILES],
        tuple(commands.values())[-MAX_COMMANDS:],
        "; ".join(problems) or None,
    )


def _files_written(services: AgentRuntimeServices, run_id: str) -> list[str]:
    found: dict[str, None] = {}
    for event in services.telemetry.list_events(run_id, event_types=[STORES_DECLARED_EVENT]):
        for item in event.payload.get("stores", ()):
            location = ArtifactStoreLocation.model_validate(item)
            own = location.own_sequences()
            if not own:
                continue
            store = ArtifactStore(services.run_root / location.store, read_only=True)
            for path, kind in store.last_kinds(own).items():
                found[f"{path} (deleted)" if kind == DELETED_KIND else path] = None
    return list(found)


def _add_call(
    call: Any, result: Any, files: dict[str, None], commands: dict[str, CommandRun]
) -> None:
    if not isinstance(call, dict) or not isinstance(result, dict):
        return
    output = result.get("output")
    if result.get("status") != "succeeded" or not isinstance(output, dict):
        return
    nested = WorkRecord.of(output.get(WORK_KEY))
    files.update(dict.fromkeys(nested.files))
    for item in nested.commands:
        commands.pop(item.command, None)
        commands[item.command] = item
    code = output.get("exit_code")
    if isinstance(code, bool) or "exit_code" not in output:
        return
    outcome = output.get("outcome")
    if not isinstance(code, int) or outcome in _STOPPED:
        if not isinstance(outcome, str):
            return
        code = None
    command = _command_text(call)
    commands.pop(command, None)
    commands[command] = CommandRun(command, code, outcome if isinstance(outcome, str) else "")


def _command_text(call: Mapping[str, Any]) -> str:
    arguments = call.get("arguments")
    text = arguments.get("command") if isinstance(arguments, Mapping) else None
    if not isinstance(text, str):
        text = f"{call.get('name')} {json.dumps(arguments, sort_keys=True, default=str)}"
    text = text.strip()
    left = len(text) - MAX_COMMAND_CHARS
    return text if left <= 0 else f"{text[:MAX_COMMAND_CHARS]}... ({left} more)"


def _program(command: str) -> str:
    """What a command runs, without its folder, variables and arguments: ``pytest`` for
    ``cd app && python -m pytest -q``."""

    parts = [part.split() for part in _SEPARATOR.split(command)]
    parts = [words for words in parts if words and words[0].lower() not in {"cd", "pushd"}]
    if not parts:
        return command
    words = [word for word in parts[-1] if not _ASSIGNMENT.match(word)] or parts[-1]
    name = _bare(words[0])
    if name not in _RUNNERS:
        return name
    rest = [word for word in words[1:] if word not in _STEPS]
    if not rest:
        return name
    if "-m" in words or name in {"uv", "poetry", "pipenv", "npx", "bunx"}:
        return _program(" ".join(rest))
    return f"{name} {_bare(rest[0])}"


def _bare(word: str) -> str:
    return re.sub(r"\.(?:exe|cmd|bat)$", "", re.split(r"[\\/]", word.strip("\"'"))[-1].lower())


def _some(names: Sequence[str], limit: int) -> str:
    left = len(names) - limit
    return ", ".join(names[:limit]) + (f" and {left} more" if left > 0 else "")


__all__ = ["CommandRun", "WorkRecord", "work_record"]
