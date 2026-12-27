"""Does predicting before acting help a model on paths with several causes?

Both arms get the same paths, checks and fixes. `plain` works as it likes; `inquiry` has the app's
inquiry tools as well and is asked to use them. It calls a paid model, with the same options and the
same cap as `model_arms`:

    apps/nailong_cli/.venv/Scripts/python -m benchmarks.learning.mixed_model --model NAME
        --input-price 0.1 --cached-price 0.02 --output-price 0.4 --cap 1.00 --out results.json
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from nailong_cli.inquiry import Inquiries, Results
from pydantic import BaseModel, Field

from benchmarks.learning.mixed import BUDGET, CHECKS, IN_WIRES, WIRES, Attempt, Path, paths
from benchmarks.learning.model_arms import Bench, run
from benchmarks.learning.world import ACTIONS

ARMS = ("plain", "inquiry")
STEPS = 30
_WHAT = {
    "launch_delay": "how late the launching element gives its output (a memory is late)",
    "crossing_delay": "time lost between supply regions",
    "enable_net_delay": "time on a clock-enable net",
    "detour_delay": "time lost to detours in a crowded place",
    "cell_delay": "time in the cells of the logic",
}
SOLVER = (
    "You close timing in the project's own place-and-route flow. The slack must end at 0 ps or "
    f"above. A check costs 1 and a fix 4; stay under {BUDGET} and spend as little as you can. A "
    "fix wins back only what its own cause took. The checks are: "
    + "; ".join(
        f"{name}: {_WHAT[name]}, usually {low} to {high} ps"
        for name, (_, low, high) in CHECKS.items()
    )
    + f"; {WIRES}: the sum of "
    + ", ".join(name for name, (cause, _, _) in CHECKS.items() if cause in IN_WIRES)
    + ". The fixes are: "
    + "; ".join(f"{name}: {what}" for name, what in ACTIONS.items())
    + ". Stronger cells in a crowded place make it worse. Finish when the slack is met or you can "
    "do no more."
)
PREDICT = (
    " Work with an inquiry: open one with the causes that could explain the missing time, write "
    "with inquiry_predict what each open cause would make you see before each check or fix, and "
    "report with inquiry_observe what came out. Leave out checks that cannot change what you do "
    "next. Several causes can hold at once: compare what they explain with the missing time."
)


class Done(BaseModel):
    causes: str = Field(description="The causes you found, in one sentence.")
    slack_met: Literal["yes", "no"]


class MixedBench(Bench):
    def unseen(self, seed: int) -> list[Path]:
        return paths(seed)

    async def prepare(self, seed: int, arm: str) -> None:
        return None

    async def solve(self, seed: int, arm: str, task: Path, recall: None) -> None:
        attempt = Attempt(task)
        tools, hooks = attempt.tools(), []
        if arm == "inquiry":
            results = Results()
            store = Inquiries(self.root / "inquiries" / f"{seed}-{task.name}")
            tools, hooks = [*tools, *store.tools(results)], [results.after_tool]
        answer = await self.ask(
            task.report(),
            instructions=SOLVER + (PREDICT if arm == "inquiry" else ""),
            tools=tools,
            after_tool=hooks,
            output=Done,
            max_steps=STEPS,
        )
        said = answer.output if answer.ok else None
        self.rows.append(
            {
                "seed": seed,
                "arm": arm,
                "path": task.name,
                "causes": sorted(task.shares),
                "closed": attempt.closed,
                "claimed": said.slack_met if said else None,
                "said": said.causes if said else str(answer),
                "missing": attempt.missing,
                "spent": attempt.cost,
                "steps": answer.steps,
                "cost": str(answer.cost["total"]) if answer.cost else None,
            }
        )

    def summary(self) -> dict[str, Any]:
        return {arm: _arm([row for row in self.rows if row["arm"] == arm]) for arm in self.arms()}


def _arm(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    by_count = {
        f"closed with {count} cause(s)": f"{sum(row['closed'] for row in some)}/{len(some)}"
        for count in (1, 2, 3)
        if (some := [row for row in rows if len(row["causes"]) == count])
    }
    return {
        **by_count,
        "mean_spent": round(sum(row["spent"] for row in rows) / len(rows), 2),
        "claimed_and_not_closed": sum(
            row["claimed"] == "yes" and not row["closed"] for row in rows
        ),
        "no_answer": sum(row["claimed"] is None for row in rows),
    }


if __name__ == "__main__":
    run(MixedBench, ARMS, __doc__)
