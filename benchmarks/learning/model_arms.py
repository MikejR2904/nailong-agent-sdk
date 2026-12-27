"""Does a model learn the hidden rules from past cases, and does it use them on new ones?

Every arm gets the same unseen tasks and differs only in what it may look up:

    nothing    the task alone
    cases      a search of the past cases in their own words
    notes      the same search, where each case also has the note a model wrote of it
    lessons    the same search, with the general lessons the model itself drew from the cases
    taught     the same search, with five correct lessons written by a person

`lessons` against `cases` says whether general lessons help. `taught` against `lessons` says how
much is lost in learning, and what `taught` misses is lost in using them. This calls a paid model.
It stops before the next call once the cap is reached:

    apps/nailong_cli/.venv/Scripts/python -m benchmarks.learning.model_arms --model NAME
        --input-price 0.1 --cached-price 0.02 --output-price 0.4 --cap 1.00 --out results.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from nailong_cli.config import CliConfig, load_config
from nailong_cli.factory import context_policy
from nailong_cli.lesson_finder import FINDER, Found, material
from nailong_cli.lesson_finder import REQUEST as FIND
from nailong_cli.lessons import Lessons
from nailong_cli.recall import Recall
from nailong_cli.turn_notes import REQUEST as NOTE
from nailong_cli.turn_notes import TURNS_PER_CALL, WRITER, NotesReply, turn_material
from pydantic import BaseModel, Field

from benchmarks.learning.free_arms import fill, perfect_lessons
from benchmarks.learning.world import ACTIONS, Task, gain, unseen_tasks
from nailong_agent_sdk.agent.cost_model import PriceTable, TokenPrice
from nailong_agent_sdk.starter import Agent, Answer, ModelSetup, checked_note, openai_chat
from nailong_agent_sdk.starter.session_store import SessionStore

ARMS = ("nothing", "cases", "notes", "lessons", "taught")
MAX_STEPS = 8
TURN_SECONDS = 120
UNKNOWN_COST = Decimal("0.02")
SOLVER = (
    "You close timing in the project's own place-and-route flow, which does not always behave like "
    "others you know. Decide which one action to apply to the path. You get one attempt. The "
    "actions are: " + "; ".join(f"{name}: {what}" for name, what in ACTIONS.items()) + "."
)
LOOK_UP = (
    " Past work on this flow can be searched with recall_search. Search with the observable facts, "
    "not the block's name. Look for the cause: what explains the attempts that failed as well as "
    "the one that worked. A block that looks alike may have another cause; compare the facts. "
    "Search at most three times, then decide on what you have."
)


class Choice(BaseModel):
    cause: str = Field(description="The underlying cause, in one sentence.")
    action: Literal[tuple(ACTIONS)]  # type: ignore[valid-type]


class CapReached(Exception):
    pass


@dataclass
class Purse:
    cap: Decimal
    spent: Decimal = Decimal(0)
    calls: int = 0
    unknown: int = 0

    def check(self) -> None:
        if self.spent >= self.cap:
            raise CapReached(f"The cap of {self.cap} is reached; {self.spent} was spent.")

    def add(self, answer: Answer) -> None:
        self.calls += 1
        if answer.cost is None:
            self.unknown += 1
        self.spent += UNKNOWN_COST if answer.cost is None else Decimal(str(answer.cost["total"]))


@dataclass
class Bench:
    setup: ModelSetup
    prices: PriceTable
    purse: Purse
    root: Path
    config: CliConfig
    out: Path
    at_once: int = 10
    rows: list[dict[str, Any]] = field(default_factory=list)
    learned: dict[str, Any] = field(default_factory=dict)

    async def ask(self, request: str, given: dict[str, Any] | None = None, **options) -> Answer:
        self.purse.check()
        with Agent(
            model=self.setup,
            prices=self.prices,
            workspace=self.root / "runs" / uuid.uuid4().hex[:8],
            model_turn_timeout_seconds=TURN_SECONDS,
            context=context_policy(self.config),
            **options,
        ) as agent:
            answer = await agent.run(request, input=given)
        self.purse.add(answer)
        return answer

    async def write_notes(self, seed: int, folder: Path, recall: Recall) -> None:
        store = SessionStore(folder)
        turns = recall.every_turn()
        kept = refused = 0
        for start in range(0, len(turns), TURNS_PER_CALL):
            batch = turns[start : start + TURNS_PER_CALL]
            numbered = [{**turn, "number": index} for index, (_, turn) in enumerate(batch, 1)]
            answer = await self.ask(
                NOTE,
                {"turns": [turn_material(turn) for turn in numbered]},
                instructions=WRITER,
                output=NotesReply,
                max_steps=2,
            )
            for note in answer.output.notes if answer.ok else []:
                if not 1 <= note.turn <= len(batch):
                    continue
                session, turn = batch[note.turn - 1]
                try:
                    good = checked_note(note, turn["prompt"], [turn["answer"]])
                except ValueError:
                    refused += 1
                    continue
                store.add_notes(session, {1: good.payload()})
                kept += 1
        self.learned[f"{seed} notes"] = {"kept": kept, "refused": refused, "of": len(turns)}

    async def draw_lessons(self, seed: int, folder: Path, recall: Recall) -> Lessons:
        """The model's own lessons. Every one that passes the checks is accepted here, where a
        person would decide in the app."""

        lessons = Lessons(folder / "own-lessons", recall)
        answer = await self.ask(
            FIND,
            {"cases": material(recall.every_turn()), "known_lessons": []},
            instructions=FINDER,
            output=Found,
            max_steps=2,
        )
        refused = [] if answer.ok else [str(answer)]
        for draft in answer.output.lessons if answer.ok else []:
            try:
                lessons.accept(lessons.propose(draft)["id"])
            except ValueError as error:
                refused.append(f"{draft.cause}: {error}")
        self.learned[f"{seed} lessons"] = {"accepted": lessons.search(""), "refused": refused}
        return lessons

    async def solve(self, seed: int, arm: str, task: Task, recall: Recall | None) -> None:
        tools = [] if recall is None else recall.tools()
        answer = await self.ask(
            task.text,
            instructions=SOLVER + (LOOK_UP if tools else ""),
            tools=tools,
            output=Choice,
            max_steps=MAX_STEPS,
        )
        action = answer.output.action if answer.ok else None
        self.rows.append(
            {
                "seed": seed,
                "arm": arm,
                "kind": task.kind,
                "block": task.block.name,
                "right": action == task.answer,
                "action": action,
                "answer": task.answer,
                "cause": answer.output.cause if answer.ok else str(answer),
                "picoseconds": gain(task.block, action) if action else 0,
                "steps": answer.steps,
                "cost": str(answer.cost["total"]) if answer.cost else None,
            }
        )

    async def solve_all(self, seed: int, arm: str, tasks: list[Task], recall: Recall | None):
        """Up to ``at_once`` tasks at a time. The file is written after each arm, also when the cap
        ends it."""

        turn = asyncio.Semaphore(self.at_once)

        async def one(task: Task) -> None:
            async with turn:
                await self.solve(seed, arm, task, recall)

        ends = await asyncio.gather(*(one(task) for task in tasks), return_exceptions=True)
        self.save()
        for end in ends:
            if isinstance(end, BaseException):
                raise end

    def save(self, stopped: str | None = None) -> dict[str, Any]:
        report = {
            "model": self.setup.name,
            "stopped": stopped,
            "spent": str(self.purse.spent),
            "runs": self.purse.calls,
            "runs_without_a_known_cost": self.purse.unknown,
            "summary": self.summary(),
            "learned": self.learned,
            "rows": self.rows,
        }
        self.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps({key: report[key] for key in ("spent", "summary")}), flush=True)
        return report

    def unseen(self, seed: int) -> list[Any]:
        return unseen_tasks(seed)

    def summary(self) -> dict[str, Any]:
        return summary(self.rows)

    def arms(self) -> list[str]:
        return list(dict.fromkeys(row["arm"] for row in self.rows))

    async def prepare(self, seed: int, arm: str) -> Recall | None:
        """What this arm may look up."""

        if arm == "nothing":
            return None
        folder = self.root / f"{seed}-{arm}"
        recall, causes = fill(folder, seed)
        if arm == "notes":
            await self.write_notes(seed, folder, recall)
        elif arm == "lessons":
            recall.lessons = await self.draw_lessons(seed, folder, recall)
        elif arm == "taught":
            recall.lessons = perfect_lessons(folder, recall, causes)
        return recall

    async def round(self, seed: int, arms: tuple[str, ...], tasks: int | None) -> None:
        for arm in arms:
            recall = await self.prepare(seed, arm)
            await self.solve_all(seed, arm, self.unseen(seed)[:tasks], recall)


def app_settings(folder: Path) -> CliConfig:
    """The app's own defaults, so that a tool result is shown as much of as in the app."""

    home, project = folder / "home", folder / "project"
    settings = home / ".config" / "nailong" / "config.toml"
    settings.parent.mkdir(parents=True)
    project.mkdir()
    settings.write_text(
        'provider = "openai-compatible"\nmodel = "m"\nbase_url = "openrouter"\n', encoding="utf-8"
    )
    return load_config(project, home=home)


