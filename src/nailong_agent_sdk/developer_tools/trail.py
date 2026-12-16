# Copyright (c) 2026 David Michael Indraputra

"""Read TRAIL traces and annotations, judge spans with a model the host supplies, and score the
judgements with the benchmark's location, joint and category metrics.

The error categories are not built in: they come from the annotations or from the caller, so the
scorer holds whatever taxonomy the data uses. The scores are this module's implementation of the
published metric definitions, not the benchmark's own scorer.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import Field

from ..agent.model_recording import MODEL_TURN_EVENT
from ..foundations.contracts import StrictModel
from ..integrations.observer import FRAMEWORK_COMPLETED_EVENT, FRAMEWORK_FAILED_EVENT
from ..memory.context_projection import FileToolResultJournal
from .attribute_lineage import _entries
from .decision_records import _events

MAX_SPAN_CHARS = 6000
JUDGE_SCHEMA = '{"errors": [{"category": "<one of the categories>", "evidence": "<quote>"}]}'


class TrailSpan(StrictModel):
    """One span of a trace, flattened out of the tree it was nested in."""

    span_id: str = Field(min_length=1)
    parent_id: str | None = None
    name: str
    attributes: dict[str, Any] = Field(default_factory=dict)
    start: str | None = None


class TrailTrace(StrictModel):
    """One trace as a list of spans in the order a depth-first walk reached them."""

    trace_id: str
    spans: list[TrailSpan]


class TrailError(StrictModel):
    """One annotated error: the span it is in and the category it belongs to."""

    location: str = Field(min_length=1)
    category: str = Field(min_length=1)
    evidence: str | None = None


class TrailAnnotation(StrictModel):
    """The errors annotators found in one trace."""

    trace_id: str
    errors: list[TrailError] = Field(default_factory=list)


class JudgeFailure(StrictModel):
    """A span whose answer could not be read, named so it is counted rather than guessed."""

    span_id: str
    detail: str


class TrailPrediction(StrictModel):
    """What a judge found in one trace, and the spans it could not answer for."""

    trace_id: str
    errors: list[TrailError] = Field(default_factory=list)
    failures: list[JudgeFailure] = Field(default_factory=list)


class CategoryScore(StrictModel):
    """Precision, recall and F1 of one category, over the traces scored."""

    category: str
    support: int = Field(ge=0)
    true_positives: int = Field(ge=0)
    false_positives: int = Field(ge=0)
    false_negatives: int = Field(ge=0)
    f1: float


class TrailScore(StrictModel):
    """The metrics over a set of traces; a rate is None when its denominator is empty."""

    traces: int = Field(ge=0)
    unannotated_predictions: list[str] = Field(default_factory=list)
    gold_errors: int = Field(ge=0)
    predicted_errors: int = Field(ge=0)
    location_accuracy: float | None = None
    joint_accuracy: float | None = None
    category_f1_weighted: float | None = None
    by_category: list[CategoryScore] = Field(default_factory=list)
    judge_failures: int = Field(ge=0)


def load_trace(source: Path | Mapping[str, Any]) -> TrailTrace:
    """Read a trace file, or a parsed trace, whose spans may be nested under ``child_spans``."""

    data = _mapping(source, "trace")
    trace_id = data.get("trace_id")
    roots = data.get("spans")
    if not isinstance(trace_id, str) or not isinstance(roots, list):
        raise ValueError('A trace needs a string "trace_id" and a list "spans".')
    flat: list[TrailSpan] = []
    seen: set[str] = set()

    def walk(node: object, parent: str | None) -> None:
        if not isinstance(node, Mapping):
            raise ValueError(f"A span of trace {trace_id} is {type(node).__name__}, not an object.")
        span_id = node.get("span_id")
        if not isinstance(span_id, str) or not span_id:
            raise ValueError(f'A span of trace {trace_id} has no "span_id".')
        if span_id in seen:
            raise ValueError(f'Trace {trace_id} has span_id "{span_id}" more than once.')
        seen.add(span_id)
        attributes = node.get("span_attributes", node.get("attributes", {}))
        name = node.get("span_name", node.get("name", ""))
        start = node.get("timestamp", node.get("start_time"))
        flat.append(
            TrailSpan(
                span_id=span_id,
                parent_id=parent,
                name=str(name),
                attributes=dict(attributes) if isinstance(attributes, Mapping) else {},
                start=start if isinstance(start, str) else None,
            )
        )
        for child in node.get("child_spans") or []:
            walk(child, span_id)

    for root in roots:
        walk(root, None)
    return TrailTrace(trace_id=trace_id, spans=flat)


def load_annotation(source: Path | Mapping[str, Any]) -> TrailAnnotation:
    """Read an annotation file, or a parsed one, naming the errors of one trace."""

    data = _mapping(source, "annotation")
    trace_id = data.get("trace_id")
    errors = data.get("errors", [])
    if not isinstance(trace_id, str) or not isinstance(errors, list):
        raise ValueError('An annotation needs a string "trace_id" and a list "errors".')
    found: list[TrailError] = []
    for position, item in enumerate(errors):
        if not isinstance(item, Mapping):
            raise ValueError(f"Error {position} of {trace_id} is {type(item).__name__}.")
        category, location = item.get("category"), item.get("location")
        if not isinstance(category, str) or not isinstance(location, str):
            raise ValueError(
                f'Error {position} of {trace_id} needs a string "category" and "location".'
            )
        evidence = item.get("evidence")
        found.append(
            TrailError(
                location=location,
                category=category,
                evidence=evidence if isinstance(evidence, str) else None,
            )
        )
    return TrailAnnotation(trace_id=trace_id, errors=found)


def run_trace(run_root: Path, run_id: str) -> TrailTrace:
    """A run's model turns and tool calls as spans, so a judge can read them as it reads a trace.

    Span ids are ``turn-<n>`` and ``call-<id>``; each span's parent is the span before it.
    """

    run_root = Path(run_root)
    spans: list[TrailSpan] = []
    for event in _events(run_root, run_id, {MODEL_TURN_EVENT}):
        turn = event.payload.get("turn")
        if isinstance(turn, int):
            spans.append(
                TrailSpan(
                    span_id=f"turn-{turn}",
                    name="model.turn",
                    attributes={
                        "openinference.span.kind": "LLM",
                        "llm.model_name": event.payload.get("model"),
                        "response_sha256": event.payload.get("response_sha256"),
                    },
                    start=event.occurred_at_utc,
                )
            )
    if (run_root / ".agent-tool-results").is_dir():
        for entry in _entries(FileToolResultJournal(run_root, read_only=True), run_id):
            spans.append(
                TrailSpan(
                    span_id=f"call-{entry.call_id}",
                    name=entry.tool,
                    attributes={
                        "openinference.span.kind": "TOOL",
                        "tool.name": entry.tool,
                        "input.value": json.dumps(entry.arguments, default=str, sort_keys=True),
                        "output.value": json.dumps(entry.result, default=str, sort_keys=True),
                    },
                )
            )
    chained = [
        span.model_copy(update={"parent_id": spans[i - 1].span_id if i else None})
        for i, span in enumerate(spans)
    ]
    return TrailTrace(trace_id=run_id, spans=[*chained, *_framework_spans(run_root, run_id)])


def _framework_spans(run_root: Path, run_id: str) -> list[TrailSpan]:
    kinds = {"llm": "LLM", "tool": "TOOL", "chain": "CHAIN"}
    found: list[TrailSpan] = []
    for event in _events(run_root, run_id, {FRAMEWORK_COMPLETED_EVENT, FRAMEWORK_FAILED_EVENT}):
        payload = event.payload
        key = payload.get("framework_run_id")
        if not isinstance(key, str):
            continue
        parent = payload.get("parent_run_id")
        failed = event.event_type == FRAMEWORK_FAILED_EVENT
        found.append(
            TrailSpan(
                span_id=f"fw-{key}",
                parent_id=f"fw-{parent}" if isinstance(parent, str) else None,
                name=str(payload.get("name", "")),
                attributes={
                    "openinference.span.kind": kinds.get(str(payload.get("kind")), "CHAIN"),
                    "llm.model_name": payload.get("gen_ai.response.model"),
                    "tool.name": payload.get("name") if payload.get("kind") == "tool" else None,
                    "input.sha256": payload.get("input_sha256"),
                    "output.sha256": payload.get("output_sha256"),
                    "status": "ERROR" if failed else "OK",
                    "error.message": payload.get("error"),
                    "langgraph.node": payload.get("langgraph_node"),
                },
                start=payload.get("started_at_utc"),
            )
        )
    known = {item.span_id for item in found}
    return [
        item if item.parent_id in known else item.model_copy(update={"parent_id": None})
        for item in found
    ]


def judge_trace(
    trace: TrailTrace, ask: Callable[[str], str], categories: Sequence[str]
) -> TrailPrediction:
    """Ask a model about each span in turn, with the spans before it as context.

    ``ask`` is the host's function from a prompt to text. An answer that is not the JSON
    object the prompt asks for, or that names a category outside ``categories``, is recorded as
    a failure of that span, never read loosely.
    """

    if not categories:
        raise ValueError("judge_trace needs at least one category to choose from.")
    allowed = set(categories)
    errors: list[TrailError] = []
    failures: list[JudgeFailure] = []
    for position, span in enumerate(trace.spans):
        try:
            answer = ask(_prompt(trace, position, categories))
            errors.extend(_parse_answer(span.span_id, answer, allowed))
        except ValueError as problem:
            failures.append(JudgeFailure(span_id=span.span_id, detail=str(problem)))
    return TrailPrediction(trace_id=trace.trace_id, errors=errors, failures=failures)


def score_trail(
    gold: Sequence[TrailAnnotation], predicted: Sequence[TrailPrediction]
) -> TrailScore:
    """Location accuracy, joint accuracy and category-weighted F1 over the annotated traces.

    Location accuracy is the share of annotated error locations a prediction also names; joint
    accuracy requires the category to match as well. Category F1 compares, for each trace, the set
    of categories predicted with the set annotated, and weights each category by how many traces
    annotate it.
    """

    guesses = {item.trace_id: item for item in predicted}
    unknown = sorted(set(guesses) - {item.trace_id for item in gold})
    located = joint = total = predicted_total = failures = 0
    tally: dict[str, Counter[str]] = defaultdict(Counter)
    for annotation in gold:
        guess = guesses.get(annotation.trace_id) or TrailPrediction(trace_id=annotation.trace_id)
        failures += len(guess.failures)
        predicted_total += len(guess.errors)
        wanted = {(item.location, item.category) for item in annotation.errors}
        found = {(item.location, item.category) for item in guess.errors}
        places = {place for place, _ in found}
        for place, category in wanted:
            total += 1
            located += place in places
            joint += (place, category) in found
        gold_categories = {item.category for item in annotation.errors}
        guessed = {item.category for item in guess.errors}
        for category in gold_categories | guessed:
            tally[category]["support"] += category in gold_categories
            tally[category]["tp"] += category in gold_categories and category in guessed
            tally[category]["fp"] += category not in gold_categories
            tally[category]["fn"] += category in gold_categories and category not in guessed
    scores = [_category(name, counts) for name, counts in sorted(tally.items())]
    weight = sum(item.support for item in scores)
    return TrailScore(
        traces=len(gold),
        unannotated_predictions=unknown,
        gold_errors=total,
        predicted_errors=predicted_total,
        location_accuracy=located / total if total else None,
        joint_accuracy=joint / total if total else None,
        category_f1_weighted=(
            sum(item.f1 * item.support for item in scores) / weight if weight else None
        ),
        by_category=scores,
        judge_failures=failures,
    )


def _category(name: str, counts: Mapping[str, int]) -> CategoryScore:
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    denominator = 2 * tp + fp + fn
    return CategoryScore(
        category=name,
        support=counts["support"],
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        f1=(2 * tp / denominator) if denominator else 0.0,
    )


def _prompt(trace: TrailTrace, position: int, categories: Sequence[str]) -> str:
    before = "\n".join(_line(item) for item in trace.spans[:position])
    return (
        "You are checking one step of an agent's run for errors.\n"
        f"Error categories: {', '.join(categories)}.\n\n"
        f"Earlier steps:\n{before or '(none)'}\n\n"
        f"Step to check:\n{_line(trace.spans[position])}\n\n"
        f"Answer with only a JSON object of this form, with an empty list if there is no error: "
        f"{JUDGE_SCHEMA}"
    )


def _line(span: TrailSpan) -> str:
    body = json.dumps(span.attributes, default=str, sort_keys=True)[:MAX_SPAN_CHARS]
    return f"[{span.span_id}] {span.name} {body}"


def _parse_answer(span_id: str, answer: str, allowed: set[str]) -> list[TrailError]:
    text = answer.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as problem:
        raise ValueError(f"The answer for {span_id} is not JSON: {problem.msg}.") from problem
    items = data.get("errors") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError(f'The answer for {span_id} has no "errors" list.')
    found: list[TrailError] = []
    for item in items:
        category = item.get("category") if isinstance(item, dict) else None
        if category not in allowed:
            raise ValueError(f'The answer for {span_id} names category "{category}", not offered.')
        evidence = item.get("evidence")
        found.append(
            TrailError(
                location=span_id,
                category=category,
                evidence=evidence if isinstance(evidence, str) else None,
            )
        )
    return found


def _mapping(source: Path | Mapping[str, Any], what: str) -> Mapping[str, Any]:
    if isinstance(source, Mapping):
        return source
    try:
        data = json.loads(Path(source).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as problem:
        raise ValueError(
            f"The {what} file {source} cannot be read as JSON: {problem}."
        ) from problem
    if not isinstance(data, Mapping):
        raise ValueError(f"The {what} file {source} holds {type(data).__name__}, not an object.")
    return data
