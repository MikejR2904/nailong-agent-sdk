# Copyright (c) 2026 David Michael Indraputra

"""Check that every part of what a run wrote serves a stated requirement or a declared assumption.

An artifact is cut into atoms by a fixed rule, the agent declared what each atom serves, and the
catalog of requirements and open questions was fixed before the run wrote anything. For each
atom the check asks whether it is accounted for, whether what it cites exists and came before the
write, and, where a host predicate exists, whether it satisfies the requirement it claims. Each
result is pass, fail or unknown: fail when the record contradicts the declaration, unknown when
nothing available can test it. Nothing here runs a model or changes a file.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from pydantic import Field

from ..agent.verification import VerificationStatus
from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash
from ..memory.context_projection import FileToolResultJournal
from ..tools.artifacts import ArtifactStore, ArtifactVersion
from ..tools.requirement_proposal import ProposedItem
from ..tools.requirement_support import (
    NO_SUPPORT,
    AssumptionDeclaration,
    Atom,
    AtomSupport,
    FrozenCatalog,
    OpenQuestion,
    QuestionPolicy,
    Requirement,
    SourceKind,
    SupportDeclaration,
    assumption_digest,
    load_frozen_catalog,
    segment,
)
from .attribute_defect import DefectWriter, _writer
from .attribute_lineage import _entries, _Entry
from .decision_records import VerificationRecord, frozen_catalog_events, verification_records
from .reasoning_trace import MAX_REFS_PER_REPORT, ReasoningLookup, ReasoningRef

REQUIREMENT_SCHEMA_VERSION = "agent-sdk-requirement-trace-v1"
DECLARE_TOOL = "declare_support"
MAX_LISTED_ATOMS = 200
MAX_PROBLEMS = 200
_TEXT_CLIP = 120
MAX_DISCOVERED = 50
_PROPOSED_SOURCES = frozenset(
    {
        SourceKind.DECOMPOSITION,
        SourceKind.BRAINSTORM,
        SourceKind.RISK_LIST,
        SourceKind.DISCOVERED,
    }
)

type Predicate = Callable[[str, str], bool]


class ApprovedAssumption(StrictModel):
    """A person's approval of one assumption, bound to its exact text and to what depends on it."""

    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved_by: str = Field(min_length=1)


class RequirementProblemKind(StrEnum):
    CATALOG_MISSING = "catalog-missing"
    CATALOG_ALTERED = "catalog-altered"
    CATALOG_NOT_ANCHORED = "catalog-not-anchored"
    CATALOG_FROZEN_LATE = "catalog-frozen-late"
    UNSEGMENTABLE = "unsegmentable"
    NO_DECLARATION = "no-declaration"
    UNDECLARED_ATOM = "undeclared-atom"
    NO_SUPPORT = "no-support"
    UNKNOWN_TARGET = "unknown-target"
    OBSERVATION_MISSING = "observation-missing"
    OBSERVATION_AFTER_WRITE = "observation-after-write"
    UNGROUNDED = "ungrounded"
    PREDICATE_FAILED = "predicate-failed"
    NO_PREDICATE = "no-predicate"
    UNCOVERED_REQUIREMENT = "uncovered-requirement"
    PHANTOM_ASSUMPTION = "phantom-assumption"
    UNAPPROVED_ASSUMPTION = "unapproved-assumption"
    APPROVAL_STALE = "approval-stale"
    UNAPPROVED_ITEM = "unapproved-item"
    NO_GOAL = "no-goal"
    GATE_NOT_RUN = "gate-not-run"
    GATE_FAILED = "gate-failed"
    GATE_UNDECIDED = "gate-undecided"
    NO_ALTERNATIVES = "no-alternatives"


class RequirementProblem(StrictModel):
    kind: RequirementProblemKind
    status: VerificationStatus
    detail: str
    path: str | None = None
    atom_id: str | None = None
    requirement_id: str | None = None
    assumption_id: str | None = None
    run_id: str | None = None
    tool_call_id: str | None = None
    writer: DefectWriter | None = None
    reasoning: ReasoningRef | None = None


class AtomResult(StrictModel):
    atom_id: str
    text: str
    support: list[str]
    status: VerificationStatus
    declared_reasoning: ReasoningRef | None = None


