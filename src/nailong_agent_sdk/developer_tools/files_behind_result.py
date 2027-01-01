# Copyright (c) 2026 David Michael Indraputra

"""Name the files a rejected tool result rests on, who wrote them, and which had to change.

A simulator or a linter reports on files that somebody wrote earlier. When the tool noted the files
it read, its result can be compared with the nearest call of the same tool, with the same
arguments, whose result passes the check. The files that differ between the two are the ones that
had to change for the result to pass, so the reason lies in at least one of them and not in the
others. That does not say the old content was wrong: a test can also pass because the test was
made weaker.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..memory.context_projection import FileToolResultJournal
from ..tools.artifacts import ArtifactStore, ArtifactVersion
from .attribute_defect import DefectWriter, _writer

MAX_NAMED = 5
PASSED_NOTE = (
    "Whether the old content was wrong or the new one only lets the check pass is not decided here."
)

type ResultCheck = Callable[[str, dict[str, Any], dict[str, Any]], bool]


class FileBehindResult(StrictModel):
    """One file a tool read. ``writers`` are the recorded writes that left exactly these bytes;
    ``had_to_change`` is None when no passing result is there to compare with."""

    path: str
    sha256: str
    writers: list[DefectWriter] = Field(default_factory=list)
    had_to_change: bool | None = None

    @property
    def writer(self) -> DefectWriter | None:
        return self.writers[0] if len(self.writers) == 1 else None


class FilesBehindResult(StrictModel):
    """The files behind a rejected result and the passing result they were compared with."""

    files: list[FileBehindResult]
    passed_in_run: str | None = None
    passed_in_call: str | None = None
    also_differs: list[str] = Field(default_factory=list)
    reason: str

    @property
    def suspects(self) -> list[FileBehindResult]:
        """The files the reason can lie in, as far as the records tell them apart."""

        return [item for item in self.files if item.had_to_change is not False]

    @property
    def narrowed(self) -> bool:
        return self.passed_in_call is not None and bool(self.suspects)


def used_files(result: object) -> dict[str, str]:
    """The files a journaled result says its tool read, each with the digest of what it read."""

    noted = result.get("files_used") if isinstance(result, dict) else None
    return {
        str(item["path"]): str(item["sha256"])
        for item in (noted if isinstance(noted, list) else [])
        if isinstance(item, dict) and {"path", "sha256"} <= item.keys()
    }


def versions_used(
    result: object, by_path: dict[str, list[ArtifactVersion]]
) -> dict[str, list[ArtifactVersion]]:
    """The recorded versions of each file that hold the bytes the tool read."""

    return {
        path: [item for item in by_path.get(path, []) if item.sha256 == digest]
        for path, digest in used_files(result).items()
    }


def files_behind_result(
    journal: FileToolResultJournal,
    handle_id: str,
    is_defective: ResultCheck,
    store: ArtifactStore | None = None,
) -> FilesBehindResult | None:
    """None when the tool noted no file. Reads only."""

    record = journal.read(handle_id)
    call, used = record["call"], used_files(record["result"])
    if not used:
        return None
    by_path = {} if store is None else {path: store.history(path) for path in used}
    versions = versions_used(record["result"], by_path)
    best = _nearest_pass(journal, handle_id, call, used, is_defective)
    if best is None:
        run_id = call_id = None
        changed: set[str] = set()
        reason = (
            f"The tool read {len(used)} file(s) and no recorded call of it with the same arguments "
            "passed, so nothing tells the files apart."
        )
    else:
        run_id, call_id, changed = best
        reason = _said(changed, used, run_id, call_id)
    return FilesBehindResult(
        files=[
            FileBehindResult(
                path=path,
                sha256=digest,
                writers=[_writer(item) for item in versions[path]],
                had_to_change=None if best is None else path in changed,
            )
            for path, digest in sorted(used.items())
        ],
        passed_in_run=run_id,
        passed_in_call=call_id,
        also_differs=sorted(changed - used.keys()),
        reason=reason,
    )


def _nearest_pass(
    journal: FileToolResultJournal,
    handle_id: str,
    call: dict[str, Any],
    used: dict[str, str],
    is_defective: ResultCheck,
) -> tuple[str, str, set[str]] | None:
    best: tuple[tuple[int, int], str, str, set[str]] | None = None
    here = _order(handle_id)
    for run_id in journal.run_ids():
        for other_id in journal.handles_of(run_id):
            other = journal.read(other_id)
            asked, result = other.get("call"), other.get("result")
            if not isinstance(asked, dict) or not isinstance(result, dict):
                continue
            if (asked.get("name"), asked.get("arguments")) != (call["name"], call["arguments"]):
                continue
            files = used_files(result)
            if not files or result.get("status") != "succeeded":
                continue
            if is_defective(asked["name"], asked["arguments"], result):
                continue
            changed = {
                path for path in used.keys() | files.keys() if used.get(path) != files.get(path)
            }
            key = (len(changed), abs(_order(other_id) - here))
            if best is None or key < best[0]:
                best = (key, run_id, str(asked["id"]), changed)
    return None if best is None else best[1:]


def _order(handle_id: str) -> int:
    number = handle_id.rpartition("-")[2]
    return int(number) if number.isdigit() else 0


def _said(changed: set[str], used: dict[str, str], run_id: str, call_id: str) -> str:
    passed = f'call "{call_id}" of run "{run_id}"'
    if not changed:
        return (
            f"The same {len(used)} file(s) passed in {passed}, so the reason is not in them: the "
            "tool gives different results for the same files, or read something it did not note."
        )
    named = ", ".join(sorted(changed)[:MAX_NAMED])
    more = f" and {len(changed) - MAX_NAMED} more" if len(changed) > MAX_NAMED else ""
    return (
        f"The tool read {len(used)} file(s). Compared with {passed}, which passed, only {named}"
        f"{more} differ(s), so the reason lies in at least one of them. {PASSED_NOTE}"
    )
