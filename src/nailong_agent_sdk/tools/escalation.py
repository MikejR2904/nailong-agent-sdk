# Copyright (c) 2026 David Michael Indraputra

"""Decide which calls a person must look at, so that the prompts that remain are worth reading.

The authorization policy says which class of decider a call needs. This module can only raise that
class, never lower it, from what the call is: its side effect, whether its target is known or a
wildcard, whether the call is unlike anything already approved, and, if the host can measure it,
how much the model's own choice of arguments varies when the decision is sampled again. A call
that crosses a line the host named is forced to a person whatever its score. The rest are scored
against two thresholds, and a fixed share of the calls that would not have been escalated is sent
to a person anyway, chosen by a seeded hash of the call id so the choice can be checked later, to
keep an estimate of how often the cheaper deciders are wrong. A budget of prompts per session
separates what to show now from what to hold for a batch; a forced call is never held back.

Every weight, threshold and forced condition is the host's: nothing here assumes how risky a call
is. The reason for each escalation is added to the rule id the approval records.
"""

from __future__ import annotations

import posixpath
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

from pydantic import Field, model_validator

from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash
from .authorization_policy import Advice, CallFeatures, DeciderClass
from .policy import side_effect_key

ESCALATION_SCHEMA_VERSION = "agent-sdk-escalation-policy-v1"
ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$"
SIDE_EFFECTS = ("read_only", "mutating", "process", "destructive")
MAX_READINGS = 1_000

type ForcedCondition = Literal[
    "destructive", "process", "unknown-path", "unresolved-argument", "novel-destructive"
]
type Delivery = Literal["now", "batch"]


class EscalationPolicy(StrictModel):
    """The host's weights, thresholds and forced conditions; none has a default value."""

    schema_version: str = ESCALATION_SCHEMA_VERSION
    policy_id: str = Field(pattern=ID_PATTERN)
    side_effect_weights: dict[str, float]
    unknown_path_weight: float = Field(ge=0)
    unresolved_argument_weight: float = Field(ge=0)
    wildcard_weight: float = Field(ge=0)
    novelty_weight: float = Field(ge=0)
    variance_weight: float = Field(ge=0)
    model_at: float = Field(ge=0)
    human_at: float = Field(ge=0)
    forced: list[ForcedCondition]
    audit_rate: float = Field(ge=0, le=1)
    seed: str = Field(min_length=1, max_length=128)
    human_budget: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def weights_name_every_side_effect_and_thresholds_are_ordered(self) -> EscalationPolicy:
        missing = sorted(set(SIDE_EFFECTS) - set(self.side_effect_weights))
        extra = sorted(set(self.side_effect_weights) - set(SIDE_EFFECTS))
        if missing or extra:
            raise ValueError(
                f"side_effect_weights must name exactly {list(SIDE_EFFECTS)}; "
                f"missing {missing}, unexpected {extra}."
            )
        if any(value < 0 for value in self.side_effect_weights.values()):
            raise ValueError("side_effect_weights must not be negative.")
        if self.human_at < self.model_at:
            raise ValueError(
                f"human_at ({self.human_at}) must not be below model_at ({self.model_at})."
            )
        return self

    @property
    def digest(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))


@dataclass(frozen=True)
class EscalationReading:
    """What the scorer made of one call: the score, the class, and every reason that raised it."""

    call_id: str
    tool: str
    score: float
    cls: DeciderClass
    reasons: tuple[str, ...]
    forced: bool
    audited: bool
    delivery: Delivery


