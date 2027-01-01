# Copyright (c) 2026 David Michael Indraputra

"""Find every run that received something a bad run produced, directly or through other runs.

``attribute_lineage`` walks backwards from a failure to its origin. This walks forwards from an
origin to everything it reached, so that a problem found late can be contained. Being reached is
exposure, not damage: a run that read a bad file may have ignored it or corrected it.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..memory.context_projection import FileToolResultJournal
from ..tools.artifacts import ArtifactStore, ArtifactVersion
from .agent_handoffs import AgentHandoff, recorded_handoffs
from .attribute_defect import DefectWriter, _writer
from .files_behind_result import versions_used
from .lineage_records import READ_TOOLS, ContentCheck, _entries, _Entry, _Index, _index, _served

IMPACT_SCHEMA_VERSION = "agent-sdk-impact-v1"
DEFAULT_MAX_RUNS = 500


class ExposureKind(StrEnum):
    ARTIFACT_READ = "artifact-read"
    TASK_TEXT = "task-text"
    AGENT_ANSWER = "agent-answer"
    GIVEN_ANSWER = "given-answer"


class Exposure(StrictModel):
    """One way something from an affected run reached another run."""

    kind: ExposureKind
    from_run_id: str
    tool_call_id: str | None = None
    path: str | None = None
    sequence: int | None = None
    certain: bool = True


class ExposedRun(StrictModel):
    """A run that was reached, by how many steps, and the first call after which it could act on
    what it received (0: from its start)."""

    run_id: str
    depth: int = Field(ge=1)
    from_position: int = Field(ge=0)
    exposures: list[Exposure]


class AffectedArtifact(StrictModel):
    """A version written by an affected run after it was exposed.

    ``defective`` is what the caller's check says of its content, or None when none was given.
    """

    path: str
    sequence: int = Field(ge=1)
    writer: DefectWriter
    latest: bool
    defective: bool | None = None


class ImpactReport(StrictModel):
    schema_version: str = IMPACT_SCHEMA_VERSION
    run_id: str
    tool_call_id: str | None = None
    exposed: list[ExposedRun] = Field(default_factory=list)
    artifacts: list[AffectedArtifact] = Field(default_factory=list)
    truncated: bool = False
    not_examined: list[str] = Field(default_factory=list)
    summary: str


def runs_reached(run_root: Path, workspace: Path) -> Callable[[str], list[str]]:
    """A function from a run id to the runs its output has reached so far, for a live team."""

    def reached(run_id: str) -> list[str]:
        try:
            report = trace_impact(run_root, workspace, run_id)
        except ValueError:
            return []
        return [item.run_id for item in report.exposed]

    return reached


class _Reach:
    def __init__(self) -> None:
        self.position: dict[str, int] = {}
        self.depth: dict[str, int] = {}
        self.exposures: dict[str, list[Exposure]] = {}


def trace_impact(
    run_root: Path,
    workspace: Path,
    run_id: str,
    *,
    tool_call_id: str | None = None,
    is_defective: ContentCheck | None = None,
    max_runs: int = DEFAULT_MAX_RUNS,
) -> ImpactReport:
    """Every run reached by what ``run_id`` produced from ``tool_call_id`` on, or from its start.

    Followed links are reads of the artifact versions it wrote, the tasks it gave other agents and
    the answers it gave back or that were passed on. ``is_defective`` marks which affected versions
    still fail a check; it does not stop the walk, since a defect can change form on the way.
    """

    if max_runs < 1:
        raise ValueError(f"max_runs must be at least 1, got {max_runs}.")
    if not (run_root / ".agent-tool-results").is_dir():
        raise ValueError(
            f'"{run_root}" holds no .agent-tool-results directory: pass the run root of the '
            "service that ran the agent."
        )
    notes: list[str] = []
    if (workspace / ".agent-artifacts").is_dir():
        index = _index(ArtifactStore(workspace, read_only=True))
    else:
        index = None
        notes.append(f'"{workspace}" holds no artifact store, so no file or artifact was followed.')
    journal = FileToolResultJournal(run_root, read_only=True)
    calls = {run: _entries(journal, run) for run in journal.run_ids()}
    start = 0
    if tool_call_id is not None:
        found = _position(calls.get(run_id, []), tool_call_id)
        if found is None:
            raise ValueError(f'Run "{run_id}" recorded no call "{tool_call_id}".')
        start = found
    handoffs = recorded_handoffs(run_root)
    if run_id not in calls and not any(
        run_id
        in {item.sender_run_id, item.receiver_run_id, *(source.run_id for source in item.sources)}
        for item in handoffs
    ):
        raise ValueError(f'"{run_root}" holds no call and no handoff of a run "{run_id}".')
    readers = _readers(calls, index) if index is not None else {}
    reach, truncated = _walk(run_id, start, calls, index, handoffs, readers, max_runs)
    artifacts = _affected(reach, calls, index, is_defective) if index is not None else []
    notes.append(
        "Only recorded links were followed: a file read by a shell command, session history and "
        "memory can also carry a bad value and are not seen here."
    )
    exposed = [
        ExposedRun(
            run_id=run,
            depth=reach.depth[run],
            from_position=reach.position[run],
            exposures=reach.exposures[run],
        )
        for run in sorted(reach.exposures, key=lambda item: (reach.depth[item], item))
    ]
    return ImpactReport(
        run_id=run_id,
        tool_call_id=tool_call_id,
        exposed=exposed,
        artifacts=artifacts,
        truncated=truncated,
        not_examined=notes,
        summary=_summary(run_id, exposed, artifacts, is_defective is not None, truncated),
    )


type _Readers = dict[str, list[tuple[str, _Entry, bool]]]


def _readers(calls: dict[str, list[_Entry]], index: _Index) -> _Readers:
    found: _Readers = {}
    for run, entries in calls.items():
        for entry in entries:
            for versions in versions_used(entry.result, index.by_path).values():
                for version in versions:
                    found.setdefault(version.occurrence_id, []).append(
                        (run, entry, len(versions) == 1)
                    )
            if entry.tool not in READ_TOOLS or not entry.succeeded:
                continue
            for _, _, versions, _ in _served(entry.tool, entry.arguments, entry.output, index):
                for version in versions:
                    found.setdefault(version.occurrence_id, []).append(
                        (run, entry, len(versions) == 1)
                    )
    return found


def _walk(
    start_run: str,
    start: int,
    calls: dict[str, list[_Entry]],
    index: _Index | None,
    handoffs: list[AgentHandoff],
    readers: _Readers,
    max_runs: int,
) -> tuple[_Reach, bool]:
    reach = _Reach()
    reach.position[start_run], reach.depth[start_run] = start, 0
    waiting = deque([start_run])
    truncated = False
    while waiting:
        run = waiting.popleft()
        links = [
            *_reads(run, reach.position[run], calls, index, readers),
            *_handed(run, reach.position[run], calls, handoffs),
        ]
        for target, position, exposure in links:
            if target == run or target == start_run:
                continue
            if target not in reach.position and len(reach.position) > max_runs:
                truncated = True
                continue
            seen = reach.exposures.setdefault(target, [])
            if exposure not in seen:
                seen.append(exposure)
            if target not in reach.position:
                reach.depth[target] = reach.depth[run] + 1
            elif reach.position[target] <= position:
                continue
            reach.position[target] = position
            waiting.append(target)
    return reach, truncated


def _written(
    run: str, position: int, calls: dict[str, list[_Entry]], index: _Index | None
) -> list[ArtifactVersion]:
    if index is None:
        return []
    found = []
    for versions in index.by_path.values():
        for version in versions:
            writer = _writer(version)
            if writer.agent_run_id != run:
                continue
            at = _position(calls.get(run, []), writer.tool_call_id)
            if at is None or at >= position:
                found.append(version)
    return found


def _reads(
    run: str,
    position: int,
    calls: dict[str, list[_Entry]],
    index: _Index | None,
    readers: _Readers,
) -> list[tuple[str, int, Exposure]]:
    return [
        (
            reader,
            entry.position,
            Exposure(
                kind=ExposureKind.ARTIFACT_READ,
                from_run_id=run,
                tool_call_id=entry.call_id,
                path=version.relative_path,
                sequence=version.sequence,
                certain=certain,
            ),
        )
        for version in _written(run, position, calls, index)
        for reader, entry, certain in readers.get(version.occurrence_id, [])
    ]


def _handed(
    run: str, position: int, calls: dict[str, list[_Entry]], handoffs: list[AgentHandoff]
) -> list[tuple[str, int, Exposure]]:
    found: list[tuple[str, int, Exposure]] = []
    for item in handoffs:
        call = item.sender_tool_call_id
        if item.sender_run_id == run:
            at = _position(calls.get(run, []), call)
            if at is None or at >= position:
                task = Exposure(kind=ExposureKind.TASK_TEXT, from_run_id=run, tool_call_id=call)
                found.append((item.receiver_run_id, 0, task))
        if item.receiver_run_id == run and item.sender_run_id is not None:
            at = _collected(calls.get(item.sender_run_id, []), run, call)
            answer = Exposure(kind=ExposureKind.AGENT_ANSWER, from_run_id=run, tool_call_id=call)
            found.append((item.sender_run_id, at, answer))
        if any(source.run_id == run for source in item.sources):
            given = Exposure(kind=ExposureKind.GIVEN_ANSWER, from_run_id=run)
            found.append((item.receiver_run_id, 0, given))
    return found


def _collected(entries: list[_Entry], helper: str, call: str | None) -> int:
    named = [item.position for item in entries if item.output.get("agent_run_id") == helper]
    return min(named) if named else (_position(entries, call) or 0)


def _position(entries: list[_Entry], call_id: str | None) -> int | None:
    return next((item.position for item in entries if item.call_id == call_id), None)


def _affected(
    reach: _Reach,
    calls: dict[str, list[_Entry]],
    index: _Index | None,
    check: ContentCheck | None,
) -> list[AffectedArtifact]:
    if index is None:
        return []
    found = []
    for run, position in reach.position.items():
        for version in _written(run, position, calls, index):
            last = max(item.sequence for item in index.by_path[version.relative_path])
            content = index.store.read_bytes(version.sha256) if check is not None else b""
            found.append(
                AffectedArtifact(
                    path=version.relative_path,
                    sequence=version.sequence,
                    writer=_writer(version),
                    latest=version.sequence == last,
                    defective=check(version.relative_path, content) if check else None,
                )
            )
    return sorted(found, key=lambda item: (item.path, item.sequence))


def _summary(
    run_id: str,
    exposed: list[ExposedRun],
    artifacts: list[AffectedArtifact],
    checked: bool,
    truncated: bool,
) -> str:
    current = [item for item in artifacts if item.latest]
    text = (
        f'{len(exposed)} other run(s) received something from run "{run_id}", up to '
        f"{max((item.depth for item in exposed), default=0)} step(s) away. {len(current)} current "
        "file(s) were written by an affected run"
    )
    if checked:
        text += f", and {sum(bool(item.defective) for item in current)} of them fail the check"
    return text + ("; the run limit was reached, so more may exist." if truncated else ".")
