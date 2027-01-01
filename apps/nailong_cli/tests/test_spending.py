from __future__ import annotations

from contextlib import closing
from decimal import Decimal

from nailong_agent_sdk.agent.model import (
    _AGENT_TURN_ADAPTER,
    ModelTurnResponse,
    ProviderUsage,
)
from nailong_agent_sdk.developer_tools.diagnose import diagnose_run
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from nailong_agent_sdk.starter import ModelSetup

from tests.conftest import call, final, run_cli, write_user_config

BYPASS = ["--permission-mode", "bypass", "--allow-unsandboxed"]
PRICES = """
[prices.scripted-1]
input_per_million = 1.0
cached_input_per_million = 0.1
output_per_million = 1.0
"""


class Charging:
    """Charges the same for every turn, and says so when ``charged`` is given."""

    def __init__(self, *turns: dict, charged: float | None) -> None:
        self.turns, self.charged, self.asked = list(turns), charged, 0

    async def next_turn(self, context):
        self.asked += 1
        usage = ProviderUsage(input_tokens=500_000, output_tokens=0, reported_cost=self.charged)
        turn = _AGENT_TURN_ADAPTER.validate_python(self.turns[self.asked - 1])
        return ModelTurnResponse(turn=turn, usage=usage)


def talk(project, home, model, lines="Go\n/cost\n/exit\n"):
    setup = ModelSetup(model, "scripted", "scripted-1")
    return run_cli(
        project, home, BYPASS, lines=lines, interactive=True, build=lambda config, environ: setup
    )


def test_what_the_provider_charged_counts_before_the_price_table(project, home):
    write_user_config(home, PRICES)
    _, out, err, _ = talk(project, home, Charging(final("ok"), charged=0.8))
    assert "spent this run: 0.8" in out, err
    _, out, err, _ = talk(project, home, Charging(final("ok"), charged=None))
    assert "spent this run: 0.5" in out, err


def test_a_charge_counts_without_a_price_table(project, home):
    _, out, err, _ = talk(project, home, Charging(final("ok"), charged=0.25))
    assert "spent this run: 0.25" in out and "had no price" not in out, err


def test_a_turn_ends_at_the_call_that_uses_up_the_budget(project, home):
    write_user_config(home, "max_budget_usd = 1.0\n")
    turns = [call("glob", pattern=f"*{n}") for n in range(8)]
    model = Charging(*turns, final("ok"), charged=0.4)
    _, out, err, _ = talk(project, home, model, "Go\nGo on\n/exit\n")
    assert model.asked == 3
    assert "The budget of 1.0 is used up (1.2 spent)" in out + err
    root = project / ".nailong" / "workspace"
    with closing(TelemetryStore(root, read_only=True)) as record:
        [run] = record.run_ids_for_event("agent.terminated")
    end = diagnose_run(root, run).terminal
    assert end.code == "BUDGET_USED_UP" and "(1.2 spent)" in end.message


def test_a_run_is_counted_once():
    from types import SimpleNamespace

    from nailong_cli.cost import Spending

    spending = Spending(None)
    told = SimpleNamespace(result=SimpleNamespace(task_id="a"), cost={"total": "0.5"})
    spending.on_usage("a", ProviderUsage(reported_cost=0.7), None)
    spending.add(told)
    assert (spending.total, spending.turns_without_price) == (Decimal("0.7"), 0)
    told.result.task_id = "b"
    spending.add(told)
    assert spending.total == Decimal("1.2")
    spending.on_usage("c", ProviderUsage(), None)
    told.result.task_id, told.cost = "c", None
    spending.add(told)
    assert spending.turns_without_price == 1
