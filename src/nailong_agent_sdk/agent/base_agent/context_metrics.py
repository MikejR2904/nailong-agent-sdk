# Copyright (c) 2026 David Michael Indraputra

"""The metrics a run records about the context it gives the model."""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from ...memory.context_projection import ContextProjection
from ...memory.episode_models import CompactionStrategy
from ...observability.metrics import record_metric_unavailable, record_metric_value
from ...observability.telemetry_models import TelemetryContext
from ...observability.telemetry_store import TelemetryStore


class ContextMetrics:
    """Writes the context metrics of one step."""

    def __init__(self, store: TelemetryStore, context: TelemetryContext, iteration: int) -> None:
        self._store = store
        self._context = context
        self._iteration = iteration

    def record_budget(self, projection: ContextProjection) -> None:
        used = projection.metadata.estimated_tokens
        budget = projection.metadata.context_token_budget
        step = {"iteration": self._iteration}
        estimate = {**step, "kind": "sdk-estimate"}
        self._value("context.estimated_input_tokens", used, "tokens", estimate)
        self._value("context.working_budget_tokens", budget, "tokens", step)
        self._value(
            "context.remaining_working_budget_tokens", max(budget - used, 0), "tokens", estimate
        )

    def record_compaction(self, projection: ContextProjection) -> None:
        strategy = projection.compaction.strategy
        dossier = projection.compaction.dossier
        if strategy is CompactionStrategy.PASK:
            self._record_pask(projection, dossier)
        elif strategy in (CompactionStrategy.EXACT_PCKP, CompactionStrategy.LEARNED_PCKP):
            solver = dossier.get("solver")
            if isinstance(solver, dict):
                self._record_exact(projection, dossier, solver)

    def _record_pask(self, projection: ContextProjection, dossier: dict[str, Any]) -> None:
        retained = dossier.get("retained_episode_ids", [])
        mandatory = dossier.get("mandatory_episode_ids", [])
        compacted = len(projection.compaction.compacted_episode_ids)
        details = {
            "iteration": self._iteration,
            "strategy": projection.compaction.strategy.value,
        }
        self._value("context.pask_compaction_count", 1, "count", details)
        self._value("context.pask_retained_episode_count", len(retained), "count", details)
        self._value("context.pask_compacted_episode_count", compacted, "count", details)
        rate = "context.pask_mandatory_retention_rate"
        if mandatory:
            kept = len(set(mandatory) & set(retained))
            self._value(rate, kept / len(mandatory), "ratio", details)
        else:
            self._missing(
                rate,
                "ratio",
                "No mandatory episode IDs were present in this PASK decision.",
                details,
            )

    def _record_exact(
        self, projection: ContextProjection, dossier: dict[str, Any], solver: dict[str, Any]
    ) -> None:
        details = {
            "iteration": self._iteration,
            "strategy": projection.compaction.strategy.value,
            "problem_hash": solver.get("problem_hash"),
            "solver_status": solver.get("status"),
        }
        retained = len(dossier.get("retained_episode_ids", []))
        self._value("context.exact_pckp_compaction_count", 1, "count", details)
        self._value("context.exact_pckp_retained_episode_count", retained, "count", details)
        branch_nodes = solver.get("branch_nodes")
        if isinstance(branch_nodes, int):
            self._value("context.exact_pckp_branch_node_count", branch_nodes, "count", details)
        name = "context.exact_pckp_optimality_gap"
        gap = _number(solver.get("optimality_gap"))
        if gap is None:
            reason = "Exact compaction solver did not provide a numeric gap certificate."
            self._missing(name, "utility", reason, details)
        else:
            self._value(name, gap, "utility", details)

    def _value(self, name: str, value: float, unit: str, details: dict[str, Any]) -> None:
        record_metric_value(self._store, self._context, name, float(value), unit, details=details)

    def _missing(self, name: str, unit: str, reason: str, details: dict[str, Any]) -> None:
        record_metric_unavailable(self._store, self._context, name, unit, reason, details=details)


def _number(value: Any) -> float | None:
    try:
        return float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError):
        return None
