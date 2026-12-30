import asyncio
import json
import time

from nailong_agent_sdk.state.graph_models import NODE_CANCELLATION, GraphNodeStatus
from nailong_agent_sdk.state.harness_coordinator import HarnessCoordinator
from nailong_agent_sdk.state.planning import Plan
from tests.support.plans import AGENT, P, arun, ok, task

PAIR = Plan(plan_id="pair", tasks=[task("A", ["a"], [("a", P)]), task("B", ["b"], [("b", P)])])


def kept(root, run_id):
    return sorted((root / ".agent-runs" / f"{run_id}.kept").glob("*.json"))


def started(root):
    coordinator = HarnessCoordinator(root)
    return coordinator, coordinator.start_run(PAIR).run_id


async def until(condition):
    for _ in range(500):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the condition was never met")


def crash_while_b_runs(root):
    coordinator, run_id = started(root)

    async def executor(node, _context):
        if node.node_id == "node:A":
            return ok({"found": 7})
        await asyncio.Event().wait()

    async def crash():
        running = asyncio.ensure_future(coordinator.execute_run(run_id, {AGENT: executor}))
        await until(lambda: kept(root, run_id))
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)

    arun(crash())
    return run_id


def test_a_result_is_kept_as_soon_as_its_node_ends_and_survives_a_crash(tmp_path):
    run_id = crash_while_b_runs(tmp_path)
    fresh = HarnessCoordinator(tmp_path)
    recovered = fresh.recover_interrupted_run(run_id, replayable_node_ids={"node:B"})
    assert recovered.graph["statuses"] == {"node:A": "completed", "node:B": "runnable"}
    assert recovered.graph["results"]["node:A"]["output"] == {"found": 7}
    assert kept(tmp_path, run_id) == []
    ran = []

    async def executor(node, _context):
        ran.append(node.node_id)
        return ok()

    done = arun(fresh.execute_run(run_id, {AGENT: executor}))
    assert ran == ["node:B"] and set(done.graph["statuses"].values()) == {"completed"}


def test_a_kept_result_that_was_edited_is_not_believed(tmp_path):
    run_id = crash_while_b_runs(tmp_path)
    (path,) = kept(tmp_path, run_id)
    body = json.loads(path.read_text(encoding="utf-8"))
    body["result"]["output"] = {"found": 8}
    path.write_text(json.dumps(body), encoding="utf-8")
    recovered = HarnessCoordinator(tmp_path).recover_interrupted_run(run_id)
    assert recovered.graph["statuses"]["node:A"] == "failed"


def test_nothing_is_left_beside_the_record_of_a_finished_run(tmp_path):
    coordinator, run_id = started(tmp_path)

    async def executor(node, _context):
        await asyncio.sleep(0 if node.node_id == "node:A" else 0.05)
        return ok()

    arun(coordinator.execute_run(run_id, {AGENT: executor}))
    assert not (tmp_path / ".agent-runs" / f"{run_id}.kept").exists()


def cancelled_while_running(root, cancel):
    coordinator, run_id = started(root)
    seen = {"started": 0, "stopped": 0, "told": 0}

    async def executor(node, _context):
        if node.node_id == "node:A":
            return ok({"found": 7})
        token = NODE_CANCELLATION.get()
        seen["started"] += 1
        try:
            while not token.is_cancelled():
                await asyncio.sleep(0.01)
            seen["told"] += 1
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            seen["stopped"] += 1
            raise

    async def scenario():
        running = asyncio.ensure_future(coordinator.execute_run(run_id, {AGENT: executor}))
        await until(lambda: seen["started"] and kept(root, run_id))
        before = time.monotonic()
        cancel(coordinator, run_id)
        return await running, time.monotonic() - before

    record, seconds = arun(scenario())
    return record, seconds, seen


def test_a_cancel_tells_running_nodes_and_then_stops_them(tmp_path):
    record, seconds, seen = cancelled_while_running(
        tmp_path, lambda coordinator, run_id: coordinator.cancel_run(run_id)
    )
    assert record.cancelled and seconds < 10
    assert seen == {"started": 1, "stopped": 1, "told": 1}
    assert record.graph["statuses"]["node:B"] == GraphNodeStatus.CANCELLED.value


def test_a_cancel_from_another_process_stops_running_nodes_too(tmp_path):
    record, seconds, seen = cancelled_while_running(
        tmp_path, lambda _coordinator, run_id: HarnessCoordinator(tmp_path).cancel_run(run_id)
    )
    assert record.cancelled and seconds < 10 and seen["stopped"] == 1
    assert HarnessCoordinator(tmp_path).get_run_state(run_id=record.run_id).cancelled


def test_a_node_that_finished_before_the_cancel_keeps_its_result(tmp_path):
    record, _seconds, _seen = cancelled_while_running(
        tmp_path, lambda coordinator, run_id: coordinator.cancel_run(run_id)
    )
    assert record.graph["statuses"]["node:A"] == "completed"
    assert record.graph["results"]["node:A"]["output"] == {"found": 7}
