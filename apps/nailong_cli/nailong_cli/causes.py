"""`/causes`: find by experiment which steps made a refused result wrong, and learn from it.

A check that refuses a result says that it is wrong, not why the agent got there. `/causes ERROR`
asks the model for the likely mistakes, then does the task again from each of them, with it put
right and left as it was, and has the task's own check judge every answer. What is proven is kept
with the error, and one lesson is drafted from it for a person to accept. `/lessons try ID` does the
failed task again with that lesson and without it.

Doing a task again must change nothing, so only a task of a read-only role that read files and
documents can be tested, and the replays may use only those tools. They read the project as it is
now; when it changed since, the halves of each pair still meet the same files.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from nailong_agent_sdk.agent.cost_model import price_usage
from nailong_agent_sdk.agent.model import AgentModel, ModelContext, ModelTurnResponse
from nailong_agent_sdk.agent.model_replay import RecordedTurn, load_recorded_run
from nailong_agent_sdk.developer_tools import (
    FaultFinding,
    NamedFault,
    do_again,
    memory_effect,
    name_faults,
    settle_faults,
)
from nailong_agent_sdk.starter import Agent, Answer, ModelSetup, TaskReview, ToolEvent
from nailong_agent_sdk.starter.planner import PlannedTask, PlanProposal
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from pydantic import BaseModel, Field

from .agent_files import ScopedApprover
from .cost import price_table
from .factory import AgentBuilder, context_policy
from .inquiry import Results
from .lesson_finder import lesson_from, show_lesson
from .state import ReplState
from .task_review import task_check

READ_ONLY = ("read_file", "glob", "grep", "read_document", "search_document")
VERDICT = "verdict.txt"
MOST_PAIRS = 8
READINGS = 3
TRIALS = 5
READER = (
    "You find the mistakes in the recorded run of another agent. Judge each turn only by what it "
    "was shown at that point."
)


class Reading(BaseModel):
    turn: int
    what: str
    repeats: int | None = None
    corrected: dict[str, Any] | None = None


class Readings(BaseModel):
    faults: list[Reading] = Field(default_factory=list)


@dataclass(frozen=True)
class Failure:
    """One refused result: its error, its place in the plan and the run as it was recorded."""

    error: dict[str, Any]
    proposal: PlanProposal
    task: PlannedTask
    inputs: dict[str, str]
    recorded: list[RecordedTurn]

    @property
    def run_id(self) -> str:
        return self.error["run_id"]


class _Priced:
    """A model whose calls outside an agent's own account count towards the budget."""

    def __init__(self, state: ReplState) -> None:
        self._model = state.setup.model
        self._spending = state.parts.spending
        table = price_table(state.config, state.setup)
        self._price = table and table.price_for(state.setup.provider, state.setup.name)

    async def next_turn(self, context: ModelContext) -> Any:
        answer = await self._model.next_turn(context)
        usage = answer.usage if isinstance(answer, ModelTurnResponse) else None
        self._spending.add_cost(_cost(usage, self._price))
        return answer


def _cost(usage: Any, price: Any) -> Decimal | None:
    if price is None or usage is None or None in (usage.input_tokens, usage.output_tokens):
        return None
    return price_usage(usage, price).total


def failure_of(state: ReplState, ident: str) -> Failure:
    """The failed task of an error. Raises ``ValueError`` with the reason when it cannot be done
    again safely."""

    from .plan_command import cli_roles

    if state.parts.errors is None:
        raise ValueError("This session keeps no errors.")
    error = state.parts.errors.get(ident)
    if error["taken_back"]:
        raise ValueError(f"The result of {ident} was found right after all, so nothing failed.")
    plan = state.parts.plans.load(error["plan"])
    proposal = plan.proposal(cli_roles(state.config))
    task = next(item for item in proposal.tasks if item.id == error["task"])
    if next(role for role in proposal.roles if role.name == task.role).writable:
        raise ValueError(
            f"{ident} cannot be tested: role {task.role} may change files or run commands, and "
            "doing the task again would do that again."
        )
    if not (state.config.task_review or state.config.task_check):
        raise ValueError("Set task_review or task_check; without one nothing can judge a replay.")
    recorded = load_recorded_run(state.config.workspace, error["run_id"])
    if not recorded:
        raise ValueError(f"The model turns of {ident} (run {error['run_id']}) are not on record.")
    other = sorted(set(_called(recorded)) - set(READ_ONLY))
    if other:
        raise ValueError(
            f"{ident} cannot be tested: its run used {', '.join(other)}, and only "
            f"{', '.join(READ_ONLY)} can be done again without an effect."
        )
    inputs = {name: plan.tasks[name].text for name in task.depends_on if name in plan.tasks}
    return Failure(error, proposal, task, inputs, recorded)


