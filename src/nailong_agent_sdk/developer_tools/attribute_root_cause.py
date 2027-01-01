# Copyright (c) 2026 David Michael Indraputra

"""Rank where a failed run began, from what stopped it back to the earliest checked origin."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import cast

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.suffix_search import SuffixStrategy
from ..memory.context_projection import FileToolResultJournal
from ..tools.artifacts import ArtifactStore, ArtifactVersion
from .agent_handoffs import RunText
from .attribute_defect import DefectWriter, _writer, attribute_defect, content_check
from .attribute_failure import FailureAttribution, RootAttribution, attribute_failure
from .attribute_lineage import (
    ContentCheck,
    InputRef,
    LineageAttribution,
    LineageOrigin,
    OriginKind,
    ResultCheck,
    attribute_lineage,
    call_decision,
)
from .attribute_result import DefectiveResult, attribute_result_defect
from .decision_links import DecisionRef, attach_reasoning
from .decision_origin import DecisionOrigin, decision_origin
from .decision_records import (
    VERIFICATION_EVENT,
    ApprovalRecord,
    DelegationRecord,
    VerificationRecord,
    approval_records,
    delegation_records,
    verification_records,
)
from .files_behind_result import FileBehindResult, FilesBehindResult, used_files
from .lineage_records import failing_memory, text_fails
from .reasoning_layout import ReasoningLayout, reasoning_layout
from .reasoning_trace import ReasoningLookup
from .recorded_coverage import coverage_notes
from .requirement_trace import RequirementProblemKind, RequirementReport
from .state_repair import (
    MAX_ALTERNATIVES_PER_PATH,
    RepairStatus,
    StateGate,
    StateRepair,
    StateRepairReport,
    assess_state_repairs,
)

ROOT_CAUSE_SCHEMA_VERSION = "agent-sdk-root-cause-v1"
DEFAULT_MAX_RUNS = 5
MAX_CANDIDATES = 50
UNSCOPED_NOTE = (
    "the approval that authorized this call was not bound to its exact arguments, so it also "
    "covered other calls of the same capability"
)

REPEATED_NOTE = (
    "the arguments of this call already fail the check, so the result may only repeat what the "
    "agent wrote in the call"
)

MEMORY_NOTE = "the result gave back something from memory that already fails the check"

type DefectCheck = Callable[[bytes, ArtifactVersion], bool]
_NO_VERSION = cast(ArtifactVersion, None)


class CauseKind(StrEnum):
    RECORD_INCONSISTENCY = "record-inconsistency"
    UPSTREAM_ORIGIN = "upstream-origin"
    DEFECTIVE_WRITE = "defective-write"
    DEFECTIVE_RESULT = "defective-result"
    NODE_FAILURE = "node-failure"
    FIRST_ERROR = "first-error"
    RUN_TERMINAL = "run-terminal"
    VERIFICATION_REJECTED = "verification-rejected"
    REFERENCE_DEVIATION = "reference-deviation"
    ACTION_REFUSED = "action-refused"
    REQUIREMENT_VIOLATION = "requirement-violation"
    REFERENCE_DRIFT = "reference-drift"


class FaultClass(StrEnum):
    """What kind of thing went wrong, where the records settle it."""

    TOOL_RESULT = "tool-result"
    AGENT_DECISION = "agent-decision"
    REFERENCE = "reference"
    MEMORY = "memory"
    UNCLASSIFIED = "unclassified"


class CauseBasis(StrEnum):
    RECORDED = "recorded"
    CHECKED_EXACT = "checked-exact"
    CHECKED_ASSUMED = "checked-assumed"
    UNCHECKED = "unchecked"
    TRACED = "traced"
    AMBIGUOUS = "ambiguous"


_DEPTH: dict[CauseKind, float] = {
    CauseKind.RECORD_INCONSISTENCY: -1,
    CauseKind.UPSTREAM_ORIGIN: 0,
    CauseKind.REFERENCE_DEVIATION: 0.5,
    CauseKind.REFERENCE_DRIFT: 0.5,
    CauseKind.DEFECTIVE_WRITE: 1,
    CauseKind.REQUIREMENT_VIOLATION: 1,
    CauseKind.DEFECTIVE_RESULT: 2,
    CauseKind.NODE_FAILURE: 3,
    CauseKind.VERIFICATION_REJECTED: 3,
    CauseKind.ACTION_REFUSED: 3,
    CauseKind.FIRST_ERROR: 4,
    CauseKind.RUN_TERMINAL: 5,
}
_PRIMARY_BASES = frozenset({CauseBasis.RECORDED, CauseBasis.CHECKED_EXACT, CauseBasis.TRACED})
_DEVIATIONS = frozenset({"changed", "missing", "outside-root"})
_CONSEQUENTIAL = frozenset({"destructive", "process"})
_REQUIREMENT_VIOLATIONS = frozenset(
    {
        RequirementProblemKind.PREDICATE_FAILED,
        RequirementProblemKind.NO_SUPPORT,
        RequirementProblemKind.UNDECLARED_ATOM,
        RequirementProblemKind.NO_DECLARATION,
        RequirementProblemKind.UNKNOWN_TARGET,
    }
)


class AuthorizationRef(StrictModel):
    """The approval decision that governed a tool call, and who made it."""

    outcome: str
    approval_id: str | None = None
    decided_by: str | None = None
    decision_authority: str | None = None
    arguments_bound: bool = False
    single_use: bool = False
    binding: str | None = None
    side_effect: str | None = None
    rule_id: str | None = None
    required_class: str | None = None
    required_rule: str | None = None
    unscoped: bool = False


class DelegationRef(StrictModel):
    """The delegation behind a worker: who delegated, and what was granted beyond the delegator."""

    orchestration_id: str
    delegator_role: str
    profile_id: str
    expanded_capability_ids: list[str] = Field(default_factory=list)
    expanded_paths: list[str] = Field(default_factory=list)
    authorized_by: str | None = None


class RootCauseCandidate(StrictModel):
    """One place a failure may have begun, how it was established and what ties it to the stop."""

    rank: int = Field(ge=1)
    kind: CauseKind
    basis: CauseBasis
    subject: str
    run_id: str | None = None
    summary: str
    responsibility: float | None = None
    decision: DecisionRef | None = None
    decision_origin: DecisionOrigin | None = None
    reasoning_layout: ReasoningLayout | None = None
    writer: DefectWriter | None = None
    input: InputRef | None = None
    evidence: list[str] = Field(default_factory=list)
    position: int | None = Field(default=None, ge=1)
    fault_class: FaultClass = FaultClass.UNCLASSIFIED
    authorization: AuthorizationRef | None = None
    delegation: DelegationRef | None = None
    counterfactual: RepairStatus | None = None
    sufficient_alternatives: list[int] = Field(default_factory=list)
    repair_sets: list[list[str]] = Field(default_factory=list)


class RootCauseAnalysis(StrictModel):
    schema_version: str = ROOT_CAUSE_SCHEMA_VERSION
    run_id: str
    verdict: str
    ok: bool
    evidence_intact: bool | None = None
    primary: RootCauseCandidate | None = None
    primary_reason: str
    co_origins: list[RootCauseCandidate] = Field(default_factory=list)
    earliest: RootCauseCandidate | None = None
    causal_confirmed: bool = False
    repair_report: StateRepairReport | None = None
    candidates: list[RootCauseCandidate] = Field(default_factory=list)
    candidates_omitted: int = Field(default=0, ge=0)
    not_examined: list[str] = Field(default_factory=list)
    summary: str


def attribute_root_cause(
    run_root: Path,
    run_id: str,
    *,
    workspace: Path | None = None,
    artifact_checks: Mapping[str, DefectCheck] | None = None,
    content_check: ContentCheck | None = None,
    result_check: ResultCheck | None = None,
    strategy: SuffixStrategy | str = SuffixStrategy.CONFIRMED,
    max_runs: int = DEFAULT_MAX_RUNS,
    assume_fault: bool = False,
    verify_records: bool = False,
    related_runs: Sequence[str] = (),
    trace_unchecked: bool = False,
    include_verdicts: bool = False,
    include_approvals: bool = False,
    requirement_report: RequirementReport | None = None,
    orchestration_ids: Sequence[str] = (),
    state_gate: StateGate | None = None,
    with_reasoning: bool = True,
) -> RootCauseAnalysis:
    if max_runs < 1:
        raise ValueError(f"max_runs must be at least 1, got {max_runs}.")
    if state_gate is not None and (workspace is None or not artifact_checks):
        raise ValueError(
            "state_gate tests restoring the artifacts the artifact checks found defective: "
            "pass workspace and artifact_checks with it."
        )
    if (artifact_checks or content_check is not None) and workspace is None:
        raise ValueError(
            "artifact_checks and content_check search the artifact write history, which lives "
            "in a workspace: pass workspace=<the directory that holds .agent-artifacts>."
        )
    failure = attribute_failure(run_root, run_id, with_reasoning=with_reasoning)
    not_examined: list[str] = []
    if failure.ok and not assume_fault:
        return RootCauseAnalysis(
            run_id=run_id,
            verdict=failure.verdict,
            ok=True,
            evidence_intact=failure.evidence_intact,
            primary_reason="The run completed and its ledgers are intact, so there is no fault.",
            summary=failure.summary,
        )
    candidates = _stop_candidates(failure, max_runs)
    investigated = _investigated_runs(failure, run_id, max_runs)
    if result_check is None:
        not_examined.append("No result check was given, so no tool result was scanned.")
    if workspace is None or not (artifact_checks or content_check is not None):
        not_examined.append(
            "No workspace with an artifact check or content check was given, so no write history "
            "was searched and no data was traced upstream."
        )
    traced_runs = list(dict.fromkeys([*investigated, *related_runs]))
    if content_check is not None and workspace is not None:
        for investigated_run in investigated:
            found, hops = _lineage_candidates(
                run_root, workspace, investigated_run, content_check, result_check, not_examined
            )
            candidates.extend(found)
            traced_runs.extend(item for item in hops if item not in traced_runs)
    if trace_unchecked and content_check is None:
        if workspace is None:
            not_examined.append(
                "trace_unchecked follows the artifacts a run read to the runs that wrote them, "
                "which lives in a workspace; none was given, so no writer was listed."
            )
        else:
            for investigated_run in investigated:
                candidates.extend(
                    _unchecked_candidates(run_root, workspace, investigated_run, not_examined)
                )
    compared: set[tuple[str, str]] = set()
    repairs: list[StateRepair] = []
    if verify_records:
        if workspace is None:
            not_examined.append(
                "verify_records compares the journal with the artifact store, which lives in a "
                "workspace; none was given, so no record was compared."
            )
        else:
            for traced_run in traced_runs:
                found, examined = _record_candidates(run_root, workspace, traced_run)
                candidates.extend(found)
                compared |= examined
    if include_verdicts:
        verdicts = {run: verification_records(run_root, run) for run in traced_runs}
        for traced_run, verdict_records in verdicts.items():
            candidates.extend(_verdict_candidates(traced_run, verdict_records))
        candidates.extend(_drift_candidates(verdicts))
    if requirement_report is not None:
        candidates.extend(_requirement_candidates(requirement_report))
    approvals = {run: approval_records(run_root, run) for run in traced_runs if include_approvals}
    if include_approvals and not any(approvals.values()):
        not_examined.append(
            "No approval event was recorded for the runs examined, so no candidate was tied to "
            "an approval decision."
        )
    for refused_run, records in approvals.items():
        candidates.extend(_refusal_candidates(refused_run, records))
    if result_check is not None:
        for traced_run in traced_runs:
            candidates.extend(
                _result_candidates(run_root, workspace, traced_run, result_check, not_examined)
            )
    if workspace is not None and artifact_checks:
        for path, check in artifact_checks.items():
            candidates.extend(
                _write_candidates(workspace, path, check, strategy, not_examined, repairs)
            )
    if not candidates and content_check is not None and result_check is not None:
        candidates.extend(_own_answer(run_root, run_id, result_check, not_examined))
    not_examined.extend(coverage_notes(run_root, traced_runs))
    not_examined.append(
        "Why the model chose an action is not examined: the reasoning attached to a decision "
        "is what the provider reported when the turn was recorded, it does not enter the ranking, "
        "and no model was run again with a different decision."
    )
    if failure.evidence_intact is False:
        not_examined.append(
            "The ledgers fail their own integrity check, so every candidate rests on records "
            "that may have been altered."
        )
    delegations = _delegations(run_root, orchestration_ids, not_examined)
    candidates = _classified(_delegated(_authorized(candidates, approvals), delegations), compared)
    ordered = _ranked(_positioned(run_root, candidates))
    repair_report = None
    if state_gate is not None and workspace is not None:
        repair_report = _assess(run_root, workspace, run_id, state_gate, repairs, not_examined)
        ordered = _with_counterfactuals(ordered, repair_report)
    primary, reason = _primary(ordered, failure.evidence_intact)
    co_origins = _co_origins(ordered) if primary is None else []
    earliest = _earliest(ordered)
    if primary is not None and earliest is not None and _origin(earliest) != _origin(primary):
        reason += (
            f" The earliest write among the supported candidates is {earliest.subject} (write "
            f"{earliest.writer.write_sequence if earliest.writer else '?'}), which the ranking "
            f"puts below because a {earliest.kind.value} ranks after a {primary.kind.value}."
        )
    lookup = ReasoningLookup(run_root) if with_reasoning else None
    total = len(ordered)
    links: dict[tuple[str, str], DecisionRef] = {}
    ordered = [_cited(lookup, _linked(run_root, item, links)) for item in ordered[:MAX_CANDIDATES]]
    primary = _cited(lookup, _linked(run_root, primary, links)) if primary is not None else None
    co_origins = [_cited(lookup, _linked(run_root, item, links)) for item in co_origins]
    earliest = _cited(lookup, _linked(run_root, earliest, links)) if earliest is not None else None
    if with_reasoning:
        primary = _with_origin(run_root, primary) if primary is not None else None
        co_origins = [_with_origin(run_root, item) for item in co_origins]
    return RootCauseAnalysis(
        run_id=run_id,
        verdict=failure.verdict,
        ok=False,
        evidence_intact=failure.evidence_intact,
        primary=primary,
        primary_reason=reason,
        co_origins=co_origins,
        earliest=earliest,
        causal_confirmed=primary is not None and primary.counterfactual is RepairStatus.SUFFICIENT,
        repair_report=repair_report,
        candidates=ordered,
        candidates_omitted=total - len(ordered),
        not_examined=not_examined,
        summary=_summary(run_id, failure.verdict, primary, reason, total),
    )


def _linked(
    run_root: Path, item: RootCauseCandidate, links: dict[tuple[str, str], DecisionRef]
) -> RootCauseCandidate:
    """The candidate with the model turn that issued its write, when nothing tied one to it."""
    writer = item.writer
    if item.decision is not None or writer is None:
        return item
    if writer.agent_run_id is None or writer.tool_call_id is None:
        return item
    key = (writer.agent_run_id, writer.tool_call_id)
    if key not in links:
        found = call_decision(run_root, *key, writer.tool)
        if found is None:
            return item
        links[key] = found
    return item.model_copy(update={"decision": links[key]})


def _with_origin(run_root: Path, item: RootCauseCandidate) -> RootCauseCandidate:
    call = _call_of(item)
    if call is None:
        return item
    return item.model_copy(
        update={
            "decision_origin": decision_origin(run_root, *call),
            "reasoning_layout": reasoning_layout(run_root, *call),
        }
    )


def _cited(lookup: ReasoningLookup | None, item: RootCauseCandidate) -> RootCauseCandidate:
    if lookup is None or item.decision is None or item.run_id is None:
        return item
    if item.decision.reasoning is not None:
        return item
    return item.model_copy(
        update={"decision": attach_reasoning(lookup, item.run_id, item.decision, [item.subject])}
    )


def _investigated_runs(failure: FailureAttribution, run_id: str, max_runs: int) -> list[str]:
    if failure.graph is None:
        return [run_id]
    runs = [root.agent_run_id for root in failure.graph.roots if root.agent_run_id is not None]
    return list(dict.fromkeys(runs))[:max_runs]


def _stop_candidates(failure: FailureAttribution, max_runs: int) -> list[RootCauseCandidate]:
    if failure.graph is not None:
        return [_node_candidate(root) for root in failure.graph.roots[:max_runs]]
    found: list[RootCauseCandidate] = []
    terminal, first_error = failure.terminal, failure.first_error
    if terminal is not None:
        found.append(
            _candidate(
                CauseKind.RUN_TERMINAL,
                CauseBasis.RECORDED,
                terminal.subject or terminal.event_type,
                failure.run_id,
                f"The run ended at event {terminal.sequence}"
                f"{f' ({terminal.code})' if terminal.code else ''}: {terminal.message}",
                decision=failure.terminal_decision,
                evidence=[f"telemetry event {terminal.sequence} {terminal.event_type}"],
            )
        )
    if first_error is not None and first_error != terminal:
        found.append(
            _candidate(
                CauseKind.FIRST_ERROR,
                CauseBasis.RECORDED,
                first_error.subject or first_error.event_type,
                failure.run_id,
                f"The first error was event {first_error.sequence}"
                f"{f' ({first_error.code})' if first_error.code else ''}: {first_error.message}",
                decision=failure.first_error_decision,
                evidence=[f"telemetry event {first_error.sequence} {first_error.event_type}"],
            )
        )
    return found


def _node_candidate(root: RootAttribution) -> RootCauseCandidate:
    held = f"; it holds up {root.blocked_count} other node(s)" if root.blocked_count else ""
    code = f" ({root.failure_code})" if root.failure_code else ""
    evidence = [f"graph node {root.node_id} is {root.status}"]
    if root.released_alone:
        evidence.append(f"repairing it alone releases {', '.join(root.released_alone[:5])}")
    if root.also_requires:
        evidence.append(f"others also needed: {', '.join(root.also_requires[:5])}")
    return _candidate(
        CauseKind.NODE_FAILURE,
        CauseBasis.RECORDED,
        root.node_id,
        root.agent_run_id,
        f'Node "{root.node_id}" {root.status}{code}{held}: {root.reason or "no reason recorded"}',
        responsibility=root.responsibility,
        decision=root.agent_terminal_decision,
        evidence=evidence,
    )


def _result_candidates(
    run_root: Path,
    workspace: Path | None,
    run_id: str,
    check: ResultCheck,
    not_examined: list[str],
) -> list[RootCauseCandidate]:
    try:
        found = attribute_result_defect(run_root, run_id, check, workspace=workspace)
    except ValueError as error:
        not_examined.append(f'Run "{run_id}": tool results were not scanned: {error}')
        return []
    if found.first_defective is None:
        return []
    item = found.first_defective
    record = FileToolResultJournal(run_root, read_only=True).read(item.handle_id)
    call = record.get("call")
    arguments = call.get("arguments") if isinstance(call, dict) else None
    repeated = isinstance(arguments, dict) and text_fails(check, item.tool, arguments)
    result = record.get("result")
    output = result.get("output") if isinstance(result, dict) else None
    remembered = failing_memory(check, item.tool, output)
    return [
        _candidate(
            CauseKind.DEFECTIVE_RESULT,
            CauseBasis.CHECKED_EXACT,
            f"{', '.join(remembered)} ({item.tool} call {item.tool_call_id})"
            if remembered
            else f"{item.tool} call {item.tool_call_id}",
            run_id,
            found.summary,
            decision=item.decision,
            position=item.position,
            evidence=[
                f"result {item.position} of {found.results} fails the check ({found.check})",
                f"{found.evaluations} result(s) examined in the order they were produced",
                *([REPEATED_NOTE] if repeated else []),
                *([MEMORY_NOTE] if remembered else []),
                *([item.files.reason] if item.files is not None else []),
            ],
        ),
        *_file_candidates(run_id, _first_with_files(run_root, workspace, run_id, check)),
    ]


def _first_with_files(
    run_root: Path, workspace: Path | None, run_id: str, check: ResultCheck
) -> DefectiveResult | None:
    """The first rejected result whose tool noted its files; a mere read of a report has none."""

    return attribute_result_defect(
        run_root,
        run_id,
        lambda tool, arguments, result: bool(used_files(result)) and check(tool, arguments, result),
        workspace=workspace,
    ).first_defective


def _file_candidates(run_id: str, item: DefectiveResult | None) -> list[RootCauseCandidate]:
    """The writes behind the files that had to change for the result to pass."""

    files = None if item is None else item.files
    if item is None or files is None or not files.narrowed:
        return []
    alone = len(files.suspects) == 1 and not files.also_differs
    return [
        _file_candidate(run_id, item, files, suspect, writer, alone and suspect.writer is not None)
        for suspect in files.suspects
        for writer in suspect.writers
    ]


def _file_candidate(
    run_id: str,
    item: DefectiveResult,
    files: FilesBehindResult,
    suspect: FileBehindResult,
    writer: DefectWriter,
    settled: bool,
) -> RootCauseCandidate:
    return _candidate(
        CauseKind.DEFECTIVE_WRITE,
        CauseBasis.TRACED if settled else CauseBasis.AMBIGUOUS,
        suspect.path,
        writer.agent_run_id or run_id,
        f'{item.tool} call "{item.tool_call_id}" was rejected while it read write '
        f'{writer.sequence} of "{suspect.path}", made by {writer.tool or "an unnamed tool"} call '
        f'"{writer.tool_call_id}"; the file had to change before the same call passed.',
        writer=writer,
        evidence=[files.reason],
    )


def _record_candidates(
    run_root: Path, workspace: Path, run_id: str
) -> tuple[list[RootCauseCandidate], set[tuple[str, str]]]:
    if (
        not (run_root / ".agent-tool-results").is_dir()
        or not (workspace / ".agent-artifacts").is_dir()
    ):
        return [], set()
    journal = FileToolResultJournal(run_root, read_only=True)
    store = ArtifactStore(workspace, read_only=True)
    try:
        handles = journal.handles_of(run_id)
    except (OSError, ValueError):
        return [], set()
    versions = [version for path in store.paths() for version in store.history(path)]
    by_id: dict[str, list[ArtifactVersion]] = {}
    for version in versions:
        by_id.setdefault(version.artifact_id, []).append(version)
    found: list[RootCauseCandidate] = []
    examined: set[tuple[str, str]] = set()
    for position, handle in enumerate(handles, start=1):
        record = journal.read(handle)
        call, result = record.get("call"), record.get("result")
        if not isinstance(call, dict) or not isinstance(result, dict):
            continue
        if result.get("status") != "succeeded":
            continue
        arguments = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
        output = result.get("output") if isinstance(result.get("output"), dict) else {}
        call_id = str(call.get("id"))
        name = str(call.get("name"))
        if name == "read_artifact" and isinstance(output.get("content"), str):
            held = by_id.get(str(output.get("artifact_id") or arguments.get("artifact_id")), [])
            if held and all(
                store.read_bytes(item.sha256).decode("utf-8", errors="replace") != output["content"]
                for item in held
            ):
                found.append(
                    _candidate(
                        CauseKind.RECORD_INCONSISTENCY,
                        CauseBasis.RECORDED,
                        f"{name} call {call_id}",
                        run_id,
                        f'The content that read_artifact call "{call_id}" of run "{run_id}" '
                        f'returned differs from the stored artifact "{held[-1].relative_path}" '
                        "it names.",
                        position=position,
                        evidence=[
                            f"result {position} of the run's journal",
                            "the journal holds what the agent was shown; the artifact store "
                            "holds what exists",
                        ],
                    )
                )
        if name == "write_draft" and isinstance(arguments.get("content"), str):
            written = [
                item
                for item in store.history(str(arguments.get("path", "")))
                if item.manifest.get("tool_call_id") == call_id
                and item.manifest.get("agent_run_id") == run_id
            ]
            if written:
                examined.add((run_id, call_id))
            if written and all(
                store.read_bytes(item.sha256).decode("utf-8", errors="replace")
                != arguments["content"]
                for item in written
            ):
                found.append(
                    _candidate(
                        CauseKind.RECORD_INCONSISTENCY,
                        CauseBasis.RECORDED,
                        f"{name} call {call_id}",
                        run_id,
                        f'The file "{written[-1].relative_path}" stored by write_draft call '
                        f'"{call_id}" of run "{run_id}" differs from the content the agent '
                        "asked to write.",
                        writer=_writer(written[-1]),
                        position=position,
                        evidence=[
                            f"call {position} of the run's journal",
                            "the call's arguments hold what the agent asked for; the artifact "
                            "store holds what was written",
                        ],
                    )
                )
    return found, examined


def _write_candidates(
    workspace: Path,
    path: str,
    check: DefectCheck,
    strategy: SuffixStrategy | str,
    not_examined: list[str],
    repairs: list[StateRepair],
) -> list[RootCauseCandidate]:
    try:
        found = attribute_defect(workspace, path, check, strategy=strategy)
    except ValueError as error:
        not_examined.append(f'Artifact "{path}": its write history was not searched: {error}')
        return []
    if found.ok or found.introduced_by is None:
        return []
    basis = CauseBasis.CHECKED_EXACT if found.proven else CauseBasis.CHECKED_ASSUMED
    evidence = [
        f"{found.evaluations} version(s) examined with strategy {found.strategy}",
        "the probes prove the boundary" if found.proven else "the boundary is not proven",
    ]
    if found.born_defective:
        evidence.append("the first version was already defective")
    if found.last_clean is not None:
        repairs.extend(
            StateRepair(
                path=path,
                replaced_sequence=writer.sequence,
                with_sequence=found.last_clean.sequence,
            )
            for writer in [found.introduced_by, *found.later_writers][:MAX_ALTERNATIVES_PER_PATH]
        )
    return [
        _candidate(
            CauseKind.DEFECTIVE_WRITE,
            basis,
            path,
            found.introduced_by.agent_run_id,
            found.summary,
            writer=found.introduced_by,
            evidence=evidence,
        )
    ]


def _lineage_candidates(
    run_root: Path,
    workspace: Path,
    run_id: str,
    content_check: ContentCheck,
    result_check: ResultCheck | None,
    not_examined: list[str],
) -> tuple[list[RootCauseCandidate], list[str]]:
    try:
        traced = attribute_lineage(
            run_root,
            workspace,
            run_id,
            content_check,
            is_defective_result=result_check,
        )
    except ValueError as error:
        not_examined.append(f'Run "{run_id}": data was not traced upstream: {error}')
        return [], []
    if traced.ok:
        return [], []
    ambiguous = any(hop.ambiguous for hop in traced.hops)
    others = [_other_candidate(run_id, item) for item in traced.other_origins]
    if traced.other_origins_truncated:
        not_examined.append(
            f'Run "{run_id}": it has more defective inputs than the trace follows, so other '
            "origins may be missing."
        )
    if traced.origin_kind is OriginKind.NONE and not ambiguous:
        not_examined.append(
            f'Run "{run_id}": the data trace found a defective input but no origin: '
            f"{traced.origin_reason}"
        )
        return others, _runs_of(traced)
    inferred = [item for item in traced.relations if item.basis.value == "inferred"]
    evidence = [
        f"{len(traced.hops)} hop(s) from run {run_id}",
        traced.origin_reason,
        *(item.detail for item in inferred[:3]),
    ]
    if not traced.origin_settled:
        evidence.append("the last run also received inputs that were not checked or are unclear")
    if traced.origin_kind is OriginKind.AGENT_MESSAGE:
        subject = f"answer of run {traced.origin_run_id}"
    elif traced.origin is not None:
        subject = traced.origin.tool_call_id or run_id
    elif traced.origin_input is not None:
        subject = _input_subject(traced.origin_input)
    else:
        read = traced.hops[-1].defective_read
        subject = read.tool_call_id if read is not None else run_id
    candidate = [
        _candidate(
            CauseKind.UPSTREAM_ORIGIN,
            CauseBasis.AMBIGUOUS if ambiguous else CauseBasis.TRACED,
            subject,
            traced.origin_run_id or run_id,
            traced.summary,
            decision=traced.origin_decision,
            writer=traced.origin,
            origin_input=traced.origin_input,
            evidence=evidence,
        )
    ]
    return [*candidate, *others], _runs_of(traced)


def _own_answer(
    run_root: Path, run_id: str, check: ResultCheck, not_examined: list[str]
) -> list[RootCauseCandidate]:
    """The run's own answer, when it fails the check and nothing the run received does."""

    answer = RunText(run_root).answer(run_id)
    if answer is None or not text_fails(check, "answer", answer):
        return []
    untraced = any("was not traced upstream" in item for item in not_examined)
    return [
        _candidate(
            CauseKind.UPSTREAM_ORIGIN,
            CauseBasis.AMBIGUOUS if untraced else CauseBasis.TRACED,
            f"answer of run {run_id}",
            run_id,
            f'The answer of run "{run_id}" fails the check and no checked input it received does, '
            "so the defect began in its own output.",
        )
    ]


