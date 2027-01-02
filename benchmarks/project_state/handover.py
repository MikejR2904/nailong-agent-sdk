"""Stop a job halfway, start a new conversation, and see what is put in front of its agent.

Both agents are scripted, so nothing is paid for and nothing is left to a model. The first does part
of a job in the real app: it keeps its task list, writes files, proposes a decision and runs a
command that fails. Then it ends, or its process is killed in the middle of a turn. A person edits
one of its files. The second starts a new conversation, and only what its first request holds is
scored. That says what an agent can know without asking, not what it does with it.

    python -m benchmarks.project_state.handover
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Any

from nailong_agent_sdk.agent.model import _AGENT_TURN_ADAPTER
from nailong_agent_sdk.agent.run_checkpointer import ANCHOR_HOME_VARIABLE
from nailong_agent_sdk.foundations.hashing import estimate_tokens
from nailong_agent_sdk.starter import ModelSetup

WORDS = (
    "arbiter fifo decoder mixer shifter filter encoder counter bridge timer router cache"
).split()
ARMS = {"without": 0, "with": 1_500}
FAILING = f'"{sys.executable}" -c "raise SystemExit(3)" selfcheck'
KILLED = 9
WORKERS = 4
CONFIG = (
    'provider = "anthropic"\nmodel = "test-model"\napi_key_env = "TEST_KEY"\n'
    'sandbox = "none"\nproject_state_tokens = {room}\n'
)


@dataclass(frozen=True)
class Job:
    seed: int
    killed: bool
    others: int

    def parts(self) -> list[str]:
        return random.Random(self.seed).sample(WORDS, 6)

    @property
    def done(self) -> int:
        return 2 + self.seed % 3

    def todos(self, done: int) -> list[dict[str, str]]:
        states = ["completed"] * done + ["in_progress"] + ["pending"] * 6
        return [
            {"content": f"Write the {part} block", "status": states[number]}
            for number, part in enumerate(self.parts())
        ]


class Scripted:
    def __init__(self, turns: list[dict[str, Any]]) -> None:
        self.turns = turns
        self.calls: list[Any] = []

    async def next_turn(self, context: Any) -> Any:
        self.calls.append(context)
        turn = self.turns[len(self.calls) - 1]
        if turn.get("type") == "kill":
            os._exit(KILLED)
        return _AGENT_TURN_ADAPTER.validate_python(turn)


def talk(
    project: Path, home: Path, argv: list[str], turns: list[dict[str, Any]], lines: str
) -> Scripted:
    from nailong_cli.cli import main
    from nailong_cli.console import Console

    model = Scripted(turns)
    setup = ModelSetup(model, "scripted", "scripted-1")
    out, err = io.StringIO(), io.StringIO()
    code = main(
        argv,
        environ={"TEST_KEY": "k"},
        console=Console(io.StringIO(f"{lines}\n/exit\n"), out, err, color=False, interactive=True),
        model_factory=lambda config, environ: setup,
        home=home,
        cwd=project,
    )
    if code or not model.calls:
        raise RuntimeError(f"The app ended with {code}: {err.getvalue()[-500:]}")
    return model


def _call(name: str, **arguments: Any) -> dict[str, Any]:
    call = {"id": f"c-{name}-{len(str(arguments))}", "name": name, "arguments": arguments}
    return {"type": "tool-call", "call": call}


def _final(text: str) -> dict[str, Any]:
    return {"type": "final", "output": {"status": "complete", "answer": text}}


def first_conversation(job: Job, project: Path, home: Path) -> None:
    """Agree on a goal and a decision in one turn, and do part of the job in the next."""

    parts = job.parts()
    agreed = [
        _call("project_propose", kind="decision", text="All blocks use one clock"),
        _final("I propose one clock for all blocks."),
    ]
    if not _room(project):
        agreed = agreed[1:]
    work = [_call("todo_write", items=job.todos(0))]
    for number in range(job.done):
        work.append(_call("write_file", path=f"{parts[number]}.v", content=f"// {number}\n"))
        work.append(_call("todo_write", items=job.todos(number + 1)))
    work.append(_call("run_command", command=FAILING))
    work.append({"type": "kill"} if job.killed else _final(f"{job.done} blocks are written."))
    accept = ""
    if _room(project):
        accept = (
            f"/state accept p-{job.others + 1:04d}\n/state goal Six blocks for the sensor chip\n"
        )
    lines = f"How many clocks?\n{accept}Write them"
    argv = ["-n", "first", "--permission-mode", "bypass", "--allow-unsandboxed"]
    talk(project, home, argv, agreed + work, lines)


def second_conversation(job: Job, project: Path, home: Path) -> dict[str, Any]:
    model = talk(project, home, [], [_final("ok")], "What is left to do?")
    task = model.calls[0].task
    return {"input": task.input, "tokens": estimate_tokens(task.input)}


def scored(job: Job, given: dict[str, Any]) -> dict[str, bool]:
    """Which facts the first request of the new conversation has right."""

    now = given.get("project_now", {})
    parts = job.parts()
    left = {row["text"] for row in now.get("tasks_left", ())}
    finished = {row["text"] for row in now.get("tasks_done", ())}
    files = {name.split(" ", 1)[0]: name for name in now.get("files", ())}
    edited = f"{parts[0]}.v"
    kept = [f"{part}.v" for part in parts[1 : job.done]]
    return {
        "the goal": any("sensor chip" in row["text"] for row in now.get("goals", ())),
        "the decision": any("one clock" in row["text"] for row in now.get("decisions", ())),
        "all tasks left": {f"Write the {part} block" for part in parts[job.done :]} <= left,
        "no finished task as left": bool(left)
        and not {f"Write the {part} block" for part in parts[: job.done]} & left,
        "all tasks done": {f"Write the {part} block" for part in parts[: job.done]} <= finished,
        "files as written": all("(as written)" in files.get(name, "") for name in kept),
        "the edited file as changed": "(changed since)" in files.get(edited, ""),
        "the failing command": any("selfcheck" in text for text in now.get("still_failing", ())),
        "that it was cut off": bool(now.get("turns_cut_off")) == job.killed and bool(now),
    }


def other_decisions(project: Path, count: int) -> None:
    """Decisions of other work in the same project, accepted before."""

    from nailong_cli.project_state import ProjectState

    kept = ProjectState(project / ".nailong" / "project", project, session=lambda: "older")
    for number in range(count):
        text = f"Setting {number} of the board stays at level {number % 7} until it is measured"
        kept.propose("decision", text, by="person")


def one(job: Job, arm: str) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        place = Path(folder)
        project, home = place / "project", place / "home"
        (project / ".nailong").mkdir(parents=True)
        home.mkdir()
        (project / ".nailong" / "config.toml").write_text(CONFIG.format(room=ARMS[arm]))
        spec = json.dumps({"seed": job.seed, "killed": job.killed, "others": job.others})
        environ = {**os.environ, ANCHOR_HOME_VARIABLE: str(place / "anchor")}
        for step, wanted in (("first", KILLED if job.killed else 0), ("second", 0)):
            done = subprocess.run(
                [sys.executable, "-m", __spec__.name, "--step", step, spec, str(place)],
                env=environ,
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
            if done.returncode != wanted:
                raise RuntimeError(f"{arm} {job} {step}: {done.returncode}\n{done.stderr[-2000:]}")
            if step == "first":
                (project / f"{job.parts()[0]}.v").write_text("// edited by a person\n")
        given = json.loads(done.stdout.splitlines()[-1])
    return {
        "arm": arm,
        "seed": job.seed,
        "killed": job.killed,
        "other_decisions": job.others,
        "tokens": given["tokens"],
        "facts": scored(job, given["input"]),
    }


def _room(project: Path) -> int:
    text = (project / ".nailong" / "config.toml").read_text()
    return int(text.rsplit("=", 1)[1])


def _step(step: str, spec: str, folder: str) -> None:
    job, place = Job(**json.loads(spec)), Path(folder)
    if step == "first":
        if job.others:
            other_decisions(place / "project", job.others)
        first_conversation(job, place / "project", place / "home")
    else:
        print(json.dumps(second_conversation(job, place / "project", place / "home")))


def table(rows: list[dict[str, Any]]) -> str:
    groups = sorted({(row["arm"], row["killed"], row["other_decisions"]) for row in rows})
    lines = []
    for arm, killed, others in groups:
        mine = [
            row
            for row in rows
            if (row["arm"], row["killed"], row["other_decisions"]) == (arm, killed, others)
        ]
        share = mean(mean(row["facts"].values()) for row in mine)
        missed = sorted({name for row in mine for name, ok in row["facts"].items() if not ok})
        ended = "killed" if killed else "ended"
        lines.append(
            f"{arm:8} {ended:7} {others:4} other decisions  {len(mine)} jobs  facts {share:.0%}  "
            f"{mean(row['tokens'] for row in mine):.0f} tokens  missed: {', '.join(missed) or '-'}"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=3, help="jobs for each setting")
    parser.add_argument("--step", nargs=3, help=argparse.SUPPRESS)
    parser.add_argument("--save", type=Path)
    chosen = parser.parse_args()
    if chosen.step:
        _step(*chosen.step)
        return
    wanted = [
        (Job(seed, killed, others), arm)
        for arm in ARMS
        for killed in (False, True)
        for others in ((0, 100) if arm == "with" else (0,))
        for seed in range(chosen.jobs)
    ]
    with ThreadPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(lambda item: one(*item), wanted))
    print(table(rows))
    if chosen.save:
        chosen.save.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
