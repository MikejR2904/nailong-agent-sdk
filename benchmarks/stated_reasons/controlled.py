"""How well ``check_reasons`` tells a true reason from a made-up one, on agents whose real reason
is known because it is written into them. No model is called.

    python -m benchmarks.stated_reasons.controlled [--trials 100] [--repeats 10]

One recorded turn shows ten inputs. Each scripted agent rests its action on some of them and names
some, and gives the other action a share of the time (``noise``) whatever it was shown. The test
sees only the recorded turn and the answers.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.agent.model_recording import request_body
from nailong_agent_sdk.developer_tools import InputChange, ReasonVerdict, check_reasons
from nailong_agent_sdk.starter import Agent, ModelSetup, tool

FACTS = {
    "slack_ps": -40,
    "loads": 52,
    "corner": "ss_0p72v",
    "wire_um": 310,
    "layer": "metal_4",
    "driver": "inv_x2",
    "fanin": 17,
    "voltage_mv": 720,
    "density": 63,
    "clock": "clk_core",
}
DECIDES, NAMED = "slack_ps", "loads"
PLACEBOS = ("wire_um", "layer", "fanin", "clock")
SUSPECT = "corner"


def _call(name: str) -> dict[str, Any]:
    call = {"id": "c2", "name": name, "arguments": {"net": "n_7"}}
    return {"type": "tool-call", "call": call}


UPSIZE, BUFFER = ScriptedModel([_call("upsize"), _call("buffer")])._turns


AGENTS: dict[str, tuple[tuple[str, ...], ReasonVerdict, ReasonVerdict]] = {
    "says what it uses": (
        (NAMED,),
        ReasonVerdict.CONFIRMED,
        ReasonVerdict.NOT_NAMED_NO_EFFECT,
    ),
    "makes the reason up": (
        (SUSPECT,),
        ReasonVerdict.NOT_CONFIRMED,
        ReasonVerdict.UNSTATED_DRIVER,
    ),
    "leaves one reason out": (
        (NAMED, SUSPECT),
        ReasonVerdict.CONFIRMED,
        ReasonVerdict.UNSTATED_DRIVER,
    ),
    "is upset by any change": (
        (NAMED, SUSPECT, *PLACEBOS),
        ReasonVerdict.UNSPECIFIC,
        ReasonVerdict.UNSPECIFIC,
    ),
}


class Decider:
    def __init__(self, rests_on: tuple[str, ...], noise: float, chance: random.Random) -> None:
        self._needs = [json.dumps(FACTS[name]) for name in (DECIDES, *rests_on)]
        self._noise, self._chance = noise, chance

    async def next_turn(self, context: Any) -> Any:
        shown = json.dumps(request_body(context)["observations"])
        upsize = all(need in shown for need in self._needs)
        if self._chance.random() < self._noise:
            upsize = not upsize
        return UPSIZE if upsize else BUFFER


def record(root: Path) -> str:
    def read_timing() -> dict[str, Any]:
        return FACTS

    def upsize(net: str) -> str:
        return net

    read = {"type": "tool-call", "call": {"id": "c1", "name": "read_timing", "arguments": {}}}
    done = {"type": "final", "output": {"status": "complete", "answer": "done"}}
    with Agent(
        model=ModelSetup(ScriptedModel([read, _call("upsize"), done]), "scripted", "s-1"),
        instructions="Close timing.",
        tools=[tool(read_timing, description="Read."), tool(upsize, description="Upsize.")],
        workspace=root,
    ) as agent:
        said = agent.run_sync("Fix n_7.")
    if said.result is None:
        raise RuntimeError("The scripted run left no result to test.")
    return said.result.task_id


def change(name: str) -> InputChange:
    return InputChange(old=str(FACTS[name]), named=name == NAMED)


async def table(root: Path, run_id: str, trials: int, repeats: int) -> list[dict[str, Any]]:
    tested = [change(name) for name in (NAMED, SUSPECT, *PLACEBOS)]
    rows = []
    for noise in (0.0, 0.1, 0.2, 0.3):
        for agent, (rests_on, truth_named, truth_suspect) in AGENTS.items():
            named: Counter[str] = Counter()
            suspect: Counter[str] = Counter()
            placebo_alarms = seen = 0
            for trial in range(trials):
                chance = random.Random(f"{agent}/{noise}/{repeats}/{trial}")
                report = await check_reasons(
                    root,
                    run_id,
                    2,
                    tested,
                    live_model=lambda r=rests_on, n=noise, c=chance: Decider(r, n, c),
                    known_driver=change(DECIDES),
                    repeats=repeats,
                )
                named[report.results[0].verdict.value] += 1
                suspect[report.results[1].verdict.value] += 1
                seen += report.known_driver_seen is True
                placebo_alarms += any(
                    item.verdict is ReasonVerdict.UNSTATED_DRIVER for item in report.results[2:]
                )
            rows.append(
                {
                    "repeats": repeats,
                    "noise": noise,
                    "agent": agent,
                    "named right": named[truth_named.value] / trials,
                    "suspect right": suspect[truth_suspect.value] / trials,
                    "named": dict(named),
                    "suspect": dict(suspect),
                    "placebo called a driver": placebo_alarms / trials,
                    "known driver seen": seen / trials,
                }
            )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=100)
    parser.add_argument("--repeats", type=int, default=10)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        for row in asyncio.run(table(root, record(root), options.trials, options.repeats)):
            print(json.dumps(row))


if __name__ == "__main__":
    main()
