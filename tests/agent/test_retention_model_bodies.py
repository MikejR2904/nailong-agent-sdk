import os
import time

from pydantic import TypeAdapter

from nailong_agent_sdk.agent.model import ScriptedModel
from nailong_agent_sdk.agent.model_recording import (
    MODEL_TURN_DIRECTORY,
    PIN_DIRECTORY,
    ModelTurnStore,
)
from nailong_agent_sdk.agent.model_replay import recorded_envelopes
from nailong_agent_sdk.agent.retention_bodies import PENDING_DIRECTORY, note_run_bodies
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.developer_tools.model_record import verify_model_record
from nailong_agent_sdk.foundations.contracts import AgentTurn
from tests.support.agents import arun, definition, final, task
from tests.support.retention_runs import POLICY, later

TURN = TypeAdapter(AgentTurn)
SECRET = "the launch code is 7319 " * 20
SHARED = "a paragraph both runs were shown " * 20


def run(services, run_id, note):
    agent = services.create_agent(
        definition(), ScriptedModel([TURN.validate_python(final({"status": "complete"}))])
    )
    result = arun(agent.run(task(run_id, input={"note": note, "shared": SHARED})))
    assert result.status.value == "completed", result.reason


def bodies(root):
    store = ModelTurnStore(root, read_only=True)
    found = set()
    for path in (root / MODEL_TURN_DIRECTORY).iterdir():
        if path.is_file() and path.name != ".lock":
            digest = path.name.split(".")[0]
            found.add(digest)
            store.get(digest)
    return found


def names_of(root, run_id):
    store = ModelTurnStore(root, read_only=True)
    found = set()
    for envelope in recorded_envelopes(root, run_id):
        found.update(store.request_digests(envelope.request_manifest_sha256))
        found.add(envelope.response_sha256)
    return found


def contains(root, text):
    return any(
        text.encode() in path.read_bytes()
        for path in (root / MODEL_TURN_DIRECTORY).iterdir()
        if path.is_file()
    )


def two_runs(tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "run")
    run(services, "old", SECRET)
    time.sleep(0.02)
    run(services, "new", "nothing private")
    return services


def prune_old(services, **policy):
    chosen = POLICY.model_copy(update={"keep_most_recent": 1, **policy})
    return services.retention().prune(chosen, dry_run=False, now=later())


def test_pruning_a_run_removes_its_bodies_and_keeps_the_ones_another_run_uses(tmp_path):
    services = two_runs(tmp_path)
    root = services.run_root
    old, new = names_of(root, "old"), names_of(root, "new")
    assert old & new, "the two runs should share at least the shared paragraph"
    assert contains(root, "7319")
    report = prune_old(services)
    assert [item.run_id for item in report.runs] == ["old"] and report.clean, report.problems
    assert report.model_bodies_removed == len(old - new)
    assert report.model_body_bytes_removed > 0
    assert bodies(root) == new
    assert not contains(root, "7319")
    assert verify_model_record(root, "new").ok
    assert not list((root / MODEL_TURN_DIRECTORY / PENDING_DIRECTORY).iterdir())


def test_a_dry_run_removes_nothing(tmp_path):
    services = two_runs(tmp_path)
    before = bodies(services.run_root)
    report = services.retention().prune(
        POLICY.model_copy(update={"keep_most_recent": 1}), dry_run=True, now=later()
    )
    assert report.model_bodies_removed == 0 and bodies(services.run_root) == before


def test_a_body_a_run_in_progress_has_stored_is_kept_until_its_pin_is_released(tmp_path):
    services = two_runs(tmp_path)
    root = services.run_root
    writer = ModelTurnStore(root)
    held = writer.put(SECRET)
    pruned_only = names_of(root, "old") - names_of(root, "new")
    assert held not in names_of(root, "new")
    prune_old(services)
    assert ModelTurnStore(root, read_only=True).has(held)
    assert bodies(root) >= {held}
    assert not (bodies(root) & (pruned_only - {held}))


def test_a_pin_left_by_a_crashed_writer_stops_holding_after_a_day(tmp_path):
    services = two_runs(tmp_path)
    root = services.run_root
    old_only = names_of(root, "old") - names_of(root, "new")
    writer = ModelTurnStore(root)
    for digest in old_only:
        writer.put(ModelTurnStore(root, read_only=True).get(digest))
    stale = time.time() - 2 * 86_400
    for path in (root / MODEL_TURN_DIRECTORY / PIN_DIRECTORY).iterdir():
        os.utime(path, (stale, stale))
    prune_old(services)
    assert not (bodies(root) & old_only)


def test_bodies_noted_by_a_pass_that_stopped_are_removed_by_the_next_one(tmp_path):
    services = two_runs(tmp_path)
    root = services.run_root
    old_only = names_of(root, "old") - names_of(root, "new")
    note_run_bodies(root, services.telemetry, "old")
    services.telemetry.prune_run("old", expected_last_sequence=None)
    services.audit_logs.prune_run("old")
    assert bodies(root) >= old_only
    report = prune_old(services)
    assert report.model_bodies_removed == len(old_only)
    assert not (bodies(root) & old_only) and verify_model_record(root, "new").ok


def test_nothing_is_removed_when_a_kept_runs_request_cannot_be_read(tmp_path):
    services = two_runs(tmp_path)
    root = services.run_root
    before = bodies(root)
    manifest = recorded_envelopes(root, "new")[0].request_manifest_sha256
    (root / MODEL_TURN_DIRECTORY / f"{manifest}.json").write_text("{", encoding="utf-8")
    report = prune_old(services)
    assert report.model_bodies_removed == 0
    assert any("no model-turn body was removed" in item.reason for item in report.problems)
    left = {path.name.split(".")[0] for path in (root / MODEL_TURN_DIRECTORY).glob("*.json*")}
    assert left == before