def _runs_of(traced: LineageAttribution) -> list[str]:
    runs = [
        *(hop.run_id for hop in traced.hops),
        traced.origin_run_id,
        *(run for item in traced.other_origins for run in (item.reached_from_run, item.run_id)),
    ]
    return list(dict.fromkeys(run for run in runs if run is not None))


def _input_subject(ref: InputRef) -> str:
    call = f"{ref.tool} call {ref.tool_call_id}"
    return f"{', '.join(ref.memory_refs)} ({call})" if ref.memory_refs else call


def _other_candidate(run_id: str, item: LineageOrigin) -> RootCauseCandidate:
    unclear = item.ambiguous or item.may_repeat_call is not None or item.kind is OriginKind.NONE
    evidence = [
        f'reached from call "{item.reached_from_call}" of run {item.reached_from_run}',
        item.reason,
    ]
    if item.may_repeat_call is not None:
        evidence.append(
            f'call "{item.may_repeat_call}" of the same run received defective data earlier, so '
            "this may only repeat it"
        )
    if item.kind is OriginKind.AGENT_MESSAGE:
        subject = f"answer of run {item.run_id}"
    elif item.writer is not None:
        subject = item.writer.tool_call_id or item.reached_from_call
    elif item.input is not None:
        subject = _input_subject(item.input)
    else:
        subject = item.reached_from_call
    return _candidate(
        CauseKind.UPSTREAM_ORIGIN,
        CauseBasis.AMBIGUOUS if unclear else CauseBasis.TRACED,
        subject,
        item.run_id or run_id,
        f'Run "{item.reached_from_run}" also received defective data through call '
        f'"{item.reached_from_call}". {item.reason}',
        writer=item.writer,
        origin_input=item.input,
        evidence=evidence,
    )


