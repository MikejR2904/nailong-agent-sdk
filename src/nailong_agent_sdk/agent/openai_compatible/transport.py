# Copyright (c) 2026 David Michael Indraputra

"""JSON HTTP transports and endpoint configuration for OpenAI-compatible providers.

``UrlLibJsonTransport`` is the default, dependency-free blocking transport.
``HttpxStreamingJsonTransport`` is a separate, opt-in transport used only when
a caller wants incremental deltas from ``OpenAICompatibleAgentModel.stream_turn``;
it depends on ``httpx`` (already a project dependency for the MCP client)
because streaming server-sent events correctly over plain ``urllib`` requires
hand-rolling a blocking-iterator-to-async-loop bridge that a real async HTTP
client already does correctly.
"""

from __future__ import annotations

import http.client
import json
import socket
import ssl
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Protocol, runtime_checkable
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import httpx

from ...foundations.errors import AgentSdkError, TransientProviderError, redact_secrets
from ...observability.trace_context import TRACEPARENT_HEADER
from ..wire_log import gateway_labels

# 408 (timed out), 409 (conflict), 429 (rate limited) and 5xx (server-side) are safe to retry;
# other 4xx codes reflect a request the server has already rejected on its
# merits, so retrying it unchanged would only reproduce the same rejection.
_RETRYABLE_HTTP_STATUS_CODES = frozenset({408, 409, 429, 500, 502, 503, 504, 529})

_RETRYABLE_ERROR_NAMES = frozenset(
    {
        "api_error",
        "internal_error",
        "internal_server_error",
        "overloaded",
        "overloaded_error",
        "rate_limit_error",
        "rate_limit_exceeded",
        "server_error",
        "service_unavailable",
        "timeout",
        "timeout_error",
        "unavailable",
    }
)

_REDIRECT_HINT = (
    "the endpoint redirected the request (check base_url, for example a missing path prefix or "
    "http instead of https); redirects are refused so the credential never leaves the "
    "configured host"
)

_HTTP_STATUS_HINTS: dict[int, str] = {
    301: _REDIRECT_HINT,
    302: _REDIRECT_HINT,
    307: _REDIRECT_HINT,
    308: _REDIRECT_HINT,
    400: "the request body or parameters were malformed for this provider",
    401: "the API key is missing, invalid, or revoked",
    403: "the API key lacks permission for this model or endpoint",
    404: "the model name or endpoint path does not exist on this provider",
    408: "the provider itself timed out waiting for the request",
    413: "the request payload is too large for this provider",
    422: (
        "the request was well-formed but rejected on semantic grounds, such as an "
        "unsupported parameter value"
    ),
    429: "the account is rate-limited or has exhausted its quota",
    500: "the provider had an internal error unrelated to this request",
    502: "the provider's upstream gateway failed",
    503: "the provider is temporarily overloaded or under maintenance",
    504: "the provider's upstream gateway timed out",
    529: "the provider reports it is overloaded across all of its users",
}


class JsonHttpTransport(Protocol):
    """A blocking JSON transport that a host may replace in tests or deployment."""

    def post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> Mapping[str, Any]: ...


@runtime_checkable
class AsyncJsonHttpTransport(Protocol):
    """A non-blocking JSON transport whose request is aborted when the awaiting task is
    cancelled, which closes the connection to the provider."""

    async def apost_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> Mapping[str, Any]: ...


class StreamingJsonHttpTransport(Protocol):
    """An async transport that yields one decoded JSON object per server-sent chunk.

    It yields ``STREAM_END`` when the provider sends its end marker, ``[DONE]``.
    """

    def stream_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> AsyncIterator[dict[str, Any]]: ...


STREAM_END: Final[dict[str, Any]] = {"object": "stream.end"}


class _NoRedirectHandler(HTTPRedirectHandler):
    """Treat redirects as provider failures so bearer credentials stay endpoint-bound."""

    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


