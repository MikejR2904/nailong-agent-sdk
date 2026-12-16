# Copyright (c) 2026 David Michael Indraputra

"""Which class of decider a consequential call needs, as data the host can read and audit.

A rule names conditions over deterministic features of a call and the weakest class of decider
that may approve it: ``D`` a deterministic check, ``M`` a model's judgement, ``H`` a person. The
first matching rule wins and each rule has an id, so a decision can say which rule required it.
A call no rule matches needs the policy's default class, which is ``H`` unless the policy says
otherwise.

A feature can be unknown: a derived feature the deriver could not settle, or an argument too large
or too structured to compare. A rule that would match for some value of its unknown features is
possibly matching, and the call needs the highest class among the possibly matching rules before
the first rule that matches outright and that rule (or the default). So the class is never below
what the policy would ask for any value of the unknown features.

Several policies combine as a floor: the host's configuration and a single run can each carry one
and the class a call needs is the highest any of them asks for. A run can raise what the
configuration requires and can never lower it. A model's advice is accepted the same way: it can
raise the class and cannot lower it.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field, model_validator

from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash
from ..foundations.identifiers import require_unique
from ..observability.telemetry_models import TelemetryAuthority

ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$"
MAX_RULES = 200
MAX_ARGUMENT_FEATURE_CHARS = 200
MAX_RULE_LIST = 32
BUILT_IN_FEATURES = frozenset({"tool", "capability", "side_effect", "path", "role"})
ARGUMENT_PREFIX = "arg:"
DERIVED_PREFIX = "x:"


class DeciderClass(StrEnum):
    """The class of whoever decides: a deterministic check, a model or a person."""

    D = "D"
    M = "M"
    H = "H"

    @property
    def rank(self) -> int:
        return _RANK[self]


_RANK = {DeciderClass.D: 0, DeciderClass.M: 1, DeciderClass.H: 2}
_FROM_AUTHORITY = {
    TelemetryAuthority.HUMAN: DeciderClass.H,
    TelemetryAuthority.MODEL_MEDIATED: DeciderClass.M,
}


def class_of(authority: TelemetryAuthority | str | None) -> DeciderClass:
    """The class an authority counts as; anything but a model or a person is ``D``."""

    if authority is None:
        return DeciderClass.D
    return _FROM_AUTHORITY.get(TelemetryAuthority(authority), DeciderClass.D)


class PolicyRule(StrictModel):
    """One rule: when every condition holds, the call needs at least ``required``.

    ``checks`` names host checks that must also pass, so a rule can ask for a deterministic check
    and a person together. ``approvers`` limits who may decide to the identities listed.
    ``bind_content`` ties an approval to the exact arguments, so approving one write to a
    protected path does not approve another content at that path.
    """

    id: str = Field(pattern=ID_PATTERN)
    required: DeciderClass
    description: str = Field(default="", max_length=500)
    when: dict[str, str | list[str]] = Field(default_factory=dict)
    checks: list[str] = Field(default_factory=list, max_length=MAX_RULE_LIST)
    approvers: list[str] = Field(default_factory=list, max_length=MAX_RULE_LIST)
    bind_content: bool = False

    @model_validator(mode="after")
    def conditions_name_known_features(self) -> PolicyRule:
        for key, expected in self.when.items():
            known = (
                key in BUILT_IN_FEATURES
                or (key.startswith(ARGUMENT_PREFIX) and len(key) > len(ARGUMENT_PREFIX))
                or (key.startswith(DERIVED_PREFIX) and len(key) > len(DERIVED_PREFIX))
            )
            if not known:
                raise ValueError(
                    f'Rule "{self.id}" conditions on "{key}", which is not a feature: use '
                    f'{sorted(BUILT_IN_FEATURES)}, "{ARGUMENT_PREFIX}<argument>" or '
                    f'"{DERIVED_PREFIX}<derived feature>".'
                )
            if not expected or (isinstance(expected, list) and not all(expected)):
                raise ValueError(f'Rule "{self.id}" has an empty value for "{key}".')
        for name, values in (("checks", self.checks), ("approvers", self.approvers)):
            if any(not value.strip() for value in values):
                raise ValueError(f'Rule "{self.id}" has an empty entry in {name}.')
            require_unique(values, f'Rule "{self.id}" {name}')
        return self


class AuthorizationPolicy(StrictModel):
    """Ordered rules and the class that applies when none matches."""

    policy_id: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=64)
    rules: list[PolicyRule] = Field(default_factory=list, max_length=MAX_RULES)
    default_required: DeciderClass = DeciderClass.H
    default_rule_id: str = Field(default="default", pattern=ID_PATTERN)

    @model_validator(mode="after")
    def rule_ids_are_distinct(self) -> AuthorizationPolicy:
        require_unique([rule.id for rule in self.rules], "Authorization rule ids")
        if self.default_rule_id in {rule.id for rule in self.rules}:
            raise ValueError(f'The default rule id "{self.default_rule_id}" is also a rule id.')
        return self

    @property
    def digest(self) -> str:
        dumped = self.model_dump(mode="json")
        for rule in dumped["rules"]:
            for name, empty in (("checks", []), ("approvers", []), ("bind_content", False)):
                if rule[name] == empty:
                    del rule[name]
        return canonical_hash(dumped)

    @classmethod
    def load(cls, path: Path) -> AuthorizationPolicy:
        """Read a policy from a JSON file; the error names the file."""

        try:
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError as error:
            raise ValueError(f'Authorization policy "{path}" is invalid: {error}') from error


@dataclass(frozen=True)
class CallFeatures:
    """What the rules can see of one call."""

    tool: str
    capability: str
    side_effect: str
    paths: tuple[str, ...]
    arguments: Mapping[str, Any]
    paths_known: bool = True
    role: str = ""
    call_id: str = ""

    def unresolved_arguments(self) -> frozenset[str]:
        return frozenset(
            f"{ARGUMENT_PREFIX}{name}"
            for name, value in self.arguments.items()
            if f"{ARGUMENT_PREFIX}{name}" not in self.mapping()
        )

    def mapping(self) -> dict[str, Any]:
        found: dict[str, Any] = {
            "tool": self.tool,
            "capability": self.capability,
            "side_effect": self.side_effect or None,
            "role": self.role or None,
            "path": [path.replace("\\", "/") for path in self.paths],
        }
        for name, value in self.arguments.items():
            if isinstance(value, bool | int | float) or (
                isinstance(value, str) and len(value) <= MAX_ARGUMENT_FEATURE_CHARS
            ):
                found[f"{ARGUMENT_PREFIX}{name}"] = value
        return found


@dataclass(frozen=True)
class Requirement:
    """The class a call needs, the rule that required it and the policy it came from."""

    cls: DeciderClass
    rule_id: str
    policy_id: str
    advised: bool = False
    unresolved: tuple[str, ...] = ()
    checks: tuple[str, ...] = ()
    approvers: tuple[str, ...] | None = None
    bind_content: bool = False


@dataclass(frozen=True)
class Advice:
    """A class an advisor says a call needs, and a short tag naming why."""

    cls: DeciderClass
    tag: str


type Deriver = Callable[[CallFeatures], Mapping[str, str | None]]
type Advisor = Callable[[CallFeatures], Advice | None]
type HostCheck = Callable[[CallFeatures], bool]


class EffectivePolicy:
    """The policies in force for a run, combined so that no one of them can be lowered."""

    def __init__(
        self,
        policies: Sequence[AuthorizationPolicy],
        *,
        derive: Deriver | None = None,
        checks: Mapping[str, HostCheck] | None = None,
        advisor: Advisor | None = None,
    ) -> None:
        if not policies:
            raise ValueError("An effective policy needs at least one authorization policy.")
        self._policies = list(policies)
        self._derive = derive
        self._checks = dict(checks or {})
        self._advisor = advisor

    @classmethod
    def of(
        cls,
        *policies: AuthorizationPolicy | None,
        derive: Deriver | None = None,
        checks: Mapping[str, HostCheck] | None = None,
        advisor: Advisor | None = None,
    ) -> EffectivePolicy | None:
        """The combination of the policies given, or None when there are none."""

        present = [policy for policy in policies if policy is not None]
        return cls(present, derive=derive, checks=checks, advisor=advisor) if present else None

    def failed_checks(self, required: Requirement, call: CallFeatures) -> list[str]:
        """A sentence for each check the requirement names that is not registered, raises or
        fails; an empty list when every one passes."""

        failed: list[str] = []
        for name in required.checks:
            check = self._checks.get(name)
            if check is None:
                failed.append(f'check "{name}" is not registered, so it cannot pass')
                continue
            try:
                passed = check(call)
            except Exception as error:
                failed.append(f'check "{name}" raised {type(error).__name__}: {error}')
                continue
            if not passed:
                failed.append(f'check "{name}" rejected the call')
        return failed

    @property
    def policies(self) -> list[AuthorizationPolicy]:
        return list(self._policies)

    def required_for(
        self, call: CallFeatures, *, advice: DeciderClass | None = None
    ) -> Requirement:
        """The class the call needs: the highest any policy asks for, raised by advice."""

        features = call.mapping()
        unknown = set(call.unresolved_arguments())
        if not call.paths_known:
            unknown.add("path")
        if not call.side_effect:
            unknown.add("side_effect")
        for key, value in (self._derive(call) if self._derive is not None else {}).items():
            if value is None:
                unknown.add(f"{DERIVED_PREFIX}{key}")
            else:
                features[f"{DERIVED_PREFIX}{key}"] = value
        found = [_first_match(policy, features, frozenset(unknown)) for policy in self._policies]
        best = _combined(found)
        if advice is not None and advice.rank > best.cls.rank:
            return replace(best, cls=advice, advised=True)
        if advice is None and self._advisor is not None:
            given = self._advisor(call)
            if given is not None and given.cls.rank > best.cls.rank:
                return replace(
                    best, cls=given.cls, advised=True, rule_id=f"{best.rule_id}+{given.tag}"
                )
        return best


def _first_match(
    policy: AuthorizationPolicy, features: Mapping[str, Any], unknown: frozenset[str]
) -> Requirement:
    possible: list[tuple[PolicyRule, tuple[str, ...]]] = []
    matched: PolicyRule | None = None
    settled = Requirement(policy.default_required, policy.default_rule_id, policy.policy_id)
    for rule in policy.rules:
        outcomes = {
            key: _holds(key, expected, features, unknown) for key, expected in rule.when.items()
        }
        if False in outcomes.values():
            continue
        open_keys = tuple(sorted(key for key, held in outcomes.items() if held is None))
        if open_keys:
            possible.append((rule, open_keys))
            continue
        matched = rule
        settled = Requirement(rule.required, rule.id, policy.policy_id)
        break
    contributing = [rule for rule, _ in possible] + ([matched] if matched is not None else [])
    extras = _extras(contributing)
    raising = [item for item in possible if item[0].required.rank > settled.cls.rank]
    if not raising:
        return replace(settled, **extras)
    rule, _ = max(raising, key=lambda item: item[0].required.rank)
    unresolved = tuple(sorted({key for _, keys in raising for key in keys}))
    return Requirement(rule.required, rule.id, policy.policy_id, unresolved=unresolved, **extras)


def _extras(rules: Sequence[PolicyRule]) -> dict[str, Any]:
    checks = tuple(dict.fromkeys(name for rule in rules for name in rule.checks))
    return {
        "checks": checks,
        "approvers": _intersection([tuple(rule.approvers) for rule in rules if rule.approvers]),
        "bind_content": any(rule.bind_content for rule in rules),
    }


def _intersection(lists: Sequence[tuple[str, ...]]) -> tuple[str, ...] | None:
    if not lists:
        return None
    allowed = set(lists[0]).intersection(*lists[1:])
    return tuple(name for name in lists[0] if name in allowed)


def _combined(found: Sequence[Requirement]) -> Requirement:
    best = max(found, key=lambda item: item.cls.rank)
    return replace(
        best,
        checks=tuple(dict.fromkeys(name for item in found for name in item.checks)),
        approvers=_intersection([item.approvers for item in found if item.approvers is not None]),
        bind_content=any(item.bind_content for item in found),
    )


def _holds(
    key: str, expected: str | list[str], features: Mapping[str, Any], unknown: frozenset[str]
) -> bool | None:
    allowed = [expected] if isinstance(expected, str) else expected
    actual = features.get(key)
    if actual is None:
        if key in unknown or (key.startswith(DERIVED_PREFIX) and key not in features):
            return None
        return False
    if key == "path":
        if key in unknown:
            return None
        return any(fnmatch.fnmatchcase(path, pattern) for path in actual for pattern in allowed)
    return str(actual) in allowed


def shortfall(
    required: Requirement, decider: TelemetryAuthority | str | None, decider_name: str | None
) -> str | None:
    """A sentence saying why a decision falls short of the requirement, or None when it does not."""

    given = class_of(decider)
    who = decider_name or "the decider"
    if given.rank < required.cls.rank:
        return (
            f'Rule "{required.rule_id}" of policy "{required.policy_id}" needs a '
            f"{required.cls.value} decision; {who} decided as {given.value}."
        )
    if required.approvers is not None and decider_name not in required.approvers:
        allowed = ", ".join(required.approvers) or "nobody"
        return (
            f'Rule "{required.rule_id}" of policy "{required.policy_id}" lets only {allowed} '
            f"decide; {who} is not one of them."
        )
    return None
