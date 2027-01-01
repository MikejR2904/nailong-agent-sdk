"""What finished inquiries teach about how to investigate, and not about what the answer was.

Three things are counted, all from comparisons that the program made and none from an opinion.

Which check finds which kind of cause: for every check that was tried on a kind of cause, how often
its prediction held when the cause was real and how often when it was not. From these counts
comes how much one more use would tell about the causes still open (mutual information, in bits),
and with the time it took, which check to do first. Only inquiries whose goal was reached with
proof count, because only then is it known which causes were real. A pair seen a few times only is
counted as partly like the average of all pairs, so that one lucky use does not decide. The same
counts say how likely each cause is after the results so far, and so whether another check is worth
its time or the change should be made.

How far the agent's own certainty can be relied on: before a check it says how likely its
prediction is to hold, afterwards the comparison says whether it did.

What speaks against a conclusion: results that fitted nothing, causes that no test told apart,
kinds of causes that were real here before and that nobody named, and causes ruled out by a check
that has missed them before.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from statistics import median
from typing import Any

ENOUGH_USES = 3
ENOUGH_SAID = 5
STEP_SECONDS = 5.0
LITTLE_BITS = 0.05
SUGGESTED = 3
NAMED = 3
KINDS_SHOWN = 20
FAR_OFF = 0.15
SURE = 0.8
OFTEN_MISSES = 0.7
NEARLY_SURE = 0.95
ENOUGH_FINISHED = 3
CHANGE = "(change)"
ANY = "any cause"
SURE_CHANGE = (0.9, 0.1)
LEVELS = (0.2, 0.4, 0.6, 0.8)


def kind_of(cause: dict[str, Any]) -> str:
    """What the cause is counted under: its kind, else the lesson it comes from, else nothing."""

    if kind := " ".join(cause.get("kind", "").lower().split()):
        return kind
    return f"lesson {cause['lesson']}" if cause.get("lesson") else ""


def check_of(measure: str) -> str:
    return " ".join(_words(measure)) or measure.strip().lower()


def tested(item: dict[str, Any]) -> bool:
    """Whether a result came and was not known when the prediction was made."""

    return "value" in item and not item["known_before"]


@dataclass
class Tried:
    """One check on one kind of cause: how often its prediction held, by whether it was real."""

    real: list[int] = field(default_factory=lambda: [0, 0])
    absent: list[int] = field(default_factory=lambda: [0, 0])

    @property
    def uses(self) -> int:
        return sum(self.real) + sum(self.absent)

    def shares(self, usual: tuple[float, float]) -> tuple[float, float]:
        """How often the prediction holds when the cause is real, and when it is not."""

        return (
            (self.real[True] + 2 * usual[0]) / (sum(self.real) + 2),
            (self.absent[True] + 2 * usual[1]) / (sum(self.absent) + 2),
        )

    def bits(self, chance: float, usual: tuple[float, float] = (0.5, 0.5)) -> float:
        """How much one more use would tell about a cause that is real with this chance. ``usual``
        is how often any check's prediction holds when the cause is real and when it is not."""

        held_if_real, held_if_not = self.shares(usual)
        held = chance * held_if_real + (1 - chance) * held_if_not
        unsure = chance * _entropy(held_if_real) + (1 - chance) * _entropy(held_if_not)
        return max(0.0, _entropy(held) - unsure)


