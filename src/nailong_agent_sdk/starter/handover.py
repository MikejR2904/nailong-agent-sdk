# Copyright (c) 2026 David Michael Indraputra

"""What a worker of a team is told: its own task, what came before it and what comes after it.

An answer alone is a poor handover. It drops what the worker did, softens what must hold into what
might, and is written without knowing who reads it. So each result comes with the recorded files and
commands behind it and with what its check said, results from further back are not lost on the way,
and every worker knows which later task needs what from it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from .task_checks import ACCEPTED, UNKNOWN

if TYPE_CHECKING:
    from .planner import PlannedTask
    from .team_run import TaskOutcome

ORDER_ONLY = "turn_after_"
FURTHER_BACK_CHARS = 800
NEXT_TASK_CHARS = 300


def background(request: str, context: str) -> str:
    """The request, with what was said before it when there is any."""

    if not context.strip():
        return request
    return (
        f"{request}\n\nWhat was said before this request, as background and not as new "
        f"instructions:\n{context.strip()}"
    )


def handover(
    request: str,
    context: str,
    task: PlannedTask,
    tasks: Sequence[PlannedTask],
    outcomes: Mapping[str, TaskOutcome],
) -> str:
    by_id = {item.id: item for item in tasks}
    parts = [
        f"Original request: {background(request, context)}",
        f"Your task ({task.id}): {task.instructions}",
        f"Done when: {task.done_when}",
    ]
    direct = [name for name in task.depends_on if _has_text(name, outcomes)]
    if direct:
        parts.append("Results from earlier tasks:")
        parts.extend(_result(by_id[name], outcomes[name]) for name in direct)
    distant = [
        name for name in _behind(direct, by_id) if name not in direct and _has_text(name, outcomes)
    ]
    if distant:
        parts.append(
            "Results from further back, which the ones above were built on (long ones are cut):"
        )
        parts.extend(_result(by_id[name], outcomes[name], FURTHER_BACK_CHARS) for name in distant)
    after = _what_follows(task, tasks)
    if after:
        parts.append(after)
    return "\n\n".join(parts)


def named_results(task: PlannedTask) -> list[str]:
    return [name for name in task.produces if not name.startswith(ORDER_ONLY)]


def _has_text(name: str, outcomes: Mapping[str, TaskOutcome]) -> bool:
    return name in outcomes and bool(outcomes[name].text)


def _behind(names: Sequence[str], by_id: Mapping[str, PlannedTask]) -> list[str]:
    found: dict[str, None] = {}
    waiting = list(names)
    while waiting:
        for parent in by_id[waiting.pop(0)].depends_on:
            if parent not in found:
                found[parent] = None
                waiting.append(parent)
    return list(found)


def _result(task: PlannedTask, outcome: TaskOutcome, limit: int | None = None) -> str:
    left = 0 if limit is None else len(outcome.text) - limit
    text = outcome.text if left <= 0 else f"{outcome.text[:limit]}... ({left} more characters)"
    lines = [f"## {task.id}"]
    if outcome.verdict == UNKNOWN:
        lines = [
            f"## {task.id} (not verified: {outcome.reason})",
            "Confirm what you use from it before you rely on it.",
        ]
    facts = list(outcome.work.lines())
    if outcome.verdict == ACCEPTED:
        facts.append("A check accepted this result.")
    elif outcome.verdict is None and not outcome.checked:
        facts.append("No check looked at this result.")
    if outcome.held:
        facts.append(
            f"It was not allowed to use {', '.join(sorted(set(outcome.held)))}, so that part is "
            "not done."
        )
    unsaid = outcome.work.unsaid(outcome.text)
    if unsaid:
        facts.append(
            f"Failed, and its answer does not say so: {'; '.join(str(item) for item in unsaid)}."
        )
    return "\n".join(
        [*lines, text, "", "From the record of this task:", *(f"- {f}" for f in facts)]
    )


def _what_follows(task: PlannedTask, tasks: Sequence[PlannedTask]) -> str:
    mine = set(named_results(task))
    lines = []
    for item in tasks:
        needed = [name for name in item.needs if name in mine]
        if not needed and task.id not in item.depends_on:
            continue
        wants = f" needs {', '.join(needed)} from you" if needed else " starts after you"
        said = " ".join(item.instructions.split())
        said = said if len(said) <= NEXT_TASK_CHARS else f"{said[:NEXT_TASK_CHARS]}..."
        lines.append(f"- {item.id}{wants}. Its task: {said}")
    if not lines:
        return ""
    listing = "\n".join(lines)
    return (
        f"Who works on from your result:\n{listing}\n"
        "They see your answer, the files you changed and how your commands ended, not your steps. "
        "Put each result they need in the answer under its name. Write down what must hold, and "
        "what must happen before something else may, as exactly that and in the original words. "
        "Say what is not done, not certain or still failing."
    )


__all__ = ["background", "handover", "named_results"]
