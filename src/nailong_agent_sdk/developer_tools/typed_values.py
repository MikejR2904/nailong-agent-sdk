# Copyright (c) 2026 David Michael Indraputra

"""Read values out of text as typed, normalised values, and say whether a number could have been
computed from numbers the agent was given.

A value found in an output is compared with what the agent was given by what it is, not how it was
written: ``$1,200``, ``1200 USD`` and ``1.2k dollars`` are one amount, ``March 3, 2026`` and
``2026-03-03`` one date. A number that is not among the given ones is then asked whether it is a
sum, difference, product, ratio, percentage or mean of them, so a total the agent worked out is not
reported as a choice it made.
"""

from __future__ import annotations

import bisect
import itertools
import re
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal, DivisionByZero, InvalidOperation
from enum import StrEnum
from urllib.parse import urlsplit, urlunsplit

from ..foundations.contracts import StrictModel

MAX_PAIR_POOL = 40
MAX_SUBSET_POOL = 12
MAX_SUBSET_SIZE = 4
_URL = re.compile(r"https?://[^\s\"'<>)\]]+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONTHS = (
    "january february march april may june july august september october november december".split()
)
_MONTH = "|".join(sorted({*_MONTHS, *(name[:3] for name in _MONTHS)}, key=len, reverse=True))
_MONTH_FIRST = re.compile(
    rf"\b({_MONTH})\.? (\d{{1,2}})(?:st|nd|rd|th)?,? (\d{{4}})\b", re.IGNORECASE
)
_DAY_FIRST = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th)? ({_MONTH})\.?,? (\d{{4}})\b", re.IGNORECASE
)
_QUOTED = re.compile(r'"([^"\n]{3,60})"')
_NUMBER = re.compile(
    r"(?<![\w.])(?P<symbol>[$€£])?\s?(?P<digits>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:(?P<attached>[kKMB]|bn)|\s(?P<word>thousand|million|billion))?"
    r"(?:\s?(?P<unit>%|percent\b|USD\b|EUR\b|GBP\b))?(?![\w])"
)
_SCALE = {"k": 3, "m": 6, "b": 9, "bn": 9, "thousand": 3, "million": 6, "billion": 9}
_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP"}
_LABEL = re.compile(r"([A-Za-z][\w ]{0,30}?)\s*[:=]\s*$")


class ValueKind(StrEnum):
    """What a value is, which decides how two spellings of it are compared."""

    NUMBER = "number"
    MONEY = "money"
    PERCENT = "percent"
    DATE = "date"
    URL = "url"
    EMAIL = "email"
    TEXT = "text"


class TypedValue(StrictModel):
    """One value as written and as normalised: ``key`` is the same for two spellings of it."""

    kind: ValueKind
    raw: str
    canonical: str
    slot: str | None = None
    amount: str | None = None
    quantum: str | None = None

    @property
    def key(self) -> str:
        return f"{self.kind.value}:{self.canonical}"


def extract_values(text: str, *, slot: str | None = None, numbers: bool = True) -> list[TypedValue]:
    """The typed values in a text, each once: dates, URLs, email addresses and quoted text, and
    with ``numbers`` also amounts of money, percentages and plain numbers.

    A number inside a date, URL or email address is not read again as a number. ``slot`` names
    where the text sits when the caller knows (a JSON key, a column); without it the words before
    a ``label:`` are used.
    """

    found: list[TypedValue] = []
    masked = text
    for kind, rule in ((ValueKind.URL, _URL), (ValueKind.EMAIL, _EMAIL)):
        for match in rule.finditer(text):
            found.append(_text_value(kind, match.group(0), _label(text, match.start(), slot)))
            masked = _blank(masked, match.start(), match.end())
    for stamp, start, end in _dates(text):
        found.append(
            TypedValue(
                kind=ValueKind.DATE,
                raw=text[start:end],
                canonical=stamp.isoformat(),
                slot=_label(text, start, slot),
            )
        )
        masked = _blank(masked, start, end)
    taken = {item.raw.lower() for item in found}
    for match in _QUOTED.finditer(text):
        if match.group(1).lower() in taken:
            continue
        found.append(_text_value(ValueKind.TEXT, match.group(1), _label(text, match.start(), slot)))
    if numbers:
        for match in _NUMBER.finditer(masked):
            value = _number(match, _label(masked, match.start(), slot))
            if value is not None:
                found.append(value)
    return list({item.key + "|" + item.raw: item for item in found}.values())


