import json

import pytest

from nailong_agent_sdk.developer_tools import ProblemKind, trace_artifact, verify_traceability
from nailong_agent_sdk.developer_tools.cli import main
from nailong_agent_sdk.foundations.contracts import ToolCall, ToolExecutionResult
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from nailong_agent_sdk.observability.audit_log import AuditTranscriptStore
from nailong_agent_sdk.tools.artifacts import ArtifactStore

MISSING_ID = "sha256:" + "0" * 64


def label(run, call):
    return {
        "agent_identity": f"agent-{run}",
        "agent_run_id": run,
        "tool": "write_draft",
        "tool_call_id": call,
        "iteration": 1,
    }


@pytest.fixture
def world(tmp_path):
    return tmp_path, ArtifactStore(tmp_path), FileToolResultJournal(tmp_path)


def save(world, run, call, path, content):
    _, store, journal = world
    version = store.write_text(path, content, manifest=label(run, call))
    journal.record_for_run(
        run,
        ToolCall(id=call, name="write_draft", arguments={"path": path, "content": content}),
        ToolExecutionResult(
            status="succeeded", output={"artifact_id": version.artifact_id, "path": path}
        ),
    )
    return version


def read(world, run, call, artifact_id, content="x\n"):
    _, _, journal = world
    journal.record_for_run(
        run,
        ToolCall(id=call, name="read_artifact", arguments={"artifact_id": artifact_id}),
        ToolExecutionResult(
            status="succeeded", output={"artifact_id": artifact_id, "content": content}
        ),
    )


def retrieve(world, run, call, tool, arguments):
    _, _, journal = world
    journal.record_for_run(
        run,
        ToolCall(id=call, name=tool, arguments=arguments),
        ToolExecutionResult(status="succeeded", output={"text": "page"}),
    )


def pipeline(world):
    _, store, _ = world
    table = store.write_text("sales.csv", "table\n")
    read(world, "r1", "c1", table.artifact_id)
    facts = save(world, "r1", "w1", "facts.json", "facts\n")
    read(world, "r2", "c2", facts.artifact_id)
    save(world, "r2", "w2", "out.txt", "out\n")
    return table, facts


def kinds(problems):
    return [item.kind for item in problems]


def test_a_clean_chain_traces_from_the_output_to_the_registered_input(world):
    root, _, journal = world
    pipeline(world)
    result = trace_artifact(root, root, "out.txt")
    assert result.ok and not result.problems
    assert [(item.depth, item.path, item.writer.agent_run_id) for item in result.levels] == [
        (0, "out.txt", "r2"),
        (1, "facts.json", "r1"),
    ]
    assert [(item.kind, item.path) for item in result.sources] == [
        ("registered-artifact", "sales.csv")
    ]
    first = result.levels[0]
    assert first.write_handle_id == journal.handles_of("r2")[1]
    assert first.inputs[0].handle_id == journal.handles_of("r2")[0]
    assert first.inputs[0].producer.tool_call_id == "w1" and first.inputs[0].causal is False


def test_an_artifact_can_be_named_by_id_as_well_as_by_path(world):
    root, store, _ = world
    pipeline(world)
    version = store.history("out.txt")[-1]
    assert trace_artifact(root, root, version.artifact_id).levels == (
        trace_artifact(root, root, "out.txt").levels
    )


def test_an_input_read_after_the_write_is_not_available_to_it(world):
    root, store, _ = world
    table = store.write_text("sales.csv", "table\n")
    out = save(world, "r1", "w1", "out.txt", "out\n")
    read(world, "r1", "c1", table.artifact_id)
    result = trace_artifact(root, root, out.artifact_id)
    assert result.ok and result.levels[0].inputs == [] and result.sources == []


def test_data_fetched_from_outside_is_a_source_where_the_trace_ends(world):
    root, _, _ = world
    retrieve(world, "r1", "f1", "web_fetch", {"url": "https://example.test/page"})
    save(world, "r1", "w1", "out.txt", "out\n")
    result = trace_artifact(root, root, "out.txt")
    assert result.ok
    assert [item.kind for item in result.sources] == ["web-fetch"]
    assert "https://example.test/page" in result.sources[0].detail


