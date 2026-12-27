# Copyright (c) 2026 David Michael Indraputra

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.integrations.adaptation import Coverage, FileRule, RunIntake

from ..scenarios import Call, Scenario, Step, facts, next_move, told

LEAD = "lead"


def call_ids(scenario: Scenario) -> dict[str, list[str]]:
    return {
        step.name: [f"{step.name}-c{number}" for number in range(len(step.calls))]
        for step in scenario.steps
    }


def lead_message(step: Step, scenario: Scenario, answers: list[str]) -> str:
    """What the lead tells an agent: its job and the answers it needs, as the lead received them."""

    names = [item.name for item in scenario.steps]
    needed = [answers[names.index(name)] for name in step.needs]
    return "\n".join([f"Do the part of {step.name}.", *needed])


def lead_move(scenario: Scenario, answers: list[str]) -> tuple[Step, str] | str:
    if len(answers) < len(scenario.steps):
        step = scenario.steps[len(answers)]
        return step, lead_message(step, scenario, answers)
    return f"Final: {told(facts(answers[-1]))}."


@dataclass
class Adapted:
    services: AgentRuntimeServices
    intake: RunIntake


def adapted(root: Path, workspace: Path, coverage: Coverage, rule: FileRule | None) -> Adapted:
    services = AgentRuntimeServices.open(root)
    return Adapted(services, RunIntake(services, coverage, workspace=workspace, file_rule=rule))


def runs_by_agent(root: Path) -> dict[str, str]:
    from nailong_agent_sdk.observability.telemetry_store import TelemetryStore

    telemetry = TelemetryStore(root, read_only=True)
    try:
        found = {}
        for run_id in telemetry.run_ids_for_event("agent.run-started"):
            event = next(iter(telemetry.iter_events(run_id, event_types={"agent.run-started"})))
            found[str(event.actor.identifier)] = run_id
        return found
    finally:
        telemetry.close()


Move = Callable[[str, list[str]], tuple[Call, str] | str]


def mover(step: Step) -> Move:
    return lambda received, outputs: next_move(step, received, outputs)
