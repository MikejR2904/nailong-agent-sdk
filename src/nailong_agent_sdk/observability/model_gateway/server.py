# Copyright (c) 2026 David Michael Indraputra

"""The gateway's network face: it holds the provider key, records each call and passes it on."""

from __future__ import annotations

import hmac
import json
import ssl
from collections.abc import Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from ...foundations.errors import AgentSdkError
from ...foundations.logging import get_logger
from .ledger import GatewayLedger, Outcome
from .protocol import (
    GATEWAY_SCHEMA,
    LEDGER_PREFIX,
    MAX_LABEL_CHARS,
    MAX_REQUEST_BYTES,
    ORIGIN_HEADER,
    RUN_HEADER,
    stream_events,
)

_logger = get_logger("model-gateway")
_NOT_PASSED_ON = frozenset(
    {
        "host",
        "connection",
        "keep-alive",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
        "content-length",
        "accept-encoding",
        "expect",
        "authorization",
        "x-api-key",
        "api-key",
        "cookie",
        RUN_HEADER,
        ORIGIN_HEADER,
    }
)
_PASSED_BACK = ("content-type", "retry-after", "request-id", "x-request-id")
IDLE_TIMEOUT_SECONDS = 300.0


@dataclass(frozen=True)
class Upstream:
    """The one provider a gateway talks to; ``key`` never leaves the gateway's process."""

    base_url: str
    key: str | None = field(default=None, repr=False)
    key_header: str = "authorization"
    timeout_seconds: float = 600.0

    def __post_init__(self) -> None:
        parts = urlsplit(self.base_url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError(f'The upstream must be an http(s) URL, got "{self.base_url}".')

    def headers(self, given: Mapping[str, str]) -> dict[str, str]:
        passed = {
            name: value for name, value in given.items() if name.lower() not in _NOT_PASSED_ON
        }
        passed["Accept-Encoding"] = "identity"
        if self.key:
            bearer = self.key_header.lower() == "authorization"
            passed[self.key_header] = f"Bearer {self.key}" if bearer else self.key
        return passed


class ModelGateway(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        ledger: GatewayLedger,
        upstream: Upstream,
        *,
        client_token: str,
        read_token: str,
        host: str = "127.0.0.1",
        port: int = 0,
        tls: ssl.SSLContext | None = None,
    ) -> None:
        if not client_token or not read_token or client_token == read_token:
            raise ValueError("client_token and read_token are required and must differ.")
        self.ledger = ledger
        self.upstream = upstream
        self.client_token = client_token
        self.read_token = read_token
        self.client = httpx.Client(timeout=upstream.timeout_seconds, trust_env=False)
        self.tls = tls
        super().__init__((host, port), _Handler)

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def server_close(self) -> None:
        super().server_close()
        self.client.close()


class _Handler(BaseHTTPRequestHandler):
    server: ModelGateway
    protocol_version = "HTTP/1.1"
    timeout = IDLE_TIMEOUT_SECONDS

    def setup(self) -> None:
        if self.server.tls is not None:
            self.request.settimeout(self.timeout)
            self.request = self.server.tls.wrap_socket(self.request, server_side=True)
        super().setup()

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path.startswith(LEDGER_PREFIX):
            if self._allowed(self.server.read_token):
                self._read_ledger(path[len(LEDGER_PREFIX) :])
            return
        if not self._allowed(self.server.client_token):
            return
        if not path.rstrip("/").endswith("/models"):
            self._refuse(405, "the gateway passes on POST requests and the model list only")
            return
        try:
            answer = self.server.client.get(self._target(), headers=self._upstream_headers())
        except httpx.HTTPError as error:
            self._refuse(502, f"the provider could not be reached: {type(error).__name__}")
            return
        self._answer(answer.status_code, answer.content, answer.headers)

    def do_POST(self) -> None:
        if not self._allowed(self.server.client_token):
            return
        raw = self._body()
        if raw is None:
            return
        if self.path.startswith(LEDGER_PREFIX):
            self._refuse(405, "the gateway's ledger is written by the gateway alone")
            return
        origin, run_id = self._label(ORIGIN_HEADER), self._label(RUN_HEADER)
        try:
            call = self.server.ledger.received(origin, run_id, self.path, _decoded(raw))
        except AgentSdkError as error:
            self._refuse(503, f"the call was not sent on because it was not recorded: {error}")
            return
        _Relay(self, origin, run_id, call).run(raw)

    def _allowed(self, token: str) -> bool:
        given = self.headers.get("Authorization", "")
        offered = given[len("Bearer ") :] if given.startswith("Bearer ") else None
        offered = offered or self.headers.get("x-api-key") or ""
        if hmac.compare_digest(offered.encode("utf-8"), token.encode("utf-8")):
            return True
        self.close_connection = True
        self._discard_body()
        self._refuse(401, "the gateway did not accept this token")
        return False

    def _discard_body(self) -> None:
        given = self.headers.get("Content-Length", "")
        left = min(int(given), MAX_REQUEST_BYTES) if given.isdecimal() else 0
        while left > 0:
            piece = self.rfile.read(min(left, 65_536))
            if not piece:
                return
            left -= len(piece)

    def _body(self) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if 0 <= length <= MAX_REQUEST_BYTES:
            return self.rfile.read(length)
        self.close_connection = True
        self._refuse(413, f"a request needs a Content-Length of at most {MAX_REQUEST_BYTES} bytes")
        return None

    def _label(self, name: str) -> str | None:
        value = (self.headers.get(name) or "").strip()
        return value[:MAX_LABEL_CHARS] or None

    def _target(self) -> str:
        return self.server.upstream.base_url.rstrip("/") + self.path

    def _upstream_headers(self) -> dict[str, str]:
        return self.server.upstream.headers(dict(self.headers.items()))

    def _read_ledger(self, what: str) -> None:
        query = {name: values[0] for name, values in parse_qs(urlsplit(self.path).query).items()}
        origin, run_id = query.get("origin"), query.get("run_id")
        ledger = self.server.ledger
        if what == "runs":
            found: Any = [item.model_dump(mode="json") for item in ledger.runs(origin)]
            self._reply(200, {"schema": GATEWAY_SCHEMA, "runs": found})
        elif what == "entries" and query.get("after", "0").isdigit():
            page = ledger.entries(origin, run_id, int(query.get("after", "0")))
            self._reply(200, {"entries": [item.model_dump(mode="json") for item in page]})
        elif what == "body" and _is_digest(query.get("sha256", "")):
            text = ledger.body(query["sha256"])
            if text is None:
                self._refuse(404, "no body with that digest is kept")
            else:
                self._answer(200, text.encode("utf-8"), {"content-type": "application/json"})
        else:
            self._refuse(404, "the ledger has runs, entries and body")

    def _refuse(self, status: int, message: str) -> None:
        self._reply(status, {"error": {"type": "model_gateway", "message": message}})

    def _reply(self, status: int, payload: dict[str, Any]) -> None:
        self._answer(
            status, json.dumps(payload).encode("utf-8"), {"content-type": "application/json"}
        )

    def _answer(self, status: int, data: bytes, headers: Mapping[str, str]) -> None:
        self.send_response(status)
        self.pass_back(headers)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def pass_back(self, headers: Mapping[str, str]) -> None:
        for name in _PASSED_BACK:
            if name in headers:
                self.send_header(name, headers[name])


class _Relay:
    """Send one recorded request on, and record how it ended before the caller can rely on it."""

    def __init__(
        self, handler: _Handler, origin: str | None, run_id: str | None, call: int
    ) -> None:
        self._handler = handler
        self._labels = (origin, run_id)
        self._call = call
        self._started = False

    def run(self, raw: bytes) -> None:
        handler = self._handler
        read = bytearray()
        status: int | None = None
        try:
            with handler.server.client.stream(
                "POST", handler._target(), headers=handler._upstream_headers(), content=raw
            ) as answer:
                status = answer.status_code
                kind = answer.headers.get("content-type", "")
                if answer.is_success and kind.startswith("text/event-stream"):
                    self._relay_stream(answer, read)
                    return
                read.extend(answer.read())
                outcome: Outcome = "answered" if answer.is_success else "refused"
                if self._ended(outcome, status, _decoded(bytes(read))):
                    handler._answer(status, bytes(read), answer.headers)
        except httpx.TimeoutException:
            self._fail("timed-out", 504, "the provider did not answer in time", status, read)
        except httpx.HTTPError as error:
            outcome = "unreachable" if status is None else "cut-off"
            self._fail(outcome, 502, f"{outcome}: {type(error).__name__}", status, read)
        except OSError:
            handler.close_connection = True

    def _relay_stream(self, answer: httpx.Response, read: bytearray) -> None:
        handler = self._handler
        handler.send_response(answer.status_code)
        handler.pass_back(answer.headers)
        handler.send_header("Transfer-Encoding", "chunked")
        self._started = True
        try:
            handler.end_headers()
            for piece in answer.iter_bytes():
                if piece:
                    read.extend(piece)
                    handler.wfile.write(f"{len(piece):x}\r\n".encode("ascii") + piece + b"\r\n")
                    handler.wfile.flush()
        except OSError:
            handler.close_connection = True
            self._ended("client-left", answer.status_code, _events(read))
            return
        if self._ended("answered", answer.status_code, _events(read)):
            handler.wfile.write(b"0\r\n\r\n")

    def _ended(self, outcome: Outcome, status: int | None, body: Any) -> bool:
        handler = self._handler
        try:
            handler.server.ledger.ended(
                *self._labels, self._call, handler.path, outcome, status=status, body=body
            )
        except AgentSdkError as error:
            _logger.warning("The end of a model call was not recorded: %s", error)
            handler.close_connection = True
            if not self._started:
                handler._refuse(502, f"the reply was withheld because it was not recorded: {error}")
            return False
        return True

    def _fail(
        self, outcome: Outcome, status: int, message: str, seen: int | None, read: bytearray
    ) -> None:
        recorded = self._ended(outcome, seen, _events(read) if self._started else None)
        self._handler.close_connection = True
        if recorded and not self._started:
            self._handler._refuse(status, message)


def _decoded(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return {"text": raw.decode("utf-8", errors="replace")}


def _events(read: bytearray) -> list[dict[str, Any]]:
    return stream_events(bytes(read).decode("utf-8", errors="replace"))


def _is_digest(value: str) -> bool:
    return len(value) == 64 and all(character in "0123456789abcdef" for character in value)
