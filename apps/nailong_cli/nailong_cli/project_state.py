"""Where the project stands: one state that all its conversations share.

A conversation ends, is cut off or is left for another one. What was wanted, what was decided, what
is half done and what is still open then belongs to the project and not to that conversation. Each
of these is an entry in one sealed file, and every conversation begins with what is in it.

Most of it is taken from the records: the task list as it changes, the files a turn wrote with their
digests, how its commands ended and whether it ended at all. Goals and decisions are words, so the
agent can only propose them; they count once a person accepts them. An entry says when a file it
rests on was changed since, or when the result it came from was withdrawn.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.starter import FunctionTool, ToolEvent, WorkRecord, tool

from .discoveries import LOCK_STALE_SECONDS, LOCK_WAIT_SECONDS
from .hooks import EDIT_TOOL_NAMES
from .journal import Journal
from .post_edit import changed_files
from .project_view import ProjectView
from .ranking import rank
from .run_status import RunStatus, producing_run
from .storage import exclusive, pid_alive

if TYPE_CHECKING:
    from .assumptions import Assumptions
    from .discoveries import DiscoveryStore
    from .events import EventLog
    from .inquiry import Inquiries
    from .notes import NotesStore

AGREED = ("goal", "decision")
OPEN_POINTS = ("question", "blocker")
MAX_TEXT = 500
MAX_FILES = 10
FOUND = 12
PERSON = "person"
CUT_OFF = "cut off"
UNKNOWN = "?"
RUNNING = "running"
LEFT_OUT = "left out"
UNFINISHED = frozenset({"pending", "in_progress"})
DECISIONS = {
    "goal": frozenset({"accepted", "rejected", "reached", "dropped"}),
    "decision": frozenset({"accepted", "rejected", "dropped"}),
    "question": frozenset({"open", "settled", "dropped"}),
    "blocker": frozenset({"open", "settled", "dropped"}),
    "task": frozenset({"pending", "completed", "dropped"}),
}


class ProjectState:
    def __init__(
        self,
        directory: Path,
        project: Path,
        *,
        session: Callable[[], str | None] = lambda: None,
        status: RunStatus | None = None,
        doubtful: Callable[[], Mapping[str, str]] = dict,
        elsewhere: Callable[[], Mapping[str, list[str]]] = dict,
        events: EventLog | None = None,
        say: Callable[[str], None] = lambda text: None,
        room: int = 1_500,
    ) -> None:
        """``doubtful`` names runs that built on something found wrong, with why. ``elsewhere`` is
        what other stores hold open. ``room`` is how many tokens a turn is given of the state."""

        self._directory = directory
        self._root = project.resolve()
        self.journal = Journal(directory / "journal.jsonl", "project state")
        self._session = session
        self._status = status
        self._doubtful = doubtful
        self._elsewhere = elsewhere
        self._events = events
        self._say = say
        self.room = room
        self._turn: str | None = None
        self._known_files: dict[Path, tuple[tuple[int, int], str]] = {}
        self._read: tuple[tuple[int, int] | None, dict[str, Any], list[dict[str, Any]]] | None = (
            None
        )

    def propose(
        self,
        kind: str,
        text: str,
        because: str = "",
        files: Iterable[str] = (),
        replaces: str = "",
        by: str = "agent",
    ) -> dict[str, Any]:
        """Write down a goal or a decision. What a person writes counts at once."""

        if kind not in AGREED:
            raise ValueError(f'"{kind}" is not one of {", ".join(AGREED)}.')
        claim, why = _short("text", text), " ".join(because.split())[:MAX_TEXT]
        digests = self._digests(files)
        with self._locked():
            entries = self.entries()
            if replaces:
                old = self._entry(replaces, entries)
                if old["kind"] != kind or old["status"] != "accepted":
                    raise ValueError(
                        f"{replaces} is a {old['kind']} that is {old['status']}; only an accepted "
                        f"{kind} can be replaced by a {kind}."
                    )
            same = self._same(kind, claim, entries)
            if same is not None and same["status"] == "rejected" and by != PERSON:
                raise ValueError(
                    f"A person rejected this as {same['id']}: {same['why'] or 'no reason given'}. "
                    "Do not propose it again unless they ask."
                )
            if same is not None and same["status"] in {"proposed", "accepted"}:
                ident = same["id"]
                if by == PERSON and same["status"] == "proposed":
                    self._accept(ident, entries, "")
            else:
                ident = self._add(
                    entries,
                    kind,
                    claim,
                    "proposed",
                    because=why,
                    files=digests,
                    replaces=replaces,
                    by=by,
                )
                if by == PERSON:
                    self._accept(ident, self.entries(), "")
        self._emit(ident)
        return self.get(ident)

    def open_point(self, kind: str, text: str, by: str = "agent") -> dict[str, Any]:
        """Write down a question nobody has answered or something that blocks the work."""

        if kind not in OPEN_POINTS:
            raise ValueError(f'"{kind}" is not one of {", ".join(OPEN_POINTS)}.')
        claim = _short("text", text)
        with self._locked():
            entries = self.entries()
            same = self._same(kind, claim, entries)
            if same is None or same["status"] != "open":
                ident = self._add(entries, kind, claim, "open", by=by)
            else:
                ident = same["id"]
        self._emit(ident)
        return self.get(ident)

    def settle(self, ident: str, how: str) -> dict[str, Any]:
        """Close an open point or a task, in the agent's words."""

        why = _short("how", how)
        with self._locked():
            entry = self._entry(ident, self.entries())
            if entry["kind"] in AGREED:
                raise ValueError(f"{ident} is a {entry['kind']}; only a person decides about it.")
            status = "completed" if entry["kind"] == "task" else "settled"
            source = {"run": producing_run()} if entry["kind"] == "task" else {}
            self._change(entry["id"], status, why, "agent", **source)
        self._emit(entry["id"])
        return self.get(entry["id"])

    def decide(self, ident: str, status: str, why: str = "") -> dict[str, Any]:
        """What a person says about an entry."""

        because = " ".join(why.split())[:MAX_TEXT]
        with self._locked():
            entries = self.entries()
            entry = self._entry(ident, entries)
            if status not in DECISIONS[entry["kind"]]:
                allowed = ", ".join(sorted(DECISIONS[entry["kind"]]))
                raise ValueError(f"A {entry['kind']} can be {allowed}, not {status}.")
            if status == "accepted":
                self._accept(entry["id"], entries, because)
            else:
                vouched = {"run": None} if entry["kind"] == "task" else {}
                self._change(entry["id"], status, because, PERSON, **vouched)
        self._emit(entry["id"])
        return self.get(entry["id"])

    def tasks(self, todos: Iterable[Mapping[str, str]]) -> None:
        """Follow the task list of this conversation. A task is known by its words, so another
        conversation that lists it again goes on with it."""

        if not self.room:
            return
        here = self._session()
        with self._locked():
            entries = self.entries()
            known = {
                _key(entry["text"]): entry
                for entry in entries.values()
                if entry["kind"] == "task" and entry["status"] != "dropped"
            }
            listed = set()
            for todo in todos:
                text = " ".join(todo["content"].split())[:MAX_TEXT]
                listed.add(_key(text))
                old = known.get(_key(text))
                if old is None:
                    ident = self._add(self.entries(), "task", text, todo["status"])
                    known[_key(text)] = self.entries()[ident]
                elif old["status"] != todo["status"] or old["session"] != here:
                    self._change(old["id"], todo["status"], "", "agent", run=producing_run())
            for key, old in known.items():
                if key not in listed and old["session"] == here and old["status"] in UNFINISHED:
                    self._change(old["id"], LEFT_OUT, "a later list does not have it", "agent")

    def began(self, run_id: str, asked: str) -> None:
        """A turn starts. Without an end it counts as cut off when its program is gone."""

        self._turn = run_id
        with self._locked():
            self._write("began", run_id, asked=" ".join(asked.split())[:MAX_TEXT], pid=os.getpid())

    def after_tool(self, event: ToolEvent) -> None:
        """Keep a file as it was written at once, so that a turn that is cut off leaves it known."""

        if self._turn is None or event.tool not in EDIT_TOOL_NAMES:
            return
        if event.result is None or event.result.status != "succeeded":
            return
        turn, names = self._turn, changed_files(event)
        files = {name: digest for name in names if (digest := self._digest(name)) is not None}
        if files:
            self.quietly(lambda: self._keep_written(turn, files))

    def _keep_written(self, turn: str, files: dict[str, str]) -> None:
        with self._locked():
            self._write("wrote", turn, files=files)

    def ended(self, run_id: str, status: str, work: WorkRecord) -> None:
        """A turn is over. What it wrote is taken as it is now, unless the turn was cut off: then
        someone may have changed it since."""

        self._turn = None if self._turn == run_id else self._turn
        with self._locked():
            turn = next((turn for turn in self.turns() if turn["run"] == run_id), None)
            if turn is None or turn["status"] not in {RUNNING, CUT_OFF} or "work" in turn:
                return
            files: dict[str, str | None] = {}
            written = turn["files"] if status == CUT_OFF else {}
            for name in work.files:
                path = name.removesuffix(" (deleted)")
                now = UNKNOWN if status == CUT_OFF else self._digest(path) or ""
                files[path] = None if name != path else written.get(path, now)
            commands = [
                {"command": item.command, "exit_code": item.exit_code, "ended": item.ended}
                for item in work.commands
            ]
            self._write("ended", run_id, status=status, files=files, commands=commands)

    def catch_up(self, work_of: Callable[[str], WorkRecord]) -> list[str]:
        """Write down what turns that were cut off had done by then, and name those runs."""

        cut = [t["run"] for t in self.turns() if t["status"] == CUT_OFF and "work" not in t]
        for run_id in cut:
            self.ended(run_id, CUT_OFF, work_of(run_id))
        return cut

    def entries(self) -> dict[str, dict[str, Any]]:
        return self._load()[0]

    def turns(self) -> list[dict[str, Any]]:
        """The turns of all conversations, the oldest first. One that began and has no end is cut
        off once its conversation went on or its program is gone."""

        turns = [dict(turn) for turn in self._load()[1]]
        last = {turn["session"]: turn["run"] for turn in turns}
        for turn in turns:
            if turn["status"] == RUNNING and (
                last[turn["session"]] != turn["run"] or not pid_alive(turn["pid"])
            ):
                turn["status"] = CUT_OFF
        return turns

    def get(self, ident: str) -> dict[str, Any]:
        entry = self._entry(ident, self.entries())
        return {**entry, **self.doubt(entry)}

    def doubt(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        """Why an entry may not hold as it stands: a file changed, or its source was withdrawn."""

        found: dict[str, Any] = {}
        if changed := self._changed(entry.get("files") or {}):
            found["files_changed_since"] = changed
        if because := self.withdrawn(entry.get("run")):
            found["withdrawn_because"] = because
        return found

    def withdrawn(self, run_id: str | None) -> str | None:
        if not run_id:
            return None
        found = self._status.of(run_id) if self._status is not None else None
        return f"{found.label}: {found.reason}" if found else self._doubtful().get(run_id)

    def files(self) -> dict[str, dict[str, Any]]:
        """Each file a turn wrote, by its last writer, the last written last."""

        found: dict[str, dict[str, Any]] = {}
        for turn in self.turns():
            for path, digest in (turn.get("files") or {}).items():
                found.pop(path, None)
                found[path] = {"digest": digest, "run": turn["run"], "session": turn["session"]}
        return found

    def file_state(self, path: str, row: Mapping[str, Any]) -> str:
        if because := self.withdrawn(row["run"]):
            return f"from a result that was withdrawn ({because})"
        now = self._digest(path)
        if row["digest"] == UNKNOWN:
            return "written by a turn that was cut off; nothing says what it was then"
        if row["digest"] == "":
            return "as the record has it; it is not in the project folder"
        if row["digest"] is None:
            return "deleted" if now is None else "was deleted, is there again"
        if now is None:
            return "missing now"
        return "as written" if now == row["digest"] else "changed since"

    def still_failing(self) -> list[str]:
        """Commands whose last run in any conversation ended badly."""

        commands: dict[str, dict[str, Any]] = {}
        for turn in self.turns():
            for item in turn.get("commands") or ():
                commands.pop(item["command"], None)
                commands[item["command"]] = item
        merged = WorkRecord.of({"commands": list(commands.values())})
        return [str(item) for item in merged.failures()]

    def elsewhere(self) -> Mapping[str, list[str]]:
        return self._elsewhere()

    def view(self, about: str = "") -> ProjectView:
        return ProjectView.of(self, about, self.room)

    def agreed(self) -> str:
        """The goals and decisions that hold, for an agent that is not the main one."""

        rows = [entry for entry in self.entries().values() if entry["status"] == "accepted"]
        rows = [row for row in rows if not self.withdrawn(row["run"])][-FOUND:]
        lines = [f"- {row['kind']}: {row['text']}" for row in rows]
        return "Agreed with the user for this project:\n" + "\n".join(lines) if lines else ""

    def lookup(self, query: str = "", ident: str = "") -> dict[str, Any]:
        if ident:
            return {"entry": shown(self.get(ident), self.withdrawn)}
        entries = self.entries()
        if query.strip():
            texts = {name: f"{row['text']} {row['because']}" for name, row in entries.items()}
            names = [name for name, _ in rank(query, texts)]
            paths = list(self.files())
            files = [name for name, _ in rank(query, {path: path for path in paths})][:FOUND]
        else:
            names, files = list(reversed(entries)), list(reversed(self.files()))[:FOUND]
        rows = self.files()
        return {
            "entries": [shown(self.get(name), self.withdrawn) for name in names[:FOUND]],
            "more_entries": max(0, len(names) - FOUND),
            "files": {path: self.file_state(path, rows[path]) for path in files},
        }

    def tools(self, *, changing: bool = True) -> list[FunctionTool]:
        def project_state_read(query: str = "", id: str = "") -> dict[str, Any]:
            """Look up the state of this project over all conversations: goals, decisions, open
            questions, blockers, tasks and the files written. Give words to search for, or an id;
            with neither the newest entries come."""
            found = self.lookup(query, id)
            rows = [found["entry"]] if id else found["entries"]
            self.note_shown(producing_run(), [row["id"] for row in rows])
            return found

        def project_propose(
            kind: str,
            text: str,
            because: str = "",
            files: list[str] | None = None,
            replaces: str = "",
        ) -> dict[str, Any]:
            """Propose a goal of the project or a decision that later work must follow, in one
            sentence. kind is goal or decision. because gives the reason, files the project files
            it rests on, replaces the id of an accepted one it takes the place of. It counts only
            when the user accepts it; until then treat it as open."""
            made = self.propose(kind, text, because, files or [], replaces)
            return shown(made, self.withdrawn)

        def project_open(kind: str, text: str) -> dict[str, Any]:
            """Write down what is open for the project beyond this conversation. kind is question
            (nobody has answered it) or blocker (work cannot go on until it is solved)."""
            return shown(self.open_point(kind, text), self.withdrawn)

        def project_settle(id: str, how: str) -> dict[str, Any]:
            """Close a question, a blocker or a task of the project by its id, saying what settled
            it. Goals and decisions are for the user to close."""
            return shown(self.settle(id, how), self.withdrawn)

        reading = [tool(project_state_read, read_only=True)]
        if not changing:
            return reading
        return [*reading, tool(project_propose), tool(project_open), tool(project_settle)]

    def note_shown(self, run_id: str | None, idents: Iterable[str]) -> None:
        """Note that a run was given entries, so that a withdrawal of their source reaches it."""

        if self._status is None:
            return
        entries = self.entries()
        names = [name for name in idents if name in entries and entries[name]["kind"] != "task"]
        self._status.note_given(
            run_id,
            [entries[name]["run"] for name in names],
            shown=[f"state:{name}" for name in names],
        )

    def quietly(self, action: Callable[[], Any]) -> None:
        """Keep a record beside the work: when it fails the work goes on and the user hears it."""

        try:
            action()
        except (ValueError, OSError) as error:
            self._say(f"The project state was not updated: {error}")

    def _accept(self, ident: str, entries: dict[str, dict[str, Any]], why: str) -> None:
        entry = entries[ident]
        now = {path: self._digest(path) for path in entry["files"]}
        vouched = {"run": None} if self.withdrawn(entry["run"]) else {}
        self._change(ident, "accepted", why, PERSON, files=now, **vouched)
        old = entry["replaces"]
        if old and entries[old]["status"] == "accepted":
            self._change(old, "replaced", f"by {ident}", PERSON)

    def _same(
        self, kind: str, text: str, entries: dict[str, dict[str, Any]]
    ) -> dict[str, Any] | None:
        alike = [
            entry
            for entry in entries.values()
            if entry["kind"] == kind and _key(entry["text"]) == _key(text)
        ]
        return alike[-1] if alike else None

    def _add(
        self,
        entries: dict[str, dict[str, Any]],
        kind: str,
        text: str,
        status: str,
        *,
        because: str = "",
        files: Mapping[str, str | None] | None = None,
        replaces: str = "",
        by: str = "agent",
    ) -> str:
        ident = f"p-{len(entries) + 1:04d}"
        self._write(
            "added",
            ident,
            kind=kind,
            text=text,
            status=status,
            because=because,
            files=dict(files or {}),
            replaces=replaces,
            by=by,
            run=producing_run(),
        )
        return ident

    def _change(self, ident: str, status: str, why: str, by: str, **fields: Any) -> None:
        self._write("changed", ident, status=status, why=why, by=by, **fields)

    def _write(self, event: str, ident: str, **fields: Any) -> None:
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        head = {"event": event, "id": ident, "at": now, "session": self._session()}
        self.journal.append({**head, **fields})

    def _entry(self, ident: str, entries: dict[str, dict[str, Any]]) -> dict[str, Any]:
        name = ident.removeprefix("state:")
        if name not in entries:
            self.journal.require()
            last = f"the last is p-{len(entries):04d}" if entries else "there are none yet"
            raise ValueError(f'The project state has no entry "{ident}"; {last}.')
        return entries[name]

    def _load(self) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
        path = self.journal.path
        stat = path.stat() if path.is_file() else None
        mark = None if stat is None else (stat.st_mtime_ns, stat.st_size)
        if self._read is None or self._read[0] != mark:
            self._read = (mark, *_followed(self.journal.read()))
        return self._read[1], self._read[2]

    def _digests(self, files: Iterable[str]) -> dict[str, str | None]:
        names = list(dict.fromkeys(files))
        if len(names) > MAX_FILES:
            raise ValueError(f"files takes at most {MAX_FILES} names, not {len(names)}.")
        found = {name: self._digest(name) for name in names}
        if missing := [name for name, digest in found.items() if digest is None]:
            raise ValueError(f"Not a file of this project: {', '.join(missing)}.")
        return found

    def _digest(self, name: str) -> str | None:
        path = (self._root / name).resolve()
        if not path.is_relative_to(self._root) or not path.is_file():
            return None
        stat = path.stat()
        mark = (stat.st_mtime_ns, stat.st_size)
        if self._known_files.get(path, (None, ""))[0] != mark:
            self._known_files[path] = (mark, sha256_hex(path.read_bytes()))
        return self._known_files[path][1]

    def _changed(self, files: Mapping[str, str | None]) -> list[str]:
        return [name for name, digest in files.items() if self._digest(name) != digest]

    def _emit(self, ident: str) -> None:
        if self._events is not None:
            self._events.emit("state.changed", {"id": ident})

    def _locked(self):
        return exclusive(
            self._directory / ".lock",
            wait=LOCK_WAIT_SECONDS,
            stale=LOCK_STALE_SECONDS,
            what="project state",
        )


def open_elsewhere(
    inquiries: Inquiries, assumptions: Assumptions, discoveries: DiscoveryStore, notes: NotesStore
) -> dict[str, list[str]]:
    """What the other stores hold open, apart from what this conversation is given anyway."""

    mine = {item["id"] for item in inquiries.now()}
    here = {item["id"] for item in assumptions.untested_here()}
    return {
        "inquiry not finished": [
            f"{item['id']} {item['goal']}"
            for item in inquiries.listing()
            if item["status"] == "open" and item["id"] not in mine
        ],
        "assumption nobody tested": [
            f"{item['id']} {item['text']}"
            for item in assumptions.listing()
            if item["status"] == "open" and item["id"] not in here
        ],
        "finding the user has not decided about": [
            f"{row['id']} {row['topic']}"
            for row in discoveries.listing("all")
            if row["status"] == "proposed"
        ],
        "note (notes_read)": notes.titles(),
    }


def shown(
    entry: Mapping[str, Any], withdrawn: Callable[[str | None], str | None]
) -> dict[str, Any]:
    """An entry as an agent reads it."""

    because = entry.get("withdrawn_because") or withdrawn(entry["run"])
    text = entry["text"]
    row = {
        "id": entry["id"],
        "kind": entry["kind"],
        "text": f"DO NOT RELY ON THIS ({because}): {text}" if because else text,
        "status": entry["status"],
    }
    if entry["because"]:
        row["because"] = entry["because"]
    if entry["why"]:
        row["status_because"] = entry["why"]
    if changed := entry.get("files_changed_since"):
        row["check_again"] = f"changed since it was written: {', '.join(changed)}"
    return row


def _followed(
    events: Iterable[Mapping[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    entries: dict[str, dict[str, Any]] = {}
    turns: dict[str, dict[str, Any]] = {}
    for event in events:
        name, what = event["id"], event["event"]
        if what == "added":
            entries[name] = {**{k: v for k, v in event.items() if k != "event"}, "why": ""}
        elif what == "changed" and name in entries:
            entries[name].update({k: v for k, v in event.items() if k not in {"event", "id"}})
        elif what == "began":
            turns[name] = {
                "run": name,
                "session": event["session"],
                "asked": event["asked"],
                "at": event["at"],
                "pid": event["pid"],
                "status": RUNNING,
                "files": {},
            }
        elif what == "wrote" and name in turns:
            turns[name]["files"] = {**turns[name]["files"], **event["files"]}
        elif what == "ended" and name in turns:
            turns[name].update(
                status=event["status"],
                files={**turns[name]["files"], **event["files"]},
                commands=event["commands"],
                work=True,
            )
    return entries, list(turns.values())


def _key(text: str) -> str:
    return " ".join(text.split()).casefold().rstrip(".")


def _short(name: str, text: str) -> str:
    clean = " ".join(text.split())
    if not 1 <= len(clean) <= MAX_TEXT:
        raise ValueError(f"{name} must be 1 to {MAX_TEXT} characters; it has {len(clean)}.")
    return clean


__all__ = [
    "AGREED",
    "CUT_OFF",
    "OPEN_POINTS",
    "PERSON",
    "ProjectState",
    "open_elsewhere",
    "shown",
]
