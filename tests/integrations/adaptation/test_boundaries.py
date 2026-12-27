import ast
import subprocess
import sys
from pathlib import Path

import nailong_agent_sdk
from nailong_agent_sdk.integrations import adaptation

SOURCE = Path(nailong_agent_sdk.__file__).parent
HOME = Path(adaptation.__file__).parent


def test_nothing_else_in_the_sdk_uses_the_adapters():
    users = [
        path.relative_to(SOURCE).as_posix()
        for path in SOURCE.rglob("*.py")
        if HOME not in path.parents
        and any(
            "adaptation" in name.split(".")
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            for name in (
                [item.name for item in node.names]
                if isinstance(node, ast.Import)
                else [node.module or "", *(item.name for item in node.names)]
                if isinstance(node, ast.ImportFrom)
                else []
            )
        )
    ]
    assert users == []


def test_neither_the_sdk_nor_the_adapters_load_another_sdk_when_imported():
    code = (
        "import sys, nailong_agent_sdk\n"
        "assert not [m for m in sys.modules if 'adaptation' in m]\n"
        "from nailong_agent_sdk.integrations import adaptation\n"
        "from nailong_agent_sdk.integrations.adaptation import (agent_hooks, claude_agent,"
        " gateway_check, kit, langgraph, openai_agents, otel_traces, results, rules)\n"
        "others = {'langgraph', 'langchain_core', 'agents', 'claude_agent_sdk', 'agent_hooks'}\n"
        "assert not others & set(sys.modules), others & set(sys.modules)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
