"""`/verify`: check a run's records against the checkpoints kept outside the project."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from nailong_agent_sdk.agent.evidence_profile import (
    local_assurance,
    render_triage,
    triage,
    verify_local_run,
)
from nailong_agent_sdk.agent.retention import TERMINAL_EVENT_TYPE
from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.observability.sinks import anchored_run_ids

from .console import Console

RECENT_RUNS = 20


@dataclass(frozen=True)
class KnownRun:
    run_id: str
    finished: bool

    @property
    def label(self) -> str:
        if self.finished:
            return f"run {self.run_id}"
        return f"run {self.run_id} (no end recorded: crashed, cut off or still running)"


def known_runs(services: Any) -> list[KnownRun]:
    """Every run that has events in a workspace, newest first, whether or not it ended."""

    activity = services.telemetry.run_activity(terminal_event_types={TERMINAL_EVENT_TYPE})
    return [KnownRun(item.run_id, item.terminal) for item in reversed(activity)]


def runs_without_events(services: Any) -> list[str]:
    """Runs named by a checkpoint or an audit transcript that have no telemetry left."""

    checkpointer = services.checkpointer
    anchored = anchored_run_ids(checkpointer.sink) if checkpointer is not None else None
    named = {*(anchored or []), *services.audit_logs.run_ids()}
    return [
        run_id for run_id in sorted(named) if services.telemetry.run_snapshot_sequence(run_id) == 0
    ]


def show_run(console: Console, services: Any, run: KnownRun) -> bool:
    try:
        report = verify_local_run(services, run.run_id)
    except (AgentSdkError, ValueError, OSError) as error:
        console.error(f"Run {run.run_id} could not be checked: {error}")
        return False
    failed = [item for item in report.findings if not item.ok]
    standings = Counter(str(item.standing) for item in triage(report).findings if item.ok)
    counted = ", ".join(f"{count} {name}" for name, count in sorted(standings.items()))
    if not failed:
        console.line(f"  {run.label}: {len(report.findings)} check(s) passed ({counted})")
        return True
    console.line(console.style(f"  {run.label}: {len(failed)} check(s) FAILED", "red"))
    for item in failed:
        console.line(f"    {item.check}: {item.detail}")
    for line in render_triage(triage(report)).splitlines():
        console.line(f"    {line}")
    return False


def show_missing_runs(console: Console, services: Any) -> bool:
    """Report each run whose events are gone; a signed prune is not a loss."""

    pruned = 0
    intact = True
    for run_id in runs_without_events(services):
        try:
            report = verify_local_run(services, run_id)
        except (AgentSdkError, ValueError, OSError) as error:
            console.error(f"Run {run_id} is named by a checkpoint or transcript, and: {error}")
            intact = False
            continue
        if report.ok:
            pruned += 1
            continue
        intact = False
        left = (
            "an audit transcript but its events are gone"
            if services.audit_logs.snapshot_sequence(run_id)
            else "a checkpoint but its record is gone"
        )
        console.line(console.style(f"  run {run_id}: has {left}", "red"))
        for item in report.findings:
            if not item.ok:
                console.line(f"    {item.check}: {item.detail}")
    if pruned:
        console.line(f"  {pruned} run(s) were removed by retention and left a tombstone each.")
    return intact


def show_assurance(console: Console, services: Any) -> None:
    assurance = local_assurance(services)
    if assurance is None:
        return
    console.line(f"  {assurance.describe()}")
    console.line("  This does not catch:")
    for item in assurance.cannot_catch:
        console.line(f"    - {item}")


def show_unchecked(console: Console, unchecked: list[KnownRun], how: str) -> None:
    """Say how many runs were left out and name the ones with no recorded end."""

    if not unchecked:
        return
    console.line(f"  {len(unchecked)} other run(s) were not checked; {how}.")
    for run in unchecked:
        if not run.finished:
            console.line(console.style(f"    {run.label}", "yellow"))


def verify_runs(console: Console, services: Any, arguments: list[str]) -> None:
    known = known_runs(services)
    if arguments[:1] == ["runs"]:
        found, older = known[:RECENT_RUNS], known[RECENT_RUNS:]
        passed = sum(show_run(console, services, run) for run in found)
        console.line(f"  {passed} of {len(found)} recent run(s) passed.")
        show_unchecked(console, older, "/verify RUN checks one by name")
        show_missing_runs(console, services)
    elif arguments:
        named = {run.run_id: run for run in known}
        show_run(console, services, named.get(arguments[0], KnownRun(arguments[0], True)))
    else:
        if known:
            show_run(console, services, known[0])
        else:
            console.line("  no run to check yet.")
        show_unchecked(console, known[1:], "/verify runs checks the recent ones")
        show_missing_runs(console, services)
    show_assurance(console, services)
