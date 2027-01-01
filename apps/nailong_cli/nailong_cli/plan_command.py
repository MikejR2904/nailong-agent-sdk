"""/plan: split a request into tasks, then run it as a team or keep it in one agent."""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

from nailong_agent_sdk.developer_tools import runs_behind
from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.starter import (
    Answer,
    CancelToken,
    Planner,
    PlannerError,
    PlanProposal,
    Role,
    StatusRecord,
    TaskFiles,
    TaskOutcome,
    TeamControl,
    TeamResult,
    kinds_of_support,
)
from nailong_agent_sdk.starter.planner import PlannedTask
from nailong_agent_sdk.tools.supervisor import listening_to_command_output

from .attempts import attempt_builder, close_attempt, task_files
from .claims import current_owner
from .config import CliConfig
from .cost import BudgetReached
from .doubts import linked_runs
from .events import Span
from .events import current as events_current
from .factory import AgentBuilder
from .handing_over import remember_team, said_before, standing_guidance, unsaid_lines
from .keys import EscapeWatcher
from .live import BY_PERSON
from .live_commands import handle_typed
from .state import ReplState
from .task_review import held, should_check, task_check
from .taskstate import PlanState, describe, task_keys
from .tracing import ErrorWatch
from .turns import PromptRefused, keep_unread_messages, run_turn

EXPLORER = Role("explorer", "reads files, searches and fetches pages; changes nothing")
WORKER = Role(
    "worker", "does the work, including editing files and running commands", writable=True
)
MAX_NAMED = 10
TEAM = "team"
SINGLE = "single"


def cli_roles(config: CliConfig) -> tuple[Role, ...]:
    roles = {EXPLORER.name: EXPLORER, WORKER.name: WORKER}
    for name, spec in config.agents.items():
        writable = spec.get("tools", "read-only") != "read-only"
        roles[name] = Role(name, spec["description"], writable=writable)
    return tuple(roles.values())


def _ask_architecture(state: ReplState, proposal: PlanProposal) -> str | None:
    console = state.console
    count = len(proposal.tasks)
    roles = ", ".join(sorted({task.role for task in proposal.tasks}))
    labels = [f"Run as a team ({count} tasks: {roles})", "Keep everything in one agent", "Cancel"]
    if console.chooser is not None:
        with console.reading_input():
            picked = console.chooser("How should this run?", labels)
        return {0: TEAM, 1: SINGLE}.get(picked) if picked is not None else None
    while True:
        answer = console.ask("Run as a [t]eam, keep it in one [a]gent, or [c]ancel? > ").lower()
        if answer in {"t", "team"}:
            return TEAM
        if answer in {"a", "agent", "s", "single"}:
            return SINGLE
        if answer in {"c", "cancel", "n", "no", ""}:
            return None
        console.line("Please answer t, a or c.")


def _plan(state: ReplState, request: str) -> PlanProposal | None:
    console = state.console
    planner = Planner(
        model=state.setup,
        roles=cli_roles(state.config),
        workspace=state.config.workspace / "planner",
        guidance=standing_guidance(state.parts),
    )
    console.start_spinner("Planning…")
    try:
        return state.runner.run(planner.plan(request, context=said_before(state)))
    except (PlannerError, ValueError, AgentSdkError) as error:
        console.error(str(error))
        return None
    finally:
        console.stop_spinner()


class _Tracked:
    def __init__(self, agent, token: CancelToken, state: ReplState, task_id: str) -> None:
        self._agent = agent
        self.has_check = agent.has_check
        self._token = token
        self._state = state
        self._task_id = task_id

    async def run(self, prompt: str) -> Answer:
        owner = current_owner.set(self._task_id)
        opened = self._state.parts.events.open_spans() if self._state.parts.events else []
        mine = next(
            (
                e
                for e in reversed(opened)
                if e["event_type"] == "task.start" and e["task_id"] == self._task_id
            ),
            None,
        )
        marker = (
            events_current.set(
                Span(
                    mine["trace_id"],
                    mine["span_id"],
                    mine["event_id"],
                    mine["plan_id"],
                    self._task_id,
                    self._task_id,
                )
            )
            if mine
            else None
        )
        try:
            with (
                listening_to_command_output(self._state.parts.renderer.command_output),
                self._state.builder.noting_what_it_was_given(self._agent),
            ):
                return await self._agent.run(prompt, cancellation=self._token)
        finally:
            if marker is not None:
                events_current.reset(marker)
            current_owner.reset(owner)
            if self._state.parts.claims is not None:
                self._state.parts.claims.release(self._task_id)
            self._state.live.remove(self._task_id)
            self._state.live.enqueue_first(self._agent.inbox.drain())

    @property
    def services(self) -> Any:
        return self._agent.services

    @property
    def model_names(self) -> tuple[str, ...]:
        return self._agent.model_names

    def cancel(self) -> None:
        self._token.cancel(BY_PERSON)

    def close(self) -> None:
        self._agent.close()


