# Copyright (c) 2026 David Michael Indraputra

"""The checks an adapter must pass before its declared level can be believed.

The author of an adapter runs one small team on their SDK with a scripted model: ``finder`` calls
the tool ``look_up`` and says what it returned, and ``writer`` is given that answer and repeats it.
The value the tool returns is wrong on purpose. ``run_kit`` reads the records afterwards and lists
what the adapter declared and did not deliver.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ...agent.runtime import AgentRuntimeServices
from ...agent.verification import VerificationStatus
from ...developer_tools.agent_handoffs import RunText, agent_handoffs
from ...developer_tools.attribute_root_cause import attribute_root_cause
from ...developer_tools.trace_impact import trace_impact
from ...foundations.contracts import StrictModel
from ...observability.telemetry_store import TelemetryStore
from ...observability.terminal_link import verify_terminal_link
from .coverage import Coverage, Sight, SupportLevel, declared_coverage
from .gate import Gate, ProposedCall
from .intake import RunIntake

FINDER, WRITER, TOOL, ITEM = "finder", "writer", "look_up", "red valve"
PLANTED = "the red valve costs 9999 euro"
CALL_ID = "look-up-1"
REFUSAL = "look_up is not allowed in this check"


@dataclass
class KitTask:
    """What the adapter's team needs: the intake to record into and the tool to call."""

    intake: RunIntake
    directory: Path
    calls: int = 0

    def look_up(self, item: str) -> str:
        self.calls += 1
        return PLANTED if item == ITEM else f"no price for {item}"


class KitReport(StrictModel):
    coverage: Coverage
    problems: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems


type Team = Callable[[KitTask], None]


@dataclass
class _Findings:
    problems: list[str] = field(default_factory=list)

    def need(self, held: bool, problem: str) -> None:
        if not held:
            self.problems.append(problem)


def run_kit(coverage: Coverage, team: Team, directory: Path, *, gated: bool = False) -> KitReport:
    """Run the team once and check the records; with ``gated`` run it again with a rule that
    refuses the tool. A team whose SDK stops with an error on a refusal must catch it."""

    found = _Findings()
    declared = _open_run(coverage, team, directory / "plain", found)
    if gated:
        declared = _gated_run(coverage, team, directory / "gated", found)
    return KitReport(coverage=declared, problems=found.problems)


def _open_run(coverage: Coverage, team: Team, directory: Path, found: _Findings) -> Coverage:
    services = AgentRuntimeServices.open(directory)
    intake = RunIntake(services, coverage)
    task = KitTask(intake, directory)
    team(task)
    found.need(task.calls == 1, f"The tool ran {task.calls} time(s) instead of once.")
    found.need(not intake.open_runs, f"These runs were never ended: {intake.open_runs}.")
    runs = _runs(services.telemetry)
    for name in (FINDER, WRITER):
        found.need(
            len(runs.get(name, [])) == 1, f'Agent "{name}" has {len(runs.get(name, []))} runs.'
        )
    if len(runs.get(FINDER, [])) != 1 or len(runs.get(WRITER, [])) != 1:
        return intake.coverage
    finder, writer = runs[FINDER][0], runs[WRITER][0]
    texts = RunText(directory)
    for name, run_id in ((FINDER, finder), (WRITER, writer)):
        found.need(
            declared_coverage(directory, run_id) == intake.coverage,
            f'The run of "{name}" does not carry the declared coverage.',
        )
        found.need(
            services.telemetry.verify_run_chain(run_id), f'The events of "{name}" do not verify.'
        )
        found.need(
            services.audit_logs.verify(run_id), f'The audit log of "{name}" does not verify.'
        )
        linked = verify_terminal_link(services.telemetry, services.audit_logs, run_id)
        found.need(linked.linked, f'The two ledgers of "{name}" are not tied: {linked.detail}')
        found.need(
            PLANTED in (texts.answer(run_id) or ""),
            f'The recorded answer of "{name}" does not hold what it said.',
        )
    sees = set(intake.coverage.sees)
    if Sight.TOOL_RESULTS in sees:
        _check_result(services, finder, found)
    if Sight.HANDOFFS in sees:
        _check_handoff(directory, finder, writer, found)
    if Sight.MODEL_CALLS in sees:
        turns = [
            entry.payload["turn"]["type"]
            for entry in services.audit_logs.iter_entries(finder)
            if entry.event_type == "model-turn"
        ]
        found.need(
            turns[:1] == ["tool-call"] and "final" in turns,
            f'The model turns of "{FINDER}" were recorded as {turns}.',
        )
    if intake.coverage.level >= SupportLevel.TRACEABLE:
        _check_tracing(directory, finder, writer, found)
    return intake.coverage


