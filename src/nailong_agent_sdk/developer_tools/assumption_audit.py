# Copyright (c) 2026 David Michael Indraputra

"""Find the choices a run made that its agent did not declare, and compare the two.

An agent declares the assumptions it knows it made. Declarations are self-report, and a model's
account of its own work is not reliable, so a second account is taken from outside: a panel of
extractors reads what the run wrote and lists the choices it sees that the request does not
state. One extractor is deterministic and finds values in the output that appear in nothing the
agent was given; the others are models the host supplies as a function from a prompt to text. The
panel's candidates are grouped, and a group several extractors agree on is a likely assumption.
Each is compared with the declared assumptions: the share of the panel's consensus that the agent
declared is a recall, with an interval, and the rest are listed with the atom they sit in and,
when that atom claims to serve a requirement, which one, since a choice presented as a requirement
is the hardest to see.

Nothing here decides that a candidate is a real assumption: a value the agent computed from its
inputs also appears in no input. The result is a list for a person to settle, which
``proposals_from_audit`` turns into open questions for the next catalog. The match between a
candidate and a declaration is by shared words or a shared literal, so a paraphrase can be missed.
"""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Literal, Protocol

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.proportions import wilson_interval
from ..memory.context_projection import FileToolResultJournal
from ..tools.artifacts import ArtifactStore
from ..tools.decision_declaration import DECLARE_DECISION_TOOL, DecisionDeclaration
from ..tools.requirement_proposal import ProposedItem
from ..tools.requirement_support import (
    NO_SUPPORT,
    Atom,
    SourceKind,
    load_frozen_catalog,
    segment,
)
from .assumption_match import (
    Coverage,
    Features,
    MatchThresholds,
    cluster,
    judge,
    tokens,
)
from .attribute_lineage import _entries
from .requirement_trace import _declaration_of
from .typed_values import (
    TypedValue,
    ValueClosure,
    ValueKind,
    closure_of,
    extract_values,
    slot_of,
)

AUDIT_SCHEMA_VERSION = "agent-sdk-assumption-audit-v1"
MAX_PROMPT_ATOMS = 200
MAX_ATOM_PROMPT_CHARS = 300
MAX_LISTED = 100
_NUMERIC = frozenset({ValueKind.NUMBER, ValueKind.MONEY, ValueKind.PERCENT})
_KIND_WORDS = {
    ValueKind.NUMBER: "number",
    ValueKind.MONEY: "amount of money",
    ValueKind.PERCENT: "percentage",
    ValueKind.DATE: "date",
    ValueKind.URL: "URL",
    ValueKind.EMAIL: "email address",
    ValueKind.TEXT: "quoted text",
}


class DeclaredAssumption(StrictModel):
    """An assumption the agent declared, from either declaration tool."""

    id: str
    resolves: str
    text: str
    alternatives: list[str] = Field(default_factory=list)
    consequence: str | None = None
    source: Literal["support", "decision"]
    artifact_id: str | None = None
    decision_id: str | None = None
    atoms: list[str] = Field(default_factory=list)


def declared_assumptions(run_root: Path, run_id: str | None = None) -> list[DeclaredAssumption]:
    """The assumptions declared in a run root's tool-result journal, reading only."""

    if not (Path(run_root) / ".agent-tool-results").is_dir():
        return []
    journal = FileToolResultJournal(Path(run_root), read_only=True)
    found: list[DeclaredAssumption] = []
    for run in [run_id] if run_id is not None else journal.run_ids():
        for entry in _entries(journal, run):
            support = _declaration_of(entry)
            if support is not None:
                for assumption in support.assumptions:
                    found.append(
                        DeclaredAssumption(
                            id=assumption.id,
                            resolves=assumption.resolves,
                            text=assumption.text,
                            alternatives=list(assumption.alternatives),
                            consequence=assumption.consequence,
                            source="support",
                            artifact_id=support.artifact_id,
                            atoms=[
                                item.atom
                                for item in support.entries
                                if assumption.id in item.support
                            ],
                        )
                    )
            elif entry.tool == DECLARE_DECISION_TOOL and entry.succeeded:
                try:
                    decision = DecisionDeclaration.model_validate(entry.arguments)
                except ValueError:
                    continue
                for chosen in decision.assumes:
                    found.append(
                        DeclaredAssumption(
                            id=chosen.id,
                            resolves=chosen.resolves,
                            text=chosen.text,
                            alternatives=list(chosen.alternatives),
                            consequence=chosen.consequence,
                            source="decision",
                            decision_id=decision.id,
                        )
                    )
    return found


