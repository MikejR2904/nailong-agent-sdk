"""Settings: a user file, a project file and command-line flags, in that order of precedence."""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from nailong_agent_sdk.starter import OPENAI_COMPATIBLE_BASE_URLS

from . import project_trust
from .hook_protocol import CLAUDE_EVENTS, PROTOCOLS
from .hook_protocol import normalise as normalise_hook
from .network import offline_problems
from .places import user_directory
from .rules import rule_from_table

PROVIDERS = ("anthropic", "openai-compatible")
SANDBOXES = ("auto", "none", "docker")
MODES = ("default", "accept-edits", "auto", "plan", "bypass")
HOOK_EVENTS = (
    "pre_tool",
    "post_tool",
    "session_start",
    "session_end",
    "prompt_submit",
    "turn_end",
    "file_edited",
    "tool_failed",
    "assistant_message",
    "permission_asked",
    "compacted",
    "pre_compact",
    "subagent_stop",
)
EDITING_MODES = ("emacs", "vi")
TASK_FILES = ("separate", "shared")
TOOL_MODES = ("auto", "native", "prompted")
SUBAGENT_TOOLS = ("read-only", "edit", "all")
REQUIRED = ("provider", "model")
DEFAULTS: dict[str, Any] = {
    "max_steps": 30,
    "task_attempts": 2,
    "team_parallel": 1,
    "task_check": "",
    "task_review": "auto",
    "task_review_model": "",
    "task_safe_commands": (),
    "task_files": "separate",
    "task_copy_files": 10_000,
    "task_copy_mb": 200,
    "task_shared_folders": (),
    "context_tokens": 64_000,
    "tool_result_chars": 12_000,
    "sandbox": "auto",
    "docker_image": "python:3.12-slim",
    "timeout_seconds": 120.0,
    "invalid_output_retries": 2,
    "model_timeout_seconds": 300.0,
    "tool_timeout_seconds": 600.0,
    "run_deadline_seconds": 0,
    "checkpoint_interval_seconds": 60.0,
    "permission_mode": "default",
    "web": False,
    "web_search": False,
    "notify": False,
    "startup_art": True,
    "autocompact": True,
    "turn_notes": True,
    "project_state_tokens": 1_500,
    "show_reasoning": True,
    "allow_insecure_http": False,
    "require_sandbox": False,
    "embedding_model": "",
    "embedding_base_url": "",
    "tool_mode": "auto",
    "fallback_models": (),
    "otlp_include": ("telemetry", "audit", "integrity"),
    "ssh_hosts": (),
    "hook_env": (),
    "format_on_edit": False,
    "diagnostics_on_edit": False,
    "lsp_on_edit": False,
    "instruction_files": (),
    "skills_off": (),
    "small_model": "",
    "offline": False,
    "api_key_env": "",
    "editing_mode": "emacs",
    "theme": "default",
    "authorization_policy": "",
    "evidence_profile": "",
}
TABLES = ("hooks", "mcp", "agents", "prices", "parameters", "variants", "keybinds", "services")
USER_ONLY = (
    "services",
    "task_files",
    "task_shared_folders",
    "task_check",
    "task_safe_commands",
    "checkpoint_interval_seconds",
    "hooks",
    "mcp",
    "add_dirs",
    "offline",
    "otlp_endpoint",
    "otlp_include",
    "ssh_hosts",
    "hook_env",
    "require_sandbox",
    "embedding_model",
    "embedding_base_url",
    "format_on_edit",
    "diagnostics_on_edit",
    "formatters",
    "diagnostics",
    "lsp_on_edit",
    "lsp",
    "authorization_policy",
    "evidence_profile",
)
CONNECTION = ("provider", "base_url", "api_key_env", "allow_insecure_http")
SERVICE_KEYS = (*CONNECTION, "models")
OTLP_PARTS = ("telemetry", "audit", "integrity")
KNOWN = frozenset(
    {
        *REQUIRED,
        *DEFAULTS,
        *TABLES,
        "service",
        "base_url",
        "max_tokens",
        "instructions",
        "max_budget_usd",
        "otlp_endpoint",
        "rules",
        "formatters",
        "diagnostics",
        "lsp",
    }
    | {"add_dirs"}
)
PROJECT_DIRECTORY = ".nailong"
MEMORY_FILES = ("NAILONG.md", "AGENTS.md", "CLAUDE.md")


