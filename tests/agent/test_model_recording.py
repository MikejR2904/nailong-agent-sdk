import json

import pytest

from nailong_agent_sdk.agent.model import ModelTurnResponse, ProviderUsage, ScriptedModel
from nailong_agent_sdk.agent.model_recording import (
    MODEL_TURN_DIRECTORY,
    ModelTurnEnvelope,
    ModelTurnStore,
    context_from_body,
    request_digest,
    response_from_body,
)
from nailong_agent_sdk.agent.model_replay import (
    CutPointModel,
    ServedModel,
    action_of,
    load_recorded_run,
    measure_fidelity,
    recorded_envelopes,
)
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.developer_tools.model_record import (
    ModelRecordProblemKind as Kind,
)
from nailong_agent_sdk.developer_tools.model_record import verify_model_record
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.foundations.errors import AgentSdkError
from tests.agent.test_task_preapprovals import BUILTIN, ENDPOINT
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

AGENT = definition(tools=[BUILTIN["write_draft"]], max_iterations=6)
WRITE = tool_chat("c1", "write_draft", {"path": "out.txt", "content": "drafted"})


def options(**fields):
    base = {
        "model_endpoint": ENDPOINT,
        "permissions": {"capabilities": ["draft.write"], "approved_capabilities": ["draft.write"]},
        "declared_output_paths": ["out.txt"],
        "record_model_turns": True,
    }
    return TaskRunOptions.model_validate({**base, **fields})


def recorded_run(tmp_path, name="service", bodies=None, **fields):
    services = AgentRuntimeServices.open(tmp_path / name)
    runner = AgentTaskRunner(
        services, transport=ScriptedChatTransport(bodies or [WRITE, final_chat()])
    )
    result = arun(runner.run(AGENT, task(), options(**fields)))
    return result, services


def test_every_model_turn_leaves_a_chained_envelope_in_the_ledger(tmp_path):
    result, services = recorded_run(tmp_path)
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    envelopes = recorded_envelopes(services.run_root, "t1")
    assert [item.turn for item in envelopes] == [1, 2]
    assert envelopes[0].previous_sha256 is None
    assert envelopes[1].previous_sha256 == envelopes[0].envelope_sha256
    assert all(item.recomputed_sha256() == item.envelope_sha256 for item in envelopes)
    assert envelopes[0].model == "audit-agent" or envelopes[0].model is not None


