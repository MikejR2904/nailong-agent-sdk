# Copyright (c) 2026 David Michael Indraputra

"""The gateway's own record of model calls: one signed, chained file per run, and the bodies."""

from __future__ import annotations

import os
import threading
import zlib
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from ...foundations.atomic_io import replace_atomic, unique_temporary_path
from ...foundations.contracts import StrictModel
from ...foundations.errors import AgentSdkError
from ...foundations.hashing import canonical_hash, canonical_json, sha256_hex
from ..ed25519 import Ed25519Signer
from ..signers import CheckpointSigner
from .protocol import GATEWAY_SCHEMA, MAX_PAGE_ENTRIES, gateway_error

_SHA256 = r"^[0-9a-f]{64}$"
Outcome = Literal["answered", "refused", "unreachable", "timed-out", "cut-off", "client-left"]


class GatewayEntry(StrictModel):
    """A request the gateway received, written before it was sent on, or how that request ended."""

    schema_version: str = GATEWAY_SCHEMA
    origin: str | None = None
    run_id: str | None = None
    sequence: int = Field(ge=1)
    kind: Literal["request", "reply"]
    call: int = Field(ge=1)
    path: str
    body_sha256: str | None = Field(default=None, pattern=_SHA256)
    status: int | None = None
    outcome: Outcome | None = None
    at_utc: str
    previous: str | None = Field(default=None, pattern=_SHA256)
    hash: str = Field(pattern=_SHA256)
    signature: str

    def recomputed_hash(self) -> str:
        return canonical_hash(self.model_dump(mode="json", exclude={"hash", "signature"}))


class GatewayRun(StrictModel):
    origin: str | None = None
    run_id: str | None = None
    calls: int = Field(ge=0)


class _Chain:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: list[GatewayEntry] = []


def entries_problem(
    entries: Sequence[GatewayEntry],
    verifier: CheckpointSigner,
    origin: str | None,
    run_id: str | None,
) -> str | None:
    """The first thing wrong with one run's entries, or None when chain and signatures hold."""

    previous: str | None = None
    for number, entry in enumerate(entries, start=1):
        if (entry.origin, entry.run_id) != (origin, run_id):
            return f'entry {number} belongs to run "{entry.run_id}" of origin "{entry.origin}"'
        if entry.sequence != number:
            return f"entry {number} carries sequence {entry.sequence}"
        if entry.previous != previous:
            return f"entry {number} does not follow the entry before it"
        if entry.recomputed_hash() != entry.hash:
            return f"entry {number} was changed after it was written"
        if not verifier.verify(entry.hash.encode("ascii"), entry.signature):
            return f"entry {number} is not signed by the gateway's key"
        previous = entry.hash
    return None


