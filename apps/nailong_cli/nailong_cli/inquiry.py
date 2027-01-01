"""Find a cause by predicting before acting, and keep what the prediction got wrong.

An inquiry holds the goal, what will show that it is reached, and the causes that could explain the
problem. Before a check or a change the agent writes what each open cause would lead it to see.
Afterwards it gives the value with the words of the tool result it stands in; the comparison is
arithmetic, not a judgement. A figure outside its bounds, or words that were named beforehand as
speaking against a cause, rule it out with that evidence; it can be opened again. Words that were
expected and did not appear rule nothing out: the tool may say the same in other words, so the
comparison ends as undecided. When no cause is left, a new one is needed. A check on which all
causes agree is refused, because it cannot decide between them, unless the goal itself needs it.

What came of it outlives the conversation: a later inquiry on a like problem starts with which
checks decided then, which told nothing, and where the predictions were wrong. What all of them
together say about how to investigate is counted in ``investigating``.
"""

from __future__ import annotations

import inspect
import json
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from nailong_agent_sdk.developer_tools.lineage_records import MEMORY_REF
from nailong_agent_sdk.starter import FunctionTool, ToolEvent, tool
from pydantic import BaseModel, Field

from .discoveries import LOCK_STALE_SECONDS, LOCK_WAIT_SECONDS
from .investigating import Experience, surprise, tested
from .journal import Journal
from .ranking import rank
from .run_status import RunStatus, producing_run
from .storage import exclusive

if TYPE_CHECKING:
    from .events import EventLog
    from .lessons import Lessons

MIN_CAUSES = 2
MAX_CAUSES = 8
MAX_TEXT = 500
MAX_KIND = 60
MAX_REASON = 2_000
RESULTS_KEPT = 60
RESULT_CHARS = 100_000
EARLIER = 3
ENOUGH_PREDICTIONS = 4
MAIN = "main"
NOT_A_RESULT = ("agent_", "discovery_", "inquiry_", "lesson_", "memory_", "notes_", "recall_")
NOT_RESULTS = frozenset({"todo_write", "use_skill", "wiki_read", "wiki_search", "wiki_write"})
_NO = re.compile(r"\b(?:no|not|never|without|0|zero)\s+$", re.IGNORECASE)
_BEFORE = 12
_WORD = re.compile(r"[a-z]{3,}")
_STEM = 4
_NUMBER = re.compile(r"[-+−]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?")


class Cause(BaseModel):
    cause: str
    wrong_if: str = Field(description="What would show that this is not the cause.")
    kind: str = ""
    lesson: str = ""
    values: dict[str, float] | None = None


class Expected(BaseModel):
    cause: str = Field(description="The id of an open cause, such as c1.")
    at_least: float | None = None
    at_most: float | None = None
    text: str = Field(default="", description="Exact words the result holds if this is it.")
    not_text: str = Field(default="", description="Exact words it holds if this is not it.")
    likely: float | None = Field(
        default=None, ge=0, le=1, description="How likely the result is to hold this, 0 to 1."
    )

    def bounds(self) -> dict[str, Any]:
        words = {"text": self.text.strip() or None, "not_text": self.not_text.strip() or None}
        found = {"at_least": self.at_least, "at_most": self.at_most, **words}
        return {name: value for name, value in found.items() if value is not None}


class Results:
    """The tool results one agent has seen, to tell what it knew when it predicted."""

    def __init__(self) -> None:
        self.count = 0
        self._kept: deque[tuple[int, str, str]] = deque(maxlen=RESULTS_KEPT)
        self._began: dict[str | None, float] = {}
        self._took: dict[int, float] = {}

    def before_tool(self, event: ToolEvent) -> None:
        self._began[event.call_id] = time.monotonic()

    def timed(self, approve: Callable[[Any], Any] | None) -> Callable[[Any], Any] | None:
        """The same approver; the time a person takes to answer does not count as the check's."""

        if approve is None:
            return None

        async def ask(request: Any) -> Any:
            verdict = approve(request)
            if inspect.isawaitable(verdict):
                verdict = await cast(Awaitable[Any], verdict)
            self._began[request.call_id] = time.monotonic()
            return verdict

        return ask

    def after_tool(self, event: ToolEvent) -> None:
        began = self._began.pop(event.call_id, None)
        if event.tool.startswith(NOT_A_RESULT) or event.tool in NOT_RESULTS:
            return
        if event.result is None:
            return
        self.count += 1
        if began is not None:
            self._took[self.count] = time.monotonic() - began
        text = " ".join(" ".join(_strings(event.result.output)).split())
        self._kept.append((self.count, event.tool, text[:RESULT_CHARS]))

    def text(self, number: int) -> str:
        return next((text for kept, _, text in self._kept if kept == number), "")

    def seconds(self, after: int, until: int) -> float:
        """How long the tools ran that gave the results after one and up to another."""

        return sum(self._took.get(number, 0.0) for number in range(after + 1, until + 1))

    def holding(self, quote: str) -> list[tuple[int, str]]:
        return [(number, name) for number, name, text in self._kept if quote in text]


