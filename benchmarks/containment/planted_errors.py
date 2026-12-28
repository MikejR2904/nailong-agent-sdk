"""Plant one wrong result in a team and measure how far it goes, with and without task checks.

Scripted workers and scripted checks only; no model is called. A worker copies any wrong input into
its own result, which is the worst case for spread. A check has a stated rate of catching a wrong
result, of being unable to tell, and of rejecting a right one, and it blames the true source of a
wrong input or the nearest parent. ``quotes`` is how often a rejection also quotes the wrong text,
which lets the runner look for an earlier start; the suggested task is then judged with the same
rates as any other. What the numbers show is what the runner does with checks of a
given quality, not how good any real check is.

    python -m benchmarks.containment.planted_errors --plans 200
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from types import SimpleNamespace

from nailong_agent_sdk.starter.agent import Answer
from nailong_agent_sdk.starter.holds import HeldCall, hold_reason
from nailong_agent_sdk.starter.planner import (
    DraftTask,
    PlanDraft,
    PlanProposal,
    Role,
    choose_architecture,
    compile_draft,
)
from nailong_agent_sdk.starter.task_checks import TaskReview, TaskVerdict
from nailong_agent_sdk.tools.policy import SideEffectClass

ROLES = (Role("worker", "works"),)
TASKS = 10


@dataclass(frozen=True)
class CheckQuality:
    catches: float
    unsure: float = 0.0
    false_alarm: float = 0.0
    blames_source: float = 1.0
    same_every_time: bool = False
    quotes: float = 0.0


SETTINGS: dict[str, CheckQuality | None] = {
    "no check": None,
    "catches 100%": CheckQuality(1.0),
    "catches 80%": CheckQuality(0.8),
    "catches 50%": CheckQuality(0.5),
    "catches 50%, same answer every time": CheckQuality(0.5, same_every_time=True),
    "catches 50%, blames nearest": CheckQuality(0.5, blames_source=0.0),
    "catches 50%, blames nearest, quotes the wrong text": CheckQuality(
        0.5, blames_source=0.0, quotes=1.0
    ),
    "catches 50%, blames nearest, quotes it half the time": CheckQuality(
        0.5, blames_source=0.0, quotes=0.5
    ),
    "catches 80%, blames nearest": CheckQuality(0.8, blames_source=0.0),
    "catches 80%, blames nearest, quotes the wrong text": CheckQuality(
        0.8, blames_source=0.0, quotes=1.0
    ),
    "catches 80%, 5% false alarms, blames nearest, quotes the wrong text": CheckQuality(
        0.8, false_alarm=0.05, blames_source=0.0, quotes=1.0
    ),
    "catches 50%, unsure of the rest": CheckQuality(0.5, unsure=1.0),
    "catches 80%, 5% false alarms": CheckQuality(0.8, false_alarm=0.05),
}


def used_by(proposal: PlanProposal, name: str) -> int:
    return sum(name in task.depends_on for task in proposal.tasks)


def reaches(proposal: PlanProposal, name: str) -> int:
    found = {name}
    for _ in proposal.tasks:
        found |= {task.id for task in proposal.tasks if found & set(task.depends_on)}
    return len(found) - 1


Pick = Callable[[PlanProposal, random.Random], set[str]]
PLACEMENTS: dict[str, Pick] = {
    "every task": lambda plan, rng: {task.id for task in plan.tasks},
    "tasks that 2 or more build on": lambda plan, rng: _wide(plan),
    "as many tasks, picked at random": lambda plan, rng: set(
        rng.sample([task.id for task in plan.tasks], len(_wide(plan)))
    ),
    "tasks that reach 3 or more": lambda plan, rng: {
        task.id for task in plan.tasks if reaches(plan, task.id) >= 3
    },
    "tasks nobody builds on": lambda plan, rng: _last(plan),
    "2 or more build on it, or nobody does": lambda plan, rng: _wide(plan) | _last(plan),
}
PLACED_QUALITY = ("catches 80%", "catches 50%", "catches 50%, same answer every time")


def _wide(plan: PlanProposal) -> set[str]:
    return {task.id for task in plan.tasks if used_by(plan, task.id) >= 2}


def _last(plan: PlanProposal) -> set[str]:
    return {task.id for task in plan.tasks if not used_by(plan, task.id)}


def random_plan(rng: random.Random) -> PlanProposal:
    drafts = []
    for number in range(TASKS):
        most = min(number, 2)
        parents = rng.sample(range(number), rng.randint(0 if number < 3 else 1, most))
        drafts.append(
            DraftTask(
                id=f"t{number}",
                role="worker",
                instructions="work",
                done_when="done",
                produces=[f"r_{number}"],
                needs=[f"r_{parent}" for parent in parents],
            )
        )
    plan, tasks = compile_draft(PlanDraft(rationale="r", tasks=drafts), "request", ROLES, TASKS)
    return PlanProposal("request", "r", tasks, plan, choose_architecture(tasks), ROLES)


@dataclass
class World:
    rng: random.Random
    planted: str
    quality: CheckQuality | None
    runs: dict[str, int] = field(default_factory=dict)
    notices: float | None = None
    wrong_runs: int = 0
    wrong_actions: int = 0
    right_actions_held: int = 0
    runs_when_wrong: int | None = None
    delay: int | None = None
    false_stops: int = 0
    checks: int = 0

    def factory(self, role: Role, task: object) -> SimpleNamespace:
        return SimpleNamespace(run=lambda prompt: self._work(task, prompt), close=lambda: None)

    async def _work(self, task, prompt: str) -> Answer:
        self.runs[task.id] = self.runs.get(task.id, 0) + 1
        first = self.runs[task.id] == 1
        await asyncio.sleep(self.rng.uniform(0.0005, 0.002))
        inputs = prompt.split("Results from earlier tasks", 1)[-1] if task.depends_on else ""
        wrong = "WRONG" in inputs or (task.id == self.planted and first)
        self.wrong_runs += wrong
        if wrong and self.runs_when_wrong is None:
            self.runs_when_wrong = sum(self.runs.values())
        held = hold_reason(HeldCall("publish", SideEffectClass.DESTRUCTIVE)) is not None
        self.wrong_actions += wrong and not held
        self.right_actions_held += held and not wrong
        run = SimpleNamespace(task_id=f"{task.id}-{self.runs[task.id]}")
        return Answer("completed", {"answer": "WRONG" if wrong else "right"}, None, 1, run)

    def check(self, review: TaskReview) -> TaskVerdict:
        self.checks += 1
        verdict = self._verdict(review)
        if verdict.verdict == "rejected":
            if review.text != "WRONG":
                self.false_stops += 1
            elif self.delay is None and self.runs_when_wrong is not None:
                self.delay = sum(self.runs.values()) - self.runs_when_wrong
        return verdict

    def _verdict(self, review: TaskReview) -> TaskVerdict:
        quality = self.quality
        assert quality is not None
        if review.text != "WRONG":
            alarm = self.rng.random() < quality.false_alarm
            return TaskVerdict("rejected", "false alarm") if alarm else TaskVerdict("accepted")
        if self.notices is None or not quality.same_every_time:
            self.notices = self.rng.random()
        if self.notices >= quality.catches:
            unsure = self.rng.random() < quality.unsure
            return TaskVerdict("unknown", "cannot tell") if unsure else TaskVerdict("accepted")
        bad = [name for name, text in review.inputs.items() if text == "WRONG"]
        if not bad:
            return TaskVerdict("rejected", "wrong")
        source = self.rng.random() < quality.blames_source
        quote = ("WRONG",) if self.rng.random() < quality.quotes else ()
        return TaskVerdict("rejected", "wrong", (self.planted if source else bad[0],), quote)


async def one(
    seed: int, quality: CheckQuality | None, placement: Pick | None = None
) -> dict[str, float]:
    rng = random.Random(seed)
    proposal = random_plan(rng)
    planted = f"t{rng.randrange(TASKS // 2)}"
    world = World(random.Random(seed + 1), planted, quality)
    picked = None if placement is None else placement(proposal, random.Random(seed + 2))
    result = await proposal.run_team(
        world.factory,
        max_parallel=3,
        attempts=2,
        redos=2,
        check=world.check if quality else None,
        should_check=None if picked is None else lambda task, run_id, work: task.id in picked,
    )
    ended = result.outcomes.values()
    elsewhere = [item for item in result.containments if item.task != planted]
    late = result.containments
    undone = sum(len(item.reached) + 1 for item in late)
    kept = sum(len(item.kept) for item in late)
    return {
        "wrong_at_end": sum(item.text == "WRONG" for item in ended),
        "wrong_and_not_flagged": sum(
            item.text == "WRONG" and item.verdict != "unknown" for item in ended
        ),
        "right_at_end": sum(item.text == "right" for item in ended),
        "wrong_runs": world.wrong_runs,
        "wrong_actions": world.wrong_actions,
        "right_actions_held": world.right_actions_held,
        "caught": float(world.delay is not None),
        "delay_when_caught": world.delay or 0,
        "false_stops": world.false_stops,
        "runs": sum(world.runs.values()),
        "checks": world.checks,
        "late": len(late),
        "started_elsewhere": len(elsewhere),
        "undone": undone,
        "kept": kept,
        "clean": float(all(item.text == "right" for item in ended)),
    }


async def measure(
    plans: int,
    report: Callable[[str], None] = lambda text: None,
    only: tuple[int, int] | None = None,
) -> dict:
    table = {}
    settings = [(name, quality, None) for name, quality in SETTINGS.items()]
    settings += [
        (f"{name}, checks {where}", SETTINGS[name], pick)
        for name in PLACED_QUALITY
        for where, pick in PLACEMENTS.items()
    ]
    for name, quality, pick in settings if only is None else settings[slice(*only)]:
        rows = []
        for start in range(0, plans, 40):
            seeds = range(start, min(start + 40, plans))
            rows += await asyncio.gather(*(one(seed, quality, pick) for seed in seeds))
        mean = {key: round(sum(row[key] for row in rows) / plans, 3) for key in rows[0]}
        if mean["caught"]:
            mean["delay_when_caught"] = round(mean["delay_when_caught"] / mean["caught"], 3)
        late = mean["late"]
        mean["share_redone_from_source"] = (
            round(1 - mean["started_elsewhere"] / late, 3) if late else None
        )
        started = mean["undone"] + mean["kept"]
        mean["share_of_started_work_kept"] = round(mean["kept"] / started, 3) if started else None
        table[name] = mean
        report(f"{name}: {json.dumps(mean)}")
    return {"plans": plans, "tasks_per_plan": TASKS, "settings": table}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plans", type=int, default=200)
    parser.add_argument("--only", type=int, nargs=2, help="first and last-but-one setting to run")
    asked = parser.parse_args()
    asyncio.run(measure(asked.plans, print, tuple(asked.only) if asked.only else None))


if __name__ == "__main__":
    main()