def test_a_file_read_by_path_with_no_recorded_version_is_a_source_not_a_gap(world):
    root, _, journal = world
    journal.record_for_run(
        "r1",
        ToolCall(id="c1", name="read_file", arguments={"path": "notes.txt"}),
        ToolExecutionResult(
            status="succeeded",
            output={
                "path": "notes.txt",
                "offset": 0,
                "lines": [{"line": 1, "text": "hello"}],
                "truncated": False,
            },
        ),
    )
    save(world, "r1", "w1", "out.txt", "out\n")
    result = trace_artifact(root, root, "out.txt")
    assert result.ok and [item.kind for item in result.sources] == ["unregistered-file"]
    assert result.sources[0].path == "notes.txt"


def test_a_read_of_an_artifact_nobody_wrote_is_dangling(world):
    root, _, _ = world
    read(world, "r2", "c2", MISSING_ID)
    save(world, "r2", "w2", "out.txt", "out\n")
    result = trace_artifact(root, root, "out.txt")
    assert not result.ok and kinds(result.problems) == [ProblemKind.DANGLING_READ]
    assert result.problems[0].tool_call_id == "c2" and result.problems[0].position == 1
    assert MISSING_ID in result.problems[0].detail


def test_identical_content_written_by_two_runs_makes_a_read_ambiguous(world):
    root, _, _ = world
    first = save(world, "r1", "w1", "a.txt", "same\n")
    save(world, "r2", "w2", "b.txt", "same\n")
    read(world, "r3", "c3", first.artifact_id)
    save(world, "r3", "w3", "out.txt", "out\n")
    result = trace_artifact(root, root, "out.txt")
    assert not result.ok and kinds(result.problems) == [ProblemKind.AMBIGUOUS_READ]
    assert "r1" in result.problems[0].detail and "r2" in result.problems[0].detail


def test_identical_content_written_twice_by_one_run_is_not_ambiguous(world):
    root, _, _ = world
    first = save(world, "r1", "w1", "a.txt", "same\n")
    save(world, "r1", "w2", "b.txt", "same\n")
    read(world, "r2", "c2", first.artifact_id)
    save(world, "r2", "w3", "out.txt", "out\n")
    result = trace_artifact(root, root, "out.txt")
    assert result.ok and result.levels[0].inputs[0].candidates == 2


def test_a_version_naming_a_call_the_journal_does_not_hold_is_an_orphan(world):
    root, store, _ = world
    store.write_text("out.txt", "out\n", manifest=label("r1", "ghost"))
    result = trace_artifact(root, root, "out.txt")
    assert not result.ok and kinds(result.problems) == [ProblemKind.ORPHAN_VERSION]
    assert 'call "ghost"' in result.problems[0].detail


def test_a_file_registered_by_a_run_outside_any_tool_call_is_a_source(world):
    root, store, _ = world
    store.write_text("out.txt", "out\n", manifest={"agent_run_id": "setup", "tool": "setup"})
    result = trace_artifact(root, root, "out.txt")
    assert result.ok and [(item.kind, item.run_id) for item in result.sources] == [
        ("registered-artifact", "setup")
    ]
    assert 'written by "setup" outside any tool call' in result.sources[0].detail


def test_a_recorded_call_with_no_run_id_cannot_be_located(world):
    root, store, _ = world
    store.write_text("out.txt", "out\n", manifest={"tool_call_id": "w1"})
    result = trace_artifact(root, root, "out.txt")
    assert kinds(result.problems) == [ProblemKind.UNLOCATABLE_WRITER]
    assert "no run id" in result.problems[0].detail


def test_the_trace_stops_at_the_depth_limit_and_says_so(world):
    root, store, _ = world
    pipeline(world)
    read(world, "r3", "c3", store.history("out.txt")[-1].artifact_id)
    save(world, "r3", "w3", "final.txt", "final\n")
    assert trace_artifact(root, root, "final.txt", max_depth=3).ok
    cut = trace_artifact(root, root, "final.txt", max_depth=2)
    assert not cut.ok and kinds(cut.problems) == [ProblemKind.DEPTH_LIMIT]


def test_an_unknown_artifact_lists_the_recorded_paths(world):
    root, _, _ = world
    pipeline(world)
    with pytest.raises(
        ValueError, match='No recorded artifact has the id or path "nope"'
    ) as raised:
        trace_artifact(root, root, "nope")
    assert "out.txt" in str(raised.value)