class Inquiries:
    def __init__(
        self,
        directory: Path,
        *,
        lessons: Lessons | None = None,
        withdrawn: Callable[[list[str]], str | None] = lambda runs: None,
        session: Callable[[], str | None] = lambda: None,
        events: EventLog | None = None,
        say: Callable[[str], None] = lambda text: None,
        owner: str = MAIN,
        status: RunStatus | None = None,
    ) -> None:
        self._directory = directory
        self.journal = Journal(directory / "journal.jsonl", "inquiries")
        self._lessons = lessons
        self._withdrawn = withdrawn
        self._session = session
        self._events = events
        self._say = say
        self._owner = owner
        self._status = status

    def owned_by(self, owner: str) -> Inquiries:
        """The same store for another agent, whose inquiries are not those of the conversation."""

        return Inquiries(
            self._directory,
            lessons=self._lessons,
            withdrawn=self._withdrawn,
            session=self._session,
            events=self._events,
            owner=owner,
            status=self._status,
        )

    def open(self, goal: str, done_when: str, causes: list[Cause]) -> dict[str, Any]:
        body = {"goal": _short("goal", goal), "done_when": _short("done_when", done_when)}
        if not MIN_CAUSES <= len(causes) <= MAX_CAUSES:
            raise ValueError(
                f"Name {MIN_CAUSES} to {MAX_CAUSES} possible causes, not {len(causes)}. With one "
                "alone, nothing you see can tell you that it is another."
            )
        named = [self._named(number, item) for number, item in enumerate(causes, 1)]
        earlier = self.earlier(" ".join([goal, *(item.cause for item in causes)]))
        with self._locked():
            ident = f"q-{len(self._states()) + 1:04d}"
            self._write("opened", ident, **body, causes=named, owner=self._owner)
        state = self.get(ident)
        return {
            **self.brief(state),
            **_warned(named),
            **earlier,
            **self.experience().next_checks(state),
        }

    def predict(
        self,
        ident: str,
        action: str,
        measure: str,
        expected: list[Expected],
        needed_for: str = "",
        change: bool = False,
    ) -> dict[str, Any]:
        """Write down what each open cause would lead to, before the action is taken."""

        body = {"action": _short("action", action), "measure": _short("measure", measure)}
        with self._locked():
            state = self._active(ident)
            opened = {item["id"] for item in state["causes"] if item["status"] == "open"}
            if not opened:
                raise ValueError(f"No cause of {ident} is open; add one with inquiry_revise.")
            bounds: dict[str, dict[str, Any]] = {}
            likely: dict[str, float] = {}
            for item in expected:
                if item.cause not in opened:
                    raise ValueError(f'"{item.cause}" is not an open cause; open: {sorted(opened)}')
                bounds[item.cause] = _checked(item)
                if item.likely is not None:
                    likely[item.cause] = item.likely
            if not bounds:
                raise ValueError("Say in expected what at least one open cause would lead to.")
            alike = len({json.dumps(item, sort_keys=True) for item in bounds.values()}) == 1
            if len(opened) > 1 and set(bounds) == opened and alike and not needed_for.strip():
                raise ValueError(
                    "Every open cause predicts the same here, so the result cannot decide between "
                    "them. Choose a check on which they differ, or say in needed_for which part of "
                    "done_when needs this one."
                )
            number = f"p{len(state['predictions']) + 1}"
            extra: dict[str, Any] = {"likely": likely} if likely else {}
            if change:
                extra["change"] = True
            if needed_for.strip():
                extra["needed_for"] = needed_for.strip()[:MAX_TEXT]
            self._write("predicted", ident, prediction=number, **body, expected=bounds, **extra)
        self._emit("inquiry.predicted", ident, number)
        relied = self.experience().reliance(max(likely.values())) if likely else {}
        return {
            "id": ident,
            "prediction": number,
            **relied,
            "next": "Do it, then report the value with inquiry_observe.",
        }

    def observe(
        self, ident: str, prediction: str, value: str, quote: str, results: Results, seen: int
    ) -> dict[str, Any]:
        """Compare a value that stands in a tool result with what was predicted. ``seen`` is how
        many results the agent had when it predicted."""

        words = " ".join(quote.split())
        found = results.holding(words) if words else []
        after = [name for number, name in found if number > seen]
        whole = results.text(found[-1][0]) if found else ""
        if not after:
            raise ValueError(
                "The quote must be copied from the result of a tool you ran after the prediction. "
                + (
                    "This one is only in an earlier result."
                    if found
                    else "No result holds these words. Run the check yourself; the answer of "
                    "another agent and your own notes do not count."
                )
            )
        number = _number(value)
        if value.strip() not in words and (
            number is None or number not in {_number(item) for item in _NUMBER.findall(words)}
        ):
            raise ValueError(f'The value "{value}" does not stand in the quote.')
        with self._locked():
            state = self._active(ident)
            item = _prediction(state, prediction)
            if "value" in item:
                raise ValueError(f"{prediction} already has its result: {item['value']}.")
            fits = {
                cause: _fits(bounds, number, whole) for cause, bounds in item["expected"].items()
            }
            _only_one_reading(item["expected"], fits, number, words, whole)
            named = _names(item["measure"], words)
            self._write(
                "observed",
                ident,
                prediction=prediction,
                value=value.strip()[:MAX_TEXT],
                quote=words[:MAX_TEXT],
                tool=after[-1],
                known_before=len(after) < len(found),
                seconds=round(results.seconds(seen, found[-1][0]), 2),
                fits=fits,
                names_measure=named,
            )
            now = self.get(ident)
        self._emit("inquiry.observed", ident, prediction)
        if named:
            self._tell_lessons(now, prediction, fits)
        doubt = {} if named else {"check_this": f'The quote does not name "{item["measure"]}".'}
        item = _prediction(now, prediction)
        surprised = surprise(item) if tested(item) else None
        return {
            "compared": _comparison(item, fits),
            **doubt,
            **({"surprise": surprised} if surprised else {}),
            **self.brief(now),
            **_advice(now),
            **self._hints(now),
        }

    def revise(
        self,
        ident: str,
        because: str,
        add: list[Cause],
        reopen: list[str],
        rule_out: list[str],
        drop: list[str],
        scope: str = "",
    ) -> dict[str, Any]:
        """Change the causes in view or note something learned about the scope of the work."""

        reason = _short("because", because, MAX_REASON)
        with self._locked():
            state = self._active(ident)
            known = {item["id"]: item["status"] for item in state["causes"]}
            for name, wanted, asked in (
                ("reopen", "ruled out", reopen),
                ("rule_out", "open", rule_out),
            ):
                wrong = [cause for cause in asked if known.get(cause) != wanted]
                if wrong:
                    raise ValueError(f"{name} takes causes that are {wanted}; {wrong} are not.")
            for name in drop:
                if "value" in _prediction(state, name):
                    raise ValueError(f"{name} has its result and cannot be dropped.")
            if len(known) + len(add) > MAX_CAUSES:
                raise ValueError(f"An inquiry holds at most {MAX_CAUSES} causes.")
            if not (add or reopen or rule_out or drop or scope.strip()):
                raise ValueError("Say what changes: add, reopen, rule_out, drop or scope.")
            added = [self._named(len(known) + i, item) for i, item in enumerate(add, 1)]
            self._write(
                "revised",
                ident,
                because=reason,
                add=added,
                reopen=reopen,
                rule_out=rule_out,
                drop=drop,
                scope=scope.strip()[:MAX_TEXT],
            )
        if scope.strip():
            self._say(f"learned about the scope: {scope.strip()[:MAX_TEXT]}")
        return {**self.brief(self.get(ident)), **_warned(added)}

    def close(
        self,
        ident: str,
        causes: list[str],
        conclusion: str,
        results: Results,
        proof: str = "",
        left_open: str = "",
        other_cause: str = "",
        against_it: str = "",
    ) -> dict[str, Any]:
        """End an inquiry. ``proof`` are the words of a tool result that show done_when is met;
        the goal counts as reached only with them and with a prediction that held for each cause.
        ``other_cause`` is what else could have given these results and ``against_it`` the words
        of a tool result that speak against that; without them the conclusion says so."""

        text = _short("conclusion", conclusion, MAX_REASON)
        shown = " ".join(proof.split())
        with self._locked():
            state = self._active(ident)
            known = {item["id"]: item for item in state["causes"]}
            for name in causes:
                if name not in known:
                    raise ValueError(f'{ident} has no cause "{name}"; causes: {sorted(known)}.')
                if known[name]["status"] != "open":
                    raise ValueError(f"{name} is ruled out: {known[name]['because']}.")
            untested = [name for name in causes if not _held(state, name)]
            if shown and (untested or not causes):
                raise ValueError(
                    f"The goal is reached for a cause you tested; untested: {untested}. Each "
                    "needs a prediction that held and was made before its result was known. Test "
                    "them, or close without proof."
                )
            if shown and not results.holding(shown):
                raise ValueError("proof must be copied from the result of a tool you ran.")
            rest = [name for name, item in known.items() if item["status"] == "open"]
            rest = [name for name in rest if name not in causes]
            waiting = [item["id"] for item in state["predictions"] if _waiting(item)]
            if (rest or waiting) and not left_open.strip():
                raise ValueError(
                    f"Still open: causes {rest}, predictions {waiting}. Say in left_open why that "
                    "does not matter, or settle them first."
                )
            other, against = " ".join(other_cause.split()), " ".join(against_it.split())
            if causes:
                self._challenged(state, causes, other, against, results)
            self._write(
                "closed",
                ident,
                causes=causes,
                reached=bool(shown),
                proof=shown[:MAX_TEXT],
                conclusion=text,
                left_open=left_open.strip()[:MAX_TEXT],
                other_cause=other[:MAX_TEXT],
                against_it=against[:MAX_TEXT],
            )
        return self._outcome(self.get(ident))

    def get(self, ident: str) -> dict[str, Any]:
        states = self._states()
        if ident not in states:
            self.journal.require()
            raise ValueError(f'There is no inquiry "{ident}"; ids: {sorted(states)}.')
        return states[ident]

    def listing(self) -> list[dict[str, Any]]:
        return list(self._states().values())

    def now(self) -> list[dict[str, Any]]:
        """The inquiries this conversation has not finished, to put before the agent each turn."""

        here = self._session()
        return [
            self.brief(state)
            for state in self.listing()
            if state["status"] == "open"
            and state["owner"] == self._owner
            and state["session"] == here
        ]

    def of_runs(self, runs: list[str]) -> list[dict[str, Any]]:
        """What came of the inquiries these runs worked on."""

        return [self._outcome(state) for state in self.listing() if state["runs"] & set(runs)]

    def earlier(self, query: str) -> dict[str, Any]:
        """What finished inquiries on like problems teach about where to look first."""

        done = {
            state["id"]: state
            for state in self.listing()
            if state["status"] == "closed" and self._withdrawn(sorted(state["runs"])) is None
        }
        texts = {
            ident: " ".join([state["goal"], *(item["cause"] for item in state["causes"])])
            for ident, state in done.items()
        }
        like = [self._outcome(done[ident]) for ident, _ in rank(query, texts)[:EARLIER]]
        made = [item for state in done.values() for item in state["predictions"] if tested(item)]
        found: dict[str, Any] = {"earlier_inquiries": like} if like else {}
        if len(made) >= ENOUGH_PREDICTIONS:
            decided = sum(False in item["fits"].values() for item in made)
            surprises = sum(set(item["fits"].values()) == {False} for item in made)
            found["your_record"] = (
                f"Of {len(made)} earlier tests in this project, {decided} ruled out a cause and "
                f"{len(made) - decided} did not; {surprises} fitted none of the causes tested."
            )
        return found

    def experience(self) -> Experience:
        """What the inquiries of this project teach about how to investigate."""

        return Experience(
            state
            for state in self.listing()
            if not state["runs"] or self._withdrawn(sorted(state["runs"])) is None
        )

    def _hints(self, state: dict[str, Any]) -> dict[str, Any]:
        known = self.experience()
        doubtful = [
            why
            for cause in state["causes"]
            if cause["status"] == "ruled out" and (why := known.misses(state, cause))
        ]
        return {**known.next_checks(state), **({"not_certain": doubtful} if doubtful else {})}

    def _challenged(
        self, state: dict[str, Any], causes: list[str], other: str, against: str, results: Results
    ) -> None:
        """Refuse a conclusion that was not held against another explanation."""

        if not other:
            points = self.experience().against(state, causes)
            raise ValueError(
                "Before you conclude, try to prove yourself wrong. "
                + (f"The record says: {' '.join(points)} " if points else "")
                + "Name in other_cause what else could have given these results, and in against_it "
                "the words of a tool result that speak against it. If none do, test it, or leave "
                "against_it empty and the conclusion will say that it could also be this."
            )
        named = {item["cause"].lower(): item["id"] for item in state["causes"]}
        if other in causes or named.get(other.lower()) in causes:
            raise ValueError("other_cause must differ from the causes you conclude.")
        if against and not results.holding(against):
            raise ValueError("against_it must be copied from the result of a tool you ran.")

    def brief(self, state: dict[str, Any]) -> dict[str, Any]:
        waiting = {item["id"]: item["action"] for item in state["predictions"] if _waiting(item)}
        return {
            "id": state["id"],
            "goal": state["goal"],
            "done_when": state["done_when"],
            **({"learned_about_scope": state["scope"]} if state["scope"] else {}),
            "open_causes": {
                item["id"]: item["cause"] for item in state["causes"] if item["status"] == "open"
            },
            "ruled_out": {
                item["id"]: f"{item['cause']} ({item['because']})"
                for item in state["causes"]
                if item["status"] == "ruled out"
            },
            **({"waiting_for_a_result": waiting} if waiting else {}),
        }

    def tools(self, results: Results) -> list[FunctionTool]:
        seen: dict[tuple[str, str], int] = {}

        def inquiry_open(goal: str, done_when: str, causes: list[dict[str, Any]]) -> dict[str, Any]:
            """Start finding the cause of a failure or of a result that is not good enough. goal
            and done_when keep to what the user asked. causes is a list of {"cause": what could
            explain it, "wrong_if": what would show that it is not this, "kind": two to four words
            for this sort of cause that will fit other cases too, "lesson": id of the lesson it
            comes from, or "", "values": this case's figures for the quantities that lesson was
            tested for}; give at least two that differ. Returns which checks helped in earlier
            inquiries like it, and in try_next which told most for their time."""
            found = self.open(goal, done_when, [Cause.model_validate(item) for item in causes])
            for item in found.get("earlier_inquiries", ()):
                item[MEMORY_REF] = f"inquiry:{item['id']}"
                if self._status is not None:
                    runs = self.get(item["id"])["runs"]
                    self._status.note_read(runs, shown=[item[MEMORY_REF]])
            return found

        def inquiry_predict(
            id: str,
            action: str,
            measure: str,
            expected: list[dict[str, Any]],
            needed_for: str = "",
            change: bool = False,
        ) -> dict[str, Any]:
            """Before a check or a change, write what you would see if each open cause were the
            real one. measure names one figure or text in the result. expected is a list of
            {"cause": "c1", "at_least": number, "at_most": number}, where one bound is enough, or
            {"cause": "c1", "text": exact words the tool would print, "not_text": exact words that
            would show it is not this}. Prefer a figure, such as how many tests failed; a sentence
            of your own is never in a result, and words that are missing rule nothing out. Several
            causes can hold at once, so for a change predict the part its cause explains, not the
            whole goal. Add to each "likely": how likely you think the result is to fit it, from 0
            to 1; it is compared with what comes out. Call the same measure by the same name every
            time, so that what it is worth can be counted. needed_for is for a check that the goal
            needs although it does not tell the causes apart. change is true when the action changes
            something to remove a cause, and false when it only looks."""
            made = self.predict(
                id,
                action,
                measure,
                [Expected.model_validate(item) for item in expected],
                needed_for,
                change,
            )
            seen[id, made["prediction"]] = results.count
            return made

        def inquiry_observe(id: str, prediction: str, value: str, quote: str) -> dict[str, Any]:
            """After the action, report what came out. value is the figure or text measured, and
            quote the words around it that say what it is, copied from the tool result. Causes
            whose prediction does not fit are ruled out."""
            if (id, prediction) not in seen:
                self.get(id)
                raise ValueError(
                    f"{prediction} of {id} was not made by you since this program started, so what "
                    "was known then cannot be told. Drop it with inquiry_revise and predict again."
                )
            return self.observe(id, prediction, value, quote, results, seen[id, prediction])

        def inquiry_revise(
            id: str,
            because: str,
            add: list[dict[str, Any]] | None = None,
            reopen: list[str] | None = None,
            rule_out: list[str] | None = None,
            drop: list[str] | None = None,
            scope: str = "",
        ) -> dict[str, Any]:
            """Change your view when the evidence asks for it: add causes, reopen one that was
            ruled out, rule one out for a reason you give, or drop predictions you will not test.
            scope notes what you learned about the limits of the task; the user sees it, and the
            goal itself stays the user's to change."""
            return self.revise(
                id,
                because,
                [Cause.model_validate(item) for item in add or []],
                reopen or [],
                rule_out or [],
                drop or [],
                scope,
            )

        def inquiry_close(
            id: str,
            causes: list[str],
            conclusion: str,
            proof: str = "",
            left_open: str = "",
            other_cause: str = "",
            against_it: str = "",
        ) -> dict[str, Any]:
            """Finish. causes are the ids of what you found, or [] for none. proof are words copied
            from a tool result that show done_when is met; leave it empty when it is not. left_open
            names what is not settled and why it does not matter. other_cause is the best other
            explanation of the same results, and against_it words copied from a tool result that
            speak against it; leave against_it empty when nothing does."""
            return self.close(
                id, causes, conclusion, results, proof, left_open, other_cause, against_it
            )

        return [
            tool(inquiry_open),
            tool(inquiry_predict),
            tool(inquiry_observe),
            tool(inquiry_revise),
            tool(inquiry_close),
        ]

    def _named(self, number: int, item: Cause) -> dict[str, Any]:
        beyond: list[str] = []
        lesson = item.lesson.removeprefix("lesson:")
        if lesson:
            if self._lessons is None:
                raise ValueError("This session keeps no lessons; leave lesson empty.")
            status = self._lessons.get(lesson)["status"]
            if status not in {"accepted", "disputed"}:
                raise ValueError(f"Lesson {lesson} is {status}; only accepted ones count.")
            beyond = self._lessons.compare(lesson, item.values)
        return {
            "id": f"c{number}",
            "cause": _short("cause", item.cause),
            "wrong_if": _short("wrong_if", item.wrong_if),
            "lesson": lesson,
            **({"kind": kind} if (kind := " ".join(item.kind.split())[:MAX_KIND]) else {}),
            **({"values": item.values} if lesson and item.values else {}),
            **({"beyond": beyond} if beyond else {}),
        }

    def _tell_lessons(
        self, state: dict[str, Any], prediction: str, fits: dict[str, bool | None]
    ) -> None:
        item = _prediction(state, prediction)
        for cause in state["causes"]:
            if not cause["lesson"] or cause["id"] not in fits or self._lessons is None:
                continue
            held = fits[cause["id"]]
            if held is None or (held and not tested(item)):
                continue
            what = (
                f"{state['id']} {prediction}: {item['action']}, {item['measure']} {item['value']}"
            )
            try:
                self._lessons.outcome(
                    cause["lesson"],
                    held,
                    what,
                    sorted(state["runs"]),
                    cause.get("values"),
                )
            except ValueError as error:
                self._say(f"lesson {cause['lesson']} was not updated: {error}")

    def _outcome(self, state: dict[str, Any]) -> dict[str, Any]:
        causes = {item["id"]: item for item in state["causes"]}
        decided, nothing = [], []
        for item in state["predictions"]:
            if "value" not in item:
                continue
            text = f"{item['action']}: {item['measure']} {item['value']}"
            out = [causes[name]["cause"] for name, fits in item["fits"].items() if fits is False]
            if out:
                decided.append(f"{text}; ruled out {'; '.join(out)}")
            elif len(item["fits"]) > 1 or None in item["fits"].values():
                nothing.append(text)
        return {
            "id": state["id"],
            "goal": state["goal"],
            "ended": state["status"],
            "causes_found": [causes[name]["cause"] for name in state.get("found", ())],
            **({"goal_reached": state["reached"]} if "reached" in state else {}),
            **({"conclusion": state["conclusion"]} if "conclusion" in state else {}),
            **({"checks_that_decided": decided} if decided else {}),
            **({"checks_that_told_nothing": nothing} if nothing else {}),
            **({"learned_about_scope": state["scope"]} if state["scope"] else {}),
            **({"left_open": state["left_open"]} if state.get("left_open") else {}),
            **(
                {"could_also_be": state["other_cause"]}
                if state.get("other_cause") and not state["against_it"]
                else {}
            ),
        }

    def _active(self, ident: str) -> dict[str, Any]:
        state = self.get(ident)
        if state["status"] != "open":
            raise ValueError(f"Inquiry {ident} is closed; open a new one.")
        return state

    def _states(self) -> dict[str, dict[str, Any]]:
        states: dict[str, dict[str, Any]] = {}
        for event in self.journal.read():
            follow(states, event)
        return states

    def _write(self, kind: str, ident: str, **fields: Any) -> None:
        line = {
            "event": kind,
            "id": ident,
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "session": self._session(),
            "run_id": producing_run(),
            **fields,
        }
        self.journal.append(line)
        for item in fields.get("add" if kind == "revised" else "causes", ()):
            if self._lessons is not None and isinstance(item, dict) and item["lesson"]:
                self._lessons.used(item["lesson"])

    def _emit(self, kind: str, ident: str, prediction: str) -> None:
        if self._events is not None:
            self._events.emit(kind, {"id": ident, "prediction": prediction})

    def _locked(self):
        return exclusive(
            self._directory / ".lock",
            wait=LOCK_WAIT_SECONDS,
            stale=LOCK_STALE_SECONDS,
            what="inquiries",
        )