def summary(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    found = {}
    for arm in dict.fromkeys(row["arm"] for row in rows):
        mine = [row for row in rows if row["arm"] == arm]
        found[arm] = {
            **{
                kind: f"{sum(r['right'] for r in some)}/{len(some)}"
                for kind in ("transfer", "trap")
                if (some := [row for row in mine if row["kind"] == kind])
            },
            "picoseconds": round(sum(row["picoseconds"] for row in mine) / len(mine), 1),
            "no_answer": sum(row["action"] is None for row in mine),
        }
    return found


def run(kind: type[Bench], arms: tuple[str, ...], about: str | None) -> None:
    parser = argparse.ArgumentParser(description=about)
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default="https://openrouter.ai/api/v1")
    parser.add_argument("--key-env", default="OPENROUTER_API_KEY")
    for name in ("--input-price", "--cached-price", "--output-price", "--cap"):
        parser.add_argument(name, type=Decimal, required=True)
    parser.add_argument("--seeds", type=int, default=2)
    parser.add_argument("--first-seed", type=int, default=0)
    parser.add_argument("--tasks", type=int)
    parser.add_argument("--arms", nargs="+", choices=arms, default=list(arms))
    parser.add_argument("--out", type=Path, required=True)
    asked = parser.parse_args()
    setup = openai_chat(
        base_url=asked.base_url, api_key=os.environ[asked.key_env], model=asked.model
    )
    price = TokenPrice(
        input_per_million=asked.input_price,
        cached_input_per_million=asked.cached_price,
        output_per_million=asked.output_price,
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        bench = kind(
            setup,
            PriceTable({(setup.provider, setup.name): price}),
            Purse(asked.cap),
            Path(temporary),
            app_settings(Path(temporary)),
            asked.out,
        )
        stopped = None
        try:
            for seed in range(asked.first_seed, asked.first_seed + asked.seeds):
                asyncio.run(bench.round(seed, tuple(asked.arms), asked.tasks))
        except CapReached as reason:
            stopped = str(reason)
        bench.save(stopped)


if __name__ == "__main__":
    run(Bench, ARMS, __doc__)
