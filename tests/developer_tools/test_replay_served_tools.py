import argparse
import asyncio

import pytest

from nailong_agent_sdk.agent.model import ScriptedModel
from nailong_agent_sdk.agent.model_recording import context_from_body
from nailong_agent_sdk.agent.model_replay import (
    CutPointModel,
    FidelityReport,
    ServedCall,
    load_recorded_run,
    served_calls_before,
)
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools import cli as cli_module
from nailong_agent_sdk.developer_tools.replay_repair import (
    ReplayPlan,
    RestoreArtifact,
    assess_replay_repair,
    materialize_workspace,
)
from nailong_agent_sdk.developer_tools.state_repair import RepairStatus
from nailong_agent_sdk.foundations.contracts import (
    ToolCall,
    ToolDefinition,
    ToolExecutionResult,
)
from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from nailong_agent_sdk.tools.tools import ToolInvocationContext
from tests.agent.test_model_recording import AGENT, options, recorded_run
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport
from tests.support.developer_tool_runs import cli
from tests.support.tools import invocation, tool_def

FINAL = {"type": "final", "output": {"status": "live"}}


def workspace_of(root):
    return root / "service" / "workspaces" / "t1"


def gate(state):
    return state.get("ok.txt") == b"yes"


def fix(root):
    RestoreArtifact(workspace_of, "ok.txt", b"yes")(root)


def fidelity():
    return FidelityReport(
        run_id="t1",
        turns=2,
        repeats=5,
        matches=10,
        rate=1.0,
        lower=0.9,
        upper=1.0,
        threshold=0.5,
        passed=True,
        summary="measured",
    )


class Spy:
    def __init__(self, inner, seen):
        self.inner, self.seen = inner, seen

    @property
    def enforces_authorization(self):
        return getattr(self.inner, "enforces_authorization", False)

    @property
    def authorizer(self):
        return self.inner.authorizer

    async def execute(self, tool, context):
        self.seen.append(tool.name)
        return await self.inner.execute(tool, context)


def real_runner(seen):
    async def runner(model, root):
        services = AgentRuntimeServices.open(root / "service")
        agent_runner = AgentTaskRunner(services, transport=ScriptedChatTransport([]))
        try:
            await agent_runner.run(
                AGENT,
                task(),
                options(record_model_turns=False),
                model=model,
                tool_executor_wrapper=lambda inner: model.wrap_executor(Spy(inner, seen)),
            )
        finally:
            services.telemetry.close()
        return workspace_of(root)

    return runner


@pytest.fixture
def recorded(tmp_path):
    _result, services = recorded_run(tmp_path / "original")
    return services.run_root, services.run_root / "workspaces" / "t1"


def assess(recorded, seen, *, served=True, **extra):
    run_root, workspace = recorded
    return asyncio.run(
        assess_replay_repair(
            run_root,
            "t1",
            runner=real_runner(seen),
            live_model=lambda: ScriptedModel([FINAL] * 3),
            gate=gate,
            intervene=fix,
            cut=2,
            fidelity=fidelity(),
            repeats=4,
            source_workspace=workspace if served else None,
            workspace_of=workspace_of if served else None,
            **extra,
        )
    )


def test_tool_results_before_the_cut_come_from_the_journal_and_the_tools_do_not_run(
    recorded, tmp_path
):
    seen = []
    report = assess(recorded, seen, scratch=tmp_path)
    assert report.status is RepairStatus.SUFFICIENT and report.tools_served
    assert seen == []
    assert report.control.diverged == 0 and report.treated.diverged == 0


def test_without_the_source_workspace_the_tools_run_again_and_the_report_says_so(
    recorded, tmp_path
):
    seen = []
    report = assess(recorded, seen, served=False, scratch=tmp_path)
    assert not report.tools_served and seen.count("write_draft") == 8
    assert "ran again" in report.notes[0]


def test_the_workspace_at_the_cut_holds_what_the_run_had_written_by_then(recorded, tmp_path):
    run_root, workspace = recorded
    written = materialize_workspace(workspace, tmp_path / "target", "t1", frozenset({"c1"}))
    store = ArtifactStore(tmp_path / "target")
    latest = store.history("out.txt")[-1]
    assert written == 1 and store.read_bytes(latest.sha256) == b"drafted"
    assert latest.manifest["tool_call_id"] == "c1"
    assert materialize_workspace(workspace, tmp_path / "empty", "t1", frozenset({"zz"})) == 0


def test_only_the_versions_the_named_calls_wrote_are_rebuilt(tmp_path):
    source = ArtifactStore(tmp_path / "source")
    for name, call in (("a.txt", "c1"), ("b.txt", "c2"), ("a.txt", "c3")):
        source.write_text(
            name, f"from {call}", manifest={"agent_run_id": "t1", "tool_call_id": call}
        )
    source.write_text("c.txt", "other run", manifest={"agent_run_id": "t9", "tool_call_id": "c1"})
    written = materialize_workspace(
        tmp_path / "source", tmp_path / "t", "t1", frozenset({"c1", "c2"})
    )
    target = ArtifactStore(tmp_path / "t")
    assert written == 2 and sorted(target.paths()) == ["a.txt", "b.txt"]


