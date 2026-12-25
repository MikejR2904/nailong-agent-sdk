import json

import pytest
from pydantic import TypeAdapter

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent.evidence_profile import verify_local_run  # noqa: E402
from nailong_agent_sdk.agent.model import ScriptedModel  # noqa: E402
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices  # noqa: E402
from nailong_agent_sdk.foundations.contracts import AgentTurn  # noqa: E402
from nailong_agent_sdk.tools.artifact_locations import (  # noqa: E402
    STORES_DECLARED_EVENT,
    ArtifactStoreLocation,
    written_store_locations,
)
from nailong_agent_sdk.tools.artifacts import ArtifactStore, WrittenStore  # noqa: E402
from tests.support.agents import (  # noqa: E402
    FnExecutor,
    arun,
    call,
    definition,
    final,
    ok,
    task,
    tool,
)

TURN = TypeAdapter(AgentTurn)
WRITE = tool("write_thing")


@pytest.fixture
def services(tmp_path):
    opened = AgentRuntimeServices.open(tmp_path / "run")
    yield opened
    opened.audit_logs.close()
    opened.telemetry.close()


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "project"
    path.mkdir()
    return path


def write(services, project, run_id, files):
    def handler(_tool, _context):
        store = ArtifactStore(services.run_root, files_root=project)
        for name, text in files.items():
            store.write_text(name, text)
        return ok({"wrote": True})

    turns = [
        {"type": "tool-call", "call": call("c1", "write_thing")},
        final({"status": "complete"}),
    ]
    agent = services.create_agent(
        definition(tools=[WRITE]),
        ScriptedModel([TURN.validate_python(turn) for turn in turns]),
        tool_executor=FnExecutor(handler),
        require_tool_authorization=False,
    )
    assert arun(agent.run(task(run_id))).status.value == "completed"
    arun(services.checkpoint_after_run(run_id))


def deliverables(services, run_id):
    report = verify_local_run(services, run_id)
    return next(item for item in report.findings if item.check == "deliverables")


def test_a_run_is_not_blamed_for_a_file_only_another_run_wrote(services, project):
    write(services, project, "r1", {"one.txt": "first"})
    write(services, project, "r2", {"two.txt": "second"})
    (project / "two.txt").write_text("edited", encoding="utf-8")
    assert deliverables(services, "r1").ok
    blamed = deliverables(services, "r2")
    assert not blamed.ok and '"two.txt"' in blamed.detail and "1 of 1 file(s)" in blamed.detail
    assert "an edit you made by hand reads the same" in blamed.detail


def test_a_file_a_later_run_rewrote_answers_for_the_later_run(services, project):
    write(services, project, "r1", {"one.txt": "first", "kept.txt": "kept"})
    write(services, project, "r2", {"one.txt": "second"})
    earlier = deliverables(services, "r1")
    assert earlier.ok and "1 file(s) on disk match" in earlier.detail
    assert "1 file(s) this run wrote have a later recorded write" in earlier.detail
    (project / "one.txt").write_text("edited", encoding="utf-8")
    assert deliverables(services, "r1").ok and not deliverables(services, "r2").ok


def test_a_run_whose_every_file_was_rewritten_later_claims_no_match(services, project):
    write(services, project, "r1", {"one.txt": "first"})
    write(services, project, "r2", {"one.txt": "second"})
    finding = deliverables(services, "r1")
    assert finding.ok and finding.standing == "not-applicable"


def test_a_declaration_names_the_runs_own_writes_as_ranges(services, project):
    write(services, project, "r1", {"a": "1", "b": "2"})
    write(services, project, "r2", {"c": "3"})
    declared = [
        event.payload["stores"][0]["own_writes"]
        for run_id in ("r1", "r2")
        for event in services.telemetry.iter_events(run_id, event_types={STORES_DECLARED_EVENT})
    ]
    assert declared == [[[1, 2]], [[3, 3]]]


def test_ranges_split_where_another_run_wrote_and_never_pass_the_declared_count(tmp_path):
    store = ArtifactStore(tmp_path)
    for name in "abcde":
        store.write_text(name, name)
    location = written_store_locations(
        tmp_path, {tmp_path.resolve(): WrittenStore(tmp_path, [5, 1, 2])}
    )[0]
    assert location.own_writes == [(1, 2), (5, 5)] and location.own_sequences() == {1, 2, 5}
    wide = location.model_copy(update={"own_writes": [(4, 10**9)]})
    assert wide.own_sequences() == {4, 5}


def test_a_declaration_without_own_writes_still_checks_the_whole_store():
    old = json.dumps({"store": ".", "files_root": "p", "writes": 2, "head": "h"})
    assert ArtifactStoreLocation.model_validate_json(old).own_sequences() is None


def test_a_deleted_file_that_came_back_is_reported_for_the_run_that_deleted_it(tmp_path):
    store = ArtifactStore(tmp_path)
    store.write_text("gone.txt", "text")
    store.record_deletion("gone.txt")
    checked = store.verify_writes([2])
    assert checked.compared == 1
    assert [item.problem for item in checked.differences] == ["present-after-deletion"]
    assert store.verify_writes([1]).superseded == ["gone.txt"]
