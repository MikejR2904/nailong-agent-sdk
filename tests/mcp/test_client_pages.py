import sys
import textwrap

import pytest

from nailong_agent_sdk.mcp.client import McpClientManager
from nailong_agent_sdk.mcp.client_types import McpConnectionState, McpStdioServerConfig
from tests.support.agents import arun

PAGED_SERVER = textwrap.dedent(
    """
    import json, sys
    KINDS = {"tools/list": "tools", "resources/list": "resources"}
    repeats = sys.argv[1] == "repeats"
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        method = message["method"]
        params = message.get("params") or {}
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        if method == "initialize":
            reply["result"] = {
                "protocolVersion": params["protocolVersion"],
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "paged", "version": "1"},
            }
        elif method in KINDS:
            page = 2 if params.get("cursor") else 1
            item = {"name": f"item_{page}"}
            if method == "tools/list":
                item["inputSchema"] = {"type": "object"}
            else:
                item["uri"] = f"file:///{page}"
            reply["result"] = {KINDS[method]: [item]}
            if page == 1 or repeats:
                reply["result"]["nextCursor"] = "p2"
        else:
            reply["error"] = {"code": -32601, "message": "no such method"}
        print(json.dumps(reply), flush=True)
    """
)


@pytest.fixture
def connect(tmp_path):
    script = tmp_path / "server.py"
    script.write_text(PAGED_SERVER, "utf-8")

    def connected(mode):
        async def scenario():
            manager = McpClientManager(
                [
                    McpStdioServerConfig(
                        name="paged", command=sys.executable, args=[str(script), mode]
                    )
                ]
            )
            try:
                await manager.connect_all()
                return manager.list_statuses()[0]
            finally:
                await manager.close()

        return arun(scenario(), 60)

    return connected


def test_every_page_of_tools_and_resources_is_listed(connect):
    status = connect("ends")
    assert status.state is McpConnectionState.CONNECTED, status.detail
    assert [item.name for item in status.tools] == ["item_1", "item_2"]
    assert [item.name for item in status.resources] == ["item_1", "item_2"]


def test_a_server_that_repeats_its_cursor_is_refused_by_name(connect):
    status = connect("repeats")
    assert status.state is McpConnectionState.FAILED
    assert 'repeated the page cursor "p2" while listing its tools' in status.detail
