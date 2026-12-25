import time

import pytest
from pydantic import TypeAdapter

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent.evidence_profile import verify_local_run  # noqa: E402
from nailong_agent_sdk.agent.model import ScriptedModel  # noqa: E402
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices  # noqa: E402
from nailong_agent_sdk.foundations.contracts import AgentTurn  # noqa: E402
from nailong_agent_sdk.foundations.errors import AgentSdkError  # noqa: E402
from nailong_agent_sdk.observability.sinks import anchored_run_ids  # noqa: E402
from tests.support.agents import arun, definition, final, task  # noqa: E402
from tests.support.retention_runs import POLICY, later  # noqa: E402

TURN = TypeAdapter(AgentTurn)


def run(services, run_id):
    agent = services.create_agent(
        definition(), ScriptedModel([TURN.validate_python(final({"status": "complete"}))])
    )
    assert arun(agent.run(task(run_id))).status.value == "completed"
    arun(services.checkpoint_after_run(run_id))


def two_runs(tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "run")
    run(services, "old")
    time.sleep(0.02)
    run(services, "new")
    return services


def test_a_checked_run_carries_the_assurance_it_was_checked_under(tmp_path):
    services = two_runs(tmp_path)
    report = verify_local_run(services, "new")
    assert report.ok, [item.detail for item in report.findings if not item.ok]
    assert report.assurance is not None and report.assurance.level == "local"
    assert anchored_run_ids(services.checkpointer.sink) == ["new", "old"]


def test_a_run_retention_removed_is_not_reported_as_truncated(tmp_path):
    services = two_runs(tmp_path)
    chosen = POLICY.model_copy(update={"keep_most_recent": 1})
    removed = services.retention().prune(chosen, dry_run=False, now=later())
    assert [item.run_id for item in removed.runs] == ["old"]
    assert services.telemetry.run_snapshot_sequence("old") == 0
    report = verify_local_run(services, "old")
    assert report.ok, [item.detail for item in report.findings if not item.ok]
    by_check = {item.check: item for item in report.findings}
    for store in ("telemetry", "audit"):
        assert by_check[f"tree-heads:{store}"].standing == "not-applicable"
    assert "pruned" in by_check["run-heads"].detail


def test_a_run_with_no_record_and_no_checkpoint_is_refused_by_name(tmp_path):
    services = two_runs(tmp_path)
    with pytest.raises(AgentSdkError) as raised:
        verify_local_run(services, "ghost")
    assert raised.value.code == "RUN_NOT_FOUND" and '"ghost"' in str(raised.value)
