# Copyright (c) 2026 David Michael Indraputra

"""What a run does about each kind of failure of a model turn, in one table.

The first rule that fits is used. ``RETRY`` waits and asks again without using up a step,
``HAND_BACK`` tells the model what was wrong and uses up a step, and ``END`` ends the run. The
first two end the run as well once the failure has come ``limit`` times in a row, where ``limit``
names a field of ``AgentWatchdogPolicy``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ...foundations.contracts import AgentFailure, AgentRunStatus
from ...foundations.errors import AgentSdkError, InvalidModelOutputError, TransientProviderError
from .types import RunCancelled, WatchdogExpired


class FailureAction(StrEnum):
    RETRY = "retry"
    HAND_BACK = "hand-back"
    END = "end"


@dataclass(frozen=True)
class FailureRule:
    error: type[Exception]
    action: FailureAction
    limit: str | None = None
    status: AgentRunStatus = AgentRunStatus.FAILED


MODEL_TURN_RULES = (
    FailureRule(RunCancelled, FailureAction.END, status=AgentRunStatus.CANCELLED),
    FailureRule(WatchdogExpired, FailureAction.END),
    FailureRule(TransientProviderError, FailureAction.RETRY, "transient_retries"),
    FailureRule(InvalidModelOutputError, FailureAction.HAND_BACK, "invalid_output_retries"),
    FailureRule(AgentSdkError, FailureAction.END),
    FailureRule(Exception, FailureAction.END),
)


def rule_for(error: Exception) -> FailureRule:
    return next(rule for rule in MODEL_TURN_RULES if isinstance(error, rule.error))


@dataclass(frozen=True)
class Ending:
    """How a failure ends a run: the reason given and the failure on record."""

    reason: str
    failure: AgentFailure | None


def model_turn_ending(error: Exception, completed: int, attempts: int, limit: int) -> Ending:
    """The end of a run whose model turn failed for good, after ``completed`` whole steps."""

    if isinstance(error, RunCancelled):
        return Ending("Execution was cancelled while the model turn was running.", None)
    if isinstance(error, WatchdogExpired):
        reason = (
            "WATCHDOG_MODEL_TIMEOUT: model turn exceeded "
            f"{watchdog_detail(error, 'per-turn watchdog timeout')}; "
            "the provider may be overloaded, the request may be too large for its "
            "current response time, or the network path may be degraded."
        )
        details = {**_limit_details(error), "completed_iterations": completed}
        return Ending(
            reason, AgentFailure(code="WATCHDOG_MODEL_TIMEOUT", message=reason, details=details)
        )
    if isinstance(error, TransientProviderError):
        reason = (
            f"{error.message} The provider failed {attempts} time(s) in a row "
            f"(transient_retries is {limit})."
        )
        return Ending(reason, AgentFailure.from_sdk_error(error))
    if isinstance(error, InvalidModelOutputError):
        reason = (
            f"{error.message} The model gave an unusable reply {attempts} times in a row "
            f"(invalid_output_retries is {limit})."
        )
        return Ending(reason, AgentFailure.from_sdk_error(error))
    if isinstance(error, AgentSdkError):
        return Ending(error.message, AgentFailure.from_sdk_error(error))
    failure = _unexpected("MODEL_TURN_UNEXPECTED_ERROR", error)
    return Ending(failure.message, failure)


def forwarding_ending(error: Exception) -> Ending:
    """The end of a run that could not hand the tool results to the provider."""

    if isinstance(error, RunCancelled):
        return Ending(
            "Execution was cancelled while forwarding tool results to the provider.", None
        )
    if isinstance(error, WatchdogExpired):
        limit = watchdog_detail(error, "per-turn watchdog timeout")
        return Ending(
            f"WATCHDOG_MODEL_TIMEOUT: provider tool-result continuation exceeded {limit}; the "
            "provider may be overloaded or the forwarded tool results may be too large for its "
            "current response time.",
            AgentFailure(
                code="WATCHDOG_MODEL_TIMEOUT",
                message=f"Provider tool-result continuation exceeded {limit}.",
                details=_limit_details(error),
            ),
        )
    failure = (
        AgentFailure.from_sdk_error(error)
        if isinstance(error, AgentSdkError)
        else _unexpected("MODEL_TOOL_CONTINUATION_FAILED", error)
    )
    return Ending(f"MODEL_TOOL_CONTINUATION_FAILED: {failure.message}", failure)


def watchdog_detail(expired: WatchdogExpired, label: str) -> str:
    if expired.source == "run-deadline":
        return "the run's configured deadline"
    return f"its {expired.seconds}s {label}"


def _limit_details(expired: WatchdogExpired) -> dict[str, str | float | None]:
    return {"limit": expired.source, "watchdog_seconds": expired.seconds}


def _unexpected(code: str, error: Exception) -> AgentFailure:
    return AgentFailure(
        code=code,
        message=str(error) or type(error).__name__,
        details={"error_type": type(error).__name__},
    )
