import json
import os
import subprocess
import sys

import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.observability.recorder import cli  # noqa: E402
from nailong_agent_sdk.observability.recorder.protocol import (  # noqa: E402
    APPEND_TOKEN_VARIABLE,
    KEY_FILE,
    READ_TOKEN_VARIABLE,
)


class FakeServer:
    created: list = []

    def __init__(self, core, **options):
        self.core, self.options, self.port, self.closed = core, options, 4242, False
        FakeServer.created.append(self)

    def serve_forever(self):
        raise KeyboardInterrupt

    def server_close(self):
        self.closed = True


@pytest.fixture
def served(monkeypatch):
    FakeServer.created = []
    monkeypatch.setattr(cli, "RecorderServer", FakeServer)
    monkeypatch.setenv(APPEND_TOKEN_VARIABLE, "append-secret")
    monkeypatch.setenv(READ_TOKEN_VARIABLE, "read-secret")
    return FakeServer


def test_the_recorder_starts_prints_where_it_listens_and_its_public_key_and_closes(
    served, tmp_path, capsys
):
    code = cli.main(["--directory", str(tmp_path / "rec"), "--scoped-append", "--no-fsync"])
    announced = json.loads(capsys.readouterr().out)
    (server,) = served.created
    assert code == 0 and server.closed
    assert announced["port"] == 4242 and announced["signer_id"] == "recorder"
    assert len(announced["public_key"]) == 64
    assert server.options["scoped_append"] is True and server.options["tls"] is None
    assert server.options["append_token"] == "append-secret"


def test_the_signing_key_is_made_once_kept_private_and_reused(tmp_path):
    first = cli._load_signer(tmp_path / "keys")
    again = cli._load_signer(tmp_path / "keys")
    assert first.public_key_hex == again.public_key_hex
    path = tmp_path / "keys" / KEY_FILE
    assert path.is_file()
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0


def test_a_token_comes_from_its_file_when_one_is_named_and_otherwise_from_the_environment(
    tmp_path, monkeypatch
):
    named = tmp_path / "token"
    named.write_text("  from-file \n", encoding="utf-8")
    monkeypatch.setenv(APPEND_TOKEN_VARIABLE, "from-environment")
    assert cli._secret(named, APPEND_TOKEN_VARIABLE) == "from-file"
    assert cli._secret(None, APPEND_TOKEN_VARIABLE) == "from-environment"
    monkeypatch.delenv(APPEND_TOKEN_VARIABLE)
    assert cli._secret(None, APPEND_TOKEN_VARIABLE) == ""


def test_a_recorder_without_both_tokens_refuses_to_start_and_says_what_is_missing(
    served, tmp_path, monkeypatch, capsys
):
    monkeypatch.delenv(READ_TOKEN_VARIABLE)
    assert cli.main(["--directory", str(tmp_path)]) == 2
    message = capsys.readouterr().err
    assert APPEND_TOKEN_VARIABLE in message and READ_TOKEN_VARIABLE in message
    assert served.created == []


def test_a_certificate_without_its_key_is_refused_and_a_pair_builds_the_tls_context(
    served, tmp_path, monkeypatch, capsys
):
    assert cli.main(["--directory", str(tmp_path), "--tls-cert", "c.pem"]) == 2
    assert "must be given together" in capsys.readouterr().err
    monkeypatch.setattr(cli, "server_ssl_context", lambda cert, key, client_ca_file=None: "context")
    assert (
        cli.main(["--directory", str(tmp_path), "--tls-cert", "c.pem", "--tls-key", "k.pem"]) == 0
    )
    assert served.created[-1].options["tls"] == "context"


def test_the_module_can_be_run_and_describes_itself():
    done = subprocess.run(
        [sys.executable, "-m", "nailong_agent_sdk.observability.recorder", "--help"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0 and "nailong-recorder" in done.stdout