INTERRUPTED_NOTE = (
    "A earlier run was cut off while it was working on this task. Some of its changes may be "
    "on disk already: look at what exists before you change or repeat anything."
)
PLAN_COMMANDS = {"list", "show", "resume", "abandon"}
_PLAN_ID = re.compile(r"^plan-[0-9]{8}-[0-9]{6}-[0-9a-f]{4}$")


def _run_team(state: ReplState, proposal: PlanProposal, resume: PlanState | None = None) -> None:
    parts = state.parts
    journal = parts.plans
    parts.spending.check()
    keys = task_keys(proposal)
    plan_id = resume.plan_id if resume is not None else journal.create(proposal)
    lock = journal.acquire(plan_id)
    try:
        completed = resume.results(keys) if resume is not None else {}
        notes = {
            task_id: INTERRUPTED_NOTE
            for task_id in (resume.interrupted() if resume is not None else [])
            if task_id not in completed
        }
        if resume is not None:
            journal.record(plan_id, "resumed")
        _run_tasks(state, proposal, plan_id, keys, completed, notes)
    finally:
        journal.release(lock)


def _run_tasks(
    state: ReplState,
    proposal: PlanProposal,
    plan_id: str,
    keys: dict[str, str],
    completed: dict[str, TaskOutcome],
    notes: dict[str, str],
) -> None:
    console = state.console
    parts = state.parts
    journal = parts.plans
    parts.checkpoints.begin_turn()
    total = len(proposal.tasks)
    attempts: dict[str, int] = {}
    control = state.team = TeamControl()
    log = parts.events
    plan_event = log.start("plan.start", {"tasks": total}, plan_id=plan_id) if log else None
    task_spans: dict[str, dict] = {}

    def open_task(task: PlannedTask) -> None:
        if log is None or plan_event is None:
            return
        task_spans[task.id] = log.start(
            "task.start",
            {"task": task.id, "attempt": attempts.get(task.id, 1)},
            plan_id=plan_id,
            task_id=task.id,
            agent_id=task.id,
            parent_event_id=plan_event["event_id"],
            parent_span_id=plan_event["span_id"],
        )

    def close_task(task_id: str, status: str, **extra: str) -> None:
        opened = task_spans.pop(task_id, None)
        if log is not None and opened is not None:
            log.end(opened, status, **extra)

    halted = threading.Event()
    config = state.config

    def stop_everything() -> None:
        halted.set()
        state.live.cancel_all()

    files, too_large = task_files(parts)
    if too_large:
        console.line(console.style(f"  Tasks edit the project directly: {too_large}", "yellow"))
    builders: list[AgentBuilder] = []
    record = StatusRecord(state.agent.services)

    reached = linked_runs(config, parts.run_status)
    errors = ErrorWatch(state, plan_id, proposal.request, completed)

    def build(role: Role, task: PlannedTask, directory: Path | None = None):
        builder = state.builder
        if directory is not None:
            builder = attempt_builder(parts, directory)
            builders.append(builder)
        agent = builder.build(state.setup, "explore" if not role.writable else parts.mode.value)
        token = CancelToken()
        if halted.is_set():
            token.cancel(BY_PERSON)
        state.live.add(task.id, f"{task.id} [{task.role}]", token, agent)
        return _Tracked(agent, token, state, task.id)

    def on_task(event: str, task: PlannedTask, answer: Answer | None) -> None:
        if event == "start":
            attempts[task.id] = attempts.get(task.id, 0) + 1
            open_task(task)
            journal.record(
                plan_id, "started", task.id, attempt=attempts[task.id], key=keys[task.id]
            )
            label = f"▸ {task.id} [{task.role}]"
            if attempts[task.id] > 1:
                label += f" (attempt {attempts[task.id]} of {config.task_attempts})"
            console.line(console.style(label, "bold"))
            parts.renderer.start_turn()
            return
        if event == "replayed":
            open_task(task)
            close_task(task.id, "replayed")
            console.line(console.style(f"  {task.id} already done in an earlier run: kept", "dim"))
            return
        if event == "contained":
            contained = control.containments[-1]
            errors.contained(task.id, contained.reason, contained.reached)
            journal.record(
                plan_id,
                "contained",
                task.id,
                reason=contained.reason,
                reached=list(contained.reached),
                redone=contained.redone,
            )
            for name in (task.id, *contained.reached):
                attempts.pop(name, None)
            again = f"; it reached {', '.join(contained.reached)}" if contained.reached else ""
            kept = f"; {', '.join(contained.kept)} not affected" if contained.kept else ""
            after = "redoing" if contained.redone else "not redone again"
            console.line(
                console.style(
                    f"  {task.id} withdrawn: {contained.reason}{again}{kept}; {after}", "yellow"
                )
            )
            if contained.left:
                console.line(
                    console.style(
                        f"  Not put back, because they changed again: {', '.join(contained.left)}",
                        "yellow",
                    )
                )
            if contained.note:
                console.line(console.style(f"  {contained.note}", "yellow"))
            return
        if answer is not None:
            parts.renderer.finish_turn(answer)
            parts.spending.add(answer)
        if event in {"retry", "failed"} and answer is not None:
            errors.refused(task.id, str(control.problem(task.id)), answer)
        if event == "done":
            outcome = control.outcome(task.id) or TaskOutcome("completed")
            errors.done(task.id, outcome)
            journal.record(
                plan_id,
                "done",
                task.id,
                text=outcome.text,
                key=keys[task.id],
                run_id=outcome.run_id,
                verdict=outcome.verdict,
                checked=outcome.checked,
                reason=outcome.reason,
                waiting=files is not None and task.id in files.pending(),
                work=outcome.work.payload(),
            )
            close_task(task.id, "completed")
            if outcome.verdict == "unknown":
                console.line(
                    console.style(f"  {task.id} is not verified: {outcome.reason}", "yellow")
                )
        elif event == "retry":
            journal.record(plan_id, "retry", task.id, reason=str(control.problem(task.id)))
            close_task(task.id, "failed")
            if log is not None:
                log.emit("task.retry", {"task": task.id}, plan_id=plan_id, task_id=task.id)
            console.line(console.style(f"  {task.id} failed; trying again", "yellow"))
        elif event == "stopped":
            close_task(task.id, "stopped")
        else:
            close_task(task.id, event)
            console.line(console.style(f"  {task.id} {event}", "yellow"))

    watcher = EscapeWatcher(
        console,
        stop_everything,
        state.keys if console.fancy else None,
        on_line=lambda line: handle_typed(state, line),
    )
    result = None
    try:
        with watcher:
            result = state.runner.run(
                proposal.run_team(
                    build,
                    max_parallel=config.team_parallel,
                    on_task=on_task,
                    close=False,
                    completed=completed,
                    attempts=config.task_attempts,
                    notes=notes,
                    should_retry=lambda task: not halted.is_set(),
                    check=errors.watching(task_check(state, proposal)),
                    should_check=should_check(state, proposal),
                    hold=lambda call: held(config, call),
                    reached=reached,
                    control=control,
                    record=record,
                    files=files,
                    behind=runs_behind(config.workspace, config.workspace),
                )
            )
        _settle_waiting(state, plan_id, control, files, result)
    finally:
        state.team = None
        console.stop_spinner()
        _end_attempts(state, builders, files, record, None if result else "the run was cut short")
        keep_unread_messages(state, watcher.leftover)
        if result is None:
            journal.record(plan_id, "halted", reason="the run was cut short")
            for left in list(task_spans):
                close_task(left, "interrupted")
            if log is not None and plan_event is not None:
                log.end(plan_event, "halted")
    if halted.is_set():
        console.line(console.style("Interrupted (Esc).", "yellow"))
    finished = sum(item.status == "completed" for item in result.outcomes.values())
    console.line(console.style(f"Team finished: {finished} of {total} task(s) completed.", "bold"))
    for name, outcome in result.outcomes.items():
        if outcome.held:
            console.line(
                console.style(
                    f"  {name} was not allowed to use {', '.join(sorted(set(outcome.held)))}, "
                    "because an earlier result it relies on is not verified.",
                    "yellow",
                )
            )
        outcome = control.outcome(name) or outcome
        if outcome.verdict == "accepted" and journal.load(plan_id).tasks[name].verdict == "unknown":
            journal.record(plan_id, "accepted", name)
    unverified = [
        name
        for name in result.unverified
        if (control.outcome(name) or result.outcomes[name]).verdict == "unknown"
    ]
    if unverified:
        console.line(
            console.style(
                f"  Not verified: {', '.join(unverified)}. Check them yourself.", "yellow"
            )
        )
    unchecked = [
        name for name in result.unchecked if name not in completed and name not in result.unverified
    ]
    if unchecked:
        console.line(
            console.style(
                f"  No output check examined the answers of {', '.join(unchecked)}; they were "
                "accepted on the workers' own word.",
                "yellow",
            )
        )
    for line in _what_the_checks_showed(result, set(completed)):
        console.line(console.style(f"  {line}", "yellow"))
    ended = {name: control.outcome(name) or item for name, item in result.outcomes.items()}
    remember_team(state, proposal.request, plan_id, result, ended)
    problems = []
    for task_id, outcome in result.outcomes.items():
        if outcome.status == "failed":
            journal.record(
                plan_id,
                "escalated" if attempts.get(task_id, 1) >= config.task_attempts else "failed",
                task_id,
                reason=str(outcome.reason),
            )
        elif outcome.status == "skipped":
            journal.record(plan_id, "skipped", task_id, reason=str(outcome.reason))
        if outcome.status != "completed":
            problems.append(task_id)
            console.line(f"  {task_id} {outcome.status}: {outcome.reason}")
    waiting = [name for name, task in journal.load(plan_id).tasks.items() if task.waiting]
    problems += [name for name in waiting if name not in problems]
    if problems:
        journal.record(plan_id, "halted", reason=f"not completed: {problems}")
        console.line(
            console.style(
                f"  Needs you: fix what stopped {', '.join(problems)}, then /plan resume "
                f"{plan_id} runs only what is left.",
                "yellow",
            )
        )
    else:
        journal.record(plan_id, "finished")
    for left in list(task_spans):
        close_task(left, "interrupted")
    if log is not None and plan_event is not None:
        log.end(plan_event, "halted" if problems else "finished")