def _warned(causes: list[dict[str, Any]]) -> dict[str, Any]:
    found = {item["lesson"]: item["beyond"] for item in causes if item.get("beyond")}
    return {"lessons_used_outside_their_test": found} if found else {}


def follow(states: dict[str, dict[str, Any]], event: dict[str, Any]) -> None:
    """Bring the inquiries up to date with one more event of the journal."""

    if event["event"] == "opened":
        states[event["id"]] = _opened(event)
    if event["id"] not in states:
        return
    state = states[event["id"]]
    if event.get("run_id"):
        state["runs"].add(event["run_id"])
    _apply(state, event)


def _opened(event: dict[str, Any]) -> dict[str, Any]:
    return {
        **{name: event[name] for name in ("id", "goal", "done_when", "owner", "session", "at")},
        "status": "open",
        "causes": [{**item, "status": "open"} for item in event["causes"]],
        "predictions": [],
        "scope": [],
        "runs": set(),
    }


def _apply(state: dict[str, Any], event: dict[str, Any]) -> None:
    kind = event["event"]
    causes = {item["id"]: item for item in state["causes"]}
    if kind == "predicted":
        kept = ("action", "measure", "expected", "needed_for", "likely", "change")
        found = {name: event[name] for name in kept if name in event}
        state["predictions"].append({"id": event["prediction"], **found})
    elif kind == "observed":
        item = _prediction(state, event["prediction"])
        item.update({k: event[k] for k in ("value", "quote", "tool", "known_before")})
        item["seconds"] = event.get("seconds", 0.0)
        item["fits"] = {
            name: None if fits is False and set(item["expected"][name]) == {"text"} else fits
            for name, fits in event["fits"].items()
        }
        for name, fits in item["fits"].items():
            if fits is False:
                why = f"{item['id']}: {item['measure']} was {event['value']}"
                causes[name].update(status="ruled out", because=why)
    elif kind == "revised":
        state["causes"] += [{**item, "status": "open"} for item in event["add"]]
        for name in event["reopen"]:
            causes[name].update(status="open", because="")
        for name in event["rule_out"]:
            causes[name].update(status="ruled out", because=event["because"])
        for name in event["drop"]:
            _prediction(state, name)["dropped"] = event["because"]
        if event["scope"]:
            state["scope"].append(event["scope"])
    elif kind == "closed":
        state.update(
            status="closed",
            found=event["causes"],
            reached=event["reached"],
            conclusion=event["conclusion"],
            proof=event["proof"],
            left_open=event["left_open"],
            other_cause=event.get("other_cause", ""),
            against_it=event.get("against_it", ""),
        )


