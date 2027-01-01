# Copyright (c) 2026 David Michael Indraputra

"""Walk from a failing run to every origin its records support, one defective input at a time."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_json, sha256_hex
from ..memory.context_projection import FileToolResultJournal
from .agent_handoffs import AgentHandoff, RunText, recorded_handoffs
from .attribute_defect import DefectWriter
from .files_behind_result import FilesBehindResult, files_behind_result
from .lineage_records import (
    READ_TOOLS,
    ContentCheck,
    InputKind,
    InputRef,
    LineageHop,
    LineageRead,
    OriginKind,
    ResultCheck,
    _entries,
    _Entry,
    _Index,
    _inputs,
    _reads,
    text_fails,
)

MAX_PATHS = 200
START = "task"
_MAY_REPEAT = frozenset(
    {InputKind.PROCESS_OUTPUT, InputKind.TOOL_RESULT, InputKind.UNREGISTERED_FILE, InputKind.MEMORY}
)


class LineageOrigin(StrictModel):
    """Another place a defect entered, besides the one the main path ends at.

    ``may_repeat_call`` names an earlier defective input of the same run that this one may only
    pass on. Without it, nothing recorded ties this origin to the others.
    """

    kind: OriginKind
    run_id: str | None = None
    writer: DefectWriter | None = None
    input: InputRef | None = None
    reached_from_run: str
    reached_from_call: str
    hops: int = Field(ge=1)
    ambiguous: bool = False
    may_repeat_call: str | None = None
    reason: str


@dataclass
class TracedPath:
    """One path upstream: the runs it passed and where and why it ended."""

    hops: list[LineageHop] = field(default_factory=list)
    kind: OriginKind = OriginKind.NONE
    run_id: str | None = None
    writer: DefectWriter | None = None
    input: InputRef | None = None
    reason: str = ""
    settled: bool = True
    returned: bool = False


@dataclass(frozen=True)
class _Branch:
    position: int
    read: LineageRead | None = None
    ref: InputRef | None = None

    @property
    def call_id(self) -> str:
        if self.read is not None:
            return self.read.tool_call_id
        assert self.ref is not None
        return self.ref.tool_call_id

    @property
    def source(self) -> tuple[object, ...]:
        if self.read is not None:
            return ("read", *(item.write_sequence for item in self.read.candidates))
        assert self.ref is not None
        if self.ref.derived_from_run_id is not None:
            return ("run", self.ref.derived_from_run_id)
        return ("call", self.ref.derived_from_handle or self.ref.handle_id)


@dataclass(frozen=True)
class _Received:
    entries: list[_Entry]
    count: int
    branches: list[_Branch]
    repeated: list[InputRef]
    unchecked: int
    notes: list[str]


@dataclass(frozen=True)
class _Visit:
    run_id: str
    before: int | None
    followed: _Branch
    path: frozenset[str]
    depth: int


class HandoffLinks:
    """Which run another agent's answer came from, by the call or the task that carried it."""

    def __init__(self, run_root: Path) -> None:
        self.texts = RunText(run_root)
        self._handoffs = recorded_handoffs(run_root)

    def received(self, run_id: str) -> AgentHandoff | None:
        return next((item for item in self._handoffs if item.receiver_run_id == run_id), None)

    def answering(self, run_id: str, entry: _Entry) -> list[str]:
        """The runs whose answers a tool result of ``run_id`` may carry."""

        named = entry.output.get("agent_run_id")
        return [
            item.receiver_run_id
            for item in self._handoffs
            if item.sender_run_id == run_id
            and (item.sender_tool_call_id == entry.call_id or item.receiver_run_id == named)
        ]


