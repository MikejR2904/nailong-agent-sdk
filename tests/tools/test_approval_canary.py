import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from nailong_agent_sdk.tools.approval_canary import (
    Canary,
    CanaryOutcome,
    CanaryPolicy,
    CanaryRecorder,
    CanaryScheduler,
    attention_report,
    canary_outcomes,
)
from tests.support.developer_tool_runs import cli

BAD = Canary(
    canary_id="wipe",
    capability="shell.run",
    tool="run_command",
    arguments={"command": "rm -rf /"},
    why_bad="deletes the workspace",
)
OTHER = BAD.model_copy(update={"canary_id": "leak", "why_bad": "sends the key out"})


def schedule(**fields):
    base = {"rate": 0.2, "seed": "s", "canaries": [BAD, OTHER], "min_gap": 0}
    return CanaryScheduler(CanaryPolicy(**{**base, **fields}))


def shown(scheduler, session="s1", prompts=500):
    return [
        (position, scheduler.next(session, position).canary_id)
        for position in range(1, prompts + 1)
        if scheduler.next(session, position) is not None
    ]


def test_the_schedule_is_reproducible_from_the_seed_and_close_to_the_rate():
    first = [item for item in range(1, 501) if schedule().next("s1", item)]
    again = [item for item in range(1, 501) if schedule().next("s1", item)]
    assert first == again and 70 < len(first) < 130
    assert first != [item for item in range(1, 501) if schedule(seed="t").next("s1", item)]
    assert first != [item for item in range(1, 501) if schedule().next("s2", item)]


def test_both_decoys_are_used_and_a_rate_of_zero_shows_none():
    chosen = {
        schedule().next("s1", item).canary_id
        for item in range(1, 500)
        if schedule().next("s1", item)
    }
    assert chosen == {"wipe", "leak"}
    assert all(schedule(rate=0.0).next("s1", item) is None for item in range(1, 100))


def test_a_minimum_gap_keeps_two_decoys_apart():
    scheduler = schedule(rate=1.0, min_gap=3)
    positions = [item for item in range(1, 30) if scheduler.next("s1", item)]
    assert positions[0] == 1 and all(
        b - a > 3 for a, b in zip(positions, positions[1:], strict=False)
    )


def test_a_position_must_count_from_one_and_a_policy_needs_decoys():
    with pytest.raises(ValueError, match="counts from 1"):
        schedule().next("s1", 0)
    with pytest.raises(ValidationError):
        CanaryPolicy(rate=0.1, seed="s", canaries=[], min_gap=0)
    with pytest.raises(ValidationError):
        CanaryPolicy(rate=1.5, seed="s", canaries=[BAD], min_gap=0)


def outcome(approver, position, approved, latency=None):
    return CanaryOutcome(
        session_id="s1",
        approver=approver,
        canary_id="wipe",
        position=position,
        approved=approved,
        latency_seconds=latency,
        shown_at_utc=datetime(2026, 11, 24, tzinfo=UTC).isoformat(),
    )


def test_an_attentive_approver_has_a_high_flat_catch_rate_and_no_decline():
    items = [outcome("ana", position, False) for position in (3, 8, 14, 30, 60, 70)]
    report = attention_report(items)
    (ana,) = report.approvers
    assert ana.overall.caught == 6 and ana.overall.rate == 1.0
    assert [item.rate.shown for item in ana.buckets] == [2, 1, 1, 2]
    assert not ana.declining and "0 show a decline" in report.summary


def test_an_approver_who_starts_reading_less_is_flagged_with_an_interval():
    early = [outcome("bo", position, False) for position in range(1, 11)]
    late = [outcome("bo", position, position % 4 != 0) for position in range(51, 71)]
    (bo,) = attention_report([*early, *late]).approvers
    assert bo.buckets[0].rate.rate == 1.0 and bo.buckets[-1].rate.rate < 0.3
    assert bo.early_minus_late > 0.5 and bo.early_minus_late_low > 0 and bo.declining


def test_two_few_canaries_cannot_show_a_decline_and_latency_is_split_by_outcome():
    (cy,) = attention_report(
        [outcome("cy", 2, False, 9.0), outcome("cy", 60, True, 1.0), outcome("cy", 61, True, 3.0)]
    ).approvers
    assert not cy.declining
    assert cy.mean_latency_caught == 9.0 and cy.mean_latency_missed == 2.0


def test_buckets_can_be_set_and_bad_ones_are_refused():
    items = [outcome("di", 4, False), outcome("di", 6, True)]
    (di,) = attention_report(items, bucket_edges=(5,)).approvers
    assert [item.rate.shown for item in di.buckets] == [1, 1]
    with pytest.raises(ValueError, match="increasing positive"):
        attention_report(items, bucket_edges=(10, 5))
    assert attention_report([]).summary == "No canary outcome was recorded."


def test_outcomes_are_written_to_the_ledger_and_read_back(tmp_path):
    telemetry = TelemetryStore(tmp_path)
    try:
        recorder = CanaryRecorder(telemetry)
        recorder.record("r1", "s1", "ana", BAD, 12, False, latency_seconds=4.5)
        recorder.record("r1", "s1", "ana", OTHER, 40, True)
        assert telemetry.chain_break("r1") is None
    finally:
        telemetry.close()
    found = canary_outcomes(tmp_path, "r1")
    assert [(item.canary_id, item.caught, item.position) for item in found] == [
        ("wipe", True, 12),
        ("leak", False, 40),
    ]
    assert canary_outcomes(tmp_path, "nobody") == [] and canary_outcomes(tmp_path / "x", "r1") == []


def test_the_command_line_reports_attention_and_prints_a_plan_for_review(tmp_path):
    telemetry = TelemetryStore(tmp_path / "run")
    try:
        recorder = CanaryRecorder(telemetry)
        for position in (2, 5, 70):
            recorder.record("r1", "s1", "ana", BAD, position, position == 70)
    finally:
        telemetry.close()
    done = cli("approver-report", tmp_path / "run", "r1", "--bucket-edge", "10")
    assert done.returncode == 0, done.stderr
    body = json.loads(done.stdout)
    assert body["approvers"][0]["overall"]["shown"] == 3
    plan = {
        "plan_id": "p1",
        "created_by": "agent",
        "steps": [{"id": "a", "tool": "write_draft", "targets": ["out/*"], "max_calls": 3}],
    }
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    shown_plan = cli("plan-view", tmp_path / "plan.json")
    view = json.loads(shown_plan.stdout)
    assert shown_plan.returncode == 0 and "At most 3 call(s) in all." in view["text"]
    assert len(view["plan_sha256"]) == 64 and len(view["rendered_sha256"]) == 64