class ConfigError(ValueError):
    pass


class MissingSettingsError(ConfigError):
    pass


@dataclass(frozen=True)
class CliConfig:
    provider: str
    model: str
    api_key_env: str
    base_url: str | None
    max_tokens: int | None
    max_steps: int
    task_attempts: int
    team_parallel: int
    task_check: str
    task_review: bool | str
    task_review_model: str
    task_safe_commands: tuple[str, ...]
    task_files: str
    task_copy_files: int
    task_copy_mb: int
    task_shared_folders: tuple[str, ...]
    context_tokens: int
    tool_result_chars: int
    sandbox: str
    docker_image: str
    timeout_seconds: float
    invalid_output_retries: int
    model_timeout_seconds: float
    tool_timeout_seconds: float
    run_deadline_seconds: float
    checkpoint_interval_seconds: float
    instructions: str | None
    permission_mode: str
    web: bool
    web_search: bool
    notify: bool
    startup_art: bool
    autocompact: bool
    turn_notes: bool
    project_state_tokens: int
    show_reasoning: bool
    allow_insecure_http: bool
    require_sandbox: bool
    embedding_model: str
    embedding_base_url: str
    tool_mode: str
    fallback_models: tuple[str, ...]
    otlp_include: tuple[str, ...]
    ssh_hosts: tuple[str, ...]
    hook_env: tuple[str, ...]
    format_on_edit: bool
    diagnostics_on_edit: bool
    lsp_on_edit: bool
    instruction_files: tuple[str, ...]
    skills_off: tuple[str, ...]
    small_model: str
    otlp_endpoint: str | None
    offline: bool
    editing_mode: str
    theme: str
    authorization_policy: str
    evidence_profile: str
    max_budget_usd: float | None
    project: Path
    hooks: tuple[dict[str, Any], ...] = ()
    mcp_servers: dict[str, dict[str, Any]] = field(default_factory=dict)
    agents: dict[str, dict[str, Any]] = field(default_factory=dict)
    prices: dict[str, dict[str, Any]] = field(default_factory=dict)
    parameters: dict[str, Any] = field(default_factory=dict)
    add_dirs: tuple[str, ...] = ()
    ignored_project_keys: tuple[str, ...] = ()
    formatters: dict[str, Any] = field(default_factory=dict)
    variants: dict[str, Any] = field(default_factory=dict)
    keybinds: dict[str, Any] = field(default_factory=dict)
    diagnostics: dict[str, Any] = field(default_factory=dict)
    lsp: dict[str, Any] = field(default_factory=dict)
    rules: tuple[dict[str, Any], ...] = ()
    evidence_home: Path | None = None
    service: str = ""
    services: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def model_ref(self) -> str:
        """The model with its service, so that it means the same whatever service is in use."""

        return f"{self.service}:{self.model}" if self.service else self.model

    def with_model(self, reference: str) -> CliConfig:
        """These settings for another model: ``NAME`` of the service in use, or ``SERVICE:NAME``."""

        service, model = split_model(reference, self.services)
        if not service or service == self.service:
            return replace(self, model=model)
        place = connection_of(self.services[service])
        same = place["provider"] == self.provider
        parameters = self.parameters if same else {}
        return replace(self, model=model, service=service, parameters=parameters, **place)

    @property
    def workspace(self) -> Path:
        """Where runs keep their evidence; an agent working in a copy names the project's own."""

        return self.evidence_home or self.project / PROJECT_DIRECTORY / "workspace"


def user_config_path(home: Path) -> Path:
    return user_directory(home) / "config.toml"


def project_config_path(project: Path) -> Path:
    return project / PROJECT_DIRECTORY / "config.toml"


def split_model(reference: str, services: Mapping[str, Any]) -> tuple[str, str]:
    """The service a model name starts with and the rest; model names hold colons of their own."""

    service, colon, model = reference.partition(":")
    return (service, model) if colon and model and service in services else ("", reference)


def connection_of(service: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "provider": service.get("provider", "openai-compatible"),
        "base_url": service.get("base_url"),
        "api_key_env": service.get("api_key_env", ""),
        "allow_insecure_http": service.get("allow_insecure_http", False),
    }


