"""With a real model at work, does replaying find where a failure began?

    python -m benchmarks.blame_replay.real_model LEDGER OUT LIMIT COUNT PART PARTS [ask]
    python -m benchmarks.blame_replay.real_model join OUT PART_FILE [PART_FILE ...]

A model works through a sizing task of ``tasks.py``. One of its findings is replaced by a mistake
that spoils the plan and one by a slip that does no harm. Four things are then asked of each run:

- ``alone``: the model reads the failed run and names the turn where the failure began.
- ``replayed``: the turns it called wrong are put right as it proposed, and the replays decide.
- ``located``: no blame and no correction, only where going on stops succeeding.
- ``misled``: the replay is given a wrong blame with right corrections: the harmless slip, and the
  turn that only passed the mistake on. It should clear the first and move the second.

PART of PARTS takes its share of the COUNT tasks, so that several can run side by side, each with
its own ledger and limit. Without ``ask`` a perfect stand-in for the model is used and nothing is
sent.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from benchmarks.blame_replay.tasks import (
    ASIDE,
    COUNT,
    KEYS,
    PLAN,
    Finding,
    SizingTask,
    make_tasks,
    read,
    write,
)
from benchmarks.trace_elephant.ask import Asker
from nailong_agent_sdk.agent.model import ModelContext
from nailong_agent_sdk.agent.model_replay import CutPointModel, load_recorded_run, measure_fidelity
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.developer_tools import (
    BlameReport,
    BlameVerdict,
    assess_blame,
    locate_failure,
)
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

MODEL, EFFORT = "minimax/minimax-m3.1-flash", "minimal"
MOST_TOKENS, WORST_CALL, TEMPERATURE, TRIES = 2_500, 0.0015, 0.7, 3
REPEATS, FIDELITY_REPEATS, FIDELITY_NEEDED = 5, 4, 0.7
TURN: TypeAdapter[AgentTurn] = TypeAdapter(AgentTurn)
STEP = """{goal}
You work on it step by step. Do only the step below.

FINDINGS OF THE EARLIER STEPS
{before}

STEP {number}
{step}

Use the findings above as they are. Answer with one JSON object and nothing else, with the keys \
{keys}. Numbers are whole numbers without units."""
DIAGNOSE = """An agent worked on this task step by step, and its final plan was checked and is \
wrong.

TASK
{goal}

THE RUN
{run}

Find the turn where the failure began: the earliest turn whose own mistake made the final plan \
wrong. Some mistakes do no harm. For every turn whose finding is wrong, whether it did harm or \
not, write the finding it should have written, given what it was shown.