class ArtifactCheck(StrictModel):
    path: str
    artifact_id: str
    goal: str | None = None
    atoms: int = Field(ge=0)
    declared: int = Field(ge=0)
    status: VerificationStatus
    results: list[AtomResult] = Field(default_factory=list)
    results_omitted: int = Field(default=0, ge=0)


class RequirementReport(StrictModel):
    schema_version: str = REQUIREMENT_SCHEMA_VERSION
    run_id: str
    catalog_digest: str | None = None
    frozen_at: str | None = None
    verdict: VerificationStatus
    ok: bool
    artifacts: list[ArtifactCheck] = Field(default_factory=list)
    coverage: dict[str, int] = Field(default_factory=dict)
    assumption_scope: dict[str, int] = Field(default_factory=dict)
    problems: list[RequirementProblem] = Field(default_factory=list)
    problems_omitted: int = Field(default=0, ge=0)
    not_examined: list[str] = Field(default_factory=list)
    summary: str


@dataclass
class _Merged:
    entries: dict[str, AtomSupport] = field(default_factory=dict)
    assumptions: dict[str, AssumptionDeclaration] = field(default_factory=dict)
    declared_by: dict[str, tuple[str, str]] = field(default_factory=dict)
    goal: str | None = None


@dataclass
class _Context:
    frozen: FrozenCatalog
    store: ArtifactStore
    declarations: dict[str, _Merged]
    handles: dict[str, tuple[str, int]]
    calls: dict[tuple[str, str], int]
    handle_text: Callable[[str], str | None]
    predicates: Mapping[str, Predicate]
    problems: list[RequirementProblem] = field(default_factory=list)
    coverage: dict[str, int] = field(default_factory=dict)
    scopes: dict[str, list[tuple[str, str]]] = field(default_factory=dict)


def verify_requirements(
    run_root: Path,
    workspace: Path,
    run_id: str,
    *,
    paths: Sequence[str] | None = None,
    predicates: Mapping[str, Predicate] | None = None,
    approvals: Mapping[str, ApprovedAssumption] | None = None,
    with_reasoning: bool = True,
    require_alternatives: bool = False,
) -> RequirementReport:
    """Check what a run wrote against the catalog frozen for it, reading only.

    With ``with_reasoning`` each problem carries the reasoning recorded for the turn that issued
    the call that wrote the output, and each atom the reasoning for the turn that declared what it
    serves (at most ``MAX_REFS_PER_REPORT`` in all, failing atoms first). It explains what the
    agent said it was doing and enters no verdict.
    """

    if not (workspace / ".agent-artifacts").is_dir():
        raise ValueError(f'"{workspace}" holds no .agent-artifacts directory: pass the workspace.')
    try:
        frozen = load_frozen_catalog(workspace, run_id)
    except ValueError as error:
        return _stopped(run_id, RequirementProblemKind.CATALOG_ALTERED, str(error))
    if frozen is None:
        return _stopped(
            run_id,
            RequirementProblemKind.CATALOG_MISSING,
            f'No requirement catalog was frozen for run "{run_id}" under "{workspace}", so there '
            "is nothing to check the output against.",
            VerificationStatus.UNKNOWN,
        )
    store = ArtifactStore(workspace, read_only=True)
    journal = FileToolResultJournal(run_root, read_only=True) if _has_journal(run_root) else None
    entries = _all_entries(journal)
    context = _Context(
        frozen=frozen,
        store=store,
        declarations=_declarations(entries),
        handles={
            entry.handle: (run, entry.position) for run, items in entries.items() for entry in items
        },
        calls={
            (run, entry.call_id): entry.position
            for run, items in entries.items()
            for entry in items
        },
        handle_text=lambda handle: _handle_text(journal, handle),
        predicates=predicates or {},
    )
    context.problems.extend(_freeze_problems(run_root, run_id, frozen, store))
    context.problems.extend(_item_problems(frozen, run_id))
    checks = [_check_artifact(context, path) for path in _paths(store, paths)]
    context.problems.extend(_coverage_problems(context))
    context.problems.extend(_assumption_problems(context, approvals or {}, require_alternatives))
    context.problems.extend(_gate_problems(frozen, verification_records(run_root, run_id)))
    report = _report(run_id, context, checks, journal is None)
    return _with_reasoning(report, context, run_root) if with_reasoning else report


