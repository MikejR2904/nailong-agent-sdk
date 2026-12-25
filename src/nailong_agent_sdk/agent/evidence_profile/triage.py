# Copyright (c) 2026 David Michael Indraputra

"""Turn the flat list of evidence findings into the incidents a person has to act on.

A report lists what each check found. That is the wrong shape to act on, for three reasons the
checks themselves show. One fault is reported several times: editing one event fails the chain, the
signed checkpoint and the Merkle tree head, three findings for one edit, and removing the newest
events fails the checkpoint and the tree head with no chain finding at all. A pass can mean very
different things: "verified", "nothing there to check", "not configured so not checked", or "passed
only because the profile does not require it". And a pass that read a ledger whose integrity has
failed is not worth what it says.

Triage does four things and nothing else. It groups the findings that report one fault into one
incident, with the finding that names it most exactly as its root and the others as the independent
anchors that agree. It gives each finding a standing: verified, not applicable, unconfigured,
tolerated, unsupported (it passed, but it read a ledger an incident has put in doubt) or failed. It
orders the incidents by what rests on them. And it says, for each, what to look at first. It reads
only the report; it runs no check, scores nothing and repairs nothing, and a run is ok exactly when
its report is.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from enum import StrEnum

from pydantic import Field

from ...foundations.contracts import StrictModel
from .checks import EvidenceFinding, EvidenceReport

STORES = ("telemetry", "audit")


class Standing(StrEnum):
    """How far a finding can be relied on."""

    VERIFIED = "verified"
    NOT_APPLICABLE = "not-applicable"
    UNCONFIGURED = "unconfigured"
    TOLERATED = "tolerated"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"


class Concern(StrEnum):
    """What a failed check puts in doubt."""

    INTEGRITY = "integrity"
    AUTHORITY = "authority"
    EXECUTION = "execution"
    COMPLETENESS = "completeness"
    VERIFIERS = "verifiers"


class TriagedFinding(StrictModel):
    """A finding with its standing and the incident it belongs to, if any."""

    check: str
    ok: bool
    standing: Standing
    detail: str
    incident: str | None = None


class Incident(StrictModel):
    """One fault, with every finding that reports it and every pass that rests on what it broke."""

    id: str
    concern: Concern
    store: str | None = None
    root: str
    summary: str
    findings: list[str]
    anchors: list[str] = Field(default_factory=list)
    undermines: list[str] = Field(default_factory=list)
    next_step: str


class Triage(StrictModel):
    """The report as incidents in the order to act on them."""

    run_id: str
    ok: bool
    incidents: list[Incident] = Field(default_factory=list)
    findings: list[TriagedFinding] = Field(default_factory=list)
    summary: str


_CONCERN = {
    "approval-signatures": Concern.AUTHORITY,
    "approver-signatures": Concern.AUTHORITY,
    "approval-plans": Concern.AUTHORITY,
    "delegation-chain": Concern.AUTHORITY,
    "tool-result-journal": Concern.EXECUTION,
    "artifact-history": Concern.EXECUTION,
    "artifact-anchor": Concern.EXECUTION,
    "deliverables": Concern.EXECUTION,
    "model-record": Concern.EXECUTION,
    "write-ahead-calls": Concern.EXECUTION,
    "sandbox-profile": Concern.EXECUTION,
    "metrics": Concern.EXECUTION,
    "model-calls": Concern.COMPLETENESS,
    "heartbeat": Concern.COMPLETENESS,
    "recording-complete": Concern.COMPLETENESS,
    "retention-minimum": Concern.COMPLETENESS,
    "time-order": Concern.COMPLETENESS,
    "timestamps": Concern.COMPLETENESS,
    "receipt-times": Concern.COMPLETENESS,
    "verifier-calibration": Concern.VERIFIERS,
    "terminal-link": Concern.INTEGRITY,
    "signed-tombstones": Concern.INTEGRITY,
    "witness-cosignatures": Concern.INTEGRITY,
}
_READS = {
    "approval-signatures": ("telemetry",),
    "approver-signatures": ("telemetry",),
    "approval-plans": ("telemetry",),
    "delegation-chain": ("telemetry",),
    "model-record": ("telemetry",),
    "model-calls": ("telemetry",),
    "write-ahead-calls": ("telemetry",),
    "heartbeat": ("telemetry",),
    "recording-complete": ("telemetry",),
    "sandbox-profile": ("telemetry",),
    "metrics": ("telemetry",),
    "time-order": ("telemetry", "audit"),
    "terminal-link": ("telemetry", "audit"),
    "tool-result-journal": ("audit",),
}
_ANCHOR = {
    "chain": "hash chain",
    "run-heads": "signed checkpoint",
    "tree-heads": "Merkle tree head",
    "witness-cosignatures": "witness cosignatures",
    "recorder": "independent recorder",
    "recorder-attestation": "independent recorder",
}
_NEXT = {
    "integrity": "Compare the ledgers with the recorder's copy or the last signed checkpoint; "
    "until they agree the records they cover are unconfirmed.",
    "authority": "Check the approval or delegation record against the keys registered for it; "
    "a call that ran without a valid one should be treated as unauthorised.",
    "execution": "Compare the journal, artifact or model record with what the ledger committed "
    "to; the first mismatch names the call to examine.",
    "completeness": "Establish what was recorded or removed in the gap; a gap in the record is "
    "not evidence that nothing happened in it.",
    "verifiers": "Re-run or re-calibrate the verifier named in the finding before relying on "
    "its verdicts.",
}
_SEQUENCE = re.compile(r"sequence (\d+)")


def triage(report: EvidenceReport) -> Triage:
    """Group a report's findings into incidents, give each finding its standing and order them."""

    by_check = {item.check: item for item in report.findings}
    groups = _store_incidents(by_check)
    claimed = {name for incident in groups.values() for name in incident.findings}
    singles = [
        _single(item) for item in report.findings if not item.ok and item.check not in claimed
    ]
    doubted: set[str] = {incident.store for incident in groups.values() if incident.store}
    standings = {item.check: _standing(item, doubted) for item in report.findings}
    for check, standing in standings.items():
        if standing is Standing.UNSUPPORTED:
            for store in _READS.get(check, ()):
                if store in groups:
                    groups[store].undermines.append(check)
    ordered = sorted([*groups.values(), *singles], key=_priority)
    for number, incident in enumerate(ordered, start=1):
        incident.id = f"i{number}"
    findings = [
        TriagedFinding(
            check=item.check,
            ok=item.ok,
            standing=standings[item.check],
            detail=item.detail,
            incident=_id_of(item.check, standings[item.check], ordered),
        )
        for item in report.findings
    ]
    return Triage(
        run_id=report.run_id,
        ok=report.ok,
        incidents=ordered,
        findings=findings,
        summary=_summary(ordered, findings, report.ok),
    )


