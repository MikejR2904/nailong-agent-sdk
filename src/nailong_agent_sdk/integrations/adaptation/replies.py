# Copyright (c) 2026 David Michael Indraputra

"""Read what a model said out of a provider's reply, for the three common reply shapes.

A reply is a JSON object, or the list of events of a streamed one. Reasoning is left out.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .plain import as_arguments


@dataclass(frozen=True)
class Said:
    text: str
    calls: tuple[tuple[str, dict[str, Any]], ...]


def said_by(reply: Any) -> Said | None:
    """The text and the calls of a reply, or None when its shape is not known."""

    if isinstance(reply, list):
        events = [item for item in reply if isinstance(item, dict)]
        return _responses_events(events) or _messages_events(events) or _chat_events(events)
    if not isinstance(reply, Mapping):
        return None
    if isinstance(reply.get("choices"), list):
        return _chat(item.get("message") for item in reply["choices"][:1])
    if isinstance(reply.get("output"), list):
        return _responses(reply["output"])
    if reply.get("type") == "message" and isinstance(reply.get("content"), list):
        return _blocks(reply["content"])
    return None


def _chat(messages: Iterable[Any]) -> Said | None:
    for message in messages:
        if not isinstance(message, Mapping):
            return None
        calls = [item.get("function") or {} for item in message.get("tool_calls") or []]
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(str(item.get("text", "")) for item in content)
        named = [(str(item.get("name")), as_arguments(item.get("arguments"))) for item in calls]
        return Said(content or "", tuple(named))
    return None


def _responses(output: list[Any]) -> Said:
    texts: list[str] = []
    calls: list[tuple[str, dict[str, Any]]] = []
    for item in output:
        kind = item.get("type")
        if kind == "message":
            texts.extend(str(part.get("text", "")) for part in item.get("content") or [])
        elif kind == "function_call":
            calls.append((str(item.get("name")), as_arguments(item.get("arguments"))))
    return Said("\n".join(texts), tuple(calls))


def _blocks(content: Iterable[Mapping[str, Any]]) -> Said:
    texts: list[str] = []
    calls: list[tuple[str, dict[str, Any]]] = []
    for block in content:
        if block.get("type") == "text":
            texts.append(str(block.get("text", "")))
        elif block.get("type") == "tool_use":
            calls.append((str(block.get("name")), as_arguments(block.get("input"))))
    return Said("\n".join(texts), tuple(calls))


def _responses_events(events: list[dict[str, Any]]) -> Said | None:
    for event in reversed(events):
        reply = event.get("response")
        if event.get("type") == "response.completed" and isinstance(reply, Mapping):
            return _responses(list(reply.get("output") or []))
    return None


def _messages_events(events: list[dict[str, Any]]) -> Said | None:
    blocks: dict[int, dict[str, Any]] = {}
    pieces: dict[int, list[str]] = {}
    for event in events:
        kind, index = event.get("type"), event.get("index")
        if kind == "content_block_start" and isinstance(index, int):
            blocks[index] = dict(event.get("content_block") or {})
            pieces[index] = []
        elif kind == "content_block_delta" and isinstance(index, int) and index in blocks:
            delta = event.get("delta") or {}
            pieces[index].append(str(delta.get("text") or delta.get("partial_json") or ""))
    if not blocks:
        return None
    for index, block in blocks.items():
        joined = "".join(pieces[index])
        if block.get("type") == "text":
            block["text"] = str(block.get("text", "")) + joined
        elif block.get("type") == "tool_use" and joined:
            block["input"] = joined
    return _blocks(blocks[index] for index in sorted(blocks))


def _chat_events(events: list[dict[str, Any]]) -> Said | None:
    text: list[str] = []
    calls: dict[int, dict[str, str]] = {}
    seen = False
    for event in events:
        for choice in (event.get("choices") or [])[:1]:
            seen = True
            delta = choice.get("delta") or {}
            text.append(delta.get("content") or "")
            for item in delta.get("tool_calls") or []:
                call = calls.setdefault(int(item.get("index", 0)), {"name": "", "arguments": ""})
                function = item.get("function") or {}
                call["name"] += function.get("name") or ""
                call["arguments"] += function.get("arguments") or ""
    if not seen:
        return None
    ordered = [calls[index] for index in sorted(calls)]
    return Said(
        "".join(text),
        tuple((item["name"], as_arguments(item["arguments"])) for item in ordered),
    )