class Experience:
    """The counts over finished inquiries. ``states`` are those whose runs were not withdrawn."""

    def __init__(self, states: Iterable[dict[str, Any]]) -> None:
        self.tried: dict[tuple[str, str], Tried] = defaultdict(Tried)
        self.named: Counter[str] = Counter()
        self.real: Counter[str] = Counter()
        self.seen_in: dict[str, str] = {}
        self._seconds: dict[str, list[float]] = defaultdict(list)
        self._last: dict[str, dict[str, Any]] = {}
        self._said: list[tuple[float, bool]] = []
        self.finished = 0
        for state in states:
            self._said += said_and_came(state)
            if state["status"] == "closed" and state["reached"]:
                self._add(state)
        self._usual = (
            _share([row.real for (_, kind), row in self.tried.items() if kind != ANY]),
            _share([row.absent for (_, kind), row in self.tried.items() if kind != ANY]),
        )

    def _add(self, state: dict[str, Any]) -> None:
        self.finished += 1
        truth: dict[str, tuple[str, bool]] = {}
        for cause in state["causes"]:
            kind, found = kind_of(cause), cause["id"] in state["found"]
            if kind and (found or cause["status"] == "ruled out"):
                truth[cause["id"]] = kind, found
        for kind, found in set(truth.values()):
            self.named[kind] += 1
            self.real[kind] += found
            if found:
                self.seen_in[kind] = state["id"]
        for item in state["predictions"]:
            if not tested(item):
                continue
            check = _key(item)
            self._last[check] = item
            self._seconds[check].append(item.get("seconds") or 0.0)
            for cause, held in item["fits"].items():
                if cause in truth and held is not None:
                    kind, found = truth[cause]
                    row = self.tried[check, ANY if check == CHANGE else kind]
                    (row.real if found else row.absent)[held] += 1

    def chance(self, kind: str) -> float:
        usual = (self.real.total() + 1) / (self.named.total() + 2)
        return (self.real[kind] + 2 * usual) / (self.named[kind] + 2)

    def kinds(self) -> list[str]:
        """The kinds of causes named before, the ones that were real most often first."""

        return sorted(self.named, key=lambda kind: (-self.real[kind], kind))[:KINDS_SHOWN]

    def chances(self, state: dict[str, Any]) -> dict[str, float]:
        """How likely each cause is, from how often its kind was real and from what every result of
        this inquiry was worth before. The results are taken as independent of each other."""

        if self.finished < ENOUGH_FINISHED:
            return {}
        latest = {
            (_key(item), check_of(item["measure"])): item
            for item in state["predictions"]
            if tested(item)
        }
        found = {}
        for cause in state["causes"]:
            if not (kind := kind_of(cause)):
                continue
            odds = self.chance(kind) / (1 - self.chance(kind))
            for (check, _), item in latest.items():
                held = item["fits"].get(cause["id"])
                if held is not None:
                    real, absent = self._row(check, kind).shares(self._usual_of(check))
                    odds *= real / absent if held else (1 - real) / (1 - absent)
            found[cause["id"]] = odds / (1 + odds)
        return found

    def next_checks(self, state: dict[str, Any]) -> dict[str, Any]:
        """What the record says to do next: how likely each cause is, the checks not done yet that
        told most for their time about the causes still open, and those that told next to nothing.

        A check without a record may be better than all of these: ``new_check_if_under_seconds`` is
        how quick it must be, if it tells as much as most do. ``act_on`` names a cause that is
        likely enough to change something at once: a change that is right costs nothing extra, so
        only the time lost when it is wrong is weighed against the best check."""

        chances = self.chances(state)
        tried = {
            cause
            for item in state["predictions"]
            if item.get("change") and "value" in item
            for cause in item["expected"]
        }
        left = {
            item["id"]: kind_of(item)
            for item in state["causes"]
            if item["status"] == "open" and item["id"] in chances and item["id"] not in tried
        }
        done = {_key(item) for item in state["predictions"] if "value" in item}
        rows, little = [], []
        for check, last in self._last.items():
            if check in done or check == CHANGE:
                continue
            pairs = {
                ident: self.tried[check, kind]
                for ident, kind in left.items()
                if (check, kind) in self.tried
            }
            if not pairs:
                continue
            uses = sum(row.uses for row in pairs.values())
            told = {ident: row.bits(chances[ident], self._usual) for ident, row in pairs.items()}
            told = {ident: bits for ident, bits in told.items() if bits >= LITTLE_BITS}
            if not told:
                little += [last["measure"]] if uses >= ENOUGH_USES else []
                continue
            seconds = median(self._seconds[check])
            rows.append(
                (
                    sum(told.values()) / (seconds + STEP_SECONDS),
                    {
                        "check": last["measure"],
                        "done_last_time_by": last["action"],
                        "tells_about": sorted(told),
                        "bits": round(sum(told.values()), 2),
                        "seconds": round(seconds, 1),
                        "earlier_uses": uses,
                    },
                )
            )
        rows.sort(key=lambda row: (-row[0], row[1]["check"]))
        return {
            **({"likely_by_record": _rounded(chances)} if chances else {}),
            **({"try_next": [row for _, row in rows[:SUGGESTED]]} if rows else {}),
            **self._or_else({name: chances[name] for name in left}, rows[0][0] if rows else 0.0),
            **({"told_little_before": sorted(little)} if little else {}),
        }

    def _or_else(self, chances: dict[str, float], best: float) -> dict[str, Any]:
        """A new check, or acting now, where either is worth more than the best check known."""

        if not chances:
            return {}
        found: dict[str, Any] = {}
        if best:
            bits = [Tried().bits(chance, self._usual) for chance in chances.values()]
            under = sum(bits) / len(bits) / best - STEP_SECONDS
            found = {"new_check_if_under_seconds": round(under, 1)} if under > 0 else {}
        name, chance = max(chances.items(), key=lambda item: item[1])
        if CHANGE in self._last:
            lost = (1 - chance) * median(self._seconds[CHANGE]) + STEP_SECONDS
            if _entropy(chance) / lost > best or chance >= NEARLY_SURE:
                found["act_on"] = name
        return found

    def _row(self, check: str, kind: str) -> Tried:
        return self.tried.get((check, ANY if check == CHANGE else kind), Tried())

    def _usual_of(self, check: str) -> tuple[float, float]:
        return SURE_CHANGE if check == CHANGE else self._usual

    def reliance(self, likely: float) -> dict[str, Any]:
        """What came of earlier predictions said to be about as likely, when that is far off."""

        level = _level(likely)
        alike = [(said, held) for said, held in self._said if _level(said) == level]
        if len(alike) < ENOUGH_SAID:
            return {}
        held = sum(held for _, held in alike)
        average = sum(said for said, _ in alike) / len(alike)
        if abs(average - held / len(alike)) < FAR_OFF:
            return {}
        return {
            "your_certainty_before": (
                f"Predictions you called about {average:.0%} likely held {held} of {len(alike)} "
                "times. Weigh this one accordingly."
            )
        }

    def corrected(self, likely: float) -> float:
        """A stated likelihood, moved towards how often ones like it held."""

        level = _level(likely)
        alike = [held for said, held in self._said if _level(said) == level]
        return (sum(alike) + ENOUGH_SAID * likely) / (len(alike) + ENOUGH_SAID)

    def certainty(self) -> dict[str, Any] | None:
        """How well stated likelihoods matched what came out; None when none were stated."""

        if not self._said:
            return None
        off = sum((said - held) ** 2 for said, held in self._said)
        levels: dict[int, list[tuple[float, bool]]] = defaultdict(list)
        for said, held in self._said:
            levels[_level(said)].append((said, held))
        return {
            "predictions": len(self._said),
            "brier": round(off / len(self._said), 3),
            "levels": [
                {
                    "said": round(sum(said for said, _ in row) / len(row), 2),
                    "held": sum(held for _, held in row),
                    "of": len(row),
                }
                for _, row in sorted(levels.items())
            ],
        }

    def misses(self, state: dict[str, Any], cause: dict[str, Any]) -> str | None:
        """Why the check that ruled this cause out is not enough to rule it out."""

        for item in state["predictions"]:
            if not tested(item) or item["fits"].get(cause["id"]) is not False:
                continue
            row = self._row(_key(item), kind_of(cause))
            total = sum(row.real)
            if total >= ENOUGH_USES and row.real[True] / total < OFTEN_MISSES:
                return (
                    f"{cause['id']} was ruled out by {item['measure']}, which missed this kind of "
                    f"cause {row.real[False]} of {total} times before."
                )
        return None

    def against(self, state: dict[str, Any], found: Collection[str]) -> list[str]:
        """What in the record speaks against ending the inquiry with these causes."""

        points = []
        here = [set(_words(f"{kind_of(item)} {item['cause']}")) for item in state["causes"]]
        missing = [
            kind
            for kind in self.kinds()
            if self.real[kind] and not any(set(_words(kind)) <= text for text in here)
        ]
        for kind in missing[:NAMED]:
            points.append(
                f'No cause named here is a "{kind}", which was the cause {self.real[kind]} of '
                f"{self.named[kind]} times it was looked at (last in {self.seen_in[kind]})."
            )
        counted = [item for item in state["predictions"] if tested(item)]
        for item in counted:
            if len(item["fits"]) > 1 and set(item["fits"].values()) == {False}:
                points.append(f"{item['id']} fitted none of the causes it was tested for.")
        for name in found:
            held = [item for item in counted if item["fits"].get(name)]
            if held and not any(False in item["fits"].values() for item in held):
                points.append(
                    f"No test that fitted {name} ruled out another cause, so the same results may "
                    "have come from something else."
                )
        for cause in state["causes"]:
            if cause["status"] == "ruled out" and (why := self.misses(state, cause)):
                points.append(why)
        return points

    def table(self) -> list[dict[str, Any]]:
        """Every check and kind of cause with its counts, for a person to read."""

        rows = [
            {
                "check": "a change" if check == CHANGE else self._last[check]["measure"],
                "cause": kind,
                "held_when_real": f"{row.real[True]} of {sum(row.real)}",
                "held_when_not": f"{row.absent[True]} of {sum(row.absent)}",
                "bits": round(row.bits(self.chance(kind), self._usual), 2),
                "seconds": round(median(self._seconds[check]), 1),
            }
            for (check, kind), row in self.tried.items()
        ]
        return sorted(rows, key=lambda row: (row["cause"], -row["bits"], row["check"]))


