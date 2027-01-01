# Copyright (c) 2026 David Michael Indraputra

"""What a run read and received, taken from its journal and the artifact store."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_json, sha256_hex
from ..foundations.text import split_lines
from ..memory.context_projection import FileToolResultJournal
from ..tools.artifacts import ArtifactStore, ArtifactVersion
from .attribute_defect import DefectWriter, _writer
from .files_behind_result import used_files

READ_TOOLS = frozenset({"read_artifact", "grep_artifact", "read_file", "diff_declared_artifacts"})
WRITE_TOOLS = frozenset({"write_draft", "edit_draft", "notebook_edit"})
WEB_FETCH_TOOLS = frozenset({"web_fetch", "render_pdf_page"})
FILE_WRITE_TOOLS = WRITE_TOOLS | {"write_file", "edit_file"}
_PROCESS_KEYS = frozenset({"template_name", "output", "exit_kind"})
_COMMAND_KEYS = frozenset({"exit_code", "outcome", "output"})

MEMORY_REF = "memory_ref"

type ContentCheck = Callable[[str, bytes], bool]
type ResultCheck = Callable[[str, dict[str, Any], dict[str, Any]], bool]


class InputKind(StrEnum):
    ARTIFACT = "artifact"
    STORED_RESULT = "stored-result"
    PROCESS_OUTPUT = "process-output"
    WEB_FETCH = "web-fetch"
    WEB_SEARCH = "web-search"
    UNREGISTERED_FILE = "unregistered-file"
    AGENT_ANSWER = "agent-answer"
    TOOL_RESULT = "tool-result"
    MEMORY = "memory"


class FlowBasis(StrEnum):
    OBSERVED = "observed"
    INFERRED = "inferred"


class FlowRelationKind(StrEnum):
    PRECEDES = "precedes"
    VERBATIM_CONTAINMENT = "verbatim-containment"


class OriginKind(StrEnum):
    ARTIFACT_WRITE = "artifact-write"
    EXTERNAL_INPUT = "external-input"
    AGENT_MESSAGE = "agent-message"
    NONE = "none"


class InputRef(StrictModel):
    """One result that brought data into a run's context, as the journal recorded it.

    Position 0 is what the run was given when it started. ``in_arguments`` means the arguments of
    the call fail the same check, so the result may only repeat what the agent wrote.
    ``memory_refs`` names the remembered items in the result that fail the check on their own.
    """

    kind: InputKind
    basis: FlowBasis = FlowBasis.OBSERVED
    position: int = Field(ge=0)
    handle_id: str
    tool: str
    tool_call_id: str
    source: str | None = None
    content_sha256: str
    derived_from_handle: str | None = None
    derived_from_tool: str | None = None
    derived_from_call_id: str | None = None
    derived_from_run_id: str | None = None
    defective: bool = False
    in_arguments: bool = False
    memory_refs: list[str] = Field(default_factory=list)


class FlowRelation(StrictModel):
    """How an input and a later write of the same run relate, and on what evidence."""

    kind: FlowRelationKind
    basis: FlowBasis
    causal: bool = False
    input_call_id: str
    write_call_id: str
    write_path: str | None = None
    detail: str


class LineageRead(StrictModel):
    """One journaled read of an artifact and every version that could have served it."""

    position: int = Field(ge=1)
    handle_id: str
    tool: str
    tool_call_id: str
    path: str | None = None
    artifact_id: str | None = None
    candidates: list[DefectWriter] = Field(default_factory=list)
    defective: bool = False
    unmatched_reason: str | None = None

    @property
    def unique(self) -> bool:
        return len(self.candidates) == 1


class LineageHop(StrictModel):
    """A run on the path, the defective input that led out of it and where it came from."""

    run_id: str
    reads: int = Field(ge=0)
    defective_read: LineageRead | None = None
    defective_input: InputRef | None = None
    ambiguous: bool = False


@dataclass(frozen=True)
class _Index:
    store: ArtifactStore
    by_artifact: dict[str, list[ArtifactVersion]]
    by_path: dict[str, list[ArtifactVersion]]


@dataclass(frozen=True)
class _Entry:
    position: int
    handle: str
    tool: str
    call_id: str
    arguments: dict[str, Any]
    result: dict[str, Any]

    @property
    def output(self) -> dict[str, Any]:
        output = self.result.get("output")
        return output if isinstance(output, dict) else {}

    @property
    def succeeded(self) -> bool:
        return self.result.get("status") == "succeeded"


def _entries(journal: FileToolResultJournal, run_id: str) -> list[_Entry]:
    entries: list[_Entry] = []
    for position, handle in enumerate(journal.handles_of(run_id), start=1):
        record = journal.read(handle)
        call, result = record.get("call"), record.get("result")
        if not isinstance(call, dict) or not isinstance(result, dict):
            continue
        arguments = call.get("arguments")
        entries.append(
            _Entry(
                position=position,
                handle=handle,
                tool=str(call.get("name")),
                call_id=str(call.get("id")),
                arguments=arguments if isinstance(arguments, dict) else {},
                result=result,
            )
        )
    return entries


def _inputs(
    journal: FileToolResultJournal,
    entries: list[_Entry],
    check: ResultCheck | None,
    unmatched_reads: Mapping[int, str | None] | None = None,
) -> list[InputRef]:
    refs: list[InputRef] = []
    unmatched = unmatched_reads or {}
    for entry in entries:
        if entry.position in unmatched:
            ref = InputRef(
                kind=InputKind.UNREGISTERED_FILE, source=unmatched[entry.position], **_base(entry)
            )
        else:
            classified = _classify(journal, entry)
            if classified is None:
                continue
            ref = classified
        if check is not None:
            subject = _checked_subject(journal, entry, ref)
            defective = bool(check(*subject))
            if defective and ref.kind is InputKind.TOOL_RESULT:
                items = failing_memory(check, entry.tool, entry.output)
                if items:
                    ref = ref.model_copy(update={"kind": InputKind.MEMORY, "memory_refs": items})
            ref = ref.model_copy(
                update={
                    "defective": defective,
                    "in_arguments": defective
                    and ref.kind is not InputKind.STORED_RESULT
                    and text_fails(check, entry.tool, entry.arguments),
                }
            )
        refs.append(ref)
    return refs


def text_fails(check: ResultCheck, tool: str, value: dict[str, Any] | str) -> bool:
    """Whether a value fails a result check that passes when the value is empty.

    The empty control keeps a check for something missing from flagging every text it is shown. A
    check that cannot handle the value has not flagged it.
    """

    try:
        empty: dict[str, Any] | str = "" if isinstance(value, str) else {}
        return bool(check(tool, {}, {"status": "succeeded", "output": value})) and not check(
            tool, {}, {"status": "succeeded", "output": empty}
        )
    except Exception:
        return False


def failing_memory(check: ResultCheck, tool: str, output: object) -> list[str]:
    """The remembered items of a tool result that fail a check on their own.

    A tool that answers from an agent's memory puts ``memory_ref`` in each item it returns, such
    as "lesson:l-0001", so that a trace can end at the item and not only at the call.
    """

    found: dict[str, None] = {}
    waiting = [output]
    while waiting:
        value = waiting.pop(0)
        if isinstance(value, dict):
            name = value.get(MEMORY_REF)
            if isinstance(name, str) and name:
                if text_fails(check, tool, value):
                    found[name] = None
                continue
            waiting.extend(value.values())
        elif isinstance(value, list):
            waiting.extend(value)
    return list(found)


def _base(entry: _Entry) -> dict[str, Any]:
    return {
        "position": entry.position,
        "handle_id": entry.handle,
        "tool": entry.tool,
        "tool_call_id": entry.call_id,
        "content_sha256": sha256_hex(canonical_json(entry.result.get("output") or {})),
    }


def _classify(journal: FileToolResultJournal, entry: _Entry) -> InputRef | None:
    output = entry.output
    tool = entry.tool
    base = _base(entry)
    if tool == "run_registered_command" or _PROCESS_KEYS <= output.keys():
        source = output.get("template_name") or entry.arguments.get("template_name")
        return InputRef(kind=InputKind.PROCESS_OUTPUT, source=_text(source), **base)
    if _COMMAND_KEYS <= output.keys():
        command = _text(entry.arguments.get("command"))
        return InputRef(kind=InputKind.PROCESS_OUTPUT, source=command, **base)
    if not entry.succeeded and not used_files(entry.result):
        return None
    if tool in WEB_FETCH_TOOLS:
        return InputRef(kind=InputKind.WEB_FETCH, source=_text(entry.arguments.get("url")), **base)
    if tool == "web_search":
        return InputRef(
            kind=InputKind.WEB_SEARCH, source=_text(entry.arguments.get("query")), **base
        )
    if tool == "get_tool_result":
        handle = _text(entry.arguments.get("handle_id"))
        original = _original(journal, handle)
        call = original.get("call") if original else None
        return InputRef(
            kind=InputKind.STORED_RESULT,
            source=handle,
            derived_from_handle=handle,
            derived_from_tool=_text(call.get("name")) if isinstance(call, dict) else None,
            derived_from_call_id=_text(call.get("id")) if isinstance(call, dict) else None,
            **base,
        )
    if tool in READ_TOOLS or tool in FILE_WRITE_TOOLS:
        return None
    return InputRef(kind=InputKind.TOOL_RESULT, source=tool, **base)


def _original(journal: FileToolResultJournal, handle: str | None) -> dict[str, Any] | None:
    if handle is None:
        return None
    try:
        return journal.read(handle)
    except (ValueError, OSError):
        return None


def _checked_subject(
    journal: FileToolResultJournal, entry: _Entry, ref: InputRef
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    if ref.kind is InputKind.STORED_RESULT:
        original = _original(journal, ref.derived_from_handle)
        call = original.get("call") if original else None
        result = original.get("result") if original else None
        if isinstance(call, dict) and isinstance(result, dict):
            arguments = call.get("arguments")
            return (
                str(call.get("name")),
                arguments if isinstance(arguments, dict) else {},
                result,
            )
    return entry.tool, entry.arguments, entry.result


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _index(store: ArtifactStore) -> _Index:
    by_artifact: dict[str, list[ArtifactVersion]] = {}
    by_path: dict[str, list[ArtifactVersion]] = {}
    for path in store.paths(limit=10_000_000):
        for version in store.history(path):
            by_artifact.setdefault(version.artifact_id, []).append(version)
            by_path.setdefault(version.relative_path, []).append(version)
    return _Index(store, by_artifact, by_path)


def _reads(entries: list[_Entry], index: _Index, check: ContentCheck) -> list[LineageRead]:
    reads: list[LineageRead] = []
    for entry in entries:
        if entry.tool not in READ_TOOLS or not entry.succeeded:
            continue
        for path, artifact_id, versions, why in _served(
            entry.tool, entry.arguments, entry.output, index
        ):
            candidates = [_writer(version) for version in versions]
            defective = bool(versions) and all(
                check(version.relative_path, index.store.read_bytes(version.sha256))
                for version in versions
            )
            reads.append(
                LineageRead(
                    position=entry.position,
                    handle_id=entry.handle,
                    tool=entry.tool,
                    tool_call_id=entry.call_id,
                    path=path,
                    artifact_id=artifact_id,
                    candidates=candidates,
                    defective=defective,
                    unmatched_reason=why,
                )
            )
    return reads


def _served(
    tool: str, arguments: dict[str, Any], output: dict[str, Any], index: _Index
) -> list[tuple[str | None, str | None, list[ArtifactVersion], str | None]]:
    if tool in {"read_artifact", "grep_artifact"}:
        return [_by_artifact(arguments.get("artifact_id"), index)]
    if tool == "diff_declared_artifacts":
        return [
            _by_artifact(arguments.get("base_artifact_id"), index),
            _by_artifact(arguments.get("draft_artifact_id"), index),
        ]
    path = arguments.get("path")
    if not isinstance(path, str):
        return [(None, None, [], "the call named no path")]
    lines = output.get("lines")
    offset = output.get("offset", 0)
    if not isinstance(lines, list) or not isinstance(offset, int):
        return [(path, None, [], "the result holds no line window")]
    returned = [item.get("text") for item in lines if isinstance(item, dict)]
    matches = [
        version
        for version in index.by_path.get(path, [])
        if _window(index.store, version, offset, len(returned)) == returned
    ]
    why = None if matches else f'no recorded version of "{path}" has the lines that were returned'
    return [(path, None, matches, why)]


def _by_artifact(
    artifact_id: object, index: _Index
) -> tuple[str | None, str | None, list[ArtifactVersion], str | None]:
    if not isinstance(artifact_id, str):
        return (None, None, [], "the call named no artifact id")
    versions = index.by_artifact.get(artifact_id, [])
    why = None if versions else f'no write of artifact "{artifact_id}" is recorded'
    return (versions[0].relative_path if versions else None, artifact_id, versions, why)


def _window(store: ArtifactStore, version: ArtifactVersion, offset: int, count: int) -> list[str]:
    text = store.read_bytes(version.sha256).decode("utf-8", errors="replace")
    return split_lines(text)[offset : offset + count]
