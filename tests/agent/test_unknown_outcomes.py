import asyncio

import pytest

from nailong_agent_sdk.agent.continuity import (
    COMPLETED_EVENT,
    INTENT_EVENT,
    UNKNOWN_OUTCOME,
    WriteAheadExecutor,
)
from tests.agent.test_run_continuity import emit, run, verified
from tests.support.agents import tool
from tests.support.tools import invocation


class Failing:
    def __init__(self, error=None):
        self.error = error

    async def execute(self, _tool, _context):
        if self.error is not None:
            raise self.error
        await asyncio.sleep(5)


@pytest.mark.parametrize(
    ("error", "raised", "named"),
    [
        (RuntimeError("broke"), RuntimeError, "RuntimeError"),
        (None, TimeoutError, "CancelledError"),
    ],
)
def test_a_call_that_gave_no_result_has_an_unknown_outcome(error, raised, named):
    written = []
    executor = WriteAheadExecutor(
        Failing(error), lambda event, status, payload: written.append((event, status, payload))
    )

    async def scenario():
        await asyncio.wait_for(executor.execute(tool("x"), invocation("x", {})), 0.1)

    with pytest.raises(raised):
        asyncio.run(scenario())
    assert [item[0] for item in written] == [INTENT_EVENT, COMPLETED_EVENT]
    assert written[1][1] == UNKNOWN_OUTCOME and written[1][2]["error_type"] == named


def test_an_unknown_outcome_is_reported_but_is_not_a_missing_record(tmp_path):
    profile, services = run(tmp_path, write_ahead_calls=True)
    named = {"tool_call_id": "c9", "tool": "write_draft"}
    emit(services, INTENT_EVENT, {**named, "arguments_sha256": "0" * 64})
    emit(services, COMPLETED_EVENT, {**named, "result_status": "unknown", "error_type": "OSError"})
    finding = verified(profile, services)["write-ahead-calls"]
    assert finding.ok and "1 stopped before giving a result" in finding.detail
