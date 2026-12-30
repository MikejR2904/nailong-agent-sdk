# Copyright (c) 2026 David Michael Indraputra

"""Run a blocking function in a detached daemon thread and await its result.
- Executes `function(*args, **kwargs)` on a new daemon thread under a copy of the caller's context.
- Returns or raises the outcome via an asyncio Future scheduled back on the event loop.
- If the awaiting task is cancelled, the thread keeps running but its result is dropped.
- A closed loop is ignored safely, so abandoned calls never block shutdown."""

from __future__ import annotations

import asyncio
import contextvars
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


async def run_detached[T](function: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
    loop = asyncio.get_running_loop()
    future: asyncio.Future[T] = loop.create_future()
    context = contextvars.copy_context()

    def deliver(complete: Callable[[Any], None], value: Any) -> None:
        if not future.done():
            complete(value)

    def work() -> None:
        try:
            value = context.run(function, *args, **kwargs)
        except BaseException as error:
            outcome = (future.set_exception, error)
        else:
            outcome = (future.set_result, value)
        try:
            loop.call_soon_threadsafe(deliver, *outcome)
        except RuntimeError:
            return

    threading.Thread(
        target=work, name=f"detached-{getattr(function, '__name__', 'call')}", daemon=True
    ).start()
    return await future


@dataclass(frozen=True)
class AbandonedCall:
    """A blocking call nobody waits for any more that is still running on its thread.

    ``scope`` names who started it (an agent), ``label`` what it is (a tool) and ``exclusive``
    whether it may be changing something, so that nothing else that changes things should start in
    the same scope until it ends."""

    label: str
    scope: str = ""
    exclusive: bool = True


_tracked_lock = threading.Lock()
_running_calls: dict[object, AbandonedCall] = {}
_abandoned_calls: dict[object, Callable[[], None] | None] = {}


async def run_detached_tracked[T](
    call: AbandonedCall,
    on_late_end: Callable[[], None] | None,
    function: Callable[..., T],
    /,
    *args: Any,
    **kwargs: Any,
) -> T:
    """Like ``run_detached``, and remembers the call while it runs after its caller gave up.

    ``on_late_end`` runs on the call's own thread when such an abandoned call ends."""

    token = object()
    with _tracked_lock:
        _running_calls[token] = call

    def finish_after_call(*call_args: Any, **call_kwargs: Any) -> T:
        try:
            return function(*call_args, **call_kwargs)
        finally:
            with _tracked_lock:
                late = _abandoned_calls.get(token)
            try:
                if late is not None:
                    late()
            finally:
                with _tracked_lock:
                    _running_calls.pop(token, None)
                    late = _abandoned_calls.pop(token, None) if late is None else None
                if late is not None:
                    late()

    try:
        return await run_detached(finish_after_call, *args, **kwargs)
    except asyncio.CancelledError:
        with _tracked_lock:
            if token in _running_calls:
                _abandoned_calls[token] = on_late_end
        raise


def abandoned_calls(scope: str | None = None) -> list[AbandonedCall]:
    """The abandoned calls still running, by label; only those of ``scope`` when it is given."""

    with _tracked_lock:
        found = [_running_calls[token] for token in _abandoned_calls if token in _running_calls]
    return sorted(
        (item for item in found if scope is None or item.scope == scope),
        key=lambda item: item.label,
    )