class Candidate(StrictModel):
    """A choice one extractor says the output makes that the request does not state."""

    statement: str = Field(min_length=1, max_length=2_000)
    extractor: str
    kind: Literal["literal", "model", "structure", "reasoning"]
    atom: str | None = None
    literal: str | None = None
    canonical: str | None = None
    slot: str | None = None
    alternatives: list[str] = Field(default_factory=list)


class Extractor(Protocol):
    name: str

    def extract(
        self, request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]
    ) -> list[Candidate]: ...


class RuleExtractor:
    """Finds values in the output that appear in nothing the agent was given.

    It reads dates, URLs, email addresses and quoted strings, and with ``include_numbers`` amounts
    of money, percentages and numbers, as typed values: a value is given when the request or any
    text passed as given holds the same value however it is written (``$1,200`` and ``1200 USD``,
    ``March 3, 2026`` and ``2026-03-03``). A number that is not given is also asked whether it is a
    sum, difference, product, ratio, percentage or mean of given numbers, so a total the agent
    worked out is not listed; numbers it explained this way can in turn explain others.
    """

    def __init__(
        self, *, name: str = "rules", include_numbers: bool = False, family: str | None = None
    ) -> None:
        self.name = name
        self.family = family or name
        self._numbers = include_numbers

    def extract(
        self, request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]
    ) -> list[Candidate]:
        pieces = [request_text, *given]
        text = "\n".join(pieces)
        haystack = text.lower()
        compact = haystack.replace(",", "")
        known_values = extract_values(text, numbers=True)
        known = {item.key for item in known_values}
        found: list[Candidate] = []
        numeric: list[tuple[str, TypedValue]] = []
        for path, atoms in artifacts.items():
            for atom in atoms:
                where = f"{path}#{atom.atom_id}"
                for value in extract_values(
                    atom.text, slot=slot_of(atom.atom_id), numbers=self._numbers
                ):
                    if value.kind in _NUMERIC:
                        if value.key not in known:
                            numeric.append((where, value))
                        continue
                    lowered = value.raw.lower()
                    if value.key in known or lowered in haystack or lowered in compact:
                        continue
                    found.append(self._candidate(where, value))
        counts = [len([line for line in item.splitlines() if line.strip()]) for item in pieces]
        found.extend(
            self._candidate(where, value)
            for where, value in self._unexplained(numeric, known_values, counts)
        )
        return found

    def _candidate(self, where: str, value: TypedValue) -> Candidate:
        slot = f' in "{value.slot}"' if value.slot else ""
        if value.kind in _NUMERIC:
            reason = (
                "appears in neither the request nor anything the agent was given and is not a "
                "sum, difference, product, ratio, percentage or mean of the numbers it was given"
            )
        else:
            reason = "appears in neither the request nor anything the agent was given"
        return Candidate(
            statement=f'The output states {_KIND_WORDS[value.kind]} "{value.raw}"{slot}, which '
            f"{reason}.",
            extractor=self.name,
            kind="literal",
            atom=where,
            literal=value.raw,
            canonical=value.key,
            slot=value.slot,
        )

    @staticmethod
    def _unexplained(
        numeric: list[tuple[str, TypedValue]], given: Sequence[TypedValue], counts: Sequence[int]
    ) -> list[tuple[str, TypedValue]]:
        def explained(closure: ValueClosure, value: TypedValue) -> bool:
            if value.amount is None or value.quantum is None:
                return False
            return closure.explain(Decimal(value.amount), Decimal(value.quantum)) is not None

        if not numeric:
            return []
        closure = closure_of(given, counts)
        first = [(where, value) for where, value in numeric if explained(closure, value)]
        rest = [item for item in numeric if item not in first]
        if first and rest:
            closure = closure_of([*given, *(value for _, value in first)], counts)
            rest = [(where, value) for where, value in rest if not explained(closure, value)]
        return rest