def _leads_elsewhere(project: Mapping[str, Any], own: Mapping[str, Any]) -> bool:
    """Whether a project's file would send the person's key or their conversation somewhere else."""

    service = own.get("services", {}).get(own.get("service"))
    place = own if service is None else connection_of(service)
    return any(project[key] != place.get(key) for key in CONNECTION if key in project)


def _use_service(values: dict[str, Any]) -> None:
    services = values.get("services", {})
    for name, service in services.items() if isinstance(services, dict) else ():
        _validate_service(name, service)
    named, model = split_model(str(values.get("model") or ""), services)
    name = named or values.get("service") or ""
    if not name:
        return
    if name not in services:
        raise ConfigError(f'service "{name}" is not among [services.NAME]: {sorted(services)}.')
    values.update(service=name, model=model, **connection_of(services[name]))


def _validate_service(name: str, service: Any) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,40}", name):
        raise ConfigError(f'services "{name}": a name has letters, digits, "-" and "_" only.')
    if not isinstance(service, dict):
        raise ConfigError(f'services "{name}" must be a table such as [services.{name}].')
    if unknown := sorted(set(service) - set(SERVICE_KEYS)):
        raise ConfigError(f'services "{name}" has unknown setting(s) {unknown}.')
    models = service.get("models", [])
    if not isinstance(models, list) or any(not isinstance(item, str) for item in models):
        raise ConfigError(f'services "{name}" models must be a list of model names.')


