# Copyright (c) 2026 David Michael Indraputra

"""Readable, bounded audit transcripts outside BaseAgent model working memory."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

from pydantic import Field, ValidationError, ValidationInfo, field_validator

from ..foundations.atomic_io import exclusive_file_lock, replace_atomic, unique_temporary_path
from ..foundations.contracts import StrictModel
from ..foundations.errors import AgentSdkError, assert_no_hidden_reasoning, redact_secrets
from ..foundations.hashing import sha256_hex
from ..foundations.identifiers import file_safe_name
from ..foundations.jcs import schema_hash
from ..foundations.logging import get_logger
from ..foundations.run_fence import RunFence
from ..foundations.text import assert_well_formed_text
from .append_listeners import AppendListener, AppendListeners
from .payload_bounds import bound_payload
from .telemetry_helpers import first_chain_break
from .telemetry_models import ChainBreak

_TAIL_CHUNK_BYTES = 65_536
AUDIT_SCHEMAS = ("agent-audit-log-v1", "agent-audit-log-v2")
CURRENT_AUDIT_SCHEMA = AUDIT_SCHEMAS[-1]
_logger = get_logger("audit")


class AuditLogEntry(StrictModel):
    schema_version: str = CURRENT_AUDIT_SCHEMA
    sequence: int = Field(ge=1)
    event_type: str = Field(min_length=1)
    occurred_at_utc: str
    run_id: str = Field(min_length=1)
    task_id: str | None = None
    iteration: int | None = Field(default=None, ge=0)
    payload: dict[str, Any] = Field(default_factory=dict)
    previous_hash: str | None = None
    integrity_hash: str = ""

    @field_validator("schema_version")
    @classmethod
    def schema_is_known(cls, value: str) -> str:
        if value not in AUDIT_SCHEMAS:
            raise ValueError(
                f'schema_version "{value}" is not one of {list(AUDIT_SCHEMAS)}, so its '
                "hash cannot be recomputed."
            )
        return value

    @field_validator("event_type", "run_id", "task_id")
    @classmethod
    def identifiers_are_well_formed(cls, value: str | None, info: ValidationInfo) -> str | None:
        return None if value is None else assert_well_formed_text(value, info.field_name)

    @field_validator("payload")
    @classmethod
    def safe_payload(cls, payload: dict[str, Any]) -> dict[str, Any]:
        assert_no_hidden_reasoning(payload)
        return payload


class AuditFootprint(StrictModel):
    run_id: str
    entries: int = Field(ge=0)
    bytes: int = Field(ge=0)
    head_hash: str | None = None
    last_at_utc: str | None = None


class AuditTranscriptStore:
    """Append-only JSONL audit records plus a rendered review transcript.

    It stores only bounded, redacted public inputs/outputs and result handles. It is
    intentionally external to ProjectState and never feeds raw history into ModelContext.

    Lock order, outermost first: the run's append transaction (``_append_transaction``), then
    ``self._lock``, which guards only the open-handle cache and the write itself. Listeners run
    inside the transaction and outside ``self._lock``, so one run's slow listener delays only
    that run's next append.
    """

    _append_locks: dict[Path, threading.RLock] = {}
    _append_locks_guard = threading.Lock()

    def __init__(
        self,
        root: Path,
        *,
        max_payload_chars: int = 8_192,
        max_open_handles: int = 32,
        read_only: bool = False,
    ) -> None:
        if max_payload_chars < 256:
            raise ValueError("max_payload_chars must be at least 256.")
        if max_open_handles < 1:
            raise ValueError("max_open_handles must be at least 1.")
        self._root = root.resolve() / ".agent-audit-logs"
        self._fence = RunFence(root)
        self._read_only = read_only
        if not read_only:
            self._root.mkdir(parents=True, exist_ok=True)
        self._max_payload_chars = max_payload_chars
        self._max_open_handles = max_open_handles
        self._lock = threading.RLock()
        self._verified_prefix: dict[str, tuple[int, str, int]] = {}
        self._append_listeners = AppendListeners("audit")
        # A bounded LRU avoids repeated opens for active runs without allowing a
        # long-lived host to retain one descriptor for every historical run.
        self._handles: OrderedDict[str, IO[bytes]] = OrderedDict()
        self._handle_evictions = 0
        self._eviction_reported = False

    @property
    def handle_evictions(self) -> int:
        return self._handle_evictions

    @property
    def fence(self) -> RunFence:
        return self._fence

    def _require_writable(self, operation: str) -> None:
        if self._read_only:
            raise RuntimeError(
                f'Audit store at "{self._root}" was opened read-only; "{operation}" is '
                "not available."
            )

    def _handle_for(self, run_id: str) -> IO[bytes]:
        cached = self._handles.get(run_id)
        if cached is not None:
            self._handles.move_to_end(run_id)
            return cached
        if len(self._handles) >= self._max_open_handles:
            _evicted_run_id, evicted_handle = self._handles.popitem(last=False)
            evicted_handle.close()
            self._count_eviction()
        handle = self._jsonl_path(run_id).open("a+b")
        self._handles[run_id] = handle
        return handle

    def _count_eviction(self) -> None:
        self._handle_evictions += 1
        if self._eviction_reported or self._handle_evictions < self._max_open_handles:
            return
        self._eviction_reported = True
        _logger.warning(
            "Audit transcript store evicted %d append handles: more than max_open_handles=%d "
            "runs append at once, so each append past that reopens its file. Raise "
            "max_open_handles (the MCP service reads AGENT_RUNTIME_AUDIT_MAX_OPEN_HANDLES).",
            self._handle_evictions,
            self._max_open_handles,
        )

    def add_append_listener(self, listener: AppendListener, *, required: bool = False) -> None:
        self._append_listeners.add(listener, required=required)

    def remove_append_listener(self, listener: AppendListener) -> None:
        self._append_listeners.remove(listener)

    def append(
        self,
        run_id: str,
        event_type: str,
        payload: dict[str, Any],
        *,
        task_id: str | None = None,
        iteration: int | None = None,
    ) -> AuditLogEntry:
        self._require_writable("append")
        self._fence.wait_until_open(run_id, "append an audit entry")
        with self._append_transaction(run_id):
            self._fence.raise_if_fenced(run_id, "append an audit entry")
            with self._lock:
                written = self._write_locked(run_id, event_type, payload, task_id, iteration)
            for entry in written:
                self._append_listeners.notify(entry)
        return written[-1]

    def _write_locked(
        self,
        run_id: str,
        event_type: str,
        payload: dict[str, Any],
        task_id: str | None,
        iteration: int | None,
    ) -> list[AuditLogEntry]:
        handle = self._handle_for(run_id)
        label = self._jsonl_path(run_id).name
        handle.seek(0, os.SEEK_END)
        end, torn = _complete_end(handle, handle.tell())
        tail = _read_tail_entry(handle, end, label)
        _require_transcript_owner(tail, run_id, label)
        if not torn and end:
            handle.seek(end - 1)
            if handle.read(1) != b"\n":
                handle.write(b"\n")
        written: list[AuditLogEntry] = []
        if torn:
            discarded = _discard_torn_tail(handle, end)
            repair = {
                "discarded_bytes": len(discarded),
                "discarded_sha256": sha256_hex(discarded),
                "reason": (
                    "The transcript ended in an unterminated line that is not a valid entry, "
                    "the mark of a write interrupted by a crash; nothing in it was acknowledged "
                    "to a caller."
                ),
            }
            tail = self._write_entry(
                handle, run_id, tail, "audit.tail-repaired", repair, None, None
            )
            written.append(tail)
        written.append(
            self._write_entry(handle, run_id, tail, event_type, payload, task_id, iteration)
        )
        return written

    def _write_entry(
        self,
        handle: IO[bytes],
        run_id: str,
        tail: AuditLogEntry | None,
        event_type: str,
        payload: dict[str, Any],
        task_id: str | None,
        iteration: int | None,
    ) -> AuditLogEntry:
        prepared = AuditLogEntry(
            sequence=(tail.sequence if tail is not None else 0) + 1,
            event_type=event_type,
            occurred_at_utc=datetime.now(UTC).isoformat(),
            run_id=run_id,
            task_id=task_id,
            iteration=iteration,
            payload=_bound_and_redact(payload, self._max_payload_chars),
            previous_hash=tail.integrity_hash if tail is not None else None,
        )
        complete = prepared.model_copy(update={"integrity_hash": audit_entry_hash(prepared)})
        handle.write(complete.model_dump_json().encode("utf-8"))
        handle.write(b"\n")
        handle.flush()
        os.fsync(handle.fileno())
        return complete

    def list_entries(
        self,
        run_id: str,
        *,
        limit: int = 1_000,
        through_sequence: int | None = None,
    ) -> list[AuditLogEntry]:
        if limit < 1 or limit > 10_000:
            raise ValueError("Audit-log page size must be between 1 and 10000.")
        entries: list[AuditLogEntry] = []
        for entry in self.iter_entries(run_id, through_sequence=through_sequence):
            entries.append(entry)
            if len(entries) >= limit:
                break
        return entries

    def quiesce(self, run_id: str) -> None:
        """Wait for an append already inside its transaction to finish."""

        self._require_writable("quiesce")
        with self._append_transaction(run_id):
            return

    def footprint(self, run_id: str) -> AuditFootprint:
        path = self._jsonl_path(run_id)
        rendered = self._root / f"{file_safe_name(run_id)}.transcript.md"
        size = sum(item.stat().st_size for item in (path, rendered) if item.is_file())
        tail = None
        with self._lock:
            if path.is_file() and path.stat().st_size:
                with path.open("rb") as handle:
                    handle.seek(0, os.SEEK_END)
                    end, _torn = _complete_end(handle, handle.tell())
                    tail = _read_tail_entry(handle, end, path.name)
                _require_transcript_owner(tail, run_id, path.name)
        return AuditFootprint(
            run_id=run_id,
            entries=tail.sequence if tail is not None else 0,
            bytes=size,
            head_hash=tail.integrity_hash if tail is not None else None,
            last_at_utc=tail.occurred_at_utc if tail is not None else None,
        )

    def prune_run(self, run_id: str, *, dry_run: bool = False) -> AuditFootprint:
        if not dry_run:
            self._require_writable("prune_run")
        footprint = self.footprint(run_id)
        if dry_run or footprint.bytes == 0:
            return footprint
        path = self._jsonl_path(run_id)
        rendered = self._root / f"{file_safe_name(run_id)}.transcript.md"
        with self._append_transaction(run_id):
            with self._lock:
                handle = self._handles.pop(run_id, None)
                if handle is not None:
                    handle.close()
            for target in (path, rendered):
                target.unlink(missing_ok=True)
        path.with_suffix(".lock").unlink(missing_ok=True)
        return footprint

    def snapshot_sequence(self, run_id: str) -> int:
        """Return the local append sequence used as a verification boundary."""

        with self._lock:
            _previous, sequence = self._tail(self._jsonl_path(run_id))
        return sequence

    def iter_entries(
        self, run_id: str, *, through_sequence: int | None = None
    ) -> Iterator[AuditLogEntry]:
        """Stream one complete transcript sequence through a fixed boundary."""

        boundary = self.snapshot_sequence(run_id) if through_sequence is None else through_sequence
        path = self._jsonl_path(run_id)
        if not path.exists():
            return
        with path.open(encoding="utf-8", newline="\n") as handle:
            for line in handle:
                if line.strip():
                    if not line.endswith("\n") and _is_torn(line.encode("utf-8")):
                        return
                    entry = AuditLogEntry.model_validate_json(line)
                    _require_transcript_owner(entry, run_id, path.name)
                    if entry.sequence > boundary:
                        return
                    yield entry

    def entry_count(self, run_id: str, *, through_sequence: int | None = None) -> int:
        """Return the complete persisted transcript length for an audit run."""

        return sum(1 for _ in self.iter_entries(run_id, through_sequence=through_sequence))

    def verify(self, run_id: str) -> bool:
        return self.chain_break(run_id) is None

    def chain_break(
        self,
        run_id: str,
        *,
        incremental: bool = False,
        observe: Callable[[AuditLogEntry], None] | None = None,
    ) -> ChainBreak | None:
        """The first place the chain fails, or None; ``observe`` sees each entry as it is read."""

        boundary = self.snapshot_sequence(run_id)
        resume = self._verified_prefix.get(run_id) if incremental else None
        if resume is None:
            walk = self._walk(run_id, boundary, 0, None, observe)
        else:
            problem = self._prefix_problem(run_id, resume, boundary)
            if problem is not None:
                self._verified_prefix.pop(run_id, None)
                return problem
            walk = self._walk(run_id, boundary, resume[2], (resume[0], resume[1]), observe)
        failure, mark = walk
        if failure is not None:
            self._verified_prefix.pop(run_id, None)
        elif mark is not None:
            self._verified_prefix[run_id] = mark
        return failure

    def verified_prefix(self, run_id: str) -> tuple[int, str] | None:
        mark = self._verified_prefix.get(run_id)
        return None if mark is None else (mark[0], mark[1])

    def verified_offset(self, run_id: str) -> tuple[int, str, int] | None:
        """The sequence, hash and end offset of the longest prefix verified in this process."""

        return self._verified_prefix.get(run_id)

    def read_prefix(
        self,
        run_id: str,
        offset: int,
        *,
        keep_marks: bool = False,
        keep_types: frozenset[str] = frozenset(),
    ) -> tuple[str, list[tuple[int, str, str]], list[str], bool]:
        """The digest of the first ``offset`` bytes of a transcript, read without parsing entries.

        Returns the digest, each entry's sequence, hash and time as its line states them (with
        ``keep_marks``), the lines of entries whose event type is in ``keep_types``, and whether
        the file held at least ``offset`` bytes ending on a line boundary.
        """

        path = self._jsonl_path(run_id)
        digest = hashlib.sha256()
        marks: list[tuple[int, str, str]] = []
        kept: list[str] = []
        position = 0
        if not path.exists():
            return digest.hexdigest(), marks, kept, offset == 0
        with path.open("rb") as handle:
            for raw in handle:
                if position + len(raw) > offset:
                    break
                position += len(raw)
                digest.update(raw)
                if not raw.strip() or not (keep_marks or keep_types):
                    continue
                record = json.loads(raw)
                if keep_marks:
                    marks.append(
                        (
                            int(record["sequence"]),
                            record["integrity_hash"],
                            record["occurred_at_utc"],
                        )
                    )
                if record.get("event_type") in keep_types:
                    kept.append(raw.decode("utf-8"))
        return digest.hexdigest(), marks, kept, position == offset

    def chain_break_from(
        self,
        run_id: str,
        authenticated: tuple[int, str, int],
        observe: Callable[[AuditLogEntry], None] | None = None,
    ) -> ChainBreak | None:
        """Check the chain after a prefix the caller has already authenticated.

        ``authenticated`` is the sequence, hash and end offset of the last entry of a prefix whose
        bytes the caller has shown to be what was verified. Only later entries are read.
        """

        boundary = self.snapshot_sequence(run_id)
        failure, mark = self._walk(
            run_id,
            boundary,
            authenticated[2],
            (authenticated[0], authenticated[1]),
            observe,
        )
        if failure is not None:
            self._verified_prefix.pop(run_id, None)
        else:
            self._verified_prefix[run_id] = mark if mark is not None else authenticated
        return failure

    def hash_at(self, run_id: str, sequence: int) -> str | None:
        path = self._jsonl_path(run_id)
        if not path.exists():
            return None
        with path.open("rb") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    return None
                if record.get("sequence") == sequence:
                    value = record.get("integrity_hash")
                    return value if isinstance(value, str) else None
                if isinstance(record.get("sequence"), int) and record["sequence"] > sequence:
                    return None
        return None

    def _walk(
        self,
        run_id: str,
        boundary: int,
        offset: int,
        resume: tuple[int, str] | None,
        observe: Callable[[AuditLogEntry], None] | None = None,
    ) -> tuple[ChainBreak | None, tuple[int, str, int] | None]:
        mark: list[tuple[int, str, int]] = []
        stream = self._entries_from(run_id, boundary, offset)
        failure = _entries_chain_break(_marking(mark, stream, observe), resume_from=resume)
        return failure, (mark[0] if mark else None)

    def _entries_from(
        self, run_id: str, boundary: int, offset: int
    ) -> Iterator[tuple[AuditLogEntry, int]]:
        path = self._jsonl_path(run_id)
        if not path.exists():
            return
        position = offset
        with path.open("rb") as handle:
            handle.seek(offset)
            for raw in handle:
                position += len(raw)
                if not raw.strip():
                    continue
                if not raw.endswith(b"\n") and _is_torn(raw):
                    return
                entry = AuditLogEntry.model_validate_json(raw)
                _require_transcript_owner(entry, run_id, path.name)
                if entry.sequence > boundary:
                    return
                yield entry, position

    def _prefix_problem(
        self, run_id: str, resume: tuple[int, str, int], boundary: int
    ) -> ChainBreak | None:
        sequence, head, offset = resume
        path = self._jsonl_path(run_id)
        size = path.stat().st_size if path.exists() else 0
        if boundary < sequence or size < offset:
            return ChainBreak(
                sequence=min(boundary, sequence - 1) + 1,
                kind="previous-hash-mismatch",
                message=(
                    f"The transcript holds {boundary} entries but {sequence} were verified "
                    "earlier in this process: entries were removed."
                ),
            )
        if self.hash_at(run_id, sequence) != head:
            return ChainBreak(
                sequence=sequence,
                kind="previous-hash-mismatch",
                message=(
                    f"The audit entry at sequence {sequence} no longer has the hash it was "
                    "verified with: it was replaced."
                ),
            )
        return None

    @staticmethod
    def _verify_entries(entries: Iterator[AuditLogEntry]) -> bool:
        return _entries_chain_break(entries) is None

    def render_markdown(self, run_id: str) -> Path:
        self._require_writable("render_markdown")
        boundary = self.snapshot_sequence(run_id)
        entries = self.list_entries(run_id, through_sequence=boundary)
        failure = _entries_chain_break(self.iter_entries(run_id, through_sequence=boundary))
        verified_count = _verified_entry_count(
            self.iter_entries(run_id, through_sequence=boundary), failure
        )
        integrity_valid = failure is None
        path = self._root / f"{file_safe_name(run_id)}.transcript.md"
        lines = [
            f"# Agent audit transcript: `{run_id}`",
            "",
            f"Integrity chain valid: `{integrity_valid}`",
            *([] if failure is None else [f"First integrity failure: {failure.message}"]),
            f"Verified transcript entries: `{verified_count}`",
            f"Verified through sequence: `{boundary if failure is None else failure.sequence - 1}`",
            f"Rendered entries: `{len(entries)}`",
            "",
        ]
        for entry in entries:
            lines.extend(
                [
                    f"## {entry.sequence}. {entry.event_type}",
                    "",
                    f"- Time: `{entry.occurred_at_utc}`",
                    f"- Iteration: `{entry.iteration}`",
                    f"- Integrity hash: `{entry.integrity_hash}`",
                    "",
                    "```json",
                    json.dumps(entry.payload, indent=2, sort_keys=True),
                    "```",
                    "",
                ]
            )
        _atomic_write(path, "\n".join(lines))
        return path

    def _tail(self, path: Path) -> tuple[str | None, int]:
        if not path.exists() or not path.stat().st_size:
            return None, 0
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            end, _torn = _complete_end(handle, handle.tell())
            tail = _read_tail_entry(handle, end, path.name)
        if tail is None:
            return None, 0
        return tail.integrity_hash, tail.sequence

    def run_ids(self) -> list[str]:
        """The runs that have a transcript here, named by its first entry or else by its file."""

        found = set()
        for path in self._root.glob("*.jsonl"):
            with path.open("rb") as handle:
                first = handle.readline()
            try:
                run_id = json.loads(first)["run_id"]
            except (ValueError, KeyError, TypeError):
                run_id = None
            if not isinstance(run_id, str) or self._jsonl_path(run_id).name != path.name:
                run_id = path.stem
            found.add(run_id)
        return sorted(found)

    def _jsonl_path(self, run_id: str) -> Path:
        return self._root / f"{file_safe_name(run_id)}.jsonl"

    def close(self) -> None:
        """Close cached append handles; repeated calls are safe.

        Call this before deterministic removal or renaming of the audit root on
        platforms that retain open-file handles.
        """

        with self._lock:
            for handle in self._handles.values():
                handle.close()
            self._handles.clear()

    @contextmanager
    def _append_transaction(self, run_id: str) -> Iterator[None]:
        """Lock one tail-read/hash/write/fsync transaction for a run.

        A process-local lock coordinates separate store instances. A companion
        lock file extends serialization to other processes sharing this run root,
        preventing two writers from deriving the same sequence and predecessor.
        """

        path = self._jsonl_path(run_id).resolve()
        with (
            self._local_append_lock(path),
            exclusive_file_lock(path.with_suffix(".lock"), timeout_code="AUDIT_LOCK_TIMEOUT"),
        ):
            yield

    @classmethod
    @contextmanager
    def _local_append_lock(cls, path: Path) -> Iterator[None]:
        with cls._append_locks_guard:
            lock = cls._append_locks.setdefault(path, threading.RLock())
        with lock:
            yield


def audit_entry_hash(entry: AuditLogEntry) -> str:
    content = entry.model_copy(update={"integrity_hash": ""}).model_dump(mode="json")
    return schema_hash(entry.schema_version, content)


def _bound_and_redact(value: Any, max_chars: int) -> dict[str, Any]:
    return bound_payload(redact_secrets(value), max_chars)


def _last_line(handle: IO[bytes], end: int) -> bytes:
    chunks: list[bytes] = []
    position = end
    seen_content = False
    while position > 0:
        size = min(_TAIL_CHUNK_BYTES, position)
        position -= size
        handle.seek(position)
        chunk = handle.read(size)
        if not seen_content:
            chunk = chunk.rstrip()
            if not chunk:
                continue
            seen_content = True
        boundary = chunk.rfind(b"\n")
        if boundary != -1:
            chunks.append(chunk[boundary + 1 :])
            break
        chunks.append(chunk)
    return b"".join(reversed(chunks))


def _is_torn(line: bytes) -> bool:
    try:
        AuditLogEntry.model_validate_json(line)
    except ValidationError:
        return True
    return False


def _complete_end(handle: IO[bytes], end: int) -> tuple[int, int]:
    """Where the last complete line ends, and how many bytes of an interrupted write follow it.

    A final line with no newline that is not a valid entry is the half of a write that a crash
    cut off. It was never acknowledged, so readers ignore it and the next append discards it.
    """

    if end == 0:
        return 0, 0
    handle.seek(end - 1)
    if handle.read(1) == b"\n":
        return end, 0
    position = end
    last_break = -1
    while position > 0 and last_break == -1:
        size = min(_TAIL_CHUNK_BYTES, position)
        position -= size
        handle.seek(position)
        chunk = handle.read(size)
        found = chunk.rfind(b"\n")
        if found != -1:
            last_break = position + found
    start = last_break + 1
    handle.seek(start)
    unterminated = handle.read(end - start)
    return (start, end - start) if _is_torn(unterminated) else (end, 0)


def _discard_torn_tail(handle: IO[bytes], keep: int) -> bytes:
    handle.seek(keep)
    discarded = handle.read()
    handle.truncate(keep)
    handle.flush()
    os.fsync(handle.fileno())
    handle.seek(0, os.SEEK_END)
    return discarded


def _read_tail_entry(handle: IO[bytes], end: int, label: str) -> AuditLogEntry | None:
    line = _last_line(handle, end)
    if not line:
        return None
    try:
        return AuditLogEntry.model_validate_json(line)
    except ValidationError as error:
        first = error.errors()[0]
        raise AgentSdkError(
            "AUDIT_TRANSCRIPT_CORRUPT",
            f'The last line of audit transcript "{label}" is not a valid audit entry '
            f"({first['type']}: {first['msg']}), so nothing can be appended after it until the "
            "transcript is repaired or archived.",
            {"transcript": label, "line_bytes": len(line)},
        ) from error


def _require_transcript_owner(entry: AuditLogEntry | None, run_id: str, label: str) -> None:
    if entry is not None and entry.run_id != run_id:
        raise AgentSdkError(
            "AUDIT_TRANSCRIPT_RUN_MISMATCH",
            f'Audit transcript "{label}" holds entries of run "{entry.run_id}", so run '
            f'"{run_id}" cannot share it: the two ids map to the same file on this file system.',
            {"transcript": label, "stored_run_id": entry.run_id, "requested_run_id": run_id},
        )


def _verified_entry_count(entries: Iterator[AuditLogEntry], failure: ChainBreak | None) -> int:
    count = 0
    try:
        for entry in entries:
            if failure is not None and entry.sequence >= failure.sequence:
                break
            count += 1
    except ValueError:
        pass
    return count


def _marking(
    mark: list[tuple[int, str, int]],
    stream: Iterator[tuple[AuditLogEntry, int]],
    observe: Callable[[AuditLogEntry], None] | None = None,
) -> Iterator[AuditLogEntry]:
    for entry, end in stream:
        mark[:] = [(entry.sequence, entry.integrity_hash, end)]
        if observe is not None:
            observe(entry)
        yield entry


def _entries_chain_break(
    entries: Iterator[AuditLogEntry], resume_from: tuple[int, str] | None = None
) -> ChainBreak | None:
    return first_chain_break(
        entries,
        noun="audit entry",
        previous_attribute="previous_hash",
        expected_hash=audit_entry_hash,
        resume_from=resume_from,
    )


def _atomic_write(path: Path, content: str) -> None:
    temporary = unique_temporary_path(path)
    temporary.write_text(content, encoding="utf-8")
    replace_atomic(temporary, path)