class ModelExtractor:
    """Asks a model, supplied by the host as a function from a prompt to text, for the choices the
    output makes that the request leaves open. Its answer is parsed strictly. ``family`` names what
    the extractor shares with others (the same underlying model), and extractors of one family
    count once toward a consensus."""

    def __init__(self, name: str, ask: Callable[[str], str], *, family: str | None = None) -> None:
        self.name = name
        self.family = family or name
        self._ask = ask

    def prompt(self, request_text: str, artifacts: Mapping[str, list[Atom]]) -> str:
        lines = [
            "List the choices the output below makes that the request does not state: a value, "
            "a name, a format, a default, a tie-break, a link, a tone. Do not list anything the "
            "request asks for. For each, give the atom it is in, a one-sentence statement and one "
            "or more alternatives that would also have satisfied the request.",
            'Answer with a JSON array only: [{"atom": "path#id", "statement": "...", '
            '"alternatives": ["..."]}]. Answer [] if there are none.',
            "",
            "REQUEST:",
            request_text,
            "",
            "OUTPUT ATOMS:",
        ]
        shown = 0
        for path, atoms in artifacts.items():
            for atom in atoms:
                if shown >= MAX_PROMPT_ATOMS:
                    break
                lines.append(f"{path}#{atom.atom_id}: {atom.text[:MAX_ATOM_PROMPT_CHARS]}")
                shown += 1
        return "\n".join(lines)

    def extract(
        self, request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]
    ) -> list[Candidate]:
        answer = self._ask(self.prompt(request_text, artifacts))
        return self.parse(answer)

    def parse(self, answer: str) -> list[Candidate]:
        text = answer.strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
        try:
            value = json.loads(text)
        except ValueError as error:
            raise ValueError(
                f'Extractor "{self.name}" answered something that is not JSON: {error}; '
                f"the answer began {text[:160]!r}."
            ) from error
        if not isinstance(value, list):
            raise ValueError(
                f'Extractor "{self.name}" answered {type(value).__name__}, not a list of choices.'
            )
        found: list[Candidate] = []
        for index, item in enumerate(value):
            if not isinstance(item, dict) or not isinstance(item.get("statement"), str):
                raise ValueError(
                    f'Extractor "{self.name}" item {index} has no "statement" text: {item!r}.'
                )
            options = item.get("alternatives", [])
            if not isinstance(options, list) or not all(
                isinstance(entry, str) for entry in options
            ):
                raise ValueError(
                    f'Extractor "{self.name}" item {index} has "alternatives" that are not a list '
                    "of text."
                )
            atom = item.get("atom")
            found.append(
                Candidate(
                    statement=item["statement"].strip() or "(empty)",
                    extractor=self.name,
                    kind="model",
                    atom=atom if isinstance(atom, str) else None,
                    alternatives=options[:8],
                )
            )
        return found


class PanelCandidate(StrictModel):
    """Candidates from several extractors that say the same thing."""

    statement: str
    found_by: list[str]
    families: list[str] = Field(default_factory=list)
    atoms: list[str] = Field(default_factory=list)
    literal: str | None = None
    canonical: str | None = None
    slot: str | None = None
    alternatives: list[str] = Field(default_factory=list)

    @property
    def independent(self) -> int:
        """How many families of extractor found it, so extractors that share a model count once."""

        return len(set(self.families or self.found_by))


