"""A model weighs the ranker's first eight turns of each run, and both opinions are added up.

    python -m benchmarks.trace_elephant.picker DATA RECORDS SCORES LEDGER LIMIT

SCORES is the file ``both_sets.py`` writes. LEDGER keeps every paid answer; LIMIT is the most, in
dollars, that may ever be spent through it. The key is read from OPENROUTER_API_KEY. The model is
given the right answer to the task where the dataset has one, as the published methods are.
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from benchmarks.trace_elephant.ask import Asker
from benchmarks.trace_elephant.records import Label, Turn, labels, turns
from benchmarks.trace_elephant.signs import Seen, look
from nailong_agent_sdk.foundations.proportions import wilson_interval

MODEL = "minimax/minimax-m3.1-flash"
CANDIDATES, WEIGHT, FLOOR = 8, 1.0, 0.01
GUIDE = """How experts mark these runs:
- They mark the earliest turn where the run took the wrong path and did not recover, not the turn \
where the damage became visible, and not the final report, unless the mistake was first made there.
- A turn that hits an obstacle which later turns get past is not marked.
- Research teams: often the turn that takes an unchecked search summary or a guess as fact, reads \
a wrong value, uses a tool or script that cannot do the job, or hands the work back to a person. \
The very first plan is marked only if the plan itself is wrong.
- Web browsing with an orchestrator: often the turn that gives up on the right source, picks the \
wrong page, or keeps going after a click, a PDF or a CAPTCHA had no effect.
- Code repair: usually the first edit to the project's source that makes the wrong or incomplete \
fix, not the reading before it and not the test scripts.
"""
ASK = """A team of AI agents failed this task. Find the turn where the failure began.

TASK
{task}
{truth}
ALL TURNS, SHORTENED
{outline}

CANDIDATE TURNS IN FULL
{candidates}

{guide}
For each candidate turn ({names}) give the chance, in percent, that experts marked it as the turn \
where the failure began. The chances add up to 100. First say in at most three sentences what went \
wrong. Then end with one line of JSON that maps every candidate to its chance, such as \
{{"{first}": 10, "{last}": 60}}."""


def candidates(scores: Sequence[float]) -> list[int]:
    order = sorted(range(1, len(scores) + 1), key=lambda turn: -scores[turn - 1])
    return sorted(order[:CANDIDATES])


def question(run: list[Turn], named: Sequence[int], task: str, truth: str | None = None) -> str:
    seen = look(run)
    outline = "\n".join(
        f"{number}. {turn.agent}: {shorten(action(turn), 170)}"
        for number, turn in enumerate(seen, 1)
    )
    full = "\n\n".join(
        f"--- turn {number}, {seen[number - 1].agent}\n{shorten(action(seen[number - 1]), 2_200)}\n"
        f"RESULT: {shorten(' '.join(seen[number - 1].result), 1_300)}"
        for number in named
    )
    return ASK.format(
        task=shorten(task[:3_000], 3_000),
        truth=f"\nCORRECT ANSWER\n{truth[:500]}\n" if truth else "",
        outline=outline,
        candidates=full,
        guide=GUIDE,
        names=", ".join(map(str, named)),
        first=named[0],
        last=named[-1],
    )


def read(answer: str, named: Sequence[int]) -> dict[int, float] | None:
    """The chance the model gave each candidate, or nothing when its answer has no such line."""

    lines = re.findall(r"\{[^{}]*\}", answer)
    try:
        given = json.loads(lines[-1])
        return {turn: float(given.get(str(turn), 0)) for turn in named}
    except (IndexError, ValueError, TypeError):
        return None


def together(scores: Sequence[float], given: dict[int, float] | None) -> list[float]:
    """The ranker's scores plus the model's. Without an answer the ranker's order stands."""

    if not given:
        return list(scores)
    whole = sum(given.values()) or 1.0
    return [
        score + WEIGHT * math.log(FLOOR + given.get(turn, 0.0) / whole)
        for turn, score in enumerate(scores, 1)
    ]


def verdict(scores: Sequence[float], agents: Sequence[str]) -> tuple[int, str]:
    """The most likely turn, and the agent whose turns are the most likely when added up."""

    top = max(scores)
    shares: dict[str, float] = defaultdict(float)
    for score, agent in zip(scores, agents, strict=True):
        shares[agent] += math.exp(score - top)
    return scores.index(top) + 1, max(shares, key=lambda agent: shares[agent])


def ask_all(questions: list[str], ledger: Path, limit: float, named: list[list[int]]) -> list[Any]:
    """Ask once with some thinking, and once more with little when no usable answer came."""

    given: list[dict[int, float] | None] = [None] * len(questions)
    for effort, tokens in (("medium", 6_000), ("low", 4_000)):
        left = [at for at, found in enumerate(given) if found is None]
        asker = Asker(MODEL, ledger, limit, effort, tokens)
        answers = asker.ask_all([questions[at] for at in left])
        for at, answer in zip(left, answers, strict=True):
            given[at] = read(answer, named[at])
    return given


def prepare(job: tuple[Path, Label, Path, list[float]]) -> tuple[str, list[int], list[str]]:
    source, label, records, scores = job
    about = json.loads((source / "trace_metadata.json").read_text(encoding="utf-8"))
    run = turns(records / label.name, label.name)
    named = candidates(scores)
    asked = question(run, named, str(about["task_instruction"]), label.truth)
    return asked, named, [turn.agent for turn in run]


def report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    step = sum(row["step"] for row in rows)
    low, high = wilson_interval(step, len(rows))
    return {
        "runs": len(rows),
        "step": step,
        "step share": round(step / len(rows), 3),
        "step 95%": [round(low, 3), round(high, 3)],
        "agent": sum(row["agent"] for row in rows),
        "agent of the step": sum(row["agent of the step"] for row in rows),
        "marked turn among the candidates": sum(row["held"] for row in rows),
        "no usable answer": sum(row["silent"] for row in rows),
    }


def main() -> None:
    data, records, ledger = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[4])
    scores = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    found = labels(data)[0]
    with ProcessPoolExecutor(3) as pool:
        jobs = [(source, label, records, scores[label.name]) for source, label in found]
        made = list(pool.map(prepare, jobs))
    given = ask_all([row[0] for row in made], ledger, float(sys.argv[5]), [row[1] for row in made])
    rows, final = [], {}
    for (_, label), (_, named, agents), chances in zip(found, made, given, strict=True):
        final[label.name] = together(scores[label.name], chances)
        turn, agent = verdict(final[label.name], agents)
        rows.append(
            {
                "group": label.group,
                "half": "held out" if label.held_out else "development",
                "step": turn == label.step,
                "agent": agent.lower() == label.agent.lower(),
                "agent of the step": agents[turn - 1].lower() == label.agent.lower(),
                "held": label.step in named,
                "silent": chances is None,
            }
        )
    told = {"all": report(rows)}
    for name in ("half", "group"):
        for value in sorted({row[name] for row in rows}):
            told[str(value)] = report([row for row in rows if row[name] == value])
    print(json.dumps(told, indent=1))
    if len(sys.argv) > 6:
        Path(sys.argv[6]).write_text(json.dumps(final), encoding="utf-8")


def action(turn: Seen) -> str:
    return turn.said + " " + " ".join(f"{name} {arguments}" for name, arguments in turn.calls)


def shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else f"{text[:limit]} [...]"


if __name__ == "__main__":
    main()