def render(result: Triage) -> str:
    """The triage as plain text, incidents first."""

    lines = [result.summary]
    for incident in result.incidents:
        lines.append(f"\n{incident.id} [{incident.concern.value}] {incident.summary}")
        if len(incident.anchors) > 1:
            lines.append(f"  agreed by: {', '.join(incident.anchors)}")
        lines.append(f"  findings: {', '.join(incident.findings)}")
        if incident.undermines:
            lines.append(f"  passes that cannot be relied on: {', '.join(incident.undermines)}")
        lines.append(f"  next: {incident.next_step}")
    return "\n".join(lines)


def _store_incidents(by_check: dict[str, EvidenceFinding]) -> dict[str, Incident]:
    found: dict[str, Incident] = {}
    shared = [
        name
        for name in ("run-heads", "recorder", "recorder-attestation")
        if _failed(by_check, name)
    ]
    for store in STORES:
        members = [
            name
            for name in (
                f"{store}-chain",
                f"tree-heads:{store}",
                f"witness-cosignatures-{store}",
            )
            if _failed(by_check, name)
        ]
        if not members:
            continue
        members += [name for name in shared if name not in members]
        if _failed(by_check, "terminal-link"):
            members.append("terminal-link")
        found[store] = _integrity(store, members, by_check)
    if shared and not found:
        found["ledgers"] = _integrity("ledgers", list(shared), by_check)
    return found


