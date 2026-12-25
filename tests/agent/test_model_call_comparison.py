import json
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent import run_recording
from nailong_agent_sdk.agent.model_call_comparison import compare_model_calls
from nailong_agent_sdk.agent.model_recording import (
    MODEL_CALL_FAILED_EVENT,
    MODEL_TURN_EVENT,
    ModelCallFailure,
    ModelTurnEnvelope,
)
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.wire_log import WireExchange
from nailong_agent_sdk.starter import Agent, openai_chat
from tests.support.agents import arun
from tests.support.fake_provider import FakeProvider, message, text, tool
from tests.support.gateway_cases import World

REJECTED = (400, {"error": {"message": "response_format json_object is not supported"}})
FINAL = json.dumps({"type": "final", "output": {"status": "complete", "answer": "hello"}})
BUSY = (503, {"error": {"message": "busy"}})


@pytest.fixture
def world(tmp_path):
    made = []

    def build(*answers, **options):
        made.append(World(tmp_path, FakeProvider(*answers), **options))
        return made[-1]

    yield build
    for item in made:
        item.close()


@pytest.mark.parametrize("stream", [False, True])
def test_a_clean_run_with_a_tool_call_agrees_call_by_call(world, stream):
    subject = world(tool("echo", text="hi"), text("done"))
    answer, run_id = subject.run(stream=stream)
    assert answer.ok and answer.text == "done"
    found = subject.finding(run_id)
    assert found.ok and found.standing is None, found.detail
    assert found.detail == "2 of 2 call(s) the gateway passed on are recorded"


@pytest.mark.parametrize("stream", [False, True])
def test_a_clean_run_over_the_messages_api_agrees(world, stream):
    subject = world(message(FINAL), key_header="x-api-key")
    answer, run_id = subject.run("messages", stream=stream)
    found = subject.finding(run_id)
    assert found.ok and found.standing is None, (answer, found.detail)
    assert "1 of 1" in found.detail


def test_a_request_an_adapter_had_to_repeat_is_in_both_records(world):
    subject = world(REJECTED, text("done"))
    model = subject.setup()
    agent = Agent(
        model=model, instructions="Answer.", workspace=subject.root, evidence=subject.profile()
    )
    subject.agents.append(agent)
    answer = arun(agent.run("Say hi"))
    assert answer.ok, answer
    found = subject.finding(answer.result.task_id)
    assert found.ok and found.standing is None and "2 of 2" in found.detail, found.detail


def test_retries_and_a_fallback_model_are_in_both_records(world):
    subject = world(BUSY, BUSY, BUSY, text("done"))
    _, run_id = subject.run(fallbacks=[subject.setup(model="model-b")])
    found = subject.finding(run_id)
    assert found.ok and found.standing is None and "4 of 4" in found.detail, found.detail


def test_a_call_the_provider_failed_is_in_both_records(world):
    subject = world((401, {"error": {"message": "no"}}))
    answer, run_id = subject.run()
    assert not answer.ok
    found = subject.finding(run_id)
    assert found.ok and found.standing is None, found.detail


def test_a_stream_cut_off_half_way_and_tried_again_is_no_alarm(world):
    subject = world("cut", text("done"))
    answer, run_id = subject.run(stream=True)
    assert answer.ok
    found = subject.finding(run_id)
    assert found.ok and found.standing is None and "2 of 2" in found.detail, found.detail
    ended = [item.outcome for item in subject.ledger.entries(subject.origin, run_id)]
    assert ended == [None, "cut-off", None, "answered"]


def test_a_failed_call_that_never_reached_the_gateway_is_noted_and_not_an_alarm(tmp_path):
    failure = ModelCallFailure(
        run_id="run-1",
        turn=1,
        request_sha256="b" * 64,
        request_manifest_sha256="c" * 64,
        wire_exchanges=[WireExchange(request_sha256="a" * 64)],
        error_type="ConnectError",
        message="refused",
        elapsed_seconds=0.1,
    )
    compared = compare_model_calls(
        "run-1", [], [failure], [], run_root=tmp_path, body=lambda digest: None
    )
    assert compared.ok and compared.never_arrived == 1
    assert "1 failed call(s) never reached the gateway" in compared.detail


def test_a_call_the_harness_left_out_is_found(world, monkeypatch):
    original = run_recording.ActiveRecording._emit
    skipped = []

    def forgetful(self, event_type, status, payload, *rest):
        if event_type == MODEL_TURN_EVENT and not skipped:
            skipped.append(payload)
            return None
        return original(self, event_type, status, payload, *rest)

    monkeypatch.setattr(run_recording.ActiveRecording, "_emit", forgetful)
    subject = world(tool("echo", text="hi"), text("done"))
    _, run_id = subject.run()
    found = subject.finding(run_id)
    assert skipped and not found.ok
    assert "1 left out of the record: call 1 at" in found.detail and "1 of 2" in found.detail


