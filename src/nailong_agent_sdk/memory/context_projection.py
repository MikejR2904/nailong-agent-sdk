# Copyright (c) 2026 David Michael Indraputra

"""Bounded, deterministic model-context projection over durable tool evidence.

The execution journal retains complete structured tool results.  The model receives only
projected observations, episode summaries, and opaque handles.  This implements the
framework's typed episode/compaction boundary rather than replaying a raw transcript.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import Field

from ..foundations.atomic_io import exclusive_file_lock, replace_atomic, unique_temporary_path
from ..foundations.contracts import (
    AgentPrompt,
    CompactedEpisodeStub,
    ContextProjectionMetadata,
    EpisodeSummary,
    ModelObservation,
    ProjectedToolResult,
    StrictModel,
    ToolCall,
    ToolExecutionResult,
    ToolResultHandle,
)
from ..foundations.errors import mask_known_keys
from ..foundations.hashing import canonical_hash, canonical_json, estimate_tokens, sha256_hex
from ..foundations.identifiers import file_safe_name
from ..foundations.run_fence import RunFence
from .episode_models import (
    CompactionResult,
    CompactionStatus,
    EpisodeState,
    RehydrationResult,
    SemanticEpisodeSummary,
    SemanticSummaryView,
)
from .episode_scoring import LexicalEpisodeRelevanceScorer, summary_relevance
from .episode_store import InMemoryEpisodeStore

_HANDLE_ID = re.compile(r"result-[0-9]{1,12}")
_RUN_INDEX_DIRECTORY = ".runs"
_HIGH_WATER_FILE = ".high-water"
_HASH_CHARS = 64
_PREVIEW_KIND = "truncated-json-preview"


class JournalHandleFootprint(StrictModel):
    handle_id: str
    content_hash: str
    byte_count: int = Field(ge=0)


class JournalFootprint(StrictModel):
    run_id: str
    handles: list[JournalHandleFootprint] = Field(default_factory=list)
    bytes: int = Field(default=0, ge=0)


class ContextProjectionPolicy(StrictModel):
    """Deterministic bounds for the provider-visible context of one agent task.

    ``release_share`` is the part of the episode budget freed beyond what is needed whenever
    episodes must go. Each time episodes go, the request changes near its start and the provider
    can reuse almost nothing of what it cached, so at 0 every step after the budget is reached
    pays the full price. It also makes room before observations would be left out.

    ``budget_in_provider_tokens`` holds the budgets in the tokens the provider counts, learned from
    the usage it reports, and leaves room for what is sent beside the projection.
    """

    context_token_budget: int = Field(default=12_000, ge=256, le=1_000_000)
    episode_token_budget: int = Field(default=6_000, ge=0, le=1_000_000)
    tool_result_preview_chars: int = Field(default=1_024, ge=32, le=100_000)
    compacted_stub_token_budget: int = Field(default=1_500, ge=0, le=1_000_000)
    compacted_summary_chars: int = Field(default=160, ge=32, le=2_000)
    semantic_summary_token_budget: int = Field(default=1_200, ge=0, le=1_000_000)
    rehydration_token_budget: int = Field(default=0, ge=0, le=1_000_000)
    observation_block: int = Field(default=0, ge=0, le=10_000)
    rehydration_run_budget: int | None = Field(default=None, ge=0, le=10_000_000)
    rehydration_order: Literal["in-order", "cheapest-first"] = "in-order"
    release_share: float = Field(default=0.0, ge=0.0, le=0.9)
    budget_in_provider_tokens: bool = False

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        if self.episode_token_budget > self.context_token_budget:
            raise ValueError("episode_token_budget must not exceed context_token_budget")


class ToolResultJournal(Protocol):
    """Durable-capable store for full results that must not be replayed verbatim."""

    def record(self, call: ToolCall, result: ToolExecutionResult) -> ToolResultHandle: ...

    def read(self, handle_id: str) -> dict[str, Any]: ...


def journal_for_run(journal: ToolResultJournal, run_id: str) -> ToolResultJournal:
    scoped = getattr(journal, "for_run", None)
    return scoped(run_id) if callable(scoped) else journal


class InMemoryToolResultJournal:
    """In-process journal for a bounded task invocation and deterministic tests."""

    def __init__(self) -> None:
        self._records: dict[str, dict[str, Any]] = {}
        self._next_id = 1

    def record(self, call: ToolCall, result: ToolExecutionResult) -> ToolResultHandle:
        payload = {"call": call.model_dump(mode="json"), "result": result.model_dump(mode="json")}
        return self._store(payload)

    def read(self, handle_id: str) -> dict[str, Any]:
        if handle_id not in self._records:
            raise ValueError(f'Unknown tool result handle "{handle_id}".')
        return self._records[handle_id]

    def for_run(self, run_id: str) -> ToolResultJournal:
        return self

    def _store(self, payload: dict[str, Any]) -> ToolResultHandle:
        encoded = canonical_json(payload).encode("utf-8")
        handle = ToolResultHandle(
            handle_id=f"result-{self._next_id}",
            content_hash=sha256_hex(encoded),
            byte_count=len(encoded),
            truncated=False,
        )
        self._next_id += 1
        self._records[handle.handle_id] = payload
        return handle


class ToolResultChanged(ValueError):
    """A journaled tool result whose content is no longer what was noted when it was written."""


class FileToolResultJournal(InMemoryToolResultJournal):
    """Atomic file-backed journal suitable for a persisted run root.

    It stores complete structured tool results below `.agent-tool-results/` while
    returning only opaque metadata to the model-facing projection. Text in the format of a known
    credential is masked before it is written, and a result read back is checked against the hash
    noted for it when it was recorded.
    """

    def __init__(self, run_root: Path, *, read_only: bool = False) -> None:
        super().__init__()
        self._root = run_root.resolve() / ".agent-tool-results"
        self._fence = RunFence(run_root)
        self._read_only = read_only
        self._hashes: dict[str, str] = {}
        self._hash_files: dict[Path, int] = {}
        if not read_only:
            self._root.mkdir(parents=True, exist_ok=True)
        self._next_id = _next_handle_number(self._root)

    @property
    def fence(self) -> RunFence:
        return self._fence

    def _require_writable(self, operation: str) -> None:
        if self._read_only:
            raise RuntimeError(
                f'Tool result journal at "{self._root}" was opened read-only; '
                f'"{operation}" is not available.'
            )

    def record(self, call: ToolCall, result: ToolExecutionResult) -> ToolResultHandle:
        self._require_writable("record")
        payload = mask_known_keys(
            {"call": call.model_dump(mode="json"), "result": result.model_dump(mode="json")}
        )
        encoded = canonical_json(payload)
        while True:
            handle_id = f"result-{self._next_id}"
            self._next_id += 1
            try:
                with (self._root / f"{handle_id}.json").open("x", encoding="utf-8") as stream:
                    stream.write(encoded)
            except FileExistsError:
                continue
            break
        raw = encoded.encode("utf-8")
        self._records[handle_id] = payload
        return ToolResultHandle(
            handle_id=handle_id,
            content_hash=sha256_hex(raw),
            byte_count=len(raw),
            truncated=False,
        )

    def for_run(self, run_id: str) -> ToolResultJournal:
        return _RunScopedJournal(self, run_id)

    def record_for_run(
        self, run_id: str, call: ToolCall, result: ToolExecutionResult
    ) -> ToolResultHandle:
        self._fence.wait_until_open(run_id, "record a tool result")
        with self._run_lock(run_id):
            self._fence.raise_if_fenced(run_id, "record a tool result")
            handle = self.record(call, result)
            self._note_hash(run_id, handle)
            self._index_handle(run_id, handle.handle_id)
        return handle

    def quiesce(self, run_id: str) -> None:
        self._require_writable("quiesce")
        with self._run_lock(run_id):
            return

    @contextmanager
    def _run_lock(self, run_id: str) -> Iterator[None]:
        path = self._run_lock_path(run_id)
        with _run_lock_guard(path), exclusive_file_lock(path, timeout_code="JOURNAL_LOCK_TIMEOUT"):
            yield

    def _run_lock_path(self, run_id: str) -> Path:
        return self._root / _RUN_INDEX_DIRECTORY / f"{file_safe_name(run_id)}.lock"

    def owner_of(self, handle_id: str) -> str | None:
        """The run whose index lists ``handle_id``, or None; a run id that needed escaping in a
        file name comes back as the escaped name."""

        directory = self._root / _RUN_INDEX_DIRECTORY
        if not directory.is_dir():
            return None
        for index in sorted(directory.glob("*.handles")):
            listed = index.read_text(encoding="utf-8").split()
            if handle_id in listed:
                return index.stem
        return None

    def run_ids(self) -> list[str]:
        directory = self._root / _RUN_INDEX_DIRECTORY
        if not directory.is_dir():
            return []
        return sorted(index.stem for index in directory.glob("*.handles"))

    def handles_of(self, run_id: str) -> list[str]:
        index = self._index_path(run_id)
        if not index.is_file():
            return []
        listed = dict.fromkeys(
            line.strip() for line in index.read_text(encoding="utf-8").splitlines() if line.strip()
        )
        return list(listed)

    def footprint(self, run_id: str) -> JournalFootprint:
        handles: list[JournalHandleFootprint] = []
        for handle_id in self.handles_of(run_id):
            target = self._root / f"{handle_id}.json"
            if target.is_file():
                handles.append(
                    JournalHandleFootprint(
                        handle_id=handle_id,
                        content_hash=journal_content_hash(self._root, handle_id),
                        byte_count=target.stat().st_size,
                    )
                )
        return JournalFootprint(
            run_id=run_id, handles=handles, bytes=sum(item.byte_count for item in handles)
        )

    def prune_run(self, run_id: str, *, dry_run: bool = False) -> JournalFootprint:
        if not dry_run:
            self._require_writable("prune_run")
        footprint = self.footprint(run_id)
        if dry_run:
            return footprint
        numbers = [int(item.handle_id.removeprefix("result-")) for item in footprint.handles]
        if numbers:
            self._raise_high_water(max(numbers))
        for item in footprint.handles:
            (self._root / f"{item.handle_id}.json").unlink(missing_ok=True)
        self._index_path(run_id).unlink(missing_ok=True)
        self._hash_path(run_id).unlink(missing_ok=True)
        try:
            self._run_lock_path(run_id).unlink(missing_ok=True)
        except OSError:
            pass
        return footprint

    def _index_handle(self, run_id: str, handle_id: str) -> None:
        index = self._index_path(run_id)
        index.parent.mkdir(parents=True, exist_ok=True)
        with index.open("a", encoding="utf-8") as stream:
            stream.write(f"{handle_id}\n")

    def _note_hash(self, run_id: str, handle: ToolResultHandle) -> None:
        path = self._hash_path(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(f"{handle.handle_id} {handle.content_hash}\n")

    def _noted_hash(self, handle_id: str) -> str | None:
        """The hash noted when a result was recorded, or None for one recorded before hashes
        were noted."""

        if handle_id not in self._hashes:
            for path in (self._root / _RUN_INDEX_DIRECTORY).glob("*.hashes"):
                size = path.stat().st_size
                if self._hash_files.get(path) == size:
                    continue
                self._hash_files[path] = size
                for line in path.read_text(encoding="utf-8").splitlines():
                    name, _, digest = line.partition(" ")
                    if len(digest) == _HASH_CHARS:
                        self._hashes[name] = digest
        return self._hashes.get(handle_id)

    def _hash_path(self, run_id: str) -> Path:
        return self._root / _RUN_INDEX_DIRECTORY / f"{file_safe_name(run_id)}.hashes"

    def _index_path(self, run_id: str) -> Path:
        return self._root / _RUN_INDEX_DIRECTORY / f"{file_safe_name(run_id)}.handles"

    def _raise_high_water(self, number: int) -> None:
        if number <= _read_high_water(self._root):
            return
        target = self._root / _HIGH_WATER_FILE
        temporary = unique_temporary_path(target)
        temporary.write_text(str(number), encoding="utf-8")
        replace_atomic(temporary, target)

    def read(self, handle_id: str) -> dict[str, Any]:
        if handle_id in self._records:
            return super().read(handle_id)
        if _HANDLE_ID.fullmatch(handle_id) is None:
            raise ValueError(
                f"Tool result handle {handle_id!r} is not valid: handles look like "
                '"result-<number>".'
            )
        target = self._root / f"{handle_id}.json"
        if not target.is_file():
            raise ValueError(f'Unknown tool result handle "{handle_id}".')
        try:
            payload = json.loads(target.read_text(encoding="utf-8"))
        except ValueError as error:
            raise ValueError(
                f'Tool result handle "{handle_id}" is corrupt: {type(error).__name__}: {error}'
            ) from error
        noted = self._noted_hash(handle_id)
        found = canonical_hash(payload)
        if noted is not None and noted != found:
            raise ToolResultChanged(
                f'Tool result handle "{handle_id}" was changed after it was recorded: its content '
                f"hash is {found[:12]} and {noted[:12]} was noted when it was written."
            )
        self._records[handle_id] = payload
        return payload


@dataclass(frozen=True)
class ProjectionRoom:
    """The budgets of one projection in estimated tokens, when they differ from the policy's."""

    context: int
    episodes: int


