"""One call to the small model beside the conversation, with a fixed form for its answer."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from nailong_agent_sdk.starter import Agent
from pydantic import BaseModel

from .cost import price_table

if TYPE_CHECKING:
    from .state import ReplState

STEPS = 2


def ask_small_model[Reply: BaseModel](
    state: ReplState,
    *,
    name: str,
    instructions: str,
    request: str,
    given: dict[str, Any],
    reply: type[Reply],
) -> tuple[Reply, str]:
    """The filled form and the run that wrote it. The agent has no tools, its cost counts towards
    the budget, and a call that does not complete raises ``ValueError``."""

    from .turns import small_setup

    parts, config = state.parts, state.config
    parts.spending.check()
    setup = small_setup(state)
    with Agent(
        model=setup,
        instructions=instructions,
        output=reply,
        max_steps=STEPS,
        invalid_output_retries=1,
        model_turn_timeout_seconds=config.model_timeout_seconds or None,
        workspace=config.workspace,
        evidence=parts.evidence,
        prices=price_table(config, setup),
        on_usage=parts.spending.on_usage,
        name=name,
        authorization_policy=parts.policy,
    ) as writer:
        answer = state.runner.run(writer.run(request, input=given))
    parts.spending.add(answer)
    if not answer.ok:
        raise ValueError(str(answer))
    return answer.output, answer.result.task_id


__all__ = ["ask_small_model"]
