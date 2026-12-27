# Copyright (c) 2026 David Michael Indraputra

"""Run the same planted errors through each SDK and print how often the true cause is found."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import tempfile
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("OPENAI_AGENTS_DISABLE_TRACING", "1")

from cross_sdk.outcome import judge  # noqa: E402
from cross_sdk.scenarios import KINDS, scenario  # noqa: E402

DRIVERS = ("own", "langgraph", "openai_agents", "claude_agent")
CUT = {
    "langgraph": "wrong tool result",
    "openai_agents": "wrong tool result",
    "claude_agent": "wrong value in a file",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", action="append", choices=DRIVERS)
    parser.add_argument("--kind", action="append", choices=list(KINDS))
    parser.add_argument("--seeds", type=int, default=25)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--cut", action="store_true", help="Run with one link left unconnected.")
    asked = parser.parse_args()
    rows = []
    for sdk in asked.sdk or DRIVERS:
        driver = importlib.import_module(f"cross_sdk.drivers.{sdk}")
        if asked.cut and sdk not in CUT:
            continue
        options = {"connected": False} if asked.cut else {}
        for kind in [CUT[sdk]] if asked.cut else asked.kind or KINDS:
            tally: Counter[str] = Counter()
            named: dict[str, int] = defaultdict(int)
            began = time.perf_counter()
            for seed in range(asked.seeds):
                planted = scenario(kind, seed)
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
                    os.environ["NAILONG_ANCHOR_HOME"] = str(Path(directory) / "anchor")
                    try:
                        found = judge(planted, driver.run(planted, Path(directory), **options))
                    except Exception:
                        tally["crashed"] += 1
                        if tally["crashed"] == 1:
                            traceback.print_exc()
                        continue
                tally["exact"] += found.exact
                tally["agent"] += found.agent_right
                tally["listed"] += found.listed
                tally["decided"] += found.decided
                if not found.exact:
                    named[found.named] += 1
            row = {
                "sdk": sdk,
                "kind": kind,
                "connected": not asked.cut,
                "runs": asked.seeds,
                **{key: tally[key] for key in ("exact", "agent", "listed", "decided", "crashed")},
                "named_instead": dict(sorted(named.items(), key=lambda item: -item[1])[:3]),
                "seconds": round(time.perf_counter() - began, 1),
            }
            rows.append(row)
            print(json.dumps(row), flush=True)
    if asked.out is not None:
        asked.out.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