@dataclass(frozen=True)
class ContextProjection:
    observations: tuple[ModelObservation, ...]
    episodes: tuple[EpisodeSummary, ...]
    metadata: ContextProjectionMetadata
    compaction: CompactionResult
    compacted_episodes: tuple[CompactedEpisodeStub, ...] = ()
    summaries: tuple[SemanticSummaryView, ...] = ()


class ContextProjector:
    """Build a bounded context view from immutable prompt and typed task memory."""

    def __init__(self, policy: ContextProjectionPolicy) -> None:
        self._policy = policy

    @property
    def policy(self) -> ContextProjectionPolicy:
        return self._policy

    def project(
        self,
        prompt: AgentPrompt,
        observations: Sequence[ModelObservation],
        episode_summaries: Sequence[EpisodeSummary],
        memory: InMemoryEpisodeStore,
        protected_episode_ids: frozenset[str] = frozenset(),
        relevance_query: str = "",
        room: ProjectionRoom | None = None,
    ) -> ContextProjection:
        """Compact durable episodes, then retain bounded projected evidence.

        ``relevance_query`` is deterministic task-scoped text supplied by the
        harness.  The store records only its digest in the PASK decision dossier.
        """

        limits = room or ProjectionRoom(
            self._policy.context_token_budget, self._policy.episode_token_budget
        )
        compaction = memory.compact(
            self._episode_target(
                prompt, observations, episode_summaries, memory, protected_episode_ids, limits
            ),
            protected_episode_ids=protected_episode_ids,
            relevance_query=relevance_query,
        )
        if compaction.status is CompactionStatus.CONTEXT_DEADLOCK:
            return ContextProjection(
                observations=(),
                episodes=(),
                metadata=ContextProjectionMetadata(
                    estimated_tokens=estimate_tokens(prompt),
                    context_token_budget=self._policy.context_token_budget,
                    episode_token_budget=self._policy.episode_token_budget,
                    compacted_episode_ids=compaction.compacted_episode_ids,
                    omitted_observation_count=len(observations),
                ),
                compaction=compaction,
            )

        observations, episode_summaries, withheld = _without_withdrawn(
            memory, observations, episode_summaries
        )
        retained_episodes = tuple(
            summary
            for summary in episode_summaries
            if (record := memory.get(summary.id)) is not None and record.state.value != "compacted"
        )
        eligible_observations = [
            observation
            for observation in observations
            if observation.episode_id is None
            or (
                (record := memory.get(observation.episode_id)) is not None
                and record.state.value != "compacted"
            )
        ]
        base_tokens = estimate_tokens(prompt) + estimate_tokens(retained_episodes)
        selected_summaries, omitted_summaries, summary_tokens = _select_summaries(
            memory,
            relevance_query,
            min(
                self._policy.semantic_summary_token_budget,
                max(0, limits.context - base_tokens),
            ),
        )
        base_tokens += summary_tokens
        covered = {
            episode_id
            for summary in selected_summaries
            for episode_id in summary.source_episode_ids
        }
        stubs, omitted_stubs, stub_tokens = _compacted_stubs(
            [
                summary
                for summary in episode_summaries
                if summary.id not in covered
                and (record := memory.get(summary.id)) is not None
                and record.state is EpisodeState.COMPACTED
            ],
            observations,
            self._policy.compacted_summary_chars,
            min(
                self._policy.compacted_stub_token_budget,
                max(0, limits.context - base_tokens),
            ),
        )
        if self._policy.rehydration_token_budget > 0 and stubs:
            quotes = {
                quote.episode_id: quote.tokens
                for quote in memory.rehydration_quote([stub.episode_id for stub in stubs])
                if quote.restorable
            }
            stubs = tuple(
                stub.model_copy(update={"restore_tokens": quotes[stub.episode_id]})
                if stub.episode_id in quotes
                else stub
                for stub in stubs
            )
            stub_tokens = sum(estimate_tokens(stub.model_dump(mode="json")) for stub in stubs)
        base_tokens += stub_tokens
        eligible_observations, shortened = _shorten_newest(
            eligible_observations, limits.context - base_tokens
        )
        selected: list[ModelObservation] = []
        omitted = withheld + len(observations) - len(eligible_observations)
        if self._policy.observation_block > 0:
            kept, base_tokens = _block_aligned_suffix(
                eligible_observations,
                limits.context - base_tokens,
                self._policy.observation_block,
                base_tokens,
            )
            omitted += len(eligible_observations) - len(kept)
            selected = kept
        else:
            for observation in reversed(eligible_observations):
                candidate_tokens = estimate_tokens(observation)
                if base_tokens + candidate_tokens > limits.context:
                    omitted += 1
                    continue
                selected.append(observation)
                base_tokens += candidate_tokens
            selected.reverse()
        return ContextProjection(
            observations=tuple(selected),
            episodes=retained_episodes,
            metadata=ContextProjectionMetadata(
                estimated_tokens=base_tokens,
                context_token_budget=self._policy.context_token_budget,
                episode_token_budget=self._policy.episode_token_budget,
                compacted_episode_ids=compaction.compacted_episode_ids,
                omitted_observation_count=omitted,
                shortened_observation_count=shortened,
                omitted_compacted_count=omitted_stubs,
                semantic_summary_ids=[item.summary_id for item in selected_summaries],
                omitted_summary_count=omitted_summaries,
            ),
            compaction=compaction,
            compacted_episodes=stubs,
            summaries=tuple(item.view() for item in selected_summaries),
        )

    def _episode_target(
        self,
        prompt: AgentPrompt,
        observations: Sequence[ModelObservation],
        episode_summaries: Sequence[EpisodeSummary],
        memory: InMemoryEpisodeStore,
        protected_episode_ids: frozenset[str],
        limits: ProjectionRoom,
    ) -> int:
        """How many tokens of episodes may stay: the budget, or less when a group should go."""

        if self._policy.release_share == 0:
            return limits.episodes
        gone = {
            record.id for record in memory.list() if record.state is EpisodeState.COMPACTED
        } | set(memory.withdrawn_episodes())
        shown = (
            estimate_tokens(prompt)
            + self._policy.compacted_stub_token_budget
            + sum(estimate_tokens(item) for item in episode_summaries if item.id not in gone)
            + sum(estimate_tokens(item) for item in observations if item.episode_id not in gone)
        )
        live = memory.estimate_tokens()
        over = max(live - limits.episodes, shown - limits.context)
        needed = memory.mandatory_tokens(protected_episode_ids)
        if over <= 0 or needed > limits.episodes:
            return limits.episodes
        return max(live - over - int(limits.episodes * self._policy.release_share), needed)

    def rehydrate(
        self,
        memory: InMemoryEpisodeStore,
        episode_ids: Sequence[str],
        token_budget: int | None = None,
    ) -> RehydrationResult:
        budget = self._policy.rehydration_token_budget
        if token_budget is not None:
            budget = min(budget, token_budget)
        return memory.rehydrate(
            episode_ids, token_budget=budget, order=self._policy.rehydration_order
        )

    def project_tool_result(
        self,
        call: ToolCall,
        result: ToolExecutionResult,
        journal: ToolResultJournal,
    ) -> ProjectedToolResult:
        handle = journal.record(call, result)
        preview, truncated = _bounded_preview(result.output, self._policy.tool_result_preview_chars)
        return ProjectedToolResult(
            status=result.status,
            handle=handle.model_copy(update={"truncated": truncated}),
            preview=preview,
            error=_truncate_text(result.error, self._policy.tool_result_preview_chars),
        )


