"""Work out what each turn should have done, then follow the mistakes back to the first one.

    python -m benchmarks.trace_elephant.judged DATA RECORDS SCORES LEDGER LIMIT [OUT]

``picker.py`` asks which turn experts would mark. This asks what went wrong instead, in three parts:

1. The model says what the run had to achieve, in order, and how its result is wrong.
2. It reads every turn in order, with the earlier turns whose text each one used (found in the
   records), and calls each turn sound, harmless, wrong by itself, or wrong because of an earlier
   one. It also says which mistakes were repaired. Long runs are read in windows.
3. A fixed rule names the earliest turn that was wrong by itself, was never repaired, and leads
   through the links to the end of the run. No label and no ranker takes part, except that the
   ranker's first turn stands when no turn was called wrong by itself.

The prompts and the rule were fixed before any scored answer was seen.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from benchmarks.trace_elephant.ask import Asker, LimitReached
from benchmarks.trace_elephant.picker import MODEL, action, shorten
from benchmarks.trace_elephant.records import Label, labels, turns
from benchmarks.trace_elephant.signs import Seen, look

WINDOW_TURNS, WINDOW_ROOM = 30, 20_000
SAID, RESULT, MOST_LINKS = 1_500, 900, 4
WORST = 0.0035
SHORTER = "\n\nThink briefly, and be sure to end with the line of JSON."
VERDICTS = ("sound", "harmless", "own", "inherited")
_VALUE = re.compile(
    r"https?://[^\s\"'<>)\]]+|[^\W_][\w.\-/]*\d[\w.\-/]*|[A-Z][a-z]+(?: [A-Z][a-z]+)+"
)
GOALS = """A team of AI agents failed this task.

TASK
{task}
{truth}
HOW THE RUN ENDED
{ending}

Say how the result is wrong or missing, in one sentence. Then list what a run had to achieve, in \
order, to get this task right: two to six checkable goals, each one short sentence with the facts, \
sources, files or conditions that matter. End with one line of JSON such as \
{{"failure": "...", "goals": ["...", "..."]}}."""
JUDGE = """A team of AI agents failed this task. Judge every turn below, in order.

TASK
{task}
{truth}
HOW THE RESULT IS WRONG
{failure}

WHAT A RUN HAD TO ACHIEVE
{goals}
{before}
TURNS {first} TO {last} OF {total}
{turns}

Give every turn one verdict:
- "sound": it did what it reasonably should with what it had been given. An honest attempt that \
meets an obstacle is sound, and so is passing on an order.
- "harmless": it was wrong, but the failure would have happened without it.
- "own": it made a mistake of its own that helped cause the failure. It chose a wrong plan, \
source, page, tool or edit, misread or invented something, skipped a needed check, or gave up, \
although what it had been given allowed better.
- "inherited": it is wrong only because it relied on an earlier turn that was wrong.
A flaw in a plan or text that a turn was handed and only repeats is not its own. When a later turn \
puts a mistake right, so that it no longer affects the result, list that mistake as repaired.

First explain the mistakes in at most five sentences. Then end with one line of JSON: a verdict \
for every turn from {first} to {last}, for each inherited turn the turn it relied on, and for each \
repaired mistake the turn that repaired it, such as \
{{"verdicts": {{"1": "sound", "2": "own", "3": "inherited"}}, \
"from": {{"3": 2}}, "repaired": {{}}}}."""


@dataclass
class Judgement:
    verdicts: dict[int, str] = field(default_factory=dict)
    relied: dict[int, int] = field(default_factory=dict)
    repaired: dict[int, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Case:
    task: str
    truth: str
    seen: list[Seen]
    links: list[list[int]]


def links(seen: Sequence[Seen], task: str) -> list[list[int]]:
    """For each turn, the earlier turns that first brought in a value it used."""

    known = set(_VALUE.findall(task))
    source: dict[str, int] = {}
    found = []
    for number, turn in enumerate(seen, 1):
        used = set(_VALUE.findall(action(turn)))
        found.append(sorted({source[value] for value in used if value in source}))
        for value in used | set(_VALUE.findall(" ".join(turn.result))):
            if value not in known:
                source.setdefault(value, number)
    return found


def shown(case: Case, number: int) -> str:
    turn = case.seen[number - 1]
    used = case.links[number - 1][-MOST_LINKS:]
    head = f"--- turn {number}, {turn.agent}"
    head += f" (uses text from turn {', '.join(map(str, used))})" if used else ""
    result = shorten(" ".join(turn.result), RESULT)
    return f"{head}\n{shorten(action(turn), SAID)}" + (f"\nRESULT: {result}" if result else "")


def windows(texts: Sequence[str]) -> list[tuple[int, int]]:
    """First and last turn of each part of the run that is read in one go."""

    found, first, size = [], 1, 0
    for number, text in enumerate(texts, 1):
        full = size + len(text) > WINDOW_ROOM or number - first >= WINDOW_TURNS
        if full and number > first:
            found.append((first, number - 1))
            first, size = number, 0
        size += len(text)
    return [*found, (first, len(texts))]


def last_line(answer: str, name: str) -> dict[str, Any] | None:
    """The last JSON object in the answer that has ``name``."""

    decoder = json.JSONDecoder()
    for start in reversed([found.start() for found in re.finditer(r"\{", answer)]):
        try:
            given, _ = decoder.raw_decode(answer[start:])
        except ValueError:
            continue
        if isinstance(given, dict) and name in given:
            return given
    return None


def take(judgement: Judgement, given: dict[str, Any], first: int, last: int) -> None:
    """Add one window's verdicts. A turn outside the window, or one not yet read, is ignored."""

    if isinstance(given["verdicts"], dict):
        for turn, verdict in given["verdicts"].items():
            if first <= _number(turn) <= last and verdict in VERDICTS:
                judgement.verdicts[_number(turn)] = verdict
    for name, kept in (("from", judgement.relied), ("repaired", judgement.repaired)):
        pairs = given.get(name)
        for one, other in pairs.items() if isinstance(pairs, dict) else ():
            here, there = _number(one), _number(other)
            early, late = (there, here) if name == "from" else (here, there)
            if 1 <= early < late <= last:
                kept[here] = there


