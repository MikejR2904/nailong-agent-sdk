# Copyright (c) 2026 David Michael Indraputra

"""Record a LangChain or LangGraph run in the SDK's ledger, and as OpenTelemetry spans, as it runs.

The other adapters here let the SDK drive a framework and keep authority. This one is the other
direction: the application is a LangChain or LangGraph program the SDK does not run, and the SDK
only watches. A callback handler passed in the run's config (LangGraph uses LangChain's callbacks)
writes each model call, tool call and graph node to the hash-chained telemetry ledger, with its
parent, its duration, the model and token counts the provider reported and a digest of what went in
and what came out; and, if a tracer is given or OpenTelemetry is installed, opens an OpenTelemetry
span for each with the GenAI attributes, taking its ids from the active span so the ledger and the
exported trace name the same things.

This is observation, not control. The framework decides what runs; the ledger shows what the
framework said it did. Prompts and outputs are not stored, only their digests and sizes, unless an
excerpt length is set. A failure to record is counted and never raised into the application.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Protocol

from ..foundations.hashing import sha256_hex
from ..observability.background_appender import (
    DEFAULT_BATCH,
    DEFAULT_QUEUE_SIZE,
    BackgroundAppender,
)
from ..observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
    TelemetrySeverity,
)
from ..observability.telemetry_store import TelemetryStore
from ..observability.trace_context import derive_span_id, derive_trace_id
from ._utils import require_optional_module

FRAMEWORK_STARTED_EVENT = "framework.started"
FRAMEWORK_COMPLETED_EVENT = "framework.completed"
FRAMEWORK_FAILED_EVENT = "framework.failed"
KINDS = ("llm", "tool", "chain")
MAX_NAME_CHARS = 200


class SpanLike(Protocol):
    def set_attribute(self, key: str, value: Any) -> None: ...

    def end(self) -> None: ...

    def get_span_context(self) -> Any: ...


class TracerLike(Protocol):
    def start_span(
        self, name: str, context: Any = None, attributes: Mapping[str, Any] | None = None
    ) -> SpanLike: ...


@dataclass
class _Open:
    kind: str
    name: str
    parent: str | None
    started_ns: int
    started_at: str
    trace_id: str
    span_id: str
    span: SpanLike | None
    attributes: dict[str, Any] = field(default_factory=dict)
    node: str | None = None
    step: int | None = None
    input_sha256: str | None = None
    input_chars: int | None = None


class FrameworkObserver:
    """Turns the lifecycle of a framework's model, tool and chain runs into ledger events and spans.

    The methods take plain values, so any framework's callbacks can drive it; ``callback_handler``
    does it for LangChain and LangGraph. ``excerpt_chars`` above 0 keeps that many characters of
    each input and output in the ledger, which is off by default because a prompt can hold what
    the ledger should not.
    """

    def __init__(
        self,
        telemetry: TelemetryStore,
        run_id: str,
        *,
        framework: str = "langchain",
        tracer: TracerLike | None = None,
        context_for: Callable[[SpanLike], Any] | None = None,
        excerpt_chars: int = 0,
        record_chains: bool = False,
        trace_id: str | None = None,
        background: bool = False,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        max_batch: int = DEFAULT_BATCH,
    ) -> None:
        if excerpt_chars < 0:
            raise ValueError(f"excerpt_chars must not be negative, got {excerpt_chars}.")
        self._telemetry = telemetry
        self._run_id = run_id
        self._framework = framework
        self._tracer = tracer
        self._context_for = context_for
        self._excerpt = excerpt_chars
        self._record_chains = record_chains
        self._trace_id = trace_id or derive_trace_id(run_id)
        self._open: dict[str, _Open] = {}
        self._lock = threading.Lock()
        self.failures: list[str] = []
        self.recorded = 0
        self._appender: BackgroundAppender | None = None
        if background:
            self._appender = BackgroundAppender(
                telemetry,
                queue_size=queue_size,
                max_batch=max_batch,
                on_failure=self.failures.append,
            )

    @property
    def written(self) -> int:
        """How many events are in the ledger; with ``background`` fewer than ``recorded`` until
        ``flush``."""

        return self.recorded if self._appender is None else self._appender.written

    def flush(self, timeout: float | None = None) -> bool:
        """Wait until every event recorded so far is in the ledger; False on timeout."""

        return True if self._appender is None else self._appender.flush(timeout)

    def close(self, timeout: float | None = None) -> None:
        """Write what is queued and stop the writer; the observer then writes nothing."""

        if self._appender is not None:
            self._appender.close(timeout)

    def __enter__(self) -> FrameworkObserver:
        return self

    def __exit__(self, *details: object) -> None:
        self.close()

    @classmethod
    def with_opentelemetry(
        cls, telemetry: TelemetryStore, run_id: str, **fields: Any
    ) -> FrameworkObserver:
        """An observer that opens spans on the global OpenTelemetry tracer provider."""

        trace = require_optional_module("opentelemetry.trace", "otel")
        return cls(
            telemetry,
            run_id,
            tracer=trace.get_tracer("nailong_agent_sdk.integrations.observer"),
            context_for=trace.set_span_in_context,
            **fields,
        )

    def callback_handler(self) -> Any:
        """A LangChain callback handler that reports to this observer; pass it as
        ``config={"callbacks": [handler]}`` to any Runnable or compiled LangGraph graph."""

        return _handler_class()(self)

    def started(
        self,
        kind: str,
        key: str,
        *,
        name: str,
        parent: str | None = None,
        attributes: Mapping[str, Any] | None = None,
        node: str | None = None,
        step: int | None = None,
        inputs: Any = None,
    ) -> None:
        """A run began. ``key`` is the framework's id for it; ``parent`` its parent's."""

        if kind not in KINDS:
            raise ValueError(f'kind "{kind}" is not one of {list(KINDS)}.')
        if kind == "chain" and not self._wanted_chain(parent, node):
            return
        text = _text(inputs)
        with self._lock:
            enclosing = self._open.get(parent) if parent else None
            span = self._open_span(kind, name, attributes, enclosing)
            trace_id, span_id = self._ids(key, span)
            opened = _Open(
                kind=kind,
                name=name[:MAX_NAME_CHARS],
                parent=parent if enclosing is not None else None,
                started_ns=time.monotonic_ns(),
                started_at=datetime.now(UTC).isoformat(),
                trace_id=trace_id,
                span_id=span_id,
                span=span,
                attributes=dict(attributes or {}),
                node=node,
                step=step,
                input_sha256=sha256_hex(text) if inputs is not None else None,
                input_chars=len(text) if inputs is not None else None,
            )
            self._open[key] = opened
        self._record(
            FRAMEWORK_STARTED_EVENT,
            "started",
            key,
            opened,
            {"input_sha256": opened.input_sha256, "input_chars": opened.input_chars}
            | self._excerpt_of("input_excerpt", text),
        )

    def finished(
        self, key: str, *, outputs: Any = None, attributes: Mapping[str, Any] | None = None
    ) -> None:
        """A run ended well; ``attributes`` are what the provider or tool reported."""

        with self._lock:
            opened = self._open.pop(key, None)
        if opened is None:
            return
        text = _text(outputs)
        details = dict(attributes or {})
        self._close_span(opened, details, None)
        self._record(
            FRAMEWORK_COMPLETED_EVENT,
            "completed",
            key,
            opened,
            {
                **_plain_attributes(details),
                "input_sha256": opened.input_sha256,
                "input_chars": opened.input_chars,
                "duration_ms": round((time.monotonic_ns() - opened.started_ns) / 1e6, 3),
                "output_sha256": sha256_hex(text) if outputs is not None else None,
                "output_chars": len(text) if outputs is not None else None,
                **self._excerpt_of("output_excerpt", text),
            },
        )

    def failed(self, key: str, error: BaseException | str) -> None:
        """A run ended with an error."""

        with self._lock:
            opened = self._open.pop(key, None)
        if opened is None:
            return
        name = type(error).__name__ if isinstance(error, BaseException) else "error"
        self._close_span(opened, {}, f"{name}: {error}")
        self._record(
            FRAMEWORK_FAILED_EVENT,
            "failed",
            key,
            opened,
            {
                "error_type": name,
                "error": str(error)[:500],
                "duration_ms": round((time.monotonic_ns() - opened.started_ns) / 1e6, 3),
            },
            severity=TelemetrySeverity.ERROR,
        )

    def unfinished(self) -> list[str]:
        """The framework ids of runs that started and have not ended."""

        with self._lock:
            return sorted(self._open)

    def _wanted_chain(self, parent: str | None, node: str | None) -> bool:
        return self._record_chains or node is not None or parent is None

    def _open_span(
        self,
        kind: str,
        name: str,
        attributes: Mapping[str, Any] | None,
        enclosing: _Open | None,
    ) -> SpanLike | None:
        if self._tracer is None:
            return None
        parent = enclosing.span if enclosing is not None else None
        context = self._context_for(parent) if parent is not None and self._context_for else None
        try:
            return self._tracer.start_span(
                _span_name(kind, name, attributes),
                context=context,
                attributes=_plain_attributes(attributes or {}),
            )
        except Exception as error:
            self.failures.append(f"span: {type(error).__name__}: {error}")
            return None

    def _ids(self, key: str, span: SpanLike | None) -> tuple[str, str]:
        if span is not None:
            try:
                found = span.get_span_context()
                if getattr(found, "is_valid", False):
                    return f"{found.trace_id:032x}", f"{found.span_id:016x}"
            except Exception as error:
                self.failures.append(f"span-context: {type(error).__name__}: {error}")
        return self._trace_id, derive_span_id(self._run_id, key)

    def _close_span(self, opened: _Open, details: Mapping[str, Any], error: str | None) -> None:
        if opened.span is None:
            return
        try:
            for name, value in _plain_attributes(details).items():
                if value is not None:
                    opened.span.set_attribute(name, value)
            if error is not None:
                opened.span.set_attribute("error.type", error.split(":", 1)[0])
                opened.span.set_attribute("error.message", error[:500])
            opened.span.end()
        except Exception as caught:
            self.failures.append(f"span-end: {type(caught).__name__}: {caught}")

    def _excerpt_of(self, label: str, text: str) -> dict[str, str]:
        return {label: text[: self._excerpt]} if self._excerpt else {}

    def _record(
        self,
        event_type: str,
        status: str,
        key: str,
        opened: _Open,
        payload: Mapping[str, Any],
        *,
        severity: TelemetrySeverity = TelemetrySeverity.INFO,
    ) -> None:
        body = {
            "framework": self._framework,
            "framework_run_id": key,
            "parent_run_id": opened.parent,
            "kind": opened.kind,
            "name": opened.name,
            "started_at_utc": opened.started_at,
            "langgraph_node": opened.node,
            "langgraph_step": opened.step,
            **payload,
        }
        context = TelemetryContext(
            run_id=self._run_id,
            node_id=opened.node,
            trace_id=opened.trace_id,
            span_id=opened.span_id,
            stage=opened.kind,
        )
        actor = TelemetryActor(kind="framework", identifier=self._framework, role="observed")
        content = {k: v for k, v in body.items() if v is not None}
        try:
            if self._appender is not None:
                self._appender.submit(
                    self._telemetry.build_event(
                        event_type,
                        context,
                        actor=actor,
                        authority=_AUTHORITY[opened.kind],
                        status=status,
                        severity=severity,
                        payload=content,
                    )
                )
            else:
                self._telemetry.emit(
                    event_type,
                    context,
                    actor=actor,
                    authority=_AUTHORITY[opened.kind],
                    status=status,
                    severity=severity,
                    payload=content,
                )
            self.recorded += 1
        except Exception as error:
            self.failures.append(f"{event_type}: {type(error).__name__}: {error}")


_AUTHORITY = {
    "llm": TelemetryAuthority.MODEL_MEDIATED,
    "tool": TelemetryAuthority.TOOL,
    "chain": TelemetryAuthority.DETERMINISTIC,
}


def _span_name(kind: str, name: str, attributes: Mapping[str, Any] | None) -> str:
    operation = (attributes or {}).get("gen_ai.operation.name")
    return f"{operation or kind} {name}"[:MAX_NAME_CHARS]


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=_describe, sort_keys=True)
    except (TypeError, ValueError):
        return repr(value)


def _describe(value: Any) -> Any:
    for name in ("model_dump", "dict"):
        method = getattr(value, name, None)
        if callable(method):
            try:
                return method()
            except Exception:
                break
    content = getattr(value, "content", None)
    return content if content is not None else str(value)


def _plain_attributes(values: Mapping[str, Any]) -> dict[str, Any]:
    plain: dict[str, Any] = {}
    for name, value in values.items():
        if value is None:
            continue
        if isinstance(value, bool | int | float | str):
            plain[name] = value
        elif isinstance(value, Sequence) and all(isinstance(item, str) for item in value):
            plain[name] = list(value)
        else:
            plain[name] = str(value)
    return plain


def llm_attributes(
    serialized: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    invocation: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """The GenAI request attributes of a model call, from what LangChain passes at its start."""

    meta, params = metadata or {}, invocation or {}
    model = (
        meta.get("ls_model_name")
        or params.get("model")
        or params.get("model_name")
        or _identifier(serialized)
    )
    return {
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": meta.get("ls_provider"),
        "gen_ai.request.model": model,
        "gen_ai.request.temperature": meta.get("ls_temperature", params.get("temperature")),
        "gen_ai.request.max_tokens": meta.get("ls_max_tokens", params.get("max_tokens")),
    }


def llm_result_attributes(response: Any) -> dict[str, Any]:
    """The GenAI response attributes of a finished model call, from a LangChain ``LLMResult``.

    Token counts and the stop reason are what the provider reported; one the provider left out
    is absent, never estimated.
    """

    message, info = _first_generation(response)
    usage = getattr(message, "usage_metadata", None) or {}
    meta = getattr(message, "response_metadata", None) or {}
    output = getattr(response, "llm_output", None) or {}
    totals = output.get("token_usage") or {}
    details = usage.get("output_token_details") or {}
    cached = (usage.get("input_token_details") or {}).get("cache_read")
    reason = meta.get("finish_reason") or meta.get("stop_reason") or info.get("finish_reason")
    return {
        "gen_ai.response.model": meta.get("model_name")
        or meta.get("model")
        or output.get("model_name"),
        "gen_ai.response.id": meta.get("id") or _provider_id(message),
        "gen_ai.response.finish_reasons": [reason] if isinstance(reason, str) else None,
        "gen_ai.usage.input_tokens": usage.get("input_tokens", totals.get("prompt_tokens")),
        "gen_ai.usage.output_tokens": usage.get("output_tokens", totals.get("completion_tokens")),
        "nailong.usage.reasoning_tokens": details.get("reasoning"),
        "nailong.usage.cached_input_tokens": cached,
    }


def _provider_id(message: Any) -> str | None:
    """The id of a message, unless LangChain made it up because the provider gave none."""

    ident = getattr(message, "id", None)
    made_up = isinstance(ident, str) and ident.startswith(("lc_", "lc-", "run-"))
    return None if made_up else ident


def _first_generation(response: Any) -> tuple[Any, dict[str, Any]]:
    try:
        generation = response.generations[0][0]
    except (AttributeError, IndexError, TypeError):
        return None, {}
    info = getattr(generation, "generation_info", None)
    return getattr(generation, "message", None), info if isinstance(info, dict) else {}


def _identifier(serialized: Mapping[str, Any] | None) -> str | None:
    identifier = (serialized or {}).get("id")
    return str(identifier[-1]) if isinstance(identifier, list) and identifier else None


@lru_cache(maxsize=1)
def _handler_class() -> type:
    core = require_optional_module("langchain_core.callbacks", "langchain")
    base = core.BaseCallbackHandler

    class NailongCallbackHandler(base):  # type: ignore[misc, valid-type]
        """A LangChain callback handler that reports to a ``FrameworkObserver``."""

        raise_error = False
        run_inline = True

        def __init__(self, observer: FrameworkObserver) -> None:
            super().__init__()
            self._observer = observer

        def on_chat_model_start(
            self,
            serialized: Any,
            messages: Any,
            *,
            run_id: Any,
            parent_run_id: Any = None,
            tags: Any = None,
            metadata: Any = None,
            **kwargs: Any,
        ) -> None:
            self._llm_start(serialized, messages, run_id, parent_run_id, metadata, kwargs)

        def on_llm_start(
            self,
            serialized: Any,
            prompts: Any,
            *,
            run_id: Any,
            parent_run_id: Any = None,
            tags: Any = None,
            metadata: Any = None,
            **kwargs: Any,
        ) -> None:
            self._llm_start(serialized, prompts, run_id, parent_run_id, metadata, kwargs)

        def _llm_start(
            self,
            serialized: Any,
            inputs: Any,
            run_id: Any,
            parent_run_id: Any,
            metadata: Any,
            extra: Mapping[str, Any],
        ) -> None:
            attributes = llm_attributes(serialized, metadata, extra.get("invocation_params"))
            self._observer.started(
                "llm",
                str(run_id),
                name=str(attributes.get("gen_ai.request.model") or "model"),
                parent=str(parent_run_id) if parent_run_id else None,
                attributes=attributes,
                node=_node(metadata),
                step=_step(metadata),
                inputs=inputs,
            )

        def on_llm_end(self, response: Any, *, run_id: Any, **kwargs: Any) -> None:
            self._observer.finished(
                str(run_id),
                outputs=_generations(response),
                attributes=llm_result_attributes(response),
            )

        def on_llm_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None:
            self._observer.failed(str(run_id), error)

        def on_tool_start(
            self,
            serialized: Any,
            input_str: str,
            *,
            run_id: Any,
            parent_run_id: Any = None,
            tags: Any = None,
            metadata: Any = None,
            inputs: Any = None,
            **kwargs: Any,
        ) -> None:
            name = str((serialized or {}).get("name") or kwargs.get("name") or "tool")
            self._observer.started(
                "tool",
                str(run_id),
                name=name,
                parent=str(parent_run_id) if parent_run_id else None,
                attributes={
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": name,
                    "gen_ai.tool.type": "function",
                    "gen_ai.tool.call.id": kwargs.get("tool_call_id") or str(run_id),
                },
                node=_node(metadata),
                step=_step(metadata),
                inputs=inputs if inputs is not None else input_str,
            )

        def on_tool_end(self, output: Any, *, run_id: Any, **kwargs: Any) -> None:
            self._observer.finished(str(run_id), outputs=output)

        def on_tool_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None:
            self._observer.failed(str(run_id), error)

        def on_chain_start(
            self,
            serialized: Any,
            inputs: Any,
            *,
            run_id: Any,
            parent_run_id: Any = None,
            tags: Any = None,
            metadata: Any = None,
            **kwargs: Any,
        ) -> None:
            name = str(kwargs.get("name") or (serialized or {}).get("name") or "chain")
            node = _node(metadata)
            self._observer.started(
                "chain",
                str(run_id),
                name=node or name,
                parent=str(parent_run_id) if parent_run_id else None,
                attributes={"gen_ai.operation.name": "invoke_agent" if node else None},
                node=node,
                step=_step(metadata),
                inputs=inputs,
            )

        def on_chain_end(self, outputs: Any, *, run_id: Any, **kwargs: Any) -> None:
            self._observer.finished(str(run_id), outputs=outputs)

        def on_chain_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None:
            self._observer.failed(str(run_id), error)

    return NailongCallbackHandler


def _node(metadata: Any) -> str | None:
    value = (metadata or {}).get("langgraph_node")
    return str(value) if value else None


def _step(metadata: Any) -> int | None:
    value = (metadata or {}).get("langgraph_step")
    return value if isinstance(value, int) else None


def _generations(response: Any) -> Any:
    try:
        return [[getattr(g, "text", "") for g in group] for group in response.generations]
    except (AttributeError, TypeError):
        return None
