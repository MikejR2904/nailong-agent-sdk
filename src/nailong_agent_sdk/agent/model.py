# Copyright (c) 2026 David Michael Indraputra

"""Provider-neutral model interfaces and deterministic test adapter."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import TypeAdapter

from ..foundations.contracts import (
    AgentPrompt,
    AgentTurn,
    CompactedEpisodeStub,
    ContextProjectionMetadata,
    EpisodeSummary,
    FallbackModelBinding,
    ModelBinding,
    ModelObservation,
    ScopedAgentTask,
)
from ..foundations.errors import AgentSdkError, TransientProviderError
from ..foundations.logging import get_logger
from ..memory.episode_models import SemanticSummaryView
from ..state.project_state_models import ProjectStateView

_AGENT_TURN_ADAPTER: TypeAdapter[AgentTurn] = TypeAdapter(AgentTurn)
_logger = get_logger("agent.model")


@dataclass(frozen=True)
class ProviderUsage:
    """What the provider reported about one response, never estimated by the SDK: token
    counters, the id of the request, the model that answered and why generation stopped."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    context_window_tokens: int | None = None
    request_id: str | None = None
    response_model: str | None = None
    finish_reason: str | None = None
    reported_cost: float | None = None

    def __post_init__(self) -> None:
        if self.reported_cost is not None and not self.reported_cost >= 0:
            raise ValueError("reported_cost must be non-negative when reported.")
        for name in (
            "input_tokens",
            "output_tokens",
            "cached_input_tokens",
            "reasoning_tokens",
            "context_window_tokens",
        ):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ValueError(f"{name} must be non-negative when reported.")


@dataclass(frozen=True)
class RequestDiagnostics:
    """SDK estimates about one outbound request; never provider-reported.

    ``estimated_shared_prefix_tokens`` is the length of the common prefix with the previous request
    of the same task, an upper bound on what a provider prefix cache could reuse.
    """

    estimated_request_tokens: int
    estimated_stable_prefix_tokens: int
    estimated_shared_prefix_tokens: int
    previous_request_tokens: int | None


@runtime_checkable
class RequestDiagnosticsSource(Protocol):
    """Optional adapter capability: report the estimates for the latest request of a task."""

    def request_diagnostics(self, task_id: str) -> RequestDiagnostics | None: ...


@runtime_checkable
class WireRequestSource(Protocol):
    """Optional adapter capability: the SHA-256 of the body last sent for a task."""

    def wire_request_sha256(self, task_id: str) -> str | None: ...


@dataclass(frozen=True)
class ProviderContinuation:
    """Opaque provider-owned conversation state required for a later model turn.

    The BaseAgent persists and forwards this state without interpreting it. A
    selected provider adapter owns validation and serialization semantics.
    """

    provider: str
    state: dict[str, Any]


@dataclass(frozen=True)
class ModelReasoning:
    """The reasoning a provider reported for one turn.

    ``kind`` is ``reported`` when the provider returned text (its reasoning field, thinking
    blocks, or a tagged block in the answer) and ``opaque`` when it says the model reasoned but
    withheld the text, so only the size is known. Whatever the provider labels it, a reasoning
    trace is the model's account of its work and is not shown to be the computation that produced
    the answer. ``withheld`` counts blocks of a reported trace the provider returned encrypted.
    """

    text: str
    kind: Literal["reported", "opaque"] = "reported"
    provider_field: str = ""
    withheld: int = 0
    tokens: int | None = None

    def __post_init__(self) -> None:
        if self.kind == "opaque" and self.text:
            raise ValueError('An opaque reasoning carries no text; use kind "reported".')
        if self.withheld < 0 or (self.tokens is not None and self.tokens < 0):
            raise ValueError("withheld and tokens must be non-negative.")


@dataclass(frozen=True)
class ModelTurnResponse:
    """Untrusted provider response with optional opaque continuation material."""

    turn: AgentTurn
    continuation: ProviderContinuation | None = None
    usage: ProviderUsage | None = None
    reasoning: ModelReasoning | None = None


@dataclass(frozen=True)
class ModelTextDelta:
    """One incremental fragment of assistant text as it is generated."""

    text: str


