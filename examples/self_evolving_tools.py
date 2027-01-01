# Copyright (c) 2026 David Michael Indraputra

"""Run from package root: ``uv run python examples/self_evolving_tools.py``.

An agent proposes a tool, a reviewer approves it, its tests run, and a later version replaces it.
The model is scripted so the example runs offline and spends no tokens; the reviewer here
approves automatically and runs tools natively (isolation="native"), which a real deployment
should not: leave the default, Docker, and read each proposal.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.starter import Agent, Forge, ModelSetup

SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer"}},
    "required": ["value"],
    "additionalProperties": False,
}


def proposal(source: str, expected: int) -> dict:
    return {
        "name": "scale",
        "description": "Scale a whole number.",
        "input_schema": SCHEMA,
        "source": source,
        "tests": [{"arguments": {"value": 3}, "expect": expected}],
    }


def tool_call(tool_name: str, **arguments: object) -> dict:
    return {
        "type": "tool-call",
        "call": {"id": f"c-{tool_name}", "name": tool_name, "arguments": arguments},
    }


def final(answer: str) -> dict:
    return {"type": "final", "output": {"status": "complete", "answer": answer}}


def review(candidate) -> bool:
    print(f"reviewing {candidate.name} v{candidate.version}")
    print(candidate.diff or "(no diff)")
    return True


async def main() -> None:
    with TemporaryDirectory(prefix="agent-sdk-forge-") as temporary:
        root = Path(temporary)
        forge = Forge(root / "forge", reviewer=review, isolation="native")
        script = [
            tool_call("propose_tool", **proposal("def run(value):\n    return value * 2\n", 6)),
            tool_call("use_forged_tool", name="forged_scale", arguments={"value": 10}),
            tool_call("propose_tool", **proposal("def run(value):\n    return value * 3\n", 9)),
            tool_call("use_forged_tool", name="forged_scale", arguments={"value": 10}),
            final("built a tool, used it, then improved it"),
        ]
        setup = ModelSetup(ScriptedModel(script), "scripted", "scripted-1")
        with Agent(
            model=setup, instructions="Build what you need.", tools=[forge], workspace=root / "ws"
        ) as agent:
            answer = await agent.run("Make a scaling tool, use it, then make it better.")
        print(answer)
        print("active:", forge.listing()["active"])
        later = ModelSetup(
            ScriptedModel([tool_call("forged_scale", value=10), final("used it by name")]),
            "scripted",
            "scripted-1",
        )
        with Agent(
            model=later, instructions="Use your tools.", tools=[forge], workspace=root / "ws2"
        ) as agent:
            print("next run, called natively:", await agent.run("Scale 10."))
        forge.rollback("forged_scale", 1)
        print("after rollback, 10 ->", await forge.call("forged_scale", {"value": 10}))
        print("verified:", forge.verify())


if __name__ == "__main__":
    asyncio.run(main())
