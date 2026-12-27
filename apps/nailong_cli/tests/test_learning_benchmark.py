import asyncio
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from nailong_agent_sdk.agent.cost_model import PriceTable, TokenPrice

from tests.conftest import call, in_order, tool_names

REPOSITORY = str(Path(__file__).resolve().parents[3])
sys.path.append(REPOSITORY)
try:
    from benchmarks.learning.model_arms import Bench, CapReached, Purse, app_settings, summary
    from benchmarks.learning.world import ACTIONS, RIGHT, cause, gain, past_cases, unseen_tasks
finally:
    sys.path.remove(REPOSITORY)


def test_one_action_is_right_for_every_block_and_every_cause_is_asked_for():
    for seed in range(20):
        tasks = unseen_tasks(seed)
        assert {task.answer for task in tasks} == set(RIGHT.values())
        for task in tasks:
            best = max(ACTIONS, key=lambda action: gain(task.block, action))
            assert best == task.answer and gain(task.block, best) > 0


def test_a_trap_is_a_past_block_whose_cause_changed():
    past = {block.name: block for block, _, _ in past_cases(3)}
    traps = [task for task in unseen_tasks(3) if task.kind == "trap"]
    assert len(traps) == 10
    assert all(cause(past[task.block.name]) != cause(task.block) for task in traps)


def test_no_past_case_says_why_in_general():
    text = " ".join(answer for _, _, answer in past_cases(0)).lower()
    assert not any(word in text for word in ("because", "macro", "packing", "supply", "loads"))


def bench(tmp_path, *turns, cap="1"):
    setup = in_order(*turns).setup
    price = TokenPrice(
        input_per_million=Decimal(1),
        cached_input_per_million=Decimal(1),
        output_per_million=Decimal(1),
    )
    prices = PriceTable({(setup.provider, setup.name): price})
    settings, out = app_settings(tmp_path / "app"), tmp_path / "out.json"
    return Bench(setup, prices, Purse(Decimal(cap)), tmp_path, settings, out, 1), setup.model


def choose(action):
    return {"type": "final", "output": {"cause": "c", "action": action}}


def test_a_run_whose_cost_is_unknown_counts_towards_the_cap(tmp_path):
    tried, model = bench(tmp_path, choose("retime"), choose("retime"), cap="0.02")
    with pytest.raises(CapReached, match="cap of 0.02 is reached"):
        asyncio.run(tried.round(0, ("nothing",), 2))
    assert len(model.calls) == 1


def test_the_arms_differ_only_in_what_can_be_looked_up(tmp_path, monkeypatch):
    monkeypatch.setattr(Purse, "add", lambda self, answer: None)
    (task,) = unseen_tasks(0)[:1]
    lookup = [call("recall_search", query="slack"), choose(task.answer)]
    tried, model = bench(
        tmp_path, choose("retime"), *lookup, {"type": "final", "output": {"lessons": []}}, *lookup,
        *lookup,
    )  # fmt: skip
    asyncio.run(tried.round(0, ("nothing", "cases", "lessons", "taught"), 1))
    assert summary(tried.rows)["taught"]["transfer"] == "1/1"
    assert summary(tried.rows)["nothing"]["transfer"] == "0/1"
    assert not tool_names(model.calls[0]) and "'lessons'" not in str(model.calls[2].observations)
    assert "'lessons'" in str(model.calls[-1].observations)