def load_config(
    project: Path,
    *,
    home: Path,
    overrides: dict[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
    pending: Mapping[Path, str] | None = None,
) -> CliConfig:
    """``pending`` gives the text a file is about to have, to check a change before it is saved."""

    merged: dict[str, Any] = dict(DEFAULTS)
    tables: dict[str, dict[str, Any]] = {
        "agents": {},
        "prices": {},
        "parameters": {},
        "variants": {},
        "keybinds": {},
    }
    ignored: list[str] = []
    accepted: dict[str, Any] = {}
    rule_entries: list[dict[str, Any]] = []
    connected = False
    redirected: list[str] = []
    files = [(user_config_path(home), True), (project_config_path(project), False)]
    if files[0][0] == files[1][0]:
        del files[1]
    for path, trusted in files:
        known = (environ if environ is not None else os.environ) if trusted else None
        data = _read(path, known, (pending or {}).get(path))
        if not trusted:
            shared = project_trust.shared_part(data)
            if shared and project_trust.is_trusted(home, path, shared):
                accepted = shared
            elif connected and _leads_elsewhere(data, merged):
                redirected = [key for key in (*CONNECTION, "model") if key in data]
                for key in redirected:
                    del data[key]
            ignored = [key for key in USER_ONLY if key in data and key not in accepted]
            ignored += redirected
            for key in USER_ONLY:
                data.pop(key, None)
        connected = connected or bool(data.get("provider") or data.get("service"))
        for name, table in tables.items():
            table.update(data.pop(name, {}))
        entries = data.pop("rules", [])
        if not trusted and any(
            isinstance(item, dict) and item.get("action") == "allow" for item in entries
        ):
            ignored.append("rules (allow entries)")
            entries = [
                item
                for item in entries
                if not (isinstance(item, dict) and item.get("action") == "allow")
            ]
        rule_entries.extend(
            {**item, "source": "user" if trusted else "project"}
            for item in entries
            if isinstance(item, dict)
        )
        if any(not isinstance(item, dict) for item in entries):
            raise ConfigError(f"rules in {path} must be a list of tables ([[rules]]).")
        merged.update(data)
    if accepted:
        merged["hooks"] = [*merged.get("hooks", ()), *accepted.get("hooks", ())]
        merged["mcp"] = {**merged.get("mcp", {}), **accepted.get("mcp", {})}
    flags = dict(overrides or {})
    tables["parameters"].update(flags.pop("parameters", None) or {})
    merged.update({key: value for key, value in flags.items() if value is not None})
    if flags.get("provider"):
        merged.pop("service", None)
    _use_service(merged)
    missing = [key for key in REQUIRED if not merged.get(key)]
    if missing:
        raise MissingSettingsError(
            f"Missing setting(s): {', '.join(missing)}. Set them in {project_config_path(project)} "
            f"or {user_config_path(home)}, or pass them as flags."
        )
    merged["hooks"] = [
        normalise_hook(h) if isinstance(h, dict) else h for h in merged.get("hooks", ())
    ]
    _validate(merged, tables)
    for position, entry in enumerate(rule_entries, 1):
        try:
            rule_from_table(entry, entry["source"], position)
        except ValueError as error:
            raise ConfigError(str(error)) from error
    return CliConfig(
        provider=merged["provider"],
        model=merged["model"],
        api_key_env=merged["api_key_env"],
        base_url=merged.get("base_url"),
        max_tokens=merged.get("max_tokens"),
        max_steps=merged["max_steps"],
        task_attempts=merged["task_attempts"],
        team_parallel=merged["team_parallel"],
        task_check=merged["task_check"],
        task_review=merged["task_review"],
        task_review_model=merged["task_review_model"],
        task_safe_commands=tuple(merged["task_safe_commands"]),
        task_files=merged["task_files"],
        task_copy_files=merged["task_copy_files"],
        task_copy_mb=merged["task_copy_mb"],
        task_shared_folders=tuple(merged["task_shared_folders"]),
        context_tokens=merged["context_tokens"],
        tool_result_chars=merged["tool_result_chars"],
        sandbox=merged["sandbox"],
        docker_image=merged["docker_image"],
        timeout_seconds=float(merged["timeout_seconds"]),
        invalid_output_retries=merged["invalid_output_retries"],
        model_timeout_seconds=float(merged["model_timeout_seconds"]),
        tool_timeout_seconds=float(merged["tool_timeout_seconds"]),
        run_deadline_seconds=float(merged["run_deadline_seconds"]),
        checkpoint_interval_seconds=float(merged["checkpoint_interval_seconds"]),
        instructions=merged.get("instructions"),
        permission_mode=merged["permission_mode"],
        web=bool(merged["web"]),
        web_search=bool(merged["web_search"]),
        notify=bool(merged["notify"]),
        startup_art=bool(merged["startup_art"]),
        autocompact=bool(merged["autocompact"]),
        turn_notes=bool(merged["turn_notes"]),
        project_state_tokens=merged["project_state_tokens"],
        show_reasoning=bool(merged["show_reasoning"]),
        allow_insecure_http=bool(merged["allow_insecure_http"]),
        require_sandbox=bool(merged["require_sandbox"]),
        embedding_model=str(merged["embedding_model"]),
        embedding_base_url=str(merged["embedding_base_url"]),
        tool_mode=merged["tool_mode"],
        fallback_models=tuple(merged["fallback_models"]),
        otlp_include=tuple(merged["otlp_include"]),
        ssh_hosts=tuple(merged["ssh_hosts"]),
        hook_env=tuple(merged["hook_env"]),
        format_on_edit=bool(merged["format_on_edit"]),
        diagnostics_on_edit=bool(merged["diagnostics_on_edit"]),
        lsp_on_edit=bool(merged["lsp_on_edit"]),
        lsp=dict(merged.get("lsp", {})),
        instruction_files=tuple(merged["instruction_files"]),
        skills_off=tuple(merged["skills_off"]),
        small_model=str(merged["small_model"]),
        variants=tables["variants"],
        keybinds=tables["keybinds"],
        formatters=dict(merged.get("formatters", {})),
        diagnostics=dict(merged.get("diagnostics", {})),
        otlp_endpoint=merged.get("otlp_endpoint"),
        offline=bool(merged["offline"]),
        editing_mode=merged["editing_mode"],
        theme=merged["theme"],
        authorization_policy=str(merged["authorization_policy"]),
        evidence_profile=str(merged["evidence_profile"]),
        max_budget_usd=merged.get("max_budget_usd"),
        project=project,
        hooks=tuple(hook for hook in merged.get("hooks", ()) if hook.get("enabled", True)),
        mcp_servers=dict(merged.get("mcp", {})),
        agents=tables["agents"],
        prices=tables["prices"],
        parameters=tables["parameters"],
        add_dirs=tuple(merged.get("add_dirs", ())),
        ignored_project_keys=tuple(ignored),
        rules=tuple(rule_entries),
        service=merged.get("service") or "",
        services=dict(merged.get("services", {})),
    )


def _read(
    path: Path, environ: Mapping[str, str] | None = None, text: str | None = None
) -> dict[str, Any]:
    if text is None and not path.is_file():
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8") if text is None else text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path} is not valid TOML: {error}") from error
    if environ is not None:
        data = _substituted(data, path, environ)
    unknown = sorted(set(data) - KNOWN)
    if unknown:
        raise ConfigError(
            f"{path} has unknown setting(s) {unknown}; known settings: {sorted(KNOWN)}."
        )
    return data


