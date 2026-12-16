# Copyright (c) 2026 David Michael Indraputra

"""Requirements, open questions, the atoms of an artifact and the support declared for each.

A run's requirements ($Q$) and open questions ($U$) are fixed in a catalog before any output
exists. An artifact is cut into atoms by a deterministic segmenter, so the agent cannot choose
what to leave out. The agent then declares, for every atom, which requirement or declared
assumption it serves, or that it serves none. Checking those declarations lives in
``developer_tools.requirement_trace``; this module holds the data and the rules that decide
whether a declaration is well formed.
"""

from __future__ import annotations

import csv
import fnmatch
import io
import json
import re
from collections.abc import Collection, Iterable, Mapping
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator, model_validator

from ..foundations.atomic_io import replace_atomic, unique_temporary_path
from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash, sha256_hex
from ..foundations.identifiers import file_safe_name

NO_SUPPORT = "none"
CATALOG_DIRECTORY = ".agent-requirements"
CATALOG_SCHEMA_VERSION = "agent-sdk-requirement-catalog-v1"
MAX_REQUIREMENTS = 200
MAX_QUESTIONS = 200
MAX_ATOMS = 2_000
MAX_ASSUMPTIONS = 50
MAX_ALTERNATIVES = 8
MAX_OBSERVATIONS = 8
MAX_TARGETS_PER_ATOM = 8
MAX_TEXT_CHARS = 2_000
MAX_APPROVER_CHARS = 128
MAX_LISTED = 10
ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$"
_SHA256_PATTERN = r"^[0-9a-f]{64}$"
_LINE_UNIT = re.compile(r"^(?:#{1,6}\s|[-*+]\s|\d+[.)]\s|\||[\w .-]{1,40}[:=]\s*\S)")
_STRUCTURAL = re.compile(r"^(?:`{3,}.*|[-*_=]{3,}|\|?[\s:|-]+\|[\s:|-]*)$")
_VERILOG_SUFFIXES = frozenset({".v", ".vh", ".sv", ".svh"})
_VHDL_SUFFIXES = frozenset({".vhd", ".vhdl"})
_COMMAND_SUFFIXES = frozenset({".sdc", ".xdc", ".tcl"})
_BLOCK_LINE = re.compile(
    r"(?:\bbegin(?:\s*:\s*\w+)?|\bend\w*(?:\s*:\s*\w+)?|\bis|\bthen|\bloop|\)|\bgenerate)$",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


class QuestionPolicy(StrEnum):
    """Whether an agent may settle an open question itself or must ask the owner first."""

    MAY_ASSUME = "may-assume"
    MUST_ASK = "must-ask"


class SourceKind(StrEnum):
    """How a requirement or an open question came to be in the catalog."""

    ACCEPTANCE_CRITERIA = "acceptance-criteria"
    DECOMPOSITION = "decomposition"
    RISK_LIST = "risk-list"
    BRAINSTORM = "brainstorm"
    DISCOVERED = "discovered"


class Requirement(StrictModel):
    """One stated requirement; ``check_id`` names the host predicate that tests it, if any.

    ``approved_by`` names the person who accepted an item a model proposed. ``applies_to`` lists
    path globs, fixed with the catalog: the predicate then runs on every atom of every matching
    artifact, whatever the agent declared that atom to serve. ``gate_id`` names the output gate
    that discharges the requirement: its recorded verdict for the run is the requirement's check
    against a reference, and a gate that did not run, failed or could not decide is reported.
    """

    id: str = Field(pattern=ID_PATTERN)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    source: SourceKind
    check_id: str | None = Field(default=None, min_length=1, max_length=128)
    approved_by: str | None = Field(default=None, min_length=1, max_length=MAX_APPROVER_CHARS)
    applies_to: list[str] = Field(default_factory=list, max_length=MAX_TARGETS_PER_ATOM)
    gate_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def scope_needs_a_check(self) -> Requirement:
        if self.applies_to and self.check_id is None:
            raise ValueError(
                f'Requirement "{self.id}" applies to {self.applies_to} but names no check_id, '
                "so nothing could be run on those artifacts."
            )
        if any(not pattern.strip() for pattern in self.applies_to):
            raise ValueError(f'Requirement "{self.id}" has an empty applies_to pattern.')
        return self

    def applies(self, path: str) -> bool:
        posix = path.replace("\\", "/")
        return any(fnmatch.fnmatchcase(posix, pattern) for pattern in self.applies_to)


class OpenQuestion(StrictModel):
    """One thing the request leaves open, and whether the agent may settle it."""

    id: str = Field(pattern=ID_PATTERN)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    policy: QuestionPolicy
    source: SourceKind
    approved_by: str | None = Field(default=None, min_length=1, max_length=MAX_APPROVER_CHARS)


class RequirementCatalog(StrictModel):
    """The requirements and open questions of one request, fixed before any output exists."""

    catalog_id: str = Field(min_length=1, max_length=128)
    request_sha256: str = Field(pattern=_SHA256_PATTERN)
    requirements: list[Requirement] = Field(min_length=1, max_length=MAX_REQUIREMENTS)
    questions: list[OpenQuestion] = Field(default_factory=list, max_length=MAX_QUESTIONS)

    @model_validator(mode="after")
    def ids_are_distinct_and_not_reserved(self) -> RequirementCatalog:
        ids = [*(item.id for item in self.requirements), *(item.id for item in self.questions)]
        duplicated = sorted({item for item in ids if ids.count(item) > 1})
        if duplicated:
            raise ValueError(
                f"Requirement and question ids must be distinct, repeated: {duplicated}."
            )
        if NO_SUPPORT in ids:
            raise ValueError(f'The id "{NO_SUPPORT}" is reserved for atoms that serve nothing.')
        return self

    @property
    def digest(self) -> str:
        dumped = self.model_dump(mode="json")
        for item in dumped["requirements"]:
            if not item["applies_to"]:
                del item["applies_to"]
            if item["gate_id"] is None:
                del item["gate_id"]
        return canonical_hash(dumped)

    def requirement(self, identifier: str) -> Requirement | None:
        return next((item for item in self.requirements if item.id == identifier), None)

    def question(self, identifier: str) -> OpenQuestion | None:
        return next((item for item in self.questions if item.id == identifier), None)


class FrozenCatalog(StrictModel):
    """A catalog with the digest and the time it was fixed, as stored for a run."""

    schema_version: str = CATALOG_SCHEMA_VERSION
    run_id: str = Field(min_length=1)
    catalog: RequirementCatalog
    digest: str = Field(pattern=_SHA256_PATTERN)
    frozen_at: str


class Atom(StrictModel):
    """One unit of an artifact: a JSON leaf, a CSV cell, a sentence or a list or table line."""

    atom_id: str = Field(min_length=1)
    text: str


class AtomSupport(StrictModel):
    """What one atom serves: requirement or assumption ids, or ``none``; optional evidence."""

    atom: str = Field(min_length=1, max_length=200)
    support: list[str] = Field(min_length=1, max_length=MAX_TARGETS_PER_ATOM)
    observations: list[str] = Field(default_factory=list, max_length=MAX_OBSERVATIONS)

    @model_validator(mode="after")
    def none_stands_alone(self) -> AtomSupport:
        if NO_SUPPORT in self.support and len(self.support) > 1:
            raise ValueError(f'Atom "{self.atom}" lists "{NO_SUPPORT}" next to other support.')
        return self


class AssumptionDeclaration(StrictModel):
    """A choice the agent made that the request left open, and the question it settles.

    ``alternatives`` are other values that would also satisfy the request and ``consequence`` is
    what differs if one is chosen; without them an approver sees only what was chosen.
    """

    id: str = Field(pattern=ID_PATTERN)
    resolves: str = Field(pattern=ID_PATTERN)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    alternatives: list[str] = Field(default_factory=list, max_length=MAX_ALTERNATIVES)
    consequence: str | None = Field(default=None, min_length=1, max_length=MAX_TEXT_CHARS)

    @field_validator("alternatives")
    @classmethod
    def alternatives_are_distinct_texts(cls, value: list[str]) -> list[str]:
        if any(not item.strip() or len(item) > MAX_TEXT_CHARS for item in value):
            raise ValueError(f"Each alternative must be 1 to {MAX_TEXT_CHARS} characters of text.")
        if len(set(value)) != len(value):
            raise ValueError("The alternatives of an assumption must be distinct.")
        return value


class SupportDeclaration(StrictModel):
    """The agent's claim about one artifact version: its goal, atom support and assumptions."""

    artifact_id: str = Field(min_length=1)
    goal: str | None = Field(default=None, min_length=1, max_length=MAX_TEXT_CHARS)
    entries: list[AtomSupport] = Field(default_factory=list, max_length=MAX_ATOMS)
    assumptions: list[AssumptionDeclaration] = Field(
        default_factory=list, max_length=MAX_ASSUMPTIONS
    )

    @model_validator(mode="after")
    def nothing_is_declared_twice(self) -> SupportDeclaration:
        atoms = [item.atom for item in self.entries]
        repeated_atoms = sorted({item for item in atoms if atoms.count(item) > 1})
        if repeated_atoms:
            raise ValueError(f"Atoms declared more than once: {repeated_atoms[:MAX_LISTED]}.")
        ids = [item.id for item in self.assumptions]
        repeated_ids = sorted({item for item in ids if ids.count(item) > 1})
        if repeated_ids:
            raise ValueError(f"Assumption ids declared more than once: {repeated_ids}.")
        return self


def assumption_digest(text: str, alternatives: Iterable[str] = ()) -> str:
    """The digest an approval of an assumption is bound to: its text, and its alternatives when it
    has any, so changing the options an approver was shown makes the approval stale."""

    options = list(alternatives)
    if not options:
        return sha256_hex(text)
    return sha256_hex(text + "\n" + canonical_hash(options))


def segment(path: str, content: bytes) -> list[Atom] | None:
    """Cut an artifact into atoms deterministically, or None when it cannot be.

    JSON gives one atom per leaf, CSV one per non-empty cell. Verilog and SystemVerilog give one
    atom per statement (up to a ``;``) and one per block line (``begin``, ``end``, ``endmodule``,
    a port list), VHDL the same with its own comments; SDC, XDC and Tcl give one atom per
    command, joining continued lines. Comments are not atoms. Other text gives one atom per
    sentence, and one per heading, list item, table row or ``key: value`` line. An HDL or
    command atom is named ``L<line>`` after the line it starts on.
    """

    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return None
    suffix = Path(path).suffix.lower()
    if suffix == ".json":
        atoms = _json_atoms(text)
    elif suffix == ".csv":
        atoms = _csv_atoms(text)
    elif suffix in _VERILOG_SUFFIXES:
        atoms = _statement_atoms(_without_comments(text, "//", ("/*", "*/")))
    elif suffix in _VHDL_SUFFIXES:
        atoms = _statement_atoms(_without_comments(text, "--", None))
    elif suffix in _COMMAND_SUFFIXES:
        atoms = _command_atoms(text)
    else:
        atoms = _text_atoms(text)
    if atoms is None or len(atoms) > MAX_ATOMS:
        return None
    return atoms


def _json_atoms(text: str) -> list[Atom] | None:
    try:
        root = json.loads(text)
    except ValueError:
        return None
    atoms: list[Atom] = []

    def visit(value: Any, pointer: str) -> None:
        if len(atoms) > MAX_ATOMS:
            return
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, f"{pointer}/{_escape_pointer(str(key))}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{pointer}/{index}")
        else:
            atoms.append(Atom(atom_id=pointer or "/", text=json.dumps(value, ensure_ascii=False)))

    visit(root, "")
    return atoms


