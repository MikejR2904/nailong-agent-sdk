import pytest

from nailong_agent_sdk.developer_tools.attribute_lineage import (
    InputKind,
    OriginKind,
    attribute_lineage,
)
from nailong_agent_sdk.developer_tools.attribute_root_cause import (
    CauseBasis,
    CauseKind,
    FaultClass,
    attribute_root_cause,
)
from nailong_agent_sdk.foundations.contracts import ToolCall, ToolExecutionResult
from nailong_agent_sdk.foundations.hashing import canonical_json
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from tests.support.agents import final
from tests.support.diagnosis_runs import record


def bad_content(path, content):
    return b"BAD" in content


def bad_result(tool, arguments, result):
    return "BAD" in canonical_json(result)


class World:
    def __init__(self, root):
        self.root = root
        self.store, self.journal = ArtifactStore(root), FileToolResultJournal(root)

    def call(self, run, call_id, name, arguments, output):
        return self.journal.record_for_run(
            run,
            ToolCall(id=call_id, name=name, arguments=arguments),
            ToolExecutionResult(status="succeeded", output=output),
        )

    def write(self, run, call_id, path, text):
        self.call(run, call_id, "write_draft", {"path": path, "content": text}, {"ok": True})
        return self.store.write_text(
            path,
            text,
            manifest={
                "agent_identity": f"agent-{run}",
                "agent_run_id": run,
                "tool": "write_draft",
                "tool_call_id": call_id,
                "iteration": 1,
            },
        )

    def read(self, run, call_id, version, text):
        arguments = {"artifact_id": version.artifact_id}
        self.call(run, call_id, "read_artifact", arguments, {**arguments, "content": text})

    def trace(self, run, *, check=bad_result):
        return attribute_lineage(self.root, self.root, run, bad_content, is_defective_result=check)

    def causes(self, run, **options):
        options.setdefault("result_check", bad_result)
        record(self.root, run, [final()])
        return attribute_root_cause(
            self.root,
            run,
            workspace=self.root,
            content_check=bad_content,
            assume_fault=True,
            **options,
        )


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.mark.parametrize(
    ("tool", "output", "kind"),
    [
        ("lookup_spec", {"value": "BAD 7"}, InputKind.TOOL_RESULT),
        ("mcp__db__query", {"rows": [["BAD"]]}, InputKind.TOOL_RESULT),
        ("agent_helper", "the value is BAD", InputKind.TOOL_RESULT),
        ("recall_memory", {"notes": ["BAD"]}, InputKind.TOOL_RESULT),
        (
            "run_command",
            {"exit_code": 0, "outcome": "succeeded", "output": "BAD"},
            InputKind.PROCESS_OUTPUT,
        ),
    ],
)
def test_bad_data_from_any_tool_is_named_and_the_later_write_is_not_blamed(
    world, tool, output, kind
):
    world.call("r1", "c1", tool, {"q": "x"}, output)
    world.read("r2", "c2", world.write("r1", "w1", "a.txt", "BAD copy"), "BAD copy")
    result = world.trace("r2")
    assert result.origin_kind is OriginKind.EXTERNAL_INPUT and result.origin is None
    assert (result.origin_run_id, result.origin_input.tool_call_id) == ("r1", "c1")
    assert result.origin_input.kind is kind and result.origin_settled


def test_a_file_with_no_recorded_version_is_an_input_not_a_gap(world):
    lines = [{"line": 1, "text": "BAD spec"}]
    world.call("r1", "c1", "read_file", {"path": "spec.txt"}, {"offset": 0, "lines": lines})
    result = world.trace("r1")
    assert not result.ok
    assert result.origin_input.kind is InputKind.UNREGISTERED_FILE
    assert result.origin_input.source == "spec.txt"


def test_inputs_nobody_checked_keep_the_writer_from_being_called_the_certain_origin(world):
    world.call("r1", "c1", "lookup_spec", {"q": "x"}, {"value": "BAD 7"})
    world.read("r2", "c2", world.write("r1", "w1", "a.txt", "BAD copy"), "BAD copy")
    result = world.trace("r2", check=None)
    assert result.origin_kind is OriginKind.ARTIFACT_WRITE and not result.origin_settled
    assert "1 other input(s) it received, which were not checked" in result.origin_reason


