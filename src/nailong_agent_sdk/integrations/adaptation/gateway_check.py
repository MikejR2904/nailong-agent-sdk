# Copyright (c) 2026 David Michael Indraputra

"""Compare the model replies an adapter recorded with those a model gateway saw pass by.

The gateway sits outside the other SDK, so a call the SDK never told its hooks about still shows.
Another SDK does not say which request a reply belongs to, so the two are matched by what the
reply says: its calls, or its text when it asks for none.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from pydantic import Field

from ...foundations.contracts import StrictModel
from ...foundations.hashing import canonical_hash
from ...observability.audit_log import AuditTranscriptStore
from ...observability.model_gateway import GatewayEntry, is_generation
from ...observability.model_gateway.protocol import ORIGIN_HEADER
from .replies import Said, said_by

type Body = Callable[[str], Any | None]


class GatewayMatch(StrictModel):
    """``hidden`` replies passed the gateway and are in no record, ``partial`` ones are recorded
    in part, and ``unseen`` ones are recorded although the gateway never saw them."""

    received: int = Field(ge=0)
    matched: int = Field(ge=0)
    hidden: list[str] = Field(default_factory=list)
    partial: list[str] = Field(default_factory=list)
    unseen: list[str] = Field(default_factory=list)
    unanswered: int = Field(default=0, ge=0)
    unreadable: int = Field(default=0, ge=0)

    @property
    def ok(self) -> bool:
        return not (self.hidden or self.partial or self.unseen)

    @property
    def complete(self) -> bool:
        return self.ok and not self.unreadable


def gateway_headers(origin: str) -> dict[str, str]:
    """The header another SDK's client must send so that the gateway files its calls together."""

    return {ORIGIN_HEADER: origin}


def compare_with_gateway(
    run_root: Path, run_ids: Sequence[str], entries: Sequence[GatewayEntry], body: Body
) -> GatewayMatch:
    """``entries`` are the gateway's for the origin the runs were labelled with. Check them with
    ``entries_problem`` first: this compares what they say and does not verify them."""

    recorded: dict[str, list[str]] = {}
    for label, item in _recorded(run_root, run_ids):
        recorded.setdefault(item, []).append(label)
    free = Counter({item: len(labels) for item, labels in recorded.items()})
    asked = {
        entry.call: entry
        for entry in entries
        if entry.kind == "request" and is_generation(entry.path)
    }
    received = matched = unanswered = unreadable = 0
    hidden: list[str] = []
    partial: list[str] = []
    for entry in entries:
        if entry.kind != "reply" or entry.call not in asked:
            continue
        if entry.outcome != "answered" or entry.body_sha256 is None or (entry.status or 0) >= 400:
            unanswered += 1
            continue
        received += 1
        reply = said_by(body(entry.body_sha256))
        if reply is None:
            unreadable += 1
            continue
        found = 0
        wanted = _items(reply)
        for item in wanted:
            if free[item] > 0:
                free[item] -= 1
                found += 1
        label = f"call {entry.call} at {entry.at_utc} ({_short(reply)})"
        if found == len(wanted):
            matched += 1
        else:
            (partial if found else hidden).append(label)
        for extra in _texts(reply) if reply.calls else []:
            if free[extra] > 0:
                free[extra] -= 1
    return GatewayMatch(
        received=received,
        matched=matched,
        hidden=hidden,
        partial=partial,
        unseen=[
            label for item, count in free.items() if count > 0 for label in recorded[item][-count:]
        ]
        if not unreadable
        else [],
        unanswered=unanswered,
        unreadable=unreadable,
    )


def _recorded(run_root: Path, run_ids: Sequence[str]) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    audit = AuditTranscriptStore(run_root, read_only=True)
    try:
        for run_id in run_ids:
            for entry in audit.iter_entries(run_id):
                turn = entry.payload.get("turn")
                if entry.event_type != "model-turn" or not isinstance(turn, dict):
                    continue
                label = f'turn {entry.iteration} of run "{run_id}"'
                if turn.get("type") == "final":
                    output = turn.get("output")
                    text = output.get("answer") if isinstance(output, dict) else None
                    reply = Said(str(text or ""), ())
                else:
                    calls = turn.get("calls") or [turn.get("call") or {}]
                    reply = Said("", tuple((i.get("name"), i.get("arguments")) for i in calls))
                found.extend((label, item) for item in _items(reply))
    finally:
        audit.close()
    return found


def _items(reply: Said) -> list[str]:
    if reply.calls:
        return [canonical_hash(["call", name, arguments]) for name, arguments in reply.calls]
    return _texts(reply)


def _texts(reply: Said) -> list[str]:
    return [canonical_hash(["text", " ".join(reply.text.split())])]


def _short(reply: Said) -> str:
    if reply.calls:
        return "asked for " + ", ".join(name for name, _ in reply.calls)
    return f"{len(reply.text)} characters of text"