def explain(state: ReplState, failure: Failure) -> FaultFinding:
    return state.runner.run(_explain(state, failure))


async def _explain(state: ReplState, failure: Failure) -> FaultFinding:
    place = state.config.workspace
    problem = "\n".join([failure.error["reason"], *failure.error["wrong_text"]])
    faults = await name_faults(place, failure.run_id, problem, lambda text: _read(state, text))
    if not faults:
        raise ValueError("The model named no mistake in this run, so there is nothing to test.")
    state.console.line(f"  Testing turn(s) {', '.join(str(item.turn) for item in faults)}.")
    with TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        return await settle_faults(
            place,
            failure.run_id,
            faults,
            runner=_replayer(state, failure),
            live_model=lambda: _Priced(state),
            gate=lambda files: files.get(VERDICT) == b"accepted",
            fidelity=None,
            paired=True,
            redone=await _redone(state, failure, faults),
            careful=lambda: _Priced(state),
            most_pairs=MOST_PAIRS,
            source_workspace=place,
            workspace_of=lambda root: root,
            scratch=Path(scratch),
        )


async def _redone(
    state: ReplState, failure: Failure, faults: list[NamedFault]
) -> dict[int, list[Any]]:
    place = state.config.workspace
    return {
        fault.turn: await do_again(place, failure.run_id, fault.turn, _Priced(state), READINGS)
        for fault in faults
    }


async def _read(state: ReplState, question: str) -> str:
    parts, config = state.parts, state.config
    parts.spending.check()
    with Agent(
        model=state.setup,
        instructions=READER,
        output=Readings,
        max_steps=2,
        invalid_output_retries=1,
        model_turn_timeout_seconds=config.model_timeout_seconds or None,
        workspace=config.workspace,
        evidence=parts.evidence,
        prices=price_table(config, state.setup),
        on_usage=parts.spending.on_usage,
        name="failure-reader",
        authorization_policy=parts.policy,
    ) as reader:
        answer = await reader.run(question)
    parts.spending.add(answer)
    if not answer.ok:
        raise ValueError(f"The run could not be read: {answer}")
    return answer.output.model_dump_json()


def _replayer(state: ReplState, failure: Failure) -> Callable[[AgentModel, Path], Awaitable[Path]]:
    async def replay(model: AgentModel, root: Path) -> Path:
        answer = await _attempt(state, failure, model, root, failure.run_id)
        verdict = await _judged(state, failure, answer) if answer.ok else "rejected"
        judged = root / "judged"
        judged.mkdir()
        ArtifactStore(judged).write_text(VERDICT, verdict or "unknown")
        return judged

    return replay


async def _attempt(
    state: ReplState,
    failure: Failure,
    model: AgentModel,
    workspace: Path,
    run_id: str | None = None,
    lesson: str = "",
) -> Answer:
    """The task as its agent was given it, with read-only tools and its records in ``workspace``."""

    state.parts.spending.check()
    config, setup = state.config, state.setup
    first = failure.recorded[0].request
    sections = {item["kind"]: item["value"] for item in first["prompt"]["sections"]}
    with Agent(
        model=ModelSetup(model, setup.provider, setup.name, setup.parameters),
        context=context_policy(config),
        instructions=sections["instructions"]["text"] + lesson,
        tools=AgentBuilder(state.parts)._tools(setup, "explore", Results()),
        approve=ScopedApprover("replay", []),
        recoverable_refusals=True,
        before_tool=[_only_reading],
        max_steps=config.max_steps,
        invalid_output_retries=config.invalid_output_retries,
        model_turn_timeout_seconds=config.model_timeout_seconds or None,
        tool_timeout_seconds=config.tool_timeout_seconds or None,
        workspace=workspace,
        name="nailong",
        authorization_policy=state.parts.policy,
    ) as agent:
        return await agent.run(first["task"]["instructions"], run_id=run_id)


def _only_reading(event: ToolEvent) -> str | None:
    if event.tool in READ_ONLY:
        return None
    return f"{event.tool} is not available here; use {', '.join(READ_ONLY)}."


async def _judged(state: ReplState, failure: Failure, answer: Answer) -> str:
    check = task_check(state, failure.proposal)
    if check is None:
        return "unknown"
    review = TaskReview(failure.proposal.request, failure.task, answer.text, None, failure.inputs)
    return (await check(review)).verdict


