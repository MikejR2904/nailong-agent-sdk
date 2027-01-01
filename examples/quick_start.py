# Copyright (c) 2026 David Michael Indraputra

"""Run from package root: ``uv run python examples/quick_start.py``.

The example is deterministic: ``ScriptedModel`` stands in for a provider so it runs offline and
spends no tokens. For a real model, replace ``scripted`` with
``openai_chat(base_url=..., api_key=..., model=...)``.
"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.starter import Agent, ModelSetup, core_tools, tool


@tool(read_only=True)
def word_count(text: str) -> int:
    """Count the words in a piece of text."""
    return len(text.split())


def main() -> None:
    with TemporaryDirectory(prefix="agent-sdk-quick-start-") as temporary:
        root = Path(temporary)
        (root / "notes.txt").write_text("Keep the ready and valid signals in step.", "utf-8")
        scripted = ModelSetup(
            ScriptedModel(
                [
                    {
                        "type": "tool-call",
                        "call": {
                            "id": "read-1",
                            "name": "read_file",
                            "arguments": {"path": "notes.txt"},
                        },
                    },
                    {
                        "type": "tool-call",
                        "call": {
                            "id": "count-1",
                            "name": "word_count",
                            "arguments": {"text": "Keep the ready and valid signals in step."},
                        },
                    },
                    {"type": "final", "output": {"status": "complete", "answer": "8 words"}},
                ]
            ),
            provider="scripted",
            name="scripted-1",
        )
        with Agent(
            model=scripted,
            instructions="Answer from the files you are given.",
            tools=[core_tools(root), word_count],
            workspace=root / ".workspace",
        ) as agent:
            answer = agent.run_sync("How many words are in notes.txt?")
            print(answer)
            print(f"ok={answer.ok} steps={answer.steps} evidence={agent.services.run_root}")


if __name__ == "__main__":
    main()
