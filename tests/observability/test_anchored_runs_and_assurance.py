import json

import pytest

from nailong_agent_sdk.agent.evidence_profile.assurance import assurance_of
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


class RemoteSink:
    def location(self, run_id):
        return run_id

    def read_all(self, run_id):
        return []

    def append(self, run_id, record):
        return None

    def is_inside(self, root):
        return False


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
    assert anchored_run_ids(RemoteSink()) is None


def test_a_local_anchor_is_called_local_and_names_what_it_cannot_catch(tmp_path):
    result = assurance_of(FileCheckpointSink(tmp_path), SIGNER)
    assert result.level == "local" and result.time == "local-clock"
    text = " ".join(result.cannot_catch)
    assert "nothing then lists the run as missing" in text
    assert "same secret" in text and "backdating" in text
    assert "on this machine" in result.describe()


def test_a_remote_witness_with_trusted_time_drops_the_local_limits():
    result = assurance_of(RemoteSink(), SIGNER, timestamped=True)
    assert result.level == "witnessed" and result.time == "trusted-timestamp"
    text = " ".join(result.cannot_catch)
    assert "colludes" in text and "backdating" not in text and "nothing then lists" not in text


def test_a_readable_recorder_makes_a_local_sink_witnessed(tmp_path):
    result = assurance_of(FileCheckpointSink(tmp_path), None, recorder_readable=True)
    assert result.level == "witnessed" and "asymmetric" in result.signing