def _unchecked_candidates(
    run_root: Path, workspace: Path, run_id: str, not_examined: list[str]
) -> list[RootCauseCandidate]:
    try:
        traced = attribute_lineage(run_root, workspace, run_id, lambda path, content: True)
    except ValueError as error:
        not_examined.append(f'Run "{run_id}": upstream writers were not listed: {error}')
        return []
    found: list[RootCauseCandidate] = []
    for hop in traced.hops:
        read = hop.defective_read
        if read is None or not read.unique:
            continue
        writer = read.candidates[0]
        if writer.agent_run_id is None or writer.tool_call_id is None:
            continue
        found.append(
            _candidate(
                CauseKind.UPSTREAM_ORIGIN,
                CauseBasis.UNCHECKED,
                writer.tool_call_id,
                writer.agent_run_id,
                f'Run "{hop.run_id}" read "{read.path}", written by call "{writer.tool_call_id}" '
                f'of run "{writer.agent_run_id}"; nothing checked that file, so it is listed as '
                "a place the failure may have come from, not as a finding.",
                writer=writer,
                evidence=[f"journaled read {read.position} of run {hop.run_id}"],
            )
        )
    return found


def _verdict_candidates(run_id: str, records: list[VerificationRecord]) -> list[RootCauseCandidate]:
    found: list[RootCauseCandidate] = []
    for record in records:
        if record.verdict == "pass":
            continue
        gate = record.gate_id or "unnamed gate"
        outcome = "could not decide" if record.verdict == "unknown" else "rejected the output"
        code = f" ({record.failure_code})" if record.failure_code else ""
        found.append(
            _candidate(
                CauseKind.VERIFICATION_REJECTED,
                CauseBasis.RECORDED,
                gate,
                run_id,
                f'Verification gate "{gate}" {outcome}{code}: '
                f"{record.reason or 'no reason recorded'}",
                evidence=_verdict_evidence(record),
            )
        )
        found.extend(_deviation_candidates(record, gate, run_id))
    return found


