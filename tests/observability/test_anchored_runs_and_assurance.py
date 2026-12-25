import json

import pytest

from nailong_agent_sdk.agent.evidence_profile.assurance import assurance_from, assurance_of
from nailong_agent_sdk.agent.evidence_profile.checks import EvidenceFinding
from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.observability.signers import HmacSha256Signer
from nailong_agent_sdk.observability.sinks import (
    FileCheckpointSink,
    anchored_run_ids,
    checkpoint_path,
)

SIGNER = HmacSha256Signer("k" * 40, signer_id="local-anchor")


def head(run_id):
    return json.dumps({"schema_version": "agent-sdk-run-head-checkpoint-v2", "run_id": run_id})


def tree(name):
    return json.dumps({"schema_version": "agent-sdk-merkle-tree-head-v2", "name": name})


class UndeclaredSink:
    def location(self, run_id):
        return run_id

    def read_all(self, run_id):
        return []

    def append(self, run_id, record):
        return None

    def is_inside(self, root):
        return False


class WitnessSink(UndeclaredSink):
    custody = "remote"


def finding(check, ok=True, standing=None):
    return EvidenceFinding(check=check, ok=ok, detail="d", standing=standing)


def test_a_file_sink_lists_the_runs_it_holds_a_checkpoint_for(tmp_path):
    sink = FileCheckpointSink(tmp_path)
    sink.append("run-1", head("run-1"))
    sink.append("run-1.audit.merkle", tree("run-1.audit.merkle"))
    sink.append("run-2", head("run-2"))
    assert anchored_run_ids(sink) == ["run-1", "run-2"]


def test_a_run_id_that_is_not_a_file_name_is_listed_by_its_own_name(tmp_path):
    sink = FileCheckpointSink(tmp_path)
    sink.append("team/run 3", head("team/run 3"))
    assert checkpoint_path(tmp_path, "team/run 3").name != "team/run 3.checkpoints.jsonl"
    assert anchored_run_ids(sink) == ["team/run 3"]


def test_a_missing_directory_and_an_empty_file_list_nothing(tmp_path):
    assert FileCheckpointSink(tmp_path / "nowhere").run_ids() == []
    sink = FileCheckpointSink(tmp_path)
    checkpoint_path(tmp_path, "empty").write_bytes(b"")
    assert sink.run_ids() == []


def test_a_checkpoint_file_that_names_no_run_is_refused_with_its_path(tmp_path):
    path = checkpoint_path(tmp_path, "run-1")
    path.write_text("not json\n", encoding="utf-8")
    with pytest.raises(AgentSdkError) as raised:
        FileCheckpointSink(tmp_path).run_ids()
    assert raised.value.code == "RUN_CHECKPOINT_UNREADABLE" and str(path) in str(raised.value)
    path.write_text(json.dumps({"other": 1}) + "\n", encoding="utf-8")
    with pytest.raises(AgentSdkError, match="names neither a run_id nor a tree-head name"):
        FileCheckpointSink(tmp_path).run_ids()


def test_a_sink_that_cannot_list_returns_none():
    assert anchored_run_ids(UndeclaredSink()) is None


def test_a_local_anchor_is_called_local_and_names_what_it_cannot_catch(tmp_path):
    result = assurance_of(FileCheckpointSink(tmp_path), SIGNER)
    assert result.level == "local" and result.time == "local-clock"
    text = " ".join(result.cannot_catch)
    assert "nothing then lists the run as missing" in text
    assert "same secret" in text and "backdating" in text
    assert "on this machine" in result.describe()


def test_a_witness_that_agreed_with_trusted_time_drops_the_local_limits():
    result = assurance_of(WitnessSink(), SIGNER, sink_verified=True, timestamps_verified=True)
    assert result.level == "witnessed" and result.time == "trusted-timestamp"
    text = " ".join(result.cannot_catch)
    assert "colludes" in text and "backdating" not in text and "nothing then lists" not in text


def test_a_sink_that_does_not_say_who_holds_it_is_never_called_witnessed():
    result = assurance_of(UndeclaredSink(), None, sink_verified=True)
    assert result.level == "unknown" and "does not say who controls it" in result.store
    assert result.signing == "no key that was checked"
    assert "no independent copy was confirmed" in result.cannot_catch[0]


def test_a_configured_witness_counts_only_once_its_copy_agreed():
    refused = assurance_from([finding("run-heads", ok=False)], WitnessSink(), SIGNER)
    assert refused.level == "unknown" and "was not confirmed for this run" in refused.store
    assert assurance_from([finding("run-heads")], WitnessSink(), SIGNER).level == "witnessed"


def test_a_recorder_counts_only_when_its_copy_and_its_attestation_both_held(tmp_path):
    sink = FileCheckpointSink(tmp_path)
    copy, attested = finding("recorder"), finding("recorder-attestation")
    assert assurance_from([copy, attested], sink, None).level == "witnessed"
    assert assurance_from([copy, attested], None, None).signing == "the recorder's own key"
    assert assurance_from([copy], sink, None).level == "local"
    failed = finding("recorder", ok=False)
    assert assurance_from([failed, attested], sink, None).level == "local"


def test_stamps_that_were_not_all_verified_are_not_trusted_time(tmp_path):
    sink = FileCheckpointSink(tmp_path)
    for standing in ("tolerated", "not-applicable"):
        loose = assurance_from([finding("timestamps", standing=standing)], sink, SIGNER)
        assert loose.time == "local-clock" and "backdating" in " ".join(loose.cannot_catch)
    assert assurance_from([finding("timestamps")], sink, SIGNER).time == "trusted-timestamp"