@dataclass(frozen=True)
class ModelReasoningDelta:
    """One incremental fragment of the model's visible reasoning, for live display.

    Reasoning is never added to the turn or the audit log. A run that records its model turns
    keeps the whole of it, once, from ``ModelTurnResponse.reasoning``.
    """

    text: str


@dataclass(frozen=True)
class ModelToolCallDelta:
    """One incremental fragment of a tool call being generated.

    ``call_id``/``name`` are populated only on the first chunk for a given
    ``index``; every later chunk for that same index carries only the next
    ``arguments_delta`` fragment to append.
    """

    index: int
    call_id: str | None
    name: str | None
    arguments_delta: str


@dataclass(frozen=True)
class ModelStreamCompleted:
    """Marks the end of one streamed turn; usage is reported once here, not per-delta."""

    usage: ProviderUsage | None = None


ModelStreamEvent = ModelTextDelta | ModelReasoningDelta | ModelToolCallDelta | ModelStreamCompleted
ModelStreamListener = Callable[[ModelStreamEvent], Awaitable[None] | None]


@dataclass(frozen=True)
class ModelContext:
    task: ScopedAgentTask
    prompt: AgentPrompt
    iteration: int
    project_state: ProjectStateView
    observations: Sequence[ModelObservation]
    episodes: Sequence[EpisodeSummary]
    continuation: ProviderContinuation | None = None
    projection: ContextProjectionMetadata | None = None
    # The model adapter validates this immutable data binding before sending a
    # request, so a host cannot silently use a client for a different model.
    model_binding: ModelBinding | None = None
    output_schema: dict[str, Any] | None = None
    compacted_episodes: Sequence[CompactedEpisodeStub] = ()
    trace_parent: str | None = None
    semantic_summaries: Sequence[SemanticSummaryView] = ()
    max_iterations: int | None = None


@dataclass(frozen=True)
class ProviderToolResult:
    """A bounded one-time result projection required by a provider continuation protocol.

    This is not ordinary state-first model context. The BaseAgent passes it only to
    adapters that explicitly implement ``ProviderToolResultConsumer`` so an external
    provider can resolve a function/tool call within its own continuation protocol.
    """

    call_id: str
    name: str
    status: str
    content: str
    truncated: bool


@runtime_checkable
class ProviderToolResultConsumer(Protocol):
    """Optional adapter capability for provider-native tool-call continuations."""

    async def accept_tool_results(
        self,
        continuation: ProviderContinuation,
        results: Sequence[ProviderToolResult],
    ) -> ProviderContinuation: ...


TransportCancellation = Literal["connection-closed", "detached", "not-started", "unreported"]
ProviderCancellation = Literal["confirmed", "requested", "unsupported", "unreported"]


@dataclass(frozen=True)
class ModelCancellationOutcome:
    """What cancelling an in-flight model request actually did.

    The task is always logically cancelled: its result is discarded and nothing a late response
    carries can commit. ``transport`` says whether the request itself was aborted
    (``connection-closed``), kept running on a detached thread until it finishes or times out
    (``detached``) or never left (``not-started``). ``provider`` says whether the provider
    acknowledged stopping the work: only a host-supplied provider cancellation can report
    ``confirmed``; closing a connection is never treated as confirmation, and a provider may
    keep generating, and billing for, a request nobody is waiting for.
    """

    transport: TransportCancellation
    provider: ProviderCancellation
    request_id: str | None = None
    detail: str = ""

    def details(self) -> dict[str, Any]:
        return {
            "logical": "cancelled",
            "transport": self.transport,
            "provider": self.provider,
            "request_id": self.request_id,
            "late_response": "discarded",
            "detail": self.detail,
        }


UNREPORTED_CANCELLATION = ModelCancellationOutcome(
    transport="unreported",
    provider="unreported",
    detail="the model adapter does not report how a cancelled request ended",
)


@runtime_checkable
class CancellationReportingModel(Protocol):
    """Optional adapter capability: say how the last cancelled request of a task ended."""

    def cancellation_outcome(self, task_id: str) -> ModelCancellationOutcome | None: ...