def slot_of(atom_id: str) -> str | None:
    """The name an atom carries: the last key of a JSON pointer or the column of a CSV cell
    (``row:column``), else nothing."""

    cell = re.fullmatch(r"\d+:(.+)", atom_id)
    if cell:
        return cell.group(1)
    if not atom_id.startswith("/"):
        return None
    last = atom_id.rstrip("/").rsplit("/", 1)[-1]
    return last.replace("~1", "/").replace("~0", "~") or None


def normalise_url(raw: str) -> str:
    """The address with its scheme and host in lower case, no trailing punctuation or slash."""

    trimmed = raw.rstrip(".,;:!?)]'\"")
    parts = urlsplit(trimmed)
    path = parts.path.rstrip("/")
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), path, parts.query, parts.fragment)
    )


class Derivation(StrictModel):
    """How a number follows from the given ones: ``result = operation(operands)``."""

    result: str
    operation: str
    operands: list[str]

    def __str__(self) -> str:
        if not self.operands:
            return f"{self.result} = {self.operation}"
        return f"{self.result} = {self.operation} of {', '.join(self.operands)}"


class ValueClosure:
    """The numbers that follow from a set of given numbers in one step.

    A step is a sum, difference, product, ratio, percentage of, ratio as a percentage, or mean of
    the given numbers (sums and means of up to four at once), or a count of how many there are or
    of the items in the text. A number matches when it is within half a unit of its last written
    digit. The pool is cut at ``MAX_PAIR_POOL`` numbers for pairs and ``MAX_SUBSET_POOL`` for sums
    and means of three or four, and ``truncated`` says so. The more numbers there are, the more
    values some combination lands on by chance, so a derivation is a reason to look less closely
    at a value, not proof that the agent computed it.
    """

    def __init__(self, given: Iterable[Decimal], counts: Iterable[int] = ()) -> None:
        pool = list(dict.fromkeys(given))
        self.truncated = len(pool) > MAX_SUBSET_POOL
        self._pool = pool[:MAX_PAIR_POOL]
        self._counts = sorted({int(item) for item in counts if item > 0})
        self._table: list[tuple[Decimal, str, tuple[int, ...]]] = []
        self._build()
        self._table.sort(key=lambda item: item[0])
        self._values = [item[0] for item in self._table]

    def explain(self, value: Decimal, quantum: Decimal) -> Derivation | None:
        """A derivation of ``value`` from the given numbers, or None if there is not one."""

        tolerance = quantum / 2
        low = bisect.bisect_left(self._values, value - tolerance)
        high = bisect.bisect_right(self._values, value + tolerance)
        if low >= high:
            return None
        _, operation, picks = self._table[low]
        operands = [_plain(self._pool[i]) for i in picks]
        return Derivation(result=_plain(value), operation=operation, operands=operands)

    def _add(self, value: Decimal, operation: str, picks: tuple[int, ...]) -> None:
        self._table.append((value, operation, picks))

    def _build(self) -> None:
        pool = self._pool
        for i, a in enumerate(pool):
            self._add(a, "given", (i,))
            self._add(a * 100, "given as a percentage", (i,))
            self._add(a / 100, "given as a fraction", (i,))
            for j, b in enumerate(pool):
                if i < j:
                    self._add(a + b, "sum", (i, j))
                    self._add(a * b, "product", (i, j))
                if i != j:
                    self._add(a - b, "difference", (i, j))
                    self._add(a * b / 100, "percentage", (i, j))
                    for operation, ratio in (("ratio", _divide(a, b)),):
                        if ratio is not None:
                            self._add(ratio, operation, (i, j))
                            self._add(ratio * 100, "ratio as a percentage", (i, j))
        small = range(min(len(pool), MAX_SUBSET_POOL))
        for size in range(3, MAX_SUBSET_SIZE + 1):
            for picks in itertools.combinations(small, size):
                total = sum((pool[i] for i in picks), Decimal(0))
                self._add(total, "sum", picks)
                self._add(total / size, "mean", picks)
        for picks in itertools.combinations(small, 2):
            self._add((pool[picks[0]] + pool[picks[1]]) / 2, "mean", picks)
        if len(pool) > 4:
            everything = tuple(range(len(pool)))
            self._add(sum(pool, Decimal(0)), "sum", everything)
            self._add(sum(pool, Decimal(0)) / len(pool), "mean", everything)
        for count in [*self._counts, len(pool)]:
            self._add(Decimal(count), f"count ({count} items)", ())


