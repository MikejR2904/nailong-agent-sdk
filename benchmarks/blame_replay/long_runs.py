"""Failures a real model makes by itself: who finds the turn that spoilt the run?

    python -m benchmarks.blame_replay.long_runs collect FOLDER LIMIT SEED COUNT [PART PARTS]
    python -m benchmarks.blame_replay.long_runs compare FOLDER LIMIT SEED COUNT [PART PARTS]
    python -m benchmarks.blame_replay.long_runs score FOLDER OUT [FOLDER ...]

``collect`` lets the model work through the tasks and keeps every run. ``compare`` asks each method
about the first runs that failed, at most MOST_FAILURES. LIMIT is in dollars and holds for each
ledger in FOLDER by itself; there is one per reading method and one for both methods that run the
model again. A LIMIT of 0 uses a stand-in and sends nothing. PART of PARTS takes a share of the
tasks, so that several can run side by side.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import random
import re
import sys
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from benchmarks.blame_replay.long_tasks import LongTask, tasks_of
from benchmarks.blame_replay.real_model import (
    EFFORT,
    MODEL,
    TRIES,
    TURN,
    Ask,
    finding_in,
    findings_of,
    json_in,
    shown_to,
    workspace_of,
)
from benchmarks.blame_replay.tasks import Finding, write
from benchmarks.trace_elephant.ask import Asker
from nailong_agent_sdk.agent.model import ModelContext
from nailong_agent_sdk.agent.model_replay import CutPointModel, load_recorded_run, measure_fidelity
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.developer_tools import locate_failure
from nailong_agent_sdk.foundations.contracts import (
    AgentDefinition,
    AgentTurn,
    ModelBinding,
    ScopedAgentTask,
    TaskScope,
    TerminationPolicy,
    VersionedInstructions,
)
from nailong_agent_sdk.tools.core import core_tool_definitions

FIDELITY_REPEATS, FIDELITY_NEEDED, MOST_REPLAYS = 2, 0.5, 30
VOTES, POOL, REDRAWS, MOST_FAILURES = 3, 4, 5, 14
STEP = """{goal}
You work on it step by step. Do only the step below.

FINDINGS OF THE EARLIER STEPS
{before}

STEP {number}
{step}

Use the findings above as they are. Answer with one JSON object and nothing else, with the keys \
{keys}. Numbers are whole numbers without units."""
FAILED = """An agent worked on this task step by step. The final plan is wrong: it should have \
been {right}.

TASK
{goal}

THE RUN
{run}

"""
WHOLE = """Find the turn that made the plan wrong: the earliest turn whose own mistake led to it. \
A turn that worked rightly from a wrong earlier finding made no mistake. Some mistakes do no harm.

Answer with one JSON object and nothing else: {"turn": number, "why": one sentence}"""
ONE_TURN = """This is the run up to turn {turn}. Did turn {turn} itself make a mistake that leads \
to a wrong plan? A turn that worked rightly from a wrong earlier finding made no mistake.

Answer with one JSON object and nothing else: {{"mistake": true or false}}"""
HALF = """The turn whose own mistake made the plan wrong is one of turns {first} to {last}. Is it \
in the first half, turns {first} to {middle}, or in the second half, turns {next} to {last}?

