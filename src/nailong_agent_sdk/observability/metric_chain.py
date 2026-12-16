# Copyright (c) 2026 David Michael Indraputra

"""Make a run's metric observations tamper-evident, and check them.

An event is hash-chained in the telemetry ledger, so editing or removing one is detected and the
ledger can be checkpointed and mirrored. A metric observation used to sit in a table the chain
did not cover: its value could be edited or the row deleted and the run report still read as
intact. Each observation now carries a sequence number within its run and the hash of the one
before it, and the head of that chain is committed to the telemetry ledger as a
``metrics.committed`` event, so the checkpoints, tree heads and recorder that protect the ledger
protect the metrics too. This module holds the hash and the check; the store keeps the rows.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.jcs import jcs_hash

if TYPE_CHECKING:
    from .telemetry_store import TelemetryStore

METRIC_CHAIN_SCHEMA = "metric-chain-v1"
METRICS_COMMITTED_EVENT = "metrics.committed"


class MetricChainVerdict(StrEnum):
    MATCHES = "matches"
    ADVANCED = "advanced"
    NO_METRICS = "no-metrics"
    NOT_COMMITTED = "not-committed"
    LEGACY = "legacy"
    CHAIN_BROKEN = "chain-broken"
    TRUNCATED = "truncated"
    DIVERGED = "diverged"
    UNVERIFIABLE = "unverifiable"


_OK = frozenset(
    {MetricChainVerdict.MATCHES, MetricChainVerdict.ADVANCED, MetricChainVerdict.NO_METRICS}
)


@dataclass(frozen=True)
class MetricRow:
    """One observation as the store keeps it, with its place in the chain."""

    sequence: int | None
    previous_hash: str | None
    integrity_hash: str | None
    definition_sha256: str | None
    run_id: str
    observation_json: str


class MetricChainVerification(StrictModel):
    verdict: MetricChainVerdict
    detail: str
    observations: int = Field(ge=0)
    committed: int = Field(default=0, ge=0)
    legacy_unchained: int = Field(default=0, ge=0)
    definitions_changed: list[str] = Field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.verdict in _OK


def metric_hash(
    run_id: str,
    sequence: int,
    previous_hash: str | None,
    definition_sha256: str | None,
    observation: dict[str, Any],
) -> str:
    return jcs_hash(
        {
            "schema": METRIC_CHAIN_SCHEMA,
            "run_id": run_id,
            "sequence": sequence,
            "previous_hash": previous_hash,
            "definition_sha256": definition_sha256,
            "observation": observation,
        }
    )


def verify_metric_chain(telemetry: TelemetryStore, run_id: str) -> MetricChainVerification:
    """Walk a run's metric chain and compare it with every head the ledger committed."""

    chained, legacy = telemetry.metric_chain_rows(run_id)
    try:
        commits = telemetry.metric_commits(run_id)
    except (sqlite3.Error, ValueError) as error:
        return _result(
            MetricChainVerdict.UNVERIFIABLE,
            f"The ledger cannot be read to find the committed heads ({type(error).__name__}: "
            f"{error}).",
            len(chained),
            legacy=legacy,
        )
    if not chained and commits:
        return _result(
            MetricChainVerdict.TRUNCATED,
            f"The ledger committed {commits[-1][0]} observation(s) but none remain.",
            0,
            committed=commits[-1][0],
            legacy=legacy,
        )
    if not chained and not legacy:
        return _result(MetricChainVerdict.NO_METRICS, "The run recorded no metric observation.", 0)
    broken = _walk(run_id, chained)
    if broken is not None:
        return _result(MetricChainVerdict.CHAIN_BROKEN, broken, len(chained), legacy=legacy)
    changed = telemetry.changed_metric_definitions(run_id)
    if not chained:
        return _result(
            MetricChainVerdict.LEGACY,
            f"All {legacy} observation(s) were recorded before metrics were chained, so nothing "
            "proves they are unchanged.",
            0,
            legacy=legacy,
        )
    if not commits:
        return _result(
            MetricChainVerdict.NOT_COMMITTED,
            f"{len(chained)} observation(s) are chained but no head was committed to the "
            "ledger, so the chain can be cut or rewritten undetected.",
            len(chained),
            legacy=legacy,
            changed=changed,
        )
    by_sequence = {row.sequence: row.integrity_hash for row in chained}
    for sequence, head in commits:
        if sequence > len(chained) or sequence not in by_sequence:
            return _result(
                MetricChainVerdict.TRUNCATED,
                f"The ledger committed {sequence} observation(s) but only {len(chained)} remain.",
                len(chained),
                committed=sequence,
                legacy=legacy,
                changed=changed,
            )
        if by_sequence[sequence] != head:
            return _result(
                MetricChainVerdict.DIVERGED,
                f"Observation {sequence} does not hash to the head the ledger committed.",
                len(chained),
                committed=sequence,
                legacy=legacy,
                changed=changed,
            )
    committed = commits[-1][0]
    if committed < len(chained):
        return _result(
            MetricChainVerdict.ADVANCED,
            f"{len(chained) - committed} observation(s) were recorded after the last commit.",
            len(chained),
            committed=committed,
            legacy=legacy,
            changed=changed,
        )
    return _result(
        MetricChainVerdict.MATCHES,
        f"All {len(chained)} observation(s) chain to the head the ledger committed.",
        len(chained),
        committed=committed,
        legacy=legacy,
        changed=changed,
    )


def _walk(run_id: str, rows: list[MetricRow]) -> str | None:
    previous: str | None = None
    for expected, row in enumerate(rows, start=1):
        if row.sequence != expected:
            return (
                f"Observation {expected} is missing: the next one is numbered {row.sequence}, "
                "so a row was removed or inserted."
            )
        if row.previous_hash != previous:
            return f"Observation {expected} names a different predecessor than the one before it."
        if row.run_id != run_id:
            return f'Observation {expected} belongs to run "{row.run_id}", not "{run_id}".'
        try:
            observation = json.loads(row.observation_json)
        except ValueError:
            return f"Observation {expected} is not valid JSON."
        if not isinstance(observation, dict) or observation.get("run_id") != run_id:
            return f"Observation {expected} names a different run inside its record."
        if row.integrity_hash != metric_hash(
            run_id, expected, previous, row.definition_sha256, observation
        ):
            return f"Observation {expected} was edited: it no longer hashes to its own digest."
        previous = row.integrity_hash
    return None


def _result(
    verdict: MetricChainVerdict,
    detail: str,
    observations: int,
    *,
    committed: int = 0,
    legacy: int = 0,
    changed: list[str] | None = None,
) -> MetricChainVerification:
    return MetricChainVerification(
        verdict=verdict,
        detail=detail,
        observations=observations,
        committed=committed,
        legacy_unchained=legacy,
        definitions_changed=changed or [],
    )