def _requirement_candidates(report: RequirementReport) -> list[RootCauseCandidate]:
    return [
        _candidate(
            CauseKind.REQUIREMENT_VIOLATION,
            CauseBasis.CHECKED_EXACT,
            f"{problem.path} {problem.atom_id or problem.requirement_id or ''}".strip(),
            problem.run_id,
            problem.detail,
            writer=problem.writer,
            evidence=[f"requirement check: {problem.kind.value}"],
        )
        for problem in report.problems
        if problem.kind in _REQUIREMENT_VIOLATIONS
        and problem.status.value == "fail"
        and problem.writer is not None
    ]


def _drift_candidates(
    verdicts: Mapping[str, list[VerificationRecord]],
) -> list[RootCauseCandidate]:
    seen: dict[tuple[str, str, str], dict[str, list[str]]] = {}
    for run_id, records in verdicts.items():
        for record in records:
            reference = record.reference
            if reference is None or not {"origin", "version", "sha256"} <= reference.keys():
                continue
            label = (record.gate_id or "unnamed gate", reference["origin"], reference["version"])
            seen.setdefault(label, {}).setdefault(reference["sha256"], []).append(run_id)
    return [
        _candidate(
            CauseKind.REFERENCE_DRIFT,
            CauseBasis.RECORDED,
            gate,
            None,
            f'Gate "{gate}" was checked against reference {origin} {version} with '
            f"{len(digests)} different contents, so the reference changed without its version "
            "changing: "
            + "; ".join(f"{sha[:12]} in {', '.join(runs)}" for sha, runs in digests.items()),
            evidence=[f"{len(digests)} digests recorded for one origin and version label"],
        )
        for (gate, origin, version), digests in sorted(seen.items())
        if len(digests) > 1
    ]