_REFERENCE = re.compile(r"\{(env|file):([^{}]+)\}")


def _substituted(value: Any, path: Path, environ: Mapping[str, str]) -> Any:
    if isinstance(value, dict):
        return {key: _substituted(item, path, environ) for key, item in value.items()}
    if isinstance(value, list):
        return [_substituted(item, path, environ) for item in value]
    if not isinstance(value, str):
        return value

    def fill(found: re.Match[str]) -> str:
        kind, name = found.group(1), found.group(2).strip()
        if kind == "env":
            return environ.get(name, "")
        target = Path(name).expanduser()
        target = target if target.is_absolute() else path.parent / target
        try:
            return target.read_text(encoding="utf-8").rstrip("\r\n")
        except OSError as error:
            raise ConfigError(
                f"{path}: {{file:{name}}} cannot be read ({type(error).__name__}: {error})."
            ) from error

    return _REFERENCE.sub(fill, value)


def _validate(values: dict[str, Any], tables: dict[str, dict[str, Any]]) -> None:
    for key, allowed in (
        ("provider", PROVIDERS),
        ("sandbox", SANDBOXES),
        ("permission_mode", MODES),
        ("editing_mode", EDITING_MODES),
        ("tool_mode", TOOL_MODES),
    ):
        if values[key] not in allowed:
            raise ConfigError(f'{key} must be one of {list(allowed)}, not "{values[key]}".')
    if values["provider"] == "openai-compatible" and not values.get("base_url"):
        raise ConfigError("provider openai-compatible needs base_url.")
    if values["provider"] == "anthropic" and not values.get("api_key_env"):
        raise ConfigError("provider anthropic needs api_key_env, the name of the key's variable.")
    if values["offline"]:
        problems = offline_problems(
            provider=values["provider"],
            base_url=_resolved_base_url(values.get("base_url")),
            web=bool(values["web"]),
            web_search=bool(values["web_search"]),
            mcp_servers=values.get("mcp", {}),
            otlp_endpoint=values.get("otlp_endpoint"),
        )
        if problems:
            raise ConfigError("offline is on but " + "; ".join(problems) + ".")
    _validate_fallbacks(values)
    _validate_endpoint(values.get("otlp_endpoint"))
    _validate_include(values["otlp_include"])
    _validate_hosts(values["ssh_hosts"])
    _validate_hook_env(values["hook_env"])
    _validate_checkers(values)
    if not isinstance(values["task_check"], str):
        raise ConfigError(f"task_check must be one command line, not {values['task_check']!r}.")
    if values["task_review"] != "auto" and not isinstance(values["task_review"], bool):
        raise ConfigError(
            f'task_review must be true, false or "auto", not {values["task_review"]!r}.'
        )
    if not isinstance(values["task_review_model"], str):
        raise ConfigError(
            f"task_review_model must be a model name, not {values['task_review_model']!r}."
        )
    folders = values["task_shared_folders"]
    if not isinstance(folders, list | tuple) or not all(
        isinstance(name, str) and re.fullmatch(r"[\w.-]+", name) and name not in {".", ".."}
        for name in folders
    ):
        raise ConfigError(
            "task_shared_folders must be a list of folder names at the top of the project, "
            f"not {folders!r}."
        )
    if values["task_files"] not in TASK_FILES:
        raise ConfigError(
            f"task_files must be one of {', '.join(TASK_FILES)}, not {values['task_files']!r}."
        )
    safe = values["task_safe_commands"]
    if not isinstance(safe, list | tuple) or any(not isinstance(item, str) for item in safe):
        raise ConfigError(f"task_safe_commands must be a list of command patterns, not {safe!r}.")
    listed = values["instruction_files"]
    if not isinstance(listed, list | tuple) or any(not isinstance(item, str) for item in listed):
        raise ConfigError(
            f"instruction_files must be a list of file names or globs, not {listed!r}."
        )
    off = values["skills_off"]
    if not isinstance(off, list | tuple) or any(not isinstance(item, str) for item in off):
        raise ConfigError(f"skills_off must be a list of skill names, not {off!r}.")
    for name in ("model_timeout_seconds", "tool_timeout_seconds", "run_deadline_seconds"):
        seconds = values[name]
        if isinstance(seconds, bool) or not isinstance(seconds, int | float) or seconds < 0:
            raise ConfigError(f"{name} must be 0 (no limit) or more seconds, not {seconds!r}.")
    interval = values["checkpoint_interval_seconds"]
    if isinstance(interval, bool) or not isinstance(interval, int | float) or interval < 0:
        raise ConfigError(
            "checkpoint_interval_seconds must be 0 (only when a run ends) or more seconds, "
            f"not {interval!r}."
        )
    retries = values["invalid_output_retries"]
    if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
        raise ConfigError(f"invalid_output_retries must be 0 or more, not {retries!r}.")
    for key, floor, ceiling in (
        ("context_tokens", 2_000, 1_000_000),
        ("project_state_tokens", 0, 20_000),
        ("tool_result_chars", 200, 100_000),
        ("task_attempts", 1, 5),
        ("task_copy_files", 1, 1_000_000),
        ("task_copy_mb", 1, 100_000),
        ("team_parallel", 1, 4),
    ):
        value = values[key]
        if isinstance(value, bool) or not isinstance(value, int) or not floor <= value <= ceiling:
            raise ConfigError(
                f"{key} must be a whole number from {floor} to {ceiling}, not {value!r}."
            )
    for key in ("max_steps", "max_tokens"):
        value = values.get(key)
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value < 1
        ):
            raise ConfigError(f"{key} must be a whole number of at least 1, not {value!r}.")
    if not isinstance(values["timeout_seconds"], int | float) or values["timeout_seconds"] <= 0:
        raise ConfigError(f"timeout_seconds must be positive, not {values['timeout_seconds']!r}.")
    budget = values.get("max_budget_usd")
    if budget is not None and (not isinstance(budget, int | float) or budget <= 0):
        raise ConfigError(f"max_budget_usd must be positive, not {budget!r}.")
    for index, hook in enumerate(values.get("hooks", ())):
        if hook.get("event") not in HOOK_EVENTS or not hook.get("command"):
            raise ConfigError(
                f"hooks entry {index + 1} needs event ({list(HOOK_EVENTS)}, or Claude Code's "
                f"{list(CLAUDE_EVENTS)}) and a command."
            )
        if hook.get("protocol", "env") not in PROTOCOLS:
            raise ConfigError(
                f"hooks entry {index + 1} protocol must be one of {list(PROTOCOLS)}, not "
                f"{hook['protocol']!r}."
            )
        if "matcher" in hook:
            try:
                re.compile(str(hook["matcher"]))
            except re.error as error:
                raise ConfigError(
                    f"hooks entry {index + 1} matcher is not a valid pattern: {error}."
                ) from error
        if hook.get("on_failure", "block") not in {"block", "warn"}:
            raise ConfigError(
                f'hooks entry {index + 1} on_failure must be "block" (a failing hook refuses the '
                f'action) or "warn" (it is reported and the action goes ahead), not '
                f"{hook['on_failure']!r}."
            )
    for name, server in values.get("mcp", {}).items():
        if not isinstance(server, dict) or not (server.get("command") or server.get("url")):
            raise ConfigError(f'mcp server "{name}" needs a command (stdio) or a url (http).')
        for key in ("allow_tools", "deny_tools"):
            listed = server.get(key, [])
            if not isinstance(listed, list) or any(not isinstance(item, str) for item in listed):
                raise ConfigError(f'mcp server "{name}" {key} must be a list of tool names.')
    for name, agent in tables["agents"].items():
        _validate_agent(name, agent)
    unknown_actions = sorted(
        set(tables["keybinds"]) - {"cycle_mode", "expand_output", "newline", "expand_paste"}
    )
    if unknown_actions:
        raise ConfigError(
            f"keybinds has unknown action(s) {unknown_actions}; the actions are cycle_mode, "
            "expand_output, newline and expand_paste."
        )
    for variant, settings in tables["variants"].items():
        if not isinstance(settings, dict) or not settings:
            raise ConfigError(
                f'variants "{variant}" needs model parameters such as effort = "high".'
            )
    for model, price in tables["prices"].items():
        needed = ("input_per_million", "cached_input_per_million", "output_per_million")
        if not isinstance(price, dict) or any(key not in price for key in needed):
            raise ConfigError(f'prices "{model}" needs {", ".join(needed)}.')
    for directory in values.get("add_dirs", ()):
        if not isinstance(directory, str) or not Path(directory).is_absolute():
            raise ConfigError(f"add_dirs entries must be absolute paths, not {directory!r}.")


