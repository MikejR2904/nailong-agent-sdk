import json
import subprocess
import sys

import httpx
import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.model_gateway import (
    GatewayLedger,
    ModelGatewayReader,
    entries_problem,
)
from nailong_agent_sdk.observability.model_gateway.protocol import (
    ORIGIN_HEADER,
    RUN_HEADER,
    gateway_error,
)
from tests.support.fake_provider import FakeProvider, text
from tests.support.gateway_cases import CLIENT, READ, REAL_KEY, World

LABELS = {ORIGIN_HEADER: "origin-1", RUN_HEADER: "run-1"}


@pytest.fixture
def world(tmp_path):
    made = World(tmp_path, FakeProvider(text("done")))
    yield made
    made.close()


def ask(world, token=CLIENT, path="/chat/completions", header="Authorization", **headers):
    value = f"Bearer {token}" if header == "Authorization" else token
    return httpx.post(
        world.url + path,
        json={"model": "m", "messages": []},
        headers={header: value, **LABELS, **headers},
        timeout=10,
    )


def reader(world, token=READ):
    return ModelGatewayReader(world.url, read_token=token)


def test_the_provider_gets_the_real_key_and_nothing_that_names_the_run_or_the_client(world):
    answer = ask(world, Cookie="session=1", **{"X-Custom": "kept"})
    assert answer.status_code == 200 and answer.json() == text("done")
    ((path, headers, payload),) = world.provider.requests
    sent = {name.lower(): value for name, value in headers.items()}
    assert path == "/chat/completions" and payload == {"model": "m", "messages": []}
    assert sent["authorization"] == f"Bearer {REAL_KEY}" and sent["x-custom"] == "kept"
    assert not {"cookie", "x-api-key", ORIGIN_HEADER, RUN_HEADER} & set(sent)
    assert CLIENT not in json.dumps(headers)


def test_no_token_or_the_wrong_one_reaches_neither_provider_nor_ledger(world):
    assert ask(world, token="wrong").status_code == 401
    assert ask(world, token=READ).status_code == 401
    assert httpx.post(world.url + "/chat/completions", json={}).status_code == 401
    assert world.provider.requests == [] and world.ledger.runs() == []


def test_a_refused_request_with_a_large_body_still_gets_its_answer(world):
    for _ in range(10):
        answer = httpx.post(
            world.url + "/chat/completions",
            content=b"x" * 3_000_000,
            headers={"Authorization": "Bearer wrong"},
        )
        assert answer.status_code == 401
    assert world.provider.requests == []


def test_the_client_token_cannot_read_the_ledger(world):
    ask(world)
    with pytest.raises(AgentSdkError, match="HTTP 401") as refused:
        reader(world, CLIENT).runs()
    assert refused.value.code == "MODEL_GATEWAY_READ_REFUSED"


def test_the_ledger_cannot_be_written_through_the_network(world):
    assert ask(world, path="/_gateway/entries").status_code == 405
    assert world.ledger.runs() == [] and world.provider.requests == []


def test_a_reader_gets_signed_entries_and_the_bodies(world):
    ask(world)
    source = reader(world)
    (run,) = source.runs("origin-1")
    assert (run.run_id, run.calls) == ("run-1", 1) and source.runs("other") == []
    entries = source.entries("origin-1", "run-1")
    assert [item.kind for item in entries] == ["request", "reply"]
    assert entries_problem(entries, world.signer, "origin-1", "run-1") is None
    assert source.body(entries[1].body_sha256) == text("done")
    assert source.body("0" * 64) is None


def test_the_real_key_is_never_stored_or_shown(world, tmp_path):
    answer = ask(world)
    assert REAL_KEY not in answer.text and REAL_KEY not in repr(world.gateway.upstream)
    for path in (tmp_path / "gateway").rglob("*"):
        assert not path.is_file() or REAL_KEY.encode() not in path.read_bytes()


def test_a_call_that_cannot_be_recorded_is_not_sent_on(world, monkeypatch):
    def full(*args):
        raise gateway_error("MODEL_GATEWAY_STORAGE_FAILED", "disk full")

    monkeypatch.setattr(world.ledger, "received", full)
    answer = ask(world)
    assert answer.status_code == 503 and "not recorded" in answer.json()["error"]["message"]
    assert world.provider.requests == []


def test_a_reply_that_cannot_be_recorded_is_withheld(world, monkeypatch):
    def full(*args, **fields):
        raise gateway_error("MODEL_GATEWAY_STORAGE_FAILED", "disk full")

    monkeypatch.setattr(world.ledger, "ended", full)
    answer = ask(world)
    assert answer.status_code == 502 and "withheld" in answer.json()["error"]["message"]
    assert "done" not in answer.text