def run_panel(
    extractors: Sequence[Extractor],
    request_text: str,
    artifacts: Mapping[str, list[Atom]],
    given: Sequence[str] = (),
    families: Mapping[str, str] | None = None,
    thresholds: MatchThresholds | None = None,
) -> list[PanelCandidate]:
    """Run each extractor and group what they found by shared value or shared words.

    ``families`` maps an extractor's name to its family and overrides the family the extractor
    declares. The groups do not depend on the order of the extractors or of what each found.
    """

    bars = thresholds or MatchThresholds()
    found: list[tuple[Candidate, str]] = []
    for extractor in extractors:
        family: str = str(
            (families or {}).get(extractor.name) or getattr(extractor, "family", extractor.name)
        )
        found.extend(
            (candidate, family) for candidate in extractor.extract(request_text, artifacts, given)
        )
    found.sort(key=lambda item: _rank(item[0]))
    groups = [
        _merge([found[index] for index in members])
        for members in cluster([_features(item[0]) for item in found], bars)
    ]
    return sorted(groups, key=lambda item: (min(item.atoms, default=""), item.statement))


def _rank(candidate: Candidate) -> tuple[int, str, str, str]:
    order = 0 if candidate.kind in {"literal", "structure"} else 1
    return (order, candidate.extractor, candidate.atom or "", candidate.statement)


def _features(candidate: Candidate) -> Features:
    return Features(
        tokens=tokens(candidate.literal) if candidate.literal else tokens(candidate.statement),
        canonical=candidate.canonical,
        atom=candidate.atom,
        slot=candidate.slot,
        literal=candidate.literal,
    )


def _merge(members: Sequence[tuple[Candidate, str]]) -> PanelCandidate:
    first = members[0][0]
    literals = sorted({item.literal for item, _ in members if item.literal})
    canonicals = sorted({item.canonical for item, _ in members if item.canonical})
    slots = sorted({item.slot for item, _ in members if item.slot})
    return PanelCandidate(
        statement=first.statement,
        found_by=sorted({item.extractor for item, _ in members}),
        families=sorted({family for _, family in members}),
        atoms=sorted({item.atom for item, _ in members if item.atom}),
        literal=literals[0] if literals else None,
        canonical=canonicals[0] if canonicals else None,
        slot=slots[0] if slots else None,
        alternatives=sorted({option for item, _ in members for option in item.alternatives})[:8],
    )


class UndeclaredAssumption(StrictModel):
    """A panel candidate no declaration covers."""

    statement: str
    found_by: list[str]
    independent: int = Field(default=1, ge=1)
    consensus: bool
    atoms: list[str] = Field(default_factory=list)
    literal: str | None = None
    slot: str | None = None
    alternatives: list[str] = Field(default_factory=list)
    claimed_requirements: list[str] = Field(default_factory=list)
    conflicts_with: list[str] = Field(default_factory=list)


class Conflict(StrictModel):
    """A declaration that names the slot a finding sits in but states a different value."""

    assumption_id: str
    slot: str | None = None
    found_value: str
    declared_values: list[str]
    statement: str


class AssumptionAudit(StrictModel):
    schema_version: str = AUDIT_SCHEMA_VERSION
    run_id: str | None = None
    extractors: list[str]
    families: dict[str, str] = Field(default_factory=dict)
    declared: int = Field(ge=0)
    groups: int = Field(ge=0)
    consensus_groups: int = Field(ge=0)
    consensus_covered: int = Field(ge=0)
    agent_recall: float | None = None
    recall_low: float | None = None
    recall_high: float | None = None
    undeclared: list[UndeclaredAssumption] = Field(default_factory=list)
    undeclared_omitted: int = Field(default=0, ge=0)
    conflicts: list[Conflict] = Field(default_factory=list)
    calibration_sha256: str | None = None
    declared_not_found: list[str] = Field(default_factory=list)
    not_examined: list[str] = Field(default_factory=list)
    summary: str