def _what_the_checks_showed(result: TeamResult, kept: set[str]) -> list[str]:
    """What the user should know about how the results were checked and where edits went."""

    lines = []
    alone = [
        name
        for name, item in result.outcomes.items()
        if name not in kept and item.verdict == "accepted" and not kinds_of_support(item.support)
    ]
    if alone:
        lines.append(
            f"Checked only by the workers' own model: {', '.join(alone)}. It tends to miss its own "
            "mistakes; task_check or task_review_model adds a check of another kind."
        )
    for name, item in result.outcomes.items():
        if name not in kept and item.status == "completed":
            lines.extend(f"{name}: {line}" for line in unsaid_lines(item.work, item.text))
    for name, item in result.outcomes.items():
        if item.combined and item.status == "completed":
            checked = "and checked together" if item.checked else "and nothing checked them since"
            lines.append(
                f"{name} and another task edited {', '.join(item.combined)}; the edits were "
                f"joined line by line {checked}."
            )
    for found in result.suggestions:
        if found.task == found.seen_in:
            lines.append(f"No earlier start could be looked for: {found.reason}.")
        elif found.verdict != "confirmed":
            lines.append(
                f"{found.task} may be where the mistake in {found.seen_in} began ({found.reason}), "
                f"but its check says {found.verdict}. Look at it yourself."
            )
    for name, paths in result.changed_directly.items():
        shown = ", ".join(paths[:MAX_NAMED]) + (" and more" if len(paths) > MAX_NAMED else "")
        lines.append(
            f"While {name} ran, these files changed in the project itself and not in its copy: "
            f"{shown}. If that was not you, the task reached past its copy."
        )
    return lines