def _delegations(
    run_root: Path, orchestration_ids: Sequence[str], not_examined: list[str]
) -> dict[str, DelegationRecord]:
    found: dict[str, DelegationRecord] = {}
    for orchestration_id in orchestration_ids:
        records = delegation_records(run_root, orchestration_id)
        if not records:
            not_examined.append(
                f'Orchestration "{orchestration_id}" recorded no delegation event, so no worker '
                "was tied to a delegator."
            )
        found.update({record.agent_identity: record for record in records})
    return found


def _delegated(
    candidates: list[RootCauseCandidate], delegations: Mapping[str, DelegationRecord]
) -> list[RootCauseCandidate]:
    tied: list[RootCauseCandidate] = []
    for item in candidates:
        identity = item.writer.agent_identity if item.writer is not None else None
        record = delegations.get(identity) if identity is not None else None
        if record is None:
            tied.append(item)
            continue
        ref = DelegationRef(
            orchestration_id=record.orchestration_id,
            delegator_role=record.delegator_role,
            profile_id=record.profile_id,
            expanded_capability_ids=record.expanded_capability_ids,
            expanded_paths=record.expanded_paths,
            authorized_by=record.authorized_by,
        )
        beyond = [*record.expanded_capability_ids, *record.expanded_paths]
        notes = (
            [
                f"this worker held {beyond} beyond the delegator grant for role "
                f'"{record.delegator_role}", authorized by {record.authorized_by or "nobody named"}'
            ]
            if beyond
            else []
        )
        tied.append(
            item.model_copy(update={"delegation": ref, "evidence": [*item.evidence, *notes]})
        )
    return tied


