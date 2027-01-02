"""What was taken for granted: stated, tested, and followed when it turns out wrong.

An inquiry asks which of the causes named is real. It cannot find what nobody doubted. An
assumption is therefore kept as a claim that can fail: what would show that it is wrong, how much
work is lost if it is, and which work relies on it. It is settled by words of a tool result, or by
a person. When one breaks, every run that relied on it is marked as doubtful, with what was built
on those runs; what to do again is the person's decision.

Each has one of a few fixed kinds. Which kinds turn out wrong, and how often, is counted in the
person's own folder over all projects, without any of the text, because a new project has the same
kinds of assumptions even when its checks and its causes are new. How far such counts carry over
is itself learned, by foretelling each project from the others. A project's own counts weigh more
the more of them there are.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import datetime
from math import exp, log
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nailong_agent_sdk.developer_tools.assumption_match import containment, tokens
from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.starter import FunctionTool, tool

from .discoveries import LOCK_STALE_SECONDS, LOCK_WAIT_SECONDS
from .journal import Journal, JournalChanged
from .measured import (
    Bounds,
    Results,
    checked_bounds,
    fits_bounds,
    names_measure,
    only_one_reading,
    quoted,
    say_bounds,
)
from .ranking import rank
from .run_status import RunStatus, producing_run
from .storage import exclusive

if TYPE_CHECKING:
    from .events import EventLog

KINDS = {
    "units": "units, scales, number formats",
    "limits": "that the constraints and requirements given are complete and right",
    "tool": "how a tool behaves or what its output means",
    "check": "that a check or test measures what matters, in conditions like the real ones",
    "input": "that given data, files or results are right and up to date",
    "interface": "how two parts fit together",
    "environment": "versions, settings, and what is installed",
    "goal": "what the user wants",
    "cause": "that an earlier explanation or result still holds here",
    "other": "anything else",
}
MAX_TEXT = 500
MAX_ITEMS = 20
SAME = 0.8
TO_TEST = 3
RELATED = 3
USUAL_WEIGHT = 4.0
LEAST_MINUTES = 0.1
SHARES = (0.0, 0.25, 0.5, 0.75, 1.0)
UNSETTLED = frozenset({"open"})


class KindRecord:
    """How often each kind of assumption turned out wrong, here and in other projects."""

    def __init__(
        self, here: Iterable[tuple[str, bool]], elsewhere: Iterable[tuple[str, str, bool]]
    ) -> None:
        """``elsewhere`` names the project of each one first."""

        rows = list(elsewhere)
        self.here = _counted(here)
        self.elsewhere = _counted((kind, broke) for _, kind, broke in rows)
        self.carries_over = _carries_over(rows)

    def chance(self, kind: str) -> float:
        """How likely one of this kind is wrong. Other projects give what to expect at first."""

        expected = _expected(self.elsewhere, kind, self.carries_over)
        broke, settled = self.here[kind]
        return (broke + USUAL_WEIGHT * expected) / (settled + USUAL_WEIGHT)

    def worth(self, state: dict[str, Any]) -> float:
        """The minutes a test is likely to save, less what it takes."""

        return self.chance(state["kind"]) * state["rework_minutes"] - state["test_minutes"]

    def by_worth(self, states: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """Those worth a test, the one that saves most for its time first."""

        def rate(state: dict[str, Any]) -> float:
            lost = self.chance(state["kind"]) * state["rework_minutes"]
            return lost / (state["test_minutes"] + LEAST_MINUTES)

        good = [state for state in states if self.worth(state) > 0]
        return sorted(good, key=lambda state: (-rate(state), state["id"]))


class Assumptions:
    def __init__(
        self,
        directory: Path,
        everywhere: Path,
        *,
        project: Path | None = None,
        session: Callable[[], str | None] = lambda: None,
        status: RunStatus | None = None,
        events: EventLog | None = None,
        say: Callable[[str], None] = lambda text: None,
    ) -> None:
        self._directory = directory
        self._everywhere = everywhere
        self.journal = Journal(directory / "journal.jsonl", "assumptions")
        self.kinds_journal = Journal(everywhere / "journal.jsonl", "kinds of assumptions")
        self._root = project
        self._session = session
        self._status = status
        self._events = events
        self._say = say

    def state(
        self,
        text: str,
        kind: str,
        wrong_if: str,
        *,
        measure: str = "",
        holds_if: Bounds | None = None,
        rework_minutes: float,
        test_minutes: float,
        relied_on_by: Iterable[str] = (),
        found_by: str = "agent",
        quote: str = "",
    ) -> dict[str, Any]:
        """Write an assumption down, or add to one that says the same and is not settled."""

        if kind not in KINDS:
            raise ValueError(f'"{kind}" is not a kind; kinds: {", ".join(KINDS)}.')
        if rework_minutes <= 0 or test_minutes < 0:
            raise ValueError("rework_minutes must be above 0 and test_minutes 0 or more.")
        bounds = checked_bounds("holds_if", holds_if) if holds_if is not None else None
        if (bounds is None) != (not measure.strip()):
            raise ValueError("Give measure and holds_if together, or neither.")
        claim = _short("text", text)
        body = {
            "text": claim,
            "kind": kind,
            "wrong_if": _short("wrong_if", wrong_if),
            **({"measure": _short("measure", measure), "holds_if": bounds} if bounds else {}),
            "rework_minutes": float(rework_minutes),
            "test_minutes": float(test_minutes),
            "relied_on_by": _items(relied_on_by),
            "found_by": found_by,
            **({"quote": quote} if quote else {}),
        }
        with self._locked():
            states = self._states()
            same = self._same(claim, states.values())
            if same is None:
                ident = f"a-{len(states) + 1:04d}"
                self._write("stated", ident, **body)
        if same is not None:
            return {**self.rely(same["id"], relied_on_by), "already_stated_as": same["text"]}
        self._note(ident)
        self._emit("assumption.stated", ident)
        return self.brief(self.get(ident))

    def rely(self, ident: str, items: Iterable[str] = ()) -> dict[str, Any]:
        """Note that the run of now, and these files or items, build on an assumption."""

        found = _items(items)
        with self._locked():
            state = self.get(ident)
            if state["status"] == "broken":
                raise ValueError(f"{ident} was found wrong: {state['why']}. Do not build on it.")
            if state["status"] == "dropped":
                raise ValueError(f"{ident} was dropped as not an assumption: {state['why']}.")
            new = [item for item in found if item not in state["relied_on_by"]]
            if new or producing_run() not in state["runs"]:
                self._write("relied", ident, relied_on_by=new)
        self._note(ident)
        return self.brief(self.get(ident))

    def test(
        self,
        ident: str,
        value: str,
        quote: str,
        results: Results,
        seen: int = 0,
        holds: bool | None = None,
    ) -> dict[str, Any]:
        """Settle an assumption by a value that stands in a tool result. With ``holds_if`` the
        comparison decides; without it the agent's verdict counts, and is kept as a verdict."""

        state = self.get(ident)
        if state["status"] in {"broken", "dropped"}:
            raise ValueError(f"{ident} is {state['status']} already: {state['why']}.")
        read = quoted(value, quote, results, seen)
        bounds = state.get("holds_if")
        doubt = {}
        if bounds is not None:
            fits = {ident: fits_bounds(bounds, read.number, read.whole)}
            only_one_reading({ident: bounds}, fits, read)
            if fits[ident] is None:
                raise ValueError(
                    "The result says neither that it holds nor that it does not, in the words of "
                    f"holds_if ({say_bounds(bounds)}). Nothing was settled; test it another way."
                )
            holds = fits[ident]
            if not names_measure(state["measure"], read.words):
                doubt = {"check_this": f'The quote does not name "{state["measure"]}".'}
        elif holds is None:
            raise ValueError(f"{ident} has no holds_if, so say in holds whether it holds.")
        why = f"{state.get('measure', 'tested')}: {value.strip()[:MAX_TEXT]}"
        self._settle(
            ident,
            "held" if holds else "broken",
            why,
            by="comparison" if bounds is not None else "agent",
            quote=read.words[:MAX_TEXT],
            tool=read.tool,
        )
        now = self.get(ident)
        return {**self.brief(now), **doubt, **({} if holds else self.fallout(now))}

    def decide(self, ident: str, status: str, why: str = "") -> dict[str, Any]:
        """What a person says: it is ``broken``, ``held``, ``accepted`` untested, ``dropped`` as
        not an assumption, or ``open`` again."""

        self.get(ident)
        because = " ".join(why.split())[:MAX_TEXT] or "a person said so"
        self._settle(ident, status, because, "person")
        return self.get(ident)

    def fallout(self, state: dict[str, Any]) -> dict[str, Any]:
        """What is in doubt now, and what to do about it."""

        return {
            "rests_on_it": state["relied_on_by"],
            "runs_in_doubt": len(self._relying(state)),
            "next": (
                "This was taken for granted and is wrong. Tell the user what rests on it and what "
                "you would do again, and let them decide before you redo anything large. If you "
                "are looking for a cause, add what this makes possible with inquiry_revise."
            ),
        }

    def get(self, ident: str) -> dict[str, Any]:
        states = self._states()
        name = ident.removeprefix("assumption:")
        if name not in states:
            self.journal.require()
            raise ValueError(f'There is no assumption "{ident}"; ids: {sorted(states)}.')
        return states[name]

    def listing(self) -> list[dict[str, Any]]:
        return list(self._states().values())

    def record(self) -> KindRecord:
        """Accepted and dropped ones are left out: nobody knows whether those were right."""

        here = [
            (state["kind"], state["status"] == "broken")
            for state in self.listing()
            if state["status"] in {"held", "broken"}
        ]
        mine = self._projects()
        latest = {
            (line["project"], line["id"]): line
            for line in self.kinds_journal.read()
            if line["project"] not in mine
        }
        elsewhere = [
            (line["project"], line["kind"], line["status"] == "broken")
            for line in latest.values()
            if line["status"] in {"held", "broken"}
        ]
        return KindRecord(here, elsewhere)

    def untested_here(self) -> list[dict[str, Any]]:
        """Those this conversation stated or relied on and nobody has settled."""

        here = self._session()
        return [
            state
            for state in self.listing()
            if state["status"] in UNSETTLED and here in state["sessions"]
        ]

    def to_test(self) -> list[dict[str, Any]]:
        """Those of this conversation whose test is likely to save more than it takes."""

        record = self.record()
        return [
            {
                **self.brief(state),
                "chance_wrong": round(record.chance(state["kind"]), 2),
                "saves_minutes": round(record.worth(state), 1),
            }
            for state in record.by_worth(self.untested_here())[:TO_TEST]
        ]

    def related(self, query: str) -> list[dict[str, Any]]:
        """Assumptions of this project on a like subject that are untested or were wrong."""

        states = {
            state["id"]: state
            for state in self.listing()
            if state["status"] in UNSETTLED | {"broken"}
        }
        found = rank(query, {ident: state["text"] for ident, state in states.items()})
        return [self.brief(states[ident]) for ident, _ in found[:RELATED]]

    def questioned(self) -> dict[str, Any]:
        """What to ask when the causes named do not explain what was seen."""

        rows = self.to_test() or [self.brief(state) for state in self.untested_here()[:TO_TEST]]
        text = (
            "Ask what all your causes take for granted. Test these first."
            if rows
            else "Ask what all your causes take for granted: that the figure is measured right, "
            "that the file is the current one, that the limits given are complete, that the tool "
            "does what you think. Write down with assumption_state the one most likely wrong, "
            "and test it."
        )
        return {"taken_for_granted": {"do": text, **({"untested": rows} if rows else {})}}

    def doubtful(self) -> dict[str, str]:
        """The runs that relied on an assumption found wrong since."""

        found: dict[str, str] = {}
        for state in self.listing():
            if state["status"] == "broken":
                for run in self._relying(state):
                    found.setdefault(
                        run, f"assumption {state['id']} was wrong: {state['text']} ({state['why']})"
                    )
        return found

    def brief(self, state: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": state["id"],
            "assumption": state["text"],
            "kind": state["kind"],
            "status": state["status"],
            "wrong_if": state["wrong_if"],
            **(
                {"test": f"{state['measure']}: {say_bounds(state['holds_if'])}"}
                if "holds_if" in state
                else {}
            ),
            **({"because": state["why"]} if state["why"] else {}),
        }

    def tools(self, results: Results) -> list[FunctionTool]:
        seen: dict[str, int] = {}

        def assumption_state(
            text: str,
            kind: str,
            wrong_if: str,
            rework_minutes: float,
            test_minutes: float,
            measure: str = "",
            holds_if: dict[str, Any] | None = None,
            relied_on_by: list[str] | None = None,
        ) -> dict[str, Any]:
            """Write down something you take for granted and have not checked, when work would be
            lost if it were wrong. kind is one of: units, limits (that constraints are complete),
            tool (what a tool does or its output means), check (that a test measures what
            matters), input (that given data is right), interface, environment, goal (what the
            user wants), cause (that an earlier explanation still holds), other. wrong_if says
            what would show that it is wrong. measure names the figure or text that settles it and
            holds_if its bounds, {"at_least": n, "at_most": n} or {"text": exact words, "not_text":
            exact words}; leave both out only when nothing can be measured. rework_minutes is the
            work lost if it is wrong, test_minutes what a test takes. relied_on_by names files or
            items that build on it."""
            made = self.state(
                text,
                kind,
                wrong_if,
                measure=measure,
                holds_if=Bounds.model_validate(holds_if) if holds_if else None,
                rework_minutes=rework_minutes,
                test_minutes=test_minutes,
                relied_on_by=relied_on_by or [],
            )
            seen.setdefault(made["id"], results.count)
            chance = self.record().chance(self.get(made["id"])["kind"])
            return {**made, "chance_wrong": round(chance, 2)}

        def assumption_rely(id: str, relied_on_by: list[str] | None = None) -> dict[str, Any]:
            """Note that what you do now builds on an assumption written down before, with the
            files or items that do, so that they are found if it turns out wrong."""
            return self.rely(id, relied_on_by or [])

        def assumption_test(
            id: str, value: str, quote: str, holds: bool | None = None
        ) -> dict[str, Any]:
            """After a test, settle an assumption. value is the figure or text that came out and
            quote the words around it, copied from the tool result. The program compares it with
            holds_if; only an assumption without one needs your verdict in holds."""
            return self.test(id, value, quote, results, seen.get(id, 0), holds)

        return [tool(assumption_state), tool(assumption_rely), tool(assumption_test)]

    def _relying(self, state: dict[str, Any]) -> set[str]:
        runs = set(state["runs"])
        if self._status is not None:
            runs |= self._status.runs_with(f"assumption:{state['id']}", "used")
        return runs - state["tested_in"]

    def _same(self, text: str, states: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
        words = tokens(text)
        for state in states:
            other = tokens(state["text"])
            alike = containment(words, other) >= SAME and len(words & other) >= SAME * max(
                len(words), len(other)
            )
            if state["status"] not in {"broken", "dropped"} and alike:
                return state
        return None

    def _as_they_are(self, items: list[str]) -> dict[str, str]:
        """The digest of each item that is a file of the project, so that it can be told later
        whether the file was changed since."""

        if self._root is None:
            return {}
        root, found = self._root.resolve(), {}
        for item in items:
            path = (root / item).resolve()
            if path.is_relative_to(root) and path.is_file():
                found[path.relative_to(root).as_posix()] = sha256_hex(path.read_bytes())
        return found

    def _projects(self) -> list[str]:
        """The codes this project has gone by. A copy of it keeps the code."""

        return [event["id"] for event in self.journal.read() if event["event"] == "project"]

    def _settle(self, ident: str, status: str, why: str, by: str, **fields: Any) -> None:
        with self._locked():
            state = self.get(ident)
            if not (known := self._projects()):
                known = [uuid.uuid4().hex[:16]]
                self.journal.append({"event": "project", "id": known[0]})
            if status == "broken" and (files := self._as_they_are(state["relied_on_by"])):
                fields["files"] = files
            self._write("settled", ident, status=status, why=why, by=by, **fields)
        self._emit("assumption.settled", ident)
        line = {
            "event": "settled",
            "at": _now(),
            "project": known[0],
            "id": ident,
            "kind": state["kind"],
            "status": status,
        }
        try:
            with exclusive(
                self._everywhere / ".lock",
                wait=LOCK_WAIT_SECONDS,
                stale=LOCK_STALE_SECONDS,
                what="kinds of assumptions",
            ):
                self.kinds_journal.append(line)
        except (JournalChanged, OSError) as error:
            self._say(f"what {ident} teaches other projects was not kept: {error}")

    def _states(self) -> dict[str, dict[str, Any]]:
        states: dict[str, dict[str, Any]] = {}
        for event in self.journal.read():
            _follow(states, event)
        return states

    def _write(self, event: str, ident: str, **fields: Any) -> None:
        self.journal.append(
            {
                "event": event,
                "id": ident,
                "at": _now(),
                "session": self._session(),
                "run_id": producing_run(),
                **fields,
            }
        )

    def _note(self, ident: str) -> None:
        if self._status is not None:
            self._status.note_read((), used=[f"assumption:{ident}"])

    def _emit(self, kind: str, ident: str) -> None:
        if self._events is not None:
            self._events.emit(kind, {"id": ident})

    def _locked(self):
        return exclusive(
            self._directory / ".lock",
            wait=LOCK_WAIT_SECONDS,
            stale=LOCK_STALE_SECONDS,
            what="assumptions",
        )


def _follow(states: dict[str, dict[str, Any]], event: dict[str, Any]) -> None:
    ident = event["id"]
    if event["event"] == "stated":
        kept = {key: value for key, value in event.items() if key not in {"event", "session"}}
        states[ident] = {
            **kept,
            "relied_on_by": [],
            "status": "open",
            "why": "",
            "history": [],
            "runs": set(),
            "sessions": set(),
            "tested_in": set(),
        }
    if ident not in states:
        return
    state, run = states[ident], event.get("run_id")
    if event["event"] in {"stated", "relied"}:
        state["sessions"].add(event["session"])
        state["relied_on_by"] = [*state["relied_on_by"], *event["relied_on_by"]]
        state["runs"] |= {run} if run else set()
    elif event["event"] == "settled":
        state.update(status=event["status"], why=event["why"])
        state["history"].append(event)
        state["tested_in"] |= {run} if run else set()


def _expected(counts: defaultdict[str, list[int]], kind: str, carries_over: float) -> float:
    """The rate to expect of a kind in a new project: its own rate in the other projects as far as
    kinds carry over, and for the rest the rate of all kinds together."""

    broke = sum(row[0] for row in counts.values())
    settled = sum(row[1] for row in counts.values())
    usual = (broke + 1) / (settled + 3)
    broke, settled = counts[kind]
    own = (broke + USUAL_WEIGHT * usual) / (settled + USUAL_WEIGHT)
    return carries_over * own + (1 - carries_over) * usual


def _carries_over(rows: list[tuple[str, str, bool]]) -> float:
    """How far the rate of a kind in some projects foretells its rate in another, 0 to 1. Each
    project is foretold from the rest; with fewer than two projects it is one half."""

    fits = dict.fromkeys(SHARES, 0.0)
    for project in {name for name, _, _ in rows}:
        rest = _counted((kind, broke) for name, kind, broke in rows if name != project)
        if not rest:
            continue
        for kind, (broke, settled) in _counted(
            (kind, broke) for name, kind, broke in rows if name == project
        ).items():
            for share in SHARES:
                chance = _expected(rest, kind, share)
                fits[share] += broke * log(chance) + (settled - broke) * log(1 - chance)
    best = max(fits.values())
    weights = {share: exp(fit - best) for share, fit in fits.items()}
    return sum(share * weight for share, weight in weights.items()) / sum(weights.values())


def _counted(rows: Iterable[tuple[str, bool]]) -> defaultdict[str, list[int]]:
    found: defaultdict[str, list[int]] = defaultdict(lambda: [0, 0])
    for kind, broke in rows:
        found[kind][0] += broke
        found[kind][1] += 1
    return found


def _items(items: Iterable[str]) -> list[str]:
    found = list(dict.fromkeys(" ".join(item.split())[:200] for item in items if item.strip()))
    if len(found) > MAX_ITEMS:
        raise ValueError(f"relied_on_by takes at most {MAX_ITEMS} items, not {len(found)}.")
    return found


def _short(name: str, text: str) -> str:
    clean = " ".join(text.split())
    if not 1 <= len(clean) <= MAX_TEXT:
        raise ValueError(f"{name} must be 1 to {MAX_TEXT} characters; it has {len(clean)}.")
    return clean


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


__all__ = ["KINDS", "Assumptions", "KindRecord"]
