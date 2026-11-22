import asyncio

import pytest

from nailong_agent_sdk.agent.model import ModelTurnResponse, ScriptedModel
from nailong_agent_sdk.agent.model_recording import context_from_body
from nailong_agent_sdk.agent.model_replay import FidelityReport, load_recorded_run
from nailong_agent_sdk.developer_tools.replay_repair import (
    RestoreArtifact,
    assess_replay_repair,
    restoration_from,
    turn_of_call,
)
from nailong_agent_sdk.developer_tools.state_repair import RepairStatus, StateRepair
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from nailong_agent_sdk.tools.policy import SideEffectClass
from tests.agent.test_model_recording import recorded_run

SUFFICIENT, NOT_SUFFICIENT, UNKNOWN = (
    RepairStatus.SUFFICIENT,
    RepairStatus.NOT_SUFFICIENT,
    RepairStatus.UNKNOWN,
)
FINAL = {"type": "final", "output": {"status": "live"}}


def workspace_of(root):
    return root / "ws"


def gate(state):
    return state.get("ok.txt") == b"yes"


def good_fidelity(passed=True):
    return FidelityReport(
        run_id="t1",
        turns=2,
        repeats=5,
        matches=10 if passed else 2,
        rate=1.0 if passed else 0.2,
        lower=0.7 if passed else 0.05,
        upper=1.0,
        threshold=0.5,
        passed=passed,
        summary="measured",
    )


def make_runner(turns, *, alter=False, preexisting=False, calls=None):
    async def runner(model, root):
        store = ArtifactStore(workspace_of(root))
        if preexisting:
            store.write_text("ok.txt", "yes", manifest={"run_id": "setup"})
        for item in turns:
            context = context_from_body(item.request)
            if alter:
                context = type(context)(**{**context.__dict__, "output_schema": {"type": "object"}})
            try:
                response = await model.next_turn(context)
            except Exception:
                break
            turn = response.turn if isinstance(response, ModelTurnResponse) else response
            made = (
                [turn.call]
                if getattr(turn, "type", None) == "tool-call"
                else list(getattr(turn, "calls", []))
            )
            for call in made:
                if call.name == "write_draft":
                    store.write_text(
                        call.arguments["path"],
                        call.arguments["content"],
                        manifest={"run_id": "replay"},
                    )
            if calls is not None:
                calls.append(getattr(turn, "type", None))
        return workspace_of(root)

    return runner


def live():
    return ScriptedModel([FINAL] * 5)


@pytest.fixture
def recorded(tmp_path):
    _result, services = recorded_run(tmp_path)
    return services.run_root, load_recorded_run(services.run_root, "t1")


def assess(recorded, intervene, **options):
    run_root, turns = recorded
    options.setdefault("runner", make_runner(turns))
    options.setdefault("fidelity", good_fidelity())
    options.setdefault("cut", 2)
    return asyncio.run(
        assess_replay_repair(
            run_root,
            "t1",
            live_model=live,
            gate=gate,
            intervene=intervene,
            repeats=5,
            **options,
        )
    )


def fix(root):
    RestoreArtifact(workspace_of, "ok.txt", b"yes")(root)


def irrelevant(root):
    RestoreArtifact(workspace_of, "other.txt", b"x")(root)


def test_a_change_that_flips_the_outcome_is_sufficient_when_the_unchanged_replay_fails(recorded):
    report = assess(recorded, fix)
    assert report.status is SUFFICIENT
    assert report.control.passed == 0 and report.treated.passed == 5
    assert report.difference == 1.0 and report.difference_lower > 0
    assert "sufficient" in report.summary


def test_a_change_that_does_not_matter_is_not_sufficient(recorded):
    report = assess(recorded, irrelevant)
    assert report.status is NOT_SUFFICIENT and report.treated.passed == 0


def test_a_control_that_already_passes_does_not_reproduce_the_failure(recorded):
    run_root, turns = recorded
    report = assess(recorded, fix, runner=make_runner(turns, preexisting=True))
    assert report.status is UNKNOWN
    assert "does not reproduce the failure" in report.reasons[0]


def test_without_a_passing_fidelity_report_nothing_is_concluded(recorded):
    missing = assess(recorded, fix, fidelity=None)
    weak = assess(recorded, fix, fidelity=good_fidelity(passed=False))
    assert missing.status is UNKNOWN and "no fidelity report" in missing.reasons[0]
    assert weak.status is UNKNOWN and "fidelity was not established" in weak.reasons[0]
    assert weak.control is None


def test_a_request_that_differs_from_the_recorded_one_counts_as_diverged(recorded):
    _root, turns = recorded
    report = assess(recorded, fix, runner=make_runner(turns, alter=True), cut=2)
    assert report.control.diverged == 5 and report.treated.diverged == 5
    assert report.status in {UNKNOWN, NOT_SUFFICIENT}
    assert "differs from the recorded one" in " ".join(report.reasons)


def test_turns_before_the_cut_come_from_the_record_and_after_it_from_the_live_model(recorded):
    _root, turns = recorded
    seen = []
    assess(recorded, fix, runner=make_runner(turns, calls=seen), cut=2)
    assert seen[:2] == ["tool-batch", "final"]


def test_a_record_with_process_calls_before_the_cut_is_refused_unless_allowed(recorded):
    effects = {"write_draft": SideEffectClass.PROCESS}
    refused = assess(recorded, fix, side_effects=effects)
    allowed = assess(recorded, fix, side_effects=effects, allow_effects=True)
    assert refused.status is UNKNOWN and "run processes or destroy data" in refused.reasons[0]
    assert allowed.status is SUFFICIENT


def test_a_cut_outside_the_record_is_refused(recorded):
    report = assess(recorded, fix, cut=9)
    assert report.status is UNKNOWN and "outside the 2 recorded turn(s)" in report.reasons[0]


def test_a_run_with_no_record_cannot_be_replayed(tmp_path):
    with pytest.raises(ValueError, match="No model turn was recorded"):
        asyncio.run(
            assess_replay_repair(
                tmp_path,
                "t1",
                runner=None,
                live_model=live,
                gate=gate,
                intervene=fix,
                cut=1,
                fidelity=good_fidelity(),
            )
        )


def test_the_turn_that_made_a_call_is_found(recorded):
    _root, turns = recorded
    assert turn_of_call(turns, "c1") == 1 and turn_of_call(turns, "nope") is None


def test_a_restoration_puts_back_a_chosen_version_of_a_path(tmp_path):
    store = ArtifactStore(tmp_path / "ws")
    store.write_text("a.txt", "good", manifest={"run_id": "r"})
    store.write_text("a.txt", "BAD", manifest={"run_id": "r"})
    change = restoration_from(
        tmp_path / "ws",
        StateRepair(path="a.txt", replaced_sequence=2, with_sequence=1),
        workspace_of,
    )
    change(tmp_path)
    latest = ArtifactStore(tmp_path / "ws").history("a.txt")[-1]
    assert ArtifactStore(tmp_path / "ws").read_bytes(latest.sha256) == b"good"
    with pytest.raises(ValueError, match="no version with sequence 9"):
        restoration_from(
            tmp_path / "ws",
            StateRepair(path="a.txt", replaced_sequence=2, with_sequence=9),
            workspace_of,
        )
