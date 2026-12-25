"""`/verify`: check a run's records against the checkpoints kept outside the project."""

from __future__ import annotations

from collections import Counter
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


def recent_run_ids(services: Any, limit: int = RECENT_RUNS) -> list[str]:
    """The newest agent runs of a workspace, newest first."""

    activity = services.telemetry.run_activity(terminal_event_types={TERMINAL_EVENT_TYPE})
    finished = [item.run_id for item in activity if item.terminal]
    return finished[::-1][:limit]


def anchored_without_record(services: Any) -> list[str]:
    """Runs that have a checkpoint but no telemetry left, which a prune or a deletion leaves."""

    checkpointer = services.checkpointer
    anchored = anchored_run_ids(checkpointer.sink) if checkpointer is not None else None
    return [
        run_id for run_id in anchored or [] if services.telemetry.run_snapshot_sequence(run_id) == 0
    ]


def show_run(console: Console, services: Any, run_id: str) -> bool:
    try:
        report = verify_local_run(services, run_id)
    except (AgentSdkError, ValueError, OSError) as error:
        console.error(f"Run {run_id} could not be checked: {error}")
        return False
    failed = [item for item in report.findings if not item.ok]
    standings = Counter(str(item.standing) for item in triage(report).findings if item.ok)
    counted = ", ".join(f"{count} {name}" for name, count in sorted(standings.items()))
    if not failed:
        console.line(f"  run {run_id}: {len(report.findings)} check(s) passed ({counted})")
        return True
    console.line(console.style(f"  run {run_id}: {len(failed)} check(s) FAILED", "red"))
    for item in failed:
        console.line(f"    {item.check}: {item.detail}")
    for line in render_triage(triage(report)).splitlines():
        console.line(f"    {line}")
    return False


def show_missing_runs(console: Console, services: Any) -> bool:
    """Report each run that has a checkpoint but no record; a signed prune is not a loss."""

    pruned = 0
    intact = True
    for run_id in anchored_without_record(services):
        try:
            report = verify_local_run(services, run_id)
        except (AgentSdkError, ValueError, OSError) as error:
            console.error(f"Run {run_id} has a checkpoint but no record, and: {error}")
            intact = False
            continue
        if report.ok:
            pruned += 1
            continue
        intact = False
        console.line(
            console.style(f"  run {run_id}: has a checkpoint but its record is gone", "red")
        )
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


def verify_runs(console: Console, services: Any, arguments: list[str]) -> None:
    if arguments[:1] == ["runs"]:
        found = recent_run_ids(services)
        passed = sum(show_run(console, services, run_id) for run_id in found)
        console.line(f"  {passed} of {len(found)} recent run(s) passed.")
        show_missing_runs(console, services)
    elif arguments:
        show_run(console, services, arguments[0])
    else:
        found = recent_run_ids(services, 1)
        if found:
            show_run(console, services, found[0])
        else:
            console.line("  no finished run to check yet.")
        show_missing_runs(console, services)
    show_assurance(console, services)
