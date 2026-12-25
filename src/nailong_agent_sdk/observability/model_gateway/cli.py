# Copyright (c) 2026 David Michael Indraputra

"""The gateway's command line: ``python -m nailong_agent_sdk.observability.model_gateway``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from ..ed25519 import Ed25519Signer
from ..recorder.tls import server_ssl_context
from .ledger import GatewayLedger
from .protocol import (
    CLIENT_TOKEN_VARIABLE,
    KEY_FILE,
    READ_TOKEN_VARIABLE,
    UPSTREAM_KEY_VARIABLE,
)
from .server import ModelGateway, Upstream


def _load_signer(directory: Path) -> Ed25519Signer:
    path = directory / KEY_FILE
    if path.is_file():
        return Ed25519Signer(path.read_text("utf-8").strip(), signer_id="model-gateway")
    directory.mkdir(parents=True, exist_ok=True)
    signer = Ed25519Signer.generate("model-gateway")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(signer.private_key_hex())
    return signer


def _secret(path: Path | None, variable: str) -> str:
    if path is not None:
        return path.read_text(encoding="utf-8").strip()
    return os.environ.get(variable, "")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nailong-model-gateway")
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--upstream", required=True, help="The provider's base URL.")
    parser.add_argument("--upstream-key-file", type=Path)
    parser.add_argument(
        "--upstream-key-header",
        default="authorization",
        help="authorization (sent as a Bearer token) or, for Anthropic, x-api-key.",
    )
    parser.add_argument("--upstream-timeout-seconds", type=float, default=600.0)
    parser.add_argument("--client-token-file", type=Path)
    parser.add_argument("--read-token-file", type=Path)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-bodies", action="store_true", help="Keep digests only.")
    parser.add_argument("--tls-cert", type=Path)
    parser.add_argument("--tls-key", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    client_token = _secret(arguments.client_token_file, CLIENT_TOKEN_VARIABLE)
    read_token = _secret(arguments.read_token_file, READ_TOKEN_VARIABLE)
    if not client_token or not read_token:
        print(
            f"The client and read tokens must both be given: in {CLIENT_TOKEN_VARIABLE} and "
            f"{READ_TOKEN_VARIABLE}, or in the files named by --client-token-file and "
            "--read-token-file.",
            file=sys.stderr,
        )
        return 2
    if bool(arguments.tls_cert) != bool(arguments.tls_key):
        print("--tls-cert and --tls-key must be given together.", file=sys.stderr)
        return 2
    signer = _load_signer(arguments.directory)
    server = ModelGateway(
        GatewayLedger(arguments.directory, signer, keep_bodies=not arguments.no_bodies),
        Upstream(
            arguments.upstream,
            _secret(arguments.upstream_key_file, UPSTREAM_KEY_VARIABLE) or None,
            arguments.upstream_key_header,
            arguments.upstream_timeout_seconds,
        ),
        client_token=client_token,
        read_token=read_token,
        host=arguments.host,
        port=arguments.port,
        tls=server_ssl_context(arguments.tls_cert, arguments.tls_key)
        if arguments.tls_cert
        else None,
    )
    ready = {
        "host": arguments.host,
        "port": server.port,
        "public_key": signer.public_key_hex,
        "signer_id": signer.signer_id,
    }
    print(json.dumps(ready), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