def _settle_waiting(
    state: ReplState,
    plan_id: str,
    control: TeamControl,
    files: TaskFiles | None,
    result: TeamResult,
) -> None:
    """Ask about the files of results no check confirmed; without a yes they stay out."""

    if files is None:
        return
    console = state.console
    journal = state.parts.plans
    for name in result.unverified:
        paths = files.pending().get(name)
        if not paths:
            continue
        console.line(
            console.style(
                f"  {name} is not verified, so its files are not in the project: "
                f"{', '.join(paths)}",
                "yellow",
            )
        )
        if not console.interactive:
            continue
        try:
            answer = console.ask("  Add them to the project? [y/N] > ").lower()
        except EOFError:
            answer = ""
        if answer not in {"y", "yes"}:
            continue
        for other, problem in control.settle(name).items():
            console.error(f"  {other} was not added: {problem}")
    pending = files.pending()
    for name, task in journal.load(plan_id).tasks.items():
        if task.waiting and name not in pending:
            journal.record(plan_id, "merged", name)


def _end_attempts(
    state: ReplState,
    builders: list[AgentBuilder],
    files: TaskFiles | None,
    record: StatusRecord,
    problem: str | None,
) -> None:
    parts = state.parts
    for builder in builders:
        state.runner.run(close_attempt(builder))
        state.builder.adopt(builder)
    left = None if files is None else files.close()
    if left is not None:
        state.console.line(
            state.console.style(f"  Copies that could not be deleted are in {left}", "dim")
        )
    record.close(problem)
    if parts.run_status is not None:
        parts.run_status.keep(record.run_id)


