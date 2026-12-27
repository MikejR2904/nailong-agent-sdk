# Copyright (c) 2026 David Michael Indraputra

"""Find the runs a wrong text came through, for a live team that has to decide what to redo."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..foundations.hashing import canonical_json
from .attribute_lineage import attribute_lineage


def runs_behind(run_root: Path, workspace: Path) -> Callable[[str, tuple[str, ...]], list[str]]:
    """A function from a run id and the wrong text it gave to the runs that text came through,
    as the lineage part of the root-cause report traces it: over files, tool results and the
    answers of other agents. A run that received nothing with the text in it gives none."""

    def behind(run_id: str, wrong_text: tuple[str, ...]) -> list[str]:
        wanted = [" ".join(text.split()).casefold() for text in wrong_text]

        def holds(text: str) -> bool:
            plain = " ".join(text.split()).casefold()
            return any(item in plain for item in wanted)

        def wrong_file(path: str, content: bytes) -> bool:
            return holds(content.decode("utf-8", errors="replace"))

        def wrong_result(tool: str, arguments: dict[str, Any], result: dict[str, Any]) -> bool:
            return holds(canonical_json(result))

        try:
            report = attribute_lineage(
                run_root, workspace, run_id, wrong_file, is_defective_result=wrong_result
            )
        except ValueError:
            return []
        found = [report.origin_run_id, *(hop.run_id for hop in report.hops)]
        found += [item.run_id for item in report.other_origins]
        return list(dict.fromkeys(item for item in found if item and item != run_id))

    return behind
