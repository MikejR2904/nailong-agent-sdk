import json

import pytest

from nailong_agent_sdk.agent.model import ScriptedModel
from nailong_agent_sdk.agent.model_recording import (
    DEFAULT_STABILITY,
    MODEL_TURN_DIRECTORY,
    ModelTurnStore,
    RedactionRules,
    StabilityRules,
    TextMask,
    context_from_body,
)
from nailong_agent_sdk.agent.model_replay import (
    ServedModel,
    differing_paths,
    load_recorded_run,
    recorded_envelopes,
)
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools.model_record import (
    ModelRecordProblemKind as Kind,
)
from nailong_agent_sdk.developer_tools.model_record import _results, verify_model_record
from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.foundations.hashing import canonical_hash
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from tests.agent.test_model_recording import AGENT, WRITE, options, recorded_run
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat


def writes(count):
    return [
        tool_chat(
            f"c{index}", "write_draft", {"path": "out.txt", "content": f"draft number {index}"}
        )
        for index in range(1, count + 1)
    ] + [final_chat()]


LONG = writes(5)


def test_the_digest_of_the_body_the_adapter_sent_is_recorded_per_turn(tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "service")
    transport = ScriptedChatTransport([WRITE, final_chat()])
    arun(AgentTaskRunner(services, transport=transport).run(AGENT, task(), options()))
    envelopes = recorded_envelopes(services.run_root, "t1")
    sent = [canonical_hash(request["payload"]) for request in transport.requests]
    assert [item.wire_sha256 for item in envelopes] == sent
    assert verify_model_record(services.run_root, "t1").footprint.turns_with_wire_digest == 2


def test_a_model_that_does_not_report_the_wire_body_leaves_no_digest(tmp_path):
    _result, services = recorded_run(tmp_path)
    assert all(item.wire_sha256 is not None for item in recorded_envelopes(services.run_root, "t1"))
    model = ServedModel(load_recorded_run(services.run_root, "t1"))
    assert not hasattr(model, "wire_request_sha256")


