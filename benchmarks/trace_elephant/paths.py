"""Show the last question how each error travelled, and ask the same question without that.

    python -m benchmarks.trace_elephant.paths DATA RECORDS SCORES LEDGER LIMIT OUT [FIRST LAST]
    python -m benchmarks.trace_elephant.paths score OUT PICKED [OUT PICKED ...]

The shortlist is that of ``picker.py``: the ranker's first eight turns, from SCORES. For each run
the model first says, for every turn on the list, what wrong thing it brought in, who used that
later and whether it was corrected. Links found in the records themselves are added. Then it reads
the same run again and says which turn could have been done right and would have saved the run:
once with these error paths and once, in the same words, without them. Each answer is added to the
ranker's scores as in ``picker.py``, so the three differ only in what the last question shows.

The development runs are taken in an order that does not depend on their labels. FIRST and LAST
choose a part of that order; ``trial`` in place of FIRST takes a few runs of the other half, to try
the format, and prints no score. A run that the limit cut short is left out. ``score`` compares
the answers in OUT with each other and with ``picker.py``, whose final scores are in PICKED.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.trace_elephant.ask import Asker, LimitReached
from benchmarks.trace_elephant.judged import SHORTER, last_line, links
from benchmarks.trace_elephant.picker import (
    GUIDE,
    MODEL,
    action,
    candidates,
    read,
    shorten,
    together,
    verdict,
)
from benchmarks.trace_elephant.records import Label, labels, turns
from benchmarks.trace_elephant.signs import Seen, look

FULL_SAID, FULL_RESULT, OUTLINE, MOST_TOKENS, WORST, TRIAL = 3_500, 2_000, 170, 4_000, 0.004, 6
VIEW = """A team of AI agents failed this task.

TASK
{task}
{truth}
THE RUN. Turns {names} are given in full, the others shortened.
{run}

"""
TRACE = """Trace the errors in this run. For each of the turns {names}, say:
- "wrong": the wrong thing this turn brought in, in one sentence that names the value, claim, \
choice, edit or missing step. Use null when it brought in nothing wrong.
- "from": the earlier turn it took the wrong thing from, or null when the error is its own.
- "used_by": the later turns that relied on the wrong thing.
- "corrected_by": the later turn that put it right, or null.
- "reached_end": true when the wrong thing still shaped how the run ended.
Judge each turn by what it had been given then, not by what became known later.

End with one line of JSON such as {{"paths": {{"{first}": {{"wrong": "...", \
"from": null, "used_by": [{last}], "corrected_by": null, \
"reached_end": true}}, "{last}": {{"wrong": null}}}}}}."""
CHOOSE = """{paths}Find the turn where the failure began: the turn that could have been done \
right with what it had been given, and that would have saved the run if it had been, with the \
team going on from there.

{guide}
Compare the turns {names} with each other. First say in at most three sentences what went wrong \
and why the failure began at one turn and not at those next to it. Then end with one line of JSON \
that maps every one of these turns to the chance, in percent, that the failure began there. The \
chances add up to 100, such as {{"{first}": 10, "{last}": 60}}."""
PATHS = """HOW THE ERRORS TRAVELLED. Worked out by another reader, who can be wrong. "Text \
reused" was found in the records themselves.
{lines}