def _called(recorded: list[RecordedTurn]) -> list[str]:
    turns = [item.response.get("turn") or {} for item in recorded]
    calls = [call for turn in turns for call in (turn.get("calls") or [turn.get("call")]) if call]
    return [call["name"] for call in calls]


def try_lesson(state: ReplState, ident: str) -> None:
    """Do the failed task a lesson came from again, with the lesson and without it."""

    lessons = state.parts.lessons
    if lessons is None:
        raise ValueError("This session keeps no lessons.")
    lesson = lessons.get(ident)
    errors = [case["error"] for case in lesson["cases"] if case.get("error")]
    if not errors:
        raise ValueError(f"{ident} rests on no error, so there is no failed task to do again.")
    failure = failure_of(state, errors[0])
    if not _agreed(state, f"Do the task of {errors[0]} again {2 * TRIALS} times"):
        return
    ref = f"lesson:{lesson['id']}"
    words = " ".join(
        f"{name.capitalize()}: {lesson[name]}" for name in ("cause", "signs", "do", "limits")
    )
    line = f"\n\nA lesson from earlier work: {' '.join(words.split())} [{ref}]"

    async def rerun(model: AgentModel) -> bool | None:
        with TemporaryDirectory(ignore_cleanup_errors=True) as place:
            answer = await _attempt(state, failure, model, Path(place), lesson=line)
        if not answer.ok:
            return True
        return {"accepted": False, "rejected": True}.get(await _judged(state, failure, answer))

    effect = state.runner.run(
        memory_effect([ref], rerun=rerun, live_model=lambda: _Priced(state), repeats=TRIALS)
    )
    lessons.tried(lesson["id"], errors[0], effect.verdict.value, effect.summary)
    state.console.line(f"  {effect.summary}")


def _agreed(state: ReplState, what: str) -> bool:
    try:
        said = state.console.ask(f"{what}? This calls the model and is paid for. [y/n] > ")
    except EOFError:
        return False
    if said.lower() in {"y", "yes"}:
        return True
    state.console.line("  Cancelled.")
    return False


def _causes(state: ReplState, arguments: list[str]) -> bool:
    line, errors = state.console.line, state.parts.errors
    if errors is None:
        raise ValueError("This session keeps no errors.")
    if len(arguments) > 1:
        raise ValueError("Usage: /causes   /causes ERROR_ID")
    if not arguments:
        for item in errors.listing():
            line(f"  {item['id']} {item['task']}: {item['reason']}")
            if item.get("cause"):
                line(f"    proven cause: {item['cause']}")
        if not errors.listing():
            line("  No errors yet; one is kept when a check refuses the result of a /plan task.")
        return True
    failure = failure_of(state, arguments[0])
    turns, ident = len(failure.recorded), failure.error["id"]
    if not _agreed(
        state,
        f"Find the cause of {ident} by doing its task of {turns} turn(s) again, often 10 to 40 "
        f"times and at most {_most_replays()}",
    ):
        return True
    finding = explain(state, failure)
    for fault in finding.faults:
        origin = f" of turn {fault.repeats}" if fault.repeats else ""
        line(f"  turn {fault.turn} [{fault.role.value}{origin}] {fault.what}")
        for text in (fault.note, fault.proof.summary if fault.proof else ""):
            if text:
                line(f"    {text}")
    line(f"  {finding.summary}")
    if not finding.proven:
        return True
    errors.explained(ident, finding.summary, finding.decided_by)
    if state.parts.lessons is None:
        return True
    proposed, refused = lesson_from(state, ident)
    for found in proposed:
        show_lesson(state, state.parts.lessons.get(found["id"]))
        line(f"  Test it: /lessons try {found['id']}   Then: /lessons accept or reject it")
    for reason in refused:
        line(f"  not kept: {reason}")
    if not proposed and not refused:
        line("  No lesson was drafted from it.")
    return True


def _most_replays() -> int:
    """Three faults alone, all together, and two of the three groups that leave one out."""

    return 7 * 2 * MOST_PAIRS


CAUSE_HELP = {
    "causes": "/causes [ERROR]: test which steps made a refused result wrong, and draft a lesson"
}
CAUSE_COMMANDS: dict[str, Callable[..., bool]] = {"causes": _causes}


__all__ = ["CAUSE_COMMANDS", "CAUSE_HELP", "explain", "failure_of", "try_lesson"]