class UrlLibJsonTransport:
    """Minimal standard-library transport for an endpoint selected by the host."""

    def post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> Mapping[str, Any]:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        secrets = _header_secrets(headers)
        try:
            request = Request(url, data=body, method="POST", headers=dict(headers))
            with build_opener(_NoRedirectHandler()).open(
                request, timeout=timeout_seconds
            ) as response:
                decoded = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            raise _http_status_error(
                error.code,
                retry_after_seconds=_parse_retry_after(error.headers.get("Retry-After")),
                body=_read_error_body(error),
                secrets=secrets,
            ) from error
        except TimeoutError as error:
            raise TransientProviderError(
                "OPENAI_COMPATIBLE_TRANSPORT_TIMEOUT",
                _timeout_message(url, timeout_seconds),
            ) from error
        except URLError as error:
            raise TransientProviderError(
                "OPENAI_COMPATIBLE_TRANSPORT_ERROR",
                f"OpenAI-compatible provider could not be reached at "
                f"{_transport_failure_detail(url, error)}.",
            ) from error
        except (http.client.HTTPException, OSError) as error:
            raise TransientProviderError(
                "OPENAI_COMPATIBLE_TRANSPORT_ERROR",
                f"OpenAI-compatible provider connection failed mid-request at "
                f"{_transport_failure_detail(url, error)}.",
            ) from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AgentSdkError(
                "OPENAI_COMPATIBLE_RESPONSE_INVALID",
                "OpenAI-compatible provider returned malformed JSON.",
            ) from error
        except ValueError as error:
            raise AgentSdkError(
                "OPENAI_COMPATIBLE_REQUEST_INVALID",
                "OpenAI-compatible request could not be sent: "
                f"{type(error).__name__}: {_scrub(str(error), secrets)}",
            ) from error
        if not isinstance(decoded, Mapping):
            raise AgentSdkError(
                "OPENAI_COMPATIBLE_RESPONSE_INVALID",
                "OpenAI-compatible provider response must be a JSON object.",
            )
        return decoded