def test_a_journal_that_does_not_match_the_recorded_turns_is_not_served_from(recorded):
    run_root, _workspace = recorded
    turns = load_recorded_run(run_root, "t1")
    calls, reason = served_calls_before(run_root, "t1", turns, 2)
    assert reason is None and [item.name for item in calls] == ["write_draft"]
    assert served_calls_before(run_root, "other-run", turns, 2)[1] is not None
    assert served_calls_before(run_root, "t1", turns, 1) == ([], None)
    for path in (run_root / ".agent-tool-results").glob("result-1.json"):
        path.write_text(path.read_text().replace('"write_draft"', '"write_other"'))
    calls, reason = served_calls_before(run_root, "t1", turns, 2)
    assert calls is None and "was changed after it was recorded" in reason
    for path in (run_root / ".agent-tool-results").rglob("*.hashes"):
        path.unlink()
    calls, reason = served_calls_before(run_root, "t1", turns, 2)
    assert calls is None and "not the calls the recorded turns made" in reason


class Inner:
    def __init__(self):
        self.ran = []

    async def execute(self, tool, context):
        self.ran.append(tool.name)
        return ToolExecutionResult(status="succeeded", output={"ran": True})


def served(recorded, calls, cut=2):
    run_root, _workspace = recorded
    turns = load_recorded_run(run_root, "t1")
    return CutPointModel(turns, ScriptedModel([FINAL] * 3), cut, calls=calls)


def test_a_call_before_the_cut_gets_the_journaled_result_and_is_not_run(recorded):
    call = ServedCall(
        "write_draft",
        {"path": "out.txt"},
        ToolExecutionResult(status="succeeded", output={"journaled": True}),
    )
    model = served(recorded, [call])
    inner = Inner()
    executor = model.wrap_executor(inner)
    result = arun(
        executor.execute(tool_def("write_draft"), invocation("write_draft", {"path": "out.txt"}))
    )
    assert result.output == {"journaled": True} and inner.ran == []


def test_a_call_before_the_cut_with_no_journaled_match_ends_the_replay_as_diverged(recorded):
    model = served(recorded, [])
    executor = model.wrap_executor(Inner())
    with pytest.raises(AgentSdkError) as caught:
        arun(executor.execute(tool_def("write_draft"), invocation("write_draft", {"path": "x"})))
    assert caught.value.code == "REPLAY_TOOL_DRIFT" and model.tool_divergence is caught.value
    assert model.divergence is caught.value


def test_a_declaration_still_runs_because_it_changes_the_executors_own_state(recorded):
    inner = Inner()
    executor = served(recorded, []).wrap_executor(inner)
    arun(executor.execute(tool_def("declare_decision"), invocation("declare_decision", {})))
    assert inner.ran == ["declare_decision"]


def test_after_the_cut_the_tools_run(recorded):
    model = served(recorded, [])
    turns = load_recorded_run(recorded[0], "t1")
    arun(model.next_turn(context_from_body(turns[0].request)))
    arun(model.next_turn(context_from_body(turns[1].request)))
    inner = Inner()
    executor = model.wrap_executor(inner)
    arun(executor.execute(tool_def("write_draft"), invocation("write_draft", {"path": "x"})))
    assert inner.ran == ["write_draft"] and model.left_record


def test_without_journaled_calls_the_executor_is_not_wrapped(recorded):
    inner = Inner()
    assert served(recorded, None).wrap_executor(inner) is inner


def test_the_command_runs_a_plan_measures_fidelity_and_replays(recorded, monkeypatch, tmp_path):
    run_root, workspace = recorded
    seen = []
    plan = ReplayPlan(
        runner=real_runner(seen),
        live_model=lambda: ScriptedModel([FINAL] * 40),
        gate=gate,
        workspace_of=workspace_of,
        intervene=fix,
    )
    monkeypatch.setattr(cli_module, "_load_plan", lambda spec: plan)
    arguments = argparse.Namespace(
        run_root=run_root,
        run_id="t1",
        plan="x:y",
        cut=None,
        cut_before_call="c1",
        source_workspace=workspace,
        repeats=3,
        fidelity_repeats=1,
        fidelity_threshold=0.1,
        allow_effects=False,
    )
    result = asyncio.run(cli_module._assess_replay_repair(arguments))
    assert result["fidelity"]["turns"] == 2 and result["fidelity"]["passed"] is False
    assert result["replay"]["cut"] == 1 and result["replay"]["status"] == "unknown"
    assert "fidelity was not established" in result["replay"]["reasons"][0]


def test_a_plan_that_cannot_be_loaded_is_reported_by_name(tmp_path):
    base = ("assess-replay-repair", tmp_path, "t1", "--cut", "1")
    missing = cli(*base, "--plan", "no_such_module_here:plan")
    malformed = cli(*base, "--plan", "plain")
    assert missing.returncode == 3 and "cannot be loaded" in missing.stderr
    assert malformed.returncode == 3 and "MODULE:ATTRIBUTE" in malformed.stderr
    assert ToolCall and ToolDefinition and ToolInvocationContext
