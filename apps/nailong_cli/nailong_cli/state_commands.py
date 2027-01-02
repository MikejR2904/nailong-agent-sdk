"""/state: where the project stands, and what a person says about it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.starter import WorkRecord, work_record

from .project_state import PERSON, ProjectState

if TYPE_CHECKING:
    from .state import ReplState

DECISIONS = {
    "accept": "accepted",
    "reject": "rejected",
    "reached": "reached",
    "drop": "dropped",
}
CLOSED = frozenset({"rejected", "reached", "replaced", "dropped", "settled", "completed"})
TITLES = (
    ("goal", "Goals"),
    ("decision", "Decisions"),
    ("question", "Open questions"),
    ("blocker", "Blockers"),
    ("task", "Tasks"),
)
LATEST_FILES = 12


def state_lines(kept: ProjectState, everything: bool = False) -> list[str]:
    lines = []
    entries = list(kept.entries().values())
    for kind, title in TITLES:
        rows = [row for row in entries if row["kind"] == kind]
        hidden = [row for row in rows if row["status"] in CLOSED | {"left out"}]
        rows = rows if everything else [row for row in rows if row not in hidden]
        if rows or hidden:
            more = f" ({len(hidden)} closed, /state all shows them)" if hidden else ""
            lines.append(title + ("" if everything else more))
        for row in rows:
            lines.append(f"  {row['id']} [{row['status']}] {row['text']}")
            lines += [f"    {text}" for text in _doubts(kept.get(row["id"]))]
    failing = kept.still_failing()
    if failing:
        lines += ["Commands that failed when they last ran", *(f"  {text}" for text in failing)]
    files = kept.files()
    if files:
        shown = list(files) if everything else list(files)[-LATEST_FILES:]
        left = len(files) - len(shown)
        lines.append(
            "Files written" + (f" (the last {len(shown)} of {len(files)})" if left else "")
        )
        lines += [f"  {path}: {kept.file_state(path, files[path])}" for path in shown]
    return lines or ["Nothing is known of this project yet. /state goal TEXT sets a goal."]


def entry_lines(kept: ProjectState, ident: str) -> list[str]:
    row = kept.get(ident)
    lines = [f"{row['id']} {row['kind']} [{row['status']}] {row['text']}"]
    for label, key in (("because", "because"), ("status because", "why"), ("replaces", "replaces")):
        if row[key]:
            lines.append(f"  {label}: {row[key]}")
    if row["files"]:
        lines.append(f"  rests on: {', '.join(row['files'])}")
    lines.append(f"  last said by: {row['by']}, {row['at'][:16]}, conversation {row['session']}")
    return [*lines, *(f"  {text}" for text in _doubts(row))]


def _doubts(row: dict[str, Any]) -> list[str]:
    found = []
    if changed := row.get("files_changed_since"):
        found.append(f"check it again, changed since: {', '.join(changed)}")
    if because := row.get("withdrawn_because"):
        found.append(f"what it came from was withdrawn: {because}")
    return found


def state_command(state: ReplState, arguments: list[str]) -> bool:
    kept, line = _kept(state), state.console.line
    verb, rest = (arguments[0], arguments[1:]) if arguments else ("", [])
    if not arguments or arguments == ["all"]:
        for text in state_lines(kept, everything=bool(arguments)):
            line(f"  {text}")
    elif verb in {"goal", "decide"} and rest:
        kind = "goal" if verb == "goal" else "decision"
        made = kept.propose(kind, " ".join(rest), by=PERSON)
        line(f"  {made['id']} is {made['status']}: {made['text']}")
    elif verb in {"question", "blocker"} and rest:
        made = kept.open_point(verb, " ".join(rest), by=PERSON)
        line(f"  {made['id']} is {made['status']}: {made['text']}")
    elif verb in {*DECISIONS, "done", "reopen"} and rest:
        _decide(state, kept, verb, rest[0], " ".join(rest[1:]))
    elif len(arguments) == 1:
        for text in entry_lines(kept, verb):
            line(f"  {text}")
    else:
        raise ValueError(f"Usage: {STATE_HELP['state'].split(':')[0]}")
    return True


def _decide(state: ReplState, kept: ProjectState, verb: str, ident: str, why: str) -> None:
    before = kept.get(ident)
    task = before["kind"] == "task"
    status = DECISIONS.get(verb) or {
        "done": "completed" if task else "settled",
        "reopen": "pending" if task else "open",
    }.get(verb, "")
    row = kept.decide(ident, status, why)
    state.console.line(f"  {row['id']} is {row['status']} now: {row['text']}")
    if status == "accepted":
        for text in _doubts(before):
            state.console.line(f"  You accepted it although: {text}")


def begin(state: ReplState) -> dict[str, Any]:
    """What the next turn is given of the project state. It first takes in what turns that were
    cut off had done."""

    kept = state.parts.project_state
    if kept is None or not kept.room:
        return {}
    kept.quietly(lambda: kept.catch_up(lambda run: _done_by(state.agent.services, run)))
    view = kept.view(state.asked)
    state.shown_of_state = view.idents
    return view.given


def _done_by(services: AgentRuntimeServices, run: str) -> WorkRecord:
    """What a turn had done when it was cut off: also the files its commands changed, which are
    otherwise declared only when a run ends."""

    work = work_record(services, run)
    files = dict.fromkeys(work.files)
    for event in services.telemetry.list_events(run, event_types=["tool.effects"]):
        files.update(dict.fromkeys(event.payload.get("recorded", ())))
        files.update(dict.fromkeys(f"{name} (deleted)" for name in event.payload["deleted"]))
    return replace(work, files=tuple(files))


def proposals_lines(state: ReplState) -> list[str]:
    """Goals and decisions the last turn proposed, for the person to decide about."""

    kept = state.parts.project_state
    if kept is None or state.last_answer is None:
        return []
    run = state.last_answer.result.task_id
    return [
        f"Proposed {row['kind']}: {row['text']}  (/state accept {row['id']} or "
        f"/state reject {row['id']})"
        for row in kept.entries().values()
        if row["status"] == "proposed" and row["run"] == run
    ]


def _kept(state: ReplState) -> ProjectState:
    if state.parts.project_state is None:
        raise ValueError("This session keeps no project state.")
    return state.parts.project_state


STATE_HELP = {
    "state": (
        "/state [all|ID|goal TEXT|decide TEXT|question TEXT|blocker TEXT|accept ID|reject ID WHY|"
        "reached ID|done ID|drop ID|reopen ID]: where the project stands over all conversations"
    )
}
STATE_COMMANDS: dict[str, Callable[..., bool]] = {"state": state_command}
