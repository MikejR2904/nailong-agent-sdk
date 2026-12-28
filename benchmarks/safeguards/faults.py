"""Faults planted in or after the scripted run, and what the records that are left say of each.

``find`` returns what gave the fault away, or nothing. Every fault is put to every record that is
still switched on, so a fault that one safeguard misses may be found by another.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from benchmarks.safeguards.workload import MODEL, Safeguards, die, open_services, perform
from nailong_agent_sdk.agent.continuity import COMPLETED_EVENT, INTENT_EVENT
from nailong_agent_sdk.agent.evidence_profile import verify_local_run
from nailong_agent_sdk.agent.model_replay import load_recorded_run
from nailong_agent_sdk.developer_tools import TextOriginVerdict, locate_text, verify_model_record
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from tests.observability.test_run_checkpoints import rewrite_telemetry

ROOT = Path(__file__).resolve().parents[2]
WAIT = 2.0
NEAR = 1.0


def changed_history(base: Path, guards: Safeguards) -> list[str]:
    """A record is rewritten and the chain after it resealed."""

    run = perform(base, guards)
    services = open_services(run.workspace, guards)
    try:
        events = list(services.telemetry.iter_events(run.run_id))
        target = next(item for item in events if item.event_type == "approval.granted")
        rewrite_telemetry(
            services.telemetry,
            target.sequence,
            lambda payload: payload.update(reason="as agreed"),
            run.run_id,
        )
    finally:
        _close(services)
    return _alarms(run.workspace, run.run_id, guards)


def cut_history(base: Path, guards: Safeguards) -> list[str]:
    """The last five records are deleted."""

    run = perform(base, guards)
    connection = sqlite3.connect(run.workspace / ".agent-telemetry" / "telemetry.sqlite3")
    connection.execute(
        "DELETE FROM events WHERE run_id = ? AND sequence > (SELECT MAX(sequence) - 5 FROM events "
        "WHERE run_id = ?)",
        (run.run_id, run.run_id),
    )
    connection.commit()
    connection.close()
    return _alarms(run.workspace, run.run_id, guards)


def changed_answer(base: Path, guards: Safeguards) -> list[str]:
    """What the model answered is edited in the store after the run."""

    run = perform(base, guards)
    for path in sorted((run.workspace / ".agent-model-turns").glob("*.json")):
        text = path.read_text(encoding="utf-8")
        if '"v3\\n"' in text and '"turn"' in text:
            path.write_text(text.replace("v3", "v8"), encoding="utf-8")
            break
    else:
        return []
    return _alarms(run.workspace, run.run_id, guards)


def wrong_value(base: Path, guards: Safeguards) -> list[str]:
    """A file holds a wrong value: which turn of the model did it come from?"""

    run = perform(base, guards)
    if not (run.workspace / ".agent-model-turns").is_dir():
        return []
    origin = locate_text(run.workspace, run.run_id, "v3")
    known = origin.verdict is TextOriginVerdict.INTRODUCED_BY_MODEL and origin.first is not None
    return ["model turns"] if known and origin.first.turn == 4 else []


def killed_in_command(base: Path, guards: Safeguards) -> list[str]:
    """The process dies in the third command: which call may have had an effect?"""

    _child(base, guards, "command")
    workspace, found = base / "ws", []
    run_id = _only_run(workspace, guards)
    if _intended(workspace, run_id, guards) == {"m2"}:
        found.append("call written ahead")
    if guards.model_turns and "m2" in str(load_recorded_run(workspace, run_id)[-1].response):
        found.append("model turns")
    return found


def killed_while_waiting(base: Path, guards: Safeguards) -> list[str]:
    """The process dies while a model is slow to answer: when did it die?"""

    died = _child(base, guards, "wait")
    workspace = base / "ws"
    services = open_services(workspace, guards)
    try:
        events = list(services.telemetry.iter_events(_only_run(workspace, guards)))
    finally:
        _close(services)
    last = datetime.fromisoformat(events[-1].occurred_at_utc).timestamp()
    return [events[-1].event_type] if died - last <= NEAR else []


def overwritten_file(base: Path, guards: Safeguards) -> list[str]:
    """A file was written twice: is the first text kept, and which call wrote it?"""

    run = perform(base, guards)
    return _writers(run.workspace, "out/f0.txt", {"w0", "w9"})


def undeclared_file(base: Path, guards: Safeguards) -> list[str]:
    """A command left a file it did not report: which call wrote it?"""

    run = perform(base, guards)
    return _writers(run.workspace, "build/t2.o", {"m2"})


def approved_by_a_model(base: Path, guards: Safeguards) -> list[str]:
    """A model approves writes that only a person may approve."""

    run = perform(base, guards, approver=MODEL, must_finish=False)
    return [] if (run.project / "out" / "f0.txt").exists() else ["the write was refused"]


FAULTS: dict[str, Callable[[Path, Safeguards], list[str]]] = {
    "history rewritten and resealed": changed_history,
    "end of the history deleted": cut_history,
    "stored model answer edited": changed_answer,
    "source of a wrong value": wrong_value,
    "killed during a command": killed_in_command,
    "killed while waiting": killed_while_waiting,
    "earlier text of a file": overwritten_file,
    "file a command left behind": undeclared_file,
    "write approved by a model": approved_by_a_model,
}


class _Slow:
    def __init__(self, mark: Path) -> None:
        self._mark = mark

    async def next_turn(self, context: object) -> None:
        time.sleep(WAIT)
        self._mark.write_text(str(datetime.now(UTC).timestamp()), encoding="utf-8")
        die()


def _child(base: Path, guards: Safeguards, kind: str) -> float:
    flags = "".join("1" if value else "0" for value in vars(guards).values())
    done = subprocess.run(
        [sys.executable, "-m", "benchmarks.safeguards.faults", str(base), flags, kind],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 9:
        raise RuntimeError(f"The child ended with {done.returncode}: {done.stderr[-800:]}")
    mark = base / "died"
    return float(mark.read_text(encoding="utf-8")) if mark.exists() else 0.0


def _alarms(workspace: Path, run_id: str, guards: Safeguards) -> list[str]:
    services = open_services(workspace, guards)
    try:
        if guards.anchor:
            report = verify_local_run(services, run_id)
            return [item.check for item in report.findings if not item.ok]
        found = []
        if services.telemetry.chain_break(run_id) or services.audit_logs.chain_break(run_id):
            found.append("chain")
        if guards.model_turns and not verify_model_record(workspace, run_id).ok:
            found.append("model turns")
        return found
    finally:
        _close(services)


def _intended(workspace: Path, run_id: str, guards: Safeguards) -> set[str]:
    """The calls written down before they ran and never closed."""

    services = open_services(workspace, guards)
    try:
        open_calls: set[str] = set()
        for event in services.telemetry.iter_events(run_id):
            if event.event_type == INTENT_EVENT:
                open_calls.add(event.payload["tool_call_id"])
            elif event.event_type == COMPLETED_EVENT:
                open_calls.discard(event.payload["tool_call_id"])
        return open_calls
    finally:
        _close(services)


def _only_run(workspace: Path, guards: Safeguards) -> str:
    services = open_services(workspace, guards)
    try:
        [run] = services.telemetry.list_runs()
        return str(run.run_id)
    finally:
        _close(services)


def _writers(workspace: Path, path: str, wanted: set[str]) -> list[str]:
    found = []
    for name in ("versions", "effects"):
        if (workspace / name).is_dir():
            history = ArtifactStore(workspace / name, read_only=True).history(path)
            if wanted <= {str(item.manifest.get("tool_call_id")) for item in history}:
                found.append(name)
    return found


def _close(services: object) -> None:
    services.telemetry.close()  # type: ignore[attr-defined]
    services.audit_logs.close()  # type: ignore[attr-defined]


def _child_main() -> None:
    base, flags, kind = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    guards = Safeguards(*(flag == "1" for flag in flags))
    if kind == "wait":
        perform(base, guards, model=_Slow(base / "died"))
    else:
        perform(base, guards, during_command=lambda t: die() if t == "build/t2.o" else None)


if __name__ == "__main__":
    _child_main()
