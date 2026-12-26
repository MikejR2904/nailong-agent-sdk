# Copyright (c) 2026 David Michael Indraputra

"""Trace a failing run back through what it read to the write or the retrieval that began it.

Everything this module reports is one of two kinds, and says which. An *observed* fact is in the
records: this run called this tool at this position, and the call returned this. An *inferred*
relation is something a reader might suspect, such as a write whose text repeats a line of an
earlier retrieval; it is produced only when asked for, only from exact string containment and
never from similarity, and it never claims causation. A relation that merely says one thing came
before another is observed and carries ``causal=False`` too: the records do not show what the
model used.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.text import split_lines
from ..memory.context_projection import FileToolResultJournal
from ..observability.audit_log import AuditTranscriptStore
from ..tools.artifacts import ArtifactStore
from .attribute_defect import DefectWriter
from .decision_links import DecisionRef, decision_sentence, link_call
from .lineage_records import (
    READ_TOOLS,
    WEB_FETCH_TOOLS,
    WRITE_TOOLS,
    ContentCheck,
    FlowBasis,
    FlowRelation,
    FlowRelationKind,
    InputKind,
    InputRef,
    LineageHop,
    LineageRead,
    OriginKind,
    ResultCheck,
    _classify,
    _entries,
    _Entry,
    _Index,
    _index,
    _inputs,
    _served,
    _text,
)
from .lineage_walk import HandoffLinks, LineageOrigin, LineageTracer, TracedPath

__all__ = [
    "READ_TOOLS",
    "WEB_FETCH_TOOLS",
    "WRITE_TOOLS",
    "ContentCheck",
    "FlowBasis",
    "FlowRelation",
    "FlowRelationKind",
    "InputKind",
    "InputRef",
    "LineageAttribution",
    "LineageHop",
    "LineageOrigin",
    "LineageRead",
    "OriginKind",
    "ResultCheck",
    "_Entry",
    "_Index",
    "_classify",
    "_entries",
    "_index",
    "_served",
    "attribute_lineage",
    "collect_inputs",
]

LINEAGE_SCHEMA_VERSION = "agent-sdk-lineage-attribution-v3"
DEFAULT_MAX_DEPTH = 8
DEFAULT_MIN_VERBATIM_CHARS = 40
MAX_LISTED_RELATIONS = 50


class LineageAttribution(StrictModel):
    """Where a defect entered the data a run consumed, and what recorded how."""

    schema_version: str = LINEAGE_SCHEMA_VERSION
    run_id: str
    ok: bool
    hops: list[LineageHop] = Field(default_factory=list)
    origin_kind: OriginKind = OriginKind.NONE
    origin: DefectWriter | None = None
    origin_input: InputRef | None = None
    origin_run_id: str | None = None
    origin_decision: DecisionRef | None = None
    origin_settled: bool = True
    other_origins: list[LineageOrigin] = Field(default_factory=list)
    other_origins_truncated: bool = False
    relations: list[FlowRelation] = Field(default_factory=list)
    origin_reason: str
    summary: str


def attribute_lineage(
    run_root: Path,
    workspace: Path,
    run_id: str,
    is_defective: ContentCheck,
    *,
    is_defective_result: ResultCheck | None = None,
    infer_verbatim: bool = False,
    min_verbatim_chars: int = DEFAULT_MIN_VERBATIM_CHARS,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> LineageAttribution:
    """Follow the defective inputs of ``run_id`` upstream, reading only.

    An input is an artifact version that fails ``is_defective`` or, when ``is_defective_result``
    is given, any other tool result, or the task text a run was started with, that fails it. The
    first defective input of each run is followed as the main path, and the others are followed
    too and reported in ``other_origins``. Only inputs that came before the write under
    examination count.

    An artifact version leads to the run that wrote it, a stored result to the run that recorded
    it, and the answer of another agent to that agent's run. Any other result is data from
    outside the SDK's records and ends the path at the call that retrieved it. A path also ends
    at a run that received nothing defective, at a version that writes by different runs could
    have produced, at a source with no known run, and at ``max_depth`` hops. When a call's own
    arguments already fail the check, its result is not taken for an outside source.

    ``origin_settled`` is false when inputs of the last run were left unchecked, because then the
    defect may have entered through one of them.
    """

    if max_depth < 1:
        raise ValueError(f"max_depth must be at least 1, got {max_depth}.")
    if min_verbatim_chars < 1:
        raise ValueError(f"min_verbatim_chars must be at least 1, got {min_verbatim_chars}.")
    if not (run_root / ".agent-tool-results").is_dir():
        raise ValueError(
            f'"{run_root}" holds no .agent-tool-results directory: pass the run root of the '
            "service that ran the agent."
        )
    if not (workspace / ".agent-artifacts").is_dir():
        raise ValueError(f'"{workspace}" holds no .agent-artifacts directory.')
    tracer = LineageTracer(
        FileToolResultJournal(run_root, read_only=True),
        _index(ArtifactStore(workspace, read_only=True)),
        is_defective,
        is_defective_result,
        HandoffLinks(run_root),
        max_depth,
    )
    main = tracer.trace(run_id)
    others = tracer.others(main)
    relations: list[FlowRelation] = []
    if main.kind is OriginKind.EXTERNAL_INPUT and main.input is not None and main.run_id:
        relations = _relations(
            tracer.entries(main.run_id), main.input, infer_verbatim, min_verbatim_chars
        )
    decision = None
    if main.kind is OriginKind.ARTIFACT_WRITE and main.writer is not None:
        decision = _call_decision(
            run_root, main.writer.agent_run_id, main.writer.tool_call_id, main.writer.tool
        )
    elif main.kind is OriginKind.EXTERNAL_INPUT and main.input is not None:
        decision = _call_decision(run_root, main.run_id, main.input.tool_call_id, main.input.tool)
    ok = not main.hops
    return LineageAttribution(
        run_id=run_id,
        ok=ok,
        hops=main.hops,
        origin_kind=main.kind,
        origin=main.writer if main.kind is OriginKind.ARTIFACT_WRITE else None,
        origin_input=main.input,
        origin_run_id=main.run_id,
        origin_decision=decision,
        origin_settled=main.settled,
        other_origins=others,
        other_origins_truncated=tracer.truncated,
        relations=relations[:MAX_LISTED_RELATIONS],
        origin_reason=main.reason,
        summary=_summary(run_id, main, others, decision),
    )


def collect_inputs(run_root: Path, run_id: str) -> list[InputRef]:
    """The results that brought data into a run, typed, in the order they ran.

    Reads of files and artifacts are left out here: which version they served is only known with
    the artifact store, and ``attribute_lineage`` reports them.
    """

    if not (run_root / ".agent-tool-results").is_dir():
        raise ValueError(
            f'"{run_root}" holds no .agent-tool-results directory: pass the run root of the '
            "service that ran the agent."
        )
    journal = FileToolResultJournal(run_root, read_only=True)
    return _inputs(journal, _entries(journal, run_id), None)


def _relations(
    entries: list[_Entry], ref: InputRef, infer_verbatim: bool, min_chars: int
) -> list[FlowRelation]:
    found: list[FlowRelation] = []
    lines = _input_lines(entries, ref, min_chars) if infer_verbatim else []
    for entry in entries:
        if entry.tool not in WRITE_TOOLS or entry.position <= ref.position:
            continue
        path = _text(entry.arguments.get("path"))
        found.append(
            FlowRelation(
                kind=FlowRelationKind.PRECEDES,
                basis=FlowBasis.OBSERVED,
                input_call_id=ref.tool_call_id,
                write_call_id=entry.call_id,
                write_path=path,
                detail=(
                    f'Call "{ref.tool_call_id}" ({ref.tool}) ran before call "{entry.call_id}" '
                    f"({entry.tool}); the records do not show whether the write used it."
                ),
            )
        )
        written = _written_text(entry)
        copied = [line for line in lines if line in written]
        if copied:
            found.append(
                FlowRelation(
                    kind=FlowRelationKind.VERBATIM_CONTAINMENT,
                    basis=FlowBasis.INFERRED,
                    input_call_id=ref.tool_call_id,
                    write_call_id=entry.call_id,
                    write_path=path,
                    detail=(
                        f"{len(copied)} line(s) of at least {min_chars} characters of the "
                        "retrieved text appear in the written text as an exact match; an exact "
                        "match is a hint, not proof that the write came from the retrieval."
                    ),
                )
            )
    return found


def _written_text(entry: _Entry) -> str:
    parts = [entry.arguments.get(name) for name in ("content", "new_text", "source")]
    return "\n".join(part for part in parts if isinstance(part, str))


def _input_lines(entries: list[_Entry], ref: InputRef, min_chars: int) -> list[str]:
    source = next((entry for entry in entries if entry.handle == ref.handle_id), None)
    if source is None:
        return []
    strings: list[str] = []
    _collect_strings(source.output, strings)
    lines = {
        line.strip()
        for text in strings
        for line in split_lines(text)
        if len(line.strip()) >= min_chars
    }
    return sorted(lines)


def _collect_strings(value: Any, into: list[str]) -> None:
    if isinstance(value, str):
        into.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            _collect_strings(item, into)
    elif isinstance(value, list):
        for item in value:
            _collect_strings(item, into)


def _call_decision(
    run_root: Path, run_id: str | None, call_id: str | None, tool: str | None
) -> DecisionRef | None:
    if run_id is None or call_id is None:
        return None
    audit = (
        AuditTranscriptStore(run_root, read_only=True)
        if (run_root / ".agent-audit-logs").is_dir()
        else None
    )
    try:
        return link_call(audit, run_id, call_id, tool or "write")
    finally:
        if audit is not None:
            audit.close()


def _summary(
    run_id: str, main: TracedPath, others: list[LineageOrigin], decision: DecisionRef | None
) -> str:
    if not main.hops:
        return (
            f'No input read by run "{run_id}" fails the check ({main.reason}); only the inputs '
            "the journal recorded were checked."
        )
    first = main.hops[0]
    if first.defective_read is not None:
        subject = (
            f"a defective version of "
            f"{first.defective_read.path or first.defective_read.artifact_id} "
            f'({first.defective_read.tool} call "{first.defective_read.tool_call_id}")'
        )
    else:
        assert first.defective_input is not None
        subject = (
            f"a defective {first.defective_input.kind.value} "
            f'({first.defective_input.tool} call "{first.defective_input.tool_call_id}")'
        )
    text = f'Run "{run_id}" read {subject}; {len(main.hops)} hop(s) upstream'
    more = f" {len(others)} other origin(s) were also found." if others else ""
    if main.kind is OriginKind.ARTIFACT_WRITE and main.writer is not None:
        writer = main.writer
        where = f'version written by "{writer.agent_identity or writer.agent_run_id or "unknown"}"'
        if writer.iteration is not None:
            where += f" in iteration {writer.iteration}"
        text += f", the trace ends at the {where}. {main.reason}"
    elif main.kind is OriginKind.EXTERNAL_INPUT and main.input is not None:
        retrieved = f'{main.input.kind.value} call "{main.input.tool_call_id}"'
        text += f", the trace ends at {retrieved}. {main.reason}"
    elif main.kind is OriginKind.AGENT_MESSAGE:
        text += f', the trace ends at the answer of run "{main.run_id}". {main.reason}'
    else:
        return f"{text}, no single origin is identified: {main.reason}{more}"
    return f"{text}{more} {decision_sentence(decision)}" if decision is not None else text + more
