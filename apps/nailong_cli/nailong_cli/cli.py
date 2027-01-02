"""Command-line entry point.

nailong                           # interactive session in the current project
nailong "explain this repo"       # interactive, starting with a message
nailong -c                        # resume the latest session
nailong -p "fix the failing test" --output json
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import io
import json
import os
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO, cast

from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.starter import Answer, Forge, McpTools, ModelSetup, Session, connect_mcp

from . import __version__, acp, credentials, mcp_serve, schedule, server
from .agent_files import load_agent_files
from .approvals import NOT_SANDBOXED, Approver
from .assumptions import Assumptions
from .background import make_background
from .build import (
    EFFORT_LEVELS,
    MissingKeyError,
    build_embedder,
    build_model,
    choose_sandbox,
    effort_parameters,
    project_root,
)
from .checkpoints import CheckpointStore
from .claims import ArtifactClaims
from .config import (
    MODES,
    PROJECT_DIRECTORY,
    CliConfig,
    ConfigError,
    MissingSettingsError,
    load_config,
)
from .console import Console
from .cost import BudgetReached, Spending
from .custom_tools import load_custom_tools
from .debug import DebugLog
from .discoveries import DiscoveryStore
from .events import EventLog, Span, ToolTracer, mark_alive, mark_done, recover_dead
from .evidence import load_evidence
from .factory import AgentBuilder, Parts, authorization_policy, visible_result_chars
from .forge_review import review_proposal
from .handing_over import history_room
from .history import enable_history
from .hooks import LifecycleHooks, build_hooks
from .inquiry import Inquiries
from .journal import project_journals
from .keys import KeySource, system_keys
from .knowledge import KnowledgeBase
from .lessons import Lessons
from .lsp import LspManager, specs_from_table
from .mascot import show_beside
from .mcp_config import load_managed, servers_from_table, table_from_json_file
from .memory import load_memory
from .memory_refs import MemoryIndex
from .modes import ModeRef, parse_rule
from .notes import NotesStore
from .past_errors import PastErrors
from .permissions import PermissionStore, permissions_path
from .pins import Pins
from .places import user_directory
from .plugins import load_plugins, plugin_directories
from .post_edit import PostEdit, checkers_from_table
from .project_state import ProjectState, open_elsewhere
from .recall import Recall
from .render import Renderer
from .repeat_guard import RepeatGuard
from .repl import after_plan, command_descriptions, cycle_mode, mode_hint, repl, toolbar_text
from .rules import DEFAULT_RULES, PermissionRules, Rule, rule_from_table
from .run_status import RunStatus
from .session_hygiene import discard_if_unused, latest_with_turns
from .settings_commands import config_shell
from .setup import SetupCancelled, run_setup
from .shell import run_shell
from .shell_sessions import make_shell_sessions
from .skills import load_skills
from .state import ReplState
from .stream_json import ClaudeJsonStream, JsonStream
from .taskstate import PlanJournal
from .telemetry_export import TelemetryExport
from .todo import TodoList
from .tui import PlainReader, choose, load_palette, make_reader
from .turns import PromptRefused, run_turn, switch_agent
from .user_commands import load_commands
from .utilities import SHELLS, completion_script, upgrade_hint
from .wiki import Wiki
from .workflow_commands import MAX_DIFF_CHARS, REVIEW_PROMPT
from .worktree import Worktree, create_worktree, finish_worktree

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BLOCKED = 2
EXIT_USAGE = 64
EXIT_INTERRUPTED = 130
_STATUS_EXIT = {"completed": EXIT_OK, "failed": EXIT_FAILED, "blocked": EXIT_BLOCKED}

ModelFactory = Callable[..., ModelSetup]


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        prog="nailong",
        description=__doc__.strip().splitlines()[0],
        epilog="nailong config: see and change the settings (nailong config help).",
    )
    cli.add_argument("initial", nargs="?", help="A first message for the interactive session.")
    cli.add_argument(
        "-p",
        "--print",
        dest="prompt",
        metavar="PROMPT",
        nargs="?",
        const="",
        help="Run once and exit; with no PROMPT the prompt is read from standard input.",
    )
    cli.add_argument(
        "--output",
        choices=["text", "json", "stream-json", "claude-stream-json"],
        default="text",
        help="claude-stream-json writes the event shapes Claude Code's stream-json uses.",
    )
    cli.add_argument("--project", type=Path, default=None, help="Project directory.")
    cli.add_argument("--add-dir", action="append", default=[], type=Path, metavar="DIR")
    cli.add_argument("--worktree", nargs="?", const="", default=None, metavar="NAME")
    cli.add_argument("--provider", choices=["anthropic", "openai-compatible"])
    cli.add_argument("--model")
    cli.add_argument("--effort", choices=list(EFFORT_LEVELS))
    cli.add_argument("--param", action="append", default=[], metavar="KEY=JSON")
    cli.add_argument("--permission-mode", choices=list(MODES))
    cli.add_argument("--allow", action="append", default=[], metavar="TOOL[:PATTERN]")
    cli.add_argument("--disallow", action="append", default=[], metavar="TOOL[:PATTERN]")
    cli.add_argument("--max-turns", type=int, metavar="N", help="Most model steps per turn.")
    cli.add_argument("--max-budget-usd", type=float, metavar="USD")
    cli.add_argument("--system-prompt-append", metavar="TEXT")
    cli.add_argument("--json-schema", type=Path, metavar="FILE", help="Shape the answer as JSON.")
    cli.add_argument("--image", action="append", default=[], type=Path, metavar="FILE")
    cli.add_argument("--mcp-config", action="append", default=[], type=Path, metavar="FILE")
    cli.add_argument("--plugin-dir", action="append", default=[], type=Path, metavar="DIR")
    cli.add_argument("--web", action="store_true", help="Let the agent fetch public web pages.")
    cli.add_argument(
        "--setup", action="store_true", help="Choose a model service and save settings."
    )
    cli.add_argument(
        "--fallback-model",
        action="append",
        default=[],
        metavar="NAME",
        help="Try this model when the main one fails (repeatable, in order).",
    )
    cli.add_argument(
        "--otlp-endpoint",
        metavar="URL",
        help="Send recorded runs to this OpenTelemetry collector (OTLP/HTTP).",
    )
    cli.add_argument(
        "--no-reasoning",
        action="store_true",
        help="Do not show the model's reasoning while it streams.",
    )
    cli.add_argument(
        "--forget-key",
        metavar="VARIABLE",
        help="Delete the saved key for this variable name from the credential store.",
    )
    cli.add_argument(
        "--offline",
        action="store_true",
        help="Refuse any setting that would reach beyond your own network.",
    )
    cli.add_argument("--search", action="store_true", help="Let the agent search the web.")
    cli.add_argument("--autocompact", action="store_true")
    cli.add_argument("--backup", metavar="FILE", help="Save the agent state to a zip and exit.")
    cli.add_argument(
        "--restore",
        metavar="FILE",
        help="Replace the agent state with a backup (saves a rollback).",
    )
    cli.add_argument("--verify-backup", metavar="FILE", help="Check a backup against its manifest.")
    cli.add_argument(
        "--migrate", action="store_true", help="Bring older agent state up to this version."
    )
    cli.add_argument(
        "--daemon", action="store_true", help="Stay running and run scheduled prompts when due."
    )
    cli.add_argument(
        "--daemon-status", action="store_true", help="Say whether a daemon is running."
    )
    cli.add_argument("--daemon-stop", action="store_true", help="Ask the running daemon to stop.")
    cli.add_argument(
        "--daemon-interval",
        type=float,
        default=60.0,
        metavar="SECONDS",
        help="Seconds between checks.",
    )
    cli.add_argument(
        "--daemon-ticks", type=int, default=None, metavar="N", help="Stop after N checks."
    )
    cli.add_argument(
        "--health",
        action="store_true",
        help="Report the state of this project's agent files and exit 1 if any is broken.",
    )
    cli.add_argument(
        "--input-format",
        choices=["text", "stream-json"],
        default="text",
        help="With -p, stream-json reads one JSON message per line from standard input.",
    )
    cli.add_argument(
        "--trust-project",
        action="store_true",
        help="Read the hooks and MCP servers in this project's settings and approve them.",
    )
    cli.add_argument("-c", "--continue", dest="continue_", action="store_true")
    cli.add_argument(
        "-r",
        "--resume",
        metavar="ID",
        nargs="?",
        const="",
        help="Resume a saved session; with no ID, choose one from a list.",
    )
    cli.add_argument("--fork", metavar="ID", help="Branch a saved session.")
    cli.add_argument("--fork-session", action="store_true", help="With -c or -r: branch instead.")
    cli.add_argument("--at", type=int, metavar="TURN", help="With a fork: branch after this turn.")
    cli.add_argument("-n", "--name", metavar="NAME", help="Name for a new session.")
    cli.add_argument("--review", nargs="?", const="HEAD", default=None, metavar="BASE")
    cli.add_argument("--forge", action="store_true", help="Let the agent propose tools for review.")
    cli.add_argument("--allow-unsandboxed", action="store_true")
    cli.add_argument(
        "--acp",
        action="store_true",
        help="Speak the Agent Client Protocol on stdio, for editors that can run an agent.",
    )
    cli.add_argument(
        "--completion",
        choices=list(SHELLS),
        help="Print a shell completion script for bash, zsh, fish or powershell, then exit.",
    )
    cli.add_argument(
        "--upgrade", action="store_true", help="Say how to upgrade nailong where it is installed."
    )
    cli.add_argument(
        "--serve",
        action="store_true",
        help="Run the agent behind a small HTTP service (token in NAILONG_SERVER_TOKEN).",
    )
    cli.add_argument("--port", type=int, default=server.DEFAULT_PORT, help="Port for --serve.")
    cli.add_argument("--hostname", default=server.DEFAULT_HOST, help="Address for --serve.")
    cli.add_argument("--attach", metavar="URL", help="Talk to a nailong --serve at this address.")
    cli.add_argument(
        "--run-schedules",
        action="store_true",
        help="Run the scheduled prompts that are due (for cron or Task Scheduler), then exit.",
    )
    cli.add_argument(
        "--mcp-serve",
        action="store_true",
        help="Offer this project's file and command tools to another program over MCP (stdio).",
    )
    cli.add_argument("--verbose", action="store_true", help="Show full tool arguments and results.")
    cli.add_argument("--debug-file", type=Path, metavar="FILE")
    cli.add_argument("--no-color", action="store_true")
    cli.add_argument("--version", action="version", version=f"nailong {__version__}")
    return cli


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    console: Console | None = None,
    model_factory: ModelFactory = build_model,
    home: Path | None = None,
    cwd: Path | None = None,
    keys: KeySource | None = None,
    extend: Callable[[Parts], None] | None = None,
    drive: Callable[[ReplState], None] | None = None,
) -> int:
    """Run the command line. A program that shows a session itself passes ``extend``, which may
    change the parts before the agent is built, and ``drive``, which takes the place of the prompt.
    """

    words = sys.argv[1:] if argv is None else argv
    if words[:1] == ["config"]:
        return _config(words[1:], environ, console, home, cwd)
    args = parser().parse_args(argv)
    if args.completion:
        sys.stdout.write(completion_script(args.completion, parser()))
        return EXIT_OK
    if args.upgrade:
        sys.stdout.write("\n".join(upgrade_hint()) + "\n")
        return EXIT_OK
    if console is None:
        _tolerate_encoding()
    console = console or Console(
        sys.stdin, sys.stdout, sys.stderr, color=False if args.no_color else None
    )
    environ = dict(environ if environ is not None else os.environ)
    home = home or Path.home()
    if args.health:
        from .health import collect

        report = collect((args.project or cwd or Path.cwd()).resolve())
        shown = report.as_json() if args.output == "json" else "\n".join(report.lines())
        console.write(shown + "\n")
        return EXIT_OK if report.status != "broken" else 1
    if args.trust_project:
        from .trust_commands import review_project_settings

        return review_project_settings(console, home, (args.project or cwd or Path.cwd()).resolve())
    if args.daemon or args.daemon_status or args.daemon_stop:
        return _daemon(args, console, environ, home or Path.home(), model_factory)
    if args.backup or args.restore or args.verify_backup or args.migrate:
        return _state_command(args, console, (args.project or cwd or Path.cwd()).resolve())
    with asyncio.Runner() as runner:
        worktree: Worktree | None = None
        try:
            project = project_root(args.project or cwd or Path.cwd())
            if args.worktree is not None:
                worktree = runner.run(create_worktree(project, args.worktree or None))
            if args.forget_key:
                forgotten = credentials.forget(args.forget_key)
                console.line(
                    f"Deleted the saved key for {args.forget_key}."
                    if forgotten
                    else f"No saved key for {args.forget_key} was found."
                )
                return EXIT_OK
            if args.setup:
                return _only_setup(console, home, environ)
            if args.acp:
                return acp.serve_acp(
                    lambda inner, quiet: main(
                        inner,
                        environ=environ,
                        console=quiet,
                        model_factory=model_factory,
                        home=home,
                    ),
                    server.strip_server_flags(
                        [
                            item
                            for item in (argv if argv is not None else sys.argv[1:])
                            if item != "--acp"
                        ]
                    ),
                    project=project,
                    mode=args.permission_mode or "plan",
                    stdin=sys.stdin,
                    stdout=sys.stdout,
                )
            if args.attach:
                return server.attach(
                    args.attach,
                    args.prompt,
                    environ=environ,
                    console=console,
                    mode=args.permission_mode or "plan",
                )
            if args.serve:
                return server.serve(
                    lambda inner, quiet: main(
                        inner,
                        environ=environ,
                        console=quiet,
                        model_factory=model_factory,
                        home=home,
                    ),
                    list(argv if argv is not None else sys.argv[1:]),
                    project=project,
                    hostname=args.hostname,
                    port=args.port,
                    environ=environ,
                    console=console,
                    version=__version__,
                )
            if args.run_schedules:
                return _run_schedules(console, environ, home, model_factory)
            if args.mcp_serve:
                return _serve_mcp(runner, args, console, home, project)
            built = _first_run(args, console, environ, home, project, worktree, model_factory)
        except (ConfigError, MissingKeyError, NotADirectoryError, ValueError, OSError) as error:
            console.error(str(error))
            return EXIT_USAGE
        config, setup, parts, user_commands, plugin_names = built
        if extend is not None:
            extend(parts)
        builder = AgentBuilder(parts)
        try:
            parts.mcp_groups = _connect(runner, config, console if extend is not None else None)
        except (ConnectionError, ValueError, AgentSdkError) as error:
            console.error(str(error))
            return EXIT_USAGE
        try:
            agent = builder.build(setup)
            session = _session(args, agent, console, config)
        except (AgentSdkError, ValueError) as error:
            console.error(str(error))
            _shutdown(runner, builder, parts, worktree, console)
            return EXIT_USAGE
        parts.repeat_guard.attach(console)
        if isinstance(parts.renderer, ClaudeJsonStream):
            parts.renderer.tools = sorted(item.name for item in agent.definition.tools)
        parts.renderer.announce(session.id)
        state = ReplState(
            builder,
            agent,
            session,
            setup,
            runner,
            config,
            _label(config, parts),
            home,
            environ,
            model_factory,
            PermissionStore(permissions_path(home)),
            user_commands,
            plugin_names,
            first_images=list(args.image),
        )
        if parts.recall is not None:
            parts.recall.current = lambda: state.session.id
        try:
            state.reader = make_reader(
                console,
                pastes=state.pastes,
                project=project,
                history_file=home / ".local" / "state" / "nailong" / "history",
                editing_mode=config.editing_mode,
                theme=config.theme,
                keybinds=config.keybinds,
                palette=load_palette(config.theme, project, home),
                toolbar=lambda: toolbar_text(state),
                cycle_mode=lambda: cycle_mode(state),
                commands=lambda: command_descriptions(state),
                mode_hint=lambda: mode_hint(state),
                on_expand=lambda: _show_last_output(state),
            )
        except ValueError as error:
            console.error(str(error))
            _shutdown(runner, builder, parts, worktree, console)
            return EXIT_USAGE
        console.fancy = console.fancy or (
            not isinstance(state.reader, PlainReader) and console.interactive
        )
        if console.fancy:
            console.chooser = console.chooser or choose
            state.keys = keys if keys is not None else system_keys()
        save_history = (
            enable_history(home)
            if console.interactive and isinstance(state.reader, PlainReader)
            else (lambda: None)
        )
        session_event = parts.events.start("session.start", session_id=state.session.id)
        parts.events.root = Span(
            session_event["trace_id"], session_event["span_id"], session_event["event_id"]
        )
        try:
            _lifecycle(state, "session_start")
            if drive is not None:
                drive(state)
                return EXIT_OK
            if args.review is not None:
                return _review(state, args)
            if args.prompt is not None:
                return _once(state, args)
            if not console.interactive:
                console.error(not_a_terminal_notice(environ))
            _banner(state, environ)
            _custom_notices(state)
            if args.initial:
                _first_message(state, args.initial)
            repl(state)
            return EXIT_OK
        finally:
            save_history()
            _lifecycle(state, "session_end")
            discard_if_unused(state.agent, state.session.id)
            parts.events.root = None
            parts.events.end(session_event)
            mark_done(parts.events.path)
            _shutdown(runner, builder, parts, worktree, console)


def _daemon(args: argparse.Namespace, console, environ, home, model_factory) -> int:
    from .daemon import Daemon, DaemonError

    def tick() -> list[str]:
        return _due_lines(environ, home, model_factory)

    try:
        daemon = Daemon(home, args.daemon_interval, tick)
        if args.daemon_status:
            console.line(json.dumps(daemon.status(), indent=2))
        elif args.daemon_stop:
            console.line(
                "Asked the daemon to stop after its current check."
                if daemon.request_stop()
                else "No daemon is running."
            )
        else:
            console.line(
                f"Checking the schedule every {args.daemon_interval:g}s; --daemon-stop ends it."
            )
            ticks = daemon.run(args.daemon_ticks)
            console.line(f"Daemon stopped after {ticks} check(s).")
    except (DaemonError, ValueError) as error:
        console.error(str(error))
        return EXIT_USAGE
    return EXIT_OK


def _run_schedules(console, environ, home, model_factory) -> int:
    try:
        for line in _due_lines(environ, home, model_factory):
            console.line(line)
    except ValueError as error:
        console.error(str(error))
        return EXIT_USAGE
    return EXIT_OK


def _due_lines(environ, home, model_factory) -> list[str]:
    moment = datetime.now().astimezone()

    def run_one(item):
        out, err = io.StringIO(), io.StringIO()
        quiet = Console(io.StringIO(), out, err, color=False, interactive=False)
        code = main(
            ["-p", item.prompt, "--project", item.project, "--permission-mode", item.mode],
            environ=environ,
            console=quiet,
            model_factory=model_factory,
            home=home,
        )
        status = "ok" if code == 0 else f"failed (exit {code})"
        text = out.getvalue() + err.getvalue()
        path = schedule.record_run(item, status, text, moment)
        return status, f"{schedule.summary_of(text)} -> {path}"

    return schedule.run_due(home, run_one, moment)


def _serve_mcp(runner, args, console, home, project) -> int:
    overrides = {"permission_mode": args.permission_mode, "offline": True if args.offline else None}
    try:
        config = load_config(project, home=home, overrides=overrides)
    except MissingSettingsError:
        config = load_config(
            project, home=home, overrides={**overrides, "provider": "anthropic", "model": "unused"}
        )
    extra_dirs = _extra_dirs([*config.add_dirs, *map(str, args.add_dir)])
    sandbox_kwargs, label = choose_sandbox(config, extra_dirs)
    refused = mcp_serve.refusal(config.permission_mode, label, args.allow_unsandboxed)
    if refused:
        console.error(refused)
        return EXIT_USAGE
    table = mcp_serve.offered_tools(
        config.project, config.permission_mode, sandbox_kwargs, extra_dirs
    )
    mcp_serve.announce(mcp_serve.describe(config.permission_mode, table))
    runner.run(mcp_serve.serve_stdio(table, version=__version__, project=config.project))
    return EXIT_OK


def _tolerate_encoding() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


def not_a_terminal_notice(environ: Mapping[str, str]) -> str:
    notice = (
        "Input or output is not a terminal, so nailong is using plain line input (no menus, "
        "spinner, Esc or colours)."
    )
    if environ.get("MSYSTEM"):
        notice += (
            " You are in Git Bash, which does not give programs a console: run "
            "`winpty nailong`, or use PowerShell, cmd or Windows Terminal."
        )
    return notice


def _config(
    words: Sequence[str],
    environ: Mapping[str, str] | None,
    console: Console | None,
    home: Path | None,
    cwd: Path | None,
) -> int:
    if console is None:
        _tolerate_encoding()
    console = console or Console(sys.stdin, sys.stdout, sys.stderr)
    known = dict(environ if environ is not None else os.environ)
    try:
        config_shell(
            list(words), console, project_root(cwd or Path.cwd()), home or Path.home(), known
        )
    except (ValueError, OSError) as error:
        console.error(str(error))
        return EXIT_USAGE
    return EXIT_OK


def _only_setup(console: Console, home: Path, environ: dict[str, str]) -> int:
    if not console.interactive:
        console.error("nailong --setup asks questions, so it needs a terminal.")
        return EXIT_USAGE
    try:
        run_setup(console, home, environ)
    except (SetupCancelled, ValueError) as error:
        console.error(str(error))
        return EXIT_USAGE
    console.line("Run nailong to start.")
    return EXIT_OK


def _asking(config: CliConfig, parameters: Mapping[str, Any] | None) -> CliConfig:
    return replace(config, parameters={**config.parameters, **(parameters or {})})


def _first_run(args, console, environ, home, project, worktree, model_factory):
    try:
        return _context(args, console, environ, home, project, worktree, model_factory)
    except MissingSettingsError as error:
        if not console.interactive or args.prompt is not None:
            raise ConfigError(
                f"{error} Run nailong --setup in a terminal to create them."
            ) from error
        console.line("No settings found, so nailong does not know which model to use yet.")
        if console.ask("Set it up now? [Y/n] ").lower() in {"n", "no"}:
            raise
        try:
            environ.update(run_setup(console, home, environ).session_keys)
        except SetupCancelled as cancelled:
            raise ConfigError(str(cancelled)) from cancelled
        return _context(args, console, environ, home, project, worktree, model_factory)


def _context(
    args: argparse.Namespace,
    console: Console,
    environ: Mapping[str, str],
    home: Path,
    project: Path,
    worktree: Worktree | None,
    model_factory: ModelFactory,
):
    parameters = _parameters(args)
    config = load_config(
        project,
        home=home,
        environ=environ,
        overrides={
            "provider": args.provider,
            "model": args.model,
            "permission_mode": args.permission_mode,
            "max_steps": args.max_turns,
            "max_budget_usd": args.max_budget_usd,
            "web": True if args.web else None,
            "web_search": True if args.search else None,
            "autocompact": True if args.autocompact else None,
            "show_reasoning": False if args.no_reasoning else None,
            "offline": True if args.offline else None,
            "fallback_models": list(args.fallback_model) or None,
            "otlp_endpoint": args.otlp_endpoint,
            "parameters": parameters or None,
        },
    )
    bundle = load_plugins(plugin_directories(home, args.plugin_dir))
    mcp = {**load_managed(home), **config.mcp_servers, **bundle.mcp}
    mcp = {name: spec for name, spec in mcp.items() if spec.get("enabled", True)}
    for path in args.mcp_config:
        mcp.update(table_from_json_file(path))
    extra_dirs = _extra_dirs([*config.add_dirs, *map(str, args.add_dir)])
    config = dataclasses.replace(
        config,
        mcp_servers=mcp,
        agents={**load_agent_files(config.project, home), **bundle.agents, **config.agents},
        hooks=(*config.hooks, *bundle.hooks),
        project=worktree.path if worktree else config.project,
    )
    setup = model_factory(config, environ)
    sandbox_kwargs, label = choose_sandbox(config, extra_dirs)
    mode = ModeRef(config.permission_mode)
    store = PermissionStore(permissions_path(home))
    permission_rules = PermissionRules(
        [
            *DEFAULT_RULES,
            *(
                rule_from_table(item, item["source"], index)
                for index, item in enumerate(config.rules, 1)
            ),
            *(
                Rule("allow", (tool,), pattern, "--allow")
                for tool, pattern in (parse_rule(text) for text in args.allow)
            ),
        ]
    )
    approver = Approver(
        console,
        store,
        config.project,
        label,
        mode=mode,
        allow_unsandboxed=args.allow_unsandboxed,
        require_sandbox=config.require_sandbox,
        allow_rules=[parse_rule(text) for text in args.allow],
        deny_rules=[parse_rule(text) for text in args.disallow],
        rules=permission_rules,
    )
    before, after = build_hooks(
        config.hooks, config.project, console, config.hook_env, approver.hook_allows
    )
    schema = json.loads(args.json_schema.read_text(encoding="utf-8")) if args.json_schema else None
    renderer: JsonStream | Renderer
    if args.output == "claude-stream-json":
        renderer = ClaudeJsonStream(
            console, model=config.model, cwd=str(config.project), mode=config.permission_mode
        )
    elif args.output == "stream-json":
        renderer = JsonStream(console)
    else:
        renderer = Renderer(console, verbose=args.verbose, show_reasoning=config.show_reasoning)
    knowledge = KnowledgeBase(
        config.project / ".nailong" / "knowledge",
        {"project": config.project},
        config.workspace,
        build_embedder(config, environ),
    )
    wiki = Wiki(config.project / ".nailong" / "wiki", config.project)
    discoveries = DiscoveryStore(config.project / ".nailong" / "discoveries", config.project)
    run_status = RunStatus(config.workspace, config.project / ".nailong" / "status")
    wiki.run_status = discoveries.run_status = run_status
    memory_index = MemoryIndex(config.project, wiki, discoveries, knowledge)
    wiki.attach(memory_index)
    events_dir = config.project / ".nailong" / "events"
    run_id = f"run-{uuid.uuid4().hex[:12]}"
    events = EventLog(events_dir / f"{run_id}.jsonl", run_id=run_id)
    wiki.events = events
    discoveries.events = events
    recall = Recall(config.workspace, run_status)
    lessons = Lessons(config.project / ".nailong" / "lessons", recall)
    recall.lessons = lessons
    errors = PastErrors(config.project / ".nailong" / "errors", run_status)
    recall.errors = lessons.errors = errors
    assumptions = Assumptions(
        config.project / ".nailong" / "assumptions",
        user_directory(home) / "assumptions",
        project=config.project,
        session=lambda: recall.current(),
        status=run_status,
        events=events,
        say=lambda text: console.line(console.style(f"  {text}", "yellow")),
    )
    inquiries = Inquiries(
        config.project / ".nailong" / "inquiries",
        lessons=lessons,
        assumptions=assumptions,
        withdrawn=recall.withdrawn,
        session=lambda: recall.current(),
        status=run_status,
        events=events,
        say=lambda text: console.line(console.style(f"  {text}", "yellow")),
    )
    notes = NotesStore(config.workspace / "notes")
    project_state = ProjectState(
        config.project / ".nailong" / "project",
        config.project,
        session=lambda: recall.current(),
        status=run_status,
        doubtful=lambda: {**assumptions.doubtful(), **lessons.doubtful()},
        elsewhere=lambda: open_elsewhere(inquiries, assumptions, discoveries, notes),
        events=events,
        say=lambda text: console.line(console.style(f"  {text}", "yellow")),
        room=config.project_state_tokens,
    )
    parts = Parts(
        config=config,
        policy=authorization_policy(config),
        evidence=load_evidence(config, environ),
        repeat_guard=RepeatGuard(visible_chars=visible_result_chars(config)),
        console=console,
        mode=mode,
        approver=approver,
        renderer=renderer,
        checkpoints=CheckpointStore(
            config.project, config.project / PROJECT_DIRECTORY / "checkpoints", extra_dirs
        ),
        todos=TodoList(lambda items: project_state.quietly(lambda: project_state.tasks(items))),
        project_state=project_state,
        memory=load_memory(config.project, home, config.instruction_files),
        skills=[
            skill
            for skill in load_skills(config.project, home, bundle.skills, console.error)
            if skill.name not in config.skills_off
        ],
        sandbox_kwargs=sandbox_kwargs,
        spending=Spending(config.max_budget_usd),
        forge=_forge(args, console, config.project / PROJECT_DIRECTORY / "forge"),
        hooks_before=before,
        hooks_after=after,
        lifecycle=LifecycleHooks(config.hooks, config.project, config.hook_env),
        background=make_background(sandbox_kwargs, config.project),
        custom_tools=load_custom_tools(config.project, home),
        permission_rules=permission_rules,
        knowledge=knowledge,
        wiki=wiki,
        discoveries=discoveries,
        events=events,
        tracer=ToolTracer(events),
        memory_index=memory_index,
        run_status=run_status,
        recall=recall,
        lessons=lessons,
        errors=errors,
        inquiries=inquiries,
        assumptions=assumptions,
        claims=ArtifactClaims(config.project / ".nailong" / "claims", config.project),
        pins=Pins(config.project, home),
        plans=PlanJournal(config.project / ".nailong" / "tasks"),
        shells=make_shell_sessions(sandbox_kwargs, config.project, config.ssh_hosts),
        notes=notes,
        debug=DebugLog(args.debug_file) if args.debug_file else None,
        extra_dirs=extra_dirs,
        json_schema=schema,
        system_append=args.system_prompt_append,
        fallbacks=[
            model_factory(config.with_model(name), environ) for name in config.fallback_models
        ],
        model_for=lambda name, parameters=None: model_factory(
            _asking(config.with_model(name), parameters), environ
        ),
        exporter=TelemetryExport(
            console, config.workspace, config.otlp_endpoint, environ, include=config.otlp_include
        ),
    )
    approver.lifecycle = parts.lifecycle
    from . import state_ops

    state_root = config.project / ".nailong"
    try:
        version = state_ops.state_version(state_root)
    except state_ops.StateError as error:
        console.error(str(error))
        version = state_ops.STATE_VERSION
    if version < state_ops.STATE_VERSION:
        console.line(
            console.style(
                f"The agent state here is version {version}; run nailong --migrate (it makes a "
                "backup first).",
                "yellow",
            )
        )
    elif not (state_root / state_ops.VERSION_FILE).is_file():
        state_ops.write_version(state_root)
    for journal in project_journals(state_root):
        if (problem := journal.problem()) is not None:
            console.line(console.style(problem, "yellow"))
    mark_alive(parts.events.path)
    closed = recover_dead(events_dir, skip=parts.events.path)
    if closed:
        console.line(
            console.style(
                f"closed {sum(closed.values())} unfinished event span(s) left by "
                f"{len(closed)} earlier run(s) that ended abruptly (/events check)",
                "yellow",
            )
        )
    parts.post_edit = PostEdit(
        config.project,
        console,
        formatters=checkers_from_table(config.formatters, "formatters"),
        diagnostics=checkers_from_table(config.diagnostics, "diagnostics"),
        builtin_format=config.format_on_edit,
        builtin_diagnostics=config.diagnostics_on_edit,
        current_agent=lambda: parts.current_agent,
        lsp=LspManager(config.project, specs_from_table(config.lsp), builtin=config.lsp_on_edit),
    )
    commands = {**load_commands(config.project, home), **bundle.commands}
    return config, setup, parts, commands, bundle.names


def _parameters(args: argparse.Namespace) -> dict[str, Any]:
    parameters: dict[str, Any] = {}
    provider = args.provider or "anthropic"
    if args.effort:
        parameters.update(effort_parameters(provider, args.effort))
    for item in args.param:
        key, separator, raw = item.partition("=")
        if not separator or not key.strip():
            raise ValueError(
                f'--param "{item}" must look like KEY=JSON, for example temperature=0.2.'
            )
        try:
            parameters[key.strip()] = json.loads(raw)
        except json.JSONDecodeError:
            parameters[key.strip()] = raw
    return parameters


def _extra_dirs(entries: Sequence[str]) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for entry in entries:
        path = Path(entry).expanduser().resolve()
        if not path.is_dir():
            raise ValueError(f"The added directory {path} does not exist.")
        name, number = path.name or "root", 2
        while name in found or name == "project":
            name, number = f"{path.name}-{number}", number + 1
        found[name] = path
    return found


def _label(config: CliConfig, parts: Parts) -> str:
    return choose_sandbox(config, parts.extra_dirs)[1]


def _connect(
    runner: asyncio.Runner, config: CliConfig, console: Console | None = None
) -> list[McpTools]:
    """The tools of the MCP servers. With a console, a server that does not connect is told of and
    left out, instead of ending the session."""

    if not config.mcp_servers:
        return []
    servers = servers_from_table(config.mcp_servers)
    if console is None:
        return [runner.run(connect_mcp(servers))]
    found = []
    for one in servers:
        try:
            found.append(runner.run(connect_mcp([one])))
        except (ConnectionError, ValueError, AgentSdkError) as error:
            console.error(str(error))
    return found


def _shutdown(
    runner: asyncio.Runner,
    builder: AgentBuilder,
    parts: Parts,
    worktree: Worktree | None,
    console: Console,
) -> None:
    builder.close()
    if parts.exporter is not None:
        parts.exporter.finish()
    if parts.background is not None:
        runner.run(parts.background.close())
    if parts.bg_agents is not None:
        parts.bg_agents.close()
    if parts.post_edit is not None:
        parts.post_edit.close()
    if parts.shells is not None:
        runner.run(parts.shells.close())
    if parts.run_status is not None:
        parts.run_status.close()
    for group in parts.mcp_groups:
        runner.run(group.aclose())
    if worktree is not None:
        console.line(runner.run(finish_worktree(worktree)))


def _state_command(args: argparse.Namespace, console: Console, project: Path) -> int:
    from . import state_ops

    root = project / ".nailong"
    try:
        if args.verify_backup:
            info = state_ops.verify(Path(args.verify_backup))
            console.line(
                f"{args.verify_backup}: {info['files']} file(s) verified, state version "
                f"{info['state_version']}."
            )
        elif args.backup:
            info = state_ops.backup(root, Path(args.backup))
            console.line(f"Saved {info['files']} file(s) ({info['bytes']} bytes) to {args.backup}.")
        elif args.restore:
            info = state_ops.restore(root, Path(args.restore))
            console.line(f"Restored {info['restored']} file(s).")
            if info["rollback"]:
                console.line(
                    f"What was there before is in {info['rollback']}; --restore it to undo."
                )
        else:
            info = state_ops.migrate(root)
            detail = (
                f" (was {info['from']}; {len(info['steps'])} change(s); backup {info['backup']})"
                if info["steps"] or info["backup"]
                else "."
            )
            console.line(f"State is at version {info['to']}{detail}")
    except state_ops.StateError as error:
        console.error(str(error))
        return EXIT_USAGE
    return EXIT_OK


def _lifecycle(state: ReplState, event: str) -> None:
    hooks = state.parts.lifecycle
    if hooks is not None and hooks.has(event):
        state.runner.run(hooks.run(event, session=state.session.id))


def _forge(args: argparse.Namespace, console: Console, directory: Path) -> Forge | None:
    if not args.forge:
        return None
    return Forge(directory, reviewer=lambda proposal: review_proposal(console, proposal))


def _chosen_session(agent, console) -> str:
    from .session_hygiene import turn_count

    ids = [i for i in agent.sessions() if turn_count(agent, i)]
    if not ids:
        raise ValueError("There is no saved session with a turn in it to resume.")
    if not console.interactive:
        raise ValueError(
            f"-r needs a session id when there is no terminal to choose in; the sessions are {ids}."
        )
    for number, session_id in enumerate(ids, 1):
        console.line(f"  {number}. {session_id}")
    answer = console.ask("Resume which? (number) > ")
    if not answer.isdigit() or not 1 <= int(answer) <= len(ids):
        raise ValueError(f"{answer!r} is not a number from 1 to {len(ids)}.")
    return ids[int(answer) - 1]


def _session(args: argparse.Namespace, agent, console, config: CliConfig) -> Session:
    room = history_room(config)
    if args.fork:
        return agent.resume(args.fork, **room).fork(at_turn=args.at)
    if args.resume is not None:
        base = agent.resume(args.resume or _chosen_session(agent, console), **room)
        return base.fork(at_turn=args.at) if args.fork_session else base
    if args.continue_:
        latest = latest_with_turns(agent)
        if latest:
            base = agent.resume(latest, **room)
            return base.fork(at_turn=args.at) if args.fork_session else base
    return agent.session(args.name, **room)


def _first_message(state: ReplState, text: str) -> None:
    try:
        if run_turn(state, text) is not None:
            after_plan(state)
    except (BudgetReached, PromptRefused) as error:
        state.console.error(str(error))


def _review(state: ReplState, args: argparse.Namespace) -> int:
    record = state.runner.run(
        run_shell(f"git diff {args.review}", state.project, timeout_seconds=30)
    )
    if not record.successful:
        state.console.error(f"git diff failed: {record.output.strip()[-300:]}")
        return EXIT_USAGE
    if not record.output.strip():
        state.console.line("No changes to review.")
        return EXIT_OK
    body = record.output
    if len(body) > MAX_DIFF_CHARS:
        body = body[:MAX_DIFF_CHARS] + "\n...(truncated)"
    switch_agent(state, mode="plan")
    args.prompt = REVIEW_PROMPT + body
    return _once(state, args)


def _once(state: ReplState, args: argparse.Namespace) -> int:
    console = state.console
    if args.input_format == "stream-json":
        return _streamed_input(state, args)
    prompt = args.prompt
    if not console.interactive:
        piped = console.stdin.read()
        if piped.strip():
            prompt = f"{prompt}\n\n{piped}" if prompt else piped
    if not prompt.strip():
        console.error("-p needs a prompt: give one after -p, or pipe it in on standard input.")
        return EXIT_USAGE
    original = console.stdout
    if args.output == "json":
        console.stdout = cast(TextIO, _Discard())
    try:
        answer = run_turn(state, prompt)
    except (BudgetReached, PromptRefused) as error:
        console.stdout = original
        console.error(str(error))
        return EXIT_BLOCKED
    finally:
        console.stdout = original
    if answer is None:
        return EXIT_INTERRUPTED
    if args.output == "json":
        console.line(json.dumps(_summary(answer, state.session.id), sort_keys=True))
    return _STATUS_EXIT.get(answer.status, EXIT_FAILED)


def _streamed_input(state: ReplState, args: argparse.Namespace) -> int:
    console = state.console
    code = EXIT_OK
    for number, line in enumerate(console.stdin, 1):
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError as error:
            console.error(f"Input line {number} is not JSON: {error}")
            return EXIT_USAGE
        text = _message_text(message)
        if text is None:
            console.error(
                f'Input line {number} needs {{"type": "user", "message": {{"content": ...}}}} '
                "with text in the content."
            )
            return EXIT_USAGE
        try:
            answer = run_turn(state, text)
        except (BudgetReached, PromptRefused) as error:
            console.error(str(error))
            return EXIT_BLOCKED
        if answer is None:
            return EXIT_INTERRUPTED
        code = _STATUS_EXIT.get(answer.status, EXIT_FAILED)
    return code


def _message_text(message: object) -> str | None:
    if not isinstance(message, dict) or message.get("type") != "user":
        return None
    body = message.get("message")
    content = body.get("content") if isinstance(body, dict) else None
    if isinstance(content, str):
        return content.strip() or None
    if isinstance(content, list):
        pieces = [
            str(block.get("text", ""))
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return chr(10).join(pieces).strip() or None
    return None


def _summary(answer: Answer, session_id: str) -> dict[str, object]:
    return {
        "status": answer.status,
        "answer": answer.text if answer.ok else None,
        "reason": answer.reason,
        "steps": answer.steps,
        "cost": answer.cost,
        "session": session_id,
    }


def _show_last_output(state: ReplState) -> None:
    text = state.parts.renderer.expand(None)
    state.console.line(text if text is not None else "  No tool output yet.")


def _custom_notices(state: ReplState) -> None:
    found = state.parts.custom_tools
    for notice in found.notices if found is not None else []:
        state.console.line(state.console.style(f"  {notice}", "yellow"))


def _banner(state: ReplState, environ: Mapping[str, str]) -> None:
    if state.console.fancy:
        _fancy_banner(state, environ)
    else:
        _plain_banner(state)
    _startup_warnings(state)


def _fancy_banner(state: ReplState, environ: Mapping[str, str]) -> None:
    console = state.console
    unsafe = state.sandbox_label == NOT_SANDBOXED
    lines = [
        f"✻ nailong {__version__}",
        f"  {state.config.model}  ·  {state.parts.mode.value} mode  ·  session {state.session.id}",
        f"  {state.config.project}",
        "  commands: " + ("NOT sandboxed" if unsafe else state.sandbox_label),
    ]
    if not (state.config.startup_art and show_beside(console, lines, environ)):
        console.box(lines)
    console.line(
        console.style(
            " Tips: / for commands · @ to attach a file · ! to run a command yourself · "
            "\\⏎ for a new line · Ctrl+D to leave",
            "dim",
        )
    )


def _plain_banner(state: ReplState) -> None:
    console = state.console
    console.line(console.style(f"nailong {__version__}", "bold") + f"  {state.config.project}")
    console.line(
        f"model {state.config.model}  mode {state.parts.mode.value}  session {state.session.id}"
    )
    if state.sandbox_label == NOT_SANDBOXED:
        console.line(console.style("commands are NOT sandboxed (see /sandbox)", "red"))
    else:
        console.line(f"commands run in {state.sandbox_label}")
    console.line("/help for commands, @file to attach, !cmd to run one, Ctrl+D to leave.")


def _startup_warnings(state: ReplState) -> None:
    console = state.console
    if state.config.ignored_project_keys:
        console.line(
            console.style(
                f"ignored {list(state.config.ignored_project_keys)} in project settings "
                "(see /doctor; hooks and MCP servers can be approved with /trust-project)",
                "yellow",
            )
        )
    pending = state.parts.plans.unfinished() if state.parts.plans is not None else []
    if pending:
        console.line(
            console.style(
                f"{len(pending)} unfinished plan(s): see /plan list, continue with /plan resume.",
                "yellow",
            )
        )


class _Discard:
    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        return None
