# Using the SDK's records with LangChain, LangGraph and OpenTelemetry

There are two directions, and they keep different promises.

* **The SDK drives the framework** (`integrations/langchain.py`, `integrations/langgraph.py`). The SDK
  keeps authority: every tool call goes through its executor, its policy and its approvals, and the
  framework only supplies a model or a graph. Its records are the SDK's own and are as strong as any run.
* **The framework drives, and the SDK watches** (`integrations/observer.py`, below). Your LangChain or
  LangGraph program runs as it does today. The SDK writes down what the framework says happened. Nothing
  is enforced: the ledger shows what the framework reported, and it can only be as honest as the
  program that reports it.

Install the extras you use: `nailong-agent-sdk[langchain]`, `[langgraph]`, `[otel]` (or `[interop]` for
all of them).

## Watching a LangChain or LangGraph program

```python
from pathlib import Path
from nailong_agent_sdk.integrations import FrameworkObserver
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore

run_root = Path("runs/example")
telemetry = TelemetryStore(run_root)
observer = FrameworkObserver(telemetry, "run-1", framework="langgraph")
handler = observer.callback_handler()

result = graph.invoke({"text": "go"}, config={"callbacks": [handler]})   # a compiled LangGraph graph
# or: chain.invoke(x, config={"callbacks": [handler]}), model.invoke(...), tool.invoke(...)
```

Each model call, tool call and graph node becomes a `framework.started` event and then a
`framework.completed` or `framework.failed` one in the hash-chained telemetry ledger, with:

* the framework's id for the run and its parent's, so the call tree is kept;
* the node name and step for a LangGraph node (`langgraph_node`, `langgraph_step`);
* the model, the response model, the stop reason and the token counts **as the provider reported them**
  (one it did not report is absent, never estimated);
* the digest and character count of what went in and what came out. Text is not kept unless you pass
  `excerpt_chars=N`, because a prompt can hold what a ledger should not.

A start with no end is a call that died or is still running: `observer.unfinished()` lists them, and
they show as `nailong:unfinished` in the PROV export. A failure to write the ledger or to open a span is
counted in `observer.failures` and never raised into your application.

By default each event is written before the callback returns, which costs a few milliseconds a call
and blocks an event loop for that long. `FrameworkObserver(..., background=True)` hands events to a
writer thread that stores them in batches, so the callback does not wait. The price is a window: an
event handed over and not yet stored is lost if the process dies in it. Call `observer.flush()` to
wait for everything so far, and `observer.close()` (or use `with`) before exit; one is also run when
the interpreter exits normally.

Plain `Runnable` chains are recorded only at the root unless you pass `record_chains=True`; a LangGraph
node is always recorded.

## OpenTelemetry

```python
observer = FrameworkObserver.with_opentelemetry(telemetry, "run-1", framework="langgraph")
```

This opens a span for each run on the global tracer provider. Configure the provider and exporter as
you would for any OpenTelemetry program (the SDK adds only `opentelemetry-api`; the OpenTelemetry SDK
and an exporter are yours). The spans carry the GenAI attributes: `gen_ai.operation.name` (`chat`,
`execute_tool`, `invoke_agent`), `gen_ai.provider.name`, `gen_ai.request.model`,
`gen_ai.response.model`, `gen_ai.response.finish_reasons`, `gen_ai.usage.input_tokens` and
`output_tokens`, `gen_ai.tool.name`, `gen_ai.tool.type` and `gen_ai.tool.call.id`; reasoning and cached
token counts are `nailong.usage.*` because the convention names no attribute for them. The ledger
event takes its `trace_id` and `span_id` from the active span, so a trace in your backend and the
ledger name the same things. The conventions are still marked Development upstream; names may change.

The SDK's own runs (the SDK driving) export OTLP from `observability/otlp.py`, with the same response
model, stop reason and tool type attributes. To pass any tracer instead of the global one, give
`FrameworkObserver` a `tracer` and a `context_for` function.

## What you can do with a watched run

All of these work on a run observed this way, because they read the ledger:

| Want | Use |
|---|---|
| The ledger has not been edited in the middle | `telemetry.chain_break("run-1")` is `None` |
| Detect truncation or a rewrite afterwards | `export_run_head_checkpoint(...)` to a place outside the run root, then `verify_run_head_checkpoints(...)` |
| Independent parties saw one history | `nailong-agent-sdk-dev cosign-run` and `verify-cosignatures` |
| A W3C PROV-JSON document of the run | `nailong-agent-sdk-dev export-prov RUN_ROOT run-1` |
| Judge the steps for errors (TRAIL-style) | `nailong-agent-sdk-dev judge-trail run-1 --run-root RUN_ROOT --ask module:function --category ...` |

The evidence profile (`verify-run-evidence`) and the SDK-only checks (approvals, delegation,
write-ahead calls, heartbeat) need records only a run the SDK drives produces; for a watched run they
report nothing, or fail if you require them.

## What this does not give you

* **No enforcement.** The SDK did not decide what ran and cannot stop it.
* **No proof the framework reported everything.** A call the callback never saw is not in the ledger;
  the callback is part of the program it watches.
* **No live provider or OpenTelemetry exporter test.** The tests run real LangChain and LangGraph
  with a fake chat model and a fake tracer. Run your own once against your provider and exporter
  before relying on the fields.