def audit_assumptions(
    declared: Sequence[DeclaredAssumption],
    groups: Sequence[PanelCandidate],
    *,
    extractors: Sequence[str],
    support: Mapping[str, list[str]] | None = None,
    requirement_ids: Collection[str] = (),
    consensus: int = 2,
    threshold: float = 0.5,
    run_id: str | None = None,
    families: Mapping[str, str] | None = None,
    thresholds: MatchThresholds | None = None,
    calibration_sha256: str | None = None,
) -> AssumptionAudit:
    """Compare what the panel found with what the agent declared.

    A group is covered when some declared assumption states its value, or names its slot and
    shares ``thresholds.slot_aligned`` of its words, or shares ``threshold`` of its words (of the
    shorter side), counting the alternatives and the consequence. A declaration that names the
    slot but states a different value of the same kind is a conflict, and does not cover it. A
    group is consensus when at least ``consensus`` independent families of extractor found it, where
    extractors of one family count once. ``support`` maps ``path#atom`` to the
    ids the agent said the atom serves; an uncovered group in an atom that claims a requirement is
    listed with it.
    """

    if consensus < 1 or not 0 < threshold <= 1:
        raise ValueError("consensus must be at least 1 and threshold in (0, 1].")
    known = set(requirement_ids)
    claimed = support or {}
    bars = thresholds or MatchThresholds(coverage=threshold)
    conflicts: list[Conflict] = []
    uncovered: list[UndeclaredAssumption] = []
    covered_consensus = consensus_total = 0
    matched: set[str] = set()
    for group in groups:
        is_consensus = group.independent >= consensus
        consensus_total += is_consensus
        verdicts = [(item, judge(_body(item), _group_features(group), bars)) for item in declared]
        hit = next(
            (item for item, verdict in verdicts if verdict.coverage is Coverage.COVERED), None
        )
        if hit is not None:
            covered_consensus += is_consensus
            matched.add(hit.id)
            continue
        clashing = [
            (item, verdict) for item, verdict in verdicts if verdict.coverage is Coverage.CONFLICT
        ]
        conflicts.extend(
            Conflict(
                assumption_id=item.id,
                slot=group.slot,
                found_value=group.literal or group.canonical or group.statement,
                declared_values=verdict.declared_values,
                statement=group.statement,
            )
            for item, verdict in clashing
        )
        uncovered.append(
            UndeclaredAssumption(
                statement=group.statement,
                found_by=sorted(group.found_by),
                independent=max(1, group.independent),
                consensus=is_consensus,
                atoms=group.atoms,
                literal=group.literal,
                slot=group.slot,
                alternatives=group.alternatives,
                claimed_requirements=sorted(
                    {
                        item
                        for atom in group.atoms
                        for item in claimed.get(atom, [])
                        if item in known and item != NO_SUPPORT
                    }
                ),
                conflicts_with=sorted({item.id for item, _ in clashing}),
            )
        )
    uncovered.sort(key=lambda item: (not item.consensus, -item.independent, item.statement))
    recall = low = high = None
    if consensus_total:
        recall = covered_consensus / consensus_total
        low, high = wilson_interval(covered_consensus, consensus_total)
    shown = uncovered[:MAX_LISTED]
    return AssumptionAudit(
        run_id=run_id,
        extractors=list(extractors),
        families={name: family for name, family in (families or {}).items()},
        declared=len(declared),
        groups=len(groups),
        consensus_groups=consensus_total,
        consensus_covered=covered_consensus,
        agent_recall=recall,
        recall_low=low,
        recall_high=high,
        undeclared=shown,
        undeclared_omitted=len(uncovered) - len(shown),
        conflicts=conflicts,
        calibration_sha256=calibration_sha256,
        declared_not_found=sorted(item.id for item in declared if item.id not in matched),
        not_examined=[
            "Whether a listed choice is a real assumption: a value the agent computed from its "
            "inputs also appears in none of them, and a model extractor can invent one.",
            "Whether an assumption the panel did not find exists: the panel's recall is unknown.",
            "A paraphrase between a candidate and a declaration is matched only by shared "
            "(stemmed) words, and a conflict is a declaration that names the slot and states "
            "another value of the same kind, which may be a value about something else.",
            "A number that follows from the given ones by one step is not listed, and the more "
            "numbers were given the more values some step lands on by chance.",
            "A date written with a slash is not read, since day-first and month-first differ.",
        ],
        summary=_audit_summary(
            len(declared),
            len(groups),
            consensus_total,
            covered_consensus,
            uncovered,
            len(conflicts),
        ),
    )


