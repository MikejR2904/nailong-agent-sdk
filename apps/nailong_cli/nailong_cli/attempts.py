"""Build the agent of one /plan attempt so that everything that touches files uses its own copy."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from nailong_agent_sdk.starter import TaskFiles, ToolEvent

from .background import make_background
from .checkpoints import CheckpointStore
from .factory import AgentBuilder, Parts
from .hooks import EDIT_TOOL_NAMES, build_hooks
from .post_edit import PostEdit, checkers_from_table
from .shell_sessions import make_shell_sessions

WRITES_PROSE = frozenset(
    {
        "assumption_rely",
        "assumption_state",
        "assumption_test",
        "discovery_publish",
        "inquiry_close",
        "inquiry_observe",
        "inquiry_open",
        "inquiry_predict",
        "inquiry_revise",
        "lesson_outcome",
        "lesson_propose",
        "notes_write",
        "project_open",
        "project_propose",
        "project_settle",
        "todo_write",
        "wiki_write",
    }
)
SHARED_FOLDERS = (".venv", "venv", "node_modules")
ONE_MB = 1_000_000


def task_files(parts: Parts) -> tuple[TaskFiles | None, str | None]:
    """The separate copies of one team, or None and why the tasks edit the project directly."""

    config = parts.config
    if config.task_files != "separate":
        return None, None

    def snapshot(path: str) -> None:
        parts.checkpoints.before_tool(ToolEvent("write_file", {"path": path}, 0))

    files = TaskFiles(
        config.project,
        link=(*SHARED_FOLDERS, *config.task_shared_folders),
        max_files=config.task_copy_files,
        max_bytes=config.task_copy_mb * ONE_MB,
        record_writes=config.workspace,
        before_write=snapshot,
        git=True,
    )
    problem = files.problem()
    if problem is None:
        return files, None
    files.close()
    return None, (
        f"{problem} Name large folders that tasks only read in task_shared_folders, or raise "
        "task_copy_files or task_copy_mb."
    )


def stay_in_copy(project: Path, directory: Path) -> Callable[[ToolEvent], str | None]:
    """Refuse a call that names the project by its full path, which would reach past the copy. It
    reads the words of the call, so a path a program works out by itself is not seen."""

    def spelled(path: Path) -> str:
        return _plain(str(path)).rstrip("/")

    real, copy = spelled(project), spelled(directory)
    found = re.compile(rf"{re.escape(real)}(?![\w.-])")

    def check(event: ToolEvent) -> str | None:
        if event.tool in WRITES_PROSE or event.tool.startswith("agent_"):
            return None
        text = _plain(_places(event)).replace(copy, "")
        if found.search(text) is None:
            return None
        return (
            f"{event.tool} names the project by its full path ({project}), but this task works in "
            "its own copy of it. Use a path relative to the copy instead."
        )

    return check


def _places(event: ToolEvent) -> str:
    """The words of a call that say where it works; for an edit, not the text it writes."""

    if event.tool == "apply_patch":
        lines = str(event.arguments.get("patch", "")).splitlines()
        return "\n".join(line for line in lines if line.startswith("*** "))
    if event.tool in EDIT_TOOL_NAMES:
        return str(event.arguments.get("path", ""))
    return json.dumps(event.arguments, default=str)


def _plain(text: str) -> str:
    """One spelling for C:\\a, C:/a and /c/a, whatever the case where case does not matter."""

    plain = re.sub(r"[\\/]+", "/", text)
    if os.name == "nt":
        plain = re.sub(r"(?<![\w])/([a-z])/", r"\1:/", plain.lower())
    return plain


def attempt_builder(parts: Parts, directory: Path) -> AgentBuilder:
    """A builder whose file tools, commands, hooks and checks work in ``directory``. Memory,
    findings, the wiki, permissions and spending stay those of the session."""

    config = replace(parts.config, project=directory, evidence_home=parts.config.workspace)
    approver = parts.approver.showing(directory)
    before, after = build_hooks(
        config.hooks, directory, parts.console, config.hook_env, approver.hook_allows
    )
    own = replace(
        parts,
        config=config,
        approver=approver,
        checkpoints=CheckpointStore(directory, directory / ".nailong" / "checkpoints"),
        hooks_before=[stay_in_copy(parts.config.project, directory), *before],
        hooks_after=after,
        background=make_background(parts.sandbox_kwargs, directory),
        shells=make_shell_sessions(parts.sandbox_kwargs, directory, config.ssh_hosts),
        bg_agents=None,
        current_agent=None,
        inquiries=parts.inquiries.owned_by("task") if parts.inquiries is not None else None,
    )
    own.post_edit = PostEdit(
        directory,
        parts.console,
        formatters=checkers_from_table(config.formatters, "formatters"),
        diagnostics=checkers_from_table(config.diagnostics, "diagnostics"),
        builtin_format=config.format_on_edit,
        builtin_diagnostics=config.diagnostics_on_edit,
        current_agent=lambda: own.current_agent,
    )
    return AgentBuilder(own)


async def close_attempt(builder: AgentBuilder) -> None:
    """Stop what an attempt left running in its copy."""

    parts = builder.parts
    if parts.background is not None:
        await parts.background.close()
    if parts.shells is not None:
        await parts.shells.close()
    if parts.bg_agents is not None:
        parts.bg_agents.close()