class AgentModel(Protocol):
    """An injected model adapter; it returns untrusted output for runtime validation."""

    async def next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse: ...


@runtime_checkable
class StreamingAgentModel(Protocol):
    """Optional adapter capability: stream incremental deltas while it works.

    ``stream_turn`` still returns the complete turn at the end — streaming is
    an additional side channel for incremental UX, not a different contract.
    An adapter that does not implement this is used through ``next_turn``
    exactly as before; ``BaseAgent`` only calls ``stream_turn`` when both a
    listener is configured and the bound model is an instance of this
    protocol.
    """

    async def stream_turn(
        self, context: ModelContext, on_delta: ModelStreamListener
    ) -> AgentTurn | ModelTurnResponse: ...


class ScriptedModel:
    """Deterministic test adapter; never calls an external model provider."""

    def __init__(self, turns: Sequence[AgentTurn | dict[str, Any]]) -> None:
        self._turns = [_AGENT_TURN_ADAPTER.validate_python(turn) for turn in turns]
        self.calls: list[ModelContext] = []

    async def next_turn(self, context: ModelContext) -> AgentTurn:
        self.calls.append(context)
        index = context.iteration - 1
        if index >= len(self._turns):
            raise AgentSdkError(
                "SCRIPTED_MODEL_EXHAUSTED",
                "No deterministic scripted turn was supplied for this iteration.",
            )
        return self._turns[index]


_MAX_RETAINED_ATTEMPTS = 1_000


@dataclass(frozen=True)
class ModelFailoverAttempt:
    index: int
    error: str
    retryable: bool = False
    retry_number: int = 0
    usage: ProviderUsage | None = None