class HttpxJsonTransport:
    """Blocking JSON transport over one persistent, connection-pooled httpx.Client.

    UrlLibJsonTransport calls build_opener(...).open(...) fresh on every
    post_json call, so every turn pays a new TCP+TLS handshake to the same
    host instead of reusing one. This keeps one httpx.Client (and its
    keep-alive connection pool) alive across calls; a caller that constructs
    one instance and passes it to OpenAICompatibleAgentModel once reuses the
    same connection for that model's whole turn loop.
    """

    def __init__(self, *, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client()
        self._owns_client = client is None

    def post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> Mapping[str, Any]:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        try:
            response = self._client.post(
                url, headers=dict(headers), content=body, timeout=timeout_seconds
            )
            return _decoded_httpx_response(response, headers)
        except (httpx.TimeoutException, httpx.TransportError, httpx.DecodingError) as error:
            raise _httpx_failure(error, url, timeout_seconds) from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise _malformed_json() from error

    def close(self) -> None:
        if self._owns_client:
            self._client.close()


class HttpxAsyncJsonTransport:
    """Non-streaming JSON transport on httpx's async client.

    Cancelling the awaiting task aborts the request and closes its connection, so a cancelled
    run stops holding the provider connection open. Whether the provider also stops generating
    is the provider's behaviour, which the Chat Completions protocol gives no way to confirm.
    A client is created per request, so the transport is safe across event loops.
    """

    async def apost_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> Mapping[str, Any]:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(url, headers=dict(headers), content=body)
            return _decoded_httpx_response(response, headers)
        except (httpx.TimeoutException, httpx.TransportError, httpx.DecodingError) as error:
            raise _httpx_failure(error, url, timeout_seconds) from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise _malformed_json() from error


class HttpxStreamingJsonTransport:
    """Stream server-sent JSON chunks over httpx's native async HTTP client.

    Kept separate from ``UrlLibJsonTransport`` rather than added to it: the
    non-streaming path stays dependency-free, and a caller that never streams
    never imports or constructs this class.
    """

    async def stream_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> AsyncIterator[dict[str, Any]]:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        try:
            async with (
                httpx.AsyncClient(timeout=timeout_seconds) as client,
                client.stream("POST", url, headers=dict(headers), content=body) as response,
            ):
                if not 200 <= response.status_code < 300:
                    await response.aread()
                    raise _http_status_error(
                        response.status_code,
                        retry_after_seconds=_parse_retry_after(response.headers.get("Retry-After")),
                        body=response.text,
                        secrets=_header_secrets(headers),
                    )
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:") :].strip()
                    if not data:
                        continue
                    if data == "[DONE]":
                        yield STREAM_END
                        continue
                    try:
                        parsed = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(parsed, dict):
                        yield parsed
        except httpx.TimeoutException as error:
            raise TransientProviderError(
                "OPENAI_COMPATIBLE_TRANSPORT_TIMEOUT",
                _timeout_message(url, timeout_seconds),
            ) from error
        except httpx.TransportError as error:
            raise TransientProviderError(
                "OPENAI_COMPATIBLE_TRANSPORT_ERROR",
                f"OpenAI-compatible provider could not be reached at "
                f"{_transport_failure_detail(url, error)}.",
            ) from error
        except httpx.DecodingError as error:
            raise AgentSdkError(
                "OPENAI_COMPATIBLE_RESPONSE_INVALID",
                "OpenAI-compatible provider returned a stream that could not be decoded.",
            ) from error


def _decoded_httpx_response(
    response: httpx.Response, headers: Mapping[str, str]
) -> Mapping[str, Any]:
    if response.status_code >= 300:
        raise _http_status_error(
            response.status_code,
            retry_after_seconds=_parse_retry_after(response.headers.get("Retry-After")),
            body=response.text,
            secrets=_header_secrets(headers),
        )
    decoded = response.json()
    if not isinstance(decoded, Mapping):
        raise AgentSdkError(
            "OPENAI_COMPATIBLE_RESPONSE_INVALID",
            "OpenAI-compatible provider response must be a JSON object.",
        )
    return decoded


def _httpx_failure(error: Exception, url: str, timeout_seconds: float) -> AgentSdkError:
    if isinstance(error, httpx.TimeoutException):
        return TransientProviderError(
            "OPENAI_COMPATIBLE_TRANSPORT_TIMEOUT", _timeout_message(url, timeout_seconds)
        )
    if isinstance(error, httpx.DecodingError):
        return _malformed_json()
    return TransientProviderError(
        "OPENAI_COMPATIBLE_TRANSPORT_ERROR",
        f"OpenAI-compatible provider could not be reached at "
        f"{_transport_failure_detail(url, error)}.",
    )


def _malformed_json() -> AgentSdkError:
    return AgentSdkError(
        "OPENAI_COMPATIBLE_RESPONSE_INVALID", "OpenAI-compatible provider returned malformed JSON."
    )


def _provider_target(url: str) -> str:
    parts = urlsplit(url)
    target = parts.hostname or "the configured host"
    return f"{target}:{parts.port}" if parts.port is not None else target


def _exception_chain(error: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in chain:
        chain.append(current)
        reason = getattr(current, "reason", None)
        current = (
            reason
            if isinstance(reason, BaseException)
            else current.__cause__ or current.__context__
        )
    return chain


def _transport_hint(chain: list[BaseException]) -> str:
    for item in chain:
        if isinstance(item, socket.gaierror):
            return "the host name did not resolve (check the base_url spelling, DNS and network)"
        if isinstance(item, ConnectionRefusedError):
            return "nothing is listening on that host and port (check base_url and the service)"
        if isinstance(item, ssl.SSLError):
            return (
                "TLS negotiation or certificate verification failed (check the certificate "
                "chain, the system clock and any intercepting proxy)"
            )
        if isinstance(item, ConnectionResetError | ConnectionAbortedError | BrokenPipeError):
            return "the connection was dropped mid-request (provider restart, proxy or firewall)"
        if isinstance(item, TimeoutError):
            return "connecting timed out (the network path is blocked or the host is unreachable)"
    return "the network path to the provider is unavailable (offline, VPN, proxy or firewall)"


def _transport_failure_detail(url: str, error: BaseException) -> str:
    chain = _exception_chain(error)
    root = chain[-1]
    cause = f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
    if root is not error:
        cause += f"; root cause {type(root).__name__}: {root}"
    return f"{_provider_target(url)} ({cause}); likely cause: {_transport_hint(chain)}"


def _timeout_message(url: str, timeout_seconds: float) -> str:
    return (
        f"OpenAI-compatible provider at {_provider_target(url)} did not respond within "
        f"{timeout_seconds}s; it may be overloaded or the request may be too large for its "
        "current response time."
    )


def _header_secrets(headers: Mapping[str, str]) -> tuple[str, ...]:
    secrets: list[str] = []
    for name, value in headers.items():
        if name.lower() in {"authorization", "x-api-key", "api-key"} and value:
            secrets.append(value)
            token = value.partition(" ")[2]
            if token:
                secrets.append(token.strip())
    return tuple(secret for secret in secrets if len(secret) >= 4)


def _scrub(text: str, secrets: tuple[str, ...]) -> str:
    for secret in secrets:
        text = text.replace(secret, "[REDACTED]")
    scrubbed = redact_secrets(text)
    return scrubbed if isinstance(scrubbed, str) else text


def _read_error_body(error: HTTPError) -> str | None:
    try:
        return error.read().decode("utf-8", "replace")
    except Exception:
        return None


def provider_error_detail(body: Any, secrets: tuple[str, ...] = ()) -> str | None:
    if body is None:
        return None
    text = body.decode("utf-8", "replace") if isinstance(body, bytes) else str(body)
    if not text.strip():
        return None
    message: Any = None
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict):
            message = error.get("message") or error.get("code") or error.get("type")
        elif isinstance(error, str):
            message = error
        elif isinstance(parsed.get("message"), str):
            message = parsed["message"]
    elif parsed is None and not text.lstrip().startswith("<"):
        message = text
    if not isinstance(message, str) or not message.strip():
        return None
    return _scrub(" ".join(message.split()), secrets)[:500]


def stated_provider_error(code: str, message: str, error: Any) -> AgentSdkError:
    """The error for a failure a provider described in a body or a stream instead of by an HTTP
    status: worth retrying when it names a status or a type that is."""

    details = error if isinstance(error, Mapping) else {}
    named = {str(details.get(key, "")).strip().lower() for key in ("code", "status", "type")}
    retried = {str(status) for status in _RETRYABLE_HTTP_STATUS_CODES} | _RETRYABLE_ERROR_NAMES
    if named & retried:
        return TransientProviderError(code, message)
    return AgentSdkError(code, message)


def _http_status_error(
    status_code: int,
    *,
    retry_after_seconds: float | None,
    body: Any = None,
    secrets: tuple[str, ...] = (),
) -> AgentSdkError:
    """Classify one HTTP failure status as transient (retryable) or terminal."""

    hint = _HTTP_STATUS_HINTS.get(status_code)
    message = f"OpenAI-compatible provider returned HTTP {status_code}"
    message += f" - likely cause: {hint}." if hint else "."
    detail = provider_error_detail(body, secrets)
    if detail:
        message += f" Provider message: {detail}"
    if status_code in _RETRYABLE_HTTP_STATUS_CODES:
        return TransientProviderError(
            "OPENAI_COMPATIBLE_HTTP_ERROR", message, retry_after_seconds=retry_after_seconds
        )
    return AgentSdkError("OPENAI_COMPATIBLE_HTTP_ERROR", message)


def _parse_retry_after(raw_value: str | None) -> float | None:
    """Return the server-declared retry delay in seconds, or ``None`` if absent/unparseable.

    ``Retry-After`` may also be an HTTP-date; that form is intentionally not
    parsed here, since a caller without a value falls back to its own bounded
    exponential backoff instead.
    """

    if raw_value is None:
        return None
    try:
        return max(0.0, float(raw_value))
    except ValueError:
        return None


@dataclass(frozen=True)
class OpenAICompatibleEndpoint:
    """Host-owned connection data for one OpenAI-compatible API endpoint."""

    base_url: str
    api_key: str = field(repr=False)
    timeout_seconds: float = 30.0
    allow_insecure_http: bool = False
    propagate_trace_context: bool = False
    require_api_key: bool = True
    gateway_origin: str | None = None

    def __post_init__(self) -> None:
        if not self.base_url.startswith(("http://", "https://")):
            raise ValueError("OpenAI-compatible base_url must use HTTP(S).")
        if self.base_url.startswith("http://") and not self.allow_insecure_http:
            raise ValueError(
                "OpenAI-compatible base_url must use HTTPS unless allow_insecure_http is explicit."
            )
        cleaned_key = self.api_key.strip()
        if not cleaned_key and self.require_api_key:
            raise ValueError("OpenAI-compatible api_key must be non-empty.")
        if any(character.isspace() or not character.isprintable() for character in cleaned_key):
            raise ValueError(
                "OpenAI-compatible api_key must not contain whitespace or control characters "
                "inside the key."
            )
        object.__setattr__(self, "api_key", cleaned_key)
        if self.timeout_seconds <= 0:
            raise ValueError("OpenAI-compatible timeout_seconds must be positive.")

    def url_for(self, suffix: str) -> str:
        return f"{self.base_url.rstrip('/')}{suffix}"

    @property
    def headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def request_headers(self, trace_parent: str | None = None) -> dict[str, str]:
        headers = self.headers
        if self.propagate_trace_context and trace_parent:
            headers[TRACEPARENT_HEADER] = trace_parent
        return {**headers, **gateway_labels(self.gateway_origin)}