def _validate_fallbacks(values: dict[str, Any]) -> None:
    names = values["fallback_models"]
    if not isinstance(names, list | tuple) or any(
        not isinstance(name, str) or not name.strip() for name in names
    ):
        raise ConfigError(f"fallback_models must be a list of model names, not {names!r}.")
    if values["model"] in names:
        raise ConfigError(f'fallback_models lists "{values["model"]}", which is already the model.')
    if len(set(names)) != len(names):
        raise ConfigError(f"fallback_models lists a model twice: {list(names)}.")


def _validate_checkers(values: dict[str, Any]) -> None:
    from .lsp import specs_from_table
    from .post_edit import checkers_from_table

    try:
        specs_from_table(values.get("lsp", {}) if isinstance(values.get("lsp", {}), dict) else {})
    except (ValueError, AttributeError) as error:
        raise ConfigError(str(error)) from error
    for kind in ("formatters", "diagnostics"):
        table = values.get(kind, {})
        if not isinstance(table, dict) or any(
            not isinstance(item, dict) for item in table.values()
        ):
            raise ConfigError(f"{kind} must be tables such as [{kind}.mine].")
        try:
            checkers_from_table(table, kind)
        except ValueError as error:
            raise ConfigError(str(error)) from error


def _validate_hosts(hosts: Any) -> None:
    if not isinstance(hosts, list | tuple) or any(
        not isinstance(host, str)
        or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@:\[\]-]{0,252}", host)
        for host in hosts
    ):
        raise ConfigError(
            "ssh_hosts must be a list of host names such as admin@server1 (letters, digits and "
            f". _ @ : - only, not starting with a dash), not {hosts!r}."
        )


