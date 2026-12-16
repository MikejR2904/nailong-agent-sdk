# Copyright (c) 2026 David Michael Indraputra

"""Trace any artifact to its sources and check a run's records for gaps, failure or not."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pydantic import Field

from ..agent.model_recording import ModelTurnStore
from ..agent.model_replay import recorded_envelopes
from ..foundations.contracts import StrictModel
from ..foundations.identifiers import file_safe_name
from ..memory.context_projection import FileToolResultJournal
from ..observability.audit_log import AuditTranscriptStore
from ..tools.artifacts import ArtifactStore, ArtifactVersion
from .attribute_defect import DefectWriter, _writer
from .attribute_lineage import READ_TOOLS, _classify, _entries, _Entry, _Index, _index, _served

TRACE_SCHEMA_VERSION = "agent-sdk-traceability-v1"
DEFAULT_MAX_DEPTH = 16
MAX_LISTED_PROBLEMS = 100
MAX_DELIVERABLES = 200
MAX_PATHS_IN_ERROR = 20
_ID_READS = frozenset({"read_artifact", "grep_artifact", "diff_declared_artifacts"})
_NOT_EXAMINED = (
    "Only saved files and journaled retrievals have arrows; the effect of any other tool is not "
    "examined.",
    "An input read before a write is available to it. When the run's model turns were recorded, "
    "shown says whether the request of the turn that made the write held the input's result; "
    "neither says the input was used, which only an intervention such as a replay can show.",
    "The telemetry ledger, the terminal link, signed checkpoints and the recorder were not "
    "checked; verify-run-evidence covers them.",
)


class ProblemKind(StrEnum):
    DANGLING_READ = "dangling-read"
    AMBIGUOUS_READ = "ambiguous-read"
    AMBIGUOUS_PRODUCER = "ambiguous-producer"
    ORPHAN_VERSION = "orphan-version"
    UNLOCATABLE_WRITER = "unlocatable-writer"
    DEPTH_LIMIT = "depth-limit"


class TraceProblem(StrictModel):
    kind: ProblemKind
    run_id: str | None = None
    tool_call_id: str | None = None
    position: int | None = Field(default=None, ge=1)
    artifact_id: str | None = None
    path: str | None = None
    detail: str


class TraceInput(StrictModel):
    kind: str
    position: int = Field(ge=1)
    handle_id: str
    tool: str
    tool_call_id: str
    artifact_id: str | None = None
    path: str | None = None
    detail: str | None = None
    candidates: int = Field(default=0, ge=0)
    producer: DefectWriter | None = None
    causal: bool = False
    shown: bool | None = None


class TraceSource(StrictModel):
    kind: str
    run_id: str | None = None
    tool_call_id: str | None = None
    position: int | None = Field(default=None, ge=1)
    artifact_id: str | None = None
    path: str | None = None
    detail: str


class TraceLevel(StrictModel):
    depth: int = Field(ge=0)
    artifact_id: str
    path: str
    writer: DefectWriter
    write_position: int = Field(ge=1)
    write_handle_id: str
    inputs: list[TraceInput] = Field(default_factory=list)


class ArtifactTrace(StrictModel):
    schema_version: str = TRACE_SCHEMA_VERSION
    target: str
    artifact_id: str | None = None
    path: str | None = None
    ok: bool
    levels: list[TraceLevel] = Field(default_factory=list)
    sources: list[TraceSource] = Field(default_factory=list)
    problems: list[TraceProblem] = Field(default_factory=list)
    not_examined: list[str] = Field(default_factory=list)
    summary: str


class EvidenceCheck(StrictModel):
    name: str
    ok: bool | None
    detail: str


class RunTraceSummary(StrictModel):
    run_id: str
    calls: int = Field(ge=0)
    reads: int = Field(ge=0)
    writes: int = Field(ge=0)


class DeliverableTrace(StrictModel):
    path: str
    artifact_id: str
    complete: bool
    writes: int = Field(ge=0)
    sources: int = Field(ge=0)
    problems: int = Field(ge=0)


class TraceabilityReport(StrictModel):
    schema_version: str = TRACE_SCHEMA_VERSION
    ok: bool
    intact: bool
    closed: bool
    evidence: list[EvidenceCheck] = Field(default_factory=list)
    problems: list[TraceProblem] = Field(default_factory=list)
    problems_omitted: int = Field(default=0, ge=0)
    runs: list[RunTraceSummary] = Field(default_factory=list)
    versions: int = Field(ge=0)
    registered_sources: int = Field(ge=0)
    deliverables: list[DeliverableTrace] = Field(default_factory=list)
    not_examined: list[str] = Field(default_factory=list)
    summary: str


@dataclass(frozen=True)
class _Served:
    state: str
    path: str | None
    artifact_id: str | None
    versions: list[ArtifactVersion]
    detail: str | None


def trace_artifact(
    run_root: Path,
    workspace: Path,
    artifact: str,
    *,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> ArtifactTrace:
    if max_depth < 1:
        raise ValueError(f"max_depth must be at least 1, got {max_depth}.")
    index, journal = _open(run_root, workspace)
    version, found = _resolve(index, artifact)
    walker = _Walker(index, journal, max_depth, run_root)
    if len(found) > 1 and len({_writer(item).agent_run_id for item in found}) > 1:
        walker.problems.append(
            TraceProblem(
                kind=ProblemKind.AMBIGUOUS_PRODUCER,
                artifact_id=version.artifact_id,
                path=version.relative_path,
                detail=(
                    f"{len(found)} writes by different runs produced artifact "
                    f'"{version.artifact_id}"; the records cannot tell which one is meant.'
                ),
            )
        )
    else:
        walker.walk(version, 0)
    return _trace_result(artifact, version, walker)


def verify_traceability(
    run_root: Path,
    workspace: Path,
    *,
    run_ids: list[str] | None = None,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> TraceabilityReport:
    if max_depth < 1:
        raise ValueError(f"max_depth must be at least 1, got {max_depth}.")
    index, journal = _open(run_root, workspace)
    versions = [item for group in index.by_path.values() for item in group]
    chosen = run_ids if run_ids is not None else _all_runs(journal, versions)
    entries = {run: _entries(journal, run) for run in chosen}
    problems, reads, read_ids = _closure(index, entries, versions, journal)
    registered = sum(1 for item in versions if _writer(item).tool_call_id is None)
    evidence = _evidence(run_root, index, chosen)
    deliverables = _deliverables(index, journal, versions, read_ids, max_depth, run_root)
    intact = all(item.ok is not False for item in evidence)
    closed = not problems
    ok = intact and closed and all(item.complete for item in deliverables)
    listed = problems[:MAX_LISTED_PROBLEMS]
    return TraceabilityReport(
        ok=ok,
        intact=intact,
        closed=closed,
        evidence=evidence,
        problems=listed,
        problems_omitted=len(problems) - len(listed),
        runs=[
            RunTraceSummary(
                run_id=run,
                calls=len(items),
                reads=reads.get(run, 0),
                writes=sum(1 for item in versions if _writer(item).agent_run_id == run),
            )
            for run, items in entries.items()
        ],
        versions=len(versions),
        registered_sources=registered,
        deliverables=deliverables,
        not_examined=list(_NOT_EXAMINED),
        summary=_report_summary(ok, intact, problems, deliverables, len(chosen)),
    )


class _Walker:
    def __init__(
        self, index: _Index, journal: FileToolResultJournal, max_depth: int, run_root: Path
    ) -> None:
        self.index = index
        self.journal = journal
        self.max_depth = max_depth
        self.run_root = run_root
        self.turns: dict[str, dict[int, frozenset[str]] | None] = {}
        self.cache: dict[str, list[_Entry]] = {}
        self.levels: list[TraceLevel] = []
        self.sources: list[TraceSource] = []
        self.problems: list[TraceProblem] = []
        self.seen: set[tuple[str, str]] = set()

    def entries(self, run_id: str) -> list[_Entry]:
        if run_id not in self.cache:
            self.cache[run_id] = _entries(self.journal, run_id)
        return self.cache[run_id]

    def walk(self, version: ArtifactVersion, depth: int) -> None:
        writer = _writer(version)
        run, call = writer.agent_run_id, writer.tool_call_id
        if call is None:
            self.sources.append(_registered(version, run))
            return
        if run is None:
            self.problems.append(_unlocatable(version, writer))
            return
        if (run, call) in self.seen:
            return
        self.seen.add((run, call))
        if depth >= self.max_depth:
            self.problems.append(
                TraceProblem(
                    kind=ProblemKind.DEPTH_LIMIT,
                    run_id=run,
                    tool_call_id=call,
                    artifact_id=version.artifact_id,
                    path=version.relative_path,
                    detail=f"The trace stopped at the depth limit of {self.max_depth} writes.",
                )
            )
            return
        entries = self.entries(run)
        write = next((item for item in entries if item.call_id == call), None)
        if write is None:
            self.problems.append(_orphan(version, run, call))
            return
        shown = self._shown(run, writer.iteration)
        inputs = [
            item.model_copy(update={"shown": None if shown is None else item.tool_call_id in shown})
            for item in self._inputs(run, entries, write, depth)
        ]
        self.levels.append(
            TraceLevel(
                depth=depth,
                artifact_id=version.artifact_id,
                path=version.relative_path,
                writer=writer,
                write_position=write.position,
                write_handle_id=write.handle,
                inputs=inputs,
            )
        )

    def _shown(self, run: str, turn: int | None) -> frozenset[str] | None:
        if run not in self.turns:
            self.turns[run] = shown_by_turn(self.run_root, run)
        recorded = self.turns[run]
        if recorded is None or turn is None:
            return None
        return recorded.get(turn)

    def _inputs(
        self, run: str, entries: list[_Entry], write: _Entry, depth: int
    ) -> list[TraceInput]:
        inputs: list[TraceInput] = []
        for entry in entries:
            if entry.position >= write.position:
                break
            if entry.tool in READ_TOOLS and entry.succeeded:
                for served in _serve(entry, self.index):
                    inputs.append(self._read_input(run, entry, served, depth))
                continue
            retrieval = _classify(self.journal, entry)
            if retrieval is None:
                continue
            inputs.append(
                TraceInput(
                    kind=retrieval.kind.value,
                    position=entry.position,
                    handle_id=entry.handle,
                    tool=entry.tool,
                    tool_call_id=entry.call_id,
                    detail=retrieval.source,
                )
            )
            self.sources.append(
                TraceSource(
                    kind=retrieval.kind.value,
                    run_id=run,
                    tool_call_id=entry.call_id,
                    position=entry.position,
                    detail=f"data from outside the records: {retrieval.source or entry.tool}",
                )
            )
        return inputs

    def _read_input(self, run: str, entry: _Entry, served: _Served, depth: int) -> TraceInput:
        if served.state == "linked":
            chosen = served.versions[-1]
            self.walk(chosen, depth + 1)
            return _read_of(entry, served, "artifact", producer=_writer(chosen))
        if served.state == "unregistered-file":
            self.sources.append(
                TraceSource(
                    kind="unregistered-file",
                    run_id=run,
                    tool_call_id=entry.call_id,
                    position=entry.position,
                    path=served.path,
                    detail=served.detail or "a file with no recorded version",
                )
            )
            return _read_of(entry, served, "unregistered-file", detail=served.detail)
        kind = (
            ProblemKind.AMBIGUOUS_READ if served.state == "ambiguous" else ProblemKind.DANGLING_READ
        )
        self.problems.append(_read_problem(kind, run, entry, served))
        return _read_of(entry, served, kind.value, detail=served.detail)


def _read_of(
    entry: _Entry,
    served: _Served,
    kind: str,
    *,
    detail: str | None = None,
    producer: DefectWriter | None = None,
) -> TraceInput:
    return TraceInput(
        kind=kind,
        position=entry.position,
        handle_id=entry.handle,
        tool=entry.tool,
        tool_call_id=entry.call_id,
        artifact_id=served.artifact_id,
        path=served.path,
        detail=detail,
        candidates=len(served.versions),
        producer=producer,
    )


def _open(run_root: Path, workspace: Path) -> tuple[_Index, FileToolResultJournal]:
    if not (run_root / ".agent-tool-results").is_dir():
        raise ValueError(
            f'"{run_root}" holds no .agent-tool-results directory: pass the run root of the '
            "service that ran the agent."
        )
    if not (workspace / ".agent-artifacts").is_dir():
        raise ValueError(f'"{workspace}" holds no .agent-artifacts directory.')
    return _index(ArtifactStore(workspace, read_only=True)), FileToolResultJournal(
        run_root, read_only=True
    )


def _resolve(index: _Index, artifact: str) -> tuple[ArtifactVersion, list[ArtifactVersion]]:
    by_id = index.by_artifact.get(artifact)
    if by_id:
        return by_id[-1], by_id
    by_path = index.by_path.get(artifact)
    if by_path:
        latest = max(by_path, key=lambda item: item.write_sequence)
        return latest, [latest]
    known = sorted(index.by_path)[:MAX_PATHS_IN_ERROR]
    raise ValueError(
        f'No recorded artifact has the id or path "{artifact}"; the recorded paths are {known}.'
    )


def _serve(entry: _Entry, index: _Index) -> list[_Served]:
    found: list[_Served] = []
    for path, artifact_id, versions, why in _served(
        entry.tool, entry.arguments, entry.output, index
    ):
        if not versions:
            unregistered = (
                entry.tool not in _ID_READS and why is not None and why.startswith("no recorded")
            )
            state = "unregistered-file" if unregistered else "dangling"
            found.append(_Served(state, path, artifact_id, [], why))
            continue
        runs = {_writer(item).agent_run_id for item in versions}
        single = len(versions) == 1 or (len(runs) == 1 and None not in runs)
        found.append(
            _Served("linked" if single else "ambiguous", path, artifact_id, versions, None)
        )
    return found


def _closure(
    index: _Index,
    entries: dict[str, list[_Entry]],
    versions: list[ArtifactVersion],
    journal: FileToolResultJournal,
) -> tuple[list[TraceProblem], dict[str, int], set[str]]:
    problems: list[TraceProblem] = []
    reads: dict[str, int] = {}
    read_ids: set[str] = set()
    for run, items in entries.items():
        for entry in items:
            if entry.tool not in READ_TOOLS or not entry.succeeded:
                continue
            for served in _serve(entry, index):
                reads[run] = reads.get(run, 0) + 1
                if served.state == "linked":
                    read_ids.add(served.versions[-1].artifact_id)
                elif served.state != "unregistered-file":
                    kind = (
                        ProblemKind.AMBIGUOUS_READ
                        if served.state == "ambiguous"
                        else ProblemKind.DANGLING_READ
                    )
                    problems.append(_read_problem(kind, run, entry, served))
    known = dict(entries)
    for version in versions:
        writer = _writer(version)
        written_by, call = writer.agent_run_id, writer.tool_call_id
        if call is None:
            continue
        if written_by is None:
            problems.append(_unlocatable(version, writer))
            continue
        if written_by not in known:
            known[written_by] = _entries(journal, written_by)
        if not any(item.call_id == call for item in known[written_by]):
            problems.append(_orphan(version, written_by, call))
    return problems, reads, read_ids


def _evidence(run_root: Path, index: _Index, runs: list[str]) -> list[EvidenceCheck]:
    history = index.store.verify_history()
    checks = [
        EvidenceCheck(
            name="artifact write history",
            ok=history.ok,
            detail=(
                f"{history.records} record(s), {history.chained} chained to the one before it"
                if history.ok
                else f"broken at record {history.broken_at}: {history.reason}"
            ),
        )
    ]
    audit_root = run_root / ".agent-audit-logs"
    audit = AuditTranscriptStore(run_root, read_only=True) if audit_root.is_dir() else None
    for run in runs:
        ledger = audit_root / f"{file_safe_name(run)}.jsonl"
        if audit is None or not ledger.is_file():
            checks.append(
                EvidenceCheck(
                    name=f"audit ledger of {run}", ok=None, detail="no audit ledger; not checked"
                )
            )
            continue
        broken = audit.chain_break(run)
        checks.append(
            EvidenceCheck(
                name=f"audit ledger of {run}",
                ok=broken is None,
                detail="chain verified" if broken is None else broken.message,
            )
        )
    return checks


def _deliverables(
    index: _Index,
    journal: FileToolResultJournal,
    versions: list[ArtifactVersion],
    read_ids: set[str],
    max_depth: int,
    run_root: Path,
) -> list[DeliverableTrace]:
    latest: dict[str, ArtifactVersion] = {}
    for version in versions:
        held = latest.get(version.relative_path)
        if held is None or version.write_sequence > held.write_sequence:
            latest[version.relative_path] = version
    found: list[DeliverableTrace] = []
    for path in sorted(latest)[:MAX_DELIVERABLES]:
        version = latest[path]
        writer = _writer(version)
        if version.artifact_id in read_ids or writer.tool_call_id is None:
            continue
        walker = _Walker(index, journal, max_depth, run_root)
        walker.walk(version, 0)
        found.append(
            DeliverableTrace(
                path=path,
                artifact_id=version.artifact_id,
                complete=not walker.problems,
                writes=len(walker.levels),
                sources=len(walker.sources),
                problems=len(walker.problems),
            )
        )
    return found


def _all_runs(journal: FileToolResultJournal, versions: list[ArtifactVersion]) -> list[str]:
    runs = set(journal.run_ids())
    runs.update(run for run in (_writer(item).agent_run_id for item in versions) if run is not None)
    return sorted(runs)


def _read_problem(
    kind: ProblemKind, run: str | None, entry: _Entry, served: _Served
) -> TraceProblem:
    if kind is ProblemKind.AMBIGUOUS_READ:
        runs = sorted({str(_writer(item).agent_run_id) for item in served.versions})
        detail = (
            f'Call "{entry.call_id}" read an artifact that {len(served.versions)} writes by '
            f"different runs ({', '.join(runs)}) produced; the records cannot tell which one "
            "it was served."
        )
    else:
        detail = (
            f'Call "{entry.call_id}" ({entry.tool}) read '
            f"{served.artifact_id or served.path or 'an artifact'}, but "
            f"{served.detail or 'no recorded write matches it'}."
        )
    return TraceProblem(
        kind=kind,
        run_id=run,
        tool_call_id=entry.call_id,
        position=entry.position,
        artifact_id=served.artifact_id,
        path=served.path,
        detail=detail,
    )


def _orphan(version: ArtifactVersion, run: str, call: str) -> TraceProblem:
    return TraceProblem(
        kind=ProblemKind.ORPHAN_VERSION,
        run_id=run,
        tool_call_id=call,
        artifact_id=version.artifact_id,
        path=version.relative_path,
        detail=(
            f'Version {version.write_sequence} of "{version.relative_path}" names call "{call}" '
            f'of run "{run}" as its writer, but the journal holds no entry for that call.'
        ),
    )


def _unlocatable(version: ArtifactVersion, writer: DefectWriter) -> TraceProblem:
    return TraceProblem(
        kind=ProblemKind.UNLOCATABLE_WRITER,
        tool_call_id=writer.tool_call_id,
        artifact_id=version.artifact_id,
        path=version.relative_path,
        detail=(
            f'Version {version.write_sequence} of "{version.relative_path}" records call '
            f'"{writer.tool_call_id}" as its writer but no run id, so the step cannot be found.'
        ),
    )


def _registered(version: ArtifactVersion, run: str | None) -> TraceSource:
    where = f'written by "{run}" outside any tool call' if run else "with no writer recorded"
    return TraceSource(
        kind="registered-artifact",
        run_id=run,
        artifact_id=version.artifact_id,
        path=version.relative_path,
        detail=f"a registered input, {where}",
    )


def _trace_result(target: str, version: ArtifactVersion, walker: _Walker) -> ArtifactTrace:
    levels = sorted(walker.levels, key=lambda item: (item.depth, item.write_position))
    ok = not walker.problems
    if ok:
        summary = (
            f'"{version.relative_path}" traces through {len(levels)} write(s) to '
            f"{len(walker.sources)} source(s); every arrow has a recorded witness."
        )
    else:
        kinds = sorted({item.kind.value for item in walker.problems})
        summary = (
            f'"{version.relative_path}" does not trace cleanly: {len(walker.problems)} problem(s) '
            f"({', '.join(kinds)})."
        )
    return ArtifactTrace(
        target=target,
        artifact_id=version.artifact_id,
        path=version.relative_path,
        ok=ok,
        levels=levels,
        sources=walker.sources,
        problems=walker.problems,
        not_examined=list(_NOT_EXAMINED),
        summary=summary,
    )


def _report_summary(
    ok: bool,
    intact: bool,
    problems: list[TraceProblem],
    deliverables: list[DeliverableTrace],
    runs: int,
) -> str:
    if ok:
        return (
            f"{runs} run(s) are traceable: the records are intact, no read is dangling or "
            f"ambiguous, no file version is orphaned, and {len(deliverables)} deliverable(s) "
            "each have a complete path to their sources."
        )
    parts = []
    if not intact:
        parts.append("a ledger fails its integrity check")
    if problems:
        kinds = sorted({item.kind.value for item in problems})
        parts.append(f"{len(problems)} problem(s) ({', '.join(kinds)})")
    open_paths = sum(1 for item in deliverables if not item.complete)
    if open_paths:
        parts.append(f"{open_paths} deliverable(s) have no complete path")
    return f"{runs} run(s) are not shown to be traceable: {'; '.join(parts)}."


def shown_by_turn(run_root: Path, run_id: str) -> dict[int, frozenset[str]] | None:
    """For each recorded model turn of a run, the tool calls whose results its request showed;
    None when the run's model turns were not recorded or a request body is gone."""

    envelopes = recorded_envelopes(run_root, run_id)
    if not envelopes:
        return None
    store = ModelTurnStore(run_root, read_only=True)
    found: dict[int, frozenset[str]] = {}
    for envelope in envelopes:
        try:
            body = store.get_request(envelope.request_manifest_sha256)
        except ValueError:
            return None
        observations = body.get("observations", []) if isinstance(body, dict) else []
        found[envelope.turn] = frozenset(
            item["tool_call_id"]
            for item in observations
            if isinstance(item, dict) and isinstance(item.get("tool_call_id"), str)
        )
    return found
