# Copyright (c) 2026 David Michael Indraputra

"""Ask whether restoring an earlier version of an artifact would have made the final state pass.

A repair replaces one recorded write of an artifact with another version of the same path, the
writes that followed it on that path are replayed from the journal, and the host's gate is run on
the resulting final state. No model runs. The answer is exact when three things hold: the journal
reproduces every recorded later version of the path from its predecessor, so replay is faithful;
nothing a model wrote after reading the replaced version could have depended on it; and the gate
reads only artifacts. Otherwise the result is unknown and says which condition failed. A
``sufficient`` result means this repair is enough for the gate on this record, not that the
repaired write was the only cause.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path

from pydantic import Field

from ..agent.verification import VerificationDecision, VerificationStatus
from ..foundations.contracts import StrictModel
from ..foundations.hashing import sha256_hex
from ..memory.context_projection import FileToolResultJournal
from ..tools.artifacts import ArtifactStore, ArtifactVersion
from .attribute_defect import DefectCheck, _writer, attribute_defect
from .attribute_lineage import READ_TOOLS, WRITE_TOOLS, _entries, _Entry

STATE_REPAIR_SCHEMA_VERSION = "agent-sdk-state-repair-v1"
MAX_CANDIDATES = 24
MAX_ALTERNATIVES_PER_PATH = 8
MAX_LISTED_OUTCOMES = 100
MAX_LISTED_DOWNSTREAM = 20
_ARTIFACT_ID_KEYS = ("artifact_id", "base_artifact_id", "draft_artifact_id")

type StateGate = Callable[[Mapping[str, bytes]], VerificationDecision | VerificationStatus | bool]


class RepairStatus(StrEnum):
    SUFFICIENT = "sufficient"
    NOT_SUFFICIENT = "not-sufficient"
    UNKNOWN = "unknown"


class StateRepair(StrictModel):
    """Replace the write behind ``replaced_sequence`` of ``path`` with version ``with_sequence``."""

    path: str
    replaced_sequence: int = Field(ge=1)
    with_sequence: int = Field(ge=1)


class DownstreamRead(StrictModel):
    run_id: str
    tool_call_id: str
    tool: str
    later_writes: list[str] = Field(default_factory=list)


class StateRepairOutcome(StrictModel):
    repairs: list[StateRepair]
    status: RepairStatus
    gate: VerificationStatus | None = None
    reasons: list[str] = Field(default_factory=list)
    downstream: list[DownstreamRead] = Field(default_factory=list)


class StateRepairReport(StrictModel):
    schema_version: str = STATE_REPAIR_SCHEMA_VERSION
    run_id: str
    scope: str = (
        "state level: later writes of the repaired path are replayed from the journal; no model "
        "was run and no tool was executed"
    )
    control: VerificationStatus
    control_reason: str
    candidates: list[StateRepair] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    outcomes: list[StateRepairOutcome] = Field(default_factory=list)
    outcomes_omitted: int = Field(default=0, ge=0)
    minimal_sufficient: list[list[StateRepair]] = Field(default_factory=list)
    gate_evaluations: int = Field(ge=0)
    summary: str


class _Cannot(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def assess_state_repairs(
    run_root: Path,
    workspace: Path,
    run_id: str,
    gate: StateGate,
    *,
    repairs: Sequence[StateRepair] | None = None,
    is_defective: DefectCheck | None = None,
    max_size: int = 2,
) -> StateRepairReport:
    """Find the smallest sets of restorations after which ``gate`` passes on the final state.

    ``repairs`` are the restorations to try; when none are given and ``is_defective`` is, each
    path whose latest version is defective is restored to its last clean version, replacing the
    write that introduced the defect. Sets of one are tried first; a pair is tried only when
    neither member is sufficient alone and the two paths differ, which is when the gate is the
    point where both can matter.
    """

    if max_size not in (1, 2):
        raise ValueError(f"max_size must be 1 or 2, got {max_size}.")
    if not (workspace / ".agent-artifacts").is_dir():
        raise ValueError(f'"{workspace}" holds no .agent-artifacts directory: pass the workspace.')
    if not (run_root / ".agent-tool-results").is_dir():
        raise ValueError(f'"{run_root}" holds no .agent-tool-results directory.')
    store = ArtifactStore(workspace, read_only=True)
    journal = FileToolResultJournal(run_root, read_only=True)
    world = _World(store, journal)
    skipped: list[str] = []
    if repairs is None:
        if is_defective is None:
            raise ValueError(
                "Give either the repairs to try or a defect check to derive them from."
            )
        candidates = _derive(workspace, store, is_defective, skipped)
    else:
        candidates = list(repairs)
    if len(candidates) > MAX_CANDIDATES:
        skipped.append(
            f"{len(candidates) - MAX_CANDIDATES} candidate(s) beyond the limit of {MAX_CANDIDATES}."
        )
        candidates = candidates[:MAX_CANDIDATES]
    if len({item.model_dump_json() for item in candidates}) != len(candidates):
        raise ValueError("The same restoration was given twice.")
    evaluator = _Evaluator(world, gate)
    control = evaluator.control()
    outcomes: list[StateRepairOutcome] = []
    if control[0] is VerificationStatus.FAIL:
        outcomes = _search(evaluator, candidates, max_size)
    minimal = [item.repairs for item in outcomes if item.status is RepairStatus.SUFFICIENT]
    shown = outcomes[:MAX_LISTED_OUTCOMES]
    return StateRepairReport(
        run_id=run_id,
        control=control[0],
        control_reason=control[1],
        candidates=candidates,
        skipped=skipped,
        outcomes=shown,
        outcomes_omitted=len(outcomes) - len(shown),
        minimal_sufficient=minimal,
        gate_evaluations=evaluator.evaluations,
        summary=_summary(run_id, control, candidates, outcomes, minimal),
    )


class _World:
    def __init__(self, store: ArtifactStore, journal: FileToolResultJournal) -> None:
        self.store = store
        self.journal = journal
        self.entries = {run: _entries(journal, run) for run in journal.run_ids()}
        self.calls = {
            (run, entry.call_id): entry for run, items in self.entries.items() for entry in items
        }

    def final_state(self) -> dict[str, bytes]:
        return {
            path: self.store.read_bytes(self.store.history(path)[-1].sha256)
            for path in self.store.paths()
        }


class _Evaluator:
    def __init__(self, world: _World, gate: StateGate) -> None:
        self._world = world
        self._gate = gate
        self._final = world.final_state()
        self._replayed: dict[tuple[str, int, int], bytes | _Cannot] = {}
        self.evaluations = 0

    def control(self) -> tuple[VerificationStatus, str]:
        status = self._run(self._final)
        reason = {
            VerificationStatus.FAIL: "The gate fails on the recorded final state.",
            VerificationStatus.PASS: (
                "The gate passes on the recorded final state, so there is no failure for a "
                "repair to explain."
            ),
            VerificationStatus.UNKNOWN: (
                "The gate could not decide on the recorded final state, so no repair can be "
                "judged against it."
            ),
        }[status]
        return status, reason

    def outcome(self, repairs: Sequence[StateRepair]) -> StateRepairOutcome:
        state = dict(self._final)
        reasons: list[str] = []
        downstream: list[DownstreamRead] = []
        for repair in repairs:
            replayed = self._replay(repair)
            if isinstance(replayed, _Cannot):
                reasons.append(f'"{repair.path}": {replayed.reason}')
                continue
            state[repair.path] = replayed
            downstream += self._downstream(repair)
        if reasons:
            return StateRepairOutcome(
                repairs=list(repairs), status=RepairStatus.UNKNOWN, reasons=reasons
            )
        gate = self._run(state)
        if downstream:
            return StateRepairOutcome(
                repairs=list(repairs),
                status=RepairStatus.UNKNOWN,
                gate=gate,
                reasons=[
                    f"{len(downstream)} read(s) of the replaced version were followed by writes "
                    "the replay cannot recompute, so the state result may not hold; the gate "
                    f"result on the replayed state alone was {gate.value}."
                ],
                downstream=downstream[:MAX_LISTED_DOWNSTREAM],
            )
        if gate is VerificationStatus.UNKNOWN:
            return StateRepairOutcome(
                repairs=list(repairs),
                status=RepairStatus.UNKNOWN,
                gate=gate,
                reasons=["The gate could not decide on the repaired state."],
            )
        status = (
            RepairStatus.SUFFICIENT
            if gate is VerificationStatus.PASS
            else RepairStatus.NOT_SUFFICIENT
        )
        return StateRepairOutcome(repairs=list(repairs), status=status, gate=gate)

    def _run(self, state: Mapping[str, bytes]) -> VerificationStatus:
        self.evaluations += 1
        return _status(self._gate(state))

    def _replay(self, repair: StateRepair) -> bytes | _Cannot:
        key = (repair.path, repair.replaced_sequence, repair.with_sequence)
        if key not in self._replayed:
            try:
                self._replayed[key] = self._replay_chain(repair)
            except _Cannot as error:
                self._replayed[key] = error
        return self._replayed[key]

    def _replay_chain(self, repair: StateRepair) -> bytes:
        versions = self._world.store.history(repair.path)
        by_sequence = {item.sequence: index for index, item in enumerate(versions)}
        for name, value in (
            ("replaced", repair.replaced_sequence),
            ("replacement", repair.with_sequence),
        ):
            if value not in by_sequence:
                raise _Cannot(f"has no version with sequence {value} ({name} version).")
        start = by_sequence[repair.replaced_sequence]
        content = self._world.store.read_bytes(versions[by_sequence[repair.with_sequence]].sha256)
        for index in range(start + 1, len(versions)):
            previous = self._world.store.read_bytes(versions[index - 1].sha256)
            recorded = versions[index].sha256
            call = self._call_of(versions[index])
            if sha256_hex(_apply(call, previous)) != recorded:
                raise _Cannot(
                    f"the journaled call that wrote version {versions[index].sequence} does not "
                    "reproduce it from the version before it, so replay is not faithful."
                )
            content = _apply(call, content)
        return content

    def _call_of(self, version: ArtifactVersion) -> _Entry:
        writer = _writer(version)
        entry = self._world.calls.get((writer.agent_run_id or "", writer.tool_call_id or ""))
        if entry is None:
            raise _Cannot(
                f"version {version.sequence} has no journaled call, so it cannot be replayed."
            )
        return entry

    def _downstream(self, repair: StateRepair) -> list[DownstreamRead]:
        versions = self._world.store.history(repair.path)
        affected = {
            item.artifact_id for item in versions if item.sequence >= repair.replaced_sequence
        }
        replaced = next(item for item in versions if item.sequence == repair.replaced_sequence)
        writer = _writer(replaced)
        origin = self._world.calls.get((writer.agent_run_id or "", writer.tool_call_id or ""))
        written = origin.position if origin is not None else 0
        found: list[DownstreamRead] = []
        for run, entries in self._world.entries.items():
            for entry in entries:
                if entry.tool not in READ_TOOLS or not self._reads(entry, repair.path, affected):
                    continue
                if run == writer.agent_run_id and entry.position <= written:
                    continue
                later = [
                    other.call_id
                    for other in entries
                    if other.position > entry.position and other.tool in WRITE_TOOLS
                ]
                if later:
                    found.append(
                        DownstreamRead(
                            run_id=run,
                            tool_call_id=entry.call_id,
                            tool=entry.tool,
                            later_writes=later[:MAX_LISTED_DOWNSTREAM],
                        )
                    )
        return found

    @staticmethod
    def _reads(entry: _Entry, path: str, affected: set[str]) -> bool:
        arguments = entry.arguments
        if any(arguments.get(key) in affected for key in _ARTIFACT_ID_KEYS):
            return True
        named = arguments.get("path")
        return isinstance(named, str) and (named == path or named.endswith(f"/{path}"))


def _apply(entry: _Entry, previous: bytes) -> bytes:
    arguments = entry.arguments
    if entry.tool == "write_draft":
        content = arguments.get("content")
        if not isinstance(content, str):
            raise _Cannot(f'call "{entry.call_id}" has no text content to replay.')
        return content.encode("utf-8")
    if entry.tool == "edit_draft":
        old, new = arguments.get("old_text"), arguments.get("new_text")
        if not isinstance(old, str) or not isinstance(new, str) or not old:
            raise _Cannot(f'call "{entry.call_id}" has no edit to replay.')
        text = previous.decode("utf-8", errors="replace")
        count = text.count(old)
        replace_all = bool(arguments.get("replace_all", False))
        if count == 0:
            raise _Cannot(
                f'edit call "{entry.call_id}" looks for text that the replaced content does not '
                "contain, so the edit depended on what was replaced."
            )
        if count > 1 and not replace_all:
            raise _Cannot(f'edit call "{entry.call_id}" is ambiguous on the replaced content.')
        updated = text.replace(old, new) if replace_all else text.replace(old, new, 1)
        return updated.encode("utf-8")
    raise _Cannot(f'tool "{entry.tool}" ({entry.call_id}) writes in a way replay cannot redo.')


def _search(
    evaluator: _Evaluator, candidates: Sequence[StateRepair], max_size: int
) -> list[StateRepairOutcome]:
    outcomes = [evaluator.outcome([item]) for item in candidates]
    if max_size < 2:
        return outcomes
    solved = {item.repairs[0].path for item in outcomes if item.status is RepairStatus.SUFFICIENT}
    for first, second in itertools.combinations(candidates, 2):
        if first.path == second.path or first.path in solved or second.path in solved:
            continue
        outcomes.append(evaluator.outcome([first, second]))
    return outcomes


def _derive(
    workspace: Path, store: ArtifactStore, is_defective: DefectCheck, skipped: list[str]
) -> list[StateRepair]:
    found: list[StateRepair] = []
    for path in store.paths():
        attribution = attribute_defect(workspace, path, is_defective)
        if attribution.ok or attribution.introduced_by is None:
            continue
        if attribution.last_clean is None:
            skipped.append(
                f'"{path}" was defective from its first version; there is no clean one to restore.'
            )
            continue
        defective = [attribution.introduced_by, *attribution.later_writers]
        found.extend(
            StateRepair(
                path=path,
                replaced_sequence=writer.sequence,
                with_sequence=attribution.last_clean.sequence,
            )
            for writer in defective[:MAX_ALTERNATIVES_PER_PATH]
        )
    return found


def _status(result: VerificationDecision | VerificationStatus | bool) -> VerificationStatus:
    if isinstance(result, VerificationDecision):
        return result.status
    if isinstance(result, VerificationStatus):
        return result
    return VerificationStatus.PASS if result else VerificationStatus.FAIL


def _summary(
    run_id: str,
    control: tuple[VerificationStatus, str],
    candidates: Sequence[StateRepair],
    outcomes: Sequence[StateRepairOutcome],
    minimal: Sequence[Iterable[StateRepair]],
) -> str:
    if control[0] is not VerificationStatus.FAIL:
        return f'Run "{run_id}": no repair was tried. {control[1]}'
    if not candidates:
        return f'Run "{run_id}": the gate fails but there was no repair to try.'
    unknown = sum(item.status is RepairStatus.UNKNOWN for item in outcomes)
    if minimal:
        named = "; ".join(
            " + ".join(f'"{r.path}" v{r.replaced_sequence}->v{r.with_sequence}' for r in family)
            for family in minimal
        )
        return (
            f'Run "{run_id}": {len(minimal)} minimal set(s) of restorations make the gate pass: '
            f"{named}. {unknown} of {len(outcomes)} tried could not be decided."
        )
    return (
        f'Run "{run_id}": none of the {len(outcomes)} restoration set(s) tried makes the gate '
        f"pass; {unknown} could not be decided."
    )