class GatewayLedger:
    def __init__(
        self,
        directory: Path,
        signer: Ed25519Signer,
        *,
        keep_bodies: bool = True,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._calls = directory.resolve() / "calls"
        self._bodies = directory.resolve() / "bodies"
        self._calls.mkdir(parents=True, exist_ok=True)
        self._bodies.mkdir(parents=True, exist_ok=True)
        self._signer = signer
        self._keep = keep_bodies
        self._now = now
        self._lock = threading.Lock()
        self._chains: dict[tuple[str | None, str | None], _Chain] = {}
        for path in sorted(self._calls.glob("*.jsonl")):
            self._load(path)

    def received(self, origin: str | None, run_id: str | None, path: str, body: Any) -> int:
        """Write down a request before it is sent on; returns the number its reply must name."""

        digest = self._store(body)
        with self._lock:
            chain = self._chain(origin, run_id)
            call = sum(entry.kind == "request" for entry in chain.entries) + 1
            self._append(chain, origin, run_id, "request", call, path, digest)
            return call

    def ended(
        self,
        origin: str | None,
        run_id: str | None,
        call: int,
        path: str,
        outcome: Outcome,
        *,
        status: int | None = None,
        body: Any = None,
    ) -> None:
        digest = None if body is None else self._store(body)
        with self._lock:
            chain = self._chain(origin, run_id)
            self._append(chain, origin, run_id, "reply", call, path, digest, status, outcome)

    def runs(self, origin: str | None = None) -> list[GatewayRun]:
        with self._lock:
            return [
                GatewayRun(
                    origin=key[0],
                    run_id=key[1],
                    calls=sum(entry.kind == "request" for entry in chain.entries),
                )
                for key, chain in self._chains.items()
                if chain.entries and (origin is None or key[0] == origin)
            ]

    def entries(
        self, origin: str | None, run_id: str | None, after: int = 0, limit: int = MAX_PAGE_ENTRIES
    ) -> list[GatewayEntry]:
        with self._lock:
            chain = self._chains.get((origin, run_id))
            return [] if chain is None else chain.entries[after : after + limit]

    def body(self, digest: str) -> str | None:
        path = self._bodies / f"{digest}.json.z"
        return zlib.decompress(path.read_bytes()).decode("utf-8") if path.is_file() else None

    def _store(self, body: Any) -> str:
        text = canonical_json(body)
        digest = sha256_hex(text)
        path = self._bodies / f"{digest}.json.z"
        if self._keep and not path.is_file():
            try:
                temporary = unique_temporary_path(path)
                temporary.write_bytes(zlib.compress(text.encode("utf-8"), 6))
                replace_atomic(temporary, path)
            except OSError as error:
                raise _storage_error(path, error) from error
        return digest

    def _chain(self, origin: str | None, run_id: str | None) -> _Chain:
        key = (origin, run_id)
        if key not in self._chains:
            name = canonical_hash([origin, run_id])[:32]
            self._chains[key] = _Chain(self._calls / f"{name}.jsonl")
        return self._chains[key]

    def _append(
        self,
        chain: _Chain,
        origin: str | None,
        run_id: str | None,
        kind: Literal["request", "reply"],
        call: int,
        path: str,
        digest: str | None,
        status: int | None = None,
        outcome: Outcome | None = None,
    ) -> None:
        draft = GatewayEntry(
            origin=origin,
            run_id=run_id,
            sequence=len(chain.entries) + 1,
            kind=kind,
            call=call,
            path=path,
            body_sha256=digest,
            status=status,
            outcome=outcome,
            at_utc=self._now().isoformat(),
            previous=chain.entries[-1].hash if chain.entries else None,
            hash="0" * 64,
            signature="",
        )
        value = draft.recomputed_hash()
        entry = draft.model_copy(
            update={"hash": value, "signature": self._signer.sign(value.encode("ascii"))}
        )
        try:
            with chain.path.open("ab") as stream:
                stream.write(entry.model_dump_json().encode("utf-8") + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as error:
            raise _storage_error(chain.path, error) from error
        chain.entries.append(entry)

    def _load(self, path: Path) -> None:
        data = path.read_bytes()
        if data and not data.endswith(b"\n"):
            data = data[: data.rfind(b"\n") + 1]
            path.write_bytes(data)
        try:
            entries = [GatewayEntry.model_validate_json(line) for line in data.splitlines()]
        except ValueError as error:
            raise gateway_error(
                "MODEL_GATEWAY_LEDGER_CORRUPT",
                f'The gateway ledger "{path}" holds a line that is not an entry '
                f"({type(error).__name__}), so the gateway will not start on it.",
                path=str(path),
            ) from error
        if not entries:
            return
        origin, run_id = entries[0].origin, entries[0].run_id
        problem = entries_problem(entries, self._signer, origin, run_id)
        if problem is not None:
            raise gateway_error(
                "MODEL_GATEWAY_LEDGER_CORRUPT",
                f'The gateway ledger "{path}" does not verify ({problem}), so the gateway will '
                "not start on it.",
                path=str(path),
            )
        chain = _Chain(path)
        chain.entries = entries
        self._chains[(origin, run_id)] = chain


def _storage_error(path: Path, error: OSError) -> AgentSdkError:
    return gateway_error(
        "MODEL_GATEWAY_STORAGE_FAILED",
        f'The gateway could not write "{path}": {type(error).__name__}: {error}',
        path=str(path),
    )
