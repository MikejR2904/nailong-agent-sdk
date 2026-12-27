"""General lessons drawn from several past cases, which a person accepts and later cases can upset.

A note says what one turn came down to. A lesson says what several have in common: the cause behind
them, how to recognise it, what to do and where it stops being true. The agent proposes one and
must name at least two turns that show it, each with the turn's own words. A person accepts it.
From then on a search of past work shows it before the cases. When it is used, the agent reports
whether it held; one failure marks it as disputed, with the case, so that it is narrowed and not
repeated. When the result of a supporting turn is withdrawn, so is the lesson.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from nailong_agent_sdk.starter import FunctionTool, tool
from nailong_agent_sdk.starter.sessions import runs_of
from pydantic import BaseModel, Field

from .discoveries import LOCK_STALE_SECONDS, LOCK_WAIT_SECONDS, _words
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
FIELDS = ("cause", "signs", "do", "limits")


class Case(BaseModel):
    turn: int
    session: str = Field(default="", description="Empty for the conversation of now.")
    quote: str = Field(description="Words of that turn, copied exactly, that show it.")


class LessonDraft(BaseModel):
    cause: str = Field(description="The underlying cause, in general terms.")
    signs: str = Field(description="What can be seen beforehand that tells this cause from others.")
    do: str = Field(description="What to do about it, and what does not help.")
    limits: str = Field(description="When this does not hold, or what was not tried yet.")
    cases: list[Case] = Field(description="At least two different turns that show it.")


class Lessons:
    def __init__(self, directory: Path, recall: Recall) -> None:
        self._directory = directory
        self._recall = recall

    def propose(self, draft: LessonDraft, by: str = "main") -> dict[str, Any]:
        body = {name: " ".join(getattr(draft, name).split()) for name in FIELDS}
        for name, text in body.items():
            if not 1 <= len(text) <= MAX_FIELD_CHARS:
                raise ValueError(
                    f"{name} must be 1 to {MAX_FIELD_CHARS} characters; it has {len(text)}."
                )
        cases = self._cases(draft.cases)
        with self._locked():
            states = self._states()
            for state in states.values():
                if state["status"] in {"proposed", "accepted"} and all(
                    _words(state[name]) == _words(body[name]) for name in FIELDS
                ):
                    return {"id": state["id"], "duplicate": True, "status": state["status"]}
            ident = f"l-{len(states) + 1:04d}"
            self._write("proposed", ident, by=by, **body, cases=cases)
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

    def outcome(self, ident: str, held: bool, what: str) -> dict[str, Any]:
        """Record that a lesson was used and whether it was right this time."""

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
            extra = {} if run is None else {"run_id": run}
            self._write("held" if held else "failed", ident, what=text[:300], **extra)
        return _brief(self.get(ident))

    def get(self, ident: str) -> dict[str, Any]:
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
            brief = _brief(usable[ident])
            room -= len(json.dumps(brief))
            if room < 0 and found:
                break
            found.append(brief)
        return found

    def tools(self) -> list[FunctionTool]:
        def lesson_propose(
            cause: str, signs: str, do: str, limits: str, cases: list[dict[str, Any]]
        ) -> dict[str, Any]:
            """Propose a general lesson when two or more past turns turn out to have the same
            underlying cause. cases is a list of {"session": name or "" for this conversation,
            "turn": number, "quote": exact words of that turn}. A person decides on it."""
            return self.propose(
                LessonDraft(
                    cause=cause,
                    signs=signs,
                    do=do,
                    limits=limits,
                    cases=[Case.model_validate(item) for item in cases],
                )
            )

        def lesson_outcome(id: str, held: bool, what: str) -> dict[str, Any]:
            """After you used a lesson, report whether it held. what names the case and what
            happened. One that failed is shown as disputed from then on."""
            return self.outcome(id, held, what)

        return [tool(lesson_propose), tool(lesson_outcome)]

    def _cases(self, cases: list[Case]) -> list[dict[str, Any]]:
        checked: dict[tuple[str, str], dict[str, Any]] = {}
        for case in cases:
            session, turn = self._recall.turn(case.turn, case.session)
            quote = " ".join(case.quote.split())
            if not MIN_QUOTE_CHARS <= len(quote) <= MAX_QUOTE_CHARS:
                raise ValueError(
                    f"The quote from turn {case.turn} must be {MIN_QUOTE_CHARS} to "
                    f"{MAX_QUOTE_CHARS} characters; it has {len(quote)}."
                )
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
            checked[key] = {
                "session": session,
                "turn": case.turn,
                "quote": quote,
                "hash": turn["hash"],
                "runs": list(runs_of(turn)),
            }
        if not MIN_CASES <= len(checked) <= MAX_CASES:
            raise ValueError(
                f"A lesson needs {MIN_CASES} to {MAX_CASES} different turns that show it; "
                f"got {len(checked)}. One case is a finding, not a lesson."
            )
        return list(checked.values())

    def _states(self) -> dict[str, dict[str, Any]]:
        states: dict[str, dict[str, Any]] = {}
        for event in self._events():
            kind, ident = event["event"], event["id"]
            if kind == "proposed":
                states[ident] = {**event, "status": "proposed", "outcomes": []}
                del states[ident]["event"]
                continue
            state = states[ident]
            if kind in {"held", "failed"}:
                state["outcomes"].append({**event, "held": kind == "held"})
            else:
                state["status"] = kind
        for state in states.values():
            if state["status"] not in {"proposed", "accepted"}:
                continue
            reasons = [
                why for case in state["cases"] if (why := self._recall.withdrawn(case["runs"]))
            ]
            if reasons:
                state["status"], state["withdrawn_because"] = "withdrawn", reasons[0]
            elif state["status"] == "accepted" and any(
                not item["held"] for item in state["outcomes"]
            ):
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


def _brief(state: dict[str, Any]) -> dict[str, Any]:
    failed = [item["what"] for item in state["outcomes"] if not item["held"]]
    held = len(state["outcomes"]) - len(failed)
    return {
        "id": state["id"],
        "status": state["status"],
        **{name: state[name] for name in FIELDS},
        "seen_in": [f"{case['session']} turn {case['turn']}" for case in state["cases"]],
        "held_since": held,
        **({"failed_since": failed} if failed else {}),
    }


__all__ = ["Case", "LessonDraft", "Lessons"]
