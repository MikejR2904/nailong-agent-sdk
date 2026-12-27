# Copyright (c) 2026 David Michael Indraputra

"""Turn values of another SDK into plain JSON values and text that the ledgers can keep."""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Mapping
from typing import Any

from ...foundations.hashing import canonical_json

MAX_DEPTH = 24


def plain(value: Any, *, depth: int = 0) -> Any:
    """The value as JSON data; anything with no JSON form becomes its text."""

    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if depth >= MAX_DEPTH:
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): plain(item, depth=depth + 1) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [plain(item, depth=depth + 1) for item in value]
    if isinstance(value, set | frozenset):
        return [plain(item, depth=depth + 1) for item in sorted(value, key=repr)]
    dump = getattr(value, "model_dump", None)
    if callable(dump) and not isinstance(value, type):
        return plain(dump(mode="json"), depth=depth + 1)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        fields = {item.name: getattr(value, item.name) for item in dataclasses.fields(value)}
        return plain(fields, depth=depth + 1)
    return str(value)


def as_text(value: Any) -> str:
    known = plain(value)
    return known if isinstance(known, str) else canonical_json(known)


def as_arguments(value: Any) -> dict[str, Any]:
    """Call arguments as a mapping. Text that is not a JSON object is kept under ``input``."""

    if isinstance(value, str):
        try:
            decoded = json.loads(value) if value.strip() else {}
        except ValueError:
            decoded = value
        value = decoded
    known = plain(value)
    if known is None:
        return {}
    return known if isinstance(known, dict) else {"input": known}
