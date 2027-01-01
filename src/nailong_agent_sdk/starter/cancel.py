# Copyright (c) 2026 David Michael Indraputra

"""A flag a caller sets to stop a run between steps."""

from __future__ import annotations

from ..foundations.contracts import AgentFailure


class CancelToken:
    def __init__(self) -> None:
        self._cancelled = False
        self.stopped_because: AgentFailure | None = None

    def cancel(self, because: AgentFailure | None = None) -> None:
        """Stop the run. ``because`` says who or what stopped it; the first one given is kept."""

        if self.stopped_because is None and not self._cancelled:
            self.stopped_because = because
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled
