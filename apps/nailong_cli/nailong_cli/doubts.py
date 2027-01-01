"""Follow what was found wrong into the conversation: the turns, and so the summary, that used it.

A summary keeps what a turn said and loses where it came from. The turns stay in the session with
the run that made each one, so what a withdrawal reaches can still be found after /compact. A
turn that built on a lesson or an assumption found wrong since, and did not test it, is followed the
same way.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from nailong_agent_sdk.developer_tools import runs_reached
from nailong_agent_sdk.starter.sessions import runs_of

from .config import CliConfig
from .run_status import RunStatus

if TYPE_CHECKING:
    from .state import ReplState


def linked_runs(config: CliConfig, status: RunStatus | None) -> Callable[[str], set[str]]:
    """The runs one run's output reached: by answers, files and results, and by the findings and
    pages other runs were shown."""

    through_records = runs_reached(config.workspace, config.workspace)

    def reached(run_id: str) -> set[str]:
        linked = set(through_records(run_id))
        if status is not None:
            linked |= status.readers({run_id, *linked})
        return linked - {run_id}

    return reached


class Doubts:
    """Which turns of the session used a result that was withdrawn; looked up again only when
    another result has been withdrawn or the session is another one."""

    def __init__(self) -> None:
        self._known: tuple[str, int, tuple[str, ...]] | None = None
        self._told: set[int] = set()
        self._turns: dict[int, str] = {}

    def turns(self, state: ReplState) -> dict[int, str]:
        status = state.parts.run_status
        if status is None:
            return {}
        withdrawn = status.withdrawn()
        lessons = state.parts.lessons
        doubtful = {} if lessons is None else lessons.doubtful()
        if state.parts.assumptions is not None:
            doubtful = {**state.parts.assumptions.doubtful(), **doubtful}
        now = (state.session.id, len(withdrawn), tuple(sorted(doubtful)))
        if now == self._known:
            return self._turns
        if self._known is None or self._known[0] != state.session.id:
            self._told = set()
        self._known, self._turns = now, {}
        if not withdrawn and not doubtful:
            return self._turns
        reached = linked_runs(state.config, status)
        reasons: dict[str, str] = {}
        for run_id, why in {**doubtful, **withdrawn}.items():
            for linked in (run_id, *sorted(reached(run_id))):
                reasons.setdefault(linked, why)
        for turn in state.session.turns:
            reason: str | None = next(
                (reasons[run] for run in runs_of(turn) if run in reasons), None
            )
            if reason is not None:
                self._turns[turn["number"]] = reason
        return self._turns

    def notice(self, state: ReplState) -> str | None:
        """What the agent is told with its next message, or None when nothing was withdrawn."""

        found = self.turns(state)
        if not found:
            return None
        lines = [f"turn {number}: {reason}" for number, reason in sorted(found.items())]
        return (
            "Since these earlier turns, something they used was found wrong. Their answers, and "
            "any summary that covers them, may repeat it. Do not rely on them for it; look again. "
            + "; ".join(lines)
        )

    def tell(self, state: ReplState) -> None:
        """Tell the user once about each turn."""

        fresh = sorted(set(self.turns(state)) - self._told)
        self._told.update(fresh)
        if fresh:
            numbers = ", ".join(str(number) for number in fresh)
            state.console.line(
                state.console.style(
                    f"  Turn {numbers} of this conversation used something found wrong "
                    f"since: {self._turns[fresh[0]]}. The agent is told not to rely on it.",
                    "yellow",
                )
            )
