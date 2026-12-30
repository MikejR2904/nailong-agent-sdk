import json

import pytest

from nailong_agent_sdk.foundations.contracts import ToolCall, ToolExecutionResult
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal, ToolResultChanged

KEY = "sk-ant-api03-" + "a1B2c3D4" * 5


def record(root, output, run_id="r1"):
    journal = FileToolResultJournal(root)
    scoped = journal.for_run(run_id) if hasattr(journal, "for_run") else journal
    call = ToolCall(id="c1", name="simulate", arguments={"seed": 1})
    return scoped.record(call, ToolExecutionResult(status="succeeded", output=output))


def stored(root, handle):
    return root / ".agent-tool-results" / f"{handle.handle_id}.json"


def test_a_result_reads_back_from_a_new_journal(tmp_path):
    handle = record(tmp_path, "PASS")
    found = FileToolResultJournal(tmp_path, read_only=True).read(handle.handle_id)
    assert found["result"]["output"] == "PASS"


def test_a_result_that_was_edited_on_disk_is_not_handed_out(tmp_path):
    handle = record(tmp_path, "FAIL")
    path = stored(tmp_path, handle)
    path.write_text(path.read_text(encoding="utf-8").replace("FAIL", "PASS"), encoding="utf-8")
    with pytest.raises(ToolResultChanged, match="was changed after it was recorded"):
        FileToolResultJournal(tmp_path, read_only=True).read(handle.handle_id)


def test_a_result_from_before_hashes_were_noted_still_reads(tmp_path):
    handle = record(tmp_path, "PASS")
    noted = list((tmp_path / ".agent-tool-results").rglob("*.hashes"))
    assert noted
    for path in noted:
        path.unlink()
    assert FileToolResultJournal(tmp_path).read(handle.handle_id)["result"]["output"] == "PASS"


def test_a_key_in_a_result_is_not_written_down(tmp_path):
    handle = record(tmp_path, {"config": f"key = {KEY}", "lines": 3})
    text = stored(tmp_path, handle).read_text(encoding="utf-8")
    assert KEY not in text and json.loads(text)["result"]["output"]["lines"] == 3
