# Copyright (c) 2026 David Michael Indraputra

"""What a model gateway and its clients agree on: labels, paths, limits and errors."""

from __future__ import annotations

import json
from typing import Any

from ...foundations.errors import AgentSdkError

GATEWAY_SCHEMA = "agent-sdk-model-gateway-v1"
RUN_HEADER = "x-nailong-run-id"
ORIGIN_HEADER = "x-nailong-origin"
LEDGER_PREFIX = "/_gateway/"
KEY_FILE = "gateway.key"
MAX_LABEL_CHARS = 200
MAX_REQUEST_BYTES = 67_108_864
MAX_PAGE_ENTRIES = 500
CLIENT_TOKEN_VARIABLE = "NAILONG_GATEWAY_CLIENT_TOKEN"
READ_TOKEN_VARIABLE = "NAILONG_GATEWAY_READ_TOKEN"
UPSTREAM_KEY_VARIABLE = "NAILONG_GATEWAY_UPSTREAM_KEY"
NOT_GENERATION = ("/embeddings", "/moderations", "/messages/count_tokens")


def gateway_error(code: str, message: str, **details: Any) -> AgentSdkError:
    return AgentSdkError(code, message, details)


def is_generation(path: str) -> bool:
    """Whether a path asks a model for a turn; a path this does not know counts as one."""

    return not path.partition("?")[0].rstrip("/").endswith(NOT_GENERATION)


def stream_events(text: str) -> list[dict[str, Any]]:
    """The JSON objects of a server-sent event stream, read as the SDK's transport reads them."""

    found: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        data = line[len("data:") :].strip()
        if not data or data == "[DONE]":
            continue
        try:
            parsed = json.loads(data)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            found.append(parsed)
    return found
