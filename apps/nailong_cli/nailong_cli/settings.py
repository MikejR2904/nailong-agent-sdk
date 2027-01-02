"""Every setting a person can change with /config or ``nailong config``, and how a change is saved.

Hooks, MCP servers, services, prices and the other tables have commands of their own or are written
in the file.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import (
    DEFAULTS,
    EDITING_MODES,
    MODES,
    OTLP_PARTS,
    PROVIDERS,
    SANDBOXES,
    TASK_FILES,
    TOOL_MODES,
    USER_ONLY,
    CliConfig,
    ConfigError,
    MissingSettingsError,
    _read,
    load_config,
    project_config_path,
    user_config_path,
)
from .settings_file import edited
from .storage import atomic_write

USER, PROJECT, DEFAULT, SESSION = "user", "project", "default", "this session"
WORDS = {"true": True, "on": True, "yes": True, "false": False, "off": False, "no": False}
NO_SERVICE_YET = {"provider": "anthropic", "model": "not-set-yet", "api_key_env": "NOT_SET_YET"}


@dataclass(frozen=True)
class Setting:
    about: str
    kind: type
    choices: tuple[str, ...] = ()
    at_once: bool = False
    common: bool = False


def _s(about: str, kind: type, *choices: str, now: bool = False, common: bool = False) -> Setting:
    return Setting(about, kind, choices, now, common)


SETTINGS: dict[str, Setting] = {
    "model": _s("the model, or SERVICE:MODEL", str, now=True, common=True),
    "small_model": _s("a cheaper model for notes and summaries", str, now=True, common=True),
    "fallback_models": _s("models to try when the main one fails", list),
    "permission_mode": _s("what may happen without asking you", str, *MODES, now=True, common=True),
    "sandbox": _s("where commands run", str, *SANDBOXES, common=True),
    "require_sandbox": _s("refuse every command while none is sandboxed", bool, common=True),
    "web": _s("let the agent fetch pages", bool, now=True, common=True),
    "web_search": _s("let the agent search the web", bool, now=True, common=True),
    "offline": _s("refuse whatever reaches beyond your network", bool, common=True),
    "max_steps": _s("model steps in one turn", int, now=True, common=True),
    "max_budget_usd": _s("stop when a run has spent this much", float, now=True, common=True),
    "context_tokens": _s("how much the model is sent each step", int, now=True, common=True),
    "autocompact": _s("summarise old turns by itself", bool, now=True, common=True),
    "turn_notes": _s("send older turns as short notes", bool, now=True, common=True),
    "project_state_tokens": _s(
        "room for the state of the project in each message, 0 for none", int
    ),
    "show_reasoning": _s("show the model's reasoning as it streams", bool, common=True),
    "notify": _s("ring the terminal bell when a turn ends", bool, now=True, common=True),
    "startup_art": _s("Nailong on the start screen", bool, common=True),
    "theme": _s("colours of the prompt", str, common=True),
    "editing_mode": _s("keys of the prompt", str, *EDITING_MODES, common=True),
    "instructions": _s("extra instructions in every request", str, now=True),
    "instruction_files": _s("more files with instructions", list),
    "skills_off": _s("skills the agent is not offered", list),
    "tool_result_chars": _s("how much of a tool result is sent in full", int, now=True),
    "format_on_edit": _s("run a formatter after an edit", bool, common=True),
    "diagnostics_on_edit": _s("run a linter after an edit", bool, common=True),
    "lsp_on_edit": _s("ask language servers about edited files", bool),
    "add_dirs": _s("more folders the agent may use", list),
    "ssh_hosts": _s("hosts the agent may open a shell on", list),
    "hook_env": _s("more environment variables for hooks", list),
    "docker_image": _s("image for commands in Docker", str),
    "provider": _s("how the service is spoken to", str, *PROVIDERS),
    "base_url": _s("address of the service, or its short name", str),
    "api_key_env": _s("name of the variable or saved key", str),
    "service": _s("the service in use, one of [services.NAME]", str),
    "allow_insecure_http": _s("allow plain HTTP beyond this machine", bool),
    "tool_mode": _s("how tools are offered to the model", str, *TOOL_MODES),
    "max_tokens": _s("longest reply of the model", int),
    "invalid_output_retries": _s("how often an unusable reply is asked again", int, now=True),
    "timeout_seconds": _s("longest wait for the service", float),
    "model_timeout_seconds": _s("longest model call; 0 is no limit", float, now=True),
    "tool_timeout_seconds": _s("longest tool call; 0 is no limit", float, now=True),
    "run_deadline_seconds": _s("longest turn; 0 is no limit", float, now=True),
    "checkpoint_interval_seconds": _s("how often a run is signed; 0 is at its end", float),
    "team_parallel": _s("/plan tasks at the same time", int, now=True),
    "task_attempts": _s("tries of a /plan task", int, now=True),
    "task_files": _s("whether /plan tasks edit copies", str, *TASK_FILES, now=True),
    "task_check": _s("command that judges a /plan result", str, now=True),
    "task_review": _s("another agent judges it", str, "auto", "true", "false", now=True),
    "task_review_model": _s("model of that second agent", str, now=True),
    "task_safe_commands": _s("commands allowed before a result is judged", list, now=True),
    "task_copy_files": _s("most files of a project that is copied", int, now=True),
    "task_copy_mb": _s("most megabytes of a project that is copied", int, now=True),
    "task_shared_folders": _s("folders every copy shares", list, now=True),
    "embedding_model": _s("model for search by meaning", str),
    "embedding_base_url": _s("address of that model's service", str),
    "otlp_endpoint": _s("OpenTelemetry collector to send runs to", str),
    "otlp_include": _s(f"what is sent: {', '.join(OTLP_PARTS)}", list),
    "authorization_policy": _s("file that says who may decide which calls", str),
    "evidence_profile": _s("file that names an outside recorder", str),
}


def setting(name: str) -> Setting:
    if name in SETTINGS:
        return SETTINGS[name]
    near = [known for known in SETTINGS if name.lower().replace("-", "_") in known]
    hint = f" Did you mean {', '.join(near[:4])}?" if name and near else ""
    raise ValueError(f'There is no setting "{name}" to change here.{hint}')


def value_of(name: str, text: str) -> Any:
    """What a person typed, as the kind of value this setting holds."""

    known, text = setting(name), text.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    word = WORDS.get(text.lower())
    if known.kind is bool:
        if word is None:
            raise ValueError(f'{name} is on or off, not "{text}".')
        return word
    if known.choices:
        if text not in known.choices:
            raise ValueError(f'{name} is one of {", ".join(known.choices)}, not "{text}".')
        return word if word is not None else text
    if known.kind is list:
        return _list_of(name, text)
    if known.kind in (int, float):
        try:
            number = float(text.replace("_", ""))
        except ValueError:
            raise ValueError(f'{name} is a number, not "{text}".') from None
        if number.is_integer():
            return int(number)
        if known.kind is int or number != number or number in (float("inf"), float("-inf")):
            raise ValueError(f'{name} is a whole number, not "{text}".')
        return number
    if not text:
        raise ValueError(f"{name} needs a value. To go back to the default, use unset.")
    return text


def _list_of(name: str, text: str) -> list[str]:
    if text.startswith("["):
        try:
            found = json.loads(text)
        except ValueError as error:
            raise ValueError(f"{name} is not a list that can be read: {error}") from None
        if any(not isinstance(item, str) for item in found):
            raise ValueError(f"{name} is a list of texts, not {text}.")
        return found
    return [item.strip() for item in text.split(",") if item.strip()]


def shown(value: Any) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if value is None or value == "" or value == ():
        return "(not set)"
    if isinstance(value, list | tuple):
        return ", ".join(str(item) for item in value)
    return f"{value:g}" if isinstance(value, float) else str(value)


def current(config: CliConfig, name: str) -> Any:
    return config.model_ref if name == "model" else getattr(config, name)


@dataclass(frozen=True)
class SettingsFiles:
    """The two files settings are in. The project's wins where both name one."""

    project: Path
    home: Path
    environ: Mapping[str, str]

    def path(self, scope: str) -> Path:
        return user_config_path(self.home) if scope == USER else project_config_path(self.project)

    @property
    def one_file(self) -> bool:
        return self.path(USER) == self.path(PROJECT)

    def config(self, pending: Mapping[Path, str] | None = None) -> CliConfig:
        return load_config(self.project, home=self.home, environ=self.environ, pending=pending)

    def sources(self, config: CliConfig) -> dict[str, str]:
        """Where each setting that is not at its default was set."""

        found = dict.fromkeys(_read(self.path(USER)), USER)
        if not self.one_file:
            for name in _read(self.path(PROJECT)):
                if name not in config.ignored_project_keys:
                    found[name] = PROJECT
        return found

    def scopes(self, name: str) -> tuple[str, ...]:
        return (USER,) if self.one_file or name in USER_ONLY else (USER, PROJECT)

    def save(self, name: str, value: Any, scope: str) -> Path:
        """Write one setting, None to take it away. A change that is not valid is not saved."""

        setting(name)
        path = self.path(scope)
        if scope not in self.scopes(name):
            raise ValueError(
                f"{name} can only be set for you, not by a project: {self.path(USER)}."
                if name in USER_ONLY
                else f"{path} is your own settings file, so leave out --project."
            )
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        new = edited(text, values={name: value})
        self._check({path: new})
        atomic_write(path, new)
        return path

    def _check(self, pending: Mapping[Path, str]) -> None:
        try:
            self.config(pending)
        except MissingSettingsError:
            load_config(
                self.project,
                home=self.home,
                environ=self.environ,
                pending=pending,
                overrides=NO_SERVICE_YET,
            )

    def problem(self) -> str:
        try:
            self.config()
        except ConfigError as error:
            return str(error)
        return ""


def default_of(name: str) -> Any:
    return DEFAULTS.get(name)
