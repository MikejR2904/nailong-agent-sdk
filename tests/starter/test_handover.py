import asyncio

from nailong_agent_sdk.starter import CommandRun, Planner, TaskOutcome, WorkRecord
from nailong_agent_sdk.starter.planner import (
    DraftTask,
    PlanDraft,
    PlanProposal,
    Role,
    choose_architecture,
    compile_draft,
)
from tests.starter.test_sessions import setup_with
from tests.starter.test_team_run import Workers, team

ROLES = (Role("reader", "reads"),)


def proposal(context="", **tasks):
    draft = PlanDraft(
        rationale="r",
        tasks=[
            DraftTask(
                id=name,
                role="reader",
                instructions=text,
                done_when="done",
                produces=made,
                needs=needed,
            )
            for name, (text, made, needed) in tasks.items()
        ],
    )
    plan, planned = compile_draft(draft, "Build the timer.", ROLES)
    return PlanProposal(
        "Build the timer.", "r", planned, plan, choose_architecture(planned), ROLES, context
    )


CHAIN = {
    "spec": ("Write the spec.", ["clock_limit"], []),
    "build": ("Build it.", ["netlist"], ["clock_limit"]),
    "report": ("Report on it.", [], ["netlist"]),
}


def prompt_for(plan, name, **outcomes):
    task = next(item for item in plan.tasks if item.id == name)
    return plan.worker_prompt(task, outcomes)


def test_a_worker_knows_who_needs_what_from_it():
    text = prompt_for(proposal(**CHAIN), "spec")
    assert "- build needs clock_limit from you. Its task: Build it." in text
    assert "report" not in text
    assert "Who works on from your result" not in prompt_for(proposal(**CHAIN), "report")


def test_a_result_comes_with_its_record_and_what_its_check_said():
    work = WorkRecord(("rtl/timer.v",), (CommandRun("make lint", 2),))
    done = TaskOutcome("completed", "The timer is built.", work=work, held=("git_push",))
    text = prompt_for(proposal(**CHAIN), "report", build=done)
    assert "## build\nThe timer is built." in text
    assert "- Files changed: rtl/timer.v" in text and "make lint (exit 2)" in text
    assert "- No check looked at this result." in text and "git_push" in text
    assert "- Failed, and its answer does not say so: make lint (exit 2)." in text
    accepted = TaskOutcome("completed", "Built.", verdict="accepted", checked=True)
    assert "- A check accepted this result." in prompt_for(
        proposal(**CHAIN), "report", build=accepted
    )


def test_a_limit_from_two_tasks_back_still_arrives():
    outcomes = {
        "spec": TaskOutcome("completed", "The clock must stay under 50 MHz. " + "x" * 2_000),
        "build": TaskOutcome("completed", "Built."),
    }
    text = prompt_for(proposal(**CHAIN), "report", **outcomes)
    assert text.index("## build") < text.index("Results from further back") < text.index("## spec")
    assert "must stay under 50 MHz" in text and "more characters)" in text


def test_what_was_said_before_reaches_the_planner_the_workers_and_the_check():
    said = "The user said: use Verilog-2005 only."
    workers = Workers({})
    seen = []

    def check(review):
        seen.append(review.request)
        return True

    plan = proposal(said, **CHAIN)
    result = team(plan, workers, check=check)
    assert result.ok and all(said in request for request in seen) and len(seen) == 3
    assert said in prompt_for(plan, "build", spec=TaskOutcome("completed", "s"))


def test_the_planner_is_given_the_standing_rules_and_the_conversation(tmp_path):
    setup = setup_with("not a plan", "not a plan")
    planner = Planner(
        model=setup, max_attempts=1, workspace=tmp_path, guidance="Never edit generated files."
    )
    try:
        asyncio.run(planner.plan("Do it.", context="The user said: only the timer."))
    except ValueError:
        pass
    first = setup.model.calls[0]
    assert "Never edit generated files." in first.prompt.model_dump_json()
    assert "only the timer." in first.task.instructions
