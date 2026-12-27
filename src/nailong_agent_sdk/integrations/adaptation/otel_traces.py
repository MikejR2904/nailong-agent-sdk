# Copyright (c) 2026 David Michael Indraputra

"""Rebuild agent runs from saved OpenTelemetry traces that follow the GenAI conventions.

The input is OTLP JSON, as the Collector's file exporter writes it. The records are made when the
trace is read, so they show what the trace said then and cannot show that it was complete or
unchanged before.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...agent.runtime import AgentRuntimeServices
from .coverage import Coverage, Sight, SupportLevel
from .files import FileRule
from .intake import RunIntake, SentBy
from .plain import as_text

AGENT, TOOL, CHAT = "invoke_agent", "execute_tool", "chat"
_ERROR = {2, "2", "STATUS_CODE_ERROR"}


@dataclass(frozen=True)
class Span:
    span_id: str
    parent_id: str | None
    name: str
    start: int
    end: int
    attributes: dict[str, Any]
    failed: str | None

    @property
    def operation(self) -> str | None:
        return self.attributes.get("gen_ai.operation.name")

    def json_value(self, name: str) -> Any:
        """An attribute that holds JSON, which exporters also write as a string."""

        value = self.attributes.get(name)
        if not isinstance(value, str):
            return value
        try:
            return json.loads(value)
        except ValueError:
            return value


@dataclass(frozen=True)
class ImportedTrace:
    coverage: Coverage
    runs: dict[str, str]
    skipped: int


def read_spans(path: Path) -> list[Span]:
    """The spans of a file that holds one OTLP JSON object, or one on every line."""

    text = path.read_text(encoding="utf-8")
    try:
        documents = [json.loads(text)]
    except ValueError:
        documents = [json.loads(line) for line in text.splitlines() if line.strip()]
    return [span for document in documents for span in spans_of(document)]


def spans_of(document: Mapping[str, Any]) -> Iterable[Span]:
    if not isinstance(document.get("resourceSpans"), list):
        raise ValueError(
            'The trace document holds no "resourceSpans" list, so it is not OTLP JSON.'
        )
    for resource in document["resourceSpans"]:
        for scope in resource.get("scopeSpans") or []:
            for item in scope.get("spans") or []:
                yield _span(item)


def import_trace(
    services: AgentRuntimeServices,
    spans: Iterable[Span],
    *,
    workspace: Path | None = None,
    file_rule: FileRule | None = None,
) -> ImportedTrace:
    known = {span.span_id: span for span in spans}
    ordered = list(known.values())
    coverage = _coverage(ordered)
    intake = RunIntake(services, coverage, workspace=workspace, file_rule=file_rule)
    runs: dict[str, str] = {}
    skipped = sum(span.operation not in {AGENT, TOOL, CHAT} for span in ordered)
    depth = {span.span_id: _depth(span, known) for span in ordered}
    moments = [(span.start, 1, depth[span.span_id], span) for span in ordered]
    moments += [
        (span.end, 0, -depth[span.span_id], span) for span in ordered if span.end > span.start
    ]
    moments += [
        (span.end, 2, -depth[span.span_id], span) for span in ordered if span.end <= span.start
    ]
    ended: set[str] = set()
    for _, order, _, span in sorted(moments, key=lambda item: item[:3]):
        if span.operation == AGENT and order == 1:
            _start(intake, known, runs, span)
            continue
        if order == 1:
            continue
        owner = _owner(span, known)
        if span.operation == AGENT:
            _finish(intake, runs[span.span_id], span)
            ended.add(span.span_id)
        elif owner is None or owner.span_id not in runs or owner.span_id in ended:
            skipped += span.operation in {TOOL, CHAT}
        elif span.operation == TOOL:
            _tool(intake, runs[owner.span_id], span)
        elif span.operation == CHAT:
            _chat(intake, runs[owner.span_id], span)
    return ImportedTrace(intake.coverage, runs, skipped)


def _coverage(spans: list[Span]) -> Coverage:
    tools = [span for span in spans if span.operation == TOOL]
    agents = [span for span in spans if span.operation == AGENT]
    chats = [span for span in spans if span.operation == CHAT]
    if not agents:
        raise ValueError(
            f"None of the {len(spans)} span(s) has gen_ai.operation.name = invoke_agent, so no "
            "agent run can be rebuilt."
        )
    sees = [Sight.AGENTS]
    gaps = [
        "Rebuilt from a saved trace: the records are as old as the import and cannot show what "
        "the trace left out."
    ]
    bare = sum("gen_ai.tool.call.result" not in span.attributes for span in tools)
    if bare:
        gaps.append(f"{bare} of {len(tools)} tool span(s) carry no result.")
    else:
        sees.append(Sight.TOOL_RESULTS)
    silent = sum("gen_ai.output.messages" not in span.attributes for span in agents)
    if silent:
        gaps.append(f"{silent} of {len(agents)} agent span(s) carry no answer.")
    untold = sum("gen_ai.input.messages" not in span.attributes for span in agents)
    if untold:
        gaps.append(f"{untold} of {len(agents)} agent span(s) do not say what the agent was given.")
    if not silent and not untold:
        sees.append(Sight.HANDOFFS)
    if chats and all("gen_ai.output.messages" in span.attributes for span in chats):
        sees.append(Sight.MODEL_CALLS)
    traceable = {Sight.TOOL_RESULTS, Sight.HANDOFFS} <= set(sees)
    level = SupportLevel.TRACEABLE if traceable else SupportLevel.RECORDED
    return Coverage(framework="opentelemetry", level=level, sees=sees, gaps=gaps)


def _start(intake: RunIntake, known: dict[str, Span], runs: dict[str, str], span: Span) -> None:
    task = _messages(span.json_value("gen_ai.input.messages"))
    sender = None
    parent = known.get(span.parent_id or "")
    if parent is not None and parent.operation == TOOL:
        owner = _owner(parent, known)
        if owner is not None and owner.span_id in runs:
            sender = SentBy(runs[owner.span_id], *_call(parent))
    name = str(span.attributes.get("gen_ai.agent.name") or span.name)
    runs[span.span_id] = intake.started(
        name, task=task, sent_by=sender, given=intake.answers_in(task)
    )


def _finish(intake: RunIntake, run_id: str, span: Span) -> None:
    said = span.json_value("gen_ai.output.messages")
    if span.failed is not None:
        intake.finished(run_id, status="failed", error=span.failed)
    else:
        intake.finished(run_id, None if said is None else _messages(said))


def _tool(intake: RunIntake, run_id: str, span: Span) -> None:
    call_id, name = _call(span)
    intake.result(
        run_id,
        call_id,
        name,
        span.json_value("gen_ai.tool.call.arguments"),
        output=span.attributes.get("gen_ai.tool.call.result"),
        error=span.failed,
    )


def _chat(intake: RunIntake, run_id: str, span: Span) -> None:
    calls = []
    texts = []
    said = span.json_value("gen_ai.output.messages")
    for part in _parts(said):
        if part.get("type") == "tool_call":
            calls.append((str(part.get("id")), str(part.get("name")), part.get("arguments")))
        elif part.get("type") == "text":
            texts.append(str(part.get("content", "")))
    intake.turn(run_id, calls=calls, text="\n".join(texts) if texts else None)


def _call(span: Span) -> tuple[str, str]:
    call_id = str(span.attributes.get("gen_ai.tool.call.id") or span.span_id)
    return call_id, str(span.attributes.get("gen_ai.tool.name") or span.name)


def _parts(messages: Any) -> list[Mapping[str, Any]]:
    found: list[Mapping[str, Any]] = []
    for message in messages if isinstance(messages, list) else []:
        parts = message.get("parts") if isinstance(message, Mapping) else None
        found.extend(part for part in parts or [] if isinstance(part, Mapping))
    return found


def _messages(messages: Any) -> str:
    if messages is None:
        return ""
    texts = [
        as_text(part.get("content", part.get("result", "")))
        for part in _parts(messages)
        if part.get("type") in {"text", "tool_call_response"}
    ]
    return "\n".join(texts) if texts else as_text(messages)


def _owner(span: Span, known: dict[str, Span]) -> Span | None:
    current = known.get(span.parent_id or "")
    while current is not None and current.operation != AGENT:
        current = known.get(current.parent_id or "")
    return current


def _depth(span: Span, known: dict[str, Span]) -> int:
    depth = 0
    current = known.get(span.parent_id or "")
    while current is not None:
        depth += 1
        if depth > len(known):
            raise ValueError(f'Span "{span.span_id}" is its own ancestor.')
        current = known.get(current.parent_id or "")
    return depth


def _span(item: Mapping[str, Any]) -> Span:
    status = item.get("status") or {}
    attributes = {
        entry["key"]: _value(entry.get("value")) for entry in item.get("attributes") or []
    }
    failed = None
    if status.get("code") in _ERROR:
        failed = str(status.get("message") or attributes.get("error.type") or "failed")
    return Span(
        span_id=str(item["spanId"]),
        parent_id=item.get("parentSpanId") or None,
        name=str(item.get("name", "span")),
        start=int(item["startTimeUnixNano"]),
        end=int(item["endTimeUnixNano"]),
        attributes=attributes,
        failed=failed,
    )


def _value(value: Any) -> Any:
    if not isinstance(value, Mapping):
        return None
    for kind, content in value.items():
        if kind == "intValue":
            return int(content)
        if kind == "arrayValue":
            return [_value(item) for item in content.get("values") or []]
        if kind == "kvlistValue":
            return {item["key"]: _value(item.get("value")) for item in content.get("values") or []}
        return content
    return None
