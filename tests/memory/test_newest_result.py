"""The latest step's results come before anything older, shortened when they do not fit whole."""

import pytest

from nailong_agent_sdk.foundations.contracts import (
    ModelObservation,
    ProjectedToolResult,
    ToolResultHandle,
)
from nailong_agent_sdk.memory.context import assemble_initial_context
from nailong_agent_sdk.memory.context_projection import ContextProjectionPolicy, ContextProjector
from nailong_agent_sdk.memory.episode_store import InMemoryEpisodeStore
from tests.support.agents import definition, task

BUDGET = 3_000


def result(step, size, name="r"):
    text = f"START-{name}" + "x" * size + f"END-{name}"
    return ModelObservation(
        kind="tool-result",
        iteration=step,
        message=f"result {name}",
        result=ProjectedToolResult(
            status="succeeded",
            handle=ToolResultHandle(
                handle_id=f"h-{name}", content_hash="0" * 64, byte_count=size, truncated=False
            ),
            preview={"text": text},
        ),
    )


def project(observations, block=0):
    policy = ContextProjectionPolicy(
        context_token_budget=BUDGET, episode_token_budget=256, observation_block=block
    )
    return ContextProjector(policy).project(
        assemble_initial_context(definition(), task()), observations, [], InMemoryEpisodeStore()
    )


@pytest.mark.parametrize("block", [0, 4])
def test_a_newest_result_that_is_too_large_is_shortened_and_kept(block):
    old = [result(step, 300, f"old{step}") for step in range(1, 6)]
    projection = project([*old, result(6, 60_000, "new")], block)
    last = projection.observations[-1]
    assert last.message == "result new" and last.result.handle.truncated
    assert "START-new" in str(last.result.preview) and "END-new" in str(last.result.preview)
    assert projection.metadata.shortened_observation_count == 1
    assert projection.metadata.estimated_tokens <= BUDGET


def test_every_result_of_the_latest_step_keeps_a_share_of_the_room():
    latest = [result(2, 40_000, "a"), result(2, 40_000, "b"), result(2, 50, "small")]
    projection = project([result(1, 300, "old"), *latest])
    kept = {o.message: o for o in projection.observations}
    assert {"result a", "result b", "result small"} <= set(kept)
    assert not kept["result small"].result.handle.truncated
    assert projection.metadata.shortened_observation_count == 2
    assert projection.metadata.estimated_tokens <= BUDGET


def test_nothing_is_shortened_while_the_latest_step_fits():
    projection = project([result(1, 60_000, "old"), result(2, 300, "new")])
    assert projection.metadata.shortened_observation_count == 0
    assert [o.message for o in projection.observations] == ["result new"]


def test_a_block_does_not_drop_a_part_of_the_latest_step_that_fits():
    latest = [result(9, 300, f"n{index}") for index in range(3)]
    for older in range(1, 9):
        observations = [*(result(1, 2_500, f"o{n}") for n in range(older)), *latest]
        kept = [o.message for o in project(observations, block=8).observations]
        assert kept[-3:] == ["result n0", "result n1", "result n2"]
