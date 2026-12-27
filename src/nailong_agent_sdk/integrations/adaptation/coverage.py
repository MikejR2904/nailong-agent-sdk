# Copyright (c) 2026 David Michael Indraputra

"""What an adapter can show of another SDK's run, and what it cannot.

Each run an adapter records begins with this declaration, so a report on the run can say "this SDK
does not show that" where silence would read as "nothing was wrong".
"""

from __future__ import annotations

from enum import IntEnum, StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field, model_validator

from ...developer_tools.recorded_coverage import COVERAGE_EVENT
from ...foundations.contracts import StrictModel
from ...observability.telemetry_store import TelemetryStore

DECLARED_EVENT = COVERAGE_EVENT


class Basis(StrEnum):
    """Whether the other SDK said a fact itself or the adapter worked it out."""

    REPORTED = "reported"
    INFERRED = "inferred"


class SupportLevel(IntEnum):
    RECORDED = 1
    TRACEABLE = 2
    CONTROLLED = 3


class Sight(StrEnum):
    """The kinds of fact an adapter can pass on."""

    AGENTS = "agent start and end"
    MODEL_CALLS = "model calls"
    TOOL_RESULTS = "full tool results"
    HANDOFFS = "handoffs between agents"
    FILES = "file reads and writes"
    REFUSALS = "calls stopped before they run"


_NEEDED = {
    SupportLevel.RECORDED: frozenset({Sight.AGENTS}),
    SupportLevel.TRACEABLE: frozenset({Sight.AGENTS, Sight.TOOL_RESULTS, Sight.HANDOFFS}),
    SupportLevel.CONTROLLED: frozenset(
        {Sight.AGENTS, Sight.TOOL_RESULTS, Sight.HANDOFFS, Sight.REFUSALS}
    ),
}


class Coverage(StrictModel):
    framework: str = Field(min_length=1)
    version: str | None = None
    level: SupportLevel
    sees: list[Sight] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def level_is_backed_by_what_it_sees(self) -> Coverage:
        missing = _NEEDED[self.level] - set(self.sees)
        if missing:
            names = ", ".join(sorted(item.value for item in missing))
            raise ValueError(
                f'Adapter "{self.framework}" declares level {self.level.name.lower()} and does '
                f"not see: {names}."
            )
        return self

    def controlled(self) -> Coverage:
        """The same adapter with a gate that is asked before each call runs."""

        if self.level < SupportLevel.TRACEABLE:
            return self.model_copy(update={"sees": [*self.sees, Sight.REFUSALS]})
        sees = list(dict.fromkeys([*self.sees, Sight.REFUSALS]))
        return self.model_copy(update={"level": SupportLevel.CONTROLLED, "sees": sees})

    def payload(self) -> dict[str, Any]:
        return {**self.model_dump(mode="json"), "level": self.level.name.lower()}


def declared_coverage(run_root: Path, run_id: str) -> Coverage | None:
    """What the adapter that recorded a run said it can see; None for a run of our own SDK."""

    telemetry = TelemetryStore(run_root, read_only=True)
    try:
        for event in telemetry.iter_events(run_id, event_types={DECLARED_EVENT}):
            level = SupportLevel[str(event.payload["level"]).upper()]
            return Coverage.model_validate({**event.payload, "level": level})
    finally:
        telemetry.close()
    return None
