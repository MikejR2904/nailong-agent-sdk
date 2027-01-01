"""A result that a tool made from files leads to the files that had to change and their writers."""

import json

import pytest

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.developer_tools.attribute_lineage import attribute_lineage
from nailong_agent_sdk.developer_tools.attribute_result import attribute_result_defect
from nailong_agent_sdk.developer_tools.attribute_root_cause import attribute_root_cause
from nailong_agent_sdk.developer_tools.trace_impact import trace_impact
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from nailong_agent_sdk.starter import Agent, ModelSetup, dev_tools, note_files_used, tool
from tests.support.agents import final, tool_call
from tests.support.developer_tool_runs import cli

FAILED = "tests FAILED"


def fails(tool_name, arguments, result):
    return FAILED in str(result.get("output"))


def nothing(path, content):
    return False


def write(ident, path, content):
    return tool_call(ident, "write_file", {"path": path, "content": content})


def simulate(ident):
    return tool_call(ident, "simulate", {})


@pytest.fixture
def session(tmp_path):
    work = tmp_path / "work"
    work.mkdir()

    @tool
    def simulate() -> str:
        """Run the tests on the design."""
        files = [name for name in ("rtl.v", "tb.v") if (work / name).is_file()]
        note_files_used(work, files)
        text = "".join((work / name).read_text(encoding="utf-8") for name in files)
        if "crash" in text:
            raise ValueError("tests FAILED to start")
        return FAILED if "bad" in text else "tests passed"

    def run(*turns):
        with Agent(
            model=ModelSetup(ScriptedModel([*turns, final()]), "scripted", "scripted-1"),
            instructions="work",
            tools=[*dev_tools(work, allow_commands=False, record_writes=work), simulate],
            approve=lambda request: True,
            workspace=work,
            recoverable_refusals=True,
        ) as agent:
            return agent.run_sync("go").result.task_id

    return work, run


def named(report):
    return {item.path: item.had_to_change for item in report.first_defective.files.files}


def test_the_files_that_had_to_change_are_named_with_the_calls_that_wrote_them(session):
    work, run = session
    run_id = run(
        write("w1", "rtl.v", "good"),
        write("w2", "tb.v", "bad"),
        simulate("s1"),
        write("w3", "tb.v", "fixed"),
        simulate("s2"),
    )
    report = attribute_result_defect(work, run_id, fails, workspace=work)
    assert named(report) == {"rtl.v": False, "tb.v": True}
    files = report.first_defective.files
    assert files.passed_in_call == "s2" and [i.path for i in files.suspects] == ["tb.v"]
    assert files.suspects[0].writer.tool_call_id == "w2"
    assert "only tb.v differ(s)" in report.summary and "is not decided here" in report.summary


def test_the_trace_and_the_root_cause_go_on_to_the_write_when_one_file_is_left(session):
    work, run = session
    run_id = run(
        write("w1", "rtl.v", "bad"),
        write("w2", "tb.v", "test"),
        simulate("s1"),
        write("w3", "rtl.v", "good"),
        simulate("s2"),
    )
    traced = attribute_lineage(work, work, run_id, nothing, is_defective_result=fails)
    assert traced.origin.tool_call_id == "w1" and "rtl.v" in traced.origin_reason
    report = attribute_root_cause(
        work, run_id, workspace=work, content_check=nothing, result_check=fails, assume_fault=True
    )
    assert report.primary.writer.tool_call_id == "w1" and report.primary.decision is not None
    assert not any(
        item.writer is not None and item.writer.tool_call_id == "w2" for item in report.candidates
    )


def test_several_changed_files_are_listed_and_none_is_singled_out(session):
    work, run = session
    run_id = run(
        write("w1", "rtl.v", "bad"),
        write("w2", "tb.v", "bad"),
        simulate("s1"),
        write("w3", "rtl.v", "good"),
        write("w4", "tb.v", "fixed"),
        simulate("s2"),
    )
    report = attribute_root_cause(
        work, run_id, workspace=work, content_check=nothing, result_check=fails, assume_fault=True
    )
    writes = {i.subject: i.basis.value for i in report.candidates if i.kind == "defective-write"}
    assert writes == {"rtl.v": "ambiguous", "tb.v": "ambiguous"}
    assert report.primary.writer is None and "simulate" in report.primary.subject


def test_a_run_that_passed_earlier_or_in_another_session_is_compared_with(session):
    work, run = session
    run(write("w1", "rtl.v", "good"), write("w2", "tb.v", "test"), simulate("s1"))
    later = run(write("w3", "rtl.v", "bad again"), simulate("s2"))
    report = attribute_result_defect(work, later, fails, workspace=work)
    assert named(report) == {"rtl.v": True, "tb.v": False}
    assert report.first_defective.files.suspects[0].writer.tool_call_id == "w3"


def test_without_a_passing_result_the_files_are_named_but_not_told_apart(session):
    work, run = session
    run_id = run(write("w1", "rtl.v", "bad"), write("w2", "tb.v", "test"), simulate("s1"))
    report = attribute_result_defect(work, run_id, fails, workspace=work)
    assert named(report) == {"rtl.v": None, "tb.v": None}
    assert "nothing tells the files apart" in report.summary
    assert not report.first_defective.files.narrowed


def test_a_tool_that_failed_still_says_what_it_read(session):
    work, run = session
    run_id = run(
        write("w1", "rtl.v", "crash"), simulate("s1"), write("w2", "rtl.v", "ok"), simulate("s2")
    )

    def failed(tool_name, arguments, result):
        return result["status"] == "failed"

    report = attribute_result_defect(work, run_id, failed, workspace=work)
    assert named(report) == {"rtl.v": True}
    traced = attribute_lineage(work, work, run_id, nothing, is_defective_result=failed)
    assert traced.origin.tool_call_id == "w1"


def test_whoever_ran_a_tool_on_a_file_counts_as_reached_by_it(session):
    work, run = session
    writer = run(write("w1", "rtl.v", "bad"))
    reader = run(simulate("s1"))
    reached = trace_impact(work, work, writer).exposed
    assert [item.run_id for item in reached] == [reader]
    assert reached[0].exposures[0].path == "rtl.v"


def test_the_model_does_not_see_the_digests_and_other_results_stay_as_they_were(session):
    work, run = session
    run_id = run(write("w1", "rtl.v", "good"), simulate("s1"))
    journal = FileToolResultJournal(work, read_only=True)
    first, second = (journal.read(item)["result"] for item in journal.handles_of(run_id))
    assert "files_used" not in first and [i["path"] for i in second["files_used"]] == ["rtl.v"]
    note_files_used(work, ["not there"])


def test_the_command_line_ties_the_files_to_their_writers(session):
    work, run = session
    run_id = run(write("w1", "rtl.v", "bad"), simulate("s1"))
    done = cli("attribute-result", work, run_id, "--contains", FAILED, "--workspace", work)
    files = json.loads(done.stdout)["first_defective"]["files"]["files"]
    assert done.returncode == 1 and files[0]["writers"][0]["tool_call_id"] == "w1"
