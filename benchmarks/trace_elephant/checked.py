"""Does holding an explanation against the records give a better reason for the failure?

    python -m benchmarks.trace_elephant.checked TE_JSON TE_RECORDS WW_JSON WW_RECORDS SCORES \
LEDGER OUT LIMIT SKIP [ask]

The model explains 30 development runs, 15 from each set, without the task's correct answer. Its
first claim is checked with ``check_cause``. Where the check does not support it, the model gets two
separate second tries on the same first claim: one is told what did not hold, the other is only
asked to look again. So a gain from the check can be told from a gain from trying twice. OUT gets
every claim. It holds no grade: people grade the reasons without seeing which try wrote them.
SKIP is a
file with the names of runs whose labels the graders have already read. Without ``ask`` nothing is
sent.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from benchmarks.trace_elephant.ask import Asker
from benchmarks.trace_elephant.picker import MODEL, candidates, question
from benchmarks.trace_elephant.records import Label, labels, turns
from nailong_agent_sdk.developer_tools import (
    CauseClaim,
    CauseReport,
    CauseStatus,
    cause_feedback,
    check_cause,
)

PER_SET, MOST_TOKENS, WORST_CALL, WORKERS = 15, 5_000, 0.009, 6
FORM = """Answer with one JSON object and nothing else:
{"turn": the number of the turn where the failure began,
 "mistake": what that turn did wrong and why it was wrong, in one or two sentences,
 "wrong_text": the exact words in which that turn made the mistake,
 "should_have": what it should have done with what it had,
 "result_text": the exact words of the wrong or missing result the run ended with,
 "evidence": [{"turn": number, "text": exact words from that turn or its result, \
"shows": what they show}]}
Copy exact words letter for letter from the run, a short piece each, without "..." in them. Give \
one to three pieces of evidence."""
AGAIN = """

You answered before:
{claim}

{told}
Answer again with the whole JSON object. Change the turn or the mistake if they were wrong. Keep \
what was right."""
LOOK = "Look again at whether this is where and why the failure began."
FAILED = """Your answer was compared with the full records of the run. This did not hold:
{feedback}
Look again at whether this is where and why the failure began."""

Job = tuple[Path, Label, Path]


def pick(
    sets: list[tuple[Path, Path]], count: int = PER_SET, skip: frozenset[str] = frozenset()
) -> list[Job]:
    """The same number of development runs from each set, in an order the labels do not affect."""

    chosen: list[Job] = []
    for data, records in sets:
        found = [
            (source, label, records)
            for source, label in labels(data)[0]
            if not label.held_out and label.reason.strip() and label.name not in skip
        ]
        found.sort(key=lambda job: hashlib.sha256(f"checked {job[1].name}".encode()).hexdigest())
        chosen += found[:count]
    return chosen


def first_question(job: Job, scores: list[float]) -> str:
    source, label, records = job
    about = json.loads((source / "trace_metadata.json").read_text(encoding="utf-8"))
    run = turns(records / label.name, label.name)
    asked = question(run, candidates(scores), str(about["task_instruction"]))
    return asked[: asked.rindex("For each candidate turn")] + FORM


def second_question(asked: str, claim: CauseClaim, feedback: str | None) -> str:
    told = LOOK if feedback is None else FAILED.format(feedback=feedback)
    return asked + AGAIN.format(claim=claim.model_dump_json(), told=told)


def read_claim(answer: str) -> CauseClaim | None:
    start, end = answer.find("{"), answer.rfind("}")
    try:
        return CauseClaim.model_validate_json(answer[start : end + 1])
    except ValidationError:
        return None


def ask_claims(ledger: Path, limit: float, questions: list[str]) -> list[CauseClaim | None]:
    """Ask once, and once more with less thinking where no usable claim came.

    Each round reads what the ledger says was spent, so the limit covers all of them.
    """

    claims: list[CauseClaim | None] = [None] * len(questions)
    for effort in ("medium", "low"):
        left = [at for at, claim in enumerate(claims) if claim is None]
        asker = Asker(MODEL, ledger, limit, effort, MOST_TOKENS, WORST_CALL)
        answers = asker.ask_all([questions[at] for at in left], WORKERS)
        for at, answer in zip(left, answers, strict=True):
            claims[at] = read_claim(answer)
    return claims


def main() -> None:
    paths = [Path(item) for item in sys.argv[1:8]]
    scores = json.loads(paths[4].read_text(encoding="utf-8"))
    skip = frozenset(Path(sys.argv[9]).read_text(encoding="utf-8").split())
    jobs = pick([(paths[0], paths[1]), (paths[2], paths[3])], skip=skip)
    asked = [first_question(job, scores[job[1].name]) for job in jobs]
    print(len(jobs), "runs,", sum(map(len, asked)), "characters")
    if sys.argv[10:] != ["ask"]:
        return
    ledger, limit = paths[5], float(sys.argv[8])
    rows: list[dict[str, Any]] = [
        {"run": label.name, "label_step": label.step, "tries": {}} for _, label, _ in jobs
    ]

    def run(name: str, places: list[int], questions: list[str]) -> list[CauseReport | None]:
        found: list[CauseReport | None] = []
        for at, claim in zip(places, ask_claims(ledger, limit, questions), strict=True):
            _, label, records = jobs[at]
            report = check_cause(records / label.name, label.name, claim) if claim else None
            rows[at]["tries"][name] = report.model_dump(mode="json") if report else None
            found.append(report)
        return found

    first = run("first", list(range(len(jobs))), asked)
    again = [
        at
        for at, report in enumerate(first)
        if report is not None and report.status is not CauseStatus.SUPPORTED
    ]
    told, plain = [], []
    for at in again:
        report = first[at]
        assert report is not None
        told.append(second_question(asked[at], report.claim, cause_feedback(report)))
        plain.append(second_question(asked[at], report.claim, None))
    run("told", again, told)
    run("plain", again, plain)
    paths[6].write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