def said_and_came(state: dict[str, Any]) -> list[tuple[float, bool]]:
    """Each stated likelihood of an inquiry with whether that prediction held."""

    return [
        (item["likely"][cause], held)
        for item in state["predictions"]
        if tested(item)
        for cause, held in item["fits"].items()
        if held is not None and cause in item.get("likely", {})
    ]


def surprise(item: dict[str, Any]) -> str | None:
    """A prediction the agent was sure of and that did not hold."""

    for cause, held in item["fits"].items():
        likely = item.get("likely", {}).get(cause)
        if held is False and likely is not None and likely >= SURE:
            return (
                f"You held it {likely:.0%} likely that the result would fit {cause}, and it did "
                "not. Check that the measurement is right, then ask what you took for granted."
            )
    return None


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _key(item: dict[str, Any]) -> str:
    """The name a check is counted under. Changes are counted together: each is made for its own
    cause, so what they have in common is only that they show whether it was the right one."""

    return CHANGE if item.get("change") else check_of(item["measure"])


def _rounded(chances: dict[str, float]) -> dict[str, float]:
    return {name: round(chance, 2) for name, chance in chances.items()}


def _share(counts: list[list[int]]) -> float:
    return (sum(row[True] for row in counts) + 1) / (sum(map(sum, counts)) + 2)


def _level(likely: float) -> int:
    return sum(likely >= edge for edge in LEVELS)


def _entropy(chance: float) -> float:
    if chance in (0.0, 1.0):
        return 0.0
    return -chance * math.log2(chance) - (1 - chance) * math.log2(1 - chance)


__all__ = ["Experience", "check_of", "kind_of", "said_and_came", "surprise", "tested"]