def test_replay_lists_what_the_stability_rules_ignored_instead_of_hiding_it(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    again = AgentRuntimeServices.open(tmp_path / "again")
    served = ServedModel(turns)
    runner = AgentTaskRunner(again, transport=ScriptedChatTransport([]))
    arun(runner.run(AGENT, task(), options(record_model_turns=False), model=served))
    assert served.ignored and served.ignored[0].turn == 2
    assert any("occurrence_id" in path or "created_at" in path for path in served.ignored[0].paths)


def test_a_drift_names_where_the_requests_differ(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    context = context_from_body(turns[0].request)
    other = type(context)(**{**context.__dict__, "output_schema": {"type": "object"}})
    with pytest.raises(AgentSdkError) as caught:
        arun(ServedModel(turns).next_turn(other))
    paths = caught.value.details["paths"]
    assert paths and all(path.startswith("/output_schema") for path in paths)
    assert "first at ['/output_schema" in str(caught.value)


def test_rules_that_are_not_the_recorded_ones_are_refused_up_front(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    different = StabilityRules(volatile_keys=["occurrence_id"])
    with pytest.raises(ValueError, match="recorded under stability rules"):
        ServedModel(turns, stability=different)


def test_rules_given_with_the_run_are_the_ones_named_in_its_envelopes(tmp_path):
    custom = StabilityRules(
        volatile_keys=[*DEFAULT_STABILITY.volatile_keys, "message"],
        masks=[*DEFAULT_STABILITY.masks, TextMask(name="digits", pattern=r"\d+", replacement="N")],
    )
    _result, services = recorded_run(tmp_path, stability_rules=custom.model_dump())
    envelopes = recorded_envelopes(services.run_root, "t1")
    assert {item.stability_rules_sha256 for item in envelopes} == {custom.digest}
    turns = load_recorded_run(services.run_root, "t1")
    assert ServedModel(turns, stability=custom).served == 0


def test_a_secret_is_removed_before_anything_is_stored_or_hashed(tmp_path):
    _result, services = recorded_run(
        tmp_path, redaction={"patterns": ["draft(ed)?"], "replacement": "[x]"}
    )
    stored = " ".join(
        path.read_text(encoding="utf-8")
        for path in (services.run_root / MODEL_TURN_DIRECTORY).glob("*.json")
    )
    assert "drafted" not in stored and "[x]" in stored
    envelopes = recorded_envelopes(services.run_root, "t1")
    rules = RedactionRules(patterns=["draft(ed)?"], replacement="[x]")
    assert {item.redaction_sha256 for item in envelopes} == {rules.digest}
    assert verify_model_record(services.run_root, "t1").ok


def test_a_redacted_record_is_served_only_with_the_redaction_it_was_made_under(tmp_path):
    _result, services = recorded_run(tmp_path, redaction={"patterns": ["drafted"]})
    turns = load_recorded_run(services.run_root, "t1")
    with pytest.raises(ValueError, match="serve it with the redaction it was recorded under"):
        ServedModel(turns)
    assert ServedModel(turns, redaction=RedactionRules(patterns=["drafted"]))


def test_a_run_without_redaction_names_none_in_its_envelopes(tmp_path):
    _result, services = recorded_run(tmp_path)
    assert {item.redaction_sha256 for item in recorded_envelopes(services.run_root, "t1")} == {None}


def test_list_items_are_stored_once_however_many_turns_show_them(tmp_path):
    _result, services = recorded_run(tmp_path, bodies=LONG)
    report = verify_model_record(services.run_root, "t1")
    assert report.ok and report.turns == 6
    footprint = report.footprint
    assert footprint.stored_bytes < footprint.logical_bytes
    assert footprint.saved_fraction > 0.2
    assert footprint.ledger_bytes < footprint.stored_bytes


def test_the_longer_the_run_the_larger_the_share_that_is_not_stored_again(tmp_path):
    _short, short = recorded_run(tmp_path / "short", bodies=writes(2))
    _long, long = recorded_run(tmp_path / "long", bodies=writes(14))
    saved = [
        verify_model_record(item.run_root, "t1").footprint.saved_fraction for item in (short, long)
    ]
    assert saved[1] > saved[0] > 0


def test_a_request_stored_in_items_comes_back_whole(tmp_path):
    store = ModelTurnStore(tmp_path)
    body = {"iteration": 3, "observations": [{"a": 1}, {"b": 2}], "episodes": [], "task": {"x": 1}}
    logical, manifest = store.put_request(body)
    assert store.get_request(manifest) == body
    assert logical == canonical_hash(body) != manifest
    assert len(store.request_digests(manifest)) == 3
    again = dict(body, iteration=4, observations=[*body["observations"], {"c": 3}])
    _, second = store.put_request(again)
    assert len(set(store.request_digests(manifest)) & set(store.request_digests(second))) == 2


def test_an_item_that_was_removed_from_a_stored_request_is_found(tmp_path):
    _result, services = recorded_run(tmp_path)
    store = ModelTurnStore(services.run_root, read_only=True)
    first = recorded_envelopes(services.run_root, "t1")[1]
    manifest = store.get(first.request_manifest_sha256)
    victim = next(iter(manifest["__chunks__"]["observations"]))
    (services.run_root / MODEL_TURN_DIRECTORY / f"{victim}.json").unlink()
    kinds = [item.kind for item in verify_model_record(services.run_root, "t1").problems]
    assert Kind.BODY_MISSING in kinds


def test_a_request_whose_items_reassemble_to_something_else_is_found(tmp_path):
    _result, services = recorded_run(tmp_path)
    envelope = recorded_envelopes(services.run_root, "t1")[0]
    store = ModelTurnStore(services.run_root)
    other = store.put({"another": "item"})
    manifest = store.get(envelope.request_manifest_sha256)
    manifest["__chunks__"] = {"observations": [other]}
    forged = store.put(manifest)
    assert forged != envelope.request_manifest_sha256
    from nailong_agent_sdk.agent.model_recording import ModelTurnEnvelope

    swapped = ModelTurnEnvelope.seal(
        **{**envelope.model_dump(exclude={"envelope_sha256"}), "request_manifest_sha256": forged}
    )
    assert store.get_request(swapped.request_manifest_sha256) != store.get_request(
        envelope.request_manifest_sha256
    )


def test_a_result_shown_as_another_call_is_found(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    request = json.loads(json.dumps(turns[1].request))
    request["observations"][0]["tool_call_id"] = "somebody-else"
    problems = []
    journal = FileToolResultJournal(services.run_root, read_only=True)
    checked = _results(request, journal, 2, 2, problems)
    assert checked == 1 and [item.kind for item in problems] == [Kind.RESULT_MISMATCH]
    assert "somebody-else" in problems[0].detail


def test_a_result_whose_size_changed_is_found(tmp_path):
    _result, services = recorded_run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    request = json.loads(json.dumps(turns[1].request))
    request["observations"][0]["result"]["handle"]["byte_count"] += 1
    problems = []
    _results(request, FileToolResultJournal(services.run_root, read_only=True), 2, 2, problems)
    assert [item.kind for item in problems] == [Kind.RESULT_ALTERED]


def test_recording_reports_how_long_each_turn_spent_on_it(tmp_path):
    model = ScriptedModel([{"type": "final", "output": {}}])
    from nailong_agent_sdk.agent.model_recording import record_model_turns

    emitted = []
    wrapper = record_model_turns(model, ModelTurnStore(tmp_path), "t1", emitted.append)
    _result, services = recorded_run(tmp_path / "x")
    context = context_from_body(load_recorded_run(services.run_root, "t1")[0].request)
    arun(wrapper.next_turn(context))
    assert len(wrapper.overhead_seconds) == 1 and wrapper.overhead_seconds[0] >= 0
    assert len(emitted) == 1 and emitted[0]["run_id"] == "t1"


def test_the_paths_where_two_bodies_differ_are_pointers_and_bounded():
    assert differing_paths({"a": {"b": 1, "c": 2}}, {"a": {"b": 1, "c": 3}}) == ["/a/c"]
    assert differing_paths([1, 2], [1, 2, 3]) == ["/2"]
    many = differing_paths(dict.fromkeys("abcdefghijkl", 1), dict.fromkeys("abcdefghijkl", 2))
    assert len(many) == 8


def test_envelopes_in_a_ledger_that_fails_its_own_chain_are_not_trusted(tmp_path):
    import sqlite3

    _result, services = recorded_run(tmp_path)
    services.telemetry.close()
    connection = sqlite3.connect(services.run_root / ".agent-telemetry" / "telemetry.sqlite3")
    connection.execute(
        "UPDATE events SET event_json = replace(event_json, 'run.created', 'run.forged') "
        "WHERE event_type = 'run.created'"
    )
    connection.commit()
    connection.close()
    report = verify_model_record(services.run_root, "t1")
    assert not report.ok
    assert Kind.LEDGER_CHAIN_BROKEN in [item.kind for item in report.problems]