def _with_reasoning(
    report: RequirementReport, context: _Context, run_root: Path
) -> RequirementReport:
    lookup = ReasoningLookup(run_root)
    budget = MAX_REFS_PER_REPORT
    problems: list[RequirementProblem] = []
    for item in report.problems:
        ref = None
        if budget > 0 and item.run_id is not None and item.tool_call_id is not None:
            terms = [x for x in (item.atom_id, item.requirement_id, item.assumption_id) if x]
            ref = lookup.for_call(item.run_id, item.tool_call_id, terms)
            budget -= ref is not None
        problems.append(item if ref is None else item.model_copy(update={"reasoning": ref}))
    order = sorted(
        (
            (check_index, result_index)
            for check_index, check in enumerate(report.artifacts)
            for result_index in range(len(check.results))
        ),
        key=lambda pair: (
            report.artifacts[pair[0]].results[pair[1]].status is VerificationStatus.PASS,
            pair,
        ),
    )
    attached: dict[tuple[int, int], ReasoningRef] = {}
    for check_index, result_index in order:
        check = report.artifacts[check_index]
        result = check.results[result_index]
        merged = context.declarations.get(check.artifact_id)
        where = None if merged is None else merged.declared_by.get(result.atom_id)
        if budget <= 0 or where is None:
            continue
        terms = [result.atom_id, *result.support]
        ref = lookup.for_call(where[0], where[1], terms)
        if ref is not None:
            attached[(check_index, result_index)] = ref
            budget -= 1
    artifacts = [
        check.model_copy(
            update={
                "results": [
                    item
                    if (check_index, result_index) not in attached
                    else item.model_copy(
                        update={"declared_reasoning": attached[(check_index, result_index)]}
                    )
                    for result_index, item in enumerate(check.results)
                ]
            }
        )
        for check_index, check in enumerate(report.artifacts)
    ]
    notes = list(report.not_examined)
    if lookup.cited:
        notes.append(
            "Reasoning attached to a problem or an atom is what the provider reported for the "
            "turn that issued the call; it shows what the agent said it was doing and enters no "
            f"verdict. At most {MAX_REFS_PER_REPORT} are attached to a report."
        )
    return report.model_copy(
        update={"problems": problems, "artifacts": artifacts, "not_examined": notes}
    )


def _has_journal(run_root: Path) -> bool:
    return (run_root / ".agent-tool-results").is_dir()


def _all_entries(journal: FileToolResultJournal | None) -> dict[str, list[_Entry]]:
    if journal is None:
        return {}
    return {run: _entries(journal, run) for run in journal.run_ids()}


def _handle_text(journal: FileToolResultJournal | None, handle: str) -> str | None:
    if journal is None:
        return None
    try:
        return json.dumps(journal.read(handle), sort_keys=True, default=str)
    except (OSError, ValueError):
        return None


def _declarations(entries: Mapping[str, list[_Entry]]) -> dict[str, _Merged]:
    merged: dict[str, _Merged] = {}
    for run, items in entries.items():
        for entry in items:
            declaration = _declaration_of(entry)
            if declaration is None:
                continue
            target = merged.setdefault(declaration.artifact_id, _Merged())
            if declaration.goal is not None:
                target.goal = declaration.goal
            for item in declaration.entries:
                target.entries[item.atom] = item
                target.declared_by[item.atom] = (run, entry.call_id)
            for assumption in declaration.assumptions:
                target.assumptions[assumption.id] = assumption
    return merged


def _declaration_of(entry: _Entry) -> SupportDeclaration | None:
    if entry.tool != DECLARE_TOOL or not entry.succeeded:
        return None
    if not {"entries", "assumptions", "goal"} & entry.arguments.keys():
        return None
    try:
        return SupportDeclaration.model_validate(
            {
                "artifact_id": entry.arguments.get("artifact_id"),
                "goal": entry.arguments.get("goal"),
                "entries": entry.arguments.get("entries", []),
                "assumptions": entry.arguments.get("assumptions", []),
            }
        )
    except ValueError:
        return None


def _paths(store: ArtifactStore, chosen: Sequence[str] | None) -> list[str]:
    if chosen is not None:
        return list(chosen)
    return [
        path for path in store.paths() if _writer(store.history(path)[-1]).tool_call_id is not None
    ]


