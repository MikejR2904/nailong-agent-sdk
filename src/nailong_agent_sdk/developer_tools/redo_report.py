# Copyright (c) 2026 David Michael Indraputra

"""Find where a wrong text came from: the runs it passed and the remembered items that hold it."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..foundations.hashing import canonical_json
from .attribute_lineage import LineageAttribution, attribute_lineage
from .memory_effect import instructed_memory, text_finder


def trace_text(
    run_root: Path, workspace: Path, run_id: str, wrong_text: tuple[str, ...]
) -> LineageAttribution | None:
    """Follow a wrong text upstream from a run, whatever its case and spacing, or None when the
    records cannot be read."""

    holds = text_finder(wrong_text)

    def wrong_file(path: str, content: bytes) -> bool:
        return holds(content.decode("utf-8", errors="replace"))

    def wrong_result(tool: str, arguments: dict[str, Any], result: dict[str, Any]) -> bool:
        return holds(canonical_json(result))

    try:
        return attribute_lineage(
            run_root, workspace, run_id, wrong_file, is_defective_result=wrong_result
        )
    except ValueError:
        return None


def memory_origins(
    report: LineageAttribution, run_root: Path | None = None, wrong_text: tuple[str, ...] = ()
) -> list[str]:
    """The remembered items a trace ends at, the main origin first. With ``run_root`` and the
    wrong text it also names the items in the instructions of the runs it passed that hold it."""

    inputs = [report.origin_input, *(item.input for item in report.other_origins)]
    found = [name for ref in inputs if ref for name in ref.memory_refs]
    if run_root is not None and wrong_text:
        runs = [report.run_id, *(hop.run_id for hop in report.hops), report.origin_run_id]
        runs += [item.run_id for item in report.other_origins]
        passed = dict.fromkeys(run for run in runs if run)
        found += instructed_memory(run_root, passed, wrong_text)
    return list(dict.fromkeys(found))


def runs_behind(run_root: Path, workspace: Path) -> Callable[[str, tuple[str, ...]], list[str]]:
    """A function from a run id and the wrong text it gave to the runs that text came through,
    as the lineage part of the root-cause report traces it: over files, tool results and the
    answers of other agents. A run that received nothing with the text in it gives none."""

    def behind(run_id: str, wrong_text: tuple[str, ...]) -> list[str]:
        report = trace_text(run_root, workspace, run_id, wrong_text)
        if report is None:
            return []
        found = [report.origin_run_id, *(hop.run_id for hop in report.hops)]
        found += [item.run_id for item in report.other_origins]
        return list(dict.fromkeys(item for item in found if item and item != run_id))

    return behind
