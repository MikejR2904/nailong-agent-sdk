"""A small agent whose answers follow from what it is shown, and failures of known origin.

It picks a corner, notes the clock, works out the slack of that corner and divides it by what one
buffer gains. Each finding is a file, and later turns are shown the names of the files, so the names
carry the values. The plan is right when it says 4 buffers: 80 ps in the slow corner, 20 ps each.
"""

import json
import random

import pytest
from pydantic import TypeAdapter

from nailong_agent_sdk.agent.model import ScriptedModel
from nailong_agent_sdk.agent.model_replay import load_recorded_run, measure_fidelity
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools import (
    BlameVerdict,
    CauseClaim,
    CauseEvidence,
    CauseStatus,
    assess_blame,
    check_cause,
    locate_failure,
)
from nailong_agent_sdk.developer_tools.state_repair import RepairStatus
from nailong_agent_sdk.foundations.contracts import AgentRunStatus, AgentTurn
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from tests.agent.test_model_recording import options
from tests.agent.test_task_preapprovals import BUILTIN
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport

AGENT = definition(tools=[BUILTIN["write_draft"]], max_iterations=7)
PICK, NOTE, SLACK, PLAN = 1, 2, 3, 4
FILES = ["corner-slow.txt", "corner-typical.txt", "clock-400mhz.txt", "clock-500mhz.txt"]
FILES += ["slack-30ps.txt", "slack-80ps.txt", "plan.txt"]


def write(turn, path, content="noted"):
    call = {
        "id": f"c{turn}",
        "name": "write_draft",
        "arguments": {"path": path, "content": content},
    }
    return TypeAdapter(AgentTurn).validate_python({"type": "tool-call", "call": call})


class Planner:
    """``corner`` and ``gain`` hold its mistakes. ``luck``: how often it looks up the slow corner's
    slack whatever corner was picked."""

    def __init__(self, corner="slow", gain=20, luck=0.0, seed=0):
        self.corner, self.gain, self.luck = corner, gain, luck
        self.random = random.Random(seed)

    def answer(self, step, shown):
        if step == PICK:
            return write(PICK, f"corner-{self.corner}.txt")
        if step == NOTE:
            return write(NOTE, "clock-400mhz.txt")
        if step == SLACK:
            slow = "corner-slow" in shown or self.random.random() < self.luck
            return write(SLACK, f"slack-{80 if slow else 30}ps.txt")
        if step == PLAN:
            slack = 80 if "slack-80ps" in shown else 30
            return write(PLAN, "plan.txt", f"{-(-slack // self.gain)} buffers for slack-{slack}ps")
        return {"type": "final", "output": {"status": "complete"}}

    async def next_turn(self, context):
        shown = json.dumps([str(item) for item in context.observations])
        return ScriptedModel([self.answer(context.iteration, shown)])._turns[0]


def workspace_of(root):
    return root / "service" / "workspaces" / "t1"


async def run(model, root, wrap=None):
    services = AgentRuntimeServices.open(root / "service")
    allowed = {
        "capabilities": ["draft.write"],
        "approved_capabilities": ["draft.write"],
    }
    try:
        result = await AgentTaskRunner(services, transport=ScriptedChatTransport([])).run(
            AGENT,
            task(),
            options(permissions=allowed, declared_output_paths=FILES),
            model=model,
            tool_executor_wrapper=wrap,
        )
    finally:
        services.telemetry.close()
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    return services.run_root


async def replay(model, root):
    await run(model, root, model.wrap_executor)
    return workspace_of(root)


def passes(state):
    return state.get("plan.txt", b"").startswith(b"4 buffers")


def replaying(tmp_path, once=None, **planner):
    """A failed run and what every replay of it needs. ``once``: answers given in the run only."""

    model = Planner(**planner)
    if once:
        own = model.answer
        model.answer = lambda step, shown: once.get(step) or own(step, shown)
    root = arun(run(model, tmp_path))
    recorded = [
        item for item in load_recorded_run(root, "t1") if item.envelope.turn not in (once or {})
    ]
    seeds = iter(range(1_000))
    return root, {
        "runner": replay,
        "live_model": lambda: Planner(**{**planner, "seed": next(seeds)}),
        "gate": passes,
        "fidelity": arun(
            measure_fidelity("t1", recorded, Planner(**planner), repeats=5, threshold=0.5)
        ),
        "source_workspace": workspace_of(tmp_path),
        "workspace_of": workspace_of,
        "scratch": tmp_path,
    }


def blame(tmp_path, turn, corrections, *, answer=None, once=None, **planner):
    root, needed = replaying(tmp_path, once, **planner)
    return arun(assess_blame(root, "t1", turn, corrections, answer=answer, **needed)), root


RIGHT = {
    PICK: write(PICK, "corner-slow.txt"),
    NOTE: write(NOTE, "clock-500mhz.txt"),
    SLACK: write(SLACK, "slack-80ps.txt"),
}


def only(*turns):
    return {turn: RIGHT[turn] for turn in turns}


def test_putting_the_true_origin_right_makes_the_failure_go_away(tmp_path):
    report, _ = blame(tmp_path, PICK, only(PICK), corner="typical")
    assert report.verdict is BlameVerdict.FIXES and report.began_at == PICK, report.summary
    replay = report.trials[0].replay
    assert replay.control.passed == 0 and replay.treated.passed == 5 and replay.tools_served
    assert report.untested == []


