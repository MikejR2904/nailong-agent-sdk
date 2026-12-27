# Copyright (c) 2026 David Michael Indraputra

"""Keep one status for each result of a team and apply it to the record and to the files.

A result is accepted, unknown or withdrawn. Its files are added to the project when it is accepted,
or when it completes and the caller gave no check. When it is withdrawn its files are put back, and
every run it reached is unknown until its task is done again.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from ..foundations.hashing import sha256_hex
from ..observability.item_status import ItemState, StatusAction, StatusBoard
from .check_basis import CheckBasis, CheckSupport, Independence
from .redo_origin import OriginSuggestion
from .status_record import StatusRecord
from .task_checks import ACCEPTED, UNKNOWN, TaskVerdict
from .task_files import FileChange, TaskFiles

RUNNER = "team-runner"
HOST = "host"
COPY_NOTE = (
    "You work in your own copy of the project. The files you change in it are added to the project "
    "once your result is accepted, so use relative paths and do not write to the project by its "
    "full path."
)
GIT_NOTE = (
    "You can read the git history. Commits you make in the copy are not kept, only the files."
)
AGAIN = " (judged again)"
BY_HOST = CheckSupport(CheckBasis("human", HOST), Independence.HUMAN)


@dataclass(frozen=True)
class Attempt:
    """One attempt as the ledger needs it: its run, what it was given and what was judged."""

    task: str
    run_id: str | None
    rests_on: Mapping[str, str | None]
    seen: Mapping[str, str]
    checks: tuple[CheckSupport, ...] = ()


@dataclass(frozen=True)
class Carried:
    """What the signed record says of a result kept from an earlier run: its verdict, and
    ``usable`` false when it was withdrawn since."""

    verdict: str | None
    reason: str | None = None
    usable: bool = True


class TeamLedger:
    def __init__(
        self,
        record: StatusRecord | None,
        files: TaskFiles | None,
        reached: Callable[[str], Iterable[str]] | None,
        parents: Mapping[str, Sequence[str]],
    ) -> None:
        self._record = record
        self._files = files
        self._reached = reached
        self._parents = parents
        self._attempts: dict[str, Attempt] = {}
        self._submitted: set[str] = set()
        self.direct: dict[str, tuple[str, ...]] = {}
        if record is not None and files is not None:
            record.written = files.written

    @property
    def separate(self) -> bool:
        return self._files is not None

    @property
    def note(self) -> str:
        """What a worker is told about its copy."""

        if self._files is None:
            return ""
        return f"{COPY_NOTE} {GIT_NOTE}" if self._files.has_git else COPY_NOTE

    async def open(self, task: str) -> Path | None:
        if self._files is None:
            return None
        self._submitted.discard(task)
        return await asyncio.to_thread(self._files.open, task, self._upstream(task))

    def carried(self, attempt: Attempt, verdict: str | None, text: str) -> Carried:
        """Take a result from an earlier run as the signed record has it, not as the caller's own
        notes do: a verdict the record does not hold, or holds for another text, is unknown."""

        if self._record is None:
            return Carried(verdict)
        found = None
        if attempt.run_id is not None:
            found = StatusBoard(self._record.services.telemetry).of_run(attempt.run_id)
        if found is not None and found.tainted:
            return Carried(None, f"{found.label}: {found.entry.reason}", usable=False)
        reason = None if found is None else found.entry.reason
        judged = None if found is None else found.entry.seen.get("answer")
        if found is None and verdict == ACCEPTED:
            verdict, reason = UNKNOWN, "the signed record holds no verdict on it"
        elif judged is not None and judged != sha256_hex(text):
            verdict, reason = UNKNOWN, "the kept answer is not the one that was judged"
        elif found is not None and found.entry.state is ItemState.ACCEPTED:
            verdict = ACCEPTED
        elif found is not None:
            unchecked = verdict is None and found.entry.action is StatusAction.UNCHECKED
            verdict = None if unchecked else UNKNOWN
        state = ItemState.ACCEPTED if verdict == ACCEPTED else ItemState.UNKNOWN
        kept = Attempt(attempt.task, attempt.run_id, attempt.rests_on, {"answer": text})
        self._attempts[attempt.task] = kept
        self._note(kept, state, StatusAction.CARRIED, RUNNER, reason)
        return Carried(verdict, reason)

    def failed(self, attempt: Attempt, reason: str) -> None:
        """The attempt gave no usable result, so nothing says what it left behind is right."""

        self._discard(attempt, reason)
        self._note(attempt, ItemState.UNKNOWN, StatusAction.FAILED, RUNNER, reason)

    def rejected(self, attempt: Attempt, reason: str, by: str) -> None:
        self._discard(attempt, reason)
        self._note(attempt, ItemState.WITHDRAWN, StatusAction.REJECTED, by, reason)
        self._reach(attempt.task, attempt.run_id, reason, ())

    def completed(self, attempt: Attempt, verdict: TaskVerdict | None, by: str) -> str | None:
        """Record a result that may be used and add its files when they may be added; why the
        attempt cannot stand after all, or None."""

        self._attempts[attempt.task] = attempt
        if self._files is not None and attempt.task not in self._submitted:
            try:
                self._files.submit(attempt.task, self._upstream(attempt.task))
            except (OSError, ValueError) as error:
                reason = f"its files could not be collected: {error}"
                self.failed(attempt, reason)
                return reason
        said = None if verdict is None else verdict.verdict
        why = None if verdict is None else verdict.reason
        if said == ACCEPTED:
            self._note(attempt, ItemState.ACCEPTED, StatusAction.CHECKED, by, why)
        elif said == UNKNOWN:
            self._note(attempt, ItemState.UNKNOWN, StatusAction.CHECKED, by, why)
            self._waiting(attempt)
            return None
        else:
            self._note(attempt, ItemState.UNKNOWN, StatusAction.UNCHECKED, RUNNER, None)
        return self._merge(attempt.task).get(attempt.task)

    async def open_result(self, task: str) -> Path | None:
        """A copy of the project as one completed task left it, to judge that task again."""

        if self._files is None:
            return None
        upstream = {*self._upstream(task), task}
        return await asyncio.to_thread(self._files.open, f"{task}{AGAIN}", upstream)

    def close_result(self, task: str) -> None:
        if self._files is not None:
            self._files.finish(f"{task}{AGAIN}")

    async def submit(self, task: str) -> None:
        """Keep aside what the attempt changed; raises when it cannot be collected."""

        if self._files is None or task in self._submitted:
            return
        await asyncio.to_thread(self._files.submit, task, self._upstream(task))
        self._submitted.add(task)

    def combine(self, task: str) -> tuple[str, ...]:
        """Join the task's edits, line by line, with those another task has added to the same
        files meanwhile, and name the files joined. A file that cannot be joined stays as it is
        and is reported as a conflict later. Nothing else runs between this and a merge right
        after it, so no edit can come in unseen."""

        return () if self._files is None else self._files.combine(task)

    def released(self, task: str) -> dict[str, str]:
        """An undecided result was accepted by the host; the tasks whose files could not go in."""

        attempt = self._attempts.get(task) or Attempt(task, None, {}, {})
        attempt = replace(attempt, checks=(*attempt.checks, BY_HOST))
        self._attempts[task] = attempt
        self._note(attempt, ItemState.ACCEPTED, StatusAction.RELEASED, HOST, None)
        return self._merge(task)

    def suggested(self, found: OriginSuggestion, run_id: str | None) -> None:
        """Record where a mistake seemed to begin and what the check then said."""

        if self._record is not None:
            self._record.suggested(found, run_id)

    def withdrawn(
        self, task: str, runs: Mapping[str, str | None], reason: str, by: str
    ) -> tuple[str, ...]:
        """Take back a result and what the ``runs`` of the tasks it reached produced; the files
        that hold a later change and were left."""

        attempt = Attempt(task, runs.get(task), {}, {})
        self._note(attempt, ItemState.WITHDRAWN, StatusAction.WITHDRAWN, by, reason)
        others = {name: run for name, run in runs.items() if name != task}
        for name, run in others.items():
            self._note(
                Attempt(name, run, {task: attempt.run_id}, {}),
                ItemState.UNKNOWN,
                StatusAction.REACHED,
                RUNNER,
                f'it used a result of "{task}" that was withdrawn: {reason}',
            )
        self._reach(task, attempt.run_id, reason, tuple(run for run in runs.values() if run))
        if self._files is None:
            return ()
        for name in runs:
            self._files_note("discarded", name, runs[name], self._files.drop(name), reason)
        report = self._files.undo(runs)
        for name, changes in report.restored.items():
            self._files_note("put-back", name, runs[name], changes, reason)
        left = sorted({path for paths in report.kept.values() for path in paths})
        for name, paths in report.kept.items():
            why = f"changed again since, so left as they are: {', '.join(paths)}"
            self._files_note("not-put-back", name, runs[name], (), why)
        return tuple(left)

    def finish(self, task: str, run_id: str | None) -> None:
        """Delete the task's copy, and name the project files that changed directly while it ran:
        the task may have reached past its copy, or someone else edited them."""

        if self._files is None:
            return
        changed = self._files.changed_directly(task)
        if changed:
            self.direct[task] = tuple(sorted({*self.direct.get(task, ()), *changed}))
            why = f"changed in the project itself while the task ran: {', '.join(changed)}"
            self._files_note("changed-directly", task, run_id, (), why)
        self._files.finish(task)
        self.close_result(task)

    def _upstream(self, task: str) -> frozenset[str]:
        found: set[str] = set()
        waiting = [task]
        while waiting:
            fresh = set(self._parents.get(waiting.pop(), ())) - found
            found |= fresh
            waiting.extend(fresh)
        return frozenset(found)

    def _merge(self, task: str) -> dict[str, str]:
        if self._files is None:
            return {}
        report = self._files.approve(task)
        for name, changes in report.merged.items():
            self._files_note("merged", name, self._attempts[name].run_id, changes, None)
        for name, problem in report.conflicts.items():
            attempt = self._attempts[name]
            self._files_note("conflict", name, attempt.run_id, (), problem)
            self._note(attempt, ItemState.UNKNOWN, StatusAction.CONFLICT, RUNNER, problem)
        return report.conflicts

    def _waiting(self, attempt: Attempt) -> None:
        if self._files is None:
            return
        paths = self._files.pending().get(attempt.task, ())
        if paths:
            why = f"not added until the result is accepted: {', '.join(paths)}"
            self._files_note("waiting", attempt.task, attempt.run_id, (), why)

    def _discard(self, attempt: Attempt, reason: str) -> None:
        if self._files is None:
            return
        try:
            changes = self._files.submit(attempt.task)
        except (OSError, ValueError):
            changes = ()
        self._files.drop(attempt.task)
        self._files_note("discarded", attempt.task, attempt.run_id, changes, reason)

    def _reach(self, task: str, run_id: str | None, reason: str, known: Sequence[str]) -> None:
        """Mark the runs that are not tasks, such as the helpers of a task, that it reached."""

        if self._record is None or self._reached is None or run_id is None:
            return
        try:
            reached = sorted({*self._reached(run_id)} - {*known, run_id})
        except Exception as error:
            self._files_note("reach-unknown", task, run_id, (), f"{type(error).__name__}: {error}")
            return
        for run in reached:
            self._note(
                Attempt(f"{task}/{run}", run, {task: run_id}, {}),
                ItemState.UNKNOWN,
                StatusAction.REACHED,
                RUNNER,
                f'it is linked to a result of "{task}" that was withdrawn: {reason}',
            )

    def _note(
        self, attempt: Attempt, state: ItemState, action: StatusAction, by: str, reason: str | None
    ) -> None:
        if self._record is None:
            return
        self._record.note(
            attempt.task,
            attempt.run_id,
            state,
            action,
            by=by,
            reason=reason,
            rests_on=attempt.rests_on,
            seen=attempt.seen,
            checks=attempt.checks,
        )

    def _files_note(
        self,
        action: str,
        task: str,
        run_id: str | None,
        changes: Sequence[FileChange],
        reason: str | None,
    ) -> None:
        if self._record is not None and (changes or action not in {"discarded", "merged"}):
            self._record.files(
                action, task, run_id, [change.payload() for change in changes], reason
            )