def _stopped(
    run_id: str,
    kind: RequirementProblemKind,
    detail: str,
    status: VerificationStatus = VerificationStatus.FAIL,
) -> RequirementReport:
    problem = RequirementProblem(kind=kind, status=status, detail=detail, run_id=run_id)
    return RequirementReport(
        run_id=run_id,
        verdict=status,
        ok=False,
        problems=[problem],
        summary=f'Run "{run_id}": {status.value}. {detail}',
    )


def _freeze_problems(
    run_root: Path, run_id: str, frozen: FrozenCatalog, store: ArtifactStore
) -> list[RequirementProblem]:
    events = frozen_catalog_events(run_root, run_id)
    if not events:
        return [
            _problem(
                RequirementProblemKind.CATALOG_NOT_ANCHORED,
                VerificationStatus.UNKNOWN,
                "No requirements.frozen event is in the run's ledger, so the freeze time and the "
                "digest are not anchored there.",
                run_id=run_id,
            )
        ]
    found: list[RequirementProblem] = []
    if events[0].get("digest") != frozen.digest:
        found.append(
            _problem(
                RequirementProblemKind.CATALOG_ALTERED,
                VerificationStatus.FAIL,
                f"The ledger recorded catalog digest {str(events[0].get('digest'))[:12]} but the "
                f"stored catalog has {frozen.digest[:12]}.",
                run_id=run_id,
            )
        )
    earliest = _earliest_write(store, run_id)
    if earliest is not None and earliest[0] < frozen.frozen_at:
        found.append(
            _problem(
                RequirementProblemKind.CATALOG_FROZEN_LATE,
                VerificationStatus.FAIL,
                f'"{earliest[1]}" was written at {earliest[0]}, before the catalog was frozen at '
                f"{frozen.frozen_at}.",
                run_id=run_id,
            )
        )
    return found


def _item_problems(frozen: FrozenCatalog, run_id: str) -> list[RequirementProblem]:
    return [
        *_unapproved(frozen.catalog.requirements, "Requirement", run_id),
        *_unapproved(frozen.catalog.questions, "Question", run_id),
    ]


def _unapproved(
    items: Sequence[Requirement] | Sequence[OpenQuestion], label: str, run_id: str
) -> list[RequirementProblem]:
    return [
        _problem(
            RequirementProblemKind.UNAPPROVED_ITEM,
            VerificationStatus.FAIL,
            f'{label} "{item.id}" came from {item.source.value} and no person approved it.',
            run_id=run_id,
            requirement_id=item.id,
        )
        for item in items
        if item.source in _PROPOSED_SOURCES and item.approved_by is None
    ]


def _earliest_write(store: ArtifactStore, run_id: str) -> tuple[str, str] | None:
    times = [
        (version.written_at_utc, version.relative_path)
        for path in store.paths()
        for version in store.history(path)
        if _writer(version).agent_run_id == run_id
    ]
    return min(times) if times else None


def _check_artifact(context: _Context, path: str) -> ArtifactCheck:
    version = context.store.history(path)[-1]
    writer = _writer(version)
    atoms = segment(path, context.store.read_bytes(version.sha256))
    if atoms is None:
        context.problems.append(
            _problem(
                RequirementProblemKind.UNSEGMENTABLE,
                VerificationStatus.UNKNOWN,
                f'"{path}" cannot be cut into atoms, so nothing in it can be accounted for.',
                path=path,
                writer=writer,
            )
        )
        return ArtifactCheck(
            path=path,
            artifact_id=version.artifact_id,
            atoms=0,
            declared=0,
            status=VerificationStatus.UNKNOWN,
        )
    merged = context.declarations.get(version.artifact_id)
    if merged is None:
        _unchecked_scopes(context, version)
        text = context.store.read_bytes(version.sha256).decode("utf-8")
        for atom in atoms:
            _AtomChecker(context, version, _Merged(), atom, text).scoped([])
        context.problems.append(
            _problem(
                RequirementProblemKind.NO_DECLARATION,
                VerificationStatus.FAIL,
                f'Nothing was declared for "{path}": none of its {len(atoms)} atom(s) is '
                "accounted for.",
                path=path,
                writer=writer,
            )
        )
        return ArtifactCheck(
            path=path,
            artifact_id=version.artifact_id,
            atoms=len(atoms),
            declared=0,
            status=VerificationStatus.FAIL,
        )
    text = context.store.read_bytes(version.sha256).decode("utf-8")
    _unchecked_scopes(context, version)
    results = [_check_atom(context, version, merged, atom, text) for atom in atoms]
    goal_status = _goal_status(context, version, merged)
    declared = sum(1 for atom in atoms if atom.atom_id in merged.entries)
    return ArtifactCheck(
        path=path,
        artifact_id=version.artifact_id,
        atoms=len(atoms),
        declared=declared,
        goal=merged.goal,
        status=_meet([goal_status, *(item.status for item in results)]),
        results=results[:MAX_LISTED_ATOMS],
        results_omitted=max(0, len(results) - MAX_LISTED_ATOMS),
    )


