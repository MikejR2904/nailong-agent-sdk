"""Bring TraceElephant runs (arXiv 2604.22708, CC BY 4.0) into this SDK's own records.

Each recorded step becomes one model turn: what the agent was sent, what it answered and which
agent it was. After that the SDK's ordinary readers work on it, as on a run of its own. Nothing
of the label is written into the records.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nailong_agent_sdk.agent.model_recording import (
    DEFAULT_STABILITY,
    MODEL_TURN_EVENT,
    ModelTurnEnvelope,
    ModelTurnStore,
)
from nailong_agent_sdk.agent.model_replay import recorded_envelopes
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore


@dataclass(frozen=True)
class Label:
    """The annotators' answer, kept apart from the records."""

    group: str
    name: str
    agent: str
    step: int
    reason: str
    truth: str | None
    steps: int

    @property
    def held_out(self) -> bool:
        return hashlib.sha256(self.name.encode()).digest()[0] % 2 == 1


@dataclass(frozen=True)
class Turn:
    number: int
    agent: str
    shown: list[str]
    said: str
    calls: list[tuple[str, str]]


def labels(data: Path) -> tuple[list[tuple[Path, Label]], list[str]]:
    """Every run with a usable label, and the names of those without one."""

    found, unusable = [], []
    for path in sorted(data.glob("*/*/trace_metadata.json")):
        about = json.loads(path.read_text(encoding="utf-8"))
        steps = _steps(path.parent)
        try:
            step = int(about["mistake_step"])
        except (TypeError, ValueError):
            step = 0
        if not 1 <= step <= len(steps):
            unusable.append(path.parent.name)
            continue
        group = path.parent.parent.name.replace("-runs", "")
        label = Label(
            group=group,
            name=path.parent.name,
            agent=about["mistake_agent"],
            step=step,
            reason=str(about.get("mistake_reason") or ""),
            truth=about.get("ground_truth"),
            steps=len(steps),
        )
        found.append((path.parent, label))
    return found, unusable


def bring_in(source: Path, root: Path) -> str:
    """Write one run into the records under ``root`` and return its run id."""

    store = ModelTurnStore(root)
    telemetry = TelemetryStore(root)
    actor = TelemetryActor(kind="importer", identifier="trace-elephant")
    events, previous = [], None
    try:
        for number, step in enumerate(_steps(source), 1):
            message = step["output"]["choices"][0]["message"]
            body = {
                "agent": step["agent_name"],
                "observations": step["input"]["messages"],
            }
            turn = {
                "text": _text(message.get("content")),
                "calls": [
                    {
                        "id": str(call.get("id")),
                        "name": call["function"]["name"],
                        "arguments": call["function"]["arguments"],
                    }
                    for call in message.get("tool_calls") or step.get("tool_logs") or []
                ],
            }
            request, manifest = store.put_request(body)
            envelope = ModelTurnEnvelope.seal(
                run_id=source.name,
                turn=number,
                request_sha256=request,
                request_manifest_sha256=manifest,
                request_stable_sha256=DEFAULT_STABILITY.stable_digest(body),
                stability_rules_sha256=DEFAULT_STABILITY.digest,
                response_sha256=store.put({"turn": turn}),
                previous_sha256=previous,
            )
            previous = envelope.envelope_sha256
            events.append(
                telemetry.build_event(
                    MODEL_TURN_EVENT,
                    TelemetryContext(run_id=source.name, agent_id=step["agent_name"]),
                    actor=actor,
                    authority=TelemetryAuthority.DETERMINISTIC,
                    status="recorded",
                    payload=envelope.model_dump(mode="json"),
                )
            )
        telemetry.append_many(events)
    finally:
        telemetry.close()
    return source.name


def turns(root: Path, run_id: str) -> list[Turn]:
    """The run as the records hold it."""

    store = ModelTurnStore(root, read_only=True)
    found = []
    for envelope in recorded_envelopes(root, run_id):
        request = store.get_request(envelope.request_manifest_sha256)
        answer = store.get(envelope.response_sha256)["turn"]
        found.append(
            Turn(
                number=envelope.turn,
                agent=request["agent"],
                shown=[_text(message.get("content")) for message in request["observations"]],
                said=answer["text"],
                calls=[(call["name"], call["arguments"]) for call in answer["calls"]],
            )
        )
    return found


def _steps(source: Path) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = json.loads(
        (source / "step_records.json").read_text(encoding="utf-8")
    )
    return steps


def _text(content: Any) -> str:
    return content if isinstance(content, str) else "\n".join(_parts(content))


def _parts(content: Any) -> Iterator[str]:
    for part in content or []:
        if isinstance(part, str):
            yield part
        elif isinstance(part, dict) and isinstance(part.get("text"), str):
            yield part["text"]
