"""/config inside a session and ``nailong config`` in the shell: see and change the settings."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

from .config import CliConfig, ConfigError
from .console import Console
from .places import earlier_user_directory, move_user_directory
from .settings import (
    DEFAULT,
    PROJECT,
    SESSION,
    SETTINGS,
    USER,
    SettingsFiles,
    current,
    default_of,
    setting,
    shown,
    value_of,
)
from .setup import Dialog, SetupCancelled, make_dialog
from .state import ReplState
from .utilities import open_editor

USAGE = (
    "config list                    every setting, its value and where it is set",
    "config get NAME                one setting",
    "config set [--project] NAME VALUE",
    "                               save it for you, or with --project for this project only",
    "config unset [--project] NAME  take it out of the file again",
    "config edit [--project]        open the file in your editor",
    "config move                    move ~/.config/nailong to ~/.nailong",
)
ADVICE = {
    "hooks": "Hooks are written in the file (config edit); /hooks lists them.",
    "mcp": "MCP servers are added with /mcp add.",
    "rules": "Saved permissions are changed with /permissions.",
    "services": "Services are written in the file (config edit).",
    "variants": "Variants are written in the file (config edit); /variant switches.",
}
CHANGED = Callable[[str, Any], str]


def config_command(state: ReplState, arguments: list[str]) -> bool:
    files = SettingsFiles(state.project, state.home, state.environ)

    def changed(name: str, value: Any) -> str:
        return _use_now(state, files, name, value)

    if not arguments and state.console.interactive:
        _menu(state.console, files, state.environ, make_dialog(state.console), changed, state)
        return True
    if arguments == ["move"]:
        raise ValueError("Move the folder while nailong is not running: nailong config move")
    _run(state.console, files, state.environ, arguments, changed, lambda: state.config)
    return True


def config_shell(
    arguments: list[str], console: Console, project: Path, home: Path, environ: Mapping[str, str]
) -> None:
    files = SettingsFiles(project, home, environ)
    if arguments == ["move"]:
        moved = move_user_directory(home)
        console.line(f"Your settings are now in {moved}." if moved else "There is nothing to move.")
        return
    _run(console, files, environ, arguments, lambda name, value: "", None)


def _run(
    console: Console,
    files: SettingsFiles,
    environ: Mapping[str, str],
    arguments: list[str],
    changed: CHANGED,
    live: Callable[[], CliConfig] | None,
) -> None:
    verb, *rest = arguments or ["list"]
    scope = USER
    while rest and rest[0] in {"--project", "--user"}:
        scope = PROJECT if rest.pop(0) == "--project" else USER
    if verb == "help":
        console.line("\n".join(f"  {line}" for line in USAGE))
    elif verb == "list" and not rest:
        _list(console, files, live)
    elif verb == "get" and len(rest) == 1:
        _known(rest[0])
        config, saved = _configs(files, live)
        console.line(_row(files, config, saved, rest[0]))
    elif verb == "set" and len(rest) > 1:
        name, text = rest[0], " ".join(rest[1:])
        _known(name)
        console.line(_save(files, name, value_of(name, text.removeprefix("= ")), scope, changed))
    elif verb == "unset" and len(rest) == 1:
        _known(rest[0])
        console.line(_save(files, rest[0], None, scope, changed))
    elif verb == "edit" and not rest:
        _edit(console, files, environ, scope)
    else:
        raise ValueError("Usage:\n  " + "\n  ".join(USAGE))


def _known(name: str) -> None:
    if name in ADVICE:
        raise ValueError(ADVICE[name])
    setting(name)


def _configs(
    files: SettingsFiles, live: Callable[[], CliConfig] | None
) -> tuple[CliConfig, CliConfig]:
    saved = files.config()
    return (live() if live else saved), saved


def _source(files: SettingsFiles, config: CliConfig, saved: CliConfig, name: str) -> str:
    if current(config, name) != current(saved, name):
        return SESSION
    return files.sources(saved).get(name, DEFAULT)


def _row(files: SettingsFiles, config: CliConfig, saved: CliConfig, name: str) -> str:
    source = _source(files, config, saved, name)
    return f"  {name:<28} {shown(current(config, name)):<24} {source:<13} {SETTINGS[name].about}"


def _list(console: Console, files: SettingsFiles, live: Callable[[], CliConfig] | None) -> None:
    config, saved = _configs(files, live)
    for name in SETTINGS:
        console.line(_row(files, config, saved, name))
    console.line(f"  yours: {files.path(USER)}")
    if not files.one_file:
        console.line(f"  this project's: {files.path(PROJECT)}")
    if config.ignored_project_keys:
        console.line(f"  ignored in the project: {', '.join(config.ignored_project_keys)}")
    if earlier_user_directory(files.home).is_dir():
        console.line("  `nailong config move` moves your settings to ~/.nailong.")


def _save(files: SettingsFiles, name: str, value: Any, scope: str, changed: CHANGED) -> str:
    path = files.save(name, value, scope)
    done = f"  {name} = {shown(value)}" if value is not None else f"  {name} was taken out"
    try:
        saved = files.config()
    except ConfigError as error:
        return f"{done}, saved in {path}. Still needed: {error}"
    source = files.sources(saved).get(name, DEFAULT)
    if scope == USER and source == PROJECT:
        return (
            f"{done}, saved in {path}. In this project it stays {shown(current(saved, name))}, "
            f"because {files.path(PROJECT)} sets it too."
        )
    if scope == PROJECT and value is not None and source != PROJECT:
        return (
            f"{done}, saved in {path}, but it is not used: a project may not send your key or "
            "your conversation to another service."
        )
    return f"{done}, saved in {path}. {changed(name, current(saved, name))}".rstrip()


def _use_now(state: ReplState, files: SettingsFiles, name: str, value: Any) -> str:
    from .turns import switch_agent

    later = "It counts from the next start of nailong."
    live = state.parts.mode.value if name == "permission_mode" else current(state.config, name)
    if live == value:
        return ""
    if not SETTINGS[name].at_once or (state.config.offline and name in {"web", "web_search"}):
        return later
    if name == "model":
        state.config = state.config.with_model(value)
        state.parts.config = state.config
        switch_agent(state, setup=state.model_factory(state.config, state.environ))
    elif name == "permission_mode":
        state.config = replace(state.config, permission_mode=value)
        state.parts.config = state.config
        switch_agent(state, mode=value)
    else:
        state.config = replace(state.config, **{name: value})
        state.parts.config = state.config
        if name == "max_budget_usd":
            state.parts.spending.budget = None if value is None else Decimal(str(value))
        switch_agent(state)
    return "It is in use now."


def _edit(console: Console, files: SettingsFiles, environ: Mapping[str, str], scope: str) -> None:
    path = files.path(scope)
    if not console.interactive:
        raise ValueError(f"An editor needs a terminal. The file is {path}.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    open_editor(environ, path, "look at the file before you go on")
    problem = files.problem()
    console.line(
        f"  This has to be put right before nailong can start: {problem}"
        if problem
        else f"  {path} is in order. Changes count from the next start of nailong."
    )


def _menu(
    console: Console,
    files: SettingsFiles,
    environ: Mapping[str, str],
    dialog: Dialog,
    changed: CHANGED,
    state: ReplState,
) -> None:
    names = [name for name, known in SETTINGS.items() if known.common]
    while True:
        saved = files.config()
        rows = [
            f"{name:<20} {shown(current(state.config, name)):<22} {SETTINGS[name].about}"
            for name in names
        ]
        more = ["Every other setting"] if len(names) < len(SETTINGS) else []
        try:
            picked = dialog.select("Settings", [*rows, *more, "Open the file", "Done"])
        except SetupCancelled:
            return
        if picked == len(rows) + len(more) + 1:
            return
        try:
            if picked < len(rows):
                console.line(_ask(files, dialog, names[picked], state.config, saved, changed))
            elif more and picked == len(rows):
                names = list(SETTINGS)
            else:
                _edit(console, files, environ, USER)
        except SetupCancelled:
            continue
        except ValueError as error:
            console.error(str(error))


def _ask(
    files: SettingsFiles,
    dialog: Dialog,
    name: str,
    config: CliConfig,
    saved: CliConfig,
    changed: CHANGED,
) -> str:
    known = SETTINGS[name]
    now = current(config, name)
    source = _source(files, config, saved, name)
    title = f"{name}: {known.about}. Now {shown(now)} ({source})."
    back = f"Back to the default ({shown(default_of(name))})"
    choices = ["on", "off"] if known.kind is bool else list(known.choices)
    can_go_back = source in (USER, PROJECT) and name not in {"model", "provider"}
    if choices:
        options = [*choices, *([back] if can_go_back else [])]
        picked = dialog.select(title, options)
        value = None if picked == len(choices) else value_of(name, choices[picked])
    else:
        if can_go_back and dialog.select(title, ["Change it", back]) == 1:
            value = None
        else:
            typed = dialog.text(f"{name} ({known.about})", default="" if not now else shown(now))
            value = value_of(name, typed)
    if value is None:
        return _save(files, name, None, source, changed)
    scope = USER
    if PROJECT in files.scopes(name):
        where = ["For you, in every project", "For this project only"]
        scope = (USER, PROJECT)[dialog.select(f"Save {name} = {shown(value)}", where)]
    return _save(files, name, value, scope, changed)