Answer with one JSON object and nothing else:
{{"began": number, "why": one sentence, "corrected": {{"turn number": {{the same keys as that \
turn's finding}}}}}}"""

type Ask = Callable[[str], str]


def turn_for(number: int, finding: Finding) -> AgentTurn:
    text = write(finding)
    arguments = {"path": "plan.txt", "content": text} if number == PLAN else {"text": text}
    name = "write_draft" if number == PLAN else "brief"
    call = {"id": f"c{number}", "name": name, "arguments": arguments}
    return TURN.validate_python({"type": "tool-call", "call": call})


def shown_to(context: ModelContext) -> list[str]:
    results = [item.result.preview for item in context.observations if item.result is not None]
    return [str(preview["text"]) for preview in results if preview and "text" in preview]


def json_in(answer: str) -> Any:
    start, end = answer.find("{"), answer.rfind("}")
    try:
        return json.loads(answer[start : end + 1])
    except ValueError:
        return None


def finding_in(value: Any, keys: tuple[str, ...]) -> Finding | None:
    if not isinstance(value, dict) or not set(keys) <= set(value):
        return None
    found: Finding = {}
    for key in keys:
        text = str(value[key]).strip()
        if key == "case":
            found[key] = text.lower()
        elif re.fullmatch(r"\d+(?:\.0+)?", text):
            found[key] = int(float(text))
        else:
            return None
    return found


class Worker:
    """The agent's model. ``planted`` are the findings it is made to write instead of its own."""

    def __init__(self, job: SizingTask, ask: Ask, planted: dict[int, Finding] | None = None):
        self.job, self.ask, self.planted = job, ask, planted or {}

    async def next_turn(self, context: ModelContext) -> AgentTurn:
        number = context.iteration
        if number > PLAN:
            return TURN.validate_python({"type": "final", "output": {"status": "complete"}})
        if number in self.planted:
            return turn_for(number, self.planted[number])
        question = STEP.format(
            goal=self.job.goal,
            before="\n".join(f"step {at}: {text}" for at, text in enumerate(shown_to(context), 1))
            or "none",
            number=number,
            step=self.job.step(number),
            keys=", ".join(KEYS[number]),
        )
        for _ in range(TRIES):
            finding = finding_in(json_in(await asyncio.to_thread(self.ask, question)), KEYS[number])
            if finding is not None:
                return turn_for(number, finding)
        raise ValueError(f"{self.job.name}: no usable finding for step {number} in {TRIES} tries.")


def agent_for(job: SizingTask) -> tuple[AgentDefinition, ScopedAgentTask, TaskRunOptions]:
    tools = [tool for tool in core_tool_definitions() if tool.name in {"brief", "write_draft"}]
    definition = AgentDefinition(
        identity="sizing-agent",
        instructions=VersionedInstructions(version="v1", text=job.goal),
        input_schema={"type": "object"},
        tools=tools,
        model_binding=ModelBinding(provider="openrouter", model=MODEL),
        output_schema={"type": "object", "required": ["status"]},
        termination_policy=TerminationPolicy(max_iterations=PLAN + 2, status_field="status"),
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
    return definition, task, options


def workspace_of(root: Path) -> Path:
    return root / "service" / "workspaces" / "t1"


async def work(job: SizingTask, model: Any, root: Path) -> Path:
    services = AgentRuntimeServices.open(root / "service")
    definition, task, options = agent_for(job)
    wrap = model.wrap_executor if isinstance(model, CutPointModel) else None
    try:
        await AgentTaskRunner(services).run(
            definition, task, options, model=model, tool_executor_wrapper=wrap
        )
    finally:
        services.telemetry.close()
    return workspace_of(root)


def findings_of(root: Path) -> dict[int, Finding]:
    found: dict[int, Finding] = {}
    for item in load_recorded_run(root / "service", "t1"):
        call = (item.response.get("turn") or {}).get("call")
        if call:
            arguments = call["arguments"]
            found[item.envelope.turn] = read(arguments.get("text") or arguments["content"])
    return found


def diagnosis(job: SizingTask, found: dict[int, Finding], ask: Ask) -> dict[str, Any]:
    run = "\n\n".join(
        f"TURN {number}\n{job.step(number)}\nFINDING: {json.dumps(finding)}"
        for number, finding in found.items()
    )
    for _ in range(TRIES):
        said = json_in(ask(DIAGNOSE.format(goal=job.goal, run=run)))
        if isinstance(said, dict) and said.get("began") in found:
            corrected = said.get("corrected")
            kept = {
                number: finding
                for number in found
                if isinstance(corrected, dict)
                and (finding := finding_in(corrected.get(str(number)), KEYS[number])) is not None
                and finding != found[number]
            }
            return {"began": said["began"], "why": str(said.get("why")), "corrected": kept}
    return {"began": None, "why": None, "corrected": {}}


async def settle(
    began: int | None, corrected: dict[int, Finding], test: Callable[..., Any]
) -> tuple[int | None, list[BlameReport]]:
    """Try the named turn, then the other corrected ones from the last back, until one fixes it."""

    order = [turn for turn in [began] if turn in corrected]
    order += [turn for turn in sorted(corrected, reverse=True) if turn not in order]
    reports: list[BlameReport] = []
    for turn in order:
        reports.append(await test(turn, corrected))
        if reports[-1].began_at is not None:
            return reports[-1].began_at, reports
    return None, reports


async def examine(job: SizingTask, ask: Ask, scratch: Path) -> dict[str, Any]:
    root = scratch / job.name
    planted = {n: finding for n in range(1, PLAN) if (finding := job.planted(n)) is not None}
    await work(job, Worker(job, ask, planted), root)
    found = findings_of(root)
    row: dict[str, Any] = {"task": job.name, "origin": job.origin, "findings": found}
    if found.get(PLAN) is None or found[PLAN] == job.right(PLAN):
        return row | {"failed": False}
    recorded = load_recorded_run(root / "service", "t1")
    own = [item for item in recorded if item.envelope.turn not in planted]
    fidelity = await measure_fidelity(
        "t1", own, Worker(job, ask), repeats=FIDELITY_REPEATS, threshold=FIDELITY_NEEDED
    )

    needed: dict[str, Any] = {
        "runner": lambda model, place: work(job, model, place),
        "live_model": lambda: Worker(job, ask),
        "gate": lambda state: state.get("plan.txt") == write(job.right(PLAN)).encode(),
        "fidelity": fidelity,
        "repeats": REPEATS,
        "source_workspace": workspace_of(root),
        "workspace_of": workspace_of,
        "scratch": root,
    }

    async def test(turn: int, corrected: dict[int, Finding]) -> BlameReport:
        corrections = {number: turn_for(number, item) for number, item in corrected.items()}
        return await assess_blame(root / "service", "t1", turn, corrections, **needed)

    said = await asyncio.to_thread(diagnosis, job, found, ask)
    replayed, reports = await settle(said["began"], said["corrected"], test)
    located = await locate_failure(root / "service", "t1", **needed)
    harmless = await test(ASIDE, {ASIDE: job.right(ASIDE)})
    row |= {
        "failed": True,
        "fidelity": fidelity.rate,
        "fidelity passed": fidelity.passed,
        "alone": said["began"],
        "why": said["why"],
        "corrected": said["corrected"],
        "replayed": replayed,
        "replays": [_brief(report) for report in reports],
        "located": located.began_at,
        "passed after": {
            turn: [arm.passed, arm.runs, arm.diverged] for turn, arm in located.passed_after.items()
        },
        "harmless slip": _brief(harmless),
    }
    if job.origin != COUNT:
        right = {turn: job.right(turn) for turn in (job.origin, COUNT)}
        row["passed on"] = _brief(await test(COUNT, right))
    return row


def _brief(report: BlameReport) -> dict[str, Any]:
    arms = {
        trial.turn: [
            [arm.passed, arm.runs, arm.diverged] if arm else None
            for arm in (trial.replay.control, trial.replay.treated)
        ]
        for trial in report.trials
    }
    return {
        "blamed": report.turn,
        "verdict": report.verdict.value,
        "began at": report.began_at,
        "left alone and put right (passed, runs, diverged)": arms,
    }


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    failed = [row for row in rows if row.get("failed")]
    moved = [row for row in failed if "passed on" in row]
    earlier = BlameVerdict.BEGAN_EARLIER.value
    cleared = {BlameVerdict.DOES_NOT_FIX.value, BlameVerdict.BEGAN_LATER.value}
    return {
        "tasks": len(rows),
        "failed as planned": len(failed),
        "replay trusted": sum(row["fidelity passed"] for row in failed),
        "origin named by the model alone": sum(row["alone"] == row["origin"] for row in failed),
        "origin after replaying": sum(row["replayed"] == row["origin"] for row in failed),
        "wrong turn after replaying": sum(
            row["replayed"] not in (row["origin"], None) for row in failed
        ),
        "nothing confirmed after replaying": sum(row["replayed"] is None for row in failed),
        "origin located without a correction": sum(
            row["located"] == row["origin"] for row in failed
        ),
        "wrong turn located": sum(row["located"] not in (row["origin"], None) for row in failed),
        "harmless slip cleared": sum(row["harmless slip"]["verdict"] in cleared for row in failed),
        "passed-on blame moved to the origin": sum(
            row["passed on"]["verdict"] == earlier and row["passed on"]["began at"] == row["origin"]
            for row in moved
        ),
        "passed-on blames": len(moved),
    }


def perfect(jobs: list[SizingTask]) -> Callable[[SizingTask], Ask]:
    """A stand-in that does every step right and always blames the plan itself."""

    def for_job(job: SizingTask) -> Ask:
        def ask(question: str) -> str:
            if "\nTHE RUN\n" in question:
                corrected = {str(job.origin): job.right(job.origin), "2": job.right(ASIDE)}
                return json.dumps({"began": PLAN, "why": "it is wrong", "corrected": corrected})
            number = int(re.findall(r"^STEP (\d)$", question, re.MULTILINE)[0])
            lines = question.split("EARLIER STEPS\n")[1].split("\n\nSTEP")[0].splitlines()
            before = {
                at: read(line.split(": ")[1]) for at, line in enumerate(lines, 1) if ": " in line
            }
            return json.dumps(job.right(number, before))

        return ask

    return for_job


async def examine_all(
    jobs: list[SizingTask], ask_for: Callable[[SizingTask], Ask], scratch: Path
) -> list[dict[str, Any]]:
    done = await asyncio.gather(
        *(examine(job, ask_for(job), scratch) for job in jobs), return_exceptions=True
    )
    return [
        {"task": job.name, "origin": job.origin, "error": f"{type(row).__name__}: {row}"}
        if isinstance(row, BaseException)
        else row
        for job, row in zip(jobs, done, strict=True)
    ]


def save(out: Path, rows: list[dict[str, Any]]) -> None:
    report = {"summary": summary(rows), "runs": rows}
    out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report["summary"], indent=1))
    print([row["error"] for row in rows if "error" in row])


def main() -> None:
    if sys.argv[1] == "join":
        parts = [json.loads(Path(name).read_text(encoding="utf-8")) for name in sys.argv[3:]]
        rows = sorted(
            (row for part in parts for row in part["runs"]), key=lambda row: row["task"][-2:]
        )
        save(Path(sys.argv[2]), rows)
        return
    ledger, out, limit = Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3])
    jobs = make_tasks(int(sys.argv[4]))[int(sys.argv[5]) :: int(sys.argv[6])]
    ask_for = perfect(jobs)
    asker = None
    if sys.argv[7:] == ["ask"]:
        asker = Asker(
            MODEL, ledger, limit, EFFORT, MOST_TOKENS, WORST_CALL, temperature=TEMPERATURE
        )
        live = asker

        def paid(job: SizingTask) -> Ask:
            draws = itertools.count(1)
            return lambda question: live.ask(question, next(draws))

        ask_for = paid
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        rows = asyncio.run(examine_all(jobs, ask_for, Path(directory)))
    save(out, rows)
    if asker is not None:
        print(f"spent {asker.spent:.4f} dollars")


if __name__ == "__main__":
    main()