def test_a_provider_that_is_down_is_recorded_as_unreachable(world):
    world.provider.stop()
    assert ask(world).status_code == 502
    assert world.ledger.entries("origin-1", "run-1")[-1].outcome == "unreachable"


def test_the_model_list_passes_and_is_not_a_model_call(world):
    given = {"Authorization": f"Bearer {CLIENT}"}
    assert httpx.get(world.url + "/models", headers=given).json()["data"]
    assert httpx.get(world.url + "/files", headers=given).status_code == 405
    assert world.ledger.runs() == []


def test_the_api_key_header_works_for_both_sides(tmp_path):
    made = World(tmp_path, FakeProvider(text("done")), key_header="x-api-key")
    try:
        assert ask(made, header="x-api-key").status_code == 200
        sent = {name.lower(): value for name, value in made.provider.requests[0][1].items()}
        assert sent["x-api-key"] == REAL_KEY and "authorization" not in sent
    finally:
        made.close()


@pytest.mark.parametrize("damage", ["edit", "drop", "other-key"])
def test_a_changed_ledger_is_found_by_the_reader_and_refused_at_start(tmp_path, damage):
    signer = Ed25519Signer.generate("model-gateway")
    ledger = GatewayLedger(tmp_path, signer)
    for _ in range(2):
        call = ledger.received("o", "r", "/chat/completions", {"a": 1})
        ledger.ended("o", "r", call, "/chat/completions", "answered", status=200, body={"b": 2})
    (path,) = (tmp_path / "calls").glob("*.jsonl")
    lines = path.read_text(encoding="utf-8").splitlines()
    if damage == "edit":
        lines[1] = lines[1].replace('"status":200', '"status":201')
    elif damage == "drop":
        del lines[1]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    opener = Ed25519Signer.generate("model-gateway") if damage == "other-key" else signer
    with pytest.raises(AgentSdkError) as refused:
        GatewayLedger(tmp_path, opener)
    assert refused.value.code == "MODEL_GATEWAY_LEDGER_CORRUPT"


def test_a_ledger_continues_after_a_restart_and_a_torn_last_line(tmp_path):
    signer = Ed25519Signer.generate("model-gateway")
    GatewayLedger(tmp_path, signer).received("o", "r", "/chat/completions", {"a": 1})
    (path,) = (tmp_path / "calls").glob("*.jsonl")
    with path.open("ab") as stream:
        stream.write(b'{"half')
    again = GatewayLedger(tmp_path, signer)
    assert again.received("o", "r", "/chat/completions", {"a": 1}) == 2
    assert entries_problem(again.entries("o", "r"), signer, "o", "r") is None


def test_the_command_starts_a_gateway_and_prints_how_to_reach_it(tmp_path):
    for name, value in (("client", CLIENT), ("read", READ), ("upstream", REAL_KEY)):
        (tmp_path / name).write_text(value + "\n", encoding="utf-8")
    provider = FakeProvider(text("done"))
    command = [sys.executable, "-m", "nailong_agent_sdk.observability.model_gateway"]
    command += ["--directory", str(tmp_path / "gateway"), "--upstream", provider.url]
    command += ["--client-token-file", str(tmp_path / "client")]
    command += ["--read-token-file", str(tmp_path / "read")]
    command += ["--upstream-key-file", str(tmp_path / "upstream")]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
    try:
        ready = json.loads(process.stdout.readline())
        url = f"http://127.0.0.1:{ready['port']}"
        given = {"Authorization": f"Bearer {CLIENT}", **LABELS}
        assert httpx.post(url + "/chat/completions", json={}, headers=given).status_code == 200
        entries = ModelGatewayReader(url, read_token=READ).entries("origin-1", "run-1")
        verifier = Ed25519Signer(public_key=ready["public_key"], signer_id=ready["signer_id"])
        assert len(entries) == 2
        assert entries_problem(entries, verifier, "origin-1", "run-1") is None
    finally:
        process.kill()
        process.wait()
        process.stdout.close()
        provider.stop()


def test_the_command_refuses_to_start_without_tokens(tmp_path):
    command = [sys.executable, "-m", "nailong_agent_sdk.observability.model_gateway"]
    command += ["--directory", str(tmp_path), "--upstream", "http://127.0.0.1:1"]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert done.returncode == 2 and "--client-token-file" in done.stderr
