"""Send questions to one paid model, keep every answer on disk, and stop at a spending limit.

The limit covers everything ever paid through one ledger file, not one run of the program. An
answer already on disk is not asked for again. ``most_price`` (dollars per million tokens in and
out) keeps the service from passing a question to a dearer host of the same model. The model's
private reasoning is not requested.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

URL = "https://openrouter.ai/api/v1/chat/completions"
WORST_CALL = 0.012


class LimitReached(RuntimeError):
    """The next call could pass the spending limit."""


@dataclass
class Asker:
    model: str
    ledger: Path
    limit: float
    effort: str = "medium"
    most_tokens: int = 9_000
    worst_call: float = WORST_CALL
    most_price: tuple[float, float] | None = None
    temperature: float = 0.0
    waiting: int = 0
    spent: float = 0.0
    kept: dict[str, str] = field(default_factory=dict)
    lock: Any = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        if self.ledger.exists():
            for line in self.ledger.read_text(encoding="utf-8").splitlines():
                entry = json.loads(line)
                self.spent += entry["cost"]
                if entry["answer"]:
                    self.kept[entry["key"]] = entry["answer"]

    def key(self, question: str, draw: int = 0) -> str:
        again = f"|draw {draw}" if draw else ""
        return hashlib.sha256(f"{self.model}|{self.effort}|{question}{again}".encode()).hexdigest()

    def ask(self, question: str, draw: int = 0) -> str:
        """The answer, or an empty text when the service gave none.

        A new ``draw`` asks the same question afresh, which says something only above temperature 0.
        """

        key = self.key(question, draw)
        with self.lock:
            if key in self.kept:
                return self.kept[key]
            if self.spent + (self.waiting + 1) * self.worst_call > self.limit:
                raise LimitReached(f"spent {self.spent:.4f} of {self.limit:.2f} dollars")
            self.waiting += 1
        answer, cost, tokens = "", self.worst_call, {}
        try:
            reply = self._send(question)
            usage = reply.get("usage") or {}
            cost = float(usage.get("cost", self.worst_call))
            tokens = {name: usage.get(name) for name in ("prompt_tokens", "completion_tokens")}
            answer = reply["choices"][0]["message"].get("content") or ""
        except urllib.error.HTTPError as error:
            cost = 0.0
            tokens = {"status": error.code}
        except (OSError, ValueError, KeyError, IndexError) as error:
            tokens = {"error": type(error).__name__}
        with self.lock:
            self.waiting -= 1
            self.spent += cost
            if answer:
                self.kept[key] = answer
            with self.ledger.open("a", encoding="utf-8") as file:
                file.write(json.dumps({"key": key, "cost": cost, "answer": answer} | tokens) + "\n")
        return answer

    def ask_all(self, questions: list[str], workers: int = 8) -> list[str]:
        with ThreadPoolExecutor(workers) as pool:
            return list(pool.map(self.ask, questions))

    def _send(self, question: str) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": question}],
            "reasoning": {"effort": self.effort, "exclude": True},
            "max_tokens": self.most_tokens,
            "temperature": self.temperature,
            "usage": {"include": True},
        }
        if self.temperature == 0:
            body["seed"] = 1
        if self.most_price:
            prompt, completion = self.most_price
            body["provider"] = {
                "sort": "price",
                "max_price": {"prompt": prompt, "completion": completion},
            }
        request = urllib.request.Request(
            URL,
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=180) as reply:
            found: dict[str, Any] = json.loads(reply.read())
            return found