def _verdict_evidence(record: VerificationRecord) -> list[str]:
    lines = [
        f"telemetry event {record.sequence} {VERIFICATION_EVENT}",
        f"verdict: {record.verdict}",
    ]
    if record.reference is not None:
        reference = record.reference
        digest = reference.get("sha256", "")[:12]
        lines.append(
            f"checked against reference {reference.get('origin', '?')} "
            f"{reference.get('version', '?')} (sha256 {digest})"
        )
    return lines


def _deviation_candidates(
    record: VerificationRecord, gate: str, run_id: str
) -> list[RootCauseCandidate]:
    return [
        _candidate(
            CauseKind.REFERENCE_DEVIATION,
            CauseBasis.RECORDED,
            problem["path"],
            run_id,
            f'Gate "{gate}" recorded that input "{problem["path"]}" was {problem["state"]} '
            "against its approved version when the output was checked.",
            evidence=[f"telemetry event {record.sequence} {VERIFICATION_EVENT}"],
        )
        for problem in record.problems
        if problem.get("state") in _DEVIATIONS
    ]


def _refusal_candidates(run_id: str, records: list[ApprovalRecord]) -> list[RootCauseCandidate]:
    return [
        _candidate(
            CauseKind.ACTION_REFUSED,
            CauseBasis.RECORDED,
            f"{record.tool or record.capability} call {record.tool_call_id}",
            run_id,
            f'The "{record.capability}" approval for call "{record.tool_call_id}" was '
            f"{record.kind}{_decider(record)}: {record.reason or 'no reason recorded'}",
            evidence=[f"telemetry event {record.sequence} approval.{record.kind}"],
            authorization=_authorization(record),
        )
        for record in records
        if record.refusing and record.tool_call_id is not None
    ]


