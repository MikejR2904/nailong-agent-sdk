# Copyright (c) 2026 David Michael Indraputra

"""The verifier's handle on a gateway: it reads the ledger and the bodies and changes nothing."""

from __future__ import annotations

import ssl
from typing import Any
from urllib.parse import urlsplit

import httpx

from ...foundations.hashing import sha256_hex
from .ledger import GatewayEntry, GatewayRun
from .protocol import LEDGER_PREFIX, gateway_error


class ModelGatewayReader:
    def __init__(
        self,
        url: str,
        *,
        read_token: str,
        tls: ssl.SSLContext | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError(f'A model gateway url must be an http(s) URL, got "{url}".')
        if not read_token:
            raise ValueError("read_token is required to read a model gateway's ledger.")
        self._base = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {read_token}"}
        secure = parts.scheme == "https"
        self._verify: ssl.SSLContext | bool = (
            (tls or ssl.create_default_context()) if secure else False
        )
        self._timeout = timeout_seconds

    def runs(self, origin: str | None = None) -> list[GatewayRun]:
        found = self._json("runs", origin=origin)["runs"]
        return [GatewayRun.model_validate(item) for item in found]

    def entries(self, origin: str | None, run_id: str | None) -> list[GatewayEntry]:
        found: list[GatewayEntry] = []
        while True:
            page = self._json("entries", origin=origin, run_id=run_id, after=str(len(found)))
            if not page["entries"]:
                return found
            found.extend(GatewayEntry.model_validate(item) for item in page["entries"])

    def body(self, digest: str) -> Any | None:
        """The body kept under a digest, or None when the gateway keeps none."""

        answer = self._get("body", sha256=digest)
        if answer.status_code == 404:
            return None
        self._require_ok(answer)
        if sha256_hex(answer.content) != digest:
            raise gateway_error(
                "MODEL_GATEWAY_BODY_ALTERED",
                f'The model gateway at {self._base} returned a body for "{digest[:12]}" that '
                "does not hash to that name.",
                sha256=digest,
            )
        return answer.json()

    def _json(self, what: str, **query: str | None) -> dict[str, Any]:
        answer = self._get(what, **query)
        self._require_ok(answer)
        try:
            decoded = answer.json()
        except ValueError as error:
            raise gateway_error(
                "MODEL_GATEWAY_REPLY_INVALID",
                f"The model gateway at {self._base} answered with a body that is not JSON.",
                url=self._base,
            ) from error
        return dict(decoded)

    def _get(self, what: str, **query: str | None) -> httpx.Response:
        given = {name: value for name, value in query.items() if value is not None}
        try:
            return httpx.get(
                f"{self._base}{LEDGER_PREFIX}{what}",
                params=given,
                headers=self._headers,
                timeout=self._timeout,
                verify=self._verify,
                trust_env=False,
            )
        except httpx.HTTPError as error:
            raise gateway_error(
                "MODEL_GATEWAY_UNREACHABLE",
                f"The model gateway at {self._base} cannot be reached: "
                f"{type(error).__name__}: {error}",
                url=self._base,
            ) from error

    def _require_ok(self, answer: httpx.Response) -> None:
        if answer.status_code != 200:
            raise gateway_error(
                "MODEL_GATEWAY_READ_REFUSED",
                f"The model gateway at {self._base} refused the read: HTTP "
                f"{answer.status_code}: {answer.text[:200]}",
                url=self._base,
                status=answer.status_code,
            )