def _prediction(state: dict[str, Any], name: str) -> dict[str, Any]:
    found = next((item for item in state["predictions"] if item["id"] == name), None)
    if found is None:
        made = [item["id"] for item in state["predictions"]]
        raise ValueError(f'There is no prediction "{name}" in {state["id"]}; made: {made}.')
    return found


def _waiting(item: dict[str, Any]) -> bool:
    return "value" not in item and "dropped" not in item


def _held(state: dict[str, Any], cause: str) -> bool:
    return any(tested(item) and item["fits"].get(cause) for item in state["predictions"])


def _comparison(item: dict[str, Any], fits: dict[str, bool | None]) -> dict[str, str]:
    said = {True: "fits", False: "does not", None: "cannot be told from this result"}
    return {
        cause: f"expected {_say_bounds(item['expected'][cause])}: {said[good]}"
        for cause, good in fits.items()
    }


def prediction_lines(item: dict[str, Any]) -> list[str]:
    """One prediction as the user reads it: what was expected of each cause, and what came out."""

    lines = [f"{item['id']} {item['action']}: {item['measure']}"]
    for cause, bounds in item["expected"].items():
        likely = item.get("likely", {}).get(cause)
        chance = "" if likely is None else f" (held {likely:.0%} likely)"
        lines.append(f"  if {cause}: {_say_bounds(bounds)}{chance}")
    if "value" in item:
        late = " (known before the prediction)" if item["known_before"] else ""
        out = [name for name, fits in item["fits"].items() if fits is False]
        unsure = [name for name, fits in item["fits"].items() if fits is None]
        ruled = f"; rules out {', '.join(out)}" if out else ""
        ruled += f"; undecided for {', '.join(unsure)}" if unsure else ""
        lines.append(
            f'  came out: {item["value"]}{late}{ruled}, from {item["tool"]}: "{item["quote"]}"'
        )
    else:
        lines.append(f"  dropped: {item['dropped']}" if "dropped" in item else "  no result yet")
    return lines


