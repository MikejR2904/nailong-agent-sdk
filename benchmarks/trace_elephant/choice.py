"""The rule order, chosen on the development half before the held-out half was scored.

All 64 orders of one to four rules were scored on the 108 development runs. This one named the
annotated turn most often there (24 of 108); on equal counts the one that named the agent more
often won.
"""

from __future__ import annotations

from typing import Any

from benchmarks.trace_elephant.rules import first_of

ORDER = ("EDIT", "FAILED", "REPEAT", "ANSWER")
_pick = first_of(ORDER)


def CHOSEN(row: dict[str, Any]) -> int | None:
    return _pick(row["signals"])