"""

type Ask = Callable[[str], str]


@dataclass(frozen=True)
class Case:
    named: list[int]
    agents: list[str]
    view: str
    reused: dict[int, list[int]]


def make(seen: Sequence[Seen], scores: Sequence[float], task: str, truth: str | None) -> Case:
    named = candidates(scores)
    lines = []
    for number, turn in enumerate(seen, 1):
        if number in named:
            result = shorten(" ".join(turn.result), FULL_RESULT)
            lines.append(
                f"=== turn {number}, {turn.agent}, IN FULL\n{shorten(action(turn), FULL_SAID)}\n"
                f"RESULT: {result}\n==="
            )
        else:
            lines.append(f"{number}. {turn.agent}: {shorten(action(turn), OUTLINE)}")
    used = links(seen, task)
    return Case(
        named=named,
        agents=[turn.agent for turn in seen],
        view=VIEW.format(
            task=shorten(task[:3_000], 3_000),
            truth=f"\nCORRECT ANSWER\n{truth[:500]}\n" if truth and truth != "None" else "",
            names=", ".join(map(str, named)),
            run="\n".join(lines),
        ),
        reused={
            turn: [later for later, found in enumerate(used, 1) if turn in found] for turn in named
        },
    )


def fill(wording: str, case: Case, **more: str) -> str:
    named = case.named
    return case.view + wording.format(
        names=", ".join(map(str, named)), first=named[0], last=named[-1], **more
    )


def whole(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def described(case: Case, traced: dict[str, Any]) -> str:
    """One line for each turn on the list. A link that points the wrong way in time is left out."""

    lines = []
    for turn in case.named:
        found = traced.get(str(turn))
        found = found if isinstance(found, dict) else {}
        wrong = found.get("wrong")
        if wrong:
            source, mended = whole(found.get("from")), whole(found.get("corrected_by"))
            users = found.get("used_by")
            later = (
                [user for user in users if whole(user) > turn] if isinstance(users, list) else []
            )
            own = f"taken over from turn {source}" if 0 < source < turn else "its own error"
            line = f"turn {turn} brought in: {shorten(str(wrong), 400)} ({own}). "
            line += f"Relied on by turns {', '.join(map(str, later))}. " if later else ""
            line += f"Put right in turn {mended}. " if mended > turn else "Never put right. "
            line += "It shaped the end." if found.get("reached_end") is True else ""
        else:
            line = (
                f"turn {turn} brought in nothing wrong." if found else f"turn {turn}: not judged."
            )
        reused = case.reused[turn][:6]
        line += f" Text reused by turns {', '.join(map(str, reused))}." if reused else ""
        lines.append("- " + line.strip())
    return "\n".join(lines)


def examine(case: Case, ask: Ask) -> dict[str, Any]:
    """The error paths, and the chances given with and without them."""

    traced: dict[str, Any] = {}
    question = fill(TRACE, case)
    for asked in (question, question + SHORTER):
        given = last_line(ask(asked), "paths")
        if given is not None and isinstance(given["paths"], dict):
            traced = given["paths"]
            break
    told = PATHS.format(lines=described(case, traced))
    found: dict[str, Any] = {"traced": bool(traced), "paths": told}
    for name, shown in (("with paths", told), ("without paths", "")):
        question = fill(CHOOSE, case, paths=shown, guide=GUIDE)
        found[name] = None
        for asked in (question, question + SHORTER):
            found[name] = read(ask(asked), case.named)
            if found[name] and sum(found[name].values()):
                break
    return found


def order(name: str) -> str:
    return hashlib.sha256(f"paths {name}".encode()).hexdigest()


def exact(gained: int, lost: int) -> float:
    changed = gained + lost
    tail = sum(math.comb(changed, count) for count in range(min(gained, lost) + 1)) / 2**changed
    return round(min(1.0, 2 * tail), 3)


def tally(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The right turns of each way, and what the paths gained and lost on the same runs."""

    ways = ("picker", "without paths", "with paths")
    right = {way: [row[f"turn {way}"] == row["marked"] for row in rows] for way in ways}
    near = {way: sum(abs(row[f"turn {way}"] - row["marked"]) <= 1 for row in rows) for way in ways}
    told: dict[str, Any] = {"runs": len(rows)}
    told["right turn"] = {way: sum(found) for way, found in right.items()}
    told["within one turn"] = near
    for one, other in (("with paths", "without paths"), ("with paths", "picker")):
        pairs = list(zip(right[one], right[other], strict=True))
        gained, lost = pairs.count((True, False)), pairs.count((False, True))
        told[f"{one} against {other}"] = {
            "gained": gained,
            "lost": lost,
            "by chance": exact(gained, lost),
        }
    return told


def score(files: Sequence[str]) -> dict[str, Any]:
    told, every = {}, []
    for out, picked in zip(files[::2], files[1::2], strict=True):
        final = json.loads(Path(picked).read_text(encoding="utf-8"))
        rows = json.loads(Path(out).read_text(encoding="utf-8"))
        for row in rows:
            scores = final[row["run"]]
            row["turn picker"] = scores.index(max(scores)) + 1
        told[Path(out).stem] = tally(rows)
        every += rows
    return told | {"all": tally(every)}


def prepare(job: tuple[Path, Label, Path, list[float]]) -> Case:
    source, label, records, scores = job
    about = json.loads((source / "trace_metadata.json").read_text(encoding="utf-8"))
    seen = look(turns(records / label.name, label.name))
    return make(seen, scores, str(about["task_instruction"]), label.truth)


def main() -> None:
    if sys.argv[1] == "score":
        print(json.dumps(score(sys.argv[2:]), indent=1))
        return
    data, records, ledger = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[4])
    scores = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    part = sys.argv[7:]
    trial = part[:1] == ["trial"]
    found = [(source, label) for source, label in labels(data)[0] if label.held_out == trial]
    found.sort(key=lambda pair: order(pair[1].name))
    if trial:
        found = found[:TRIAL]
    elif part:
        found = found[int(part[0]) : int(part[1])]
    with ProcessPoolExecutor(3) as pool:
        jobs = [(source, label, records, scores[label.name]) for source, label in found]
        cases = list(pool.map(prepare, jobs))
    asker = Asker(MODEL, ledger, float(sys.argv[5]), "low", MOST_TOKENS, WORST)

    def run(at: int) -> dict[str, Any] | None:
        try:
            return examine(cases[at], asker.ask)
        except LimitReached:
            return None

    with ThreadPoolExecutor(8) as threads:
        answers = list(threads.map(run, range(len(cases))))
    rows = []
    for (_, label), case, given in zip(found, cases, answers, strict=True):
        if given is None:
            continue
        before = scores[label.name]
        row = {"run": label.name, "group": label.group, "turns": len(case.agents)}
        row |= {"marked": label.step, "listed": case.named} | given
        for name in ("with paths", "without paths"):
            turn, agent = verdict(together(before, given[name]), case.agents)
            row[f"turn {name}"], row[f"agent {name}"] = turn, agent.lower() == label.agent.lower()
        rows.append(row)
    Path(sys.argv[6]).write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8", newline="\n")
    report: dict[str, Any] = {"runs": len(found), "finished": len(rows)}
    report["traced"] = sum(row["traced"] for row in rows)
    for name in ("with paths", "without paths"):
        report[f"no answer {name}"] = sum(row[name] is None for row in rows)
    report["spent"] = round(asker.spent, 4)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