def _without_comments(text: str, line: str, block: tuple[str, str] | None) -> str:
    """The text with comments blanked out, keeping every newline so line numbers hold."""

    kept: list[str] = []
    index, length, in_string = 0, len(text), False
    while index < length:
        char = text[index]
        if in_string:
            kept.append(char)
            if char == "\\" and index + 1 < length:
                kept.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
        elif char == '"':
            in_string = True
            kept.append(char)
            index += 1
        elif text.startswith(line, index):
            end = text.find("\n", index)
            index = length if end < 0 else end
        elif block is not None and text.startswith(block[0], index):
            end = text.find(block[1], index + len(block[0]))
            stop = length if end < 0 else end + len(block[1])
            kept.append("\n" * text.count("\n", index, stop))
            index = stop
        else:
            kept.append(char)
            index += 1
    return "".join(kept)


def _statement_atoms(text: str) -> list[Atom]:
    atoms: list[Atom] = []
    buffer: list[str] = []
    start = 0
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        if not buffer:
            start = number
        buffer.append(stripped)
        if stripped.endswith(";") or _BLOCK_LINE.search(stripped):
            atoms.append(Atom(atom_id=f"L{start}", text=" ".join(buffer)))
            buffer = []
    if buffer:
        atoms.append(Atom(atom_id=f"L{start}", text=" ".join(buffer)))
    return atoms


