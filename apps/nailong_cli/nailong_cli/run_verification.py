"""`/verify`: check a run's records against the checkpoints kept outside the project."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from nailong_agent_sdk.agent.evidence_profile import (
    Assurance,
    EvidenceProfile,
    EvidenceReport,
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
LEVELS = ("unknown", "local", "witnessed")


@dataclass
class Checker:
    """One run of /verify: what it checks against, and the assurance each checked run had."""

    console: Console
    services: Any
    evidence: EvidenceProfile | None = None
    outside: dict[str, list[str]] = field(default_factory=dict)
    assurances: list[Assurance] = field(default_factory=list)

    def report(self, run_id: str) -> EvidenceReport:
        return verify_local_run(self.services, run_id, self.evidence)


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


def runs_without_events(checker: Checker) -> list[str]:
    """Runs named by a checkpoint, an audit transcript, the recorder or the model gateway that
    have no telemetry left here."""

    services = checker.services
    checkpointer = services.checkpointer
    anchored = anchored_run_ids(checkpointer.sink) if checkpointer is not None else None
    named = {*(anchored or []), *services.audit_logs.run_ids(), *checker.outside}
    return [
        run_id for run_id in sorted(named) if services.telemetry.run_snapshot_sequence(run_id) == 0
    ]


def show_run(checker: Checker, run: KnownRun) -> bool:
    console = checker.console
    try:
        report = checker.report(run.run_id)
    except (AgentSdkError, ValueError, OSError) as error:
        console.error(f"Run {run.run_id} could not be checked: {error}")
        return False
    if report.assurance is not None:
        checker.assurances.append(report.assurance)
    failed = [item for item in report.findings if not item.ok]
    found = triage(report)
    standings = Counter(str(item.standing) for item in found.findings if item.ok)
    counted = ", ".join(f"{count} {name}" for name, count in sorted(standings.items()))
    if not failed:
        console.line(f"  {run.label}: {len(report.findings)} check(s) passed ({counted})")
        show_noted(checker, report)
        return True
    console.line(console.style(f"  {run.label}: {len(failed)} check(s) FAILED", "red"))
    for item in failed:
        console.line(f"    {item.check}: {item.detail}")
    for line in render_triage(found).splitlines():
        console.line(f"    {line}")
    return False


def show_noted(checker: Checker, report: EvidenceReport) -> None:
    """Say why the recorder or the gateway did not fully confirm a run that passed."""

    for item in report.findings:
        if item.check in {"recorder", "model-calls"} and item.standing is not None:
            checker.console.line(f"    {item.check}: {item.detail}")


def show_missing_runs(checker: Checker) -> bool:
    """Report each run whose events are gone; a signed prune is not a loss."""

    console, services = checker.console, checker.services
    pruned = 0
    intact = True
    for run_id in runs_without_events(checker):
        try:
            report = checker.report(run_id)
        except (AgentSdkError, ValueError, OSError) as error:
            console.error(f"Run {run_id} is named by a checkpoint or transcript, and: {error}")
            intact = False
            continue
        if report.ok:
            pruned += 1
            if run_id in checker.outside:
                console.line(f"  run {run_id}:")
                show_noted(checker, report)
            continue
        intact = False
        if services.audit_logs.snapshot_sequence(run_id):
            left = "an audit transcript but its events are gone"
        elif run_id in checker.outside:
            holders = " and the ".join(checker.outside[run_id])
            left = f"no record here, but the {holders} still has it"
        else:
            left = "a checkpoint but its record is gone"
        console.line(console.style(f"  run {run_id}: has {left}", "red"))
        for item in report.findings:
            if not item.ok:
                console.line(f"    {item.check}: {item.detail}")
    if pruned:
        console.line(f"  {pruned} run(s) were removed by retention and left a tombstone.")
    return intact


def show_unlabelled(checker: Checker) -> None:
    if checker.evidence is None:
        return
    try:
        count = checker.evidence.unlabelled_model_calls(checker.services.run_root)
    except AgentSdkError as error:
        checker.console.error(f"The model gateway's unlabelled calls could not be read: {error}")
        return
    if count:
        text = f"  {count} model call(s) reached the gateway without naming a run"
        checker.console.line(checker.console.style(text, "red"))


def show_assurance(checker: Checker) -> None:
    """The weakest assurance among the runs just checked, or the local one when none was."""

    console = checker.console
    found = min(
        checker.assurances,
        key=lambda item: LEVELS.index(item.level),
        default=local_assurance(checker.services),
    )
    if found is None:
        return
    console.line(f"  assurance: {found.level} - checkpoints {found.store}; it cannot catch:")
    for item in found.cannot_catch:
        console.line(f"    - {item}")


def show_unchecked(console: Console, unchecked: list[KnownRun], how: str) -> None:
    """Say how many runs were left out and name the ones with no recorded end."""

    if not unchecked:
        return
    console.line(f"  {len(unchecked)} other run(s) were not checked; {how}.")
    for run in unchecked:
        if not run.finished:
            console.line(console.style(f"    {run.label}", "yellow"))


def verify_runs(
    console: Console,
    services: Any,
    arguments: list[str],
    evidence: EvidenceProfile | None = None,
) -> None:
    checker = Checker(console, services, evidence)
    if evidence is not None:
        try:
            checker.outside = evidence.runs_held_outside(services.run_root)
        except AgentSdkError as error:
            console.error(f"The runs held outside this machine could not be listed: {error}")
    known = known_runs(services)
    if arguments[:1] == ["runs"]:
        found, older = known[:RECENT_RUNS], known[RECENT_RUNS:]
        passed = sum(show_run(checker, run) for run in found)
        console.line(f"  {passed} of {len(found)} recent run(s) passed.")
        show_unchecked(console, older, "/verify RUN checks one by name")
        show_missing_runs(checker)
        show_unlabelled(checker)
    elif arguments:
        named = {run.run_id: run for run in known}
        show_run(checker, named.get(arguments[0], KnownRun(arguments[0], True)))
    else:
        if known:
            show_run(checker, known[0])
        else:
            console.line("  no run to check yet.")
        show_unchecked(console, known[1:], "/verify runs checks the recent ones")
        show_missing_runs(checker)
        show_unlabelled(checker)
    show_assurance(checker)