def _chosen_plan(state: ReplState, wanted: str | None) -> PlanState:
    journal = state.parts.plans
    if wanted is not None:
        return journal.load(wanted)
    pending = journal.unfinished()
    if not pending:
        raise ValueError("There is no unfinished plan to resume.")
    if len(pending) > 1:
        names = ", ".join(item.plan_id for item in pending)
        raise ValueError(f"Several plans are unfinished ({names}); name one: /plan resume ID.")
    return pending[0]


def _plan_admin(state: ReplState, action: str, wanted: str | None) -> None:
    console = state.console
    journal = state.parts.plans
    if action == "list":
        pending = journal.unfinished()
        for plan in pending:
            for line in describe(plan):
                console.line("  " + line)
        if not pending:
            console.line("  No unfinished plans.")
        return
    plan = _chosen_plan(state, wanted)
    if action == "show":
        for line in describe(plan):
            console.line("  " + line)
    elif action == "abandon":
        journal.record(plan.plan_id, "abandoned")
        console.line(f"  abandoned {plan.plan_id}")
    else:
        proposal = plan.proposal(cli_roles(state.config))
        for line in describe(plan):
            console.line("  " + line)
        _run_team(state, proposal, resume=plan)


def plan_command(state: ReplState, arguments: list[str]) -> bool:
    console = state.console
    request = " ".join(arguments).strip()
    if not request:
        console.line("Usage: /plan <what you want done>   or   /plan list|show|resume|abandon [ID]")
        return True
    try:
        action = arguments[0]
        second = arguments[1] if len(arguments) > 1 else None
        if (
            action in PLAN_COMMANDS
            and len(arguments) <= 2
            and (second is None or _PLAN_ID.match(second))
            and (action in {"list", "resume"} or second is not None or action == "show")
        ):
            _plan_admin(state, action, second)
            return True
        proposal = _plan(state, request)
        if proposal is None:
            return True
        console.line(proposal.summary())
        decision = SINGLE if not proposal.choice.team else _ask_architecture(state, proposal)
        if decision is None:
            console.line("  Cancelled.")
        elif decision == SINGLE:
            run_turn(state, proposal.solo_prompt())
        else:
            _run_team(state, proposal)
    except KeyboardInterrupt:
        console.stop_spinner()
        console.line("\nCancelled.")
    except (BudgetReached, PromptRefused, AgentSdkError, ValueError) as error:
        console.error(str(error))
    return True
