# Copyright (c) 2026 David Michael Indraputra

"""What the recorder of a run said it could not see, for runs that came from another SDK."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from ..observability.telemetry_store import TelemetryStore

COVERAGE_EVENT = "adaptation.declared"


def coverage_notes(run_root: Path, run_ids: Iterable[str]) -> list[str]:
    """One note for each different declaration. A run of our own agent loop declares nothing."""

    if not (run_root / ".agent-telemetry" / "telemetry.sqlite3").is_file():
        return []
    notes: dict[str, None] = {}
    telemetry = TelemetryStore(run_root, read_only=True)
    try:
        for run_id in dict.fromkeys(run_ids):
            for event in telemetry.iter_events(run_id, event_types={COVERAGE_EVENT}):
                gaps = event.payload.get("gaps") or []
                limits = " ".join(str(item) for item in gaps) if isinstance(gaps, list) else ""
                notes[
                    f"Runs recorded from {event.payload.get('framework')} are at support level "
                    f'"{event.payload.get("level")}". {limits}'.rstrip()
                ] = None
    finally:
        telemetry.close()
    return list(notes)
