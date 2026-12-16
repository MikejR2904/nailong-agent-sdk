from nailong_agent_sdk.agent.anthropic_messages.messages import _usage as anthropic_usage
from nailong_agent_sdk.agent.model import ProviderUsage
from nailong_agent_sdk.agent.openai_compatible.chat import (
    _ChatStreamAccumulator,
    _provider_usage,
)
from tests.agent.test_trace_propagation import UsageModel, run_agent, spans_of
from tests.support.agents import final, tool_call


def test_an_openai_style_response_reports_the_model_that_answered_and_why_it_stopped():
    found = _provider_usage(
        {
            "id": "chatcmpl-9",
            "model": "gpt-served-2026-11",
            "choices": [{"finish_reason": "tool_calls", "message": {}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3},
        }
    )
    assert found.response_model == "gpt-served-2026-11" and found.finish_reason == "tool_calls"
    assert found.input_tokens == 12 and found.request_id == "chatcmpl-9"


def test_a_response_that_names_neither_leaves_both_empty():
    found = _provider_usage({"usage": {"prompt_tokens": 1}, "choices": []})
    assert found.response_model is None and found.finish_reason is None


def test_an_anthropic_response_reports_its_model_and_stop_reason():
    found = anthropic_usage(
        {
            "id": "msg_1",
            "model": "claude-served",
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 5, "output_tokens": 2},
        }
    )
    assert found.response_model == "claude-served" and found.finish_reason == "end_turn"


def test_a_streamed_response_keeps_the_model_and_the_finish_reason():
    accumulator = _ChatStreamAccumulator()
    accumulator.consume(
        {"id": "r1", "model": "streamed-model", "choices": [{"delta": {"content": "{}"}}]}
    )
    accumulator.consume({"choices": [{"delta": {}, "finish_reason": "stop"}]})
    response = accumulator.finalize()
    assert response["model"] == "streamed-model"
    assert _provider_usage({**response, "usage": {"prompt_tokens": 1}}).finish_reason == "stop"


def test_the_chat_span_carries_the_response_model_the_finish_reasons_and_the_extra_counters(
    tmp_path,
):
    usage = ProviderUsage(
        input_tokens=120,
        output_tokens=30,
        cached_input_tokens=100,
        reasoning_tokens=7,
        request_id="req-1",
        response_model="fake-1-2026",
        finish_reason="stop",
    )
    result, _, _ = run_agent(tmp_path, model=UsageModel(usage))
    (model_span,) = spans_of(result, "model-turn")
    attributes = model_span["attributes"]
    assert attributes["gen_ai.response.model"] == "fake-1-2026"
    assert attributes["gen_ai.response.finish_reasons"] == ["stop"]
    assert attributes["nailong.usage.reasoning_tokens"] == 7
    assert attributes["nailong.usage.cached_input_tokens"] == 100


def test_a_span_leaves_out_what_the_provider_did_not_say(tmp_path):
    result, _, _ = run_agent(tmp_path, model=UsageModel(ProviderUsage(input_tokens=5)))
    (model_span,) = spans_of(result, "model-turn")
    for name in (
        "gen_ai.response.model",
        "gen_ai.response.finish_reasons",
        "nailong.usage.reasoning_tokens",
        "nailong.usage.cached_input_tokens",
    ):
        assert name not in model_span["attributes"]


def test_the_tool_span_says_the_tool_is_a_function_the_application_runs(tmp_path):
    result, _, _ = run_agent(tmp_path, [tool_call("c1", "echo", {"q": 1}), final()])
    (tool_span,) = spans_of(result, "tool")
    assert tool_span["attributes"]["gen_ai.tool.type"] == "function"
