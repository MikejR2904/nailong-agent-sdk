# Copyright (c) 2026 David Michael Indraputra

"""Ask a model the same question again, and see which of its choices were not forced.

A model that is given the same context twice and picks different arguments has shown that the
context did not determine them: where the answers differ there is a choice, and a choice the
request did not settle is an assumption, declared or not. This module takes one recorded turn of a
run, gives its request to a model the host supplies several times, and reports, for each argument
of each call, the values that came back and how often, and how often the first call's tool names
agreed with the recorded turn. An argument with one value in every sample is not a finding: the
model may still have assumed it, but the context fixed it as far as this model can tell.

The spread is a measure of the model, at its sampling settings, on this request. It does not say
which of two values is right, and a few samples estimate it roughly. The mean spread is what an
``EscalationScorer`` can take as its ``variance`` input.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from pydantic import Field

from ..agent.model import AgentModel, ModelTurnResponse
from ..agent.model_recording import context_from_body, response_from_body
from ..agent.model_replay import load_recorded_run
from ..foundations.contracts import AgentTurn, StrictModel

SAMPLING_SCHEMA_VERSION = "agent-sdk-decision-sampling-v1"
MAX_VALUES_LISTED = 5
MAX_SPREADS_LISTED = 50
MAX_SAMPLES = 100


class ArgumentSpread(StrictModel):
    """One argument of one call: the values the samples gave, and how far they agree."""

    path: str
    values: dict[str, int]
    distinct: int = Field(ge=1)
    variability: float = Field(ge=0, le=1)
    recorded: str | None = None
    agrees_with_recorded: float | None = None


class DecisionSamples(StrictModel):
    schema_version: str = SAMPLING_SCHEMA_VERSION
    run_id: str
    turn: int = Field(ge=1)
    samples: int = Field(ge=0)
    failed: int = Field(ge=0)
    errors: list[str] = Field(default_factory=list)
    recorded_action: list[str] = Field(default_factory=list)
    action_agreement: float | None = None
    arguments_seen: int = Field(ge=0)
    spreads: list[ArgumentSpread] = Field(default_factory=list)
    variance: float = Field(ge=0, le=1)
    not_examined: list[str] = Field(default_factory=list)
    summary: str


async def sample_decision(
    run_root: Any, run_id: str, turn: int, model: AgentModel, *, samples: int = 5
) -> DecisionSamples:
    """Give a recorded turn's request to ``model`` ``samples`` times and report where it varies.

    Nothing is executed: only the model is asked. A sample that raises is counted and its error
    named; a sample that answers without a tool call counts as an answer with no arguments.
    """

    if not 1 <= samples <= MAX_SAMPLES:
        raise ValueError(f"samples must be between 1 and {MAX_SAMPLES}, got {samples}.")
    recorded = {item.envelope.turn: item for item in load_recorded_run(run_root, run_id)}
    if turn not in recorded:
        raise ValueError(
            f'Run "{run_id}" has no recorded turn {turn}; it recorded {sorted(recorded)}.'
        )
    chosen = recorded[turn]
    context = context_from_body(chosen.request)
    original = _turn_of(response_from_body(chosen.response))
    original_calls = _calls(original)
    original_leaves = _leaves(original_calls)
    answers: list[list[tuple[str, dict[str, Any]]]] = []
    errors: list[str] = []
    for _ in range(samples):
        try:
            answers.append(_calls(_turn_of(await model.next_turn(context))))
        except Exception as error:
            errors.append(f"{type(error).__name__}: {error}")
    leaves = [_leaves(item) for item in answers]
    paths = sorted({path for item in leaves for path in item} | set(original_leaves))
    spreads: list[ArgumentSpread] = []
    for path in paths:
        counted = Counter(item.get(path, "(absent)") for item in leaves)
        top = counted.most_common(1)[0][1] if counted else 0
        spreads.append(
            ArgumentSpread(
                path=path,
                values=dict(counted.most_common(MAX_VALUES_LISTED)),
                distinct=max(len(counted), 1),
                variability=(1 - top / len(leaves)) if leaves else 0.0,
                recorded=original_leaves.get(path),
                agrees_with_recorded=(
                    sum(item.get(path) == original_leaves.get(path) for item in leaves)
                    / len(leaves)
                    if leaves
                    else None
                ),
            )
        )
    names = [name for name, _ in original_calls]
    agreement = (
        sum([name for name, _ in item] == names for item in answers) / len(answers)
        if answers
        else None
    )
    varied = sorted((item for item in spreads if item.distinct > 1), key=lambda i: -i.variability)
    mean = sum(item.variability for item in spreads) / len(spreads) if spreads else 0.0
    return DecisionSamples(
        run_id=run_id,
        turn=turn,
        samples=len(answers),
        failed=len(errors),
        errors=errors[:3],
        recorded_action=names,
        action_agreement=agreement,
        arguments_seen=len(spreads),
        spreads=varied[:MAX_SPREADS_LISTED],
        variance=mean,
        not_examined=[
            "Whether the values that varied are assumptions: they show the context did not fix "
            "them for this model at these settings, not that the request left them open.",
            "Arguments that never varied may still be assumptions the context fixed by accident.",
            "A few samples give a rough spread; a rare alternative can be missed.",
        ],
        summary=_summary(turn, len(answers), len(errors), varied, len(spreads)),
    )


def _turn_of(response: AgentTurn | ModelTurnResponse) -> AgentTurn:
    return response.turn if isinstance(response, ModelTurnResponse) else response


def _calls(turn: AgentTurn) -> list[tuple[str, dict[str, Any]]]:
    body = turn.model_dump(mode="json")
    if body.get("type") == "tool-call":
        items = [body["call"]]
    elif body.get("type") == "tool-batch":
        items = list(body["calls"])
    else:
        return []
    return [(str(item.get("name")), dict(item.get("arguments") or {})) for item in items]


def _leaves(calls: list[tuple[str, dict[str, Any]]]) -> dict[str, str]:
    found: dict[str, str] = {}
    for index, (name, arguments) in enumerate(calls):
        _walk(arguments, f"{name}#{index}", found)
    return found


def _walk(value: Any, path: str, found: dict[str, str]) -> None:
    if isinstance(value, dict):
        for key in sorted(value):
            _walk(value[key], f"{path}/{key}", found)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _walk(item, f"{path}/{index}", found)
    else:
        found[path] = json.dumps(value, sort_keys=True)


def _summary(turn: int, answered: int, failed: int, varied: list[ArgumentSpread], seen: int) -> str:
    if not answered:
        return f"Turn {turn}: no sample answered ({failed} failed)."
    if not varied:
        return f"Turn {turn}: {answered} sample(s) agreed on all {seen} argument(s)."
    top = varied[0]
    return (
        f"Turn {turn}: {len(varied)} of {seen} argument(s) varied over {answered} sample(s); the "
        f"most is {top.path} with {top.distinct} values."
    )
