"""Turn the Who&When failures (arXiv 2505.00212) into the layout the other readers here expect.

    python -m benchmarks.trace_elephant.whowhen SOURCE DATA

SOURCE is the folder with the JSON files of the dataset, DATA a new folder. Each message of an agent
becomes a step whose input is every message before it. Messages of the terminal and of the person
are no step of their own: they are what the next agent was shown. A label that points at such a
message has no step to point at, and its run is written with step 0,
which ``labels`` reports as unusable.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

FOLDERS = {
    "Algorithm-Generated": ("captain-whowhen", "ag"),
    "Hand-Crafted": ("magentic-whowhen", "hc"),
}
_NOT_AGENTS = {"computer_terminal", "human", "user"}


def speaker(message: dict[str, Any]) -> str:
    return re.sub(r"\s*\(.*\)$", "", str(message.get("name") or message["role"]))


def convert(run: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    history = run["history"]
    marked = int(run["mistake_step"])
    steps: list[dict[str, Any]] = []
    step = 0
    for index, message in enumerate(history):
        if speaker(message).lower() in _NOT_AGENTS:
            continue
        shown = [{"role": "user", "content": earlier["content"]} for earlier in history[:index]]
        said = {"content": message["content"]}
        steps.append(
            {
                "agent_name": speaker(message),
                "input": {"messages": shown},
                "output": {"choices": [{"message": said}]},
            }
        )
        if index == marked:
            step = len(steps)
    about = {
        "task_instruction": run["question"],
        "mistake_agent": run["mistake_agent"],
        "mistake_step": step,
        "mistake_reason": run.get("mistake_reason"),
        "ground_truth": run.get("ground_truth") or run.get("groundtruth"),
    }
    return about, steps


def main() -> None:
    source, data = Path(sys.argv[1]), Path(sys.argv[2])
    for folder, (group, short) in FOLDERS.items():
        for path in sorted((source / folder).glob("*.json")):
            about, steps = convert(json.loads(path.read_text(encoding="utf-8")))
            target = data / group / f"whowhen_{short}_{path.stem}"
            target.mkdir(parents=True, exist_ok=True)
            for name, content in (("trace_metadata", about), ("step_records", steps)):
                (target / f"{name}.json").write_text(json.dumps(content), encoding="utf-8")


if __name__ == "__main__":
    main()
