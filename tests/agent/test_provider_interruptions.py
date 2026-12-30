import pytest

from nailong_agent_sdk.agent.anthropic_messages.messages import _content_blocks
from nailong_agent_sdk.agent.openai_compatible import (
    HttpxStreamingJsonTransport,
    OpenAICompatibleAgentModel,
)
from nailong_agent_sdk.agent.openai_compatible.transport import stated_provider_error
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.foundations.errors import (
    AgentSdkError,
    InvalidModelOutputError,
    TransientProviderError,
)
from tests.support.agents import arun, definition
from tests.support.chat_provider import ScriptedChatTransport, chat, final_chat
from tests.support.model_context import model_context
from tests.support.openai_provider import endpoint, run_agent

CUT = chat(
    content='{"type":"final","output":{"status":"comp',
    finish="length",
    usage={"prompt_tokens": 50, "completion_tokens": 9, "total_tokens": 59},
)
USAGE = {"input_tokens": 4, "output_tokens": 5}


def model_for(body):
    return OpenAICompatibleAgentModel(
        endpoint("http://127.0.0.1:9/v1"),
        provider="fake",
        model="fake-1",
        transport=ScriptedChatTransport([body]),
    )


def failure_of(body):
    with pytest.raises(AgentSdkError) as raised:
        arun(model_for(body).next_turn(model_context()))
    return raised.value


def test_a_reply_cut_at_the_length_limit_is_asked_for_again():
    transport = ScriptedChatTransport([CUT, final_chat()])
    result = run_agent("http://127.0.0.1:9/v1", definition(), transport)
    assert result.status is AgentRunStatus.COMPLETED and len(transport.requests) == 2


def test_a_cut_reply_says_what_it_cost():
    error = failure_of(CUT)
    assert isinstance(error, InvalidModelOutputError)
    assert error.code == "OPENAI_COMPATIBLE_RESPONSE_TRUNCATED"
    assert (error.usage.input_tokens, error.usage.output_tokens) == (50, 9)


@pytest.mark.parametrize("code", [408, 409, 429, 500, 503, "529"])
def test_a_temporary_status_in_the_body_is_temporary(code):
    error = failure_of({"error": {"message": "try later", "code": code}})
    assert isinstance(error, TransientProviderError) and "try later" in error.message


@pytest.mark.parametrize("code", [400, 401, 404, "invalid_request_error", None])
def test_any_other_status_in_the_body_is_final(code):
    error = failure_of({"error": {"message": "bad", "code": code}})
    assert not isinstance(error, TransientProviderError)


def test_an_error_that_is_plain_text_is_final():
    error = stated_provider_error("CODE", "message", "went wrong")
    assert type(error) is AgentSdkError


@pytest.mark.parametrize(
    ("kind", "temporary"), [("overloaded_error", True), ("invalid_request_error", False)]
)
def test_an_anthropic_error_body_is_sorted_by_its_type(kind, temporary):
    with pytest.raises(AgentSdkError) as raised:
        _content_blocks({"type": "error", "error": {"type": kind, "message": "m"}})
    assert isinstance(raised.value, TransientProviderError) is temporary


@pytest.mark.parametrize(
    ("reason", "asked_again"), [("max_tokens", True), ("model_context_window_exceeded", False)]
)
def test_an_anthropic_reply_cut_by_the_token_limit_is_asked_for_again(reason, asked_again):
    body = {"content": [{"type": "text", "text": "{"}], "stop_reason": reason, "usage": USAGE}
    with pytest.raises(AgentSdkError) as raised:
        _content_blocks(body)
    assert raised.value.code == "ANTHROPIC_MESSAGES_RESPONSE_TRUNCATED"
    assert isinstance(raised.value, InvalidModelOutputError) is asked_again


@pytest.mark.parametrize("status", [408, 409])
def test_a_timeout_or_conflict_status_is_temporary(server, status):
    url, state = server
    state["script"] = [{"status": status, "body": {"error": {"message": "again"}}}]
    with pytest.raises(TransientProviderError):
        arun(streaming(url))


def test_an_overloaded_provider_in_the_middle_of_a_stream_is_temporary(server):
    url, state = server
    start = {"choices": [{"delta": {"content": "{"}}]}
    state["script"] = [{"sse": [start, {"error": {"message": "overloaded", "code": 503}}]}]
    with pytest.raises(TransientProviderError, match="in the middle of the stream: overloaded"):
        arun(streaming(url))


async def streaming(url):
    async def ignore(_event):
        return None

    model = OpenAICompatibleAgentModel(
        endpoint(url),
        provider="fake",
        model="fake-1",
        streaming_transport=HttpxStreamingJsonTransport(),
    )
    return await model.stream_turn(model_context(), ignore)
