# Copyright (c) 2026 David Michael Indraputra

"""What a provider adapter really sent and got back during one recorded model turn.

One turn can take several requests: an adapter that is refused a parameter asks again without it,
and a failover retries or moves to another provider. The recorder of the turn opens a log, each
adapter adds every request to it before sending, and the digests are stored with the turn, so a
second writer that saw the same requests can be compared with the record call by call.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash
from ..observability.model_gateway.protocol import ORIGIN_HEADER, RUN_HEADER

_SHA256 = r"^[0-9a-f]{64}$"


class WireExchange(StrictModel):
    """One request sent to a provider and the reply to it, by digest; no reply was read in full
    when ``response_sha256`` is None."""

    request_sha256: str = Field(pattern=_SHA256)
    response_sha256: str | None = Field(default=None, pattern=_SHA256)


@dataclass
class WireLog:
    run_id: str
    exchanges: list[WireExchange] = field(default_factory=list)


_LOG: ContextVar[WireLog | None] = ContextVar("nailong_wire_log", default=None)


@contextmanager
def wire_log(run_id: str) -> Iterator[WireLog]:
    log = WireLog(run_id)
    token = _LOG.set(log)
    try:
        yield log
    finally:
        _LOG.reset(token)


def wire_sent(payload: Mapping[str, Any]) -> WireExchange:
    """Note a request body about to be sent; the returned exchange takes the reply's digest."""

    exchange = WireExchange(request_sha256=canonical_hash(payload))
    log = _LOG.get()
    if log is not None:
        log.exchanges.append(exchange)
    return exchange


def wire_answered(exchange: WireExchange, response: Any) -> None:
    """Note the reply read in full: a JSON body, or the list of a stream's JSON events."""

    exchange.response_sha256 = canonical_hash(response)


def gateway_labels(origin: str | None) -> dict[str, str]:
    """The headers that tell a model gateway which run and run root a request belongs to."""

    log = _LOG.get()
    if origin is None:
        return {}
    return {ORIGIN_HEADER: origin, **({RUN_HEADER: log.run_id} if log is not None else {})}