def test_a_failed_call_the_harness_left_out_is_found(world, monkeypatch):
    original = run_recording.ActiveRecording._emit

    def forgetful(self, event_type, *rest):
        return None if event_type == MODEL_CALL_FAILED_EVENT else original(self, event_type, *rest)

    monkeypatch.setattr(run_recording.ActiveRecording, "_emit", forgetful)
    subject = world((401, {"error": {"message": "no"}}))
    _, run_id = subject.run()
    found = subject.finding(run_id)
    assert not found.ok and "refused 401" in found.detail


def tampering(monkeypatch, change):
    original = run_recording.ActiveRecording._emit

    def emit(self, event_type, status, payload, *rest):
        if event_type != MODEL_TURN_EVENT:
            return original(self, event_type, status, payload, *rest)
        outcome = None
        for item in change(self, json.loads(json.dumps(payload))):
            outcome = original(self, event_type, status, item, *rest)
        return outcome

    monkeypatch.setattr(run_recording.ActiveRecording, "_emit", emit)


def sealed(payload, **fields):
    merged = {**payload, **fields}
    merged.pop("envelope_sha256")
    return ModelTurnEnvelope.seal(**merged).model_dump(mode="json")


def test_a_call_the_harness_invented_is_found(world, monkeypatch):
    def invent(recording, payload):
        made_up = [{"request_sha256": "a" * 64, "response_sha256": "b" * 64}]
        second = sealed(
            payload,
            turn=payload["turn"] + 1,
            wire_exchanges=made_up,
            previous_sha256=payload["envelope_sha256"],
        )
        return [payload, second]

    tampering(monkeypatch, invent)
    subject = world(text("done"))
    _, run_id = subject.run()
    found = subject.finding(run_id)
    assert not found.ok
    assert "1 recorded but never seen by the gateway: turn 2 (request aaaaaaaaaaaa)" in found.detail


def test_a_turn_that_names_no_request_does_not_pass_for_a_real_one(world, monkeypatch):
    tampering(monkeypatch, lambda recording, payload: [sealed(payload, wire_exchanges=None)])
    subject = world(text("done"))
    _, run_id = subject.run()
    found = subject.finding(run_id)
    assert not found.ok and "names no answered request" in found.detail
    assert "left out of the record" in found.detail


def test_another_reply_digest_is_an_altered_call(world, monkeypatch):
    def change(recording, payload):
        exchanges = payload["wire_exchanges"]
        exchanges[-1]["response_sha256"] = "c" * 64
        return [sealed(payload, wire_exchanges=exchanges)]

    tampering(monkeypatch, change)
    subject = world(text("done"))
    _, run_id = subject.run()
    found = subject.finding(run_id)
    assert not found.ok and "recorded with another reply than the gateway saw" in found.detail


def forge_answer(recording, payload):
    body = recording._bodies.get(payload["response_sha256"])
    body["turn"]["output"]["answer"] = "something the model never said"
    return [sealed(payload, response_sha256=recording._bodies.put(body))]


def test_a_stored_answer_the_model_never_gave_is_found_though_every_digest_is_right(
    world, monkeypatch
):
    tampering(monkeypatch, forge_answer)
    subject = world(text("done"))
    _, run_id = subject.run()
    found = subject.finding(run_id)
    assert not found.ok
    assert "the stored turn does not follow from the reply" in found.detail


def test_a_gateway_that_keeps_no_bodies_says_the_text_was_not_compared(world, monkeypatch):
    tampering(monkeypatch, forge_answer)
    subject = world(text("done"), keep_bodies=False)
    _, run_id = subject.run()
    found = subject.finding(run_id)
    assert found.ok and found.standing == "tolerated"
    assert "1 reply text(s) could not be compared" in found.detail


def test_a_run_from_before_the_gateway_is_told_apart_from_an_invented_one(world):
    subject = world(text("done"))

    from nailong_agent_sdk.starter import Agent

    direct = openai_chat(
        base_url=subject.provider.url, api_key="k", model="model-a", allow_insecure_http=True
    )
    agent = Agent(
        model=direct, instructions="Answer.", services=AgentRuntimeServices.open(subject.root)
    )
    subject.agents.append(agent)
    run_id = arun(agent.run("Say hi")).result.task_id
    assert not subject.finding(run_id).ok
    later = subject.finding(run_id, since_utc=datetime.now(UTC) + timedelta(minutes=1))
    assert later.ok and later.standing == "not-applicable"
    earlier = subject.finding(run_id, since_utc=datetime.now(UTC) - timedelta(hours=1))
    assert not earlier.ok