def _scoped_requirements(context: _Context, path: str) -> list[Requirement]:
    return [item for item in context.frozen.catalog.requirements if item.applies(path)]


def _unchecked_scopes(context: _Context, version: ArtifactVersion) -> None:
    for requirement in _scoped_requirements(context, version.relative_path):
        if requirement.check_id in context.predicates:
            continue
        context.problems.append(
            _problem(
                RequirementProblemKind.NO_PREDICATE,
                VerificationStatus.UNKNOWN,
                f'Requirement "{requirement.id}" applies to "{version.relative_path}" but its '
                f'check "{requirement.check_id}" is not registered, so the artifact cannot be '
                "tested against it.",
                path=version.relative_path,
                requirement_id=requirement.id,
                writer=_writer(version),
            )
        )


def _goal_status(
    context: _Context, version: ArtifactVersion, merged: _Merged
) -> VerificationStatus:
    if merged.goal is not None:
        return VerificationStatus.PASS
    writer = _writer(version)
    context.problems.append(
        _problem(
            RequirementProblemKind.NO_GOAL,
            VerificationStatus.FAIL,
            f'Support was declared for "{version.relative_path}" without the goal the write '
            "served.",
            path=version.relative_path,
            run_id=writer.agent_run_id,
            tool_call_id=writer.tool_call_id,
            writer=writer,
        )
    )
    return VerificationStatus.FAIL


def _check_atom(
    context: _Context, version: ArtifactVersion, merged: _Merged, atom: Atom, text: str
) -> AtomResult:
    return _AtomChecker(context, version, merged, atom, text).run()


