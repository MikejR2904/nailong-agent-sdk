# Copyright (c) 2026 David Michael Indraputra

"""Which other runs an episode's content came from, so a withdrawal can reach it and its summaries.

A tool result names the run behind it as ``agent_run_id`` (the answer of a helper agent) or
``producer_run_id`` (a shared finding or page). The ids are kept on the episode and on every summary
made from it, and are left out of a stored record that has none, so records written before they
existed keep their hashes.

An item that says ``withdrawn_because`` was already withdrawn when it was shown. The agent was told,
so its run is not named: hiding the result again would also hide the valid items beside it. The tool
that returns such an item puts the warning in its text, where a summary keeps it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

PRODUCER_KEYS = ("agent_run_id", "producer_run_id")
PRODUCER_FIELD = "producer_run_ids"
WITHDRAWN_KEY = "withdrawn_because"
MAX_PRODUCERS = 200
MAX_DEPTH = 5


def producing_runs(content: Mapping[str, Any] | None) -> list[str]:
    """The runs named in the result of a call, in order, without repeats."""

    found: dict[str, None] = {}
    if content is not None:
        _collect(content.get("result"), found, 0)
    return list(found)[:MAX_PRODUCERS]


def merged_producers(groups: Iterable[Iterable[str]]) -> list[str]:
    return list(dict.fromkeys(run for group in groups for run in group))


def without_empty_producers(data: dict[str, Any]) -> dict[str, Any]:
    if not data.get(PRODUCER_FIELD):
        data.pop(PRODUCER_FIELD, None)
    return data


def _collect(value: Any, found: dict[str, None], depth: int) -> None:
    if depth > MAX_DEPTH or len(found) >= MAX_PRODUCERS:
        return
    if isinstance(value, Mapping):
        if value.get(WITHDRAWN_KEY):
            return
        for key, item in value.items():
            if key in PRODUCER_KEYS and isinstance(item, str) and item:
                found[item] = None
            elif isinstance(item, Mapping | list | tuple):
                _collect(item, found, depth + 1)
    elif isinstance(value, list | tuple):
        for item in value:
            _collect(item, found, depth + 1)
