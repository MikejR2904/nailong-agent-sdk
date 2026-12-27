# Copyright (c) 2026 David Michael Indraputra

"""Run the tasks of a plan, check each result before it is used and contain one found wrong late.

A result rejected at once is tried again before any other task sees it. A result rejected later,
by the check of a task that used it or by the host through ``TeamControl``, is withdrawn: the tasks
it reached are stopped or their results dropped, it is redone, and they run again. Every other task
keeps going. What a stopped task already changed outside its answer is not undone, and the note in
its next prompt says so.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from .agent import Agent, Answer
from .cancel import CancelToken
from .handoffs import AnswerSource, answers_given
from .holds import HeldCall, HoldRule, holding
from .task_checks import ACCEPTED, REJECTED, UNKNOWN, TaskCheck, TaskReview, TaskVerdict, judge

if TYPE_CHECKING:
    from .planner import PlannedTask, PlanProposal, WorkerFactory

TaskEvent = Callable[[str, "PlannedTask", Answer | None], None]
Reached = Callable[[str], Iterable[str]]


@dataclass(frozen=True)
class TaskOutcome:
    """How a task ended. ``verdict`` is what the task check said, None when there was none, and
    ``held`` names the calls refused because an earlier result was not verified."""

    status: str
    text: str = ""
    reason: str | None = None
    run_id: str | None = None
    checked: bool = False
    verdict: str | None = None
    held: tuple[str, ...] = ()


@dataclass(frozen=True)
class Containment:
    """One result withdrawn after it was used: the tasks it had reached, which of those were
    stopped while running, the started tasks that were left alone, and whether it was redone."""

    task: str
    reason: str
    reached: tuple[str, ...]
    stopped: tuple[str, ...]
    kept: tuple[str, ...]
    redone: bool
    note: str | None = None


@dataclass(frozen=True)
class TeamResult:
    ok: bool
    text: str
    outcomes: dict[str, TaskOutcome]
    order: tuple[str, ...]
    containments: tuple[Containment, ...] = ()

    @property
    def unchecked(self) -> tuple[str, ...]:
        """The completed tasks whose answers no check accepted before others used them."""
        return tuple(
            name
            for name, item in self.outcomes.items()
            if item.status == "completed" and not item.checked
        )

    @property
    def unverified(self) -> tuple[str, ...]:
        """The completed tasks whose check could not decide."""
        return tuple(name for name, item in self.outcomes.items() if item.verdict == UNKNOWN)


class TeamControl:
    """The host's handle on a running team: withdraw or accept a result from any thread."""

    def __init__(self) -> None:
        self._run: TeamRun | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def reject(self, task_id: str, reason: str) -> None:
        """Withdraw a task's result and everything it reached; a task not started is left alone."""
        self._send(task_id, lambda run: run.withdraw(task_id, reason))

    def accept(self, task_id: str) -> None:
        """Accept a result its check could not decide, which releases the calls held for it."""
        self._send(task_id, lambda run: run.accept(task_id))

    def outcome(self, task_id: str) -> TaskOutcome | None:
        return None if self._run is None else self._run.outcomes.get(task_id)

    def problem(self, task_id: str) -> str | None:
        """Why the last attempt of a task was not good enough."""
        return None if self._run is None else self._run.problems.get(task_id)

    @property
    def containments(self) -> tuple[Containment, ...]:
        return () if self._run is None else tuple(self._run.containments)

    def bind(self, run: TeamRun) -> None:
        self._run, self._loop = run, asyncio.get_running_loop()

    def release(self) -> None:
        self._loop = None

    def _send(self, task_id: str, action: Callable[[TeamRun], None]) -> None:
        if self._run is None or self._loop is None:
            raise ValueError(f'Task "{task_id}" cannot be changed: no team is running.')
        if task_id not in self._run.by_id:
            raise ValueError(f'The plan has no task "{task_id}"; it has {sorted(self._run.by_id)}.')
        self._loop.call_soon_threadsafe(action, self._run)