def _integrity(store: str, members: list[str], by_check: dict[str, EvidenceFinding]) -> Incident:
    root = members[0]
    anchors = list(dict.fromkeys(_anchor(name) for name in members if name != "terminal-link"))
    return Incident(
        id="",
        concern=Concern.INTEGRITY,
        store=None if store == "ledgers" else store,
        root=root,
        summary=_first_sentence(by_check[root].detail, f"The {store} record is in doubt."),
        findings=members,
        anchors=anchors,
        next_step=_integrity_step(by_check[root].detail, store),
    )


def _integrity_step(detail: str, store: str) -> str:
    where = _SEQUENCE.search(detail)
    start = f" from sequence {where.group(1)}" if where else ""
    kind = detail.split(":", 1)[0].strip()
    if kind in {
        "content-hash-mismatch",
        "previous-hash-mismatch",
        "unreadable-entry",
        "wrong-run",
    }:
        return (
            f"Compare the {store} record{start} with the recorder's copy or the last signed "
            "checkpoint; treat every record from there on as untrusted until they agree."
        )
    if kind == "truncated":
        return (
            f"The {store} ledger is shorter than a record that was signed of it; recover the "
            "missing newest records from the recorder or a backup, and append nothing meanwhile."
        )
    if kind == "forked":
        return (
            f"The published {store} heads are not one history: two heads disagree, or a proof "
            "that a head extends an earlier one fails. Treat the log as having shown different "
            "histories and compare each head with an independent copy."
        )
    if kind == "diverged":
        return (
            f"The {store} ledger no longer hashes to what was signed; treat the run as rewritten "
            "and compare it with the recorder's copy."
        )
    return (
        f"Check the keys and anchors the {store} evidence is verified with, then re-verify; "
        "until then its records are unconfirmed."
    )


def _single(item: EvidenceFinding) -> Incident:
    concern = _CONCERN.get(item.check, Concern.COMPLETENESS)
    return Incident(
        id="",
        concern=concern,
        root=item.check,
        summary=_first_sentence(item.detail, f"{item.check} failed."),
        findings=[item.check],
        anchors=[],
        next_step=_NEXT.get(
            concern.value,
            "Read the finding; nothing else in this report depends on it or explains it.",
        ),
    )


def _standing(item: EvidenceFinding, doubted: set[str]) -> Standing:
    if not item.ok:
        return Standing.FAILED
    if item.standing is not None:
        return Standing(item.standing)
    if any(store in doubted for store in _READS.get(item.check, ())):
        return Standing.UNSUPPORTED
    return Standing.VERIFIED


def _failed(by_check: dict[str, EvidenceFinding], name: str) -> bool:
    found = by_check.get(name)
    return found is not None and not found.ok


def _anchor(name: str) -> str:
    base = name.split(":", 1)[0]
    if base.endswith("-chain"):
        return _ANCHOR["chain"]
    for key, label in _ANCHOR.items():
        if base.startswith(key):
            return label
    return base


def _first_sentence(detail: str, fallback: str) -> str:
    text = detail.split(": ", 1)[-1] if ": " in detail[:40] else detail
    sentence = re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]
    return sentence or fallback


def _priority(incident: Incident) -> tuple[int, int, int]:
    rank = list(Concern).index(incident.concern)
    return (rank, -len(incident.anchors), -len(incident.undermines))


def _id_of(check: str, standing: Standing, incidents: Sequence[Incident]) -> str | None:
    for incident in incidents:
        if check in incident.findings:
            return incident.id
        if standing is Standing.UNSUPPORTED and check in incident.undermines:
            return incident.id
    return None


def _summary(incidents: Sequence[Incident], findings: Sequence[TriagedFinding], ok: bool) -> str:
    counts: dict[str, int] = {}
    for row in findings:
        counts[row.standing.value] = counts.get(row.standing.value, 0) + 1
    standings = ", ".join(f"{count} {name}" for name, count in sorted(counts.items()))
    if not incidents:
        extra = "" if ok else " (a failed finding that no rule groups)"
        return f"No incident{extra}. Findings: {standings}."
    kinds = ", ".join(sorted({i.concern.value for i in incidents}))
    return f"{len(incidents)} incident(s) ({kinds}). Findings: {standings}."
