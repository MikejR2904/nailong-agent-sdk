import asyncio
import threading
import time

from nailong_agent_sdk.foundations.detached import (
    AbandonedCall,
    abandoned_calls,
    run_detached_tracked,
)


def test_an_abandoned_call_is_listed_by_scope_until_it_ends_and_then_reported():
    release, ended = threading.Event(), threading.Event()
    call = AbandonedCall("build", "agent-a", True)

    async def give_up():
        try:
            await asyncio.wait_for(
                run_detached_tracked(call, ended.set, release.wait, 10), timeout=0.1
            )
        except TimeoutError:
            return
        raise AssertionError("the call ended too early")

    asyncio.run(give_up())
    try:
        assert abandoned_calls("agent-a") == [call] and abandoned_calls("agent-b") == []
        assert not ended.is_set()
    finally:
        release.set()
    assert ended.wait(5)
    end = time.monotonic() + 5
    while abandoned_calls("agent-a") and time.monotonic() < end:
        time.sleep(0.01)
    assert abandoned_calls("agent-a") == []


def test_a_call_that_ends_in_time_is_neither_listed_nor_reported_late():
    late = []

    async def quick():
        call = AbandonedCall("quick", "agent-a", False)
        return await run_detached_tracked(call, lambda: late.append(1), lambda: 7)

    assert asyncio.run(quick()) == 7 and late == [] and abandoned_calls("agent-a") == []
