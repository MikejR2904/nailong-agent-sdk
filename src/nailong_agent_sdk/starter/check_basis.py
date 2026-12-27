# Copyright (c) 2026 David Michael Indraputra

"""What a verdict rests on, and how far that is from the worker it judges.

A second opinion from the model that did the work tends to share its mistakes, and models of
different makers share many too. So support is counted by kind of evidence, not by number of
opinions: a program that ran, a person, or a model other than the worker's.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

CheckMethod = Literal["program", "model", "human", "undeclared"]


class Independence(StrEnum):
    """How a check differs from the worker, the furthest first."""

    HUMAN = "a person"
    PROGRAM = "a program"
    OTHER_MODEL = "a different model"
    SAME_MODEL = "the same model"
    UNDECLARED = "undeclared"


_ORDER = tuple(Independence)
_EXTRA = frozenset({Independence.HUMAN, Independence.PROGRAM, Independence.OTHER_MODEL})


@dataclass(frozen=True)
class CheckBasis:
    """What one check used: its method, the ``models`` that may have answered, its run and the
    tools it called. A model check with no tools judged from the text it was shown."""

    method: CheckMethod
    name: str
    models: tuple[str, ...] = ()
    run_id: str | None = None
    tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class CheckSupport:
    basis: CheckBasis
    independence: Independence

    def payload(self) -> dict[str, Any]:
        return {
            "method": self.basis.method,
            "name": self.basis.name,
            "models": list(self.basis.models),
            "run_id": self.basis.run_id,
            "tools": list(self.basis.tools),
            "independence": self.independence.value,
        }


def support_of(
    bases: Iterable[CheckBasis], worker_models: Sequence[str]
) -> tuple[CheckSupport, ...]:
    return tuple(CheckSupport(basis, _independence(basis, worker_models)) for basis in bases)


def kinds_of_support(support: Iterable[CheckSupport]) -> tuple[Independence, ...]:
    """The different kinds of evidence that count as extra support, the furthest from the worker
    first. Two checks of one kind count once, and a check by the worker's own model not at all."""

    found = {item.independence for item in support} & _EXTRA
    return tuple(kind for kind in _ORDER if kind in found)


def model_names(agent: Any) -> tuple[str, ...]:
    """The models that may answer for an agent, its fallbacks included; empty when it says none."""

    return tuple(getattr(agent, "model_names", ()))


def _independence(basis: CheckBasis, worker_models: Sequence[str]) -> Independence:
    if basis.method == "human":
        return Independence.HUMAN
    if basis.method == "program":
        return Independence.PROGRAM
    if basis.method == "undeclared" or not basis.models or not worker_models:
        return Independence.UNDECLARED
    workers = {name.casefold() for name in worker_models}
    shared = workers & {name.casefold() for name in basis.models}
    return Independence.SAME_MODEL if shared else Independence.OTHER_MODEL
