import asyncio

import pytest

from nailong_agent_sdk.mcp.authority import (
    McpAuthority,
    McpAuthorityPolicy,
    McpOperation,
    McpPrincipal,
    authenticated_as,
)
from nailong_agent_sdk.mcp.server import create_mcp_server


def group(name, operation):
    def register(server, ctx):
        @ctx.tool(server, name, exclusive=False, operation=operation)
        def body() -> dict[str, object]:
            """Answer."""
            return {"ok": True, "result": str(ctx.run_root)}

    return register


def test_a_host_adds_its_own_tools_under_the_same_credentials(tmp_path):
    server = create_mcp_server(
        tmp_path / "run",
        authority=McpAuthorityPolicy(approver_configured=True, require_principal=True),
        extra_groups=[
            group("look", McpOperation.READ),
            group("decide", McpOperation.APPROVAL),
        ],
    )

    def call(name, authority):
        async def invoke():
            with authenticated_as(McpPrincipal.for_secret(authority, "s" * 32)):
                return await server.call_tool(name, {})

        return asyncio.run(invoke()).structured_content

    assert call("look", McpAuthority.HOST)["ok"]
    assert call("decide", McpAuthority.APPROVER)["ok"]
    refused = call("decide", McpAuthority.HOST)
    assert refused["errors"][0]["type"] == "OperationNotPermitted"


def test_an_added_tool_cannot_take_the_name_of_an_existing_one(tmp_path):
    with pytest.raises(ValueError, match='"run_agent_task" is registered already'):
        create_mcp_server(
            tmp_path / "run", extra_groups=[group("run_agent_task", McpOperation.READ)]
        )
