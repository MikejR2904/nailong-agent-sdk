# Copyright (c) 2026 David Michael Indraputra

"""What an agent declares before a consequential call, and how a call is paired with it.

A declaration states the goal a call serves, the observations the agent relied on, the conclusion
it drew from them, the call it will make and what it expects to happen. It is written before the
call runs. Pairing is a pure rule over the order of declarations and calls, so the live executor
and the after-the-fact checker apply the same one. A declaration must name the arguments an
approval of the call would be bound to: none for a read, the target arguments the tool declares
for a mutating call, and every argument otherwise, so a declaration cannot be a wildcard for the
tool.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from ..foundations.contracts import StrictModel
from .policy import SideEffectClass

DECLARE_DECISION_TOOL = "declare_decision"
DECISION_CAPABILITY = "decisions.declare"
DECISION_NOT_DECLARED = "DECISION_NOT_DECLARED"
DECISION_DIFFERS = "DECISION_DIFFERS_FROM_DECLARED"
MAX_BASIS = 16
MAX_ALTERNATIVES = 8
MAX_TEXT_CHARS = 2_000
MAX_ID_CHARS = 200
ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$"
_TIERS = (
    SideEffectClass.READ_ONLY,
    SideEffectClass.MUTATING,
    SideEffectClass.PROCESS,
    SideEffectClass.DESTRUCTIVE,
)


class DecisionConclusion(StrictModel):
    """What the agent concluded: a subject, the value it settled on and the host check for it."""

    subject: str = Field(min_length=1, max_length=MAX_ID_CHARS)
    value: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    check: str | None = Field(default=None, min_length=1, max_length=128)


class DecisionAction(StrictModel):
    """The call the agent will make; the arguments given are the ones that must match."""

    tool: str = Field(min_length=1, max_length=MAX_ID_CHARS)
    arguments: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def is_not_a_declaration(self) -> DecisionAction:
        if self.tool == DECLARE_DECISION_TOOL:
            raise ValueError(f'A decision cannot declare a call to "{DECLARE_DECISION_TOOL}".')
        return self


class DecisionExpectation(StrictModel):
    """How the call is expected to end, and the host check on what it returns, if any."""

    status: Literal["succeeded", "failed"] = "succeeded"
    check: str | None = Field(default=None, min_length=1, max_length=128)


class DecisionAssumption(StrictModel):
    """A choice the request left open that the decision settles, and the question it answers.

    ``alternatives`` and ``consequence`` are as in a support declaration: the other values that
    would also satisfy the request and what differs if one is chosen.
    """

    id: str = Field(pattern=ID_PATTERN)
    resolves: str = Field(pattern=ID_PATTERN)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    alternatives: list[str] = Field(default_factory=list, max_length=MAX_ALTERNATIVES)
    consequence: str | None = Field(default=None, min_length=1, max_length=MAX_TEXT_CHARS)

    @field_validator("alternatives")
    @classmethod
    def alternatives_are_distinct_texts(cls, value: list[str]) -> list[str]:
        if any(not item.strip() or len(item) > MAX_TEXT_CHARS for item in value):
            raise ValueError(f"Each alternative must be 1 to {MAX_TEXT_CHARS} characters of text.")
        if len(set(value)) != len(value):
            raise ValueError("The alternatives of an assumption must be distinct.")
        return value


class DecisionDeclaration(StrictModel):
    """One declared decision, the record $J(d)$: the goal, the observations relied on, the
    requirements it serves, the assumptions it makes, the conclusion drawn, the intended call and
    the expected effect."""

    id: str = Field(pattern=ID_PATTERN)
    goal: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    basis: list[str] = Field(default_factory=list, max_length=MAX_BASIS)
    serves: list[str] = Field(default_factory=list, max_length=MAX_BASIS)
    assumes: list[DecisionAssumption] = Field(default_factory=list, max_length=MAX_BASIS)
    conclusion: DecisionConclusion
    action: DecisionAction
    expect: DecisionExpectation = Field(default_factory=DecisionExpectation)
    revises: str | None = Field(default=None, pattern=ID_PATTERN)

    @model_validator(mode="after")
    def basis_is_distinct_and_revision_is_not_self(self) -> DecisionDeclaration:
        repeated = sorted({item for item in self.basis if self.basis.count(item) > 1})
        if repeated:
            raise ValueError(f'Decision "{self.id}" lists observations twice: {repeated}.')
        if self.revises == self.id:
            raise ValueError(f'Decision "{self.id}" cannot revise itself.')
        twice = sorted({item for item in self.serves if self.serves.count(item) > 1})
        if twice:
            raise ValueError(f'Decision "{self.id}" lists requirements twice: {twice}.')
        names = [item.id for item in self.assumes]
        twice = sorted({item for item in names if names.count(item) > 1})
        if twice:
            raise ValueError(f'Decision "{self.id}" declares assumptions twice: {twice}.')
        return self


class PairingKind(StrEnum):
    MATCHED = "matched"
    DIFFERS = "differs"
    UNDECLARED = "undeclared"


@dataclass(frozen=True)
class Pairing:
    """How one call related to the declarations before it."""

    kind: PairingKind
    declaration: DecisionDeclaration | None = None


@dataclass
class DeclarationBook:
    """Declarations in the order they were made, each usable by one call."""

    declared: list[DecisionDeclaration] = field(default_factory=list)
    used: set[str] = field(default_factory=set)

    def declare(self, declaration: DecisionDeclaration) -> None:
        if any(item.id == declaration.id for item in self.declared):
            raise ValueError(f'Decision id "{declaration.id}" was already declared in this run.')
        self.declared.append(declaration)

    def pair(
        self,
        tool: str,
        arguments: dict[str, Any],
        side_effect: SideEffectClass,
        target_arguments: Sequence[str] = (),
    ) -> Pairing:
        """Use the oldest unused declaration this call fulfils; otherwise say why none does."""

        unused = [item for item in self.declared if item.id not in self.used]
        for declaration in unused:
            if action_matches(declaration.action, tool, arguments, side_effect, target_arguments):
                self.used.add(declaration.id)
                return Pairing(PairingKind.MATCHED, declaration)
        if unused:
            return Pairing(PairingKind.DIFFERS, unused[-1])
        return Pairing(PairingKind.UNDECLARED)

    def unused(self) -> list[DecisionDeclaration]:
        return [item for item in self.declared if item.id not in self.used]


def action_matches(
    action: DecisionAction,
    tool: str,
    arguments: dict[str, Any],
    side_effect: SideEffectClass,
    target_arguments: Sequence[str] = (),
) -> bool:
    """The tool is the declared one, every declared argument has the declared value, and the
    declaration names every argument the call's side-effect class binds."""

    if action.tool != tool or unbound_arguments(action, arguments, side_effect, target_arguments):
        return False
    return all(
        key in arguments and arguments[key] == value for key, value in action.arguments.items()
    )


