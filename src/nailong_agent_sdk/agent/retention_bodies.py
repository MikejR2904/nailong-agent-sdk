# Copyright (c) 2026 David Michael Indraputra

"""Removing the stored model-turn bodies of pruned runs without touching a body still in use."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ..foundations.atomic_io import replace_atomic, unique_temporary_path
from ..foundations.errors import AgentSdkError
from ..foundations.identifiers import file_safe_name
from ..observability.telemetry_store import TelemetryStore
from .model_recording import (
    MODEL_CALL_FAILED_EVENT,
    MODEL_TURN_DIRECTORY,
    MODEL_TURN_EVENT,
    ModelTurnStore,
)

PENDING_DIRECTORY = ".pending-removal"
MINIMUM_PIN_AGE_SECONDS = 86_400.0


def note_run_bodies(run_root: Path, telemetry: TelemetryStore, run_id: str) -> None:
    payloads = _payloads(telemetry, run_id)
    if not payloads:
        return
    store = ModelTurnStore(run_root)
    digests: set[str] = set()
    for payload in payloads:
        digests.update(_named_by(store, payload)[0])
    directory = run_root / MODEL_TURN_DIRECTORY / PENDING_DIRECTORY
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{file_safe_name(run_id)}.json"
    temporary = unique_temporary_path(target)
    temporary.write_text(json.dumps(sorted(digests)), encoding="utf-8")
    replace_atomic(temporary, target)


def sweep_pruned_bodies(
    run_root: Path, telemetry: TelemetryStore, older_than_seconds: float
) -> tuple[int, int]:
    directory = run_root / MODEL_TURN_DIRECTORY / PENDING_DIRECTORY
    pending = sorted(directory.glob("*.json")) if directory.is_dir() else []
    if not pending:
        return 0, 0
    candidates: set[str] = set()
    for path in pending:
        candidates.update(json.loads(path.read_text(encoding="utf-8")))
    store = ModelTurnStore(run_root)

    def referenced() -> set[str]:
        found: set[str] = set()
        for activity in telemetry.run_activity():
            for payload in _payloads(telemetry, activity.run_id):
                names, unreadable = _named_by(store, payload)
                if unreadable is not None:
                    raise AgentSdkError(
                        "MODEL_BODIES_UNREADABLE",
                        f'Run "{activity.run_id}" is kept but its request manifest '
                        f'"{unreadable[:12]}" cannot be read, so what it still uses is unknown; '
                        "no model-turn body was removed.",
                    )
                found.update(names)
        return found

    removed = store.sweep(candidates, referenced, max(older_than_seconds, MINIMUM_PIN_AGE_SECONDS))
    for path in pending:
        path.unlink(missing_ok=True)
    return removed


def _payloads(telemetry: TelemetryStore, run_id: str) -> list[dict[str, Any]]:
    return [
        event.payload
        for event in telemetry.iter_events(
            run_id, event_types={MODEL_TURN_EVENT, MODEL_CALL_FAILED_EVENT}
        )
    ]


def _named_by(store: ModelTurnStore, payload: dict[str, Any]) -> tuple[Iterable[str], str | None]:
    names = [
        payload[key]
        for key in ("response_sha256", "reasoning_sha256")
        if isinstance(payload.get(key), str)
    ]
    manifest = payload.get("request_manifest_sha256")
    if not isinstance(manifest, str):
        return names, None
    try:
        return [*names, *store.request_digests(manifest)], None
    except ValueError:
        return [*names, manifest], manifest