def _say_bounds(bounds: dict[str, Any]) -> str:
    return ", ".join(f"{name.replace('_', ' ')} {value}" for name, value in bounds.items())


def _advice(state: dict[str, Any]) -> dict[str, str]:
    left = [item["id"] for item in state["causes"] if item["status"] == "open"]
    last = next(item for item in reversed(state["predictions"]) if "value" in item)
    if not left:
        text = (
            "No cause you named explains this. Look at what the results have in common and add a "
            "new cause with inquiry_revise before you try anything else."
        )
    elif None in last["fits"].values():
        text = (
            "The result does not say it in the words you expected, or speaks both for and against, "
            "which rules nothing out. Predict again with a figure or with the exact words the tool "
            "prints, for and against. If the result plainly settles it, rule the cause out with "
            "inquiry_revise and say why."
        )
    elif last["known_before"]:
        text = "This result was known before the prediction, so it confirms nothing. Test it anew."
    elif len(left) == 1:
        text = f"Only {left[0]} is left. Test it by acting on it, and check done_when as well."
    else:
        text = (
            f"{', '.join(left)} are open. If act_on is given, that cause is likely enough to make "
            "the change for it now. Else do the check that tells most for its time: one of "
            "try_next, or one without a record that is quick enough. Without any of these, take "
            "the cheapest on which they differ."
        )
    return {"next": text}