def _body(declared: DeclaredAssumption) -> str:
    return " ".join([declared.text, *declared.alternatives, declared.consequence or ""])


def _group_features(group: PanelCandidate) -> Features:
    return Features(
        tokens=tokens(group.literal) if group.literal else tokens(group.statement),
        canonical=group.canonical,
        atom=None,
        slot=group.slot,
        literal=group.literal,
    )


def _audit_summary(
    declared: int,
    groups: int,
    consensus: int,
    covered: int,
    uncovered: list[UndeclaredAssumption],
    conflicts: int = 0,
) -> str:
    if not groups:
        return f"The panel found no choice; {declared} assumption(s) were declared."
    share = (
        f"{covered} of {consensus} consensus choice(s) declared" if consensus else "no consensus"
    )
    clash = f" {conflicts} conflict with a declaration." if conflicts else ""
    return (
        f"The panel found {groups} choice(s), {share}; {len(uncovered)} are not covered by any of "
        f"the {declared} declared assumption(s).{clash}"
    )


def audit_run(
    run_root: Path,
    workspace: Path,
    run_id: str,
    extractors: Sequence[Extractor],
    *,
    request_text: str,
    given: Sequence[str] = (),
    requirement_ids: Collection[str] = (),
    consensus: int = 2,
    threshold: float = 0.5,
    with_journal: bool = True,
    with_catalog: bool = True,
    families: Mapping[str, str] | None = None,
    thresholds: MatchThresholds | None = None,
    calibration_sha256: str | None = None,
) -> AssumptionAudit:
    """Audit one run: the latest version of each artifact it wrote against its declarations.

    With ``with_journal`` the results of the run's tool calls count as given, since the agent saw
    them. With ``with_catalog`` the text of each requirement of the run's frozen catalog that came
    from acceptance criteria or that a person approved counts as given, since it states what was
    asked; requirements the agent or a model proposed and nobody approved do not.
    """

    store = ArtifactStore(Path(workspace), read_only=True)
    artifacts: dict[str, list[Atom]] = {}
    latest: dict[str, str] = {}
    for path in store.paths():
        version = store.history(path)[-1]
        atoms = segment(path, store.read_bytes(version.sha256))
        if atoms is not None:
            artifacts[path] = atoms
            latest[version.artifact_id] = path
    seen = list(given)
    if with_catalog:
        frozen = load_frozen_catalog(Path(workspace), run_id)
        if frozen is not None:
            seen.extend(
                item.text
                for item in frozen.catalog.requirements
                if item.approved_by is not None or item.source is SourceKind.ACCEPTANCE_CRITERIA
            )
    support: dict[str, list[str]] = {}
    if (Path(run_root) / ".agent-tool-results").is_dir():
        journal = FileToolResultJournal(Path(run_root), read_only=True)
        for entry in _entries(journal, run_id):
            if with_journal:
                seen.append(json.dumps(entry.result, default=str))
            declaration = _declaration_of(entry)
            if declaration is not None and declaration.artifact_id in latest:
                path = latest[declaration.artifact_id]
                for item in declaration.entries:
                    support[f"{path}#{item.atom}"] = list(item.support)
    groups = run_panel(extractors, request_text, artifacts, seen, families, thresholds)
    return audit_assumptions(
        declared_assumptions(run_root, run_id),
        groups,
        extractors=[item.name for item in extractors],
        support=support,
        requirement_ids=requirement_ids,
        consensus=consensus,
        threshold=threshold,
        run_id=run_id,
        families=families,
        thresholds=thresholds,
        calibration_sha256=calibration_sha256,
    )


def proposals_from_audit(
    audit: AssumptionAudit, *, consensus_only: bool = True
) -> list[ProposedItem]:
    """Open questions for the next catalog, one for each choice no declaration covers; a person
    decides whether each is a requirement, an assumption to declare or something to remove."""

    found: list[ProposedItem] = []
    for item in audit.undeclared:
        if consensus_only and not item.consensus:
            continue
        where = f" ({', '.join(item.atoms[:3])})" if item.atoms else ""
        options = (
            f" Alternatives seen: {'; '.join(item.alternatives[:3])}." if item.alternatives else ""
        )
        found.append(
            ProposedItem(
                id=f"x{len(found) + 1}",
                kind="question",
                text=f"{item.statement}{where} Is it a requirement, a choice to declare, or "
                f"something to remove?{options}"[:2_000],
                source=SourceKind.DISCOVERED,
                gap_class="undeclared-choice",
            )
        )
    return found