class EscalationScorer:
    """An advisor for ``EffectivePolicy`` that raises the class a call needs.

    ``variance`` returns the share of resamples of the decision whose arguments differed, from 0 to
    1, or None when it was not measured. ``history`` holds the novelty keys already approved; call
    ``record_approved`` as calls are approved so a repeated kind of call stops looking new.
    """

    def __init__(
        self,
        policy: EscalationPolicy,
        *,
        variance: Callable[[CallFeatures], float | None] | None = None,
        history: Iterable[str] = (),
    ) -> None:
        self._policy = policy
        self._variance = variance
        self._known = set(history)
        self._lock = threading.Lock()
        self._delivered: dict[str, Delivery] = {}
        self._shown = 0
        self.readings: list[EscalationReading] = []

    @property
    def policy(self) -> EscalationPolicy:
        return self._policy

    @property
    def prompts_shown(self) -> int:
        with self._lock:
            return self._shown

    def advise(self, call: CallFeatures) -> Advice | None:
        reading = self.read(call)
        if reading is None or reading.cls.rank < DeciderClass.M.rank:
            return None
        return Advice(cls=reading.cls, tag=f"escalated:{reading.reasons[0]}")

    def read(self, call: CallFeatures) -> EscalationReading | None:
        """Score one call; None for a read-only call, which needs no approval."""

        side_effect = side_effect_key(call.side_effect)
        if side_effect == "read_only":
            return None
        policy = self._policy
        reasons: list[str] = []
        key = novelty_key(call)
        novel = key not in self._known
        score = policy.side_effect_weights.get(
            side_effect, max(policy.side_effect_weights.values())
        )
        if not call.paths_known:
            score += policy.unknown_path_weight
        unresolved = call.unresolved_arguments()
        if unresolved:
            score += policy.unresolved_argument_weight * len(unresolved)
        if any(_has_wildcard(path) for path in call.paths):
            score += policy.wildcard_weight
            reasons.append("wildcard-target")
        if novel:
            score += policy.novelty_weight
        spread = None if self._variance is None else self._variance(call)
        if spread is not None:
            score += policy.variance_weight * min(max(spread, 0.0), 1.0)
        forced = self._forced(call, novel, bool(unresolved))
        reasons = [f"forced-{name}" for name in forced] + reasons
        if score >= policy.human_at:
            cls = DeciderClass.H
            reasons.append("score-high")
        elif score >= policy.model_at:
            cls = DeciderClass.M
            reasons.append("score-medium")
        else:
            cls = DeciderClass.D
        if forced:
            cls = DeciderClass.H
        audited = self._audited(call.call_id)
        if audited and cls.rank < DeciderClass.H.rank:
            cls = DeciderClass.H
            reasons.insert(0, "audit")
        if not reasons:
            reasons.append("score-low")
        delivery = self._deliver(call.call_id, cls, bool(forced))
        reading = EscalationReading(
            call_id=call.call_id,
            tool=call.tool,
            score=round(score, 6),
            cls=cls,
            reasons=tuple(reasons),
            forced=bool(forced),
            audited=audited,
            delivery=delivery,
        )
        with self._lock:
            if len(self.readings) < MAX_READINGS:
                self.readings.append(reading)
        return reading

    def record_approved(self, call: CallFeatures) -> None:
        with self._lock:
            self._known.add(novelty_key(call))

    def _forced(self, call: CallFeatures, novel: bool, unresolved: bool) -> list[str]:
        wanted = set(self._policy.forced)
        found: list[str] = []
        if "destructive" in wanted and call.side_effect == "destructive":
            found.append("destructive")
        if "process" in wanted and call.side_effect == "process":
            found.append("process")
        if "unknown-path" in wanted and not call.paths_known:
            found.append("unknown-path")
        if "unresolved-argument" in wanted and unresolved:
            found.append("unresolved-argument")
        if "novel-destructive" in wanted and novel and call.side_effect == "destructive":
            found.append("novel-destructive")
        return found

    def _audited(self, call_id: str) -> bool:
        rate = self._policy.audit_rate
        if rate <= 0 or not call_id:
            return False
        digest = sha256(f"{self._policy.seed}|{call_id}".encode()).digest()
        return int.from_bytes(digest[:8], "big") / 2**64 < rate

    def _deliver(self, call_id: str, cls: DeciderClass, forced: bool) -> Delivery:
        if cls is not DeciderClass.H:
            return "now"
        with self._lock:
            if call_id in self._delivered:
                return self._delivered[call_id]
            budget = self._policy.human_budget
            delivery: Delivery = "now"
            if not forced and budget is not None and self._shown >= budget:
                delivery = "batch"
            else:
                self._shown += 1
            self._delivered[call_id] = delivery
            return delivery


def audited_call(policy: EscalationPolicy, call_id: str) -> bool:
    """Whether a call id is in the audit sample, for checking a recorded escalation later."""

    return EscalationScorer(policy)._audited(call_id)


def novelty_key(call: CallFeatures) -> str:
    """The kind of call, for deciding whether it is new: the tool and the directories it touches."""

    parents = sorted({posixpath.dirname(path.replace("\\", "/")) for path in call.paths})
    return f"{call.tool}|{','.join(parents)}"


def _has_wildcard(path: str) -> bool:
    return any(mark in path for mark in "*?[")