class _AtomChecker:
    def __init__(
        self, context: _Context, version: ArtifactVersion, merged: _Merged, atom: Atom, text: str
    ) -> None:
        self._context = context
        self._version = version
        self._writer = _writer(version)
        self._merged = merged
        self._atom = atom
        self._text = text

    def run(self) -> AtomResult:
        atom, where = self._atom, self._version.relative_path
        entry = self._merged.entries.get(atom.atom_id)
        if entry is None:
            status = self._problem(
                RequirementProblemKind.UNDECLARED_ATOM,
                VerificationStatus.FAIL,
                f'Atom "{atom.atom_id}" of "{where}" has no declared support.',
            )
            return _result(atom, [], _meet([status, *self.scoped([])]))
        if entry.support == [NO_SUPPORT]:
            status = self._problem(
                RequirementProblemKind.NO_SUPPORT,
                VerificationStatus.FAIL,
                f'Atom "{atom.atom_id}" of "{where}" was declared to serve nothing.',
            )
            return _result(atom, entry.support, _meet([status, *self.scoped([])]))
        statuses = [self._target(target) for target in entry.support]
        statuses += self._observations(entry)
        statuses += self.scoped(entry.support)
        return _result(atom, entry.support, _meet(statuses))

    def scoped(self, declared: Sequence[str]) -> list[VerificationStatus]:
        context, atom, where = self._context, self._atom, self._version.relative_path
        statuses: list[VerificationStatus] = []
        for requirement in _scoped_requirements(context, where):
            predicate = context.predicates.get(requirement.check_id or "")
            if requirement.id in declared or predicate is None:
                continue
            if predicate(atom.text, self._text):
                statuses.append(VerificationStatus.PASS)
                continue
            statuses.append(
                self._problem(
                    RequirementProblemKind.PREDICATE_FAILED,
                    VerificationStatus.FAIL,
                    f'Atom "{atom.atom_id}" of "{where}" fails the check of requirement '
                    f'"{requirement.id}", which applies to every atom of that artifact whether '
                    "or not it was declared to serve it.",
                    requirement.id,
                )
            )
        return statuses

    def _problem(
        self,
        kind: RequirementProblemKind,
        status: VerificationStatus,
        detail: str,
        requirement_id: str | None = None,
    ) -> VerificationStatus:
        self._context.problems.append(
            _problem(
                kind,
                status,
                detail,
                path=self._version.relative_path,
                atom_id=self._atom.atom_id,
                requirement_id=requirement_id,
                run_id=self._writer.agent_run_id,
                tool_call_id=self._writer.tool_call_id,
                writer=self._writer,
            )
        )
        return status

    def _target(self, target: str) -> VerificationStatus:
        context, atom = self._context, self._atom
        requirement = context.frozen.catalog.requirement(target)
        if requirement is not None:
            context.coverage[target] = context.coverage.get(target, 0) + 1
            predicate = context.predicates.get(requirement.check_id or "")
            if predicate is None:
                return self._problem(
                    RequirementProblemKind.NO_PREDICATE,
                    VerificationStatus.UNKNOWN,
                    f'Requirement "{target}" has no registered predicate, so whether atom '
                    f'"{atom.atom_id}" satisfies it cannot be tested.',
                    target,
                )
            if predicate(atom.text, self._text):
                return VerificationStatus.PASS
            return self._problem(
                RequirementProblemKind.PREDICATE_FAILED,
                VerificationStatus.FAIL,
                f'Atom "{atom.atom_id}" of "{self._version.relative_path}" fails the check of '
                f'requirement "{target}".',
                target,
            )
        if target in self._merged.assumptions:
            context.scopes.setdefault(target, []).append((self._version.artifact_id, atom.atom_id))
            return VerificationStatus.PASS
        return self._problem(
            RequirementProblemKind.UNKNOWN_TARGET,
            VerificationStatus.FAIL,
            f'Atom "{atom.atom_id}" cites "{target}", which is neither a requirement of the '
            "frozen catalog nor a declared assumption.",
            target,
        )

    def _observations(self, entry: AtomSupport) -> list[VerificationStatus]:
        context, atom, writer = self._context, self._atom, self._writer
        written = context.calls.get((writer.agent_run_id or "", writer.tool_call_id or ""))
        statuses: list[VerificationStatus] = []
        for handle in entry.observations:
            recorded = context.handle_text(handle)
            if recorded is None:
                statuses.append(
                    self._problem(
                        RequirementProblemKind.OBSERVATION_MISSING,
                        VerificationStatus.FAIL,
                        f'Atom "{atom.atom_id}" cites journal handle "{handle}", which the run '
                        "did not record.",
                    )
                )
                continue
            run, position = context.handles[handle]
            if written is not None and run == writer.agent_run_id and position >= written:
                statuses.append(
                    self._problem(
                        RequirementProblemKind.OBSERVATION_AFTER_WRITE,
                        VerificationStatus.FAIL,
                        f'Atom "{atom.atom_id}" cites handle "{handle}", recorded at or after '
                        "the write that produced it.",
                    )
                )
            elif _grounded(atom.text, recorded):
                statuses.append(VerificationStatus.PASS)
            else:
                statuses.append(
                    self._problem(
                        RequirementProblemKind.UNGROUNDED,
                        VerificationStatus.UNKNOWN,
                        f'The text of atom "{atom.atom_id}" is not found in what handle '
                        f'"{handle}" recorded, so the citation neither supports nor contradicts '
                        "it.",
                    )
                )
        return statuses


def _grounded(atom_text: str, record_text: str) -> bool:
    needle = atom_text.strip()
    if len(needle) >= 2 and needle[0] == needle[-1] == '"':
        needle = needle[1:-1]
    return bool(needle) and needle in record_text