def _decider(record: ApprovalRecord) -> str:
    if record.decided_by is None:
        return ""
    kind = f" {record.decision_authority}" if record.decision_authority else ""
    rule = f" under rule {record.rule_id}" if record.rule_id else ""
    return f" by{kind} {record.decided_by}{rule}"


def _authorization(record: ApprovalRecord) -> AuthorizationRef:
    return AuthorizationRef(
        outcome="authorized" if record.authorizing else record.kind,
        approval_id=record.approval_id,
        decided_by=record.decided_by,
        decision_authority=record.decision_authority,
        arguments_bound=record.arguments_bound,
        single_use=record.single_use,
        binding=record.binding,
        side_effect=record.side_effect,
        rule_id=record.rule_id,
        required_class=record.required_class,
        required_rule=record.required_rule,
        unscoped=_unscoped(record),
    )


def _unscoped(record: ApprovalRecord) -> bool:
    exact = record.binding == "arguments" if record.binding is not None else record.arguments_bound
    return record.authorizing and record.side_effect in _CONSEQUENTIAL and not exact


def _call_of(item: RootCauseCandidate) -> tuple[str, str] | None:
    if item.writer is not None and item.writer.agent_run_id and item.writer.tool_call_id:
        return item.writer.agent_run_id, item.writer.tool_call_id
    if (
        item.run_id is not None
        and item.input is not None
        and item.basis is not CauseBasis.AMBIGUOUS
    ):
        if item.input.derived_from_run_id is not None:
            return None
        return item.run_id, item.input.tool_call_id
    if item.run_id is not None and item.decision is not None and item.decision.tool_call_id:
        return item.run_id, item.decision.tool_call_id
    return None


def _authorized(
    candidates: list[RootCauseCandidate], approvals: Mapping[str, list[ApprovalRecord]]
) -> list[RootCauseCandidate]:
    tied: list[RootCauseCandidate] = []
    for item in candidates:
        call = _call_of(item)
        if item.authorization is not None or call is None:
            tied.append(item)
            continue
        run_id, call_id = call
        matching = [
            record for record in approvals.get(run_id, []) if record.tool_call_id == call_id
        ]
        chosen = next((record for record in matching if record.authorizing), None)
        chosen = chosen or next(iter(matching), None)
        if chosen is None:
            tied.append(item)
            continue
        ref = _authorization(chosen)
        notes = [UNSCOPED_NOTE] if ref.unscoped else []
        tied.append(
            item.model_copy(update={"authorization": ref, "evidence": [*item.evidence, *notes]})
        )
    return tied


def _classified(
    candidates: list[RootCauseCandidate], compared: set[tuple[str, str]]
) -> list[RootCauseCandidate]:
    altered = {
        (item.writer.agent_run_id, item.writer.tool_call_id)
        for item in candidates
        if item.kind is CauseKind.RECORD_INCONSISTENCY and item.writer is not None
    }
    return [
        item.model_copy(update={"fault_class": _fault_class(item, altered, compared)})
        for item in candidates
    ]


def _fault_class(
    item: RootCauseCandidate,
    altered: set[tuple[str | None, str | None]],
    compared: set[tuple[str, str]],
) -> FaultClass:
    if item.kind is CauseKind.DEFECTIVE_RESULT and REPEATED_NOTE in item.evidence:
        return FaultClass.UNCLASSIFIED
    if MEMORY_NOTE in item.evidence or (item.input is not None and item.input.memory_refs):
        return FaultClass.MEMORY
    if item.kind in {CauseKind.RECORD_INCONSISTENCY, CauseKind.DEFECTIVE_RESULT}:
        return FaultClass.TOOL_RESULT
    if item.kind in {CauseKind.REFERENCE_DEVIATION, CauseKind.REFERENCE_DRIFT}:
        return FaultClass.REFERENCE
    writer = item.writer
    if (
        item.kind
        in {CauseKind.DEFECTIVE_WRITE, CauseKind.UPSTREAM_ORIGIN, CauseKind.REQUIREMENT_VIOLATION}
        and writer is not None
        and writer.tool == "write_draft"
    ):
        call = (writer.agent_run_id, writer.tool_call_id)
        if call in altered:
            return FaultClass.TOOL_RESULT
        if call in compared:
            return FaultClass.AGENT_DECISION
    return FaultClass.UNCLASSIFIED


def _candidate(
    kind: CauseKind,
    basis: CauseBasis,
    subject: str,
    run_id: str | None,
    summary: str,
    *,
    responsibility: float | None = None,
    decision: DecisionRef | None = None,
    writer: DefectWriter | None = None,
    origin_input: InputRef | None = None,
    evidence: list[str] | None = None,
    position: int | None = None,
    authorization: AuthorizationRef | None = None,
) -> RootCauseCandidate:
    return RootCauseCandidate(
        rank=1,
        kind=kind,
        basis=basis,
        subject=subject,
        run_id=run_id,
        summary=summary,
        responsibility=responsibility,
        decision=decision,
        writer=writer,
        input=origin_input,
        evidence=evidence or [],
        position=position,
        authorization=authorization,
    )


def _assess(
    run_root: Path,
    workspace: Path,
    run_id: str,
    gate: StateGate,
    repairs: list[StateRepair],
    not_examined: list[str],
) -> StateRepairReport | None:
    if not repairs:
        not_examined.append(
            "A state gate was given but no defective artifact had a clean earlier version to "
            "restore, so no restoration was tried."
        )
        return None
    try:
        return assess_state_repairs(run_root, workspace, run_id, gate, repairs=repairs)
    except ValueError as error:
        not_examined.append(f"Restorations were not replayed: {error}")
        return None


