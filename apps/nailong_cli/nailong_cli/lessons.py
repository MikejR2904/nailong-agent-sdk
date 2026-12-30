"""General lessons drawn from several past cases, which a person accepts and later cases can upset.

A note says what one turn came down to. A lesson says what several have in common: the cause behind
them, how to recognise it, what to do and where it stops being true. The agent proposes one and
must name at least two turns that show it, each with the turn's own words. A person accepts it.
From then on a search of past work shows it before the cases. When it is used, the agent reports
whether it held; one failure marks it as disputed, with the case, so that it is narrowed and not
repeated. A lesson can also say for which values it was tested: a failure outside them marks a
limit and does not upset it. When the result of a supporting turn is withdrawn, so is the lesson.
An error that a check found can support a lesson too, for as long as the record says it was one.
One error is enough when replays proved its cause; the lesson then says that it was seen once. A
lesson can be tried on the failure it came from, before or after a person accepts it.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from nailong_agent_sdk.developer_tools.lineage_records import MEMORY_REF
from nailong_agent_sdk.starter import FunctionTool, tool
from nailong_agent_sdk.starter.sessions import runs_of
from pydantic import BaseModel, Field

from .discoveries import LOCK_STALE_SECONDS, LOCK_WAIT_SECONDS, _words
from .past_errors import PastErrors
from .ranking import rank
from .recall import Recall
from .run_status import producing_run
from .storage import append_durably, exclusive

MIN_CASES = 2
MAX_CASES = 8
MIN_QUOTE_CHARS = 12
MAX_QUOTE_CHARS = 300
MAX_FIELD_CHARS = 600
SHOWN_CHARS = 3_000
_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?")
FIELDS = ("cause", "signs", "do", "limits")


class Case(BaseModel):
    turn: int = Field(default=0, description="Its number; 0 when the case is an error.")
    session: str = Field(default="", description="Empty for the conversation of now.")
    error: str = Field(default="", description="The id of an error found before, or empty.")
    quote: str = Field(description="Words of that turn or error, copied exactly, that show it.")


class Tested(BaseModel):
    name: str = Field(description="The quantity a new case can be compared by, such as loads.")
    unit: str = ""
    low: float = Field(description="The lowest value in the cases that the lesson held for.")
    high: float = Field(description="The highest value in the cases that the lesson held for.")


class LessonDraft(BaseModel):
    cause: str = Field(description="The underlying cause, in general terms.")
    signs: str = Field(description="What can be seen beforehand that tells this cause from others.")
    do: str = Field(description="What to do about it, and what does not help.")
    limits: str = Field(description="When this does not hold, or what was not tried yet.")
    cases: list[Case] = Field(description="At least two different turns that show it.")
    tested: list[Tested] = Field(
        default_factory=list,
        description="For each figure in signs, the range the cases cover; both ends stand in them.",
    )


class Lessons:
    def __init__(self, directory: Path, recall: Recall) -> None:
        self._directory = directory
        self._recall = recall
        self.errors: PastErrors | None = None

    def propose(self, draft: LessonDraft, by: str = "main") -> dict[str, Any]:
        body = {name: " ".join(getattr(draft, name).split()) for name in FIELDS}
        for name, text in body.items():
            if not 1 <= len(text) <= MAX_FIELD_CHARS:
                raise ValueError(
                    f"{name} must be 1 to {MAX_FIELD_CHARS} characters; it has {len(text)}."
                )
        cases = self._cases(draft.cases)
        tested = self._ranges(draft.tested, cases)
        with self._locked():
            states = self._states()
            for state in states.values():
                if state["status"] in {"proposed", "accepted"} and all(
                    _words(state[name]) == _words(body[name]) for name in FIELDS
                ):
                    return {"id": state["id"], "duplicate": True, "status": state["status"]}
            ident = f"l-{len(states) + 1:04d}"
            self._write("proposed", ident, by=by, **body, cases=cases, tested=tested)
        return {"id": ident, "status": "proposed", "waits_for": "a person to accept it"}

    def accept(self, ident: str, note: str = "", replaces: str = "") -> dict[str, Any]:
        with self._locked():
            state = self.get(ident)
            if state["status"] == "accepted":
                raise ValueError(f"Lesson {ident} is already accepted.")
            if state["status"] != "proposed":
                raise ValueError(f"Lesson {ident} is {state['status']}, not proposed.")
            if replaces:
                self.get(replaces)
            self._write("accepted", ident, note=note[:300])
            if replaces:
                self._write("replaced", replaces, by_id=ident)
        return self.get(ident)

    def reject(self, ident: str, reason: str = "") -> dict[str, Any]:
        with self._locked():
            self.get(ident)
            self._write("rejected", ident, reason=reason[:300])
        return self.get(ident)

    def used(self, ident: str) -> None:
        """Note that the run of now builds on a lesson, so that it can be found if it is wrong."""

        if self._recall.status is not None:
            runs = [run for case in self.get(ident)["cases"] for run in case["runs"]]
            self._recall.status.note_read(runs, used=[f"lesson:{ident}"])

    def built_on(self, ident: str) -> set[str]:
        return self._runs(ident, "used")

    def shown_to(self, ident: str) -> set[str]:
        return self._runs(ident, "shown")

    def _runs(self, ident: str, how: str) -> set[str]:
        status = self._recall.status
        return set() if status is None else status.runs_with(f"lesson:{ident}", how)

    def doubtful(self) -> dict[str, str]:
        """The runs that built on a lesson found wrong since and did not test it themselves."""

        found: dict[str, str] = {}
        for state in self._states().values():
            failed = next((item["what"] for item in state["outcomes"] if _upsets(item)), None)
            why = {
                "rejected": state.get("why") or "a person rejected it",
                "withdrawn": state.get("withdrawn_because"),
            }.get(state["status"], failed)
            if why is None:
                continue
            tested = {run for item in state["outcomes"] for run in _runs_in(item)}
            for run in self.built_on(state["id"]) - tested:
                found.setdefault(run, f"lesson {state['id']} was found wrong: {why}")
        return found

    def outcome(
        self,
        ident: str,
        held: bool,
        what: str,
        runs: list[str] | None = None,
        values: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Record that a lesson was used and whether it was right this time. ``runs`` are the runs
        that worked on the test, when more than the run of now did. ``values`` are the figures of
        this case for the quantities the lesson was tested on."""

        text = " ".join(what.split())
        if not text:
            raise ValueError("Say in what which case it was and what happened.")
        with self._locked():
            state = self.get(ident)
            if state["status"] not in {"accepted", "disputed"}:
                raise ValueError(f"Lesson {ident} is {state['status']}; only accepted ones count.")
            run = producing_run()
            if run is not None and any(item.get("run_id") == run for item in state["outcomes"]):
                raise ValueError(f"This run already reported on {ident}.")
            extra: dict[str, Any] = {} if run is None else {"run_id": run}
            if runs:
                extra["runs"] = runs
            if values:
                extra["values"] = _named(values)
            self._write("held" if held else "failed", ident, what=text[:300], **extra)
        self.used(ident)
        return _brief(self.get(ident))

    def compare(self, ident: str, values: dict[str, float] | None) -> list[str]:
        """Where a case lies outside what a lesson was tested on. ``values`` must be given for a
        lesson that has a tested range, though it may leave out what the case does not say."""

        ranges = self.get(ident)["tested"]
        if ranges and values is None:
            raise ValueError(
                f"Lesson {ident} was tested for {_say(ranges)}. Give values for this case, such as "
                f'{{"{next(iter(ranges))}": number}}, or {{}} when the case does not say.'
            )
        unknown = [name for name in ranges if name not in _named(values or {})]
        notes = [f"{text}: untested there, not false" for text in _outside(ranges, values or {})]
        if unknown:
            notes.append(f"{', '.join(unknown)} not given, so the tested range was not checked")
        return notes

    def get(self, ident: str) -> dict[str, Any]:
        ident = ident.removeprefix("lesson:")
        states = self._states()
        if ident not in states:
            raise ValueError(f'There is no lesson "{ident}"; ids: {sorted(states)}.')
        return states[ident]

    def listing(self) -> list[dict[str, Any]]:
        return list(self._states().values())

    def search(self, query: str, room: int = SHOWN_CHARS) -> list[dict[str, Any]]:
        """The accepted lessons, those that share words with the query first and the others while
        there is room: a new case with the same cause may be described in other words. A disputed
        one comes with the case it failed on."""

        usable = {
            state["id"]: state
            for state in self._states().values()
            if state["status"] in {"accepted", "disputed"}
        }
        texts = {ident: " ".join(state[name] for name in FIELDS) for ident, state in usable.items()}
        fitting = [ident for ident, _ in rank(query, texts)]
        found: list[dict[str, Any]] = []
        for ident in [*fitting, *(ident for ident in usable if ident not in fitting)]:
            brief = {MEMORY_REF: f"lesson:{ident}", **_brief(usable[ident])}
            room -= len(json.dumps(brief))
            if room < 0 and found:
                break
            found.append(brief)
        return found

    def tools(self) -> list[FunctionTool]:
        def lesson_propose(
            cause: str,
            signs: str,
            do: str,
            limits: str,
            cases: list[dict[str, Any]],
            tested: list[dict[str, Any]] | None = None,
        ) -> dict[str, Any]:
            """Propose a general lesson when two or more past turns turn out to have the same
            underlying cause. cases is a list of {"session": name or "" for this conversation,
            "turn": number, "quote": exact words of that turn}, or {"error": id, "quote": its
            words} for a result that was found wrong. When signs names a figure, give in tested
            the values your cases cover, as {"name": "loads", "unit": "", "low": number, "high":
            number}; both numbers must stand in the cases. A person decides on it."""
            return self.propose(
                LessonDraft(
                    cause=cause,
                    signs=signs,
                    do=do,
                    limits=limits,
                    cases=[Case.model_validate(item) for item in cases],
                    tested=[Tested.model_validate(item) for item in tested or []],
                )
            )

        def lesson_outcome(
            id: str, held: bool, what: str, values: dict[str, float] | None = None
        ) -> dict[str, Any]:
            """After you used a lesson, report whether it held. what names the case and what
            happened. values are this case's figures for the quantities in the lesson's tested
            range. A failure inside the range makes the lesson disputed; one outside it marks
            where the lesson stops."""
            self.compare(id, values)
            return self.outcome(id.removeprefix("lesson:"), held, what, values=values)

        return [tool(lesson_propose), tool(lesson_outcome)]

    def _cases(self, cases: list[Case]) -> list[dict[str, Any]]:
        checked: dict[tuple[str, str], dict[str, Any]] = {}
        plans: list[str] = []
        answers: list[str] = []
        for case in cases:
            if case.error:
                plan, found = self._error_case(case)
                checked["error", plan] = found
                plans.append(plan)
                continue
            session, turn = self._recall.turn(case.turn, case.session)
            quote = _quote(case, f"turn {case.turn}")
            if _words(quote) not in _words(f"{turn['prompt']}\n{turn['answer']}"):
                raise ValueError(
                    f'The quote is not in turn {case.turn} of "{session}"; copy its own words.'
                )
            withdrawn = self._recall.withdrawn(list(runs_of(turn)))
            if withdrawn is not None:
                raise ValueError(
                    f'Turn {case.turn} of "{session}" cannot support a lesson: {withdrawn}.'
                )
            key = (str(turn["prompt"]), str(turn["answer"]))
            if key not in checked:
                answers.append(key[1])
            checked[key] = {
                "session": session,
                "turn": case.turn,
                "quote": quote,
                "hash": turn["hash"],
                "runs": list(runs_of(turn)),
            }
        same = sum(any(plan in answer for plan in plans) for answer in answers)
        proven = any(self._proven(case.error) for case in cases if case.error)
        if not (1 if proven else MIN_CASES) <= len(checked) - same <= MAX_CASES:
            raise ValueError(
                f"A lesson needs {MIN_CASES} to {MAX_CASES} different turns or errors that "
                f"show it; got {len(checked) - same}. One case is a finding, not a lesson, unless "
                "it is an error whose cause /causes proved."
            )
        return list(checked.values())

    def _proven(self, error: str) -> bool:
        return self.errors is not None and bool(self.errors.get(error).get("decided_by"))

    def tried(self, ident: str, error: str, verdict: str, summary: str) -> dict[str, Any]:
        """Keep what doing a failed task again with this lesson and without it showed."""

        with self._locked():
            state = self.get(ident)
            self._write("tried", state["id"], error=error, verdict=verdict, summary=summary)
        return self.get(ident)

    def _error_case(self, case: Case) -> tuple[str, dict[str, Any]]:
        if self.errors is None:
            raise ValueError("This session keeps no errors; quote a turn.")
        found = self.errors.get(case.error)
        quote = _quote(case, f"error {case.error}")
        if _words(quote) not in _words(self.errors.text(found)):
            raise ValueError(f"The quote is not in error {case.error}; copy its own words.")
        if found["taken_back"]:
            raise ValueError(f"Error {case.error} was taken back: the result was right.")
        body = {"session": "", "turn": 0, "error": case.error, "quote": quote, "runs": []}
        return found["plan"], body

    def _ranges(self, tested: list[Tested], cases: list[dict[str, Any]]) -> dict[str, Any]:
        texts = [self._text(case) for case in cases]
        numbers = {abs(float(item.replace(",", ""))) for t in texts for item in _FIGURE.findall(t)}
        found: dict[str, Any] = {}
        for item in tested:
            name = " ".join(item.name.split()).casefold()
            if not name:
                raise ValueError("A tested range needs a name, such as loads.")
            if item.low > item.high:
                raise ValueError(f"The tested range of {name} has low {item.low:g} above high.")
            for end in (item.low, item.high):
                if abs(end) not in numbers:
                    raise ValueError(
                        f"The tested range of {name} ends at {end:g}, which none of the cases "
                        "holds; give only values they tested."
                    )
            found[name] = {"unit": item.unit.strip(), "low": item.low, "high": item.high}
        return found

    def _text(self, case: dict[str, Any]) -> str:
        if case.get("error") and self.errors is not None:
            return self.errors.text(self.errors.get(case["error"]))
        _, turn = self._recall.turn(case["turn"], case["session"])
        return f"{turn['prompt']}\n{turn['answer']}"

    def _why_not(self, case: dict[str, Any]) -> str | None:
        """Why a case no longer supports its lesson, or None."""

        if not case.get("error"):
            return self._recall.withdrawn(case["runs"])
        if self.errors is not None and self.errors.get(case["error"])["taken_back"]:
            return f"{case['error']} was no error after all"
        return None

    def _states(self) -> dict[str, dict[str, Any]]:
        states: dict[str, dict[str, Any]] = {}
        for event in self._events():
            kind, ident = event["event"], event["id"]
            if kind == "proposed":
                states[ident] = {"tested": {}, **event, "status": "proposed", "outcomes": []}
                states[ident]["trials"] = []
                del states[ident]["event"]
                continue
            state = states[ident]
            if kind in {"held", "failed"}:
                state["outcomes"].append({**event, "held": kind == "held"})
            elif kind == "tried":
                state["trials"].append(event)
            else:
                state["status"] = kind
                state["why"] = event.get("reason", "")
        for state in states.values():
            _settle_ranges(state)
            if state["status"] not in {"proposed", "accepted"}:
                continue
            reasons = [why for case in state["cases"] if (why := self._why_not(case))]
            if reasons:
                state["status"], state["withdrawn_because"] = "withdrawn", reasons[0]
            elif state["status"] == "accepted" and any(map(_upsets, state["outcomes"])):
                state["status"] = "disputed"
        return states

    def _events(self) -> list[dict[str, Any]]:
        path = self._directory / "journal.jsonl"
        if not path.is_file():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        events = []
        for number, line in enumerate(lines, 1):
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                if number < len(lines):
                    raise ValueError(f"Line {number} of {path} is not JSON; repair it.") from None
        return events

    def _write(self, kind: str, ident: str, **fields: Any) -> None:
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        line = {"event": kind, "id": ident, "at": stamp, **fields}
        append_durably(self._directory / "journal.jsonl", json.dumps(line, separators=(",", ":")))

    def _locked(self):
        self._directory.mkdir(parents=True, exist_ok=True)
        return exclusive(
            self._directory / ".lock",
            wait=LOCK_WAIT_SECONDS,
            stale=LOCK_STALE_SECONDS,
            what="lessons",
        )


