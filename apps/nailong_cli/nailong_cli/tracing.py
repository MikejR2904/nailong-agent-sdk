"""Follow what was found wrong through the record: back to where it began, forward to what it
influenced, and into the errors that lessons are drawn from.

A trace can end at something the agent remembered, such as a lesson or an earlier turn. The match is
on the wrong words themselves, so it shows where they already stood, not that they were believed.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from functools import wraps
from typing import TYPE_CHECKING, Any

from nailong_agent_sdk.developer_tools import (
    instructed_memory,
    memory_origins,
    memory_uses,
    trace_text,
)
from nailong_agent_sdk.starter import Answer, TaskReview, TaskVerdict
from nailong_agent_sdk.starter.sessions import runs_of

from .doubts import linked_runs

if TYPE_CHECKING:
    from nailong_agent_sdk.starter import TaskOutcome

    from .state import ReplState

MIN_TEXT = 3


class ErrorWatch:
    """Keeps each result of one team that a check refused or that was withdrawn after use."""

    def __init__(
        self, state: ReplState, plan_id: str, request: str, completed: dict[str, TaskOutcome]
    ) -> None:
        self._state = state
        self._plan = plan_id
        self._request = request
        self._runs = {name: item.run_id for name, item in completed.items()}
        self._wrong: dict[str, tuple[str, ...]] = {}
        self._said: dict[str, tuple[str, ...]] = {}

    def watching(self, check: Callable[..., Any] | None) -> Callable[..., Any] | None:
        """The same check, with the words it calls wrong noted."""

        if check is None:
            return None

        @wraps(check)
        async def watched(review: TaskReview) -> Any:
            verdict = check(review)
            if inspect.isawaitable(verdict):
                verdict = await verdict
            if isinstance(verdict, TaskVerdict) and verdict.verdict == "rejected":
                self._said[verdict.reason or ""] = verdict.wrong_text
                if review.run_id:
                    self._wrong[review.run_id] = verdict.wrong_text
            return verdict

        return watched

    def done(self, task: str, outcome: TaskOutcome) -> None:
        self._runs[task] = outcome.run_id
        errors = self._state.parts.errors
        if errors is not None and outcome.verdict == "accepted" and outcome.run_id:
            errors.fixed(self._plan, task, outcome.run_id, outcome.text)

    def refused(self, task: str, reason: str, answer: Answer) -> None:
        run_id = answer.result.task_id if answer.result is not None else None
        status = self._state.parts.run_status
        if run_id and status is not None and status.of(run_id) is not None:
            self._keep(task, reason, run_id, self._wrong.get(run_id, ()))

    def contained(self, task: str, reason: str, reached: tuple[str, ...]) -> None:
        run_id = self._runs.pop(task, None)
        if run_id:
            said = [text for why, text in self._said.items() if why and why in reason]
            self._keep(task, reason, run_id, said[-1] if said else (), reached)

    def _keep(
        self,
        task: str,
        reason: str,
        run_id: str,
        wrong: tuple[str, ...],
        reached: tuple[str, ...] = (),
    ) -> None:
        errors = self._state.parts.errors
        if errors is None:
            return
        began = _remembered(self._state, run_id, wrong)
        errors.record(
            plan=self._plan,
            request=self._request,
            task=task,
            reason=reason,
            run_id=run_id,
            wrong_text=wrong,
            began_in=tuple(began),
            reached=reached,
        )
        if began:
            console = self._state.console
            text = f"  The wrong text was already in memory: {', '.join(began)}. {_advice(began)}"
            console.line(console.style(text, "yellow"))


def _remembered(state: ReplState, run_id: str, wrong: tuple[str, ...]) -> list[str]:
    wanted = tuple(text for text in wrong if len(text.strip()) >= MIN_TEXT)
    if not wanted:
        return []
    workspace = state.config.workspace
    report = trace_text(workspace, workspace, run_id, wanted)
    if report is None:
        return instructed_memory(workspace, [run_id], wanted)
    return memory_origins(report, workspace, wanted)


def _advice(refs: list[str]) -> str:
    lesson = next((ref for ref in refs if ref.startswith("lesson:")), None)
    if lesson is None:
        return "Look at it before it is used again."
    ident = lesson.partition(":")[2]
    return f"If the lesson is wrong: /lessons failed {ident} WHAT HAPPENED."


def _trace(state: ReplState, arguments: list[str]) -> bool:
    wrong = " ".join(arguments).strip().strip('"')
    if len(wrong) < MIN_TEXT:
        raise ValueError(f"Usage: /trace WRONG TEXT (at least {MIN_TEXT} characters)")
    turns = [turn for turn in state.session.turns if runs_of(turn)]
    workspace = state.config.workspace
    if not turns:
        raise ValueError("No turn of this conversation has a recorded run to trace.")
    plain = " ".join(wrong.split()).casefold()
    says = [turn for turn in turns if plain in " ".join(str(turn["answer"]).split()).casefold()]
    turn = (says or turns)[-1]
    line = state.console.line
    line(f"  Turn {turn['number']}{'' if says else ' (its answer does not hold the text)'}:")
    began: list[str] = []
    for run_id in runs_of(turn):
        report = trace_text(workspace, workspace, run_id, (wrong,))
        if report is None:
            line(f"    {run_id}: its records cannot be read.")
            began += instructed_memory(workspace, [run_id], (wrong,))
            continue
        line(f"    {report.summary}")
        began += memory_origins(report, workspace, (wrong,))
    if began:
        line(f"  It was already in memory: {', '.join(dict.fromkeys(began))}. {_advice(began)}")
    return True


def influence_lines(state: ReplState, ident: str) -> list[str]:
    """What was built on a lesson, and how many runs were only shown it."""

    lessons, status = state.parts.lessons, state.parts.run_status
    recall = state.parts.recall
    if lessons is None or status is None or recall is None:
        return []
    built = lessons.built_on(ident)
    only_shown = lessons.shown_to(ident) - built
    reached = linked_runs(state.config, status)
    linked = built | {run for one in built for run in reached(one)}
    found = [
        f"{session} turn {turn['number']}"
        for session, turn in recall.every_turn()
        if linked & set(runs_of(turn))
    ]
    wiki, discoveries = state.parts.wiki, state.parts.discoveries
    if wiki is not None:
        found += [f"wiki:{page}" for page in wiki.names() if wiki.producer(page) in linked]
    if discoveries is not None:
        found += [
            f"discovery:{row['id']}"
            for row in discoveries.listing("all")
            if row.get("producer_run_id") in linked
        ]
    lines = []
    if built:
        shown = ", ".join(found) or f"{len(built)} run(s) that no saved turn holds"
        lines.append(f"built on it: {shown}")
    likely = _repeated(state, f"lesson:{ident}", only_shown)
    if likely:
        turns = {
            run: f"{s} turn {t['number']}" for s, t in recall.every_turn() for run in runs_of(t)
        }
        shown = "; ".join(f'{turns.get(run, run)} ("{words}")' for run, words in likely.items())
        lines.append(f"likely used without saying so, for its words came back: {shown}")
    silent = len(only_shown) - len(likely)
    if silent:
        lines.append(f"shown to {silent} more run(s) that did not say they used it")
    return lines


def _repeated(state: ReplState, ref: str, runs: set[str]) -> dict[str, str]:
    """The runs that wrote words of a remembered item which nothing else they saw held."""

    found: dict[str, str] = {}
    for run in sorted(runs):
        try:
            uses = memory_uses(state.config.workspace, run)
        except (OSError, ValueError):
            continue
        words = next((item.words for item in uses if item.memory_ref == ref and item.words), None)
        if words:
            found[run] = words[0]
    return found


TRACE_HELP = {"trace": "/trace WRONG TEXT: where a wrong text in an answer came from"}
TRACE_COMMANDS: dict[str, Callable[..., bool]] = {"trace": _trace}

__all__ = ["TRACE_COMMANDS", "TRACE_HELP", "ErrorWatch", "influence_lines"]