class ReworkPlan(StrictModel):
    """What to redo if a person rejects a declared assumption."""

    assumption_id: str
    found: bool
    text: str | None = None
    atoms: list[str] = Field(default_factory=list)
    paths: list[str] = Field(default_factory=list)
    cut_before_call: str | None = None
    command: str | None = None
    note: str


def rework_plan(run_root: Path, workspace: Path, run_id: str, assumption_id: str) -> ReworkPlan:
    """The atoms that depend on an assumption, the artifacts they are in, and the call to cut
    before when running the task again with the assumption changed.

    The cut is the earliest call that wrote any of those artifacts, since the choice was made as
    they were written. Nothing is run: the command it names, ``assess-replay-repair``, needs a plan
    the host supplies, which holds the changed constraint and the check that says whether the
    rework fixed anything.
    """

    chosen = next(
        (item for item in declared_assumptions(run_root, run_id) if item.id == assumption_id), None
    )
    if chosen is None:
        return ReworkPlan(
            assumption_id=assumption_id,
            found=False,
            note=f'No assumption "{assumption_id}" was declared in run "{run_id}".',
        )
    store = ArtifactStore(Path(workspace), read_only=True)
    paths: list[str] = []
    calls: list[tuple[int, str]] = []
    for path in store.paths():
        history = store.history(path)
        if chosen.artifact_id is not None and history[-1].artifact_id != chosen.artifact_id:
            continue
        paths.append(path)
        for version in history:
            call = version.manifest.get("tool_call_id") if version.manifest else None
            if isinstance(call, str):
                calls.append((version.write_sequence, call))
    cut = min(calls)[1] if calls else None
    command = (
        f"nailong-agent-sdk-dev assess-replay-repair {run_root} {run_id} "
        f"--cut-before-call {cut} PLAN"
        if cut
        else None
    )
    return ReworkPlan(
        assumption_id=assumption_id,
        found=True,
        text=chosen.text,
        atoms=chosen.atoms,
        paths=paths,
        cut_before_call=cut,
        command=command,
        note=(
            "Nothing was run. A decision-declared assumption names no artifact, so its atoms and "
            "cut are not known."
            if chosen.source == "decision"
            else "Nothing was run: the command needs a plan with the changed constraint."
        ),
    )


def estimate_families(
    panels: Sequence[Sequence[PanelCandidate]],
    *,
    agreement: float = 0.5,
    min_findings: int = 5,
) -> dict[str, str]:
    """Group extractors whose findings coincide too often to count as independent.

    ``panels`` are the groups found on runs where every finding is a false alarm (tasks that state
    everything), so two extractors that raise the same alarm do so for a shared reason. Two
    extractors that together found at least ``min_findings`` groups and agreed on at least
    ``agreement`` of them (the share of the groups either found that both did) are put in one
    family, and the families are the connected sets of such pairs. Each extractor maps to the
    smallest name in its family. With too few findings a pair is left apart, which counts the two
    as independent.
    """

    if not 0 < agreement <= 1 or min_findings < 1:
        raise ValueError("agreement must be in (0, 1] and min_findings at least 1.")
    names = sorted({name for panel in panels for group in panel for name in group.found_by})
    parent = {name: name for name in names}

    def root(name: str) -> str:
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    for first, second in itertools.combinations(names, 2):
        both = either = 0
        for panel in panels:
            for group in panel:
                a, b = first in group.found_by, second in group.found_by
                both += a and b
                either += a or b
        if either >= min_findings and both / either >= agreement:
            low, high = sorted((root(first), root(second)))
            parent[high] = low
    return {name: root(name) for name in names}
