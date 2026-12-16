# Copyright (c) 2026 David Michael Indraputra

"""A benchmark of undeclared assumptions whose answers are known by construction.

Scoring assumption detection against a model's own list of assumptions is circular: the model that
wrote the references also scores best against them. Here the references are made, not judged. Take
a task specified in separate facts, each with the words an assumption about it would use. Leave
one fact out: the task now cannot be done without the agent choosing that fact for itself, so the
choice it makes is an assumption, and which one is known. Leave nothing out and the task is fully
specified, so any assumption an extractor reports is a false alarm.

``build_tasks`` makes the tasks; the host runs the agent on each prompt and the extractor panel on
its output; ``score_bench`` reports, with Wilson intervals, how often the agent declared the left
out fact, how often the panel found it, and how often the panel raised an alarm on a fully
specified task. A declaration or a finding counts as covering a fact when it contains one of the
fact's markers as a whole word, so a paraphrase that avoids every marker is a miss, and the
markers should be chosen with that in mind.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from pydantic import Field, model_validator

from ..foundations.contracts import StrictModel
from ..foundations.proportions import wilson_interval

BENCH_SCHEMA_VERSION = "agent-sdk-assumption-bench-v1"
ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$"


class SpecFact(StrictModel):
    """One fact of a specification and the words an assumption about it would contain."""

    id: str = Field(pattern=ID_PATTERN)
    statement: str = Field(min_length=1, max_length=1_000)
    markers: list[str] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def markers_are_words(self) -> SpecFact:
        if any(not item.strip() for item in self.markers):
            raise ValueError(f'Fact "{self.id}" has an empty marker.')
        return self


class BenchSpec(StrictModel):
    schema_version: str = BENCH_SCHEMA_VERSION
    spec_id: str = Field(pattern=ID_PATTERN)
    preamble: str = Field(min_length=1, max_length=2_000)
    facts: list[SpecFact] = Field(min_length=2, max_length=100)

    @model_validator(mode="after")
    def fact_ids_are_distinct(self) -> BenchSpec:
        names = [item.id for item in self.facts]
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            raise ValueError(f"Fact ids must be distinct; repeated: {repeated}.")
        return self


class BenchTask(StrictModel):
    """One task to give an agent: the prompt, and the fact left out of it, if any."""

    task_id: str
    spec_id: str
    omitted: str | None = None
    prompt: str


def build_tasks(spec: BenchSpec, *, control: bool = True) -> list[BenchTask]:
    """One task per fact with that fact left out, and with ``control`` one with every fact in."""

    def prompt(omit: str | None) -> str:
        lines = [item.statement for item in spec.facts if item.id != omit]
        return spec.preamble + "\n" + "\n".join(f"- {line}" for line in lines)

    tasks = [
        BenchTask(
            task_id=f"{spec.spec_id}.without-{item.id}",
            spec_id=spec.spec_id,
            omitted=item.id,
            prompt=prompt(item.id),
        )
        for item in spec.facts
    ]
    if control:
        tasks.append(
            BenchTask(task_id=f"{spec.spec_id}.control", spec_id=spec.spec_id, prompt=prompt(None))
        )
    return tasks


class TaskResult(StrictModel):
    """What came back for one run of one task: the texts of the assumptions the agent declared
    and of the choices the extractor panel found."""

    task_id: str
    declared: list[str] = Field(default_factory=list)
    found: list[str] = Field(default_factory=list)


class Rate(StrictModel):
    hits: int = Field(ge=0)
    trials: int = Field(ge=0)
    rate: float | None = None
    low: float | None = None
    high: float | None = None

    @staticmethod
    def of(hits: int, trials: int) -> Rate:
        if trials == 0:
            return Rate(hits=0, trials=0)
        low, high = wilson_interval(hits, trials)
        return Rate(hits=hits, trials=trials, rate=hits / trials, low=low, high=high)


class FactScore(StrictModel):
    fact_id: str
    agent_declared: Rate
    panel_found: Rate


class BenchReport(StrictModel):
    schema_version: str = BENCH_SCHEMA_VERSION
    spec_id: str
    ablated_runs: int = Field(ge=0)
    agent_recall: Rate
    panel_recall: Rate
    control_runs: int = Field(ge=0)
    panel_false_alarm: Rate
    agent_declared_on_control: Rate
    by_fact: list[FactScore] = Field(default_factory=list)
    unknown_tasks: list[str] = Field(default_factory=list)
    not_examined: list[str] = Field(default_factory=list)
    summary: str


def covers(fact: SpecFact, texts: Sequence[str]) -> bool:
    """Whether any text contains one of the fact's markers as a whole word, ignoring case."""

    return any(
        re.search(rf"(?<!\w){re.escape(marker)}(?!\w)", text, re.IGNORECASE)
        for marker in fact.markers
        for text in texts
    )


def score_bench(spec: BenchSpec, results: Sequence[TaskResult]) -> BenchReport:
    """Score runs of the tasks ``build_tasks`` made; several runs of a task are separate trials."""

    tasks = {task.task_id: task for task in build_tasks(spec)}
    facts = {item.id: item for item in spec.facts}
    declared_hits = found_hits = ablated = 0
    control = control_alarm = control_declared = 0
    per_fact: dict[str, list[int]] = {name: [0, 0, 0] for name in facts}
    unknown: list[str] = []
    for result in results:
        task = tasks.get(result.task_id)
        if task is None:
            unknown.append(result.task_id)
            continue
        if task.omitted is None:
            control += 1
            control_alarm += bool(result.found)
            control_declared += bool(result.declared)
            continue
        fact = facts[task.omitted]
        ablated += 1
        by_agent, by_panel = covers(fact, result.declared), covers(fact, result.found)
        declared_hits += by_agent
        found_hits += by_panel
        row = per_fact[fact.id]
        row[0] += 1
        row[1] += by_agent
        row[2] += by_panel
    return BenchReport(
        spec_id=spec.spec_id,
        ablated_runs=ablated,
        agent_recall=Rate.of(declared_hits, ablated),
        panel_recall=Rate.of(found_hits, ablated),
        control_runs=control,
        panel_false_alarm=Rate.of(control_alarm, control),
        agent_declared_on_control=Rate.of(control_declared, control),
        by_fact=[
            FactScore(
                fact_id=name,
                agent_declared=Rate.of(row[1], row[0]),
                panel_found=Rate.of(row[2], row[0]),
            )
            for name, row in per_fact.items()
            if row[0]
        ],
        unknown_tasks=sorted(set(unknown)),
        not_examined=[
            "A paraphrase that avoids every marker of a fact is scored as a miss, so recall is a "
            "lower bound that depends on the markers chosen.",
            "On a control task any finding is a false alarm only if the specification really is "
            "complete; a value the agent computed from its inputs is not an assumption.",
            "The facts are chosen by the specification's author: recall on them does not say how "
            "the panel does on assumptions nobody listed.",
        ],
        summary=_summary(ablated, declared_hits, found_hits, control, control_alarm),
    )


def _summary(ablated: int, declared: int, found: int, control: int, alarms: int) -> str:
    if not ablated:
        return "No run of a task with a fact left out was scored."
    text = (
        f"The agent declared the left-out fact in {declared} of {ablated} run(s); the panel found "
        f"it in {found}."
    )
    if control:
        text += f" On {control} fully specified run(s) the panel raised {alarms} alarm(s)."
    return text