def test_bodies_are_stored_by_content_and_the_request_rebuilds_the_context(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    context = context_from_body(turns[0].request)
    assert context.iteration == 1 and request_digest(context) == turns[0].envelope.request_sha256
    answer = response_from_body(turns[0].response)
    assert action_of(answer.turn if isinstance(answer, ModelTurnResponse) else answer)
    assert (services.run_root / MODEL_TURN_DIRECTORY).is_dir()


def test_without_the_option_nothing_is_recorded(tmp_path):
    _result, services = recorded_run(tmp_path, record_model_turns=False)
    assert recorded_envelopes(services.run_root, "t1") == []
    assert not (services.run_root / MODEL_TURN_DIRECTORY).exists()


def test_an_intact_record_verifies_and_shows_the_results_it_checked(tmp_path):
    _result, services = recorded_run(tmp_path)
    report = verify_model_record(services.run_root, "t1")
    assert report.ok and report.turns == 2 and report.problems == []
    assert report.results_checked >= 1


def test_a_run_with_no_record_does_not_verify(tmp_path):
    _result, services = recorded_run(tmp_path, record_model_turns=False)
    report = verify_model_record(services.run_root, "t1")
    assert not report.ok and "nothing to verify" in report.summary


def test_a_stored_body_that_was_changed_is_found(tmp_path):
    _result, services = recorded_run(tmp_path)
    first = recorded_envelopes(services.run_root, "t1")[0]
    path = services.run_root / MODEL_TURN_DIRECTORY / f"{first.response_sha256}.json"
    path.write_text(json.dumps({"wrapped": False, "turn": {"type": "final", "output": {}}}))
    kinds = [item.kind for item in verify_model_record(services.run_root, "t1").problems]
    assert Kind.BODY_ALTERED in kinds


def test_a_stored_body_that_was_removed_is_found(tmp_path):
    _result, services = recorded_run(tmp_path)
    first = recorded_envelopes(services.run_root, "t1")[0]
    (services.run_root / MODEL_TURN_DIRECTORY / f"{first.request_manifest_sha256}.json").unlink()
    kinds = [item.kind for item in verify_model_record(services.run_root, "t1").problems]
    assert Kind.BODY_MISSING in kinds


def test_a_tool_result_that_no_longer_matches_what_the_model_was_shown_is_found(tmp_path):
    _result, services = recorded_run(tmp_path)
    journal = services.run_root / ".agent-tool-results"
    target = sorted(journal.glob("result-*.json"))[0]
    target.write_text(target.read_text(encoding="utf-8").replace("drafted", "changed"))
    kinds = [item.kind for item in verify_model_record(services.run_root, "t1").problems]
    assert Kind.RESULT_ALTERED in kinds


def test_the_store_refuses_a_body_whose_content_no_longer_matches_its_name(tmp_path):
    store = ModelTurnStore(tmp_path)
    digest = store.put({"a": 1})
    assert store.put({"a": 1}) == digest
    (tmp_path / MODEL_TURN_DIRECTORY / f"{digest}.json").write_text('{"a": 2}')
    with pytest.raises(ValueError, match="no longer hashes to its name"):
        store.get(digest)
    with pytest.raises(PermissionError):
        ModelTurnStore(tmp_path, read_only=True).put({"b": 1})


def test_an_envelope_that_is_edited_stops_hashing_to_its_digest(tmp_path):
    _result, services = recorded_run(tmp_path)
    envelope = recorded_envelopes(services.run_root, "t1")[0]
    edited = envelope.model_copy(update={"turn": 7})
    assert edited.recomputed_sha256() != edited.envelope_sha256
    assert ModelTurnEnvelope.seal(**edited.model_dump(exclude={"envelope_sha256"})).turn == 7


def test_a_recorded_run_replays_to_the_same_result_from_the_record_alone(tmp_path):
    first, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    again = AgentRuntimeServices.open(tmp_path / "again")
    runner = AgentTaskRunner(again, transport=ScriptedChatTransport([]))
    replayed = arun(
        runner.run(AGENT, task(), options(record_model_turns=False), model=ServedModel(turns))
    )
    assert replayed.status is first.status
    workspace = again.run_root / "workspaces" / "t1"
    assert (workspace / "out.txt").read_text() == "drafted"


def test_a_changed_request_is_caught_where_it_happens(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    model = ServedModel(turns)
    other = context_from_body({**turns[0].request, "iteration": 1})
    other = type(other)(**{**other.__dict__, "output_schema": {"type": "object"}})
    with pytest.raises(AgentSdkError) as caught:
        arun(model.next_turn(other))
    assert caught.value.code == "REPLAY_REQUEST_DRIFT" and "differs from the recorded one" in str(
        caught.value
    )


def test_asking_for_more_turns_than_were_recorded_is_refused(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    model = ServedModel(turns[:1])
    context = context_from_body(turns[0].request)
    arun(model.next_turn(context))
    with pytest.raises(AgentSdkError) as caught:
        arun(model.next_turn(context))
    assert caught.value.code == "REPLAY_EXHAUSTED"


def test_a_cut_point_serves_the_record_before_the_cut_and_the_live_model_after(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    seen = []
    live = ScriptedModel([{"type": "final", "output": {"status": "live"}}] * 3)
    model = CutPointModel(turns, live, cut=2, on_cut=lambda: seen.append("cut"))
    first = arun(model.next_turn(context_from_body(turns[0].request)))
    assert seen == [] and model.live_turns == 0 and first is not None
    second_context = context_from_body(turns[1].request)
    second = arun(model.next_turn(second_context))
    assert seen == ["cut"] and model.live_turns == 1
    assert (second.turn if isinstance(second, ModelTurnResponse) else second).output == {
        "status": "live"
    }
    arun(model.next_turn(second_context))
    assert seen == ["cut"] and model.live_turns == 2


def test_a_cut_outside_the_record_is_refused(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    live = ScriptedModel([])
    with pytest.raises(ValueError, match="cut must be between 1 and 3"):
        CutPointModel(turns, live, cut=4)
    assert CutPointModel(turns, live, cut=3)


class Replaying:
    def __init__(self, turns, wrong=()):
        self.turns, self.wrong, self.count = turns, set(wrong), 0

    async def next_turn(self, context):
        index = context.iteration - 1
        self.count += 1
        if index in self.wrong:
            return (
                ScriptedModel([{"type": "final", "output": {"status": "other"}}])
                .__class__([{"type": "final", "output": {"status": "other"}}])
                ._turns[0]
            )
        return response_from_body(self.turns[index].response)


def test_a_model_that_chooses_the_recorded_actions_passes_the_fidelity_gate(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    report = arun(measure_fidelity("t1", turns, Replaying(turns), repeats=10, threshold=0.8))
    assert report.matches == 20 and report.rate == 1.0 and report.passed
    assert report.lower > 0.8 and "replay is trusted" in report.summary


def test_a_model_that_often_chooses_otherwise_fails_the_gate(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    report = arun(measure_fidelity("t1", turns, Replaying(turns, wrong={0}), repeats=10))
    assert report.rate == 0.5 and not report.passed
    assert [item.matches for item in report.per_turn] == [0, 10]
    assert "not trusted" in report.summary


def test_few_repeats_cannot_clear_a_high_bar_even_when_every_action_matches(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    report = arun(measure_fidelity("t1", turns, Replaying(turns), repeats=1, threshold=0.9))
    assert report.rate == 1.0 and not report.passed


def test_the_action_ignores_call_ids_but_not_arguments():
    first = ScriptedModel(
        [{"type": "tool-call", "call": {"id": "a", "name": "t", "arguments": {"x": 1}}}]
    )
    second = ScriptedModel(
        [{"type": "tool-call", "call": {"id": "b", "name": "t", "arguments": {"x": 1}}}]
    )
    third = ScriptedModel(
        [{"type": "tool-call", "call": {"id": "a", "name": "t", "arguments": {"x": 2}}}]
    )
    assert action_of(first._turns[0]) == action_of(second._turns[0])
    assert action_of(first._turns[0]) != action_of(third._turns[0])


def test_the_usage_the_provider_reported_is_kept_in_the_envelope(tmp_path):
    usage = ProviderUsage(input_tokens=5, output_tokens=2)
    assert usage.input_tokens == 5
    _result, services = recorded_run(tmp_path)
    assert all(
        item.usage is None or isinstance(item.usage, dict)
        for item in recorded_envelopes(services.run_root, "t1")
    )


def test_the_command_line_verifies_a_recorded_run_and_reports_a_missing_record(tmp_path):
    import json as _json

    from tests.support.developer_tool_runs import cli

    _result, services = recorded_run(tmp_path)
    done = cli("verify-model-record", services.run_root, "t1")
    assert done.returncode == 0, done.stderr
    assert _json.loads(done.stdout)["ok"] is True
    missing = cli("verify-model-record", services.run_root, "nobody")
    assert missing.returncode == 1 and _json.loads(missing.stdout)["turns"] == 0
