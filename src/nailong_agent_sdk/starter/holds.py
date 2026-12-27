# Copyright (c) 2026 David Michael Indraputra

"""Hold back calls that cannot be undone while the work behind them is not verified."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from ..tools.policy import SideEffectClass

_REVERSIBLE = frozenset({SideEffectClass.READ_ONLY, SideEffectClass.MUTATING})


@dataclass(frozen=True)
class HeldCall:
    """A call that may write. ``side_effect`` is None when its tool does not declare one."""

    tool: str
    side_effect: SideEffectClass | None = None
    arguments: dict[str, Any] = field(default_factory=dict)


HoldRule = Callable[[HeldCall], bool]
HoldReason = Callable[[HeldCall], str | None]
_HOLD: ContextVar[HoldReason | None] = ContextVar("nailong_call_hold", default=None)


def irreversible(call: HeldCall) -> bool:
    """The default rule: everything but reads and workspace edits, and any undeclared effect."""

    return call.side_effect not in _REVERSIBLE


@contextmanager
def holding(reason: HoldReason) -> Iterator[None]:
    """Refuse, in every run started inside this block, the calls ``reason`` gives a reason for."""

    token = _HOLD.set(reason)
    try:
        yield
    finally:
        _HOLD.reset(token)


def hold_reason(call: HeldCall) -> str | None:
    rule = _HOLD.get()
    return None if rule is None else rule(call)
