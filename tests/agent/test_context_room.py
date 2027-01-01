import pytest

from nailong_agent_sdk.agent.base_agent.context_room import ContextRoom
from nailong_agent_sdk.agent.model import ModelTurnResponse, ProviderUsage
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.memory.context_projection import ContextProjectionPolicy
from tests.support.agents import (
    TURN_ADAPTER,
    FnExecutor,
    arun,
    definition,
    final,
    ok,
    task,
    tool,
    tool_call,
)

STEPS = 30


class Counting:
    """Reads a new file each step, and counts ``scale`` tokens for each estimated one."""

    def __init__(self, scale=1.0):
        self.scale, self.shown = scale, []

    async def next_turn(self, context):
        self.shown.append(context)
        step = len(self.shown)
        turn = final() if step == STEPS else tool_call(f"c{step}", "read", {"path": f"f{step}"})
        used = int(context.projection.estimated_tokens * self.scale)
        usage = ProviderUsage(input_tokens=used, output_tokens=0)
        return ModelTurnResponse(turn=TURN_ADAPTER.validate_python(turn), usage=usage)


def run(model, **policy):
    from nailong_agent_sdk.agent.base_agent import BaseAgent

    bounds = {"context_token_budget": 8_000, "episode_token_budget": 6_000, **policy}
    agent = BaseAgent(
        definition(tools=[tool("read")], max_iterations=STEPS + 1),
        model,
        require_tool_authorization=False,
        tool_executor=FnExecutor(lambda _, given: ok({"text": given.call.id + " word" * 300})),
        context_projection_policy=ContextProjectionPolicy(**bounds),
    )
    result = arun(agent.run(task()))
    assert result.status is AgentRunStatus.COMPLETED
    return result.projection_history


def changes(model):
    """The steps at which a result shown the step before is gone."""

    shown = [{item.episode_id for item in context.observations} for context in model.shown]
    return sum(not before <= after for before, after in zip(shown, shown[1:], strict=False))


def test_results_go_in_groups_so_the_start_of_the_request_stays():
    one_by_one, in_groups = Counting(), Counting()
    run(one_by_one)
    history = run(in_groups, release_share=0.4)
    assert changes(one_by_one) > 10 and changes(in_groups) <= 4
    assert all(item.estimated_tokens <= 8_000 for item in history)
    assert (
        min(len(item.compacted_episode_ids) for item in history if item.compacted_episode_ids) > 1
    )


def test_what_does_not_fit_is_named_with_its_handle_and_not_left_out():
    tight = {"context_token_budget": 5_000, "episode_token_budget": 5_000}
    silent, named = Counting(), Counting()
    run(silent, compacted_stub_token_budget=600, **tight)
    run(named, compacted_stub_token_budget=600, release_share=0.3, **tight)

    def lost(model):
        last = model.shown[-1]
        here = {item.episode_id for item in last.observations}
        return [item.id for item in last.episodes if item.id not in here]

    assert lost(silent) and not lost(named)
    assert named.shown[-1].compacted_episodes[-1].handle_id


def test_the_budget_holds_in_the_tokens_the_provider_counts():
    plain, counted = Counting(1.5), Counting(1.5)
    run(plain, release_share=0.3)
    run(counted, release_share=0.3, budget_in_provider_tokens=True)

    def most(model):
        return max(item.projection.estimated_tokens for item in model.shown[2:]) * 1.5

    assert most(plain) > 8_000 >= most(counted)


def test_a_request_with_much_reasoning_does_not_change_the_measure():
    room = ContextRoom()
    room.asked(1_000, 0, [])
    room.answered(ProviderUsage(input_tokens=1_300, output_tokens=5_100, reasoning_tokens=5_000))
    assert (room.scale, room.thinking, room.written) == (1.3, 5_000, 100)
    room.asked(1_000, 0, [])
    room.answered(ProviderUsage(input_tokens=6_400, output_tokens=0))
    assert (room.scale, room.thinking) == (1.3, 0)


@pytest.mark.parametrize(("counted", "scale"), [(10, 0.5), (90_000, 3.0), (None, 1.0)])
def test_a_strange_count_moves_the_budget_only_so_far(counted, scale):
    room = ContextRoom()
    room.asked(1_000, 0, [])
    room.answered(ProviderUsage(input_tokens=counted))
    assert room.scale == scale
    limits = room.limits(ContextProjectionPolicy(), 50_000, [])
    assert limits.context == 3_000
