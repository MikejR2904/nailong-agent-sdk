import asyncio
import json
import sqlite3

import pytest

from nailong_agent_sdk.agent.evidence_profile import verify_local_run
from nailong_agent_sdk.agent.retention import TERMINAL_EVENT_TYPE
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.observability.item_status import (
    STATUS_EVENT,
    StatusBoard,
    status_entry,
)
from nailong_agent_sdk.starter import StatusRecord, TaskOutcome, TaskVerdict, TeamControl
from tests.starter.test_team_run import Workers, not_bad, plan


@pytest.fixture
def services(tmp_path):
    return AgentRuntimeServices.open(tmp_path / "runs")


def recorded(services, proposal, workers, **options):
    with StatusRecord(services) as record:
        result = asyncio.run(proposal.run_team(workers, record=record, **options))
    return result, record.run_id


def entries(services, run_id):
    events = services.telemetry.iter_events(run_id, event_types={STATUS_EVENT})
    return [status_entry(event) for event in events]


def failed_checks(services, run_id):
    report = verify_local_run(services, run_id)
    return {item.check: item.detail for item in report.findings if not item.ok}


def withdrawn_late(services):
    def check(review):
        if review.task.id == "b" and "BAD" in review.inputs["a"]:
            return TaskVerdict("rejected", "a used the wrong clock", ("a",))
        return True

    workers = Workers({"a": ["BAD", "good"]})
    return recorded(services, plan(a=[], b=["a"], c=[]), workers, check=check)


def test_every_verdict_and_withdrawal_is_an_event_that_says_who_and_on_what(services):
    result, run_id = withdrawn_late(services)
    assert result.ok
    found = [
        (item.item, item.run_id, item.state.value, item.action.value)
        for item in entries(services, run_id)
    ]
    assert found.index(("a", "a-1", "accepted", "checked")) < found.index(
        ("a", "a-1", "withdrawn", "withdrawn")
    )
    assert ("b", "b-1", "withdrawn", "rejected") in found
    assert ("b", "b-1", "unknown", "reached") in found
    assert found[-1] == ("b", "b-2", "accepted", "checked")
    last = entries(services, run_id)[-1]
    assert last.decided_by == "check:check" and last.rests_on == {"a": "a-2"}
    assert {"request", "instructions", "answer", "input:a"} <= last.seen.keys()
    board = StatusBoard(services.telemetry)
    assert "a used the wrong clock" in board.withdrawn("a-1")
    assert board.withdrawn("b-1").startswith("unverified: ")
    assert board.withdrawn("a-2") is None and board.withdrawn("c-1") is None
    assert not failed_checks(services, run_id)


def test_a_release_by_the_host_is_recorded_and_no_check_is_never_accepted(services):
    control = TeamControl()

    async def accept():
        control.accept("a")
        await asyncio.sleep(0.01)

    def check(review):
        return None if review.task.id == "a" else True

    workers = Workers({}, waits={"b": [accept]})
    _, run_id = recorded(services, plan(a=[], b=["a"]), workers, check=check, control=control)
    released = next(e for e in entries(services, run_id) if e.action.value == "released")
    assert (released.item, released.run_id, released.decided_by) == ("a", "a-1", "host")
    assert not failed_checks(services, run_id)
    _, run_id = recorded(services, plan(a=[]), Workers({}))
    assert [(e.state.value, e.action.value) for e in entries(services, run_id)] == [
        ("unknown", "unchecked")
    ]


def database(services):
    return sqlite3.connect(services.run_root / ".agent-telemetry" / "telemetry.sqlite3")


@pytest.mark.parametrize("tamper", ["changed", "missing", "cut"])
def test_a_changed_or_missing_verdict_fails_verification(services, tamper):
    _, run_id = recorded(services, plan(a=[]), Workers({}), check=lambda review: None)
    assert not failed_checks(services, run_id)
    connection = database(services)
    columns = [row[1] for row in connection.execute("PRAGMA table_info(events)")]
    rows = connection.execute("SELECT rowid, * FROM events WHERE run_id = ?", (run_id,)).fetchall()
    target = next(row for row in rows if any(STATUS_EVENT in str(cell) for cell in row))
    if tamper == "changed":
        forged = target[1 + columns.index("event_json")].replace('"unknown"', '"accepted"')
        connection.execute("UPDATE events SET event_json = ? WHERE rowid = ?", (forged, target[0]))
    elif tamper == "missing":
        connection.execute("DELETE FROM events WHERE rowid = ?", (target[0],))
    else:
        connection.execute(
            "DELETE FROM events WHERE run_id = ? AND rowid >= ?", (run_id, target[0])
        )
    connection.commit()
    connection.close()
    reopened = AgentRuntimeServices.open(services.run_root)
    assert failed_checks(reopened, run_id)


def test_a_verdict_left_out_before_the_record_was_closed_is_named(services):
    record = StatusRecord(services)
    asyncio.run(plan(a=[]).run_team(Workers({}), record=record, check=not_bad))
    record._final["b"] = {"event_id": "gone", "state": "accepted"}
    record._entries += 1
    record.close()
    found = failed_checks(services, record.run_id)
    assert 'the verdict on "b" is missing' in found["item-status"]


def test_a_record_that_was_never_closed_has_no_end(services):
    record = StatusRecord(services)
    asyncio.run(plan(a=[]).run_team(Workers({}), record=record))
    ended = services.telemetry.run_ids_for_event(TERMINAL_EVENT_TYPE)
    assert record.run_id not in ended
    record.close()
    record.close()
    assert services.telemetry.run_ids_for_event(TERMINAL_EVENT_TYPE) == [record.run_id]


def test_a_kept_result_has_the_verdict_of_the_record_and_not_of_the_callers_notes(services):
    recorded(services, plan(a=[]), Workers({}), check=lambda review: None)
    recorded(services, plan(b=[]), Workers({}), check=lambda review: True)

    def resume(text="a ok", run="a-1", verdict="accepted"):
        kept = {"a": TaskOutcome("completed", text, None, run, True, verdict)}
        workers = Workers({})
        result, run_id = recorded(services, plan(a=[]), workers, completed=kept, check=not_bad)
        assert not failed_checks(services, run_id)
        return result.outcomes["a"], workers

    forged, _ = resume()
    assert forged.verdict == "unknown" and not forged.checked
    unheard, _ = resume(run="never-recorded")
    assert "holds no verdict" in unheard.reason
    genuine, _ = resume(text="b ok", run="b-1")
    assert genuine.verdict == "accepted"
    swapped, _ = resume(text="something else", run="b-1")
    assert swapped.verdict == "unknown" and "not the one that was judged" in swapped.reason


def test_a_kept_result_withdrawn_since_is_done_again(services):
    withdrawn_late(services)
    workers = Workers({})
    kept = {"a": TaskOutcome("completed", "BAD", None, "a-1", True, "accepted")}
    result, _ = recorded(services, plan(a=[]), workers, completed=kept, check=not_bad)
    assert result.outcomes["a"].text == "a ok"
    assert "a used the wrong clock" in workers.prompts["a"][0]


def test_the_record_holds_digests_and_not_the_texts(services):
    _, run_id = recorded(services, plan(a=[]), Workers({"a": ["a secret answer"]}), check=not_bad)
    events = [event.model_dump(mode="json") for event in services.telemetry.iter_events(run_id)]
    assert "a secret answer" not in json.dumps(events)
