"""Results that a check found wrong: what was wrong, where it began, what it reached, what fixed it.

An answer tells the story of the agent that wrote it. An error is told by the check that refused a
result or by the withdrawal of one already used, both of which stand in the signed record. They are
kept here so that lessons can be drawn from them. An error counts for as long as the record agrees:
when the result is found right after all, the error is taken back and so is what rests on it.
Replays can add the cause: the turns that decided the outcome, as `/causes` proved it.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from nailong_agent_sdk.developer_tools.lineage_records import MEMORY_REF

from .discoveries import LOCK_STALE_SECONDS, LOCK_WAIT_SECONDS
from .ranking import rank
from .run_status import RunStatus
from .storage import append_durably, exclusive

MAX_TEXT = 1_000
SHOWN = 3
FIELDS = ("request", "task", "reason", "wrong_text", "began_in", "reached", "cause", "fix")


class PastErrors:
    def __init__(self, directory: Path, status: RunStatus | None = None) -> None:
        self._path = directory / "journal.jsonl"
        self._status = status

    def record(
        self,
        *,
        plan: str,
        request: str,
        task: str,
        reason: str,
        run_id: str,
        wrong_text: tuple[str, ...] = (),
        began_in: tuple[str, ...] = (),
        reached: tuple[str, ...] = (),
    ) -> str:
        """Keep one error; the same run is kept once, and a later call adds what it reached."""

        with self._locked():
            states = self._states()
            known = next((item for item in states.values() if item["run_id"] == run_id), None)
            ident = known["id"] if known is not None else f"e-{len(states) + 1:04d}"
            self._write(
                "found",
                ident,
                plan=plan,
                request=request[:MAX_TEXT],
                task=task,
                reason=reason[:MAX_TEXT],
                run_id=run_id,
                wrong_text=[text[:MAX_TEXT] for text in wrong_text],
                began_in=list(began_in),
                reached=list(reached),
            )
        return ident

    def fixed(self, plan: str, task: str, run_id: str, answer: str) -> None:
        """A later attempt at the task was accepted by a check."""

        with self._locked():
            for state in self._states().values():
                same = state["plan"] == plan and state["task"] == task
                if same and "fixed_by" not in state and state["run_id"] != run_id:
                    self._write("fixed", state["id"], fixed_by=run_id, fix=answer[:MAX_TEXT])

    def explained(self, ident: str, cause: str, decided_by: list[int]) -> None:
        """Replays proved which turns of the run made the result wrong."""

        with self._locked():
            self.get(ident)
            self._write("explained", ident, cause=cause[:MAX_TEXT], decided_by=decided_by)

    def get(self, ident: str) -> dict[str, Any]:
        states = self._states()
        if ident not in states:
            raise ValueError(f'There is no error "{ident}"; ids: {sorted(states)}.')
        return states[ident]

    def listing(self) -> list[dict[str, Any]]:
        """The errors that still count, the oldest first."""

        return [item for item in self._states().values() if not item["taken_back"]]

    def search(self, query: str) -> list[dict[str, Any]]:
        texts = {item["id"]: self.text(item) for item in self.listing()}
        return [self.brief(self.get(ident)) for ident, _ in rank(query, texts)[:SHOWN]]

    @staticmethod
    def text(state: dict[str, Any]) -> str:
        return "\n".join(
            "\n".join(value) if isinstance(value, list) else value
            for name in FIELDS
            if (value := state.get(name))
        )

    @staticmethod
    def brief(state: dict[str, Any]) -> dict[str, Any]:
        shown = {name: state[name] for name in FIELDS if state.get(name)}
        return {MEMORY_REF: f"error:{state['id']}", "id": state["id"], **shown}

    def _states(self) -> dict[str, dict[str, Any]]:
        states: dict[str, dict[str, Any]] = {}
        lines = self._path.read_text(encoding="utf-8").splitlines() if self._path.is_file() else []
        for number, line in enumerate(lines, 1):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                if number < len(lines):
                    raise ValueError(
                        f"Line {number} of {self._path} is not JSON; repair it."
                    ) from None
                continue
            event.pop("event")
            before = states.get(event["id"], {})
            states[event["id"]] = {
                **before,
                **{k: v for k, v in event.items() if v or k not in before},
            }
        for state in states.values():
            run_id = state["run_id"]
            state["taken_back"] = self._status is not None and self._status.cleared(run_id)
        return states

    def _write(self, kind: str, ident: str, **fields: Any) -> None:
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        line = {"event": kind, "id": ident, "at": stamp, **fields}
        append_durably(self._path, json.dumps(line, separators=(",", ":")))

    def _locked(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        return exclusive(
            self._path.parent / ".lock",
            wait=LOCK_WAIT_SECONDS,
            stale=LOCK_STALE_SECONDS,
            what="past errors",
        )


__all__ = ["PastErrors"]