def _validate_include(parts: Any) -> None:
    if (
        not isinstance(parts, list | tuple)
        or not parts
        or any(part not in OTLP_PARTS for part in parts)
        or len(set(parts)) != len(parts)
    ):
        raise ConfigError(
            f"otlp_include must list some of {list(OTLP_PARTS)} once each, not {parts!r}."
        )


def _validate_endpoint(endpoint: Any) -> None:
    if endpoint is None:
        return
    parsed = urlsplit(endpoint) if isinstance(endpoint, str) else None
    if parsed is None or parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ConfigError(f"otlp_endpoint must be an http(s) URL, not {endpoint!r}.")
    if parsed.username or parsed.password:
        raise ConfigError(
            "otlp_endpoint must not contain credentials; use OTEL_EXPORTER_OTLP_HEADERS."
        )


def _resolved_base_url(base_url: str | None) -> str | None:
    if base_url is None:
        return None
    return OPENAI_COMPATIBLE_BASE_URLS.get(base_url, base_url)


def _validate_hook_env(names: Any) -> None:
    if not isinstance(names, list | tuple) or any(
        not isinstance(item, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", item)
        for item in names
    ):
        raise ConfigError(
            'hook_env must be a list of environment variable names such as ["JIRA_URL"].'
        )


def _validate_agent(name: str, agent: Any) -> None:
    if not isinstance(agent, dict) or not agent.get("description") or not agent.get("instructions"):
        raise ConfigError(f'agents "{name}" needs a description and instructions.')
    tools = agent.get("tools", "read-only")
    if tools not in SUBAGENT_TOOLS:
        raise ConfigError(f'agents "{name}" tools must be one of {list(SUBAGENT_TOOLS)}.')
    temperature, steps, deny = agent.get("temperature"), agent.get("steps"), agent.get("deny", [])
    if temperature is not None and (
        isinstance(temperature, bool) or not isinstance(temperature, int | float)
    ):
        raise ConfigError(f'agents "{name}" temperature must be a number, not {temperature!r}.')
    if steps is not None and (isinstance(steps, bool) or not isinstance(steps, int) or steps < 1):
        raise ConfigError(f'agents "{name}" steps must be a whole number of 1 or more.')
    if not isinstance(deny, list) or any(not isinstance(item, str) for item in deny):
        raise ConfigError(f'agents "{name}" deny must be a list such as ["run_command:rm *"].')
    model = agent.get("model")
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise ConfigError(f'agents "{name}" model must be a model name, not {model!r}.')
