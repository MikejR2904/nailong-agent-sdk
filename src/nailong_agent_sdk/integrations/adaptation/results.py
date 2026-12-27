# Copyright (c) 2026 David Michael Indraputra

"""Keep a signed status for the results of agents that our task runner did not start.

A result is accepted, unknown or withdrawn. Withdrawing one marks every recorded run it reached as
unverified, and ``gate`` stops further calls of a run that was given one of those results.
"""

from __future__ import annotations

from collections.abc import Sequence
from types import TracebackType

from ...agent.runtime import AgentRuntimeServices
from ...developer_tools.agent_handoffs import RunText, recorded_handoffs
from ...developer_tools.trace_impact import runs_reached
from ...observability.item_status import ItemState, ItemStatus, StatusAction, StatusBoard
from ...starter.check_basis import CheckSupport
from ...starter.status_record import StatusRecord
from .gate import Gate, ProposedCall


class ResultStatus:
    def __init__(self, services: AgentRuntimeServices, *, name: str | None = None) -> None:
        self._services = services
        self._record = StatusRecord(services, name=name)
        self._board = StatusBoard(services.telemetry)
        self._reached = runs_reached(services.run_root, services.run_root)

    @property
    def record_id(self) -> str:
        return self._record.run_id

    def __enter__(self) -> ResultStatus:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close(None if error is None else f"{type(error).__name__}: {error}")

    def close(self, problem: str | None = None) -> None:
        self._record.close(problem)

    def of(self, run_id: str) -> ItemStatus | None:
        return self._board.of_run(run_id)

    def why_not(self, run_id: str) -> str | None:
        """Why a result must not be used now, or None when nothing says so."""

        return self._board.withdrawn(run_id)

    def accept(
        self,
        run_id: str,
        *,
        by: str,
        reason: str | None = None,
        checks: Sequence[CheckSupport] = (),
    ) -> None:
        """Accept a result. Refused while it rests on one that is withdrawn or unverified."""

        rests_on = self._rests_on(run_id)
        for label, source in rests_on.items():
            why = self.why_not(source)
            if why is not None:
                raise ValueError(
                    f'The result of run "{run_id}" cannot be accepted: it rests on "{label}" '
                    f'(run "{source}"), which is {why}'
                )
        self._note(run_id, ItemState.ACCEPTED, StatusAction.CHECKED, by, reason, rests_on, checks)

    def leave_unknown(
        self, run_id: str, *, by: str, reason: str, checks: Sequence[CheckSupport] = ()
    ) -> None:
        self._note(
            run_id,
            ItemState.UNKNOWN,
            StatusAction.CHECKED,
            by,
            reason,
            self._rests_on(run_id),
            checks,
        )

    def withdraw(
        self, run_id: str, *, by: str, reason: str, checks: Sequence[CheckSupport] = ()
    ) -> list[str]:
        """Withdraw a result and mark the runs it reached; their ids are returned."""

        self._note(
            run_id,
            ItemState.WITHDRAWN,
            StatusAction.WITHDRAWN,
            by,
            reason,
            self._rests_on(run_id),
            checks,
        )
        reached = [item for item in dict.fromkeys(self._reached(run_id)) if item != run_id]
        for item in reached:
            known = self.of(item)
            if known is not None and known.entry.state is ItemState.WITHDRAWN:
                continue
            self._note(
                item,
                ItemState.UNKNOWN,
                StatusAction.REACHED,
                by,
                f'it is linked to the result of run "{run_id}" that was withdrawn: {reason}',
                {run_id: run_id},
                (),
            )
        return reached

    def gate(self) -> Gate:
        """Refuse the calls of a run that is withdrawn or unverified, or was given such a result.

        The state is read when a call is proposed, so a withdrawal stops a run already going."""

        def stop(call: ProposedCall) -> str | None:
            for run_id in [call.run_id, *self._rests_on(call.run_id).values()]:
                why = self.why_not(run_id)
                if why is not None:
                    return f'The result of run "{run_id}" is {why}'
            return None

        return stop

    def _rests_on(self, run_id: str) -> dict[str, str]:
        return {
            source.label: source.run_id
            for handoff in recorded_handoffs(self._services.run_root, [run_id])
            if handoff.receiver_run_id == run_id
            for source in handoff.sources
            if source.run_id is not None
        }

    def _note(
        self,
        run_id: str,
        state: ItemState,
        action: StatusAction,
        by: str,
        reason: str | None,
        rests_on: dict[str, str],
        checks: Sequence[CheckSupport],
    ) -> None:
        answer = RunText(self._services.run_root).answer(run_id)
        self._record.note(
            run_id,
            run_id,
            state,
            action,
            by=by,
            reason=reason,
            rests_on=dict(rests_on),
            seen={} if answer is None else {"answer": answer},
            checks=checks,
        )