def test_a_bad_input_that_came_after_the_write_is_not_its_origin(world):
    version = world.write("r1", "w1", "a.txt", "BAD first")
    world.call("r1", "c1", "web_fetch", {"url": "https://example.org"}, {"text": "BAD later"})
    world.read("r2", "c2", version, "BAD first")
    result = world.trace("r2")
    assert result.origin_kind is OriginKind.ARTIFACT_WRITE
    assert result.origin.tool_call_id == "w1" and result.origin_settled


def test_two_independent_bad_sources_are_both_reported_and_neither_is_picked(world):
    world.read("r2", "c1", world.write("rA", "wA", "a.txt", "BAD a"), "BAD a")
    world.read("r2", "c2", world.write("rB", "wB", "b.txt", "BAD b"), "BAD b")
    result = world.trace("r2")
    assert result.origin.agent_run_id == "rA"
    (other,) = result.other_origins
    assert (other.writer.agent_run_id, other.may_repeat_call) == ("rB", None)
    causes = world.causes("r2")
    assert causes.primary is None
    assert {item.run_id for item in causes.co_origins} == {"rA", "rB"}


def test_a_later_command_that_may_repeat_an_earlier_bad_input_does_not_hide_the_first(world):
    world.call("r1", "c1", "web_fetch", {"url": "https://example.org"}, {"text": "BAD page"})
    world.call("r1", "c2", "lookup_spec", {"q": "x"}, {"value": "BAD again"})
    (other,) = world.trace("r1").other_origins
    assert other.input.tool_call_id == "c2" and other.may_repeat_call == "c1"
    primary = world.causes("r1").primary
    assert (primary.run_id, primary.subject) == ("r1", "web_fetch call c1")


def test_two_readers_of_one_bad_file_lead_to_one_origin(world):
    version = world.write("r0", "w0", "a.txt", "BAD a")
    world.read("r1", "c1", version, "BAD a")
    world.read("r2", "c2", version, "BAD a")
    world.read("r2", "c3", world.write("r1", "w1", "b.txt", "BAD b"), "BAD b")
    result = world.trace("r2")
    assert result.origin.agent_run_id == "r0" and result.other_origins == []


def test_a_result_that_repeats_the_agents_own_arguments_is_not_taken_for_the_source(world):
    arguments = {"command": "echo BAD"}
    output = {"exit_code": 0, "outcome": "succeeded", "output": "BAD"}
    world.call("r1", "c1", "run_command", arguments, output)
    alone = world.trace("r1")
    assert alone.origin_kind is OriginKind.NONE and alone.hops[0].ambiguous
    assert "both the arguments and the result" in alone.origin_reason
    world.read("r2", "c2", world.write("r1", "w1", "a.txt", "BAD copy"), "BAD copy")
    later = world.trace("r2")
    assert later.origin.tool_call_id == "w1"
    assert 'arguments of call "c1"' in later.origin_reason
    found = world.causes("r2").candidates
    (result,) = [
        item for item in found if item.kind is CauseKind.DEFECTIVE_RESULT and item.run_id == "r1"
    ]
    assert result.fault_class is FaultClass.UNCLASSIFIED


def test_a_check_for_missing_text_does_not_flag_every_argument(world):
    def lacks_unit(tool, arguments, result):
        return "volt" not in canonical_json(result)

    world.call("r1", "c1", "lookup_spec", {"q": "supply"}, {"value": "0.8"})
    result = world.trace("r1", check=lacks_unit)
    assert result.origin_input.tool_call_id == "c1" and not result.origin_input.in_arguments


def test_the_origin_candidate_names_the_run_that_received_the_bad_input(world):
    world.call("r1", "c1", "lookup_spec", {"q": "x"}, {"value": "BAD 7"})
    world.read("r2", "c2", world.write("r1", "w1", "a.txt", "BAD copy"), "BAD copy")
    primary = world.causes("r2").primary
    assert primary.kind is CauseKind.UPSTREAM_ORIGIN and primary.basis is CauseBasis.TRACED
    assert (primary.run_id, primary.subject) == ("r1", "lookup_spec call c1")