def tested_line(state: dict[str, Any]) -> str:
    return _say(state["tested"])


def where(case: dict[str, Any]) -> str:
    return (
        f"error {case['error']}" if case.get("error") else f"{case['session']} turn {case['turn']}"
    )


def _quote(case: Case, source: str) -> str:
    quote = " ".join(case.quote.split())
    if not MIN_QUOTE_CHARS <= len(quote) <= MAX_QUOTE_CHARS:
        raise ValueError(
            f"The quote from {source} must be {MIN_QUOTE_CHARS} to {MAX_QUOTE_CHARS} characters; "
            f"it has {len(quote)}."
        )
    return quote


def _settle_ranges(state: dict[str, Any]) -> None:
    """Widen the tested range by the cases the lesson held for, then say of each failure whether
    it lies outside. A failure between two values that held lies inside."""

    ranges = {name: dict(item) for name, item in state["tested"].items()}
    for item in state["outcomes"]:
        for name, value in item.get("values", {}).items() if item["held"] else ():
            if name in ranges:
                ranges[name]["low"] = min(ranges[name]["low"], value)
                ranges[name]["high"] = max(ranges[name]["high"], value)
    state["tested"] = ranges
    for item in state["outcomes"]:
        item["outside"] = [] if item["held"] else _outside(ranges, item.get("values", {}))


