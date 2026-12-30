import asyncio
import concurrent.futures
import threading
import types

from nailong_agent_sdk.mcp._shared import McpContext
from nailong_agent_sdk.mcp.authority import McpOperation


def test_runs_that_wait_for_a_person_do_not_use_up_the_threads_the_approval_needs():
    stub = types.SimpleNamespace(
        gate=types.SimpleNamespace(resolve=lambda _name: None),
        authority=types.SimpleNamespace(check=lambda *_args: None),
        state_lock=asyncio.Lock(),
    )
    approved = threading.Event()

    def long_run():
        return approved.wait(10)

    def approve():
        approved.set()
        return "decided"

    async def scenario():
        loop = asyncio.get_running_loop()
        loop.set_default_executor(concurrent.futures.ThreadPoolExecutor(2))
        waiting = McpContext._offloaded(stub, long_run, "run", False, McpOperation.HOST, True)
        decide = McpContext._offloaded(stub, approve, "decide", False, McpOperation.HOST)
        runs = [asyncio.ensure_future(waiting()) for _ in range(5)]
        await asyncio.sleep(0.1)
        return await asyncio.wait_for(decide(), 5), await asyncio.gather(*runs)

    assert asyncio.run(scenario()) == ("decided", [True] * 5)
