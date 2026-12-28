# Copyright (c) 2026 David Michael Indraputra

"""Run the tasks of a plan, check each result before it is used and contain one found wrong late.

A result rejected at once is tried again before any other task sees it. A result rejected later,
by the check of a task that used it or by the host through ``TeamControl``, is withdrawn: the tasks
it reached are stopped or their results dropped, it is redone, and they run again. Every other task
keeps going. With ``files`` each attempt works in its own copy of the project and a withdrawn
result's files are put back; without it, what a task already changed is not undone, and the note in
its next prompt says so. With ``record`` every verdict, release and withdrawal is a signed event.

A rejection that quotes the wrong text is followed to the earliest task that already gave it. When
the check rejects that task as well, the redo starts there instead of at the task it blamed first.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .agent import Agent, Answer
from .cancel import CancelToken
from .check_basis import CheckSupport, support_of
from .handoffs import AnswerSource, answers_given
from .handover import background
from .holds import HeldCall, HoldRule, holding
from .redo_origin import Behind, OriginSuggestion
from .status_record import StatusRecord
from .task_checks import ACCEPTED, REJECTED, UNKNOWN, TaskCheck, TaskVerdict
from .task_files import TaskFiles
from .team_checks import Earlier, TaskJudge, Work, work_of
from .team_ledger import BY_HOST, HOST, Attempt, TeamLedger
from .work_record import WorkRecord

if TYPE_CHECKING:
    from .planner import PlannedTask, PlanProposal, WorkerFactory

TaskEvent = Callable[[str, "PlannedTask", Answer | None], None]
Reached = Callable[[str], Iterable[str]]
MAX_JOINS = 3


@dataclass(frozen=True)
class TaskOutcome:
    """How a task ended. ``verdict`` is what the task check said, None when there was none, and
    ``held`` names the calls refused because an earlier result was not verified. ``support`` says
    what the check rested on; ``kinds_of_support`` counts what goes beyond the worker's own model.
    ``combined`` names the files joined with another task's edits. ``work`` is what its run did, as
    recorded."""

    status: str
    text: str = ""
    reason: str | None = None
    run_id: str | None = None
    checked: bool = False
    verdict: str | None = None
    held: tuple[str, ...] = ()
    support: tuple[CheckSupport, ...] = ()
    combined: tuple[str, ...] = ()
    work: WorkRecord = WorkRecord()


@dataclass(frozen=True)
class Containment:
    """One result withdrawn after it was used: the tasks it had reached, which of those were
    stopped while running, the started tasks that were left alone, and whether it was redone.
    ``left`` names the files that could not be put back because they changed again since."""

    task: str
    reason: str
    reached: tuple[str, ...]
    stopped: tuple[str, ...]
    kept: tuple[str, ...]
    redone: bool
    note: str | None = None
    left: tuple[str, ...] = ()


@dataclass(frozen=True)
class TeamResult:
    ok: bool
    text: str
    outcomes: dict[str, TaskOutcome]
    order: tuple[str, ...]
    containments: tuple[Containment, ...] = ()
    unmerged: dict[str, tuple[str, ...]] = field(default_factory=dict)
    suggestions: tuple[OriginSuggestion, ...] = ()
    changed_directly: dict[str, tuple[str, ...]] = field(default_factory=dict)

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

    def settle(self, task_id: str) -> dict[str, str]:
        """Accept an undecided result once the team has ended, before its files and record are
        closed; the tasks whose files could not be added, with why."""

        if self._run is None or self._loop is not None:
            raise ValueError(f'Task "{task_id}" cannot be settled: use accept while a team runs.')
        return self._run.settle(task_id)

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


type ShouldCheck = Callable[[PlannedTask, str | None, WorkRecord], bool]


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
    record: StatusRecord | None = None
    files: TaskFiles | None = None
    behind: Behind | None = None
    should_check: ShouldCheck | None = None


@dataclass
class _Ended:
    """How one attempt ended, before its result is judged."""

    answer: Answer | None = None
    error: str | None = None
    has_check: bool = False
    directory: Path | None = None
    work: Work = field(default_factory=Work)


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
        self._judge = (
            None
            if options.check is None
            else TaskJudge(
                options.check, background(proposal.request, proposal.context), options.behind
            )
        )
        self._ledger = TeamLedger(
            options.record,
            options.files,
            options.reached,
            {task.id: task.depends_on for task in proposal.tasks},
        )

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
        files = self._options.files
        return TeamResult(
            ok,
            text,
            outcomes,
            tuple(self._order),
            tuple(self.containments),
            {} if files is None else files.pending(),
            () if self._judge is None else tuple(self._judge.suggestions),
            dict(self._ledger.direct),
        )

    def withdraw(self, task_id: str, reason: str, by: str = HOST) -> None:
        """Take back a result that was used, with everything it reached."""

        if task_id not in self.outcomes and task_id not in self._running:
            return
        reached, note = self._reach(task_id)
        runs = {name: self._run_of(name) for name in (task_id, *sorted(reached))}
        left = self._ledger.withdrawn(task_id, runs, reason, by)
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
                f"repeat it. {self._after_withdrawal(left)}"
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
                f"{reason}. {self._after_withdrawal(left)}"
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
                left,
            )
        )
        self._notify("contained", self.by_id[task_id], None)
        self._changed.set()

    def accept(self, task_id: str) -> None:
        for name, problem in self.settle(task_id).items():
            self.withdraw(name, problem)

    def settle(self, task_id: str) -> dict[str, str]:
        found = self.outcomes.get(task_id)
        if found is None or found.verdict != UNKNOWN:
            return {}
        self.outcomes[task_id] = replace(
            found, verdict=ACCEPTED, checked=True, support=(*found.support, BY_HOST)
        )
        return self._ledger.released(task_id)

    def _run_of(self, name: str) -> str | None:
        live = self._running.get(name)
        if live is not None:
            return live.run_id
        found = self.outcomes.get(name)
        return None if found is None else found.run_id

    def _after_withdrawal(self, left: tuple[str, ...]) -> str:
        if not self._ledger.separate:
            return "Files it changed may still hold the mistake, so check them first."
        if left:
            return (
                "Its file changes were taken back, except in these files, which changed again "
                f"since and may still hold the mistake: {', '.join(left)}."
            )
        return "Its file changes were taken back, so the project does not hold them."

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
                if name in self._known and self._carried(task):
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

    def _carried(self, task: PlannedTask) -> bool:
        """Whether a kept result still stands, with the verdict the signed record has for it."""

        kept = self._known[task.id]
        rests_on = {name: self.outcomes[name].run_id for name in sorted(self._parents(task))}
        found = self._ledger.carried(
            Attempt(task.id, kept.run_id, rests_on, {}), kept.verdict, kept.text
        )
        if not found.usable:
            del self._known[task.id]
            self._notes.setdefault(task.id, f"An earlier result of this task was {found.reason}.")
            return False
        if found.verdict != kept.verdict:
            checked = found.verdict == ACCEPTED
            self._known[task.id] = replace(
                kept, verdict=found.verdict, checked=checked, reason=found.reason
            )
        return True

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
        for attempt in range(1, options.attempts + 1):
            self._notify("start", task, None)
            try:
                answer, reason = await self._tried(task, live, extra, attempt)
            finally:
                await asyncio.to_thread(self._ledger.finish, task.id, live.run_id)
            if live.stopping:
                return self._notify("stopped", task, answer)
            if reason is None:
                return self._notify("done", task, answer)
            self.problems[task.id] = reason
            again = attempt < options.attempts and (
                options.should_retry is None or options.should_retry(task)
            )
            if not again:
                self.outcomes[task.id] = TaskOutcome("failed", reason=reason, held=tuple(live.held))
                self._notify("failed", task, answer)
                return
            self._notify("retry", task, answer)
            already = (
                "None of its file changes were kept, so start again from the project as it is."
                if self._ledger.separate
                else "Check what it already changed before you continue."
            )
            extra = (
                f"This is attempt {attempt + 1} of {options.attempts}. The previous attempt "
                f"failed: {reason}. {already}"
            )

    async def _tried(
        self, task: PlannedTask, live: _Live, extra: str, number: int
    ) -> tuple[Answer | None, str | None]:
        """Run one attempt and settle its result; the answer, and why it cannot be used."""

        ended = await self._attempt(task, live, extra)
        answer = ended.answer
        if live.stopping:
            return answer, None
        rests_on = {name: self.outcomes[name].run_id for name in sorted(self._given[task.id])}
        if answer is None or not answer.ok:
            reason = str(ended.error if answer is None else answer.reason)
            self._ledger.failed(Attempt(task.id, live.run_id, rests_on, {}), reason)
            return answer, reason
        run_id = live.run_id = answer.result.task_id
        inputs = {name: self.outcomes[name].text for name in rests_on}
        try:
            verdict, combined = await self._judged(task, live, ended, inputs, number)
        except (OSError, ValueError) as error:
            reason = f"its files could not be collected: {error}"
            self._ledger.failed(Attempt(task.id, run_id, rests_on, {}), reason)
            return answer, reason
        if live.stopping:
            return answer, None
        seen = {
            "request": background(self._proposal.request, self._proposal.context),
            "instructions": task.instructions,
            "done_when": task.done_when,
            "answer": answer.text,
            **{f"input:{name}": text for name, text in inputs.items()},
        }
        support = () if verdict is None else support_of(verdict.basis, ended.work.models)
        attempt = Attempt(task.id, run_id, rests_on, seen, support)
        checker = f"check:{getattr(self._options.check, '__name__', 'task check')}"
        if verdict is not None and verdict.verdict == REJECTED:
            reason = verdict.reason or "the task check rejected the result"
            self._ledger.rejected(attempt, reason, checker)
            wrong = await self._wrong_inputs(task, live, verdict, reason)
            if wrong and not live.stopping:
                self.problems[task.id] = reason
                for name, why in wrong.items():
                    self.withdraw(name, why, checker)
            return answer, reason
        problem = self._ledger.completed(attempt, verdict, checker)
        if problem is not None:
            return answer, problem
        said = None if verdict is None else verdict.verdict
        self.outcomes[task.id] = TaskOutcome(
            "completed",
            answer.text,
            reason=None if verdict is None else verdict.reason,
            run_id=run_id,
            checked=ended.has_check or said == ACCEPTED,
            verdict=said,
            held=tuple(live.held),
            support=support,
            combined=combined,
            work=ended.work.record,
        )
        return answer, None

    def _upstream(self, name: str) -> frozenset[str]:
        found: set[str] = set()
        waiting = [name]
        while waiting:
            fresh = self._given.get(waiting.pop(), frozenset()) - found
            found |= fresh
            waiting.extend(fresh)
        return frozenset(found)

    async def _judged(
        self,
        task: PlannedTask,
        live: _Live,
        ended: _Ended,
        inputs: Mapping[str, str],
        attempt: int,
    ) -> tuple[TaskVerdict | None, tuple[str, ...]]:
        """The verdict, and the files joined with another task's edits. The check sees the joined
        files, and is asked again when more edits came in while it was looking."""

        verdict: TaskVerdict | None = None
        combined: dict[str, None] = {}
        both: Path | None = None
        await self._ledger.submit(task.id)
        for _ in range(MAX_JOINS):
            if live.stopping:
                break
            joined = self._ledger.combine(task.id)
            combined |= dict.fromkeys(joined)
            if self._judge is None or ended.answer is None:
                break
            if verdict is not None and not joined:
                break
            if verdict is None and not self._worth_checking(task, live, ended):
                break
            if joined:
                both = await self._ledger.open_result(task.id)
            verdict = await self._judge.review(
                task,
                ended.answer.text,
                live.run_id,
                inputs,
                self._upstream(task.id),
                attempt=attempt,
                directory=both or ended.directory,
                work=ended.work,
                combined=tuple(combined),
            )
            if live.stopping or verdict.verdict != ACCEPTED:
                break
        return verdict, tuple(combined)

    def _worth_checking(self, task: PlannedTask, live: _Live, ended: _Ended) -> bool:
        asked = self._options.should_check
        return asked is None or asked(task, live.run_id, ended.work.record)

    async def _wrong_inputs(
        self, task: PlannedTask, live: _Live, verdict: TaskVerdict, reason: str
    ) -> dict[str, str]:
        """The earlier results to take back, with why: those the check blamed, or the earlier one
        they got the mistake from when the check agrees that it is wrong too."""

        wrong = {
            name: f'the check of "{task.id}" found it wrong: {reason}' for name in verdict.blames
        }
        if self._judge is None or live.stopping:
            return wrong
        order = sorted(self._upstream(task.id), key=lambda name: (len(self._upstream(name)), name))
        earlier = {
            name: Earlier(
                self.by_id[name],
                self.outcomes[name].text,
                self.outcomes[name].run_id,
                {parent: self.outcomes[parent].text for parent in sorted(self._given[name])},
            )
            for name in order
        }
        found = None
        try:
            found = await self._judge.origin(
                task.id, live.run_id, verdict, order, earlier, self._ledger.open_result
            )
        except (OSError, ValueError) as error:
            self.problems[task.id] = f"{reason} (the origin could not be judged again: {error})"
        finally:
            for name in order:
                self._ledger.close_result(name)
        if found is None:
            return wrong
        self._ledger.suggested(found, earlier[found.task].run_id)
        if found.verdict != "confirmed":
            return wrong
        kept = {name: why for name, why in wrong.items() if found.task not in self._upstream(name)}
        return {found.task: f"{found.reason}; its own check now says: {found.said}", **kept}

    async def _attempt(self, task: PlannedTask, live: _Live, extra: str) -> _Ended:
        agent: Any = None
        ended = _Ended()
        live.run_id = None
        try:
            directory = ended.directory = await self._ledger.open(task.id)
            role = self._roles[task.role]
            factory: Any = self._factory
            agent = factory(role, task) if directory is None else factory(role, task, directory)
            live.agent = agent
            ended.has_check = bool(getattr(agent, "has_check", False))
            prompt = self._proposal.worker_prompt(task, self.outcomes)
            given = [
                AnswerSource(name, self.outcomes[name].run_id, self.outcomes[name].text)
                for name in sorted(self._upstream(task.id))
                if name in self.outcomes
            ]

            def started(run_id: str) -> None:
                live.run_id = run_id

            notes = [prompt, self._ledger.note, extra]
            full = "\n\n".join(note for note in notes if note)
            with (
                answers_given(given, started=started),
                holding(lambda call: self._held(task, live, call)),
            ):
                if isinstance(agent, Agent):
                    ended.answer = await agent.run(full, cancellation=live.token)
                else:
                    ended.answer = await agent.run(full)
            ended.work = work_of(agent, ended.answer)
            return ended
        except Exception as error:
            ended.answer, ended.error = None, f"{type(error).__name__}: {error}"
            return ended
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
