"""The files that what was learned is kept in: one event a line, each sealed as it is written.

A lesson, a finding or a plan's result is trusted by later runs, so it matters that this program
wrote it. Each line carries a seal, made with the key of this computer over the event and the seal
before it. How many lines there were and the last seal are also kept outside the project, so a
line that was changed, added by hand or taken away is noticed. Then nothing in the file is used
and nothing is added to it until a person has looked and says that it is right as it is now. The
same holds for a file that comes from another computer or from before lines were sealed.

This finds changes made by other programs, not by one that reads the key: the key belongs to the
same user of the computer.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from nailong_agent_sdk.agent.run_checkpointer import anchor_home, local_signer, run_origin
from nailong_agent_sdk.foundations.atomic_io import read_text_retrying
from nailong_agent_sdk.foundations.hashing import canonical_json

from .storage import append_durably, atomic_write, exclusive

SEAL = "seal"
_DOMAIN = b"nailong-journal-v1\n"
_NUMBERED = re.compile(r"([a-z]-)(\d{4,})")


class JournalChanged(ValueError):
    """The file is not as this program left it."""


class Journal:
    """One file of events. Whoever adds to it holds the lock of its store."""

    def __init__(self, path: Path, what: str) -> None:
        self.path = path
        self.what = what
        self._sealed: tuple[str, int] = ("", 0)

    def read(self) -> list[dict[str, Any]]:
        """The events, or none of them while ``problem`` has something to say."""

        lines, problem = self._look()
        return [] if problem else [_bare(line) for line in lines]

    def require(self) -> list[dict[str, Any]]:
        """The events; an error when they cannot be relied on."""

        lines, problem = self._look()
        if problem:
            raise JournalChanged(problem)
        return [_bare(line) for line in lines]

    def readable(self) -> list[dict[str, Any]]:
        """Every event that can be read, whether or not this program wrote it."""

        return [_bare(line) for line in _rows(self._text())[0]]

    def problem(self) -> str | None:
        return self._look()[1]

    def append(self, event: dict[str, Any]) -> None:
        lines, problem = self._look()
        if problem:
            raise JournalChanged(problem)
        before = lines[-1][SEAL] if lines else ""
        sealed = {**event, SEAL: self._seal(event, before)}
        append_durably(self.path, json.dumps(sealed, separators=(",", ":")))
        self._keep_head(len(lines) + 1, sealed[SEAL])

    def new_names(self, other: Journal) -> dict[str, str]:
        """Names for what another file began under a name that means something else here. Both
        count on from the same number when they began as copies of each other."""

        here, there = _begun(self.require()), _begun(other.require())
        taken, names = {*here, *there}, {}
        for name, event in there.items():
            if name in here and here[name] != event and (numbered := _NUMBERED.fullmatch(name)):
                kind = numbered[1]
                used = [int(m[2]) for m in map(_NUMBERED.fullmatch, taken) if m and m[1] == kind]
                names[name] = f"{kind}{max(used) + 1:04d}"
                taken.add(names[name])
        return names

    def take_over(self, other: Journal, names: Mapping[str, str] | None = None) -> int:
        """Add what another file of the same kind has and this one has not, sealed anew. ``names``
        are the new names of things, here and in the other files that came with it."""

        with exclusive(self.path.parent / ".lock", wait=10.0, stale=60.0, what=self.what):
            known = {canonical_json(event) for event in self.require()}
            new = [event for event in other.require() if canonical_json(event) not in known]
            for event in new:
                self.append(_renamed(event, names or {}))
        return len(new)

    def trust(self) -> str | None:
        """Seal the file as it is now, because a person looked at it. What was there before is
        kept beside it; its name comes back, or None when nothing had to change."""

        if self.problem() is None:
            return None
        events = [_bare(line) for line in _rows(self._text(), rescue=True)[0]]
        kept = None
        if self.path.is_file():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            kept = self.path.with_name(f"{self.path.name}.before-{stamp}")
            kept.write_bytes(self.path.read_bytes())
        before, text = "", []
        for event in events:
            before = self._seal(event, before)
            text.append(json.dumps({**event, SEAL: before}, separators=(",", ":")) + "\n")
        atomic_write(self.path, "".join(text))
        self._keep_head(len(events), before)
        return kept.name if kept is not None else "nothing"

    def moved_here(self) -> None:
        """Take the file as the one that belongs at this place, after a copy or a restore that a
        person asked for. Its lines must still carry their seals."""

        self._head().unlink(missing_ok=True)
        lines, problem = self._look()
        if lines and problem is None:
            self._keep_head(len(lines), lines[-1][SEAL])

    def _look(self) -> tuple[list[dict[str, Any]], str | None]:
        head = self._last_known()
        text = self._text()
        lines, unreadable = _rows(text)
        problem = self._why_not(text, lines, unreadable, head)
        if problem is not None:
            problem = (
                f"The {self.what} in {self.path} are not used: {problem}. Look at the file; if it "
                "is right as it is now, a person can accept it with /memory trust."
            )
        return lines, problem

    def _why_not(
        self,
        text: str,
        lines: list[dict[str, Any]],
        unreadable: int,
        head: dict[str, Any] | None,
    ) -> str | None:
        if unreadable:
            return f"line {unreadable} is not JSON"
        without = [number for number, line in enumerate(lines, 1) if SEAL not in line]
        if len(without) == len(lines) and lines:
            return (
                f"none of the {len(lines)} lines has a seal, so they are from before lines were "
                "sealed or were not written by this program"
            )
        if without:
            return f"line {without[0]} has no seal, so this program did not write it"
        known = 0
        if self._sealed[1] and text.startswith(self._sealed[0]):
            known = min(self._sealed[1], len(lines))
        before = lines[known - 1][SEAL] if known else ""
        signer = local_signer() if lines[known:] else None
        for number, line in enumerate(lines[known:], known + 1):
            if line[SEAL] != self._seal(_bare(line), before, signer):
                return (
                    f"the seal of line {number} is wrong: it or a line before it was changed, "
                    "moved or removed, or the file is from another computer"
                )
            before = line[SEAL]
        if text.endswith("\n"):
            self._sealed = (text, len(lines))
        if head is None or not head["count"]:
            return None
        count = head["count"]
        if len(lines) < count or lines[count - 1][SEAL] != head[SEAL]:
            return f"there were {count} lines and {len(lines)} are left, or others took their place"
        return None

    def _text(self) -> str:
        if not self.path.is_file():
            return ""
        return self.path.read_text(encoding="utf-8", errors="replace")

    def _seal(self, event: dict[str, Any], before: str, signer: Any = None) -> str:
        body = canonical_json([self.what, before, json.loads(json.dumps(event))])
        return (signer or local_signer()).sign(_DOMAIN + body.encode("utf-8"))

    def _head(self) -> Path:
        return anchor_home() / "journals" / f"{run_origin(self.path)}.json"

    def _last_known(self) -> dict[str, Any] | None:
        path = self._head()
        return json.loads(read_text_retrying(path)) if path.is_file() else None

    def _keep_head(self, count: int, seal: str) -> None:
        kept = {"file": str(self.path.resolve()), "count": count, SEAL: seal}
        atomic_write(self._head(), json.dumps(kept))


def project_journals(state_root: Path) -> list[Journal]:
    """The sealed files under the ``.nailong`` of a project."""

    found = [
        Journal(state_root / folder / "journal.jsonl", what)
        for folder, what in (
            ("lessons", "lessons"),
            ("discoveries", "discoveries"),
            ("errors", "past errors"),
            ("inquiries", "inquiries"),
            ("assumptions", "assumptions"),
            ("project", "project state"),
        )
    ]
    found.append(Journal(state_root / "status" / "withdrawn.jsonl", "withdrawn results"))
    plans = state_root / "tasks"
    names = sorted(plans.glob("plan-*.jsonl")) if plans.is_dir() else []
    return [*found, *(Journal(path, "steps of a plan") for path in names)]


def _rows(text: str, rescue: bool = False) -> tuple[list[dict[str, Any]], int]:
    """The events and the number of the first line that is none. A last line that a crash cut
    off is left out. ``rescue`` finds the event behind a cut one on the same line."""

    found: list[dict[str, Any]] = []
    unreadable = 0
    rows = text.split("\n")
    for number, row in enumerate(rows, 1):
        if not row.strip():
            continue
        event = _event(row)
        if event is None and rescue:
            event = _event(row[max(row.rfind('{"event"'), row.rfind('{"at"')) :])
        if event is not None:
            found.append(event)
        elif number < len(rows):
            unreadable = unreadable or number
    return found, unreadable


def _event(row: str) -> dict[str, Any] | None:
    try:
        event = json.loads(row)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


def _begun(events: list[dict[str, Any]]) -> dict[str, str]:
    """The first event of each thing."""

    found: dict[str, str] = {}
    for event in events:
        if isinstance(name := event.get("id"), str):
            found.setdefault(name, canonical_json(event))
    return found


def _renamed(value: Any, names: Mapping[str, str]) -> Any:
    """The same with new names, where a text is a name, or a name behind what it is the name of."""

    if isinstance(value, dict):
        return {key: _renamed(item, names) for key, item in value.items()}
    if isinstance(value, list):
        return [_renamed(item, names) for item in value]
    if not isinstance(value, str):
        return value
    kind, colon, name = value.rpartition(":")
    return f"{kind}{colon}{names[name]}" if name in names else value


def _bare(line: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in line.items() if key != SEAL}


__all__ = ["Journal", "JournalChanged", "project_journals"]