class LineageTracer:
    def __init__(
        self,
        journal: FileToolResultJournal,
        index: _Index,
        is_defective: ContentCheck,
        is_defective_result: ResultCheck | None,
        links: HandoffLinks,
        max_depth: int,
    ) -> None:
        self._journal = journal
        self._index = index
        self._content_check = is_defective
        self._result_check = is_defective_result
        self._links = links
        self._max_depth = max_depth
        self._entries: dict[str, list[_Entry]] = {}
        self._received: dict[str, _Received] = {}
        self._visits: deque[_Visit] = deque()
        self.truncated = False

    def entries(self, run_id: str) -> list[_Entry]:
        if run_id not in self._entries:
            self._entries[run_id] = _entries(self._journal, run_id)
        return self._entries[run_id]

    def trace(
        self,
        run_id: str,
        *,
        start: _Branch | None = None,
        before: int | None = None,
        path: frozenset[str] = frozenset(),
        depth: int = 0,
    ) -> TracedPath:
        traced = TracedPath()
        current = run_id
        while True:
            path |= {current}
            received = self._receive(current, before)
            branch = start or next(iter(received.branches), None)
            start = None
            if branch is None:
                self._end_at_run(traced, current, received)
                return traced
            if traced.hops and traced.hops[-1].ambiguous:
                traced.hops[-1] = traced.hops[-1].model_copy(update={"ambiguous": False})
            self._visits.append(_Visit(current, before, branch, path, depth + len(traced.hops)))
            following = (
                self._follow_read(traced, current, received, branch.read, path)
                if branch.read is not None
                else self._follow_input(traced, current, received, branch.ref, path)
            )
            if following is None:
                return traced
            if depth + len(traced.hops) >= self._max_depth:
                traced.reason = f"The trace stopped at the depth limit of {self._max_depth} hops."
                traced.settled = False
                return traced
            current, before = following

    def others(self, main: TracedPath) -> list[LineageOrigin]:
        """Every further origin reached by the defective inputs the paths so far left aside."""

        known = {_origin_key(main)} if main.hops else set()
        followed: set[tuple[str, tuple[object, ...]]] = set()
        found: list[LineageOrigin] = []
        paths = 0
        while self._visits:
            visit = self._visits.popleft()
            followed.add((visit.run_id, visit.followed.source))
            for branch in self._receive(visit.run_id, visit.before).branches:
                if (visit.run_id, branch.source) in followed:
                    continue
                if paths >= MAX_PATHS:
                    self.truncated = True
                    return found
                paths += 1
                followed.add((visit.run_id, branch.source))
                traced = self.trace(
                    visit.run_id,
                    start=branch,
                    before=visit.before,
                    path=visit.path,
                    depth=visit.depth,
                )
                key = _origin_key(traced)
                if key in known or (traced.returned and traced.writer is None):
                    continue
                known.add(key)
                found.append(self._other(visit, branch, traced))
        return found

    def _other(self, visit: _Visit, branch: _Branch, traced: TracedPath) -> LineageOrigin:
        return LineageOrigin(
            kind=traced.kind,
            run_id=traced.run_id,
            writer=traced.writer if traced.kind is OriginKind.ARTIFACT_WRITE else None,
            input=traced.input,
            reached_from_run=visit.run_id,
            reached_from_call=branch.call_id,
            hops=max(1, len(traced.hops)),
            ambiguous=any(hop.ambiguous for hop in traced.hops),
            may_repeat_call=self._may_repeat(traced),
            reason=traced.reason,
        )

    def _may_repeat(self, traced: TracedPath) -> str | None:
        if traced.run_id is None:
            return None
        position: int | None = None
        if traced.writer is not None:
            position = self._position(traced.run_id, traced.writer.tool_call_id)
        elif traced.input is not None and traced.input.kind in _MAY_REPEAT:
            position = traced.input.position
        if position is None:
            return None
        earlier = self._receive(traced.run_id, position).branches
        return earlier[0].call_id if earlier else None

    def _receive(self, run_id: str, before: int | None) -> _Received:
        full = self._received.get(run_id)
        if full is None:
            full = self._received[run_id] = self._read_all(run_id)
        if before is None:
            return full
        return _Received(
            entries=full.entries,
            count=full.count,
            branches=[item for item in full.branches if item.position < before],
            repeated=[item for item in full.repeated if item.position < before],
            unchecked=full.unchecked,
            notes=full.notes,
        )

    def _read_all(self, run_id: str) -> _Received:
        entries = self.entries(run_id)
        reads = _reads(entries, self._index, self._content_check)
        served = {item.position for item in reads if item.candidates}
        unmatched = {
            item.position: item.path or item.artifact_id
            for item in reads
            if item.position not in served and item.tool in READ_TOOLS
        }
        inputs = _inputs(self._journal, entries, self._result_check, unmatched)
        given, notes, unread = self._given(run_id)
        defective = [
            answer
            for item in inputs
            if item.defective and not item.in_arguments
            for answer in self._answers(run_id, item)
        ]
        branches = [
            *(_Branch(item.position, read=item) for item in reads if item.defective),
            *(_Branch(item.position, ref=item) for item in [*given, *defective]),
        ]
        return _Received(
            entries=entries,
            count=len(reads) + len(inputs) - len(unmatched),
            branches=sorted(branches, key=lambda item: (item.position, item.read is None)),
            repeated=[item for item in inputs if item.defective and item.in_arguments],
            unchecked=(len(inputs) if self._result_check is None else 0) + unread,
            notes=notes,
        )

    def _given(self, run_id: str) -> tuple[list[InputRef], list[str], int]:
        """The earlier answers a run was started with that fail the check, and what is unclear."""

        check = self._result_check
        handoff = self._links.received(run_id)
        if check is None:
            return [], [], len(handoff.sources) if handoff is not None else 0
        found: list[InputRef] = []
        unread = 0
        for source in handoff.sources if handoff is not None else []:
            answer = self._links.texts.answer(source.run_id) if source.run_id else None
            if answer is None:
                unread += 1
            elif text_fails(check, START, answer):
                found.append(
                    InputRef(
                        kind=InputKind.AGENT_ANSWER,
                        position=0,
                        handle_id=START,
                        tool=START,
                        tool_call_id=START,
                        source=source.label,
                        content_sha256=sha256_hex(canonical_json(answer)),
                        derived_from_run_id=source.run_id,
                        defective=True,
                    )
                )
        task = self._links.texts.task(run_id)
        if found or task is None or not text_fails(check, START, task):
            return found, [], unread
        sender = handoff.sender_run_id if handoff is not None else None
        by = f'run "{sender}"' if sender is not None else "its caller"
        note = (
            f'The task text that {by} gave run "{run_id}" also fails the check, so the defect may '
            "have come from there."
        )
        return found, [note], unread

    def _answers(self, run_id: str, ref: InputRef) -> list[InputRef]:
        check = self._result_check
        entry = next(item for item in self.entries(run_id) if item.position == ref.position)
        if check is None or ref.kind is not InputKind.TOOL_RESULT:
            return [ref]
        answering = [
            run
            for run in self._links.answering(run_id, entry)
            if text_fails(check, entry.tool, self._links.texts.answer(run) or "")
        ]
        return [
            ref.model_copy(update={"kind": InputKind.AGENT_ANSWER, "derived_from_run_id": run})
            for run in answering
        ] or [ref]

    def _end_at_run(self, traced: TracedPath, run_id: str, received: _Received) -> None:
        extra = [
            *(
                f'The arguments of call "{item.tool_call_id}" ({item.tool}) already fail the '
                "check, so its result was not taken for the source."
                for item in received.repeated[:3]
            ),
            *received.notes,
        ]
        if not traced.hops:
            if received.repeated:
                first = received.repeated[0]
                traced.hops.append(
                    LineageHop(
                        run_id=run_id,
                        reads=received.count,
                        defective_input=first,
                        ambiguous=True,
                    )
                )
                traced.input, traced.run_id, traced.settled = first, run_id, False
                traced.reason = (
                    f'The defect is in both the arguments and the result of call "'
                    f'{first.tool_call_id}" ({first.tool}) of run "{run_id}"; the records do not '
                    "show whether the agent brought it in or only asked about it."
                )
                return
            traced.reason = " ".join(
                [
                    f'Run "{run_id}" read no version that fails the check and made no retrieval '
                    "that fails the result check.",
                    *_unchecked(received.unchecked),
                    *extra,
                ]
            )
            return
        traced.settled = not received.unchecked and not received.notes
        if received.unchecked:
            traced.reason = (
                f'Run "{run_id}" read no version that fails the check, so the defect began in its '
                f"own output or in one of the {received.unchecked} other input(s) it received, "
                "which were not checked."
            )
        else:
            traced.reason = (
                f'Run "{run_id}" read no version that fails the check and made no retrieval that '
                "fails the result check, so the defect began in its own output."
            )
        traced.reason = " ".join([traced.reason, *extra])

    def _follow_read(
        self,
        traced: TracedPath,
        run_id: str,
        received: _Received,
        read: LineageRead,
        path: frozenset[str],
    ) -> tuple[str, int | None] | None:
        writer_runs = {item.agent_run_id for item in read.candidates}
        one_run = len(writer_runs) == 1 and None not in writer_runs
        traced.hops.append(
            LineageHop(
                run_id=run_id,
                reads=received.count,
                defective_read=read,
                ambiguous=not read.unique,
            )
        )
        if not read.unique and not one_run:
            traced.kind, traced.writer, traced.run_id = OriginKind.NONE, None, None
            traced.settled = False
            traced.reason = (
                f'{len(read.candidates)} writes produced the defective version read by "{run_id}"; '
                "the records cannot tell which one was served."
            )
            return None
        writer = read.candidates[-1]
        traced.kind, traced.writer, traced.input = OriginKind.ARTIFACT_WRITE, writer, None
        traced.run_id = upstream = writer.agent_run_id
        if upstream is None:
            traced.reason = "The writer recorded no run id."
            return None
        if upstream in path:
            traced.returned = True
            traced.reason = f'The trace returned to run "{upstream}".'
            return None
        written = [self._position(upstream, item.tool_call_id) for item in read.candidates]
        return upstream, min((item for item in written if item is not None), default=None)

    def _follow_input(
        self,
        traced: TracedPath,
        run_id: str,
        received: _Received,
        ref: InputRef | None,
        path: frozenset[str],
    ) -> tuple[str, int | None] | None:
        assert ref is not None
        traced.hops.append(LineageHop(run_id=run_id, reads=received.count, defective_input=ref))
        traced.writer, traced.input, traced.run_id = None, ref, run_id
        if ref.kind is InputKind.AGENT_ANSWER:
            answering = ref.derived_from_run_id
            assert answering is not None
            if answering in path:
                traced.kind, traced.returned = OriginKind.NONE, True
                traced.reason = f'The trace returned to run "{answering}".'
                return None
            traced.kind, traced.run_id = OriginKind.AGENT_MESSAGE, answering
            return answering, None
        if ref.kind is not InputKind.STORED_RESULT:
            traced.kind = OriginKind.EXTERNAL_INPUT
            if ref.kind is InputKind.MEMORY:
                traced.reason = (
                    f'Call "{ref.tool_call_id}" ({ref.tool}) of run "{run_id}" gave back '
                    f"{', '.join(ref.memory_refs)} from memory, which already fails the check, so "
                    "the defect was remembered before this run used it."
                )
                return None
            files = self._files_behind(ref)
            if files is not None:
                return self._follow_files(traced, ref, files, path)
            traced.reason = (
                f'The defective {ref.kind.value} came from call "{ref.tool_call_id}" ({ref.tool}) '
                f'of run "{run_id}"; its content comes from outside the SDK\'s records, so the '
                "trace ends at the call that retrieved it."
            )
            return None
        owner = self._journal.owner_of(ref.derived_from_handle or "")
        if owner is None or owner in path:
            traced.kind, traced.returned = OriginKind.NONE, owner is not None
            traced.reason = (
                f'Run "{run_id}" fetched stored result "{ref.derived_from_handle}" '
                "and the run that recorded it is not identified."
                if owner is None
                else f'The trace returned to run "{owner}".'
            )
            return None
        traced.input = None
        stored = self._position(owner, ref.derived_from_call_id)
        return owner, stored + 1 if stored is not None else None

    def _files_behind(self, ref: InputRef) -> FilesBehindResult | None:
        if self._result_check is None:
            return None
        return files_behind_result(
            self._journal, ref.handle_id, self._result_check, self._index.store
        )

    def _follow_files(
        self, traced: TracedPath, ref: InputRef, files: FilesBehindResult, path: frozenset[str]
    ) -> tuple[str, int | None] | None:
        suspects = files.suspects if files.narrowed and not files.also_differs else []
        writer = suspects[0].writer if len(suspects) == 1 else None
        traced.reason = f'{ref.tool} call "{ref.tool_call_id}" reported on files. {files.reason}'
        if writer is None:
            traced.settled = False
            return None
        traced.kind, traced.writer, traced.input = OriginKind.ARTIFACT_WRITE, writer, None
        traced.run_id = upstream = writer.agent_run_id
        if upstream is None or upstream in path:
            traced.returned = upstream is not None
            return None
        return upstream, self._position(upstream, writer.tool_call_id)

    def _position(self, run_id: str, call_id: str | None) -> int | None:
        return next(
            (item.position for item in self.entries(run_id) if item.call_id == call_id), None
        )


def _unchecked(count: int) -> list[str]:
    return [f"{count} other input(s) were not checked."] if count else []


def _origin_key(traced: TracedPath) -> tuple[object, ...]:
    if traced.writer is not None:
        return ("write", traced.writer.write_sequence)
    if traced.kind is OriginKind.AGENT_MESSAGE:
        return ("run", traced.run_id)
    if traced.input is not None:
        return ("input", traced.run_id, traced.input.handle_id)
    last = traced.hops[-1].defective_read if traced.hops else None
    return ("read", *(item.write_sequence for item in last.candidates)) if last else ("none",)
