"""Tools you write as Python files: drop one in a tools folder and the agent can call it."""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from nailong_agent_sdk.starter import FunctionTool, tool

from .config import PROJECT_DIRECTORY
from .places import TOOLS_DECIDED_ON as TRUST_FILE
from .places import user_directory
from .storage import atomic_write

OFF = "off"
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
TEMPLATE = '''"""A tool for nailong: the agent calls `{name}` and gets what it returns."""

from nailong_agent_sdk.starter import tool


@tool
def {name}(text: str) -> str:
    """Say in one sentence what this does and when to use it; the model reads this."""
    return text.upper()  # PROJECT is the folder of the project, as a Path
'''


@dataclass
class CustomTools:
    tools: list[FunctionTool] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    untrusted: list[Path] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)
    # The folders each file says its tools write to, in WRITES. None when it does not say.
    writes: dict[str, tuple[str, ...] | None] = field(default_factory=dict)


def tool_folders(project: Path, home: Path) -> list[tuple[str, Path]]:
    own, shared = user_directory(home) / "tools", project / PROJECT_DIRECTORY / "tools"
    return [("user", own)] if own == shared else [("user", own), ("project", shared)]


def trust_path(home: Path) -> Path:
    return user_directory(home) / TRUST_FILE


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _trusted(home: Path) -> dict[str, str]:
    path = trust_path(home)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(
            f"The trusted-tools file {path} cannot be read: {type(error).__name__}: {error}. "
            "Delete it to trust each project tool file again."
        ) from error
    return {str(key): str(value) for key, value in data.items()} if isinstance(data, dict) else {}


def trust(home: Path, path: Path) -> str:
    digest = file_hash(path)
    _note(home, path, digest)
    return digest


def switch_off(home: Path, path: Path) -> None:
    """Load the file no more, until it is trusted again."""

    _note(home, path, OFF)


def forget(home: Path, path: Path) -> None:
    _note(home, path, None)


def state_of(home: Path, source: str, path: Path) -> str:
    """Whether a tool file is loaded: on, off, changed since it was trusted, or new. A file in the
    folder of the user that was never decided on is on, because only the user puts files there."""

    known = _trusted(home).get(str(path.resolve()))
    if known is None:
        return "on" if source == "user" else "new"
    if known == OFF:
        return OFF
    return "on" if known == file_hash(path) else "changed"


def _note(home: Path, path: Path, value: str | None) -> None:
    known = _trusted(home)
    known.pop(str(path.resolve()), None)
    if value is not None:
        known[str(path.resolve())] = value
    atomic_write(trust_path(home), json.dumps(known, indent=2))


def read_tools(path: Path, project: Path) -> tuple[list[FunctionTool], tuple[str, ...] | None]:
    """Run the file and give its tools, and the folders it says they write to. In the file,
    ``PROJECT`` is the folder of the project."""

    module = _import(path, project)
    return _collect(module, path), _writes(module, path)


def _import(path: Path, project: Path) -> object:
    name = f"nailong_custom_tool_{hashlib.sha256(str(path).encode()).hexdigest()[:10]}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} cannot be loaded as a Python module.")
    module = importlib.util.module_from_spec(spec)
    module.__dict__["PROJECT"] = project
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def _collect(module: object, path: Path) -> list[FunctionTool]:
    found = [
        value
        for key, value in vars(module).items()
        if isinstance(value, FunctionTool) and not key.startswith("_")
    ]
    if found:
        return found
    run = getattr(module, "run", None)
    if callable(run):
        return [tool(run, name=path.stem)]
    raise ValueError(
        f"{path} defines no tool: decorate a function with @tool from "
        "nailong_agent_sdk.starter, or define run(...) with type hints and a docstring."
    )


def _writes(module: object, path: Path) -> tuple[str, ...] | None:
    named = getattr(module, "WRITES", None)
    if named is None:
        return None
    if not isinstance(named, list | tuple) or any(not isinstance(item, str) for item in named):
        raise ValueError(f'{path}: WRITES must be a list of folders such as ["docs"].')
    return tuple(item.strip("/") for item in named)


def load_custom_tools(project: Path, home: Path) -> CustomTools:
    result = CustomTools()
    taken: dict[str, Path] = {}
    for source, folder in tool_folders(project, home):
        for path in sorted(folder.glob("*.py")) if folder.is_dir() else []:
            if path.name.startswith("_"):
                continue
            state = state_of(home, source, path)
            if state == OFF:
                continue
            if state != "on":
                result.untrusted.append(path)
                result.notices.append(
                    f"{path} is not loaded: a project tool file is code, so read it and run "
                    "/trust-tools to allow it."
                    if state == "new"
                    else f"{path} changed since you trusted it, so it is not loaded; read it and "
                    "run /trust-tools again."
                )
                continue
            try:
                loaded, writes = read_tools(path, project)
            except BaseException as error:
                if isinstance(error, KeyboardInterrupt | SystemExit):
                    raise
                result.notices.append(
                    f"{path} could not be loaded: {type(error).__name__}: {error}"
                )
                continue
            for item in loaded:
                if not _NAME.match(item.name):
                    result.notices.append(
                        f'{path}: the tool name "{item.name}" must be letters, digits and '
                        "underscores."
                    )
                    continue
                if item.name in taken:
                    result.notices.append(
                        f'{path}: the tool "{item.name}" already comes from '
                        f"{taken[item.name]}; this one is skipped."
                    )
                    continue
                taken[item.name] = path
                guarded = (
                    item
                    if item.definition.concurrency.name == "PARALLEL_SAFE"
                    else (dataclasses.replace(item, needs_approval=True))
                )
                result.tools.append(guarded)
                result.sources[item.name] = f"{source}: {path}"
                result.writes[item.name] = writes
    return result


def create_tool_file(project: Path, home: Path, name: str, *, user: bool) -> Path:
    if not _NAME.match(name):
        raise ValueError(
            f'Tool name "{name}" must be letters, digits and underscores, starting with a letter.'
        )
    folder = user_directory(home) / "tools" if user else project / PROJECT_DIRECTORY / "tools"
    path = folder / f"{name}.py"
    if path.exists():
        raise ValueError(f"{path} already exists; edit it or pick another name.")
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(TEMPLATE.format(name=name), encoding="utf-8")
    return path


def reload_custom_tools(state: object) -> None:
    from .turns import switch_agent

    parts = state.parts  # type: ignore[attr-defined]
    found = load_custom_tools(state.project, state.home)  # type: ignore[attr-defined]
    before = parts.custom_tools
    for item in before.tools if before is not None else []:
        source = before.sources.get(item.name, "")
        if not source.startswith(("user: ", "project: ")) and item.name not in found.sources:
            found.tools.append(item)
            found.sources[item.name] = source
    parts.custom_tools = found
    switch_agent(state)  # type: ignore[arg-type]
    state.mode_dirty = False  # type: ignore[attr-defined]
