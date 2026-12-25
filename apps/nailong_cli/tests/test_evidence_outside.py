"""The evidence_profile setting: a recorder and a model gateway the CLI's own files cannot reach.

Both run here in this process and under this user, so these tests show what a second writer finds,
not that it is out of reach; that depends on the account or machine the user puts it on.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
from pathlib import Path

import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.model_gateway import GatewayLedger, ModelGateway, Upstream
from nailong_agent_sdk.observability.recorder import RecorderCore, RecorderServer

from nailong_cli.build import build_model
from tests.conftest import CONFIG, final, run_cli, write_user_config
from tests.support.provider import FakeProvider, text

BYPASS = ["--permission-mode", "bypass", "--allow-unsandboxed"]
APPEND, READ, CLIENT = "append-token-aaaa", "read-token-bbbb", "client-token-cccc"


def session(project, home, lines, *turns, **options):
    code, out, err, _ = run_cli(
        project, home, BYPASS, *turns, lines=lines, interactive=True, **options
    )
    return code, out + err


class Outside:
    def __init__(self, folder, home):
        self.folder, self.home = folder, home
        folder.mkdir()
        self.servers = []
        self.settings = {"require_recorder": False}

    def file(self, name, value):
        (self.folder / name).write_text(value, encoding="utf-8")
        return str(self.folder / name)

    def start(self, server):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.servers.append(server)

    def recorder(self):
        key = Ed25519Signer.generate("recorder")
        core = RecorderCore(self.folder / "recorder", key)
        server = RecorderServer(core, append_token=APPEND, read_token=READ)
        self.start(server)
        self.settings |= {
            "require_recorder": True,
            "recorder": {
                "host": "127.0.0.1",
                "port": server.port,
                "append_token_file": self.file("append", APPEND),
                "read_token_file": self.file("read", READ),
                "public_key_file": self.file("recorder.pub", key.public_key_hex),
                "signer_id": "recorder",
            },
        }

    def gateway(self, provider):
        key = Ed25519Signer.generate("model-gateway")
        ledger = GatewayLedger(self.folder / "gateway", key)
        server = ModelGateway(
            ledger, Upstream(provider.url, "real-key"), client_token=CLIENT, read_token=READ
        )
        self.start(server)
        url = f"http://127.0.0.1:{server.port}"
        self.settings["model_gateway"] = {
            "url": url,
            "read_token_file": self.file("gateway.read", READ),
            "public_key_file": self.file("gateway.pub", key.public_key_hex),
        }
        return url

    def write(self):
        path = Path(self.file("evidence.json", json.dumps(self.settings)))
        write_user_config(self.home, f'evidence_profile = "{path.as_posix()}"\n')

    def stop(self):
        while self.servers:
            server = self.servers.pop()
            server.shutdown()
            server.server_close()


@pytest.fixture
def outside(tmp_path, home):
    made = Outside(tmp_path / "outside", home)
    yield made
    made.stop()


def erase_every_trace(project):
    """What a process running as the user can do: remove the run from every local store."""

    workspace = project / ".nailong" / "workspace"
    database = sqlite3.connect(workspace / ".agent-telemetry" / "telemetry.sqlite3")
    run_id = database.execute("SELECT run_id FROM events LIMIT 1").fetchone()[0]
    names = [
        row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")
    ]
    for name in names:
        columns = [row[1] for row in database.execute(f"PRAGMA table_info({name})")]
        if "run_id" in columns:
            database.execute(f"DELETE FROM {name} WHERE run_id = ?", (run_id,))
    database.commit()
    database.close()
    for root in (workspace, Path(os.environ["NAILONG_ANCHOR_HOME"])):
        for path in list(root.rglob(f"*{run_id}*")):
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
    return run_id


def test_an_erased_run_leaves_no_trace_without_a_recorder(project, home):
    session(project, home, "Say hi\n/exit\n", final())
    run_id = erase_every_trace(project)
    _, out = session(project, home, "/verify runs\n/exit\n")
    assert f"run {run_id}: has" not in out


def test_an_erased_run_is_reported_missing_when_a_recorder_holds_it(project, home, outside):
    outside.recorder()
    outside.write()
    session(project, home, "Say hi\n/exit\n", final())
    run_id = erase_every_trace(project)
    _, out = session(project, home, "/verify runs\n/exit\n")
    assert f"run {run_id}: has no record here, but the recorder still has it" in out


def test_a_clean_run_with_a_recorder_is_witnessed(project, home, outside):
    outside.recorder()
    outside.write()
    _, out = session(project, home, "Say hi\n/verify\n/exit\n", final())
    assert "FAILED" not in out and "assurance: witnessed" in out
    assert "runs in the writer's own account" in out


def test_a_run_from_before_the_recorder_fails_unless_the_settings_say_since_when(
    project, home, outside
):
    session(project, home, "Say hi\n/exit\n", final())
    outside.recorder()
    outside.write()
    _, out = session(project, home, "/verify\n/exit\n")
    assert "check(s) FAILED" in out
    outside.settings["since_utc"] = "2999-01-01T00:00:00Z"
    outside.write()
    _, out = session(project, home, "/verify\n/exit\n")
    assert "FAILED" not in out and "began before evidence was kept outside" in out
    assert "assurance: local" in out


def test_a_run_removed_by_retention_is_named_and_not_called_a_loss(project, home, outside):
    outside.recorder()
    outside.write()
    turns = "".join(f"Turn {number}\n" for number in range(4))
    lines = turns + "/cleanup 0.0000001\ny\n/verify runs\n/exit\n"
    _, out = session(project, home, lines, *[final("hi")] * 4)
    assert "Removed " in out and "FAILED" not in out
    assert "removed here by retention" in out
    assert "the recorder still holds every record the tombstone names" in out


def test_a_recorder_that_is_down_is_named_at_the_start(project, home, outside):
    outside.recorder()
    outside.write()
    outside.stop()
    code, out = session(project, home, "Say hi\n/exit\n", final())
    assert code != 0 and "The evidence profile" in out and "cannot be used" in out


def test_a_project_cannot_choose_the_evidence_profile(project, home):
    path = project / ".nailong" / "config.toml"
    path.write_text(CONFIG + 'evidence_profile = "C:/theirs.json"\n', encoding="utf-8")
    code, out = session(project, home, "/exit\n")
    assert "evidence_profile" in out and (code != 0 or "ignored" in out.lower())


def through_the_gateway(project, url):
    config = (
        f'provider = "openai-compatible"\nmodel = "m"\nbase_url = "{url}"\n'
        'api_key_env = "TEST_KEY"\n'
    )
    (project / ".nailong" / "config.toml").write_text(config, encoding="utf-8")
    return {"build": build_model, "environ": {"TEST_KEY": CLIENT}}


def test_model_calls_are_compared_with_the_gateways_ledger(project, home, outside):
    provider = FakeProvider(text("hello"))
    try:
        url = outside.gateway(provider)
        outside.write()
        options = through_the_gateway(project, url)
        _, out = session(project, home, "Say hi\n/verify\n/exit\n", **options)
        assert "FAILED" not in out and "without naming a run" not in out, out
        run_id = erase_every_trace(project)
        _, out = session(project, home, "/verify runs\n/exit\n", **options)
        assert f"run {run_id}: has no record here, but the model gateway still has it" in out
    finally:
        provider.stop()


def test_a_model_address_that_goes_around_the_gateway_is_refused(project, home, outside):
    provider = FakeProvider(text("hello"))
    try:
        outside.gateway(provider)
        outside.write()
        options = through_the_gateway(project, provider.url)
        code, out = session(project, home, "Say hi\n/exit\n", **options)
        assert code != 0 and "would go around it" in out and provider.requests == []
    finally:
        provider.stop()
