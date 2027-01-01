import json
from types import SimpleNamespace
from typing import TypedDict

import pytest

pytest.importorskip("langchain_core")
pytest.importorskip("langgraph")

from langchain_core.language_models.fake_chat_models import FakeListChatModel  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from langchain_core.outputs import ChatGeneration, LLMResult  # noqa: E402
from langchain_core.runnables import RunnableLambda  # noqa: E402
from langchain_core.tools import tool  # noqa: E402
from langgraph.graph import END, START, StateGraph  # noqa: E402

from nailong_agent_sdk.developer_tools import check_prov, export_prov, judge_trace, run_trace  # noqa: E402
from nailong_agent_sdk.integrations import FrameworkObserver, llm_result_attributes  # noqa: E402
from nailong_agent_sdk.integrations.observer import (  # noqa: E402
    FRAMEWORK_COMPLETED_EVENT,
    FRAMEWORK_FAILED_EVENT,
    FRAMEWORK_STARTED_EVENT,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore  # noqa: E402

RUN = "lc-run-1"


class Span:
    def __init__(self, name, parent, attributes):
        self.name, self.parent, self.attributes, self.ended = name, parent, dict(attributes), False
        self.trace_id, self.span_id = 0xAB << 100, 0x1000 + id(self) % 0xFFF

    def set_attribute(self, key, value):
        self.attributes[key] = value

    def end(self):
        self.ended = True

    def get_span_context(self):
        return SimpleNamespace(is_valid=True, trace_id=self.trace_id, span_id=self.span_id)


class Tracer:
    def __init__(self):
        self.spans = []

    def start_span(self, name, context=None, attributes=None):
        span = Span(name, context, attributes or {})
        self.spans.append(span)
        return span


def watched(tmp_path, **fields):
    store = TelemetryStore(tmp_path)
    tracer = Tracer()
    observer = FrameworkObserver(
        store, RUN, framework="langchain", tracer=tracer, context_for=lambda span: span, **fields
    )
    return store, tracer, observer


def events(store, *kinds):
    return [e for e in store.iter_events(RUN) if not kinds or e.event_type in kinds]


@tool
def add(x: int, y: int) -> int:
    """Add two numbers."""
    return x + y


@tool
def explode(x: int) -> int:
    """Always fails."""
    raise RuntimeError("boom")


def test_a_tool_call_is_recorded_before_and_after_with_digests_not_text(tmp_path):
    store, tracer, observer = watched(tmp_path)
    handler = observer.callback_handler()
    assert add.invoke({"x": 2, "y": 3}, config={"callbacks": [handler]}) == 5
    started, done = (
        events(store, FRAMEWORK_STARTED_EVENT)[0],
        events(store, FRAMEWORK_COMPLETED_EVENT)[0],
    )
    assert started.sequence < done.sequence and started.payload["name"] == "add"
    assert done.payload["kind"] == "tool" and done.payload["output_chars"] == 1
    assert len(done.payload["input_sha256"]) == 64 and "output_excerpt" not in done.payload
    assert "2" not in json.dumps(
        {
            k: v
            for k, v in done.payload.items()
            if "sha" not in k
            and k != "framework_run_id"
            and k != "started_at_utc"
            and k != "duration_ms"
        }
    )
    (span,) = tracer.spans
    assert span.name == "execute_tool add" and span.ended
    assert (
        span.attributes["gen_ai.tool.name"] == "add"
        and span.attributes["gen_ai.tool.type"] == "function"
    )
    assert (
        store.chain_break(RUN) is None and observer.failures == [] and observer.unfinished() == []
    )


def test_excerpts_are_kept_only_when_asked_for(tmp_path):
    store, _tracer, observer = watched(tmp_path, excerpt_chars=40)
    add.invoke({"x": 20, "y": 22}, config={"callbacks": [observer.callback_handler()]})
    done = events(store, FRAMEWORK_COMPLETED_EVENT)[0]
    began = events(store, FRAMEWORK_STARTED_EVENT)[0]
    assert done.payload["output_excerpt"] == "42" and "20" in began.payload["input_excerpt"]
    with pytest.raises(ValueError, match="not be negative"):
        FrameworkObserver(store, RUN, excerpt_chars=-1)


def test_a_failing_tool_is_recorded_as_failed_and_its_span_carries_the_error(tmp_path):
    store, tracer, observer = watched(tmp_path)
    with pytest.raises(RuntimeError, match="boom"):
        explode.invoke({"x": 1}, config={"callbacks": [observer.callback_handler()]})
    (failure,) = events(store, FRAMEWORK_FAILED_EVENT)
    assert failure.payload["error_type"] == "RuntimeError" and failure.severity.value == "error"
    assert tracer.spans[0].attributes["error.type"] == "RuntimeError" and tracer.spans[0].ended


def test_a_model_call_records_what_the_provider_reported(tmp_path):
    store, tracer, observer = watched(tmp_path)
    model = FakeListChatModel(responses=["hello there"])
    reply = model.invoke("say hi", config={"callbacks": [observer.callback_handler()]})
    assert reply.content == "hello there"
    done = events(store, FRAMEWORK_COMPLETED_EVENT)[0]
    assert done.payload["kind"] == "llm" and done.authority.value == "model-mediated"
    assert done.payload["output_chars"] > 0
    assert tracer.spans[0].attributes["gen_ai.operation.name"] == "chat"
    assert tracer.spans[0].name.startswith("chat ")


def test_token_counts_and_the_stop_reason_come_from_the_provider_and_are_not_invented():
    message = AIMessage(
        content="ok",
        usage_metadata={
            "input_tokens": 11,
            "output_tokens": 7,
            "total_tokens": 18,
            "input_token_details": {"cache_read": 4},
            "output_token_details": {"reasoning": 3},
        },
        response_metadata={"model_name": "gpt-x-2026", "finish_reason": "stop", "id": "resp-1"},
    )
    found = llm_result_attributes(LLMResult(generations=[[ChatGeneration(message=message)]]))
    assert found["gen_ai.usage.input_tokens"] == 11 and found["gen_ai.usage.output_tokens"] == 7
    assert (
        found["gen_ai.response.model"] == "gpt-x-2026" and found["gen_ai.response.id"] == "resp-1"
    )
    assert found["gen_ai.response.finish_reasons"] == ["stop"]
    assert (
        found["nailong.usage.cached_input_tokens"] == 4
        and found["nailong.usage.reasoning_tokens"] == 3
    )
    bare = llm_result_attributes(
        LLMResult(generations=[[ChatGeneration(message=AIMessage(content="x"))]])
    )
    assert all(value is None for value in bare.values())
    for ident, told in (("lc_run--0199", None), ("run-7", None), ("chatcmpl-7", "chatcmpl-7")):
        named = ChatGeneration(message=AIMessage(content="x", id=ident))
        found = llm_result_attributes(LLMResult(generations=[[named]]))
        assert found["gen_ai.response.id"] == told
    assert all(value is None for value in llm_result_attributes(SimpleNamespace()).values())


class State(TypedDict):
    text: str


def graph_of(model):
    def think(state):
        return {"text": model.invoke(state["text"]).content}

    def shout(state):
        return {"text": state["text"].upper()}

    builder = StateGraph(State)
    builder.add_node("think", think)
    builder.add_node("shout", shout)
    builder.add_edge(START, "think")
    builder.add_edge("think", "shout")
    builder.add_edge("shout", END)
    return builder.compile()


def test_a_langgraph_run_is_recorded_node_by_node_with_the_model_call_under_its_node(tmp_path):
    store, tracer, observer = watched(tmp_path)
    graph = graph_of(FakeListChatModel(responses=["quiet words"]))
    out = graph.invoke({"text": "go"}, config={"callbacks": [observer.callback_handler()]})
    assert out["text"] == "QUIET WORDS"
    done = events(store, FRAMEWORK_COMPLETED_EVENT)
    nodes = {e.payload["langgraph_node"] for e in done if "langgraph_node" in e.payload}
    assert {"think", "shout"} <= nodes
    kinds = [e.payload["kind"] for e in done]
    assert "llm" in kinds and kinds.count("chain") >= 2
    by_id = {e.payload["framework_run_id"]: e for e in done}
    llm = next(e for e in done if e.payload["kind"] == "llm")
    assert by_id[llm.payload["parent_run_id"]].payload.get("langgraph_node") == "think"
    assert observer.unfinished() == [] and store.chain_break(RUN) is None
    assert any(s.attributes.get("gen_ai.operation.name") == "invoke_agent" for s in tracer.spans)


def test_without_langgraph_metadata_plain_chains_are_skipped_unless_asked_for(tmp_path):
    store, _tracer, observer = watched(tmp_path)
    chain = RunnableLambda(lambda x: x + 1) | RunnableLambda(lambda x: x * 2)
    assert chain.invoke(3, config={"callbacks": [observer.callback_handler()]}) == 8
    assert [e.payload["kind"] for e in events(store, FRAMEWORK_COMPLETED_EVENT)] == ["chain"]
    other = TelemetryStore(tmp_path / "all")
    every = FrameworkObserver(other, RUN, record_chains=True)
    chain.invoke(3, config={"callbacks": [every.callback_handler()]})
    assert len(list(other.iter_events(RUN, event_types={FRAMEWORK_COMPLETED_EVENT}))) == 3


def test_ledger_events_take_their_ids_from_the_active_span_so_the_two_correlate(tmp_path):
    store, tracer, observer = watched(tmp_path)
    add.invoke({"x": 1, "y": 1}, config={"callbacks": [observer.callback_handler()]})
    span = tracer.spans[0]
    done = events(store, FRAMEWORK_COMPLETED_EVENT)[0]
    assert done.context.trace_id == f"{span.trace_id:032x}"
    assert done.context.span_id == f"{span.span_id:016x}"
    plain = TelemetryStore(tmp_path / "plain")
    quiet = FrameworkObserver(plain, RUN)
    add.invoke({"x": 1, "y": 1}, config={"callbacks": [quiet.callback_handler()]})
    ids = {(e.context.trace_id, e.context.span_id) for e in plain.iter_events(RUN)}
    assert len(ids) == 1 and next(iter(ids))[0] is not None


def test_a_ledger_that_cannot_be_written_is_counted_and_never_raised_into_the_app(tmp_path):
    class Broken:
        def emit(self, *args, **kwargs):
            raise OSError("disk full")

    observer = FrameworkObserver(Broken(), RUN)
    assert add.invoke({"x": 1, "y": 2}, config={"callbacks": [observer.callback_handler()]}) == 3
    assert observer.recorded == 0 and observer.failures
    assert all("disk full" in item for item in observer.failures)


def test_a_run_that_died_mid_call_shows_as_unfinished(tmp_path):
    store, _tracer, observer = watched(tmp_path)
    observer.started("tool", "k1", name="search", inputs={"q": "x"})
    assert observer.unfinished() == ["k1"]
    assert [e.event_type for e in events(store)] == [FRAMEWORK_STARTED_EVENT]
    with pytest.raises(ValueError, match="not one of"):
        observer.started("agent", "k2", name="x")


def test_an_observed_run_exports_as_prov_and_reads_as_a_trace_for_a_judge(tmp_path):
    store, _tracer, observer = watched(tmp_path)
    graph = graph_of(FakeListChatModel(responses=["fine"]))
    graph.invoke({"text": "go"}, config={"callbacks": [observer.callback_handler()]})
    observer.started("tool", "dead", name="never-finished")
    store.close()
    document = export_prov(tmp_path, RUN)
    check = check_prov(document)
    assert check.ok, [p.detail for p in check.problems]
    activities = document["activity"]
    assert any(v.get("prov:type") == "nailong:framework-llm" for v in activities.values())
    assert activities["nailong:framework/dead"]["nailong:unfinished"] is True
    assert document["wasInformedBy"]
    trace = run_trace(tmp_path, RUN)
    ids = {s.span_id for s in trace.spans}
    assert any(i.startswith("fw-") for i in ids)
    llm = next(s for s in trace.spans if s.attributes.get("openinference.span.kind") == "LLM")
    assert llm.parent_id in ids
    prediction = judge_trace(trace, lambda _p: '{"errors": []}', ["Hallucination"])
    assert prediction.failures == [] and prediction.errors == []