def bound_arguments(
    arguments: dict[str, Any], side_effect: SideEffectClass, target_arguments: Sequence[str] = ()
) -> set[str]:
    """The arguments an approval of this call is bound to, which a declaration must name."""

    if side_effect is SideEffectClass.READ_ONLY:
        return set()
    if side_effect is SideEffectClass.MUTATING:
        named = {name for name in target_arguments if name in arguments}
        if named:
            return named
    return set(arguments)


def unbound_arguments(
    action: DecisionAction,
    arguments: dict[str, Any],
    side_effect: SideEffectClass,
    target_arguments: Sequence[str] = (),
) -> list[str]:
    """The bound arguments of the call that the declaration leaves out, sorted."""

    return sorted(bound_arguments(arguments, side_effect, target_arguments) - set(action.arguments))


def requires_declaration(
    side_effect: SideEffectClass, required_from: SideEffectClass | None
) -> bool:
    """Whether a call of this side-effect class needs a declaration under the given threshold."""

    if required_from is None:
        return False
    return _TIERS.index(side_effect) >= _TIERS.index(required_from)


def describe_action(tool: str, arguments: dict[str, Any]) -> str:
    shown = ", ".join(f"{key}={_short(value)}" for key, value in sorted(arguments.items())[:4])
    return f'"{tool}"({shown})'


def _short(value: Any, limit: int = 40) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"
