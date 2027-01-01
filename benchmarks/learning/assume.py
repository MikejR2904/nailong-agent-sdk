"""Do counts of which kinds of assumptions turn out wrong help on a flow never seen?

A piece of work rests on six assumptions. Each has a kind, the minutes lost if it is wrong, and the
minutes a test takes. A test always tells the truth and prevents the loss. The record holds
assumptions settled in other flows; the flow under test starts with none of its own and adds what
it tests as it goes. An assumption that was not tested also becomes known, when the work fails or
ends, so it counts as well.

Whether kinds carry over from one flow to another is the premise, and this program cannot show it.
It is therefore varied: ``alike`` is the share of a kind's rate that all flows have in common. At 0
each flow has rates of its own and the record of others can only mislead. Only the ranking of the
app, ``KindRecord``, is used; no model is called and no files are written.

    apps/nailong_cli/.venv/Scripts/python -m benchmarks.learning.assume
"""

from __future__ import annotations

import random
import sys
from collections.abc import Callable
from dataclasses import dataclass
from statistics import mean, stdev

from nailong_cli.assumptions import KINDS, KindRecord

NAMES = tuple(KINDS)
PER_WORK = 6
WORKS = 15
OTHER_FLOWS = 5
PER_FLOW = 30
FLOWS = 400
FIRST = 9_000
ALIKE = (1.0, 0.5, 0.0)
REWORK = (10, 30, 90, 240)
TEST = (1, 5, 15, 40)
RATES = (0.02, 0.05, 0.1, 0.2, 0.5, 0.8)

Settled = list[tuple[str, bool]]
Others = list[tuple[str, str, bool]]
Choice = Callable[[list[dict], Settled, Others, dict[str, float]], list[dict]]


@dataclass(frozen=True)
class World:
    common: dict[str, float]
    alike: float

    def flow(self, rng: random.Random) -> dict[str, float]:
        return {
            kind: self.alike * rate + (1 - self.alike) * rng.choice(RATES)
            for kind, rate in self.common.items()
        }


def assumption(rng: random.Random, rates: dict[str, float], number: int) -> dict:
    kind = rng.choice(NAMES)
    return {
        "id": f"a-{number:04d}",
        "kind": kind,
        "rework_minutes": rng.choice(REWORK),
        "test_minutes": rng.choice(TEST),
        "wrong": rng.random() < rates[kind],
    }


def _nothing(work, here, elsewhere, rates):
    return []


def _everything(work, here, elsewhere, rates):
    return work


def _no_record(work, here, elsewhere, rates):
    return KindRecord([], []).by_worth(work)


def _own_only(work, here, elsewhere, rates):
    return KindRecord(here, []).by_worth(work)


def _no_kinds(work, here, elsewhere, rates):
    record = KindRecord(
        [("other", x) for _, x in here], [(flow, "other", x) for flow, _, x in elsewhere]
    )
    return record.by_worth([{**item, "kind": "other"} for item in work])


def _kinds(work, here, elsewhere, rates):
    return KindRecord(here, elsewhere).by_worth(work)


def _always_carried(work, here, elsewhere, rates):
    record = KindRecord(here, elsewhere)
    record.carries_over = 1.0
    return record.by_worth(work)


def _true_rates(work, here, elsewhere, rates):
    return [i for i in work if rates[i["kind"]] * i["rework_minutes"] > i["test_minutes"]]


WAYS: dict[str, Choice] = {
    "test nothing": _nothing,
    "test everything": _everything,
    "no record": _no_record,
    "this flow's record only": _own_only,
    "both records, kinds ignored": _no_kinds,
    "both records, by kind": _kinds,
    "the same, always carried over": _always_carried,
    "true rates known": _true_rates,
}


def minutes(work: list[dict], tested: list[dict]) -> int:
    names = {item["id"] for item in tested}
    return sum(
        item["test_minutes"] if item["id"] in names else item["rework_minutes"] * item["wrong"]
        for item in work
    )


def one_flow(seed: int, alike: float) -> dict[str, tuple[float, float]]:
    """Minutes per piece of work for each way: over the whole flow, and for its first piece."""

    rng = random.Random(seed)
    world = World({kind: rng.choice(RATES) for kind in NAMES}, alike)
    elsewhere: Others = []
    for flow in range(OTHER_FLOWS):
        rates = world.flow(rng)
        for number in range(PER_FLOW):
            item = assumption(rng, rates, number)
            elsewhere.append((str(flow), item["kind"], item["wrong"]))
    rates = world.flow(rng)
    works = [[assumption(rng, rates, n) for n in range(PER_WORK)] for _ in range(WORKS)]
    found = {}
    for name, choose in WAYS.items():
        here: Settled = []
        lost = []
        for work in works:
            lost.append(minutes(work, choose(work, here, elsewhere, rates)))
            here += [(item["kind"], item["wrong"]) for item in work]
        found[name] = (mean(lost), float(lost[0]))
    return found


def saved(rows: list[dict[str, tuple[float, float]]], way: str, against: str, at: int) -> str:
    """The share of time saved, with the 95% interval of the mean difference between flows."""

    base = mean(row[against][at] for row in rows)
    gaps = [(row[against][at] - row[way][at]) / base for row in rows]
    spread = 1.96 * stdev(gaps) / len(gaps) ** 0.5
    return f"{mean(gaps):+.1%} (± {spread:.1%})"


def main(first: int = FIRST) -> None:
    for alike in ALIKE:
        rows = [one_flow(first + number, alike) for number in range(FLOWS)]
        print(f"\nShare of each kind's rate that flows have in common: {alike:.0%}")
        for way in WAYS:
            first, whole = (mean(row[way][at] for row in rows) for at in (1, 0))
            print(f"  {way:30} first piece {first:6.1f} min, all {whole:6.1f} min")
        for against in (
            "no record",
            "the same, always carried over",
            "both records, kinds ignored",
            "this flow's record only",
        ):
            print(
                f"  by kind, against {against}: first "
                f"{saved(rows, 'both records, by kind', against, 1)}, all "
                f"{saved(rows, 'both records, by kind', against, 0)}"
            )


if __name__ == "__main__":
    main(*map(int, sys.argv[1:]))
