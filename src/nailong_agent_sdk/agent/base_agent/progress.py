# Copyright (c) 2026 David Michael Indraputra

"""What one run carries from step to step."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from ...foundations.contracts import (
    AgentLifecycleEvent,
    AgentPrompt,
    ContextProjectionMetadata,
    ModelObservation,
    ScopedAgentTask,
)
from ...memory.episode_store import InMemoryEpisodeStore
from ...memory.episodes import InMemoryEpisodeGraph
from ...observability.telemetry_models import TelemetryContext
from ...state.project_state_models import ProjectState
from ..model import ProviderContinuation
from .context_room import ContextRoom
from .types import CancellationToken


@dataclass
class RunProgress:
    task: ScopedAgentTask
    prompt: AgentPrompt
    episodes: InMemoryEpisodeGraph
    memory: InMemoryEpisodeStore
    telemetry_context: TelemetryContext
    emit: Callable[..., None]
    events: list[AgentLifecycleEvent]
    project_state: ProjectState
    deadline: float | None = None
    cancellation: CancellationToken | None = None
    observations: list[ModelObservation] = field(default_factory=list)
    projection_history: list[ContextProjectionMetadata] = field(default_factory=list)
    continuation: ProviderContinuation | None = None
    protected_episode_ids: frozenset[str] = frozenset()
    iteration: int = 0
    failures: Counter[type[Exception]] = field(default_factory=Counter)
    room: ContextRoom = field(default_factory=ContextRoom)

    @property
    def completed(self) -> int:
        """The steps before this one."""

        return self.iteration - 1

    def count_failure(self, kind: type[Exception]) -> int:
        """How often this kind has come since the last model turn that succeeded."""

        self.failures[kind] += 1
        return self.failures[kind]

    def tell(self, message: str) -> None:
        """Show the model what went wrong in this step."""

        self.observations.append(
            ModelObservation(kind="agent-error", iteration=self.iteration, message=message)
        )