def _block_aligned_suffix(
    observations: Sequence[ModelObservation], allowance: int, block: int, base_tokens: int
) -> tuple[list[ModelObservation], int]:
    """The newest contiguous run of observations that fits, started on a multiple of ``block``.

    A window that slides by one observation per turn changes the first observation of the context
    every turn, so a provider prefix cache can reuse nothing past it. Starting the window on a block
    boundary moves its front only once per ``block`` turns, at the price of dropping up to
    ``block - 1`` extra old observations. It never drops one of the latest step that fits.
    """

    costs = [estimate_tokens(observation) for observation in observations]
    start = len(observations)
    used = 0
    while start > 0 and used + costs[start - 1] <= allowance:
        start -= 1
        used += costs[start]
    newest = max(start, _start_of_latest_step(observations))
    aligned = min(newest, -(-start // block) * block)
    kept = list(observations[aligned:])
    return kept, base_tokens + sum(costs[aligned:])


def _start_of_latest_step(observations: Sequence[ModelObservation]) -> int:
    start = len(observations)
    while start > 0 and observations[start - 1].iteration == observations[-1].iteration:
        start -= 1
    return start


def latest_step(observations: Sequence[ModelObservation]) -> Sequence[ModelObservation]:
    """What the most recent step left behind."""

    return observations[_start_of_latest_step(observations) :]


def _shorten_newest(
    observations: list[ModelObservation], room: int
) -> tuple[list[ModelObservation], int]:
    """Shorten what the latest step returned until it fits in ``room`` tokens, and count how many
    were shortened. The agent has just asked for these, so they come before anything older. The
    room is shared evenly, and what a short one does not need goes to the longer ones."""

    start = _start_of_latest_step(observations)
    newest = observations[start:]
    costs = [estimate_tokens(observation) for observation in newest]
    if room <= 0 or sum(costs) <= room:
        return observations, 0
    count = 0
    left = room
    for done, index in enumerate(sorted(range(len(newest)), key=costs.__getitem__)):
        share = left // (len(newest) - done)
        if costs[index] > share:
            newest[index] = _shortened(newest[index], share)
            count += 1
        left -= min(share, estimate_tokens(newest[index]))
    return [*observations[:start], *newest], count


def _shortened(observation: ModelObservation, tokens: int) -> ModelObservation:
    """The observation with its texts cut in the middle to about ``tokens`` tokens."""

    limit = len(canonical_json(observation))
    while limit > 0:
        limit = limit * 3 // 4
        result = observation.result
        cut = observation.model_copy(
            update={
                "message": _middle_cut(observation.message, limit),
                "result": None
                if result is None
                else result.model_copy(
                    update={
                        "handle": result.handle.model_copy(update={"truncated": True}),
                        "preview": _cut_preview(result.preview, limit),
                        "error": None if result.error is None else _middle_cut(result.error, limit),
                    }
                ),
            }
        )
        if estimate_tokens(cut) <= tokens:
            break
    return cut


def _cut_preview(preview: Any, limit: int) -> Any:
    if isinstance(preview, dict) and preview.get("kind") == _PREVIEW_KIND:
        room = max(limit, 2)
        kept, end = preview["preview"], preview["preview_end"]
        head, tail = kept[: room - room // 3], end[len(end) - min(len(end), room // 3) :]
        lost = len(kept) - len(head) + len(end) - len(tail)
        return {
            **preview,
            "preview": head,
            "preview_end": tail,
            "omitted_characters": preview["omitted_characters"] + lost,
        }
    return _bounded_preview(preview, max(limit, 2))[0]


def _middle_cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    tail = limit // 3
    head = limit - tail
    return f"{text[:head]}… [{len(text) - limit} characters left out] …{text[len(text) - tail :]}"


def _without_withdrawn(
    memory: InMemoryEpisodeStore,
    observations: Sequence[ModelObservation],
    summaries: Sequence[EpisodeSummary],
) -> tuple[Sequence[ModelObservation], Sequence[EpisodeSummary], int]:
    """Leave out what came from a withdrawn result; its episode says only that and why."""

    read = getattr(memory, "withdrawn_episodes", None)
    withdrawn: dict[str, str] = read() if callable(read) else {}
    if not withdrawn:
        return observations, summaries, 0
    kept = [item for item in observations if item.episode_id not in withdrawn]
    told = [
        item.model_copy(update={"summary": f"Do not use this result: {withdrawn[item.id]}"})
        if item.id in withdrawn
        else item
        for item in summaries
    ]
    return kept, told, len(observations) - len(kept)


def _select_summaries(
    memory: InMemoryEpisodeStore, query: str, allowance: int
) -> tuple[list[SemanticEpisodeSummary], int, int]:
    active = getattr(memory, "active_summaries", None)
    candidates: list[SemanticEpisodeSummary] = list(active()) if callable(active) else []
    if not candidates or allowance <= 0:
        return [], len(candidates), 0
    scorer = getattr(memory, "relevance_scorer", None) or LexicalEpisodeRelevanceScorer()

    def sequence(summary: SemanticEpisodeSummary) -> int:
        suffix = summary.summary_id.rpartition("-")[2]
        return int(suffix) if suffix.isdigit() else 0

    def fully_live(summary: SemanticEpisodeSummary) -> bool:
        records = [memory.get(episode_id) for episode_id in summary.source_episode_ids]
        return all(
            record is not None and record.state is not EpisodeState.COMPACTED for record in records
        )

    ranked = sorted(
        (
            (summary_relevance(scorer, query, summary), summary)
            for summary in candidates
            if not fully_live(summary)
        ),
        key=lambda item: (
            -item[0],
            not item[1].unresolved_issues,
            -item[1].level,
            -sequence(item[1]),
        ),
    )
    selected: list[SemanticEpisodeSummary] = []
    used = 0
    for _, summary in ranked:
        cost = estimate_tokens(summary.view().model_dump(mode="json"))
        if used + cost > allowance:
            continue
        selected.append(summary)
        used += cost
    selected.sort(key=sequence)
    return selected, len(ranked) - len(selected), used


def _compacted_stubs(
    summaries: Sequence[EpisodeSummary],
    observations: Sequence[ModelObservation],
    summary_chars: int,
    token_allowance: int,
) -> tuple[tuple[CompactedEpisodeStub, ...], int, int]:
    results = {
        observation.episode_id: observation
        for observation in observations
        if observation.episode_id is not None and observation.result is not None
    }
    selected: list[CompactedEpisodeStub] = []
    omitted = 0
    used = 0
    for summary in reversed(summaries):
        observation = results.get(summary.id)
        projected = observation.result if observation is not None else None
        stub = CompactedEpisodeStub(
            episode_id=summary.id,
            kind=summary.kind,
            summary=_truncate_text(summary.summary, summary_chars) or "",
            tool_name=observation.tool_name if observation is not None else None,
            status=projected.status if projected is not None else None,
            iteration=observation.iteration if observation is not None else None,
            handle_id=projected.handle.handle_id if projected is not None else None,
        )
        cost = estimate_tokens(stub.model_dump(mode="json"))
        if used + cost > token_allowance:
            omitted += 1
            continue
        selected.append(stub)
        used += cost
    selected.reverse()
    return tuple(selected), omitted, used


def _bounded_preview(value: Any, max_chars: int) -> tuple[Any | None, bool]:
    if value is None:
        return None, False
    encoded = canonical_json(value)
    if len(encoded) <= max_chars:
        return value, False
    tail = max_chars // 3
    return {
        "kind": _PREVIEW_KIND,
        "preview": encoded[: max_chars - tail],
        "omitted_characters": len(encoded) - max_chars,
        "preview_end": encoded[len(encoded) - tail :],
        "full_result_available_via_handle": True,
    }, True


def _truncate_text(value: str | None, max_chars: int) -> str | None:
    if value is None or len(value) <= max_chars:
        return value
    return f"{value[:max_chars]}… [truncated]"


def journal_content_hash(journal_root: Path, handle_id: str) -> str:
    if _HANDLE_ID.fullmatch(handle_id) is None:
        raise ValueError(
            f'Tool result handle {handle_id!r} is not valid: handles look like "result-<number>".'
        )
    target = journal_root / f"{handle_id}.json"
    if not target.is_file():
        raise ValueError(f'Tool result handle "{handle_id}" has no journal file at "{target}".')
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(
            f'Tool result handle "{handle_id}" is corrupt: {type(error).__name__}: {error}'
        ) from error
    return canonical_hash(payload)


_RUN_LOCK_REGISTRY: dict[Path, threading.RLock] = {}
_RUN_LOCK_REGISTRY_GUARD = threading.Lock()


@contextmanager
def _run_lock_guard(path: Path) -> Iterator[None]:
    with _RUN_LOCK_REGISTRY_GUARD:
        lock = _RUN_LOCK_REGISTRY.setdefault(path, threading.RLock())
    with lock:
        yield


def _next_handle_number(root: Path) -> int:
    highest = _read_high_water(root)
    for path in root.glob("result-*.json"):
        suffix = path.stem.removeprefix("result-")
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return highest + 1


def _read_high_water(root: Path) -> int:
    target = root / _HIGH_WATER_FILE
    if not target.is_file():
        return 0
    text = target.read_text(encoding="utf-8").strip()
    return int(text) if text.isdigit() else 0


class _RunScopedJournal:
    def __init__(self, journal: FileToolResultJournal, run_id: str) -> None:
        self._journal = journal
        self._run_id = run_id

    def record(self, call: ToolCall, result: ToolExecutionResult) -> ToolResultHandle:
        return self._journal.record_for_run(self._run_id, call, result)

    def read(self, handle_id: str) -> dict[str, Any]:
        return self._journal.read(handle_id)
