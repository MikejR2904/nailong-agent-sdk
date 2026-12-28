"""One scripted run that every safeguard touches, with each safeguard on a switch.

The run writes files, writes one of them a second time, and runs commands that write files
themselves. No model or network is called.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.agent.run_recording import RunRecording
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.observability.telemetry_models import DecisionSource, TelemetryAuthority
from nailong_agent_sdk.starter import Agent, Decision, EffectRecorder, ModelSetup, dev_tools, tool
from nailong_agent_sdk.tools.authorization_policy import (
    AuthorizationPolicy,
    DeciderClass,
    PolicyRule,
)
from nailong_agent_sdk.tools.policy import SideEffectClass

WRITES, COMMANDS = 10, 5
BEAT = 0.2
PERSON = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="person")
MODEL = DecisionSource(authority=TelemetryAuthority.MODEL_MEDIATED, identifier="model")
POLICY = AuthorizationPolicy(
    policy_id="writes",
    version="1",
    rules=[PolicyRule(id="writes", required=DeciderClass.H, when={"side_effect": "mutating"})],
    default_required=DeciderClass.D,
)


@dataclass(frozen=True)
class Safeguards:
    """What is switched on. ``anchor`` is the signed checkpoint kept outside the run."""

    anchor: bool = True
    model_turns: bool = True
    write_ahead: bool = True
    heartbeat: bool = True
    file_versions: bool = True
    command_effects: bool = True
    approval_rule: bool = True

    def without(self, name: str) -> Safeguards:
        return replace(self, **{name: False})


NAMES = tuple(item.name for item in fields(Safeguards))
ALL = Safeguards()
NONE = Safeguards(**dict.fromkeys(NAMES, False))
CONFIGURATIONS = {"all": ALL, **{f"no {name}": ALL.without(name) for name in NAMES}, "none": NONE}


@dataclass
class Finished:
    project: Path
    workspace: Path
    run_id: str
    seconds: float


def call(call_id: str, name: str, **arguments: Any) -> dict[str, Any]:
    return {"type": "tool-call", "call": {"id": call_id, "name": name, "arguments": arguments}}


def script() -> list[dict[str, Any]]:
    turns = [
        call(f"w{index}", "write_file", path=f"out/f{index}.txt", content=f"v{index}\n")
        for index in range(WRITES - 1)
    ]
    turns.append(call(f"w{WRITES - 1}", "write_file", path="out/f0.txt", content="again\n"))
    turns += [call(f"m{index}", "make", target=f"build/t{index}.o") for index in range(COMMANDS)]
    return [*turns, {"type": "final", "output": {"status": "complete", "answer": "done"}}]


def open_services(workspace: Path, guards: Safeguards) -> AgentRuntimeServices:
    if guards.anchor:
        return AgentRuntimeServices.open(workspace)
    return AgentRuntimeServices.open(workspace, checkpointer=None)


def perform(
    base: Path,
    guards: Safeguards,
    *,
    files: int = 0,
    approver: DecisionSource = PERSON,
    during_command: Callable[[str], None] = lambda target: None,
    model: Any = None,
    must_finish: bool = True,
) -> Finished:
    project, workspace = base / "project", base / "ws"
    project.mkdir(parents=True)
    for index in range(files):
        folder = project / "src" / f"d{index // 100}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"m{index}.v").write_text(f"module m{index}; endmodule\n", encoding="utf-8")

    def make(target: str) -> str:
        path = project / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("object\n", encoding="utf-8")
        during_command(target)
        return "built"

    versions, effects = workspace / "versions", workspace / "effects"
    agent = Agent(
        model=ModelSetup(model or ScriptedModel(script()), "scripted", "scripted-1"),
        instructions="Build it.",
        tools=[
            *dev_tools(
                project,
                allow_commands=False,
                record_writes=versions if guards.file_versions else None,
            ),
            tool(make, description="Build one target.", side_effect=SideEffectClass.PROCESS),
        ],
        approve=lambda request: Decision(True, approver),
        services=open_services(workspace, guards),
        max_steps=WRITES + COMMANDS + 2,
        authorization_policy=POLICY if guards.approval_rule else None,
        effects=EffectRecorder({"project": project}, versions if guards.file_versions else effects)
        if guards.command_effects
        else None,
        recording=RunRecording(
            record_model_turns=guards.model_turns,
            write_ahead_calls=guards.write_ahead,
            heartbeat_seconds=BEAT if guards.heartbeat else None,
        ),
    )
    started = time.perf_counter()
    with agent:
        answer = agent.run_sync("Build it.")
        seconds = time.perf_counter() - started
    if must_finish and not answer.ok:
        raise RuntimeError(f"The scripted run did not complete: {answer.reason}")
    run_id = answer.result.task_id if answer.result is not None else ""
    return Finished(project, workspace, run_id, seconds)


def die(*_arguments: Any) -> None:
    os._exit(9)
