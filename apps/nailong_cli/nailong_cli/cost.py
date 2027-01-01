"""What a session has cost, from the prices you configured, and the budget you set."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal

from nailong_agent_sdk.agent.cost_model import CallCost, PriceTable, TokenPrice
from nailong_agent_sdk.agent.model import ProviderUsage
from nailong_agent_sdk.foundations.contracts import AgentFailure
from nailong_agent_sdk.starter import Answer, ModelSetup

from .config import CliConfig

BUDGET_USED_UP = "BUDGET_USED_UP"
CALLS_AVERAGED = 5


class BudgetReached(Exception):
    pass


def price_table(config: CliConfig, setup: ModelSetup) -> PriceTable | None:
    spec = config.prices.get(setup.name)
    if spec is None:
        return None
    price = TokenPrice(
        input_per_million=Decimal(str(spec["input_per_million"])),
        cached_input_per_million=Decimal(str(spec["cached_input_per_million"])),
        output_per_million=Decimal(str(spec["output_per_million"])),
    )
    return PriceTable({(setup.provider, setup.name): price})


def paid_for(usage: ProviderUsage, cost: CallCost | None) -> Decimal | None:
    """What a call cost: what the provider says it charged, else what the price table gives."""

    if usage.reported_cost:
        return Decimal(str(usage.reported_cost))
    if cost is not None:
        return cost.total
    return None if usage.reported_cost is None else Decimal(0)


class Spending:
    """What was spent, counted at each model call, so that the budget also ends a turn that is
    under way. The call that reaches it is still paid for."""

    def __init__(self, budget: float | None) -> None:
        self.budget = Decimal(str(budget)) if budget is not None else None
        self.total = Decimal(0)
        self.turns_without_price = 0
        self._lock = threading.Lock()
        self._counted: dict[str, bool] = {}
        self._stops: list[Callable[[AgentFailure], None]] = []
        self._warnings: list[Callable[[int], None]] = []
        self._latest: deque[Decimal] = deque(maxlen=CALLS_AVERAGED)

    @property
    def used_up(self) -> bool:
        return self.budget is not None and self.total >= self.budget

    def on_usage(self, run_id: str, usage: ProviderUsage, cost: CallCost | None) -> None:
        paid = paid_for(usage, cost)
        with self._lock:
            self._counted[run_id] = self._counted.get(run_id, True) and paid is not None
            self.total += paid or 0
            if paid:
                self._latest.append(paid)
            stops = list(self._stops) if self.used_up else []
            warnings = self._warnings_due()
        for warn, calls in warnings:
            warn(calls)
        for stop in stops:
            stop(AgentFailure(code=BUDGET_USED_UP, message=self.told()))

    def _warnings_due(self) -> list[tuple[Callable[[int], None], int]]:
        """Those to warn, each once, when no more is left than for one call of the usual price and
        one as dear as the dearest of the last ones."""

        if self.budget is None or self.used_up or not self._latest:
            return []
        usual = sum(self._latest, Decimal(0)) / len(self._latest)
        left = self.budget - self.total
        if left > usual + max(self._latest):
            return []
        due = [(warn, max(1, int(left / usual))) for warn in self._warnings]
        self._warnings.clear()
        return due

    @contextmanager
    def ends_with(
        self,
        stop: Callable[[AgentFailure], None],
        warn: Callable[[int], None] | None = None,
    ) -> Iterator[None]:
        """While this is open, call ``stop`` with the reason when the budget is used up, and before
        that ``warn``, once, with the number of model calls that still fit. A call can cost much
        more than the ones before it, so the budget can also end without a warning."""

        self._stops.append(stop)
        if warn is not None:
            self._warnings.append(warn)
        try:
            yield
        finally:
            self._stops.remove(stop)
            if warn in self._warnings:
                self._warnings.remove(warn)

    def add(self, answer: Answer) -> None:
        """Count a run that has ended. The calls that were counted as they came are not again."""

        with self._lock:
            priced = self._counted.pop(answer.result.task_id, None)
            if priced is None and answer.cost is not None:
                self.total += Decimal(answer.cost["total"])
            elif not priced:
                self.turns_without_price += 1

    def add_cost(self, cost: Decimal | None) -> None:
        """Count a model call made outside an agent's run; None is a call without a price."""

        with self._lock:
            if cost is None:
                self.turns_without_price += 1
            else:
                self.total += cost

    def check(self) -> None:
        if self.used_up:
            raise BudgetReached(self.told())

    def told(self) -> str:
        return (
            f"The budget of {self.budget} is used up ({self.total} spent); raise "
            "max_budget_usd or start a new run."
        )

    def lines(self, last: Answer | None) -> list[str]:
        lines = [f"  spent this run: {self.total}"]
        if self.budget is not None:
            lines.append(f"  budget: {self.budget} ({self.budget - self.total} left)")
        if last is not None and last.cost is not None:
            lines.append(f"  last turn: {last.cost}")
        if self.turns_without_price:
            lines.append(
                f"  {self.turns_without_price} turn(s) had no price: add [prices.MODEL] to your "
                "settings to count them"
            )
        return lines