def closure_of(given: Sequence[TypedValue], counts: Iterable[int] = ()) -> ValueClosure:
    """The closure over the numbers among ``given``; a percentage also gives its fraction."""

    pool: list[Decimal] = []
    for item in given:
        if item.amount is None:
            continue
        amount = Decimal(item.amount)
        pool.append(amount)
        if item.kind is ValueKind.PERCENT:
            pool.append(amount / 100)
    return ValueClosure(pool, counts)


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f") if value else "0"


def _divide(a: Decimal, b: Decimal) -> Decimal | None:
    try:
        return a / b
    except (DivisionByZero, InvalidOperation):
        return None


def _blank(text: str, start: int, end: int) -> str:
    return text[:start] + " " * (end - start) + text[end:]


def _label(text: str, start: int, slot: str | None) -> str | None:
    if slot is not None:
        return slot
    found = _LABEL.search(text[max(0, start - 40) : start])
    return found.group(1).strip() if found else None


def _text_value(kind: ValueKind, raw: str, slot: str | None) -> TypedValue:
    if kind is ValueKind.URL:
        trimmed = raw.rstrip(".,;:!?)]'\"")
        return TypedValue(kind=kind, raw=trimmed, canonical=normalise_url(trimmed), slot=slot)
    if kind is ValueKind.EMAIL:
        return TypedValue(kind=kind, raw=raw, canonical=raw.lower(), slot=slot)
    return TypedValue(kind=kind, raw=raw, canonical=" ".join(raw.split()).casefold(), slot=slot)


def _dates(text: str) -> list[tuple[date, int, int]]:
    found: list[tuple[date, int, int]] = []
    for match in _ISO_DATE.finditer(text):
        stamp = _calendar(match.group(1), match.group(2), match.group(3))
        if stamp is not None:
            found.append((stamp, match.start(), match.end()))
    for match in _MONTH_FIRST.finditer(text):
        stamp = _calendar(match.group(3), _month(match.group(1)), match.group(2))
        if stamp is not None:
            found.append((stamp, match.start(), match.end()))
    for match in _DAY_FIRST.finditer(text):
        stamp = _calendar(match.group(3), _month(match.group(2)), match.group(1))
        if stamp is not None:
            found.append((stamp, match.start(), match.end()))
    return found


def _month(name: str) -> str:
    lowered = name.lower()
    return str(next(i for i, month in enumerate(_MONTHS, 1) if month.startswith(lowered[:3])))


def _calendar(year: str, month: str, day: str) -> date | None:
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def _number(match: re.Match[str], slot: str | None) -> TypedValue | None:
    digits = match.group("digits")
    try:
        written = Decimal(digits.replace(",", ""))
    except InvalidOperation:
        return None
    scale = match.group("attached") or match.group("word")
    exponent = _SCALE.get(scale.lower() if scale else "", 0)
    amount = written.scaleb(exponent)
    decimals = len(digits.split(".")[1]) if "." in digits else 0
    quantum = Decimal(1).scaleb(exponent - decimals)
    unit = (match.group("unit") or "").upper()
    currency = _SYMBOLS.get(match.group("symbol") or "") or (
        unit if unit in {"USD", "EUR", "GBP"} else None
    )
    if currency is not None:
        kind, canonical = ValueKind.MONEY, f"{currency} {_plain(amount)}"
    elif unit in {"%", "PERCENT"}:
        kind, canonical = ValueKind.PERCENT, _plain(amount)
    else:
        kind, canonical = ValueKind.NUMBER, _plain(amount)
    return TypedValue(
        kind=kind,
        raw=match.group(0).strip(),
        canonical=canonical,
        slot=slot,
        amount=_plain(amount),
        quantum=_plain(quantum),
    )