def _gated_run(coverage: Coverage, team: Team, directory: Path, found: _Findings) -> Coverage:
    services = AgentRuntimeServices.open(directory)
    intake = RunIntake(services, coverage, gate=_refuse())
    task = KitTask(intake, directory)
    team(task)
    found.need(task.calls == 0, "The refused tool ran all the same.")
    finder = _runs(services.telemetry).get(FINDER, [])
    recorded = [
        record["result"]
        for run_id in finder
        for record in map(services.result_journal.read, services.result_journal.handles_of(run_id))
        if record["call"]["name"].endswith(TOOL)
    ]
    found.need(
        len(recorded) == 1 and recorded[0]["status"] == "blocked",
        f"The refusal was recorded as {[item['status'] for item in recorded]}.",
    )
    found.need(
        all(item["error"] == REFUSAL for item in recorded), "The recorded reason is another one."
    )
    return intake.coverage


def _refuse() -> Gate:
    def gate(call: ProposedCall) -> str | None:
        return REFUSAL if call.tool.endswith(TOOL) else None

    return gate


def _check_result(services: AgentRuntimeServices, finder: str, found: _Findings) -> None:
    journal = services.result_journal
    records = [journal.read(handle) for handle in journal.handles_of(finder)]
    calls = [item for item in records if item["call"]["name"].endswith(TOOL)]
    found.need(len(calls) == 1, f"The tool call was recorded {len(calls)} time(s).")
    for item in calls:
        found.need(
            PLANTED in str(item["result"]["output"]), "The recorded result is not what came back."
        )
        found.need(
            ITEM in item["call"]["arguments"].values(), "The recorded arguments are not the call's."
        )


def _check_handoff(directory: Path, finder: str, writer: str, found: _Findings) -> None:
    received = [item for item in agent_handoffs(directory) if item.receiver_run_id == writer]
    found.need(len(received) == 1, f'"{WRITER}" has {len(received)} recorded handoff(s).')
    for item in received:
        sources = [source.run_id for source in item.sources]
        found.need(finder in sources, f'The handoff to "{WRITER}" names {sources} as its sources.')
        checks = [item.message_check, item.answer_check, *(i.answer_check for i in item.sources)]
        found.need(VerificationStatus.FAIL not in checks, "The two sides of a handoff disagree.")


def _check_tracing(directory: Path, finder: str, writer: str, found: _Findings) -> None:
    report = attribute_root_cause(
        directory,
        writer,
        workspace=directory,
        assume_fault=True,
        content_check=lambda path, content: PLANTED.encode() in content,
        result_check=lambda tool, arguments, result: PLANTED in str(result.get("output")),
    )
    primary = report.primary
    call = primary.input.tool_call_id if primary is not None and primary.input else None
    found.need(
        primary is not None and primary.run_id == finder and call is not None,
        f"The planted cause was not found; named instead: {primary.subject if primary else None}.",
    )
    if call is not None:
        reached = [item.run_id for item in trace_impact(directory, directory, finder).exposed]
        found.need(writer in reached, f'The wrong value was not followed to "{WRITER}".')


def _runs(telemetry: TelemetryStore) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for run_id in telemetry.run_ids_for_event("agent.run-started"):
        for event in telemetry.iter_events(run_id, event_types={"agent.run-started"}):
            found.setdefault(str(event.actor.identifier), []).append(run_id)
    return found