def _upsets(outcome: dict[str, Any]) -> bool:
    return not outcome["held"] and not outcome["outside"]


def _named(values: dict[str, float]) -> dict[str, float]:
    return {" ".join(name.split()).casefold(): float(value) for name, value in values.items()}


def _outside(ranges: dict[str, Any], values: dict[str, float]) -> list[str]:
    return [
        f"{name} {value:g} is {'below' if value < item['low'] else 'above'} the tested "
        f"{item['low']:g} to {item['high']:g}"
        for name, value in _named(values).items()
        if (item := ranges.get(name)) and not item["low"] <= value <= item["high"]
    ]


def _say(ranges: dict[str, Any]) -> str:
    return ", ".join(
        f"{name} {item['low']:g} to {item['high']:g} {item['unit']}".rstrip()
        for name, item in ranges.items()
    )


def _runs_in(outcome: dict[str, Any]) -> list[str]:
    return [*outcome.get("runs", ()), *([outcome["run_id"]] if outcome.get("run_id") else [])]


def _brief(state: dict[str, Any]) -> dict[str, Any]:
    failed = [item["what"] for item in state["outcomes"] if _upsets(item)]
    beyond = [
        f"{'; '.join(item['outside'])}: {item['what']}"
        for item in state["outcomes"]
        if item["outside"]
    ]
    held = sum(item["held"] for item in state["outcomes"])
    return {
        "id": state["id"],
        "status": state["status"],
        **{name: state[name] for name in FIELDS},
        **({"tested_for": _say(state["tested"])} if state["tested"] else {}),
        "seen_in": [where(case) for case in state["cases"]],
        "held_since": held,
        **({"failed_since": failed} if failed else {}),
        **({"does_not_hold_beyond": beyond} if beyond else {}),
        **({"seen": "once"} if len(state["cases"]) == 1 else {}),
        **({"tried_on_its_failure": state["trials"][-1]["summary"]} if state["trials"] else {}),
    }


__all__ = ["Case", "LessonDraft", "Lessons", "Tested", "tested_line", "where"]
