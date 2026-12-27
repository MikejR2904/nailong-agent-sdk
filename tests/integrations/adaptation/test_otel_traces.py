import json

import pytest

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.developer_tools import attribute_root_cause
from nailong_agent_sdk.developer_tools.agent_handoffs import agent_handoffs
from nailong_agent_sdk.integrations.adaptation import SupportLevel
from nailong_agent_sdk.integrations.adaptation.otel_traces import import_trace, read_spans

WRONG = "the red valve costs 9999 euro"


def said(role, text):
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": text}]}])


def span(number, parent, operation, start, end, status=None, **attributes):
    named = {"gen_ai.operation.name": operation} | {
        f"gen_ai.{key.replace('__', '.')}": value for key, value in attributes.items()
    }
    return {
        "spanId": f"{number:016x}",
        "parentSpanId": f"{parent:016x}" if parent else "",
        "name": operation,
        "startTimeUnixNano": str(start),
        "endTimeUnixNano": str(end),
        "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in named.items()],
        "status": status or {},
    }


def team(*, results=True, contents=True):
    def talk(given, answer):
        if not contents:
            return {}
        return {
            "input__messages": said("user", given),
            "output__messages": said("assistant", answer),
        }

    result = {"tool__call__result": WRONG} if results else {}
    return [
        span(1, 0, "invoke_agent", 0, 100, agent__name="lead", **talk("go", "done")),
        span(2, 1, "execute_tool", 10, 40, tool__name="ask_finder", tool__call__id="l1",
             tool__call__arguments='{"task": "find it"}', tool__call__result=WRONG),
        span(3, 2, "invoke_agent", 11, 39, agent__name="finder", **talk("find it", WRONG)),
        span(4, 3, "execute_tool", 20, 30, tool__name="look_up", tool__call__id="f1",
             tool__call__arguments='{"item": "valve"}', **result),
        span(5, 1, "execute_tool", 50, 90, tool__name="ask_writer", tool__call__id="l2",
             tool__call__arguments=json.dumps({"task": f"write: {WRONG}"}),
             tool__call__result=f"report: {WRONG}"),
        span(6, 5, "invoke_agent", 51, 89, agent__name="writer",
             **talk(f"write: {WRONG}", f"report: {WRONG}")),
        span(7, 1, "embeddings", 91, 92),
    ]  # fmt: skip


def imported(tmp_path, spans, *, lines=False):
    document = {"resourceSpans": [{"scopeSpans": [{"spans": spans}]}]}
    path = tmp_path / "trace.json"
    text = json.dumps(document)
    path.write_text(
        f"{text}\n"
        if not lines
        else "\n".join(
            json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [item]}]}]}) for item in spans
        ),
        encoding="utf-8",
    )
    services = AgentRuntimeServices.open(tmp_path / "runs")
    return services, import_trace(services, read_spans(path))


@pytest.mark.parametrize("lines", [False, True])
def test_a_trace_with_contents_is_traced_to_the_planted_cause(tmp_path, lines):
    services, trace = imported(tmp_path, team(), lines=lines)
    assert trace.coverage.level is SupportLevel.TRACEABLE and trace.skipped == 1
    finder, writer = trace.runs[f"{3:016x}"], trace.runs[f"{6:016x}"]
    root = services.run_root
    report = attribute_root_cause(
        root, writer, workspace=root, assume_fault=True,
        content_check=lambda path, content: False,
        result_check=lambda tool, arguments, result: WRONG in str(result.get("output")),
    )  # fmt: skip
    assert (report.primary.run_id, report.primary.input.tool_call_id) == (finder, "f1")
    handoffs = {item.receiver_agent: item for item in agent_handoffs(root)}
    assert set(handoffs) == {"finder", "writer"}
    assert {str(item.message_check) for item in handoffs.values()} == {"pass"}


def test_a_trace_without_contents_is_only_recorded_and_says_what_is_missing(tmp_path):
    _, trace = imported(tmp_path, team(results=False, contents=False))
    assert trace.coverage.level is SupportLevel.RECORDED
    gaps = " ".join(trace.coverage.gaps)
    assert "1 of 3 tool span(s) carry no result" in gaps
    assert "3 of 3 agent span(s) carry no answer" in gaps


def test_a_failed_span_is_a_failed_run(tmp_path):
    spans = [span(1, 0, "invoke_agent", 0, 9, {"code": 2, "message": "timeout"}, agent__name="a")]
    services, trace = imported(tmp_path, spans)
    (run,) = trace.runs.values()
    (event,) = services.telemetry.iter_events(run, event_types={"agent.terminated"})
    assert event.payload["details"]["reason"] == "timeout"


def test_input_that_is_no_genai_trace_is_refused(tmp_path):
    with pytest.raises(ValueError, match="invoke_agent"):
        imported(tmp_path, [span(1, 0, "http", 0, 9)])
    (tmp_path / "x.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="resourceSpans"):
        read_spans(tmp_path / "x.json")
