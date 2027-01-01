"""Whether what a run produced still holds, and which runs were shown it.

The signed record in the workspace decides. Runs it says were withdrawn are also kept in
`.nailong/status/withdrawn.jsonl`, so /cleanup removing the old record does not make a withdrawn
finding or page look good again. `reads.jsonl` notes which run was shown shared items of which
other run, so a withdrawal can follow a finding from one task to the next. It also notes which
lessons and inquiries a run was shown and which lessons it built on.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nailong_agent_sdk.observability.item_status import StatusBoard
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from nailong_agent_sdk.starter.tools import CURRENT_CALL

from .journal import Journal, JournalChanged
from .storage import append_durably, exclusive


@dataclass(frozen=True)
class Withdrawal:
    label: str
    reason: str
    event_id: str


def marked(row: dict[str, Any], key: str) -> dict[str, Any]:
    """The row an agent is shown: a withdrawn one says so inside its text, which outlives the
    fields around it when the agent's memory is summarised."""

    because = row.get("withdrawn_because")
    if not because:
        return row
    return {**row, key: f"DO NOT RELY ON THIS ({because}): {row[key]}"}


def producing_run() -> str | None:
    """The run whose tool call is running now, or None when the user acts."""

    call = CURRENT_CALL.get()
    return None if call is None else call.task.id


class RunStatus:
    def __init__(self, workspace: Path, directory: Path) -> None:
        self._workspace = workspace
        self._directory = directory
        self._kept = Journal(directory / "withdrawn.jsonl", "withdrawn results")
        self._store: TelemetryStore | None = None
        self._board: StatusBoard | None = None

    def of(self, run_id: str | None) -> Withdrawal | None:
        """Why this run's output must not be used now, or None."""

        if not run_id:
            return None
        board = self._open()
        found = None if board is None else board.of_run(run_id)
        if found is not None:
            if not found.tainted:
                return None
            return Withdrawal(found.label, found.entry.reason or "no reason given", found.event_id)
        for line in reversed(self._kept.readable()):
            if line.get("run") == run_id:
                return Withdrawal(line["label"], line["reason"], line["event_id"])
        return None

    def keep(self, record: str) -> None:
        """Write down the withdrawals of one team, for when its record is cleaned up."""

        board = self._open()
        if board is None:
            return
        for run_id, found in board.tainted(record).items():
            line = {
                "run": run_id,
                "label": found.label,
                "reason": found.entry.reason or "no reason given",
                "event_id": found.event_id,
            }
            with exclusive(
                self._directory / ".lock", wait=30.0, stale=120.0, what="withdrawn results"
            ):
                try:
                    self._kept.append(line)
                except JournalChanged:
                    self._append("withdrawn.jsonl", line)

    def note_read(
        self,
        producers: Iterable[str | None],
        *,
        shown: Iterable[str] = (),
        used: Iterable[str] = (),
    ) -> None:
        """Note what the run of now was shown and, in ``used``, what it built on."""

        self.note_given(producing_run(), producers, shown=shown, used=used)

    def note_given(
        self,
        reader: str | None,
        producers: Iterable[str | None],
        *,
        shown: Iterable[str] = (),
        used: Iterable[str] = (),
    ) -> None:
        """Note that a run was shown, or started with, items these runs produced."""

        found = sorted({run for run in producers if run and run != reader})
        items = {"shown": sorted(set(shown)), "used": sorted(set(used))}
        line = {"run": reader, "of": found, **{key: names for key, names in items.items() if names}}
        if reader is not None and len(line) + bool(found) > 2:
            self._append("reads.jsonl", line)

    def runs_with(self, item: str, how: str) -> set[str]:
        """The runs that were ``shown`` an item or ``used`` it."""

        return {line["run"] for line in self._lines("reads.jsonl") if item in line.get(how, ())}

    def cleared(self, run_id: str) -> bool:
        """Whether the record now says that this run's output stands after all."""

        board = self._open()
        found = None if board is None else board.of_run(run_id)
        return found is not None and not found.tainted

    def withdrawn(self) -> dict[str, str]:
        """The runs of earlier teams that are withdrawn now, with why."""

        found = {}
        for line in self._kept.readable():
            now = self.of(line["run"])
            if now is not None:
                found[line["run"]] = f"{now.label}: {now.reason}"
        return found

    def readers(self, run_ids: Iterable[str]) -> set[str]:
        """The runs that were shown a shared item one of these runs produced."""

        wanted = set(run_ids)
        return {line["run"] for line in self._lines("reads.jsonl") if wanted & set(line["of"])}

    def close(self) -> None:
        store, self._store, self._board = self._store, None, None
        if store is not None:
            store.close()

    def _open(self) -> StatusBoard | None:
        if self._board is None:
            if not (self._workspace / ".agent-telemetry" / "telemetry.sqlite3").is_file():
                return None
            self._store = TelemetryStore(self._workspace, read_only=True)
            self._board = StatusBoard(self._store)
        return self._board

    def _append(self, name: str, line: dict[str, Any]) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        append_durably(self._directory / name, json.dumps(line, separators=(",", ":")))

    def _lines(self, name: str) -> list[dict[str, Any]]:
        path = self._directory / name
        if not path.is_file():
            return []
        found = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                found.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return found