def _number(value: Any) -> int:
    found = re.search(r"\d+", str(value))
    return int(found[0]) if found else 0


def reaches_end(judgement: Judgement, used: Sequence[Sequence[int]]) -> set[int]:
    """The turns from which the links lead to the end of the run."""

    sources = {number: set(found) for number, found in enumerate(used, 1)}
    for turn, earlier in judgement.relied.items():
        sources[turn].add(earlier)
    end = max((number for number, found in sources.items() if found), default=len(used))
    reached, left = set(range(end, len(used) + 1)), [end]
    while left:
        for earlier in sources[left.pop()] - reached:
            reached.add(earlier)
            left.append(earlier)
    return reached


def first_cause(judgement: Judgement, used: Sequence[Sequence[int]]) -> tuple[int | None, str]:
    """The turn the rule names, and which part of the rule named it."""

    own = sorted(turn for turn, verdict in judgement.verdicts.items() if verdict == "own")
    lasting = [turn for turn in own if turn not in judgement.repaired]
    leading = [turn for turn in lasting if turn in reaches_end(judgement, used)]
    for named, why in (
        (leading, "wrong by itself, not repaired, leads to the end"),
        (lasting, "wrong by itself, not repaired"),
        (own, "wrong by itself"),
    ):
        if named:
            return named[0], why
    return None, "no turn called wrong by itself"


def judge(case: Case, asker: Asker) -> Judgement:
    """Ask for the goals and then for every window. Each question gets at most two tries."""

    def ask(question: str, name: str) -> dict[str, Any] | None:
        for asked in (question, question + SHORTER):
            try:
                given = last_line(asker.ask(asked), name)
            except LimitReached:
                return None
            if given is not None:
                return given
        return None

    truth = f"\nCORRECT ANSWER\n{case.truth[:500]}\n" if case.truth else ""
    ending = "\n".join(shorten(action(turn), 1_200) for turn in case.seen[-2:])
    plan = ask(GOALS.format(task=case.task, truth=truth, ending=ending), "goals") or {}
    goals = plan.get("goals")
    listed = [str(goal) for goal in goals][:6] if isinstance(goals, list) else []
    texts = [shown(case, number) for number in range(1, len(case.seen) + 1)]
    judgement = Judgement()
    for first, last in windows(texts):
        wrong = [
            f"turn {turn}: {verdict}" + (", repaired" if turn in judgement.repaired else "")
            for turn, verdict in sorted(judgement.verdicts.items())
            if verdict in ("own", "inherited")
        ]
        before = f"\nMISTAKES BEFORE TURN {first}\n" + ("\n".join(wrong) or "none") + "\n"
        given = ask(
            JUDGE.format(
                task=case.task,
                truth=truth,
                failure=plan.get("failure") or "Not known.",
                goals="\n".join(f"{at}. {goal}" for at, goal in enumerate(listed, 1))
                or "Not known.",
                before=before if first > 1 else "",
                first=first,
                last=last,
                total=len(texts),
                turns="\n\n".join(texts[first - 1 : last]),
            ),
            "verdicts",
        )
        if given is not None:
            take(judgement, given, first, last)
    return judgement


def prepare(job: tuple[Path, Label, Path]) -> Case:
    source, label, records = job
    about = json.loads((source / "trace_metadata.json").read_text(encoding="utf-8"))
    task = shorten(str(about["task_instruction"]), 2_500)
    seen = look(turns(records / label.name, label.name))
    truth = "" if label.truth in (None, "None") else str(label.truth)
    return Case(task, truth, seen, links(seen, task))


def main() -> None:
    data, records, ledger = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[4])
    scores = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    found = [(source, label) for source, label in labels(data)[0] if not label.held_out]
    with ProcessPoolExecutor(3) as pool:
        cases = list(pool.map(prepare, [(source, label, records) for source, label in found]))
    asker = Asker(MODEL, ledger, float(sys.argv[5]), "low", 4_000, WORST)
    with ThreadPoolExecutor(12) as threads:
        judged = list(threads.map(lambda case: judge(case, asker), cases))
    rows: list[dict[str, Any]] = []
    for (_, label), case, judgement in zip(found, cases, judged, strict=True):
        turn, why = first_cause(judgement, case.links)
        if turn is None:
            turn = scores[label.name].index(max(scores[label.name])) + 1
        rows.append(
            {
                "name": label.name,
                "turn": turn,
                "why": why,
                "step": turn == label.step,
                "agent": case.seen[turn - 1].agent.lower() == label.agent.lower(),
                "read": len(judgement.verdicts) == len(case.seen),
            }
        )
    reasons = sorted({row["why"] for row in rows})
    report = {
        "runs": len(rows),
        "every turn judged": sum(row["read"] for row in rows),
        "step": sum(row["step"] for row in rows),
        "agent": sum(row["agent"] for row in rows),
        "named because": {
            why: [
                sum(row["why"] == why for row in rows),
                sum(row["why"] == why and row["step"] for row in rows),
            ]
            for why in reasons
        },
    }
    print(json.dumps(report, indent=1))
    if len(sys.argv) > 6:
        Path(sys.argv[6]).write_text(json.dumps(rows), encoding="utf-8")


if __name__ == "__main__":
    main()