def _with_counterfactuals(
    candidates: list[RootCauseCandidate], report: StateRepairReport | None
) -> list[RootCauseCandidate]:
    if report is None:
        return candidates
    alone = {
        (outcome.repairs[0].path, outcome.repairs[0].replaced_sequence): outcome.status
        for outcome in report.outcomes
        if len(outcome.repairs) == 1
    }
    sets = [[item.path for item in family] for family in report.minimal_sufficient]
    tagged: list[RootCauseCandidate] = []
    for item in candidates:
        own = (item.subject, item.writer.sequence) if item.writer is not None else None
        if item.kind is CauseKind.DEFECTIVE_WRITE and own in alone:
            instead = sorted(
                sequence
                for (path, sequence), status in alone.items()
                if path == item.subject and sequence != own[1] and status is RepairStatus.SUFFICIENT
            )
            item = item.model_copy(
                update={
                    "counterfactual": alone[own],
                    "sufficient_alternatives": instead,
                    "repair_sets": [family for family in sets if item.subject in family],
                }
            )
        tagged.append(item)
    return tagged


def _positioned(run_root: Path, candidates: list[RootCauseCandidate]) -> list[RootCauseCandidate]:
    if not any(item.writer is not None for item in candidates):
        return candidates
    journal = FileToolResultJournal(run_root, read_only=True)
    positions: dict[tuple[str, str], int] = {}
    enriched: list[RootCauseCandidate] = []
    for item in candidates:
        writer = item.writer
        if writer is None or writer.agent_run_id is None or writer.tool_call_id is None:
            enriched.append(item)
            continue
        key = (writer.agent_run_id, writer.tool_call_id)
        if key not in positions:
            try:
                handles = journal.handles_of(writer.agent_run_id)
            except (OSError, ValueError):
                handles = []
            for position, handle in enumerate(handles, start=1):
                call = journal.read(handle).get("call")
                if isinstance(call, dict) and call.get("id") == writer.tool_call_id:
                    positions[key] = position
                    break
        enriched.append(
            item.model_copy(update={"position": positions[key]}) if key in positions else item
        )
    return enriched


def _depth(item: RootCauseCandidate, candidates: list[RootCauseCandidate]) -> float:
    depth = _DEPTH[item.kind]
    if item.kind is not CauseKind.DEFECTIVE_RESULT or item.position is None:
        return depth
    for other in candidates:
        if (
            other.kind in {CauseKind.UPSTREAM_ORIGIN, CauseKind.DEFECTIVE_WRITE}
            and other.writer is not None
            and other.writer.agent_run_id == item.run_id
            and other.position is not None
            and item.position < other.position
        ):
            depth = min(depth, _DEPTH[other.kind] - 0.5)
    return depth


def _ranked(candidates: list[RootCauseCandidate]) -> list[RootCauseCandidate]:
    ordered = sorted(
        candidates,
        key=lambda item: (
            *_evidence_key(item, candidates),
            item.writer.written_at_utc if item.writer is not None else "",
            item.subject,
        ),
    )
    return [item.model_copy(update={"rank": position}) for position, item in enumerate(ordered, 1)]


def _evidence_key(
    item: RootCauseCandidate, candidates: list[RootCauseCandidate]
) -> tuple[bool, float, float]:
    return (
        item.basis not in _PRIMARY_BASES,
        _depth(item, candidates),
        -(item.responsibility or 0.0),
    )


def _origin(item: RootCauseCandidate) -> tuple[str, ...]:
    call = _call_of(item)
    return call if call is not None else (item.run_id or "", item.subject)


def _primary(
    ordered: list[RootCauseCandidate], intact: bool | None
) -> tuple[RootCauseCandidate | None, str]:
    if not ordered:
        return None, "Nothing in the ledgers names a cause: no stop or error finding was recorded."
    first = ordered[0]
    if first.basis not in _PRIMARY_BASES:
        return None, (
            f"The best-supported candidate rests on {first.basis.value} evidence, which is not "
            "enough to name an origin; the candidates are listed for a person to judge."
        )
    top = _evidence_key(first, ordered)
    tied = [item for item in ordered if _evidence_key(item, ordered) == top]
    origins = {_origin(item) for item in tied}
    if len(origins) > 1:
        named = ", ".join(sorted({item.subject for item in tied})[:5])
        return None, (
            f"{len(origins)} different origins are equally supported (same basis strength, "
            f"depth and responsibility: {named}); the evidence does not single one out, so "
            "none is named."
        )
    stem = (
        "Ranked by how far upstream the evidence reaches among recorded, exactly checked and "
        "traced candidates; this orders facts and does not prove that one caused the stop."
    )
    if intact is False:
        stem += " The ledgers fail their integrity check."
    return first, stem


def _co_origins(ordered: list[RootCauseCandidate]) -> list[RootCauseCandidate]:
    if not ordered or ordered[0].basis not in _PRIMARY_BASES:
        return []
    top = _evidence_key(ordered[0], ordered)
    found: dict[tuple[str, ...], RootCauseCandidate] = {}
    for item in ordered:
        if _evidence_key(item, ordered) == top:
            found.setdefault(_origin(item), item)
    return list(found.values()) if len(found) > 1 else []


def _earliest(ordered: list[RootCauseCandidate]) -> RootCauseCandidate | None:
    written = [item for item in ordered if item.basis in _PRIMARY_BASES and item.writer is not None]
    if not written:
        return None
    return min(
        written,
        key=lambda item: (
            item.writer.write_sequence if item.writer is not None else 0,
            item.position or 0,
        ),
    )


def _summary(
    run_id: str,
    verdict: str,
    primary: RootCauseCandidate | None,
    reason: str,
    count: int,
) -> str:
    if primary is None:
        return f'Run "{run_id}" {verdict}: {count} candidate(s), none named as the origin. {reason}'
    return (
        f'Run "{run_id}" {verdict}: the earliest supported origin is the {primary.kind.value} '
        f"{primary.subject} ({primary.basis.value}) among {count} candidate(s). {primary.summary}"
    )


def text_checks(
    *,
    contains: str | None = None,
    lacks: str | None = None,
    matches: str | None = None,
    sha256: str | None = None,
) -> tuple[DefectCheck, ContentCheck, str]:
    check, description = content_check(
        contains=contains, lacks=lacks, matches=matches, sha256=sha256
    )
    return check, (lambda path, content: check(content, _NO_VERSION)), description