class FailoverAgentModel:
    """Try injected provider adapters in declared primary-to-fallback order.

    The class does not select models by itself. Its caller supplies adapters in
    the exact order of the agent definition's model binding and fallback list.
    A ``TransientProviderError`` (429, 5xx, or a connection drop) is retried
    against the *same* adapter with bounded exponential backoff — honoring a
    server-declared ``retry_after_seconds`` when present — before moving to
    the next adapter; any other exception moves to the next adapter
    immediately, exactly as before. When every adapter is exhausted, the
    BaseAgent's bounded termination policy records the failure and performs
    its configured controller or human escalation.

    Implementing ``StreamingAgentModel`` here (via ``stream_turn``) matters:
    without it, wrapping a streaming-capable adapter in ``FailoverAgentModel``
    would silently *lose* streaming, since ``BaseAgent`` decides whether to
    stream by checking ``isinstance(self.model, StreamingAgentModel)`` on
    whatever it was actually given. Retry/backoff behaves identically for a
    streaming attempt; an adapter in the list that does not itself support
    streaming is called through its plain ``next_turn`` for its turn in the
    rotation rather than treated as an error.

    ``bindings`` (one per adapter, primary first) gives each adapter its own model binding in
    the context it receives, so adapters that validate the binding accept a fallback.
    """

    def __init__(
        self,
        models: Sequence[AgentModel],
        *,
        bindings: Sequence[FallbackModelBinding] | None = None,
        max_retries_per_model: int = 2,
        base_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 20.0,
        on_attempt: Callable[[ModelFailoverAttempt], None] | None = None,
    ) -> None:
        if not models:
            raise ValueError("FailoverAgentModel requires a primary adapter.")
        if max_retries_per_model < 0:
            raise ValueError("max_retries_per_model may not be negative.")
        if base_backoff_seconds < 0 or max_backoff_seconds < 0:
            raise ValueError("Backoff durations may not be negative.")
        if bindings is not None and len(bindings) != len(models):
            raise ValueError(
                f"FailoverAgentModel received {len(bindings)} binding(s) for {len(models)} "
                "adapter(s); pass exactly one binding per adapter, primary first."
            )
        self._models = tuple(models)
        self._bindings = tuple(bindings) if bindings is not None else None
        self._max_retries_per_model = max_retries_per_model
        self._base_backoff_seconds = base_backoff_seconds
        self._max_backoff_seconds = max_backoff_seconds
        self._on_attempt = on_attempt
        self.attempts: list[ModelFailoverAttempt] = []

    async def next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse:
        return await self._call_with_failover(
            lambda model, index: model.next_turn(self._context_for(context, index))
        )

    async def stream_turn(
        self, context: ModelContext, on_delta: ModelStreamListener
    ) -> AgentTurn | ModelTurnResponse:
        async def call_one(model: AgentModel, index: int) -> AgentTurn | ModelTurnResponse:
            attempt_context = self._context_for(context, index)
            if isinstance(model, StreamingAgentModel):
                return await model.stream_turn(attempt_context, on_delta)
            return await model.next_turn(attempt_context)

        return await self._call_with_failover(call_one)

    def cancellation_outcome(self, task_id: str) -> ModelCancellationOutcome | None:
        for model in self._models:
            if isinstance(model, CancellationReportingModel):
                outcome = model.cancellation_outcome(task_id)
                if outcome is not None:
                    return outcome
        return None

    def _context_for(self, context: ModelContext, index: int) -> ModelContext:
        if self._bindings is None or index == 0:
            return context
        binding = self._bindings[index]
        return replace(
            context,
            model_binding=ModelBinding(
                provider=binding.provider, model=binding.model, parameters=binding.parameters
            ),
        )

    async def _call_with_failover(
        self, call_model: Callable[[AgentModel, int], Awaitable[Any]]
    ) -> Any:
        call_attempts: list[ModelFailoverAttempt] = []
        for index, model in enumerate(self._models):
            for retry_number in range(self._max_retries_per_model + 1):
                try:
                    return await call_model(model, index)
                except TransientProviderError as error:
                    self._record(
                        ModelFailoverAttempt(
                            index=index,
                            error=str(error),
                            retryable=True,
                            retry_number=retry_number,
                            usage=error.usage,
                        ),
                        call_attempts,
                    )
                    if retry_number >= self._max_retries_per_model:
                        break  # Retries exhausted for this model; fall over to the next one.
                    await asyncio.sleep(self._backoff_seconds(error, retry_number))
                except Exception as error:
                    self._record(
                        ModelFailoverAttempt(
                            index=index,
                            error=str(error),
                            retry_number=retry_number,
                            usage=getattr(error, "usage", None),
                        ),
                        call_attempts,
                    )
                    break
        last_attempt = call_attempts[-1] if call_attempts else None
        last_detail = (
            f" Last error (adapter index {last_attempt.index}, "
            f"retry {last_attempt.retry_number}): {last_attempt.error}"
            if last_attempt is not None
            else ""
        )
        raise AgentSdkError(
            "MODEL_FALLBACK_EXHAUSTED",
            f"Primary model and all {len(self._models) - 1} configured fallback adapter(s) "
            f"failed after {len(call_attempts)} attempt(s) total.{last_detail}",
            {
                "attempts": [
                    {
                        "index": attempt.index,
                        "error": attempt.error,
                        "retryable": attempt.retryable,
                        "retry_number": attempt.retry_number,
                        **({} if attempt.usage is None else {"usage": asdict(attempt.usage)}),
                    }
                    for attempt in call_attempts
                ]
            },
        )

    def _record(
        self, attempt: ModelFailoverAttempt, call_attempts: list[ModelFailoverAttempt]
    ) -> None:
        call_attempts.append(attempt)
        self.attempts.append(attempt)
        if len(self.attempts) > _MAX_RETAINED_ATTEMPTS:
            del self.attempts[:-_MAX_RETAINED_ATTEMPTS]
        if self._on_attempt is None:
            return
        try:
            self._on_attempt(attempt)
        except Exception:
            _logger.exception(
                "on_attempt listener raised for adapter index %s (retry_number=%s)",
                attempt.index,
                attempt.retry_number,
            )

    def _backoff_seconds(self, error: TransientProviderError, retry_number: int) -> float:
        if error.retry_after_seconds is not None:
            return min(error.retry_after_seconds, self._max_backoff_seconds)
        return min(self._base_backoff_seconds * (2**retry_number), self._max_backoff_seconds)