def _gate_problems(
    frozen: FrozenCatalog, records: Sequence[VerificationRecord]
) -> list[RequirementProblem]:
    found: list[RequirementProblem] = []
    for requirement in frozen.catalog.requirements:
        gate = requirement.gate_id
        if gate is None:
            continue
        verdicts = [item for item in records if gate in {item.gate_id, item.verifier_id}]
        if not verdicts:
            found.append(
                _problem(
                    RequirementProblemKind.GATE_NOT_RUN,
                    VerificationStatus.FAIL,
                    f'Requirement "{requirement.id}" is discharged by gate "{gate}", which '
                    "recorded no verdict for this run.",
                    requirement_id=requirement.id,
                )
            )
            continue
        last = verdicts[-1]
        if last.verdict == "pass":
            continue
        undecided = last.verdict == "unknown"
        reference = f" against {last.reference}" if last.reference else ""
        found.append(
            _problem(
                RequirementProblemKind.GATE_UNDECIDED
                if undecided
                else RequirementProblemKind.GATE_FAILED,
                VerificationStatus.UNKNOWN if undecided else VerificationStatus.FAIL,
                f'Gate "{gate}", which discharges requirement "{requirement.id}", '
                f"{'could not decide' if undecided else 'rejected the output'}{reference}: "
                f"{last.reason or 'no reason recorded'}.",
                requirement_id=requirement.id,
            )
        )
    return found


def _coverage_problems(context: _Context) -> list[RequirementProblem]:
    return [
        _problem(
            RequirementProblemKind.UNCOVERED_REQUIREMENT,
            VerificationStatus.FAIL,
            f'Requirement "{item.id}" is not served by any atom that was checked.',
            requirement_id=item.id,
        )
        for item in context.frozen.catalog.requirements
        if context.coverage.get(item.id, 0) == 0
    ]


def _assumption_problems(
    context: _Context,
    approvals: Mapping[str, ApprovedAssumption],
    require_alternatives: bool = False,
) -> list[RequirementProblem]:
    found: list[RequirementProblem] = []
    declared = {
        identifier: assumption
        for merged in context.declarations.values()
        for identifier, assumption in merged.assumptions.items()
    }
    for identifier, assumption in sorted(declared.items()):
        scope = context.scopes.get(identifier, [])
        if not scope:
            found.append(
                _problem(
                    RequirementProblemKind.PHANTOM_ASSUMPTION,
                    VerificationStatus.FAIL,
                    f'Assumption "{identifier}" was declared but no atom depends on it.',
                    assumption_id=identifier,
                )
            )
            continue
        if require_alternatives and not assumption.alternatives:
            found.append(
                _problem(
                    RequirementProblemKind.NO_ALTERNATIVES,
                    VerificationStatus.FAIL,
                    f'Assumption "{identifier}" names no alternative, so nobody can tell what else '
                    "would also have satisfied the request.",
                    assumption_id=identifier,
                )
            )
        question = context.frozen.catalog.question(assumption.resolves)
        if question is None:
            found.append(
                _problem(
                    RequirementProblemKind.UNKNOWN_TARGET,
                    VerificationStatus.FAIL,
                    f'Assumption "{identifier}" resolves "{assumption.resolves}", which is not an '
                    "open question of the frozen catalog.",
                    assumption_id=identifier,
                )
            )
        elif question.policy is QuestionPolicy.MUST_ASK:
            found.extend(_approval_problems(identifier, assumption, scope, approvals))
    return found


def _approval_problems(
    identifier: str,
    assumption: AssumptionDeclaration,
    scope: list[tuple[str, str]],
    approvals: Mapping[str, ApprovedAssumption],
) -> list[RequirementProblem]:
    approved = approvals.get(identifier)
    if approved is None:
        return [
            _problem(
                RequirementProblemKind.UNAPPROVED_ASSUMPTION,
                VerificationStatus.FAIL,
                f'Assumption "{identifier}" settles a question that must be asked, and nobody '
                "approved it.",
                assumption_id=identifier,
            )
        ]
    if approved.text_sha256 == assumption_digest(
        assumption.text, assumption.alternatives
    ) and approved.scope_sha256 == scope_digest(scope):
        return []
    return [
        _problem(
            RequirementProblemKind.APPROVAL_STALE,
            VerificationStatus.FAIL,
            f'The approval of assumption "{identifier}" by {approved.approved_by} was for '
            "different text or for different atoms depending on it.",
            assumption_id=identifier,
        )
    ]


def scope_digest(scope: Sequence[tuple[str, str]]) -> str:
    """The digest an approval of an assumption is bound to: the atoms that depend on it."""

    return canonical_hash(sorted(scope))