def _checked(item: Expected) -> dict[str, Any]:
    bounds = item.bounds()
    if not bounds:
        raise ValueError(f"Give at_least, at_most or text for {item.cause}.")
    if {"text", "not_text"} & set(bounds) and {"at_least", "at_most"} & set(bounds):
        raise ValueError(f"Give {item.cause} either text or bounds, not both.")
    if {"at_least", "at_most"} <= set(bounds) and bounds["at_least"] > bounds["at_most"]:
        raise ValueError(f"For {item.cause}, at_least is above at_most.")
    return bounds


def _fits(bounds: dict[str, Any], number: float | None, result: str) -> bool | None:
    """Whether the result is what the cause would lead to; None when that cannot be told."""

    if {"text", "not_text"} & set(bounds):
        good, against = _holds(result, bounds.get("text")), _holds(result, bounds.get("not_text"))
        return None if good == against else good
    if number is None:
        raise ValueError("The prediction is a figure, so value must be a number.")
    return bounds.get("at_least", number) <= number <= bounds.get("at_most", number)


def _holds(result: str, words: str | None) -> bool:
    """Whether whole words stand in a result and are not taken back by a no before them."""

    if not words:
        return False
    text = r"\s+".join(re.escape(word) for word in words.split())
    found = re.finditer(rf"(?<!\w){text}(?!\w)", result, re.IGNORECASE)
    return any(
        not _NO.search(result[max(0, item.start() - _BEFORE) : item.start()]) for item in found
    )


