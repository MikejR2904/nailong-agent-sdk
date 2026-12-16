# Copyright (c) 2026 David Michael Indraputra

"""Check that what an agent declared before each consequential call agrees with the record.

A decision declares a goal, the observations relied on, a conclusion, the call to be made and its
expected effect. Five relations are tested, each pass, fail or unknown: the cited observations
exist and came before the declaration (R1); the call that ran is the one declared (R2); the
conclusion follows from the observations under a host-registered check (R3); the call ended the
way the declaration expected (R4); and a changed conclusion cites the revision and an observation
made after the one it replaces (R5). Nothing here runs a model, and the agent's reasoning is not
recorded: a pass says the declaration and the record are consistent, not why the agent acted.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from pydantic import Field

from ..agent.verification import VerificationStatus
from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash
from ..memory.context_projection import FileToolResultJournal
from ..tools.decision_declaration import (
    DECISION_DIFFERS,
    DECISION_NOT_DECLARED,
    DECLARE_DECISION_TOOL,
    DecisionConclusion,
    DecisionDeclaration,
    DeclarationBook,
    PairingKind,
    action_matches,
    describe_action,
    requires_declaration,
)
from ..tools.policy import SideEffectClass
from ..tools.registry import HarnessToolRegistry
from ..tools.requirement_support import (
    FrozenCatalog,
    QuestionPolicy,
    assumption_digest,
    load_frozen_catalog,
)
from .attribute_lineage import _entries, _Entry
from .decision_records import decision_requirement_events
from .reasoning_trace import MAX_REFS_PER_REPORT, ReasoningLookup, ReasoningRef
from .requirement_trace import ApprovedAssumption, _handle_text, _meet

DECISION_SCHEMA_VERSION = "agent-sdk-decision-trace-v1"
MAX_PROBLEMS = 200
MAX_LISTED_DECISIONS = 200

type SupportCheck = Callable[[Sequence[str], DecisionConclusion], bool]
type EffectCheck = Callable[[str], bool]


class DecisionProblemKind(StrEnum):
    NO_BASIS = "no-basis"
    BASIS_MISSING = "basis-missing"
    BASIS_NOT_BEFORE = "basis-not-before"
    UNDECLARED_CALL = "undeclared-call"
    EXECUTED_DIFFERS = "executed-differs-from-declared"
    UNEXECUTED = "declared-never-executed"
    NO_SUPPORT_CHECK = "no-support-check"
    SUPPORT_FAILED = "support-failed"
    NO_EFFECT_CHECK = "no-effect-check"
    EXPECTATION_VIOLATED = "expectation-violated"
    CHECK_ERRORED = "check-errored"
    UNREVISED_CONTRADICTION = "unrevised-contradiction"
    REVISES_UNKNOWN = "revises-unknown"
    REVISION_NOT_GROUNDED = "revision-not-grounded"
    NO_CATALOG = "no-catalog"
    UNKNOWN_REQUIREMENT = "unknown-requirement"
    UNKNOWN_QUESTION = "unknown-question"
    UNAPPROVED_ASSUMPTION = "unapproved-assumption"
    APPROVAL_STALE = "approval-stale"
    NO_ALTERNATIVES = "no-alternatives"


class DecisionProblem(StrictModel):
    kind: DecisionProblemKind
    status: VerificationStatus
    detail: str
    decision_id: str | None = None
    tool_call_id: str | None = None
    position: int | None = Field(default=None, ge=1)
    reasoning: ReasoningRef | None = None


class DecisionResult(StrictModel):
    decision_id: str
    goal: str
    subject: str
    tool: str
    declared_position: int = Field(ge=1)
    declared_call_id: str | None = None
    tool_call_id: str | None = None
    status: VerificationStatus
    declared_reasoning: ReasoningRef | None = None
    executed_reasoning: ReasoningRef | None = None


class DecisionReport(StrictModel):
    schema_version: str = DECISION_SCHEMA_VERSION
    run_id: str
    required_from: str | None = None
    required_from_source: str
    verdict: VerificationStatus
    ok: bool
    declared: int = Field(ge=0)
    calls_examined: int = Field(ge=0)
    undeclared: int = Field(ge=0)
    decisions: list[DecisionResult] = Field(default_factory=list)
    decisions_omitted: int = Field(default=0, ge=0)
    problems: list[DecisionProblem] = Field(default_factory=list)
    problems_omitted: int = Field(default=0, ge=0)
    not_examined: list[str] = Field(default_factory=list)
    summary: str


@dataclass
class _Declared:
    declaration: DecisionDeclaration
    position: int
    call_id: str
    matched: _Entry | None = None
    problems: list[DecisionProblem] = field(default_factory=list)


def verify_decisions(
    run_root: Path,
    run_id: str,
    *,
    required_from: SideEffectClass | None = None,
    side_effects: Mapping[str, SideEffectClass] | None = None,
    support_checks: Mapping[str, SupportCheck] | None = None,
    effect_checks: Mapping[str, EffectCheck] | None = None,
    target_arguments: Mapping[str, Sequence[str]] | None = None,
    workspace: Path | None = None,
    approvals: Mapping[str, ApprovedAssumption] | None = None,
    with_reasoning: bool = True,
    require_alternatives: bool = False,
) -> DecisionReport:
    """Check a run's declared decisions against its journal, reading only.

    ``required_from`` is the lowest side-effect class whose calls need a declaration; when it is
    not given it is read from the run's ``decisions.required`` ledger event, and without one no
    call is required to be declared and only the declarations made are checked.

    With ``workspace`` the requirements a decision serves and the assumptions it makes are checked
    against the catalog frozen for the run: a requirement or question the catalog lacks fails, and
    an assumption that settles a must-ask question needs an approval in ``approvals`` bound to its
    text and to the decision. Without a catalog those links are undetermined.

    With ``with_reasoning`` each problem, and each decision with the call that declared it and the
    call that carried it out, carries the reasoning recorded for those turns (at most
    ``MAX_REFS_PER_REPORT`` in all, failing items first). It shows what the agent said it was
    doing and enters no verdict.
    """

    if not (run_root / ".agent-tool-results").is_dir():
        raise ValueError(
            f'"{run_root}" holds no .agent-tool-results directory: pass the run root of the '
            "service that ran the agent."
        )
    journal = FileToolResultJournal(run_root, read_only=True)
    entries = _entries(journal, run_id)
    handles = {
        entry.handle: (run, entry.position)
        for run in journal.run_ids()
        for entry in _entries(journal, run)
    }
    tier, source = _tier(run_root, run_id, required_from)
    defaults = HarnessToolRegistry.default_tools()
    effects = {tool.name: tool.side_effect for tool in defaults}
    effects.update(side_effects or {})
    targets = {tool.name: tool.target_arguments for tool in defaults}
    targets.update({name: tuple(value) for name, value in (target_arguments or {}).items()})
    walk = _Walk(
        run_id=run_id,
        tier=tier,
        effects=effects,
        targets=targets,
        handles=handles,
        text=lambda handle: _handle_text(journal, handle),
        support_checks=support_checks or {},
        effect_checks=effect_checks or {},
        catalog=_catalog(workspace, run_id),
        approvals=approvals or {},
        require_alternatives=require_alternatives,
    )
    for entry in entries:
        walk.visit(entry)
    walk.finish()
    report = walk.report(source)
    return _with_reasoning(report, run_root, run_id) if with_reasoning else report


def _with_reasoning(report: DecisionReport, run_root: Path, run_id: str) -> DecisionReport:
    lookup = ReasoningLookup(run_root)
    budget = MAX_REFS_PER_REPORT
    problems: list[DecisionProblem] = []
    for item in report.problems:
        ref = None
        if budget > 0 and item.tool_call_id is not None:
            ref = lookup.for_call(run_id, item.tool_call_id, [x for x in (item.decision_id,) if x])
            budget -= ref is not None
        problems.append(item if ref is None else item.model_copy(update={"reasoning": ref}))
    decisions: list[DecisionResult] = list(report.decisions)
    order = sorted(
        range(len(decisions)),
        key=lambda index: (decisions[index].status is VerificationStatus.PASS, index),
    )
    for index in order:
        result = decisions[index]
        terms = [x for x in (result.decision_id, result.tool, result.subject) if x]
        declared = executed = None
        if budget > 0:
            declared = lookup.for_call(run_id, result.declared_call_id, terms)
            budget -= declared is not None
        if budget > 0 and result.tool_call_id != result.declared_call_id:
            executed = lookup.for_call(run_id, result.tool_call_id, terms)
            budget -= executed is not None
        if declared is not None or executed is not None:
            decisions[index] = result.model_copy(
                update={"declared_reasoning": declared, "executed_reasoning": executed}
            )
    notes = list(report.not_examined)
    if lookup.cited:
        notes.append(
            "Reasoning attached to a problem or a decision is what the provider reported for the "
            "turn that issued the call; it shows what the agent said it was doing and enters no "
            f"verdict. At most {MAX_REFS_PER_REPORT} are attached to a report."
        )
    return report.model_copy(
        update={"problems": problems, "decisions": decisions, "not_examined": notes}
    )


@dataclass
class _Walk:
    run_id: str
    tier: SideEffectClass | None
    effects: Mapping[str, SideEffectClass]
    targets: Mapping[str, tuple[str, ...]]
    handles: Mapping[str, tuple[str, int]]
    text: Callable[[str], str | None]
    support_checks: Mapping[str, SupportCheck]
    effect_checks: Mapping[str, EffectCheck]
    catalog: FrozenCatalog | None = None
    approvals: Mapping[str, ApprovedAssumption] = field(default_factory=dict)
    require_alternatives: bool = False
    book: DeclarationBook = field(default_factory=DeclarationBook)
    declared: dict[str, _Declared] = field(default_factory=dict)
    problems: list[DecisionProblem] = field(default_factory=list)
    calls: int = 0
    undeclared: int = 0
    unknown_tools: set[str] = field(default_factory=set)

    def visit(self, entry: _Entry) -> None:
        if entry.tool == DECLARE_DECISION_TOOL:
            self._declare(entry)
            return
        effect = self.effects.get(entry.tool)
        if effect is None:
            self.unknown_tools.add(entry.tool)
            return
        if self._refused(entry):
            return
        if requires_declaration(effect, self.tier):
            self.calls += 1
            self._pair(entry, effect)
            return
        match = next(
            (
                item
                for item in self.book.unused()
                if action_matches(
                    item.action,
                    entry.tool,
                    entry.arguments,
                    effect,
                    self.targets.get(entry.tool, ()),
                )
            ),
            None,
        )
        if match is not None:
            self.calls += 1
            self.book.pair(entry.tool, entry.arguments, effect, self.targets.get(entry.tool, ()))
            self._matched(match.id, entry)

    def _declare(self, entry: _Entry) -> None:
        if not entry.succeeded:
            return
        try:
            declaration = DecisionDeclaration.model_validate(entry.arguments)
            self.book.declare(declaration)
        except ValueError:
            return
        self.declared[declaration.id] = _Declared(declaration, entry.position, entry.call_id)
        self._check_basis(self.declared[declaration.id])
        self._check_revision(self.declared[declaration.id])
        self._check_links(self.declared[declaration.id])

    @staticmethod
    def _refused(entry: _Entry) -> bool:
        failure = entry.result.get("failure")
        code = failure.get("code") if isinstance(failure, dict) else None
        return code in {DECISION_NOT_DECLARED, DECISION_DIFFERS}

    def _pair(self, entry: _Entry, effect: SideEffectClass) -> None:
        pairing = self.book.pair(
            entry.tool, entry.arguments, effect, self.targets.get(entry.tool, ())
        )
        if pairing.kind is PairingKind.MATCHED and pairing.declaration is not None:
            self._matched(pairing.declaration.id, entry)
            return
        self.undeclared += 1
        executed = describe_action(entry.tool, entry.arguments)
        if pairing.declaration is None:
            self._add(
                DecisionProblemKind.UNDECLARED_CALL,
                VerificationStatus.FAIL,
                f"Call {executed} ran with no decision declared for it.",
                tool_call_id=entry.call_id,
                position=entry.position,
            )
            return
        declared = pairing.declaration
        self._add(
            DecisionProblemKind.EXECUTED_DIFFERS,
            VerificationStatus.FAIL,
            f'Decision "{declared.id}" declared '
            f"{describe_action(declared.action.tool, declared.action.arguments)} but "
            f"{executed} ran.",
            decision_id=declared.id,
            tool_call_id=entry.call_id,
            position=entry.position,
        )

    def _matched(self, decision_id: str, entry: _Entry) -> None:
        item = self.declared[decision_id]
        item.matched = entry
        self._check_support(item)
        self._check_effect(item, entry)

    def _check_basis(self, item: _Declared) -> None:
        declaration = item.declaration
        if not declaration.basis:
            self._add(
                DecisionProblemKind.NO_BASIS,
                VerificationStatus.UNKNOWN,
                f'Decision "{declaration.id}" cites no observation, so its conclusion rests on '
                "nothing the record can show.",
                item,
            )
        for handle in declaration.basis:
            known = self.handles.get(handle)
            if known is None:
                self._add(
                    DecisionProblemKind.BASIS_MISSING,
                    VerificationStatus.FAIL,
                    f'Decision "{declaration.id}" cites handle "{handle}", which no run recorded.',
                    item,
                )
            elif known[0] == self.run_id and known[1] >= item.position:
                self._add(
                    DecisionProblemKind.BASIS_NOT_BEFORE,
                    VerificationStatus.FAIL,
                    f'Decision "{declaration.id}" cites handle "{handle}", recorded at or after '
                    "the declaration.",
                    item,
                )

    def _check_links(self, item: _Declared) -> None:
        declaration = item.declaration
        if not declaration.serves and not declaration.assumes:
            return
        if self.catalog is None:
            self._add(
                DecisionProblemKind.NO_CATALOG,
                VerificationStatus.UNKNOWN,
                f'Decision "{declaration.id}" names requirements or assumptions, but no catalog '
                "was frozen for the run or no workspace was given, so they cannot be checked.",
                item,
            )
            return
        catalog = self.catalog.catalog
        for requirement in declaration.serves:
            if catalog.requirement(requirement) is None:
                self._add(
                    DecisionProblemKind.UNKNOWN_REQUIREMENT,
                    VerificationStatus.FAIL,
                    f'Decision "{declaration.id}" serves "{requirement}", which is not a '
                    "requirement of the frozen catalog.",
                    item,
                )
        for assumption in declaration.assumes:
            if self.require_alternatives and not assumption.alternatives:
                self._add(
                    DecisionProblemKind.NO_ALTERNATIVES,
                    VerificationStatus.FAIL,
                    f'Assumption "{assumption.id}" of decision "{declaration.id}" names no '
                    "alternative, so nobody can tell what else would also have satisfied it.",
                    item,
                )
            question = catalog.question(assumption.resolves)
            if question is None:
                self._add(
                    DecisionProblemKind.UNKNOWN_QUESTION,
                    VerificationStatus.FAIL,
                    f'Assumption "{assumption.id}" of decision "{declaration.id}" resolves '
                    f'"{assumption.resolves}", which is not an open question of the catalog.',
                    item,
                )
                continue
            if question.policy is not QuestionPolicy.MUST_ASK:
                continue
            approved = self.approvals.get(assumption.id)
            if approved is None:
                self._add(
                    DecisionProblemKind.UNAPPROVED_ASSUMPTION,
                    VerificationStatus.FAIL,
                    f'Assumption "{assumption.id}" of decision "{declaration.id}" settles the '
                    f'must-ask question "{question.id}" and nobody approved it.',
                    item,
                )
            elif approved.text_sha256 != assumption_digest(
                assumption.text, assumption.alternatives
            ) or approved.scope_sha256 != decision_scope_digest(declaration.id):
                self._add(
                    DecisionProblemKind.APPROVAL_STALE,
                    VerificationStatus.FAIL,
                    f'The approval of assumption "{assumption.id}" by {approved.approved_by} was '
                    f'for different text or for another decision than "{declaration.id}".',
                    item,
                )

    def _check_support(self, item: _Declared) -> None:
        declaration = item.declaration
        if not declaration.basis:
            return
        check_id = declaration.conclusion.check
        if check_id is None or check_id not in self.support_checks:
            named = "names no check" if check_id is None else f'names "{check_id}", not registered'
            self._add(
                DecisionProblemKind.NO_SUPPORT_CHECK,
                VerificationStatus.UNKNOWN,
                f'The conclusion of decision "{declaration.id}" {named}, so whether the '
                "observations support it cannot be tested.",
                item,
            )
            return
        texts = [text for handle in declaration.basis if (text := self.text(handle)) is not None]
        try:
            holds = self.support_checks[check_id](texts, declaration.conclusion)
        except Exception as error:
            self._add(
                DecisionProblemKind.CHECK_ERRORED,
                VerificationStatus.UNKNOWN,
                f'Support check "{check_id}" raised {type(error).__name__}: {error}',
                item,
            )
            return
        if not holds:
            self._add(
                DecisionProblemKind.SUPPORT_FAILED,
                VerificationStatus.FAIL,
                f'The observations cited by decision "{declaration.id}" do not support '
                f'"{declaration.conclusion.subject}" = "{declaration.conclusion.value}" under '
                f'check "{check_id}".',
                item,
            )

    def _check_effect(self, item: _Declared, entry: _Entry) -> None:
        declaration = item.declaration
        actual = "succeeded" if entry.succeeded else "failed"
        if actual != declaration.expect.status:
            self._add(
                DecisionProblemKind.EXPECTATION_VIOLATED,
                VerificationStatus.FAIL,
                f'Decision "{declaration.id}" expected the call to end {declaration.expect.status} '
                f"but it {actual}.",
                item,
            )
            return
        check_id = declaration.expect.check
        if check_id is None:
            return
        if check_id not in self.effect_checks:
            self._add(
                DecisionProblemKind.NO_EFFECT_CHECK,
                VerificationStatus.UNKNOWN,
                f'Decision "{declaration.id}" expects an effect under check "{check_id}", which '
                "is not registered.",
                item,
            )
            return
        try:
            holds = self.effect_checks[check_id](
                json.dumps(entry.result, sort_keys=True, default=str)
            )
        except Exception as error:
            self._add(
                DecisionProblemKind.CHECK_ERRORED,
                VerificationStatus.UNKNOWN,
                f'Effect check "{check_id}" raised {type(error).__name__}: {error}',
                item,
            )
            return
        if not holds:
            self._add(
                DecisionProblemKind.EXPECTATION_VIOLATED,
                VerificationStatus.FAIL,
                f'The result of call "{entry.call_id}" fails effect check "{check_id}" that '
                f'decision "{declaration.id}" expected to hold.',
                item,
            )

    def _check_revision(self, item: _Declared) -> None:
        declaration = item.declaration
        subject = declaration.conclusion.subject
        earlier = [
            other
            for other in self.declared.values()
            if other is not item
            and other.position < item.position
            and other.declaration.conclusion.subject == subject
        ]
        if declaration.revises is not None:
            target = next((o for o in earlier if o.declaration.id == declaration.revises), None)
            if target is None:
                self._add(
                    DecisionProblemKind.REVISES_UNKNOWN,
                    VerificationStatus.FAIL,
                    f'Decision "{declaration.id}" revises "{declaration.revises}", which is not '
                    f'an earlier decision about "{subject}".',
                    item,
                )
                return
            if not self._fresh(declaration, target):
                self._add(
                    DecisionProblemKind.REVISION_NOT_GROUNDED,
                    VerificationStatus.FAIL,
                    f'Decision "{declaration.id}" revises "{target.declaration.id}" but cites no '
                    "observation recorded after it.",
                    item,
                )
            return
        if not earlier:
            return
        latest = max(earlier, key=lambda other: other.position)
        if latest.declaration.conclusion.value != declaration.conclusion.value:
            self._add(
                DecisionProblemKind.UNREVISED_CONTRADICTION,
                VerificationStatus.FAIL,
                f'Decision "{declaration.id}" concludes "{subject}" = '
                f'"{declaration.conclusion.value}" after decision "{latest.declaration.id}" '
                f'concluded "{latest.declaration.conclusion.value}", and does not revise it.',
                item,
            )

    def _fresh(self, declaration: DecisionDeclaration, target: _Declared) -> bool:
        for handle in declaration.basis:
            known = self.handles.get(handle)
            if known is not None and known[0] == self.run_id and known[1] > target.position:
                return True
        return False

    def finish(self) -> None:
        for declaration in self.book.unused():
            item = self.declared[declaration.id]
            self._add(
                DecisionProblemKind.UNEXECUTED,
                VerificationStatus.UNKNOWN,
                f'Decision "{declaration.id}" declared '
                f"{describe_action(declaration.action.tool, declaration.action.arguments)}, which "
                "no call fulfilled.",
                item,
            )

    def _add(
        self,
        kind: DecisionProblemKind,
        status: VerificationStatus,
        detail: str,
        item: _Declared | None = None,
        *,
        decision_id: str | None = None,
        tool_call_id: str | None = None,
        position: int | None = None,
    ) -> None:
        problem = DecisionProblem(
            kind=kind,
            status=status,
            detail=detail,
            decision_id=decision_id or (item.declaration.id if item else None),
            tool_call_id=tool_call_id or (item.call_id if item else None),
            position=position or (item.position if item else None),
        )
        self.problems.append(problem)
        if item is not None:
            item.problems.append(problem)

    def report(self, source: str) -> DecisionReport:
        results = [
            DecisionResult(
                decision_id=item.declaration.id,
                goal=item.declaration.goal,
                subject=item.declaration.conclusion.subject,
                tool=item.declaration.action.tool,
                declared_position=item.position,
                declared_call_id=item.call_id,
                tool_call_id=item.matched.call_id if item.matched else None,
                status=_meet(problem.status for problem in item.problems),
            )
            for item in self.declared.values()
        ]
        examined = len(results) + self.undeclared
        statuses = [problem.status for problem in self.problems]
        verdict = _meet(statuses)
        if examined == 0:
            verdict = VerificationStatus.UNKNOWN
        shown = self.problems[:MAX_PROBLEMS]
        return DecisionReport(
            run_id=self.run_id,
            required_from=self.tier.value if self.tier else None,
            required_from_source=source,
            verdict=verdict,
            ok=verdict is VerificationStatus.PASS,
            declared=len(results),
            calls_examined=self.calls,
            undeclared=self.undeclared,
            decisions=results[:MAX_LISTED_DECISIONS],
            decisions_omitted=max(0, len(results) - MAX_LISTED_DECISIONS),
            problems=shown,
            problems_omitted=len(self.problems) - len(shown),
            not_examined=self._not_examined(),
            summary=self._summary(verdict, len(results), examined),
        )

    def _not_examined(self) -> list[str]:
        notes = [
            "Why the agent chose the declared action: a consistent declaration shows agreement "
            "with the record, not the cause, and reasoning attached to a finding is what the "
            "provider reported, not a premise of any check.",
            "Whether a cited observation was in the model's context when it decided: the record "
            "does not say which handles the model saw.",
        ]
        if self.unknown_tools:
            notes.append(
                f"Calls to tools with no known side-effect class, skipped: "
                f"{sorted(self.unknown_tools)}."
            )
        return notes

    def _summary(self, verdict: VerificationStatus, declared: int, examined: int) -> str:
        if examined == 0:
            return (
                f'Run "{self.run_id}": unknown. No decision was declared and no call needed one, '
                "so there was nothing to check."
            )
        counts = {status: 0 for status in VerificationStatus}
        for problem in self.problems:
            counts[problem.status] += 1
        return (
            f'Run "{self.run_id}": {verdict.value}. {declared} decision(s) declared, '
            f"{self.calls} call(s) paired or required, {self.undeclared} undeclared; "
            f"{counts[VerificationStatus.FAIL]} violation(s) and "
            f"{counts[VerificationStatus.UNKNOWN]} untestable item(s)."
        )


def _tier(
    run_root: Path, run_id: str, given: SideEffectClass | None
) -> tuple[SideEffectClass | None, str]:
    if given is not None:
        return given, "argument"
    events = decision_requirement_events(run_root, run_id)
    if events:
        value = str(events[0].get("required_from"))
        try:
            return SideEffectClass(value), "ledger"
        except ValueError:
            return None, f"ledger event holds an unknown class {value!r}"
    return None, "none"


def decision_scope_digest(decision_id: str) -> str:
    """The digest an approval of a decision's assumption is bound to: the decision it serves."""

    return canonical_hash({"decision": decision_id})


def _catalog(workspace: Path | None, run_id: str) -> FrozenCatalog | None:
    if workspace is None:
        return None
    try:
        return load_frozen_catalog(workspace, run_id)
    except ValueError:
        return None
