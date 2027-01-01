# Copyright (c) 2026 David Michael Indraputra

"""How much of the context budget the working memory may fill, in the tokens the provider counts."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ...foundations.contracts import ModelObservation
from ...foundations.hashing import estimate_tokens
from ...memory.context_projection import ContextProjectionPolicy, ProjectionRoom, latest_step
from ..model import ProviderUsage
from ..provider_context import SYSTEM_PROMPT

_SMALLEST_SCALE = 0.5
_LARGEST_SCALE = 3.0
_THINKING_THAT_BLURS = 0.1
_LEAST_ROOM = 0.25


@dataclass
class ContextRoom:
    """What the last request showed about the size of the next one.

    An estimate from the number of characters is too low for code, and the projection leaves out
    what goes beside it: the system text, the state, the output schema, and once more the latest
    calls with their results, as the provider's protocol asks. Only what the provider reports and
    what the run holds goes in, so a replay from the record finds the same room.

    ``thinking`` is what the model reasoned in its last turn. Providers that show it want it back
    with the results of the calls it led to. It goes with one request only, so it takes no room from
    the working memory; a request can therefore be larger than the budget by this much.
    """

    scale: float = 1.0
    thinking: int = 0
    written: int = 0
    _estimated: int = 0

    def limits(
        self, policy: ContextProjectionPolicy, beside: int, observations: Sequence[ModelObservation]
    ) -> ProjectionRoom:
        """The room for the next projection, in estimated tokens."""

        budget = policy.context_token_budget
        room = int((budget - self.written) / self.scale) - beside - self._repeated(observations)
        return ProjectionRoom(
            context=max(room, int(budget * _LEAST_ROOM)),
            episodes=int(policy.episode_token_budget / self.scale),
        )

    def asked(self, projected: int, beside: int, observations: Sequence[ModelObservation]) -> None:
        self._estimated = projected + beside + self._repeated(observations)

    def answered(self, usage: ProviderUsage) -> None:
        """Compare what the provider counted with the estimate. A request that carried much
        reasoning says nothing, because not every provider counts it."""

        counted = (usage.input_tokens or 0) - self.written
        if self._estimated and counted > 0 and self.thinking <= counted * _THINKING_THAT_BLURS:
            self.scale = min(max(counted / self._estimated, _SMALLEST_SCALE), _LARGEST_SCALE)
        self.thinking = usage.reasoning_tokens or 0
        self.written = max((usage.output_tokens or 0) - self.thinking, 0)

    def _repeated(self, observations: Sequence[ModelObservation]) -> int:
        return sum(estimate_tokens(item) for item in latest_step(observations) if item.tool_call_id)


def beside_the_projection(project_state_view: Any, output_schema: Any) -> int:
    return (
        estimate_tokens(SYSTEM_PROMPT)
        + estimate_tokens(project_state_view)
        + estimate_tokens(output_schema or {})
    )