def test_a_turn_that_only_passed_the_mistake_on_is_told_from_its_origin(tmp_path):
    report, root = blame(tmp_path, SLACK, only(PICK, NOTE, SLACK), corner="typical")
    assert report.verdict is BlameVerdict.BEGAN_EARLIER and report.began_at == PICK
    assert "only passed the mistake on" in report.summary
    claim = CauseClaim(
        turn=SLACK,
        mistake="It wrote the wrong slack.",
        wrong_text="slack-30ps",
        should_have="Write 80 ps.",
        result_text="2 buffers for slack-30ps",
        evidence=[CauseEvidence(turn=SLACK, text="corner-typical")],
    )
    assert check_cause(root, "t1", claim).status is CauseStatus.SUPPORTED


def test_without_a_correction_for_the_origin_the_report_names_what_was_not_tested(tmp_path):
    report, _ = blame(tmp_path, SLACK, only(SLACK), corner="typical")
    assert report.verdict is BlameVerdict.FIXES and report.untested == [1, 2]
    assert "1, 2 came before it and were not tested" in report.summary


def test_a_real_slip_that_did_not_cause_the_failure_is_cleared(tmp_path):
    report, _ = blame(tmp_path, NOTE, only(PICK, NOTE), corner="typical")
    assert report.verdict is BlameVerdict.DOES_NOT_FIX and report.began_at is None
    assert [trial.turn for trial in report.trials] == [NOTE]


def test_two_mistakes_that_each_suffice_hide_one_another(tmp_path):
    first, _ = blame(tmp_path / "a", PICK, only(PICK), corner="typical", gain=10)
    fair = {PLAN: write(PLAN, "plan.txt", "2 buffers for slack-30ps")}
    second, _ = blame(tmp_path / "b", PLAN, fair, corner="typical", gain=10)
    assert first.verdict is second.verdict is BlameVerdict.DOES_NOT_FIX


def test_an_agent_that_often_recovers_by_itself_settles_nothing(tmp_path):
    report, _ = blame(tmp_path, PICK, only(PICK), corner="typical", luck=0.6, seed=2)
    assert report.verdict is BlameVerdict.UNKNOWN
    assert report.trials[0].replay.status is RepairStatus.UNKNOWN
    assert "does not reproduce the failure" in report.summary


def test_a_correction_that_hands_over_the_answer_is_refused(tmp_path):
    given = {PLAN: write(PLAN, "plan.txt", "4 buffers for slack-80ps")}
    with pytest.raises(ValueError, match='turn 4 hands over the answer "4 buffers"'):
        blame(tmp_path, PLAN, given, answer="4 buffers", corner="typical")


def test_corrections_that_cannot_be_tried_are_refused_by_name(tmp_path):
    with pytest.raises(ValueError, match="no answer for the blamed turn 3"):
        blame(tmp_path / "a", SLACK, only(PICK), corner="typical")
    with pytest.raises(ValueError, match="no recorded turn 9; it has 5 turns"):
        blame(tmp_path / "b", PICK, only(PICK) | {9: RIGHT[PICK]}, corner="typical")
    with pytest.raises(ValueError, match="turn 1 is what the turn already did"):
        same = {PICK: write(PICK, "corner-typical.txt")}
        blame(tmp_path / "c", PICK, same, corner="typical")


def test_the_agent_succeeds_without_a_mistake(tmp_path):
    arun(run(Planner(), tmp_path))
    store = ArtifactStore(workspace_of(tmp_path), read_only=True)
    assert store.read_bytes(store.history("plan.txt")[-1].sha256) == b"4 buffers for slack-80ps"


SLIP = {SLACK: write(SLACK, "slack-30ps.txt")}


def test_a_turn_after_which_the_run_can_still_succeed_did_not_begin_the_failure(tmp_path):
    early, _ = blame(tmp_path / "a", NOTE, only(NOTE), once=SLIP)
    assert early.verdict is BlameVerdict.BEGAN_LATER and early.began_at is None
    origin, _ = blame(tmp_path / "b", SLACK, only(NOTE, SLACK), once=SLIP)
    assert origin.verdict is BlameVerdict.FIXES and origin.began_at == SLACK, origin.summary


def test_a_mistake_made_once_is_located_without_any_correction(tmp_path):
    root, needed = replaying(tmp_path, once=SLIP)
    found = arun(locate_failure(root, "t1", **needed))
    assert found.began_at == found.likeliest == SLACK, found.summary
    assert found.chances[SLACK] >= 0.9 and found.replays <= 15
    assert all(good == (runs if after < SLACK else 0) for after, (good, runs) in passed(found))
    needed["most_replays"] = 1
    hurried = arun(locate_failure(root, "t1", **needed))
    assert hurried.began_at is None and hurried.replays == 1 and "do not settle" in hurried.summary


def test_a_mistake_the_model_always_makes_is_not_pinned_on_a_turn(tmp_path):
    root, needed = replaying(tmp_path, corner="typical")
    found = arun(locate_failure(root, "t1", **needed))
    assert found.began_at is None and not any(good for _, (good, _) in passed(found))
    needed["fidelity"] = None
    refused = arun(locate_failure(root, "t1", **needed))
    assert refused.began_at is None and "fidelity was not established" in refused.summary
    with pytest.raises(ValueError, match="sure must be between 0.5 and 1, got 1"):
        arun(locate_failure(root, "t1", **{**needed, "sure": 1}))


def passed(found):
    return found.passed_after.items()