def _command_atoms(text: str) -> list[Atom]:
    atoms: list[Atom] = []
    buffer: list[str] = []
    start = 0
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        stripped = line.strip()
        if not buffer and (not stripped or stripped.startswith("#")):
            continue
        if not buffer:
            start = number
        continued = stripped.endswith("\\")
        buffer.append(stripped[:-1].strip() if continued else stripped)
        if not continued:
            atoms.append(Atom(atom_id=f"L{start}", text=" ".join(part for part in buffer if part)))
            buffer = []
    if buffer:
        atoms.append(Atom(atom_id=f"L{start}", text=" ".join(part for part in buffer if part)))
    return atoms


def _escape_pointer(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def _csv_atoms(text: str) -> list[Atom] | None:
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        return None
    if not rows:
        return []
    header = rows[0]
    named = len(set(header)) == len(header) and all(name.strip() for name in header)
    atoms: list[Atom] = []
    for row_number, row in enumerate(rows[1:], start=1):
        for column, cell in enumerate(row):
            if not cell.strip():
                continue
            name = header[column] if named and column < len(header) else f"col{column + 1}"
            atoms.append(Atom(atom_id=f"{row_number}:{name}", text=cell.strip()))
    return atoms


def _text_atoms(text: str) -> list[Atom]:
    atoms: list[Atom] = []
    for block_number, block in enumerate(re.split(r"\n\s*\n", text.replace("\r\n", "\n")), start=1):
        units = _block_units(block.split("\n"))
        atoms.extend(
            Atom(atom_id=f"p{block_number}.{index}", text=unit)
            for index, unit in enumerate(units, start=1)
        )
    return atoms


def _block_units(lines: Iterable[str]) -> list[str]:
    units: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            units.extend(_sentences(" ".join(buffer)))
            buffer.clear()

    for line in lines:
        stripped = line.strip()
        if not stripped or _STRUCTURAL.fullmatch(stripped):
            flush()
        elif _LINE_UNIT.match(stripped):
            flush()
            units.append(stripped)
        else:
            buffer.append(stripped)
    flush()
    return units


def _sentences(paragraph: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_END.split(paragraph) if part.strip()]


def validate_declaration(
    declaration: SupportDeclaration, catalog: RequirementCatalog, atoms: Collection[Atom]
) -> None:
    """Refuse a declaration that names an atom, requirement or question that does not exist."""

    known_atoms = {atom.atom_id for atom in atoms}
    unknown_atoms = [item.atom for item in declaration.entries if item.atom not in known_atoms]
    if unknown_atoms:
        raise ValueError(
            f"Atoms {unknown_atoms[:MAX_LISTED]} are not in this artifact; its atoms are "
            f"{sorted(known_atoms)[:MAX_LISTED]}{_more(len(known_atoms))}."
        )
    taken = {item.id for item in catalog.requirements}
    taken |= {item.id for item in catalog.questions}
    for assumption in declaration.assumptions:
        if assumption.id in taken or assumption.id == NO_SUPPORT:
            raise ValueError(
                f'Assumption id "{assumption.id}" is already a requirement or question id or '
                "is reserved."
            )
        if catalog.question(assumption.resolves) is None:
            valid = [item.id for item in catalog.questions]
            raise ValueError(
                f'Assumption "{assumption.id}" resolves "{assumption.resolves}", which is not an '
                f"open question of this catalog; the questions are {valid}."
            )
    allowed = {item.id for item in catalog.requirements}
    allowed |= {item.id for item in declaration.assumptions}
    allowed.add(NO_SUPPORT)
    for entry in declaration.entries:
        unknown = [target for target in entry.support if target not in allowed]
        if unknown:
            raise ValueError(
                f'Atom "{entry.atom}" lists support {unknown}, which is neither a requirement of '
                f"this catalog nor an assumption declared with it; the requirements are "
                f"{sorted(item.id for item in catalog.requirements)[:MAX_LISTED]}."
            )


def _more(total: int) -> str:
    return f" and {total - MAX_LISTED} more" if total > MAX_LISTED else ""


def freeze_catalog(
    directory: Path, run_id: str, catalog: RequirementCatalog, *, now: datetime | None = None
) -> FrozenCatalog:
    """Store a run's catalog once; freezing the same catalog again returns the first record."""

    path = _catalog_path(directory, run_id)
    existing = load_frozen_catalog(directory, run_id)
    if existing is not None:
        if existing.digest != catalog.digest:
            raise ValueError(
                f'Run "{run_id}" was already frozen with catalog digest {existing.digest[:12]}; a '
                f"catalog with digest {catalog.digest[:12]} cannot replace it."
            )
        return existing
    frozen = FrozenCatalog(
        run_id=run_id,
        catalog=catalog,
        digest=catalog.digest,
        frozen_at=(now or datetime.now(UTC)).isoformat(),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = unique_temporary_path(path)
    temporary.write_text(frozen.model_dump_json(indent=2), encoding="utf-8")
    replace_atomic(temporary, path)
    return frozen


def load_frozen_catalog(directory: Path, run_id: str) -> FrozenCatalog | None:
    """The stored catalog of a run, or None; a record whose digest no longer matches is refused."""

    path = _catalog_path(directory, run_id)
    if not path.is_file():
        return None
    frozen = FrozenCatalog.model_validate_json(path.read_text(encoding="utf-8"))
    if frozen.catalog.digest != frozen.digest:
        raise ValueError(
            f'The stored catalog of run "{run_id}" at "{path}" no longer matches its recorded '
            f"digest {frozen.digest[:12]}: it was altered after it was frozen."
        )
    return frozen


def _catalog_path(directory: Path, run_id: str) -> Path:
    return directory / CATALOG_DIRECTORY / f"{file_safe_name(run_id)}.json"


def describe_atoms(atoms: Iterable[Atom], *, limit: int = 200) -> list[dict[str, str]]:
    return [{"atom": atom.atom_id, "text": atom.text[:limit]} for atom in atoms]


def catalog_summary(catalog: RequirementCatalog) -> Mapping[str, Any]:
    return {
        "requirements": [{"id": item.id, "text": item.text} for item in catalog.requirements],
        "questions": [
            {"id": item.id, "text": item.text, "policy": item.policy.value}
            for item in catalog.questions
        ],
    }