def _only_one_reading(
    expected: dict[str, dict[str, Any]],
    fits: dict[str, bool | None],
    number: float | None,
    quote: str,
    result: str,
) -> None:
    """Refuse a quote with several figures when another one of them would decide otherwise."""

    if number is None:
        return
    for other in {_number(item) for item in _NUMBER.findall(quote)} - {None, number}:
        if {cause: _fits(bounds, other, result) for cause, bounds in expected.items()} != fits:
            raise ValueError(
                f"The quote also holds {other:g}, which would decide otherwise than {number:g}. "
                "Quote only the words that say what your figure is, and the figure."
            )


def _names(measure: str, quote: str) -> bool:
    """Whether a quote with words in it has one of the measure's."""

    said = {word[:_STEM] for word in _WORD.findall(quote.lower())}
    return not said or bool(said & {word[:_STEM] for word in _WORD.findall(measure.lower())})


def _number(text: str) -> float | None:
    found = _NUMBER.search(text)
    return None if found is None else float(found[0].replace(",", "").replace("−", "-"))


def _short(name: str, text: str, most: int = MAX_TEXT) -> str:
    clean = " ".join(text.split())
    if not 1 <= len(clean) <= most:
        raise ValueError(f"{name} must be 1 to {most} characters; it has {len(clean)}.")
    return clean


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for name, item in value.items():
            yield str(name)
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)
    elif value is not None:
        yield str(value)


__all__ = ["Cause", "Expected", "Inquiries", "Results", "follow", "prediction_lines"]
