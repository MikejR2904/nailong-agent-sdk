from __future__ import annotations

from decimal import Decimal

from nailong_agent_sdk.agent.model import ProviderContinuation, ProviderUsage

from nailong_cli.closing import finish_now, is_finish_now
from nailong_cli.cost import Spending
from tests.conftest import call, final, write_user_config
from tests.test_spending import Charging, talk


class Speaking(Charging):
    """Charges as told for each turn, and writes a sentence beside its tool calls."""

    def __init__(self, *turns, charged):
        super().__init__(*turns, charged=charged[0])
        self.each, self.seen = charged, []

    async def next_turn(self, context):
        self.seen.append(context)
        self.charged = self.each[self.asked]
        response = await super().next_turn(context)
        if response.turn.type == "final":
            return response
        said = {"assistant_extra": {"content": f"Step {self.asked}: the reset is late."}}
        spoken = ProviderContinuation(provider="scripted", state=said)
        return type(response)(turn=response.turn, usage=response.usage, continuation=spoken)


def told(context):
    return [item.message for item in context.observations if item.kind == "user-message"]


def test_the_agent_is_asked_to_finish_while_a_report_still_fits(project, home):
    write_user_config(home, "max_budget_usd = 1.0\n")
    turns = [call("glob", pattern=f"*{n}") for n in range(3)]
    model = Speaking(*turns, final("Half is done."), charged=[0.25] * 4)
    _, out, err, _ = talk(project, home, model, "Go\n/exit\n")
    assert "asked to finish with a report" in out and "Half is done." in out, err
    assert not told(model.seen[1])
    [message] = told(model.seen[2])
    assert "not from the user" in message and "about 2 more model call(s)" in message
    assert len(told(model.seen[3])) == 1


def test_a_turn_that_ends_without_a_report_says_where_it_stands(project, home):
    write_user_config(home, "max_budget_usd = 1.0\n")
    write = call("write_file", path="cpu.v", content="module cpu; endmodule\n")
    model = Speaking(write, call("glob", pattern="*"), charged=[0.1, 5.0])
    _, out, err, _ = talk(project, home, model, "Go\n/exit\n")
    assert "is used up (5.1 spent)" in out and "Where it stands, from the record" in out, err
    assert "Files changed: cpu.v" in out
    assert "last words, not checked: Step 2: the reset is late." in out
    assert "message(s) the agent did not read" not in out

    write_user_config(home, "max_budget_usd = 50.0\n")
    after = Speaking(final("ok"), charged=[0.1])
    from nailong_agent_sdk.starter import ModelSetup

    from tests.conftest import run_cli

    setup = ModelSetup(after, "scripted", "scripted-1")
    run_cli(project, home, ["-c", "-p", "Go on"], build=lambda config, environ: setup)
    given = after.seen[0].task.input
    assert given["you_were_stopped_after_writing"] == "Step 2: the reset is late."


def test_a_warning_comes_once_and_never_when_the_budget_is_gone():
    warned: list[int] = []
    spending = Spending(1.0)
    with spending.ends_with(lambda why: None, warned.append):
        for cost in (0.3, 0.3, 0.1, 0.1):
            spending.on_usage("a", ProviderUsage(reported_cost=cost), None)
    assert warned == [1] and spending.total == Decimal("0.8")
    with spending.ends_with(lambda why: None, warned.append):
        spending.on_usage("b", ProviderUsage(reported_cost=9), None)
    assert warned == [1]
    assert is_finish_now(finish_now(2)) and not is_finish_now("Go on")


def test_the_warning_leaves_room_for_a_call_as_dear_as_the_dearest_of_the_last_ones():
    warned: list[tuple[int, Decimal]] = []
    spending = Spending(0.0731)
    with spending.ends_with(
        lambda why: None, lambda calls: warned.append((calls, Decimal("0.0731") - spending.total))
    ):
        for cost in (0.0014, 0.0016, 0.0028, 0.0033, 0.0056, 0.0083, 0.0060, 0.0135, 0.0087):
            assert warned == []
            spending.on_usage("a", ProviderUsage(reported_cost=cost), None)
    assert warned == [(2, Decimal("0.0219"))]