Answer with one JSON object and nothing else: {{"half": "first" or "second"}}"""


def turn_for(number: int, finding: Finding) -> AgentTurn:
    text, last = write(finding), "left" in finding
    arguments = {"path": "plan.txt", "content": text} if last else {"text": text}
    name = "write_draft" if last else "brief"
    call = {"id": f"c{number}", "name": name, "arguments": arguments}
    return TURN.validate_python({"type": "tool-call", "call": call})


def question_for(job: LongTask, number: int, before: list[str]) -> str:
    listed = "\n".join(f"step {at}: {text}" for at, text in enumerate(before, 1))
    return STEP.format(
        goal=job.goal,
        before=listed or "none",
        number=number,
        step=job.step(number),
        keys=", ".join(job.needs(number)),
    )


class Worker:
    def __init__(self, job: LongTask, ask: Ask) -> None:
        self.job, self.ask = job, ask

    async def next_turn(self, context: ModelContext) -> AgentTurn:
        number = context.iteration
        if number > self.job.steps:
            return TURN.validate_python({"type": "final", "output": {"status": "complete"}})
        before = shown_to(context)
        if len(before) != number - 1:
            raise ValueError(f"Step {number} was shown {len(before)} earlier findings.")
        question = question_for(self.job, number, before)
        for _ in range(TRIES):
            answer = await asyncio.to_thread(self.ask, question)
            finding = finding_in(json_in(answer), self.job.needs(number))
            if finding is not None:
                return turn_for(number, finding)
        raise ValueError(f"{self.job.name}: no usable finding for step {number}.")


async def work(job: LongTask, model: Any, root: Path) -> Path:
    tools = [tool for tool in core_tool_definitions() if tool.name in {"brief", "write_draft"}]
    definition = AgentDefinition(
        identity="sizing-agent",
        instructions=VersionedInstructions(version="v1", text=job.goal),
        input_schema={"type": "object"},
        tools=tools,
        model_binding=ModelBinding(provider="openrouter", model=MODEL),
        output_schema={"type": "object", "required": ["status"]},
        termination_policy=TerminationPolicy(max_iterations=job.steps + 2, status_field="status"),
    )
    task = ScopedAgentTask(
        id="t1",
        input={},
        scope=TaskScope(label=job.name, boundaries={}),
        locked_interface={},
        instructions=job.goal,
        acceptance_criteria=["The plan is right."],
    )
    allowed = ["draft.write", "utility.brief"]
    options = TaskRunOptions.model_validate(
        {
            "permissions": {"capabilities": allowed, "approved_capabilities": ["draft.write"]},
            "declared_output_paths": ["plan.txt"],
            "record_model_turns": True,
        }
    )
    services = AgentRuntimeServices.open(root / "service")
    wrap = model.wrap_executor if isinstance(model, CutPointModel) else None
    try:
        await AgentTaskRunner(services).run(
            definition, task, options, model=model, tool_executor_wrapper=wrap
        )
    finally:
        services.telemetry.close()
    return workspace_of(root)


async def by_replay(job: LongTask, root: Path, ask: Ask) -> dict[str, Any]:
    """Our method, and what asking each turn again tells by itself."""

    recorded = load_recorded_run(root / "service", "t1")
    fidelity = await measure_fidelity(
        "t1", recorded, Worker(job, ask), repeats=FIDELITY_REPEATS, threshold=FIDELITY_NEEDED
    )
    right = write(job.carried_on({}, 0)).encode()
    found = await locate_failure(
        root / "service",
        "t1",
        runner=lambda model, place: work(job, model, place),
        live_model=lambda: Worker(job, ask),
        gate=lambda state: state.get("plan.txt") == right,
        fidelity=fidelity,
        most_replays=MOST_REPLAYS,
        source_workspace=workspace_of(root),
        workspace_of=workspace_of,
        scratch=root,
    )
    other = {item.turn: item.repeats - item.matches for item in fidelity.per_turn}
    most = max(other.values())
    return {
        "replay": found.likeliest,
        "replay, sure": found.began_at,
        "asking each turn again": min(turn for turn in other if other[turn] == most)
        if most
        else None,
        "fidelity": fidelity.rate,
        "fidelity passed": fidelity.passed,
        "replays": found.replays,
        "passed after": found.passed_after,
        "summary": found.summary,
    }


def told(job: LongTask, found: dict[int, Finding], last: int | None = None) -> str:
    run = "\n\n".join(
        f"TURN {number}\n{job.step(number)}\nFINDING: {json.dumps(found[number])}"
        for number in range(1, (last or job.steps) + 1)
    )
    return FAILED.format(goal=job.goal, run=run, right=json.dumps(job.carried_on({}, 0)))


def turn_in(job: LongTask, answer: str) -> int | None:
    said = json_in(answer)
    turn = str(said.get("turn")) if isinstance(said, dict) else ""
    return int(turn) if re.fullmatch(r"\d+", turn) and 1 <= int(turn) <= job.steps else None


def reading_once(job: LongTask, found: dict[int, Finding], ask: Ask) -> int | None:
    answers = (turn_in(job, ask(told(job, found) + WHOLE)) for _ in range(TRIES))
    return next((turn for turn in answers if turn is not None), None)


def reading_often(job: LongTask, found: dict[int, Finding], ask: Ask) -> int | None:
    named = [turn_in(job, ask(told(job, found) + WHOLE)) for _ in range(VOTES)]
    votes = [turn for turn in named if turn is not None]
    return max(sorted(set(votes)), key=votes.count) if votes else None


def turn_by_turn(job: LongTask, found: dict[int, Finding], ask: Ask) -> int | None:
    for turn in found:
        said = json_in(ask(told(job, found, turn) + ONE_TURN.format(turn=turn)))
        if isinstance(said, dict) and said.get("mistake") is True:
            return turn
    return None


def by_halves(job: LongTask, found: dict[int, Finding], ask: Ask) -> int | None:
    first, last = 1, job.steps
    while first < last:
        middle = (first + last) // 2
        question = HALF.format(first=first, last=last, middle=middle, next=middle + 1)
        said = json_in(ask(told(job, found) + question))
        if isinstance(said, dict) and said.get("half") == "second":
            first = middle + 1
        else:
            last = middle
    return first


def redrawing(job: LongTask, found: dict[int, Finding], ask: Ask) -> dict[str, Any]:
    """Causal Agent Replay: redraw each turn and all after it, and name the last turn where that
    clearly helps. Answers are taken from a few kept draws of each question, which is cheaper than
    the method would be; ``steps`` counts what it would have asked."""

    right, draw = job.carried_on({}, 0), random.Random(job.name)
    kept: dict[str, list[Finding]] = {}

    def answer(number: int, before: dict[int, Finding]) -> Finding | None:
        question = question_for(job, number, [write(item) for item in before.values()])
        if question not in kept:
            with ThreadPoolExecutor(POOL) as pool:
                answers = list(pool.map(ask, [question] * POOL))
            drawn = (finding_in(json_in(text), job.needs(number)) for text in answers)
            kept[question] = [finding for finding in drawn if finding is not None]
        return draw.choice(kept[question]) if kept[question] else None

    passed, steps = {}, 0
    for turn in range(1, job.steps + 1):
        passed[turn] = 0
        for _ in range(REDRAWS):
            state = {number: finding for number, finding in found.items() if number < turn}
            for number in range(turn, job.steps + 1):
                steps += 1
                finding = answer(number, state)
                if finding is None:
                    break
                state[number] = finding
            passed[turn] += state.get(job.steps) == right
    clear = [turn for turn, good in passed.items() if (1 - good / REDRAWS) ** REDRAWS < 0.025]
    return {
        "redrawing every turn": max(clear) if clear else None,
        "redrawn passed": passed,
        "redrawn steps": steps,
    }


def faultless(job: LongTask, chance: float = 0.0) -> Ask:
    """A stand-in for the model that gets a step wrong with ``chance``."""

    draw = random.Random(f"{job.name} {chance}")

    def ask(question: str) -> str:
        if "\nTHE RUN\n" in question:
            return json.dumps({"turn": 1, "mistake": False, "half": "first"})
        number = int(re.findall(r"^STEP (\d+)$", question, re.MULTILINE)[0])
        before: dict[int, Finding] = {}
        for at, text in re.findall(r"^step (\d+): (.*)$", question, re.MULTILINE):
            pairs = dict(part.split("=") for part in text.split(", "))
            before[int(at)] = finding_in(pairs, job.needs(int(at))) or {}
        finding = job.right(number, before)
        if draw.random() < chance:
            finding = {k: v + 7 if isinstance(v, int) else v for k, v in finding.items()}
        return json.dumps(finding)

    return ask


class Purse:
    """One paid model for each method, each with its own ledger."""

    def __init__(self, folder: Path, limit: float, part: int) -> None:
        self.folder, self.limit, self.part = folder, limit, part
        self.askers: dict[str, Asker] = {}

    def ask(self, method: str, job: LongTask, effort: str = EFFORT) -> Ask:
        if self.limit == 0:
            return faultless(job, 0.06 if method in {"run", "again"} else 0.0)
        name = f"{method.replace(' ', '-')}-{self.part}.jsonl"
        if method not in self.askers:
            tokens, worst = (2_500, 0.0015) if effort == EFFORT else (9_000, 0.006)
            self.askers[method] = Asker(
                MODEL, self.folder / name, self.limit, effort, tokens, worst, temperature=0.7
            )
        asker = self.askers[method]
        draws: dict[str, itertools.count[int]] = defaultdict(lambda: itertools.count(1))
        return lambda question: asker.ask(question, next(draws[question]))


def spoilt_run(root: Path, job: LongTask) -> dict[int, Finding] | None:
    """The findings of a run that ended with a wrong plan."""

    if not (workspace_of(root) / "plan.txt").exists():
        return None
    found = findings_of(root)
    return found if len(found) == job.steps and job.origin(found) is not None else None


async def collect(job: LongTask, folder: Path, purse: Purse) -> dict[str, Any]:
    root = folder / "runs" / job.name
    if not root.exists():
        await work(job, Worker(job, purse.ask("run", job)), root)
    found = findings_of(root)
    if len(found) != job.steps:
        return {"task": job.name, "error": f"{len(found)} of {job.steps} steps done"}
    return {"task": job.name, "origin": job.origin(found), "slips": job.slips(found)}


async def search(
    job: LongTask, root: Path, found: dict[int, Finding], purse: Purse
) -> dict[str, Any]:
    """Both methods that run the model again. They share the answers to the same question, which
    saves money; each uses its answers as if it had asked alone."""

    asked = itertools.count()
    ask = purse.ask("again", job)

    def counted(question: str) -> str:
        next(asked)
        return ask(question)

    row = await by_replay(job, root, counted)
    row["replay steps"] = next(asked)
    return row | await asyncio.to_thread(redrawing, job, found, purse.ask("again", job))


async def compare(job: LongTask, folder: Path, purse: Purse) -> dict[str, Any] | None:
    root = folder / "runs" / job.name
    found = spoilt_run(root, job)
    if found is None:
        return None
    readers: dict[str, tuple[Callable[..., int | None], str]] = {
        "reading once": (reading_once, EFFORT),
        "reading three times": (reading_often, EFFORT),
        "turn by turn": (turn_by_turn, EFFORT),
        "by halves": (by_halves, EFFORT),
        "reading with long thought": (reading_once, "high"),
    }
    searched = asyncio.create_task(search(job, root, found, purse))
    named = await asyncio.gather(
        *(
            asyncio.to_thread(method, job, found, purse.ask(name, job, effort))
            for name, (method, effort) in readers.items()
        )
    )
    row = {"task": job.name, "origin": job.origin(found), "slips": job.slips(found)}
    row |= dict(zip(readers, named, strict=True))
    return row | await searched


METHODS = [
    "replay",
    "redrawing every turn",
    "asking each turn again",
    "reading once",
    "reading three times",
    "turn by turn",
    "by halves",
    "reading with long thought",
]


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    told_right = {name: sum(row[name] == row["origin"] for row in rows) for name in METHODS}
    sure = [row for row in rows if row["replay, sure"] is not None]
    return {
        "failed runs": len(rows),
        "right turn": told_right,
        "replay was sure": len(sure),
        "replay was sure and right": sum(row["replay, sure"] == row["origin"] for row in sure),
    }


def main() -> None:
    what, folder = sys.argv[1], Path(sys.argv[2])
    if what == "score":
        files = [file for name in sys.argv[4:] for file in Path(name).glob("compare-*.json")]
        rows = [row for file in files for row in json.loads(file.read_text(encoding="utf-8"))]
        errors = [row for row in rows if "error" in row]
        rows = sorted((row for row in rows if "error" not in row), key=lambda row: row["task"])
        report = {"summary": score(rows), "errors": errors, "runs": rows}
        text = json.dumps(report, indent=1) + "\n"
        Path(sys.argv[3]).write_text(text, encoding="utf-8", newline="\n")
        print(json.dumps(report["summary"], indent=1), errors)
        return
    limit, seed, count = float(sys.argv[3]), sys.argv[4], int(sys.argv[5])
    part, parts = (int(sys.argv[6]), int(sys.argv[7])) if len(sys.argv) > 6 else (0, 1)
    folder.mkdir(parents=True, exist_ok=True)
    purse = Purse(folder, limit, part)
    step = collect if what == "collect" else compare

    async def every() -> list[dict[str, Any]]:
        jobs = tasks_of(seed, count)
        if what == "compare":
            jobs = [job for job in jobs if spoilt_run(folder / "runs" / job.name, job)]
            jobs = jobs[:MOST_FAILURES]
        jobs = jobs[part::parts]
        done = await asyncio.gather(
            *(step(job, folder, purse) for job in jobs), return_exceptions=True
        )
        rows = []
        for job, row in zip(jobs, done, strict=True):
            if isinstance(row, BaseException):
                row = {"task": job.name, "error": f"{type(row).__name__}: {row}"}
            if row is not None:
                rows.append(row)
        return rows

    rows = asyncio.run(every())
    text = json.dumps(rows, indent=1) + "\n"
    (folder / f"{what}-{part}.json").write_text(text, encoding="utf-8", newline="\n")
    for row in rows:
        print(json.dumps(row)[:700])
    print({name: round(asker.spent, 4) for name, asker in purse.askers.items()})


if __name__ == "__main__":
    main()