@dataclass
class _Live:
    token: CancelToken
    agent: Any = None
    future: asyncio.Task[None] | None = None
    run_id: str | None = None
    stopping: bool = False
    then: TaskOutcome | None = None
    held: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TeamOptions:
    max_parallel: int
    on_task: TaskEvent | None
    close: bool
    attempts: int
    should_retry: Callable[[PlannedTask], bool] | None
    check: TaskCheck | None
    hold: HoldRule
    redos: int
    reached: Reached | None


class TeamRun:
    def __init__(
        self,
        proposal: PlanProposal,
        factory: WorkerFactory,
        options: TeamOptions,
        known: Mapping[str, str | TaskOutcome],
        notes: Mapping[str, str],
    ) -> None:
        self.by_id = {task.id: task for task in proposal.tasks}
        self.outcomes: dict[str, TaskOutcome] = {}
        self.problems: dict[str, str] = {}
        self.containments: list[Containment] = []
        self._proposal = proposal
        self._roles = {role.name: role for role in proposal.roles}
        self._factory = factory
        self._options = options
        self._known = {
            name: TaskOutcome("completed", item) if isinstance(item, str) else item
            for name, item in known.items()
        }
        self._notes = dict(notes)
        self._pending = set(self.by_id)
        self._running: dict[str, _Live] = {}
        self._given: dict[str, frozenset[str]] = {}
        self._redone: Counter[str] = Counter()
        self._order: list[str] = []
        self._changed = asyncio.Event()

    async def run(self) -> TeamResult:
        try:
            while self._pending or self._running:
                self._start_ready()
                if not self._running:
                    self._skip_rest()
                    break
                await self._wait()
        finally:
            await self._abandon()
        outcomes = {name: self.outcomes[name] for name in self._settled_order()}
        ok = all(item.status == "completed" for item in outcomes.values())
        text = self._proposal.final_text(outcomes)
        return TeamResult(ok, text, outcomes, tuple(self._order), tuple(self.containments))

    def withdraw(self, task_id: str, reason: str) -> None:
        """Take back a result that was used, with everything it reached."""

        if task_id not in self.outcomes and task_id not in self._running:
            return
        reached, note = self._reach(task_id)
        started = {*self.outcomes, *self._running} - reached - {task_id}
        stopped = sorted(name for name in reached if name in self._running)
        redo = self._redone[task_id] < self._options.redos
        self.problems[task_id] = reason
        self._known.pop(task_id, None)
        failed = None
        if redo:
            self._redone[task_id] += 1
            self._notes[task_id] = (
                f"An earlier result of this task was used and then found wrong: {reason}. Do not "
                "repeat it, and check what it already changed before you continue."
            )
        else:
            failed = TaskOutcome(
                "failed",
                reason=f"its result was withdrawn after {self._redone[task_id]} redo(s): {reason}",
            )
        self._reset(task_id, failed)
        for name in sorted(reached):
            self._known.pop(name, None)
            self._notes[name] = (
                f'An earlier run of this task used a result of "{task_id}" that was found wrong: '
                f"{reason}. Files it changed may still hold the mistake, so check them first."
            )
            self._reset(name, None)
        self.containments.append(
            Containment(
                task_id,
                reason,
                tuple(sorted(reached)),
                tuple(stopped),
                tuple(sorted(started)),
                redo,
                note,
            )
        )
        self._notify("contained", self.by_id[task_id], None)
        self._changed.set()

    def accept(self, task_id: str) -> None:
        found = self.outcomes.get(task_id)
        if found is not None and found.verdict == UNKNOWN:
            self.outcomes[task_id] = replace(found, verdict=ACCEPTED, checked=True)

    def _notify(self, event: str, task: PlannedTask, answer: Answer | None) -> None:
        if self._options.on_task is not None:
            self._options.on_task(event, task, answer)

    def _settled_order(self) -> list[str]:
        return list(dict.fromkeys([*self._order, *sorted(self.outcomes)]))

    def _start_ready(self) -> None:
        draining = any(live.stopping for live in self._running.values())
        progress = True
        while progress:
            progress = False
            for name in sorted(self._pending):
                task = self.by_id[name]
                if not self._ready(task) or (draining and self._redoing(name)):
                    continue
                if name in self._known:
                    self._pending.discard(name)
                    self._order.append(name)
                    self.outcomes[name] = self._known[name]
                    self._given[name] = self._parents(task)
                    self._notify("replayed", task, None)
                    progress = True
                elif len(self._running) < self._options.max_parallel:
                    self._pending.discard(name)
                    self._order.append(name)
                    live = _Live(CancelToken())
                    self._running[name] = live
                    self._given[name] = self._parents(task)
                    live.future = asyncio.create_task(self._work(task, live))

    def _redoing(self, name: str) -> bool:
        return any(name == item.task or name in item.reached for item in self.containments)

    def _ready(self, task: PlannedTask) -> bool:
        return all(
            parent in self.outcomes and self.outcomes[parent].status == "completed"
            for parent in task.depends_on
        )

    def _parents(self, task: PlannedTask) -> frozenset[str]:
        return frozenset(parent for parent in task.depends_on if self.outcomes[parent].text)

    def _skip_rest(self) -> None:
        for name in sorted(self._pending):
            task = self.by_id[name]
            blocked = [
                parent
                for parent in task.depends_on
                if parent not in self.outcomes or self.outcomes[parent].status != "completed"
            ]
            reason = f"it depends on {', '.join(blocked)}, which did not complete"
            self.outcomes[name] = TaskOutcome("skipped", reason=reason)
            self._notify("skipped", task, None)
        self._pending.clear()

    async def _wait(self) -> None:
        waker = asyncio.create_task(self._changed.wait())
        futures = {live.future for live in self._running.values() if live.future is not None}
        try:
            await asyncio.wait({waker, *futures}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waker.cancel()
        self._changed.clear()
        for name, live in list(self._running.items()):
            if live.future is None or not live.future.done():
                continue
            del self._running[name]
            if not live.stopping:
                live.future.result()
                continue
            self.outcomes.pop(name, None)
            if live.then is not None:
                self.outcomes[name] = live.then
                self._notify("failed", self.by_id[name], None)
            else:
                self._pending.add(name)

    async def _abandon(self) -> None:
        futures = [live.future for live in self._running.values() if live.future is not None]
        for future in futures:
            future.cancel()
        await asyncio.gather(*futures, return_exceptions=True)
        self._running.clear()

    def _reset(self, name: str, then: TaskOutcome | None) -> None:
        self.outcomes.pop(name, None)
        live = self._running.get(name)
        if live is not None:
            live.stopping, live.then = True, then
            self._stop(live)
        elif then is not None:
            self._pending.discard(name)
            self.outcomes[name] = then
            self._notify("failed", self.by_id[name], None)
        else:
            self._pending.add(name)

    @staticmethod
    def _stop(live: _Live) -> None:
        live.token.cancel()
        cancel = getattr(live.agent, "cancel", None)
        if callable(cancel):
            cancel()
        elif live.agent is not None and not isinstance(live.agent, Agent) and live.future:
            live.future.cancel()

    def _reach(self, task_id: str) -> tuple[set[str], str | None]:
        runs = {item.run_id: name for name, item in self.outcomes.items() if item.run_id}
        runs |= {live.run_id: name for name, live in self._running.items() if live.run_id}
        by_name = {name: run for run, name in runs.items()}
        found: set[str] = set()
        waiting = [task_id]
        note = None
        while waiting:
            current = waiting.pop()
            near = {name for name, given in self._given.items() if current in given}
            if self._options.reached is not None and current in by_name:
                try:
                    exposed = set(self._options.reached(by_name[current]))
                except Exception as error:
                    note = f"Only task links were followed: {type(error).__name__}: {error}"
                else:
                    near |= {runs[run] for run in exposed if run in runs}
            near &= {*self.outcomes, *self._running}
            fresh = near - found - {task_id}
            found |= fresh
            waiting.extend(sorted(fresh))
        return found, note

    async def _work(self, task: PlannedTask, live: _Live) -> None:
        options = self._options
        extra = self._notes.get(task.id, "")
        reason: str | None
        for attempt in range(1, options.attempts + 1):
            self._notify("start", task, None)
            answer, error, has_check = await self._attempt(task, live, extra)
            if live.stopping:
                return self._notify("stopped", task, answer)
            if answer is not None and answer.ok:
                verdict = await self._judged(task, answer, attempt)
                if live.stopping:
                    return self._notify("stopped", task, answer)
                if verdict is None or verdict.verdict != REJECTED:
                    said = None if verdict is None else verdict.verdict
                    self.outcomes[task.id] = TaskOutcome(
                        "completed",
                        answer.text,
                        reason=None if verdict is None else verdict.reason,
                        run_id=answer.result.task_id,
                        checked=has_check or said == ACCEPTED,
                        verdict=said,
                        held=tuple(live.held),
                    )
                    self._notify("done", task, answer)
                    return
                reason = verdict.reason or "the task check rejected the result"
                if verdict.blames:
                    self.problems[task.id] = reason
                    for name in verdict.blames:
                        self.withdraw(name, f'the check of "{task.id}" found it wrong: {reason}')
                    return self._notify("stopped", task, answer)
            else:
                reason = error if answer is None else str(answer.reason)
            self.problems[task.id] = str(reason)
            again = attempt < options.attempts and (
                options.should_retry is None or options.should_retry(task)
            )
            if not again:
                self.outcomes[task.id] = TaskOutcome("failed", reason=reason, held=tuple(live.held))
                self._notify("failed", task, answer)
                return
            self._notify("retry", task, answer)
            extra = (
                f"This is attempt {attempt + 1} of {options.attempts}. The previous attempt "
                f"failed: {reason}. Check what it already changed before you continue."
            )

    def _upstream(self, name: str) -> frozenset[str]:
        found: set[str] = set()
        waiting = [name]
        while waiting:
            fresh = self._given.get(waiting.pop(), frozenset()) - found
            found |= fresh
            waiting.extend(fresh)
        return frozenset(found)

    async def _judged(self, task: PlannedTask, answer: Answer, attempt: int) -> TaskVerdict | None:
        if self._options.check is None:
            return None
        given = self._given[task.id]
        review = TaskReview(
            self._proposal.request,
            task,
            answer.text,
            answer.result.task_id,
            {name: self.outcomes[name].text for name in sorted(given)},
            attempt,
        )
        return await judge(self._options.check, review, self._upstream(task.id))

    async def _attempt(
        self, task: PlannedTask, live: _Live, extra: str
    ) -> tuple[Answer | None, str | None, bool]:
        agent: Any = None
        has_check = False
        try:
            agent = self._factory(self._roles[task.role], task)
            live.agent = agent
            has_check = bool(getattr(agent, "has_check", False))
            prompt = self._proposal.worker_prompt(task, self.outcomes)
            given = [
                AnswerSource(name, self.outcomes[name].run_id, self.outcomes[name].text)
                for name in task.depends_on
                if name in self._given[task.id]
            ]

            def started(run_id: str) -> None:
                live.run_id = run_id

            with (
                answers_given(given, started=started),
                holding(lambda call: self._held(task, live, call)),
            ):
                full = prompt + (f"\n\n{extra}" if extra else "")
                if isinstance(agent, Agent):
                    return await agent.run(full, cancellation=live.token), None, has_check
                return await agent.run(full), None, has_check
        except Exception as error:
            return None, f"{type(error).__name__}: {error}", has_check
        finally:
            live.agent = None
            if self._options.close and agent is not None:
                agent.close()

    def _held(self, task: PlannedTask, live: _Live, call: HeldCall) -> str | None:
        doubtful = sorted(
            name
            for name in self._given[task.id]
            if name in self.outcomes and self.outcomes[name].verdict == UNKNOWN
        )
        if not doubtful or not self._options.hold(call):
            return None
        live.held.append(call.tool)
        return (
            f'Tool "{call.tool}" is held: it may not be possible to undo, and this task relies on '
            f"the result of {', '.join(doubtful)}, which its check could not confirm. Finish what "
            "you can without it and say what is left."
        )
