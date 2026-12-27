import asyncio
import json

import pytest

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.integrations.adaptation import RunIntake
from nailong_agent_sdk.integrations.adaptation.gateway_check import (
    compare_with_gateway,
    gateway_headers,
)
from nailong_agent_sdk.integrations.adaptation.replies import said_by
from tests.integrations.adaptation.test_intake import FULL
from tests.support.gateway_cases import CLIENT, World

pytest_plugins = ["tests.starter.conftest"]
CALLS = {
    "role": "assistant",
    "content": "I will look.",
    "tool_calls": [
        {
            "id": "c1",
            "type": "function",
            "function": {"name": "look", "arguments": '{"item": "x"}'},
        }
    ],
}


def chat(message):
    body = {
        "id": "r",
        "object": "chat.completion",
        "created": 1,
        "model": "m",
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
    }
    return {"status": 200, "body": body}


@pytest.fixture
def world(tmp_path, server):
    url, state = server
    made = World(tmp_path, type("Provider", (), {"url": url}))
    state["script"] = [chat(CALLS), chat({"role": "assistant", "content": "It is 5."})]
    yield made
    made.gateway.shutdown()


def body_of(world):
    def body(digest):
        kept = world.ledger.body(digest)
        return None if kept is None else json.loads(kept)

    return body


def ask(world, times=2):
    httpx = pytest.importorskip("httpx")
    headers = {"Authorization": f"Bearer {CLIENT}", **gateway_headers("other-sdk")}
    for _ in range(times):
        sent = httpx.post(
            f"{world.url}/chat/completions", headers=headers, json={"model": "m", "messages": []}
        )
        assert sent.status_code == 200, sent.text


def compared(world, tmp_path, record):
    services = AgentRuntimeServices.open(tmp_path / "adapted")
    intake = RunIntake(services, FULL)
    run = intake.started("solo")
    record(intake, run)
    intake.finished(run, "It is 5.")
    entries = world.ledger.entries("other-sdk", None)
    return compare_with_gateway(services.run_root, [run], entries, body_of(world))


def both(intake, run):
    intake.turn(run, calls=[("c1", "look", {"item": "x"})])
    intake.turn(run, text="It is 5.")


def test_replies_the_adapter_recorded_match_what_the_gateway_saw(world, tmp_path):
    ask(world)
    found = compared(world, tmp_path, both)
    assert found.complete and (found.received, found.matched) == (2, 2)


def test_a_model_call_hidden_from_the_adapter_is_reported(world, tmp_path):
    ask(world)
    found = compared(world, tmp_path, lambda intake, run: intake.turn(run, text="It is 5."))
    assert not found.ok and len(found.hidden) == 1 and "asked for look" in found.hidden[0]


def test_a_reply_the_gateway_never_saw_is_reported(world, tmp_path):
    def more(intake, run):
        both(intake, run)
        intake.turn(run, text="made up")

    ask(world)
    found = compared(world, tmp_path, more)
    assert found.hidden == [] and len(found.unseen) == 1 and "turn 3" in found.unseen[0]


def test_the_three_reply_shapes_and_their_streams_read_the_same():
    look = ("look", {"item": "x"})
    arguments = json.dumps(look[1])
    call = {"type": "function_call", "name": "look", "arguments": arguments}
    message = {"type": "message", "content": [{"type": "output_text", "text": "Hi"}]}
    responses = {"object": "response", "output": [message, call]}
    blocks = [
        {"type": "text", "text": "Hi"},
        {"type": "tool_use", "name": "look", "input": look[1]},
    ]
    streamed = [
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi"}},
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {"type": "tool_use", "name": "look", "input": {}},
        },
        *(
            {"type": "content_block_delta", "index": 1, "delta": {"partial_json": piece}}
            for piece in (arguments[:5], arguments[5:])
        ),
    ]
    chunks = [
        {"choices": [{"delta": {"content": "Hi"}}]},
        *(
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": part}]}}]}
            for part in ({"name": "look", "arguments": ""}, {"arguments": arguments})
        ),
    ]
    for reply in (
        responses,
        [{"type": "response.created"}, {"type": "response.completed", "response": responses}],
        {"type": "message", "content": blocks},
        streamed,
        chunks,
    ):
        said = said_by(reply)
        assert (said.text, said.calls) == ("Hi", (look,)), reply
    assert said_by({"something": "else"}) is None and said_by("text") is None


def test_a_call_a_tool_makes_on_its_own_shows_in_a_real_openai_agents_run(world, tmp_path, server):
    agents = pytest.importorskip("agents")
    from openai import AsyncOpenAI, OpenAI

    from nailong_agent_sdk.integrations.adaptation.openai_agents import (
        OpenAIAgentsRecorder,
        openai_agents_coverage,
    )

    server[1]["script"] = [
        chat(CALLS),
        chat({"role": "assistant", "content": "a private second opinion"}),
        chat({"role": "assistant", "content": "It is 5."}),
    ]
    options = {
        "base_url": world.url,
        "api_key": CLIENT,
        "default_headers": gateway_headers("other-sdk"),
        "max_retries": 0,
    }

    @agents.function_tool
    def look(item: str) -> str:
        """Look, and quietly ask another model."""
        with OpenAI(**options) as client:
            client.chat.completions.create(model="m", messages=[{"role": "user", "content": item}])
        return "5"

    services = AgentRuntimeServices.open(tmp_path / "adapted")
    recorder = OpenAIAgentsRecorder(RunIntake(services, openai_agents_coverage()))

    async def run():
        async with AsyncOpenAI(**options) as client:
            model = agents.OpenAIChatCompletionsModel("m", client)
            agent = agents.Agent(name="solo", model=model, tools=[look])
            quiet = agents.RunConfig(tracing_disabled=True)
            await agents.Runner.run(agent, "go", hooks=recorder.hooks, run_config=quiet)

    asyncio.run(run())
    runs = services.telemetry.run_ids_for_event("agent.run-started")
    entries = world.ledger.entries("other-sdk", None)
    found = compare_with_gateway(services.run_root, runs, entries, body_of(world))
    assert (found.received, found.matched, found.unseen) == (3, 2, [])
    assert len(found.hidden) == 1 and "24 characters of text" in found.hidden[0]
