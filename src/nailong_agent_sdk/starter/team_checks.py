# Copyright (c) 2026 David Michael Indraputra

"""Ask the caller's check about the results of a team, and about where a rejected one went wrong."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..memory.context_projection import FileToolResultJournal
from .check_basis import model_names
from .redo_origin import Behind, OriginSuggestion, OriginVerdict, suggest_origin, usable_quotes
from .task_checks import ACCEPTED, REJECTED, TaskCheck, TaskReview, TaskVerdict, judge
from .unmentioned import Unmentioned, unmentioned_results
from .work_record import WorkRecord, work_record

if TYPE_CHECKING:
    from .planner import PlannedTask


@dataclass(frozen=True)
class Work:
    """What a check needs to know of a finished attempt beside its answer."""

    models: tuple[str, ...] = ()
    unmentioned: Unmentioned = Unmentioned()
    record: WorkRecord = WorkRecord()


@dataclass(frozen=True)
class Earlier:
    """A completed earlier task, as a check is asked about it again."""

    task: PlannedTask
    text: str
    run_id: str | None
    inputs: Mapping[str, str]


def work_of(agent: Any, answer: Any) -> Work:
    """The models behind an attempt and the results its answer leaves out. An agent that keeps no
    records, such as a stand-in of the caller, gives none."""

    services = getattr(agent, "services", None)
    if services is None:
        return Work(model_names(agent))
    try:
        journal = FileToolResultJournal(services.run_root, read_only=True)
        found = unmentioned_results(journal, answer.result.task_id, answer.text)
    except (OSError, ValueError) as error:
        found = Unmentioned(problem=f"{type(error).__name__}: {error}")
    done = work_record(services, answer.result.task_id)
    return Work(model_names(agent), found, done)


class TaskJudge:
    def __init__(self, check: TaskCheck, request: str, behind: Behind | None) -> None:
        self._check = check
        self._request = request
        self._behind = behind
        self.suggestions: list[OriginSuggestion] = []

    async def review(
        self,
        task: PlannedTask,
        text: str,
        run_id: str | None,
        inputs: Mapping[str, str],
        upstream: frozenset[str],
        *,
        attempt: int = 1,
        directory: Path | None = None,
        work: Work | None = None,
        combined: tuple[str, ...] = (),
        suspected: str | None = None,
    ) -> TaskVerdict:
        left_out = Unmentioned() if work is None else work.unmentioned
        review = TaskReview(
            self._request,
            task,
            text,
            run_id,
            inputs,
            attempt,
            directory,
            left_out.results,
            left_out.omitted,
            left_out.problem,
            combined,
            suspected,
            WorkRecord() if work is None else work.record,
        )
        return await judge(self._check, review, upstream)

    async def origin(
        self,
        task_id: str,
        run_id: str | None,
        verdict: TaskVerdict,
        order: Sequence[str],
        earlier: Mapping[str, Earlier],
        open_copy: Callable[[str], Awaitable[Path | None]],
    ) -> OriginSuggestion | None:
        """Look for an earlier start than the one the check blamed, and ask the check about it.

        ``order`` lists the tasks this one depends on, the earliest first. The suggestion is
        "confirmed" only when the check rejects the suggested task as well, judged in a copy that
        ``open_copy`` makes of the project as that task left it."""

        quotes = usable_quotes(verdict.wrong_text, self._request)
        try:
            found = suggest_origin(
                task_id,
                quotes,
                order,
                {name: item.text for name, item in earlier.items()},
                {task_id: run_id, **{name: item.run_id for name, item in earlier.items()}},
                self._behind,
            )
        except Exception as error:
            problem = (
                f"the recorded evidence could not be followed: {type(error).__name__}: {error}"
            )
            self.suggestions.append(OriginSuggestion(task_id, task_id, problem))
            return None
        if found is None or found.task in verdict.blames:
            return None
        suspect = earlier[found.task]
        before = frozenset(order[: order.index(found.task)])
        again = await self.review(
            suspect.task,
            suspect.text,
            suspect.run_id,
            suspect.inputs,
            before,
            directory=await open_copy(found.task),
            suspected=f'{found.reason}. The check of "{task_id}" said: {verdict.reason}',
        )
        said: dict[str, OriginVerdict] = {REJECTED: "confirmed", ACCEPTED: "not confirmed"}
        found = replace(found, verdict=said.get(again.verdict, "undecided"), said=again.reason)
        self.suggestions.append(found)
        return found