def _problem(
    kind: RequirementProblemKind,
    status: VerificationStatus,
    detail: str,
    *,
    path: str | None = None,
    atom_id: str | None = None,
    requirement_id: str | None = None,
    assumption_id: str | None = None,
    run_id: str | None = None,
    tool_call_id: str | None = None,
    writer: DefectWriter | None = None,
) -> RequirementProblem:
    return RequirementProblem(
        kind=kind,
        status=status,
        detail=detail,
        path=path,
        atom_id=atom_id,
        requirement_id=requirement_id,
        assumption_id=assumption_id,
        run_id=run_id,
        tool_call_id=tool_call_id,
        writer=writer,
    )


def _result(atom: Atom, support: list[str], status: VerificationStatus) -> AtomResult:
    return AtomResult(
        atom_id=atom.atom_id, text=atom.text[:_TEXT_CLIP], support=list(support), status=status
    )


def _meet(statuses: Iterable[VerificationStatus]) -> VerificationStatus:
    values = list(statuses)
    if VerificationStatus.FAIL in values:
        return VerificationStatus.FAIL
    if VerificationStatus.UNKNOWN in values:
        return VerificationStatus.UNKNOWN
    return VerificationStatus.PASS


def _report(
    run_id: str, context: _Context, checks: list[ArtifactCheck], no_journal: bool
) -> RequirementReport:
    verdict = _meet([item.status for item in checks] + [item.status for item in context.problems])
    listed = context.problems[:MAX_PROBLEMS]
    not_examined = []
    if no_journal:
        not_examined.append("The run root has no tool-result journal, so no declaration was read.")
    not_examined.append(
        "Whether an atom satisfies a requirement is tested only where the host registered a "
        "predicate; the declarations are the agent's claims, never validated knowledge of why."
    )
    return RequirementReport(
        run_id=run_id,
        catalog_digest=context.frozen.digest,
        frozen_at=context.frozen.frozen_at,
        verdict=verdict,
        ok=verdict is VerificationStatus.PASS,
        artifacts=checks,
        coverage={
            item.id: context.coverage.get(item.id, 0)
            for item in context.frozen.catalog.requirements
        },
        assumption_scope={name: len(scope) for name, scope in sorted(context.scopes.items())},
        problems=listed,
        problems_omitted=len(context.problems) - len(listed),
        not_examined=not_examined,
        summary=_summary(run_id, verdict, checks, context.problems),
    )


def _summary(
    run_id: str,
    verdict: VerificationStatus,
    checks: list[ArtifactCheck],
    problems: list[RequirementProblem],
) -> str:
    atoms = sum(item.atoms for item in checks)
    declared = sum(item.declared for item in checks)
    failed = sum(1 for item in problems if item.status is VerificationStatus.FAIL)
    undecided = sum(1 for item in problems if item.status is VerificationStatus.UNKNOWN)
    return (
        f'Run "{run_id}": {verdict.value}. {declared} of {atoms} atom(s) in {len(checks)} '
        f"artifact(s) were accounted for; {failed} violation(s) and {undecided} check(s) that "
        "could not decide."
    )


def discover_open_questions(report: RequirementReport) -> list[ProposedItem]:
    """Propose an open question for each atom that nothing in the request accounts for.

    An atom declared to serve nothing, or never declared, is a choice nobody asked for. Each is
    offered as a question for the next catalog; a person decides whether it is a requirement, an
    assumption to declare, or something to remove.
    """

    seen: set[str] = set()
    found: list[ProposedItem] = []
    for artifact in report.artifacts:
        for result in artifact.results:
            if result.support not in ([], [NO_SUPPORT]) or result.text in seen:
                continue
            seen.add(result.text)
            found.append(
                ProposedItem(
                    id=f"d{len(found) + 1}",
                    kind="question",
                    text=(
                        f'"{result.text}" ({artifact.path} {result.atom_id}) is in the output but '
                        "nothing in the request asks for it: is it a requirement, a choice to "
                        "declare, or something to remove?"
                    ),
                    source=SourceKind.DISCOVERED,
                    gap_class="undeclared-choice",
                )
            )
            if len(found) == MAX_DISCOVERED:
                return found
    return found