def test_a_depth_below_one_and_a_wrong_directory_are_refused(world, tmp_path):
    root, _, _ = world
    pipeline(world)
    with pytest.raises(ValueError, match="max_depth must be at least 1, got 0"):
        trace_artifact(root, root, "out.txt", max_depth=0)
    empty = tmp_path / "elsewhere"
    empty.mkdir()
    with pytest.raises(ValueError, match="holds no .agent-tool-results directory"):
        verify_traceability(empty, root)
    with pytest.raises(ValueError, match="holds no .agent-artifacts directory"):
        verify_traceability(root, empty)


def test_a_clean_run_is_traceable_without_any_failure_or_check(world):
    root, _, journal = world
    pipeline(world)
    report = verify_traceability(root, root)
    assert report.ok and report.intact and report.closed and not report.problems
    assert journal.run_ids() == ["r1", "r2"]
    assert [(item.run_id, item.calls, item.reads, item.writes) for item in report.runs] == [
        ("r1", 2, 1, 1),
        ("r2", 2, 1, 1),
    ]
    assert report.versions == 3 and report.registered_sources == 1
    assert [(item.path, item.complete, item.writes) for item in report.deliverables] == [
        ("out.txt", True, 2)
    ]
    assert any("effect of any other tool" in item for item in report.not_examined)


def test_a_record_removed_from_the_middle_of_a_run_is_reported(world):
    root, _, journal = world
    pipeline(world)
    index = root / ".agent-tool-results" / ".runs" / "r1.handles"
    handles = journal.handles_of("r1")
    index.write_text("\n".join(handles[:1]) + "\n", encoding="utf-8")
    report = verify_traceability(root, root)
    assert not report.ok and not report.closed
    assert kinds(report.problems) == [ProblemKind.ORPHAN_VERSION]
    assert report.problems[0].tool_call_id == "w1" and report.problems[0].path == "facts.json"
    assert [item.complete for item in report.deliverables] == [False]
    assert "orphan-version" in report.summary


def test_a_read_with_no_recorded_write_makes_the_whole_run_not_traceable(world):
    root, _, _ = world
    pipeline(world)
    read(world, "r3", "c3", MISSING_ID)
    save(world, "r3", "w3", "final.txt", "final\n")
    report = verify_traceability(root, root)
    assert not report.ok and kinds(report.problems) == [ProblemKind.DANGLING_READ]
    assert {item.path: item.complete for item in report.deliverables} == {
        "out.txt": True,
        "final.txt": False,
    }


def test_the_check_can_be_limited_to_chosen_runs(world):
    root, _, _ = world
    pipeline(world)
    read(world, "r3", "c3", MISSING_ID)
    assert verify_traceability(root, root, run_ids=["r1", "r2"]).closed
    assert not verify_traceability(root, root, run_ids=["r3"]).closed


def test_an_edited_audit_ledger_breaks_the_integrity_condition(world):
    root, _, _ = world
    pipeline(world)
    audit = AuditTranscriptStore(root)
    for number in range(3):
        audit.append("r1", "tool-result", {"step": number})
    audit.close()
    assert verify_traceability(root, root).intact
    ledger = root / ".agent-audit-logs" / "r1.jsonl"
    lines = ledger.read_text(encoding="utf-8").splitlines()
    lines[1] = lines[1].replace('"step":1', '"step":9')
    ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report = verify_traceability(root, root)
    assert not report.intact and not report.ok
    broken = next(item for item in report.evidence if item.name == "audit ledger of r1")
    assert broken.ok is False and "altered" in broken.detail
    assert "a ledger fails its integrity check" in report.summary


def test_the_command_line_reports_a_clean_run_and_a_gap(world, capsys):
    root, _, _ = world
    pipeline(world)
    assert main(["verify-traceability", str(root), str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert main(["trace-artifact", str(root), str(root), "out.txt"]) == 0
    assert json.loads(capsys.readouterr().out)["levels"][0]["path"] == "out.txt"
    read(world, "r3", "c3", MISSING_ID)
    assert main(["verify-traceability", str(root), str(root)]) == 1
    assert json.loads(capsys.readouterr().out)["problems"][0]["kind"] == "dangling-read"
    assert main(["trace-artifact", str(root), str(root), "nope"]) == 3
