import asyncio
import json

import pytest

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.developer_tools import ExposureKind, trace_impact
from nailong_agent_sdk.developer_tools.cli import main
from nailong_agent_sdk.starter import Agent, ModelSetup
from nailong_agent_sdk.starter.handoffs import AnswerSource, answers_given
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from tests.developer_tools.test_attribute_lineage_inputs import record


def says(text):
    return {"type": "final", "output": {"status": "complete", "answer": text}}


def calls(call_id, name, /, **arguments):
    return {"type": "tool-call", "call": {"id": call_id, "name": name, "arguments": arguments}}


def run(root, name, turns, tools=(), given=()):
    built = Agent(
        model=ModelSetup(ScriptedModel(turns), "script", "script"),
        instructions="work",
        tools=list(tools),
        workspace=root,
        max_steps=6,
        name=name,
    )
    try:
        with answers_given(list(given)):
            return asyncio.run(built.run("go")).result.task_id
    finally:
        built.close()


def after(run_id, label="earlier"):
    return [AnswerSource(label, run_id, "the period is BAD")]


def test_an_answer_passed_down_a_chain_reaches_every_later_run(tmp_path):
    first = run(tmp_path, "one", [says("the period is BAD")])
    second = run(tmp_path, "two", [says("the period is BAD")], given=after(first))
    third = run(tmp_path, "three", [says("done")], given=after(second))
    run(tmp_path, "apart", [says("nothing to do with it")])
    report = trace_impact(tmp_path, tmp_path, first)
    assert [(item.run_id, item.depth) for item in report.exposed] == [(second, 1), (third, 2)]
    assert report.exposed[0].exposures[0].kind is ExposureKind.GIVEN_ANSWER
    assert "2 other run(s)" in report.summary
    assert trace_impact(tmp_path, tmp_path, third).exposed == []


def test_a_bad_helper_answer_reaches_the_agent_that_asked(tmp_path):
    helper = Agent(
        model=ModelSetup(ScriptedModel([says("BAD")]), "script", "script"),
        instructions="work",
        workspace=tmp_path,
        name="helper",
    )
    asks = helper.as_tool(name="ask_helper", description="Ask.", read_only=True)
    lead = run(tmp_path, "lead", [calls("c1", "ask_helper", task="find it"), says("ok")], [asks])
    helper.close()
    from nailong_agent_sdk.developer_tools.agent_handoffs import recorded_handoffs

    (handoff,) = recorded_handoffs(tmp_path)
    (reached,) = trace_impact(tmp_path, tmp_path, handoff.receiver_run_id).exposed
    assert reached.run_id == lead and reached.from_position == 1
    assert reached.exposures[0].kind is ExposureKind.AGENT_ANSWER
    (asked,) = trace_impact(tmp_path, tmp_path, lead).exposed
    assert asked.exposures[0].kind is ExposureKind.TASK_TEXT


def stored(tmp_path):
    """r1 writes a clean and then a bad file; r2 reads the bad one and writes; r3 reads the clean
    one; r4 reads what r2 wrote."""
    from nailong_agent_sdk.memory.context_projection import FileToolResultJournal

    journal, store = FileToolResultJournal(tmp_path), ArtifactStore(tmp_path)

    def wrote(run_id, call_id, path, text):
        record(journal, run_id, call_id, "write_draft", {"path": path, "content": text}, {})
        manifest = {"agent_run_id": run_id, "tool_call_id": call_id, "tool": "write_draft"}
        return store.write_text(path, text, manifest=manifest)

    def read(run_id, call_id, version):
        arguments = {"artifact_id": version.artifact_id}
        record(journal, run_id, call_id, "read_artifact", arguments, {"content": "x"})

    clean = wrote("r1", "w1", "a.txt", "clean")
    bad = wrote("r1", "w2", "b.txt", "BAD")
    wrote("r2", "early", "before.txt", "written before the read")
    read("r2", "g1", bad)
    copied = wrote("r2", "w3", "c.txt", "BAD again")
    read("r3", "g2", clean)
    read("r4", "g3", copied)


def test_only_what_came_after_the_bad_call_and_after_each_read_is_counted(tmp_path):
    stored(tmp_path)
    report = trace_impact(
        tmp_path,
        tmp_path,
        "r1",
        tool_call_id="w2",
        is_defective=lambda path, content: b"BAD" in content,
    )
    assert [(item.run_id, item.depth) for item in report.exposed] == [("r2", 1), ("r4", 2)]
    assert [(item.path, item.defective) for item in report.artifacts] == [
        ("b.txt", True),
        ("c.txt", True),
    ]
    whole = trace_impact(tmp_path, tmp_path, "r1")
    assert {item.run_id for item in whole.exposed} == {"r2", "r3", "r4"}
    assert whole.artifacts[0].defective is None


def test_a_limit_is_reported_and_unknown_names_are_refused(tmp_path, capsys):
    stored(tmp_path)
    cut = trace_impact(tmp_path, tmp_path, "r1", max_runs=1)
    assert cut.truncated and len(cut.exposed) == 1 and "limit was reached" in cut.summary
    with pytest.raises(ValueError, match='recorded no call "ghost"'):
        trace_impact(tmp_path, tmp_path, "r1", tool_call_id="ghost")
    with pytest.raises(ValueError, match='no handoff of a run "nobody"'):
        trace_impact(tmp_path, tmp_path, "nobody")
    assert main(["trace-impact", str(tmp_path), str(tmp_path), "r1", "--from-call", "w2"]) == 0
    assert len(json.loads(capsys.readouterr().out)["exposed"]) == 2
