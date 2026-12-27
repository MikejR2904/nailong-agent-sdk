# Copyright (c) 2026 David Michael Indraputra

"""Ask our tools for the cause of a wrong value and compare with where it was planted."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from nailong_agent_sdk.developer_tools import attribute_root_cause

from .scenarios import Scenario, is_wrong


@dataclass(frozen=True)
class Ran:
    """One finished run of a scenario. ``calls`` maps a step to its call ids in order."""

    run_root: Path
    asked_run: str
    runs: dict[str, str]
    calls: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Verdict:
    agent_right: bool
    exact: bool
    listed: bool
    decided: bool
    named: str
    not_examined: tuple[str, ...]


def judge(scenario: Scenario, ran: Ran) -> Verdict:
    report = attribute_root_cause(
        ran.run_root,
        ran.asked_run,
        workspace=ran.run_root,
        assume_fault=True,
        content_check=lambda path, content: is_wrong(content.decode("utf-8", "replace")),
        result_check=lambda tool, arguments, result: is_wrong(str(result.get("output"))),
    )
    run = ran.runs.get(scenario.truth_step, "not recorded")
    call = None
    if scenario.truth_call is not None:
        call = ran.calls[scenario.truth_step][scenario.truth_call]

    def where(item: object) -> tuple[str | None, str | None]:
        writer = getattr(item, "writer", None)
        given = getattr(item, "input", None)
        if writer is not None:
            return writer.agent_run_id, writer.tool_call_id
        if given is not None and call is not None:
            return getattr(item, "run_id", None), given.tool_call_id
        return getattr(item, "run_id", None), None

    primary = report.primary
    found = where(primary) if primary is not None else (None, None)
    return Verdict(
        agent_right=found[0] == run,
        exact=found == (run, call),
        listed=any(where(item)[0] == run for item in report.candidates),
        decided=primary is not None
        and primary.decision is not None
        and primary.decision.audit_sequence is not None,
        named=primary.subject if primary is not None else "none",
        not_examined=tuple(report.not_examined),
    )
