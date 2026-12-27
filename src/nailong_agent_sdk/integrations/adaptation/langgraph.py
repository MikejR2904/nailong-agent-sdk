# Copyright (c) 2026 David Michael Indraputra

"""Record a LangGraph or LangChain program through its callbacks.

Pass ``recorder.callback`` in ``config={"callbacks": [...]}`` of the outermost invocation. Every
node of the outermost graph becomes one agent run; an agent made with ``create_agent`` is one run
as a whole, also when a tool of another agent starts it.
"""

from __future__ import annotations

import threading
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ...foundations.hashing import canonical_hash
from .._utils import require_optional_module
from .coverage import Basis, Coverage, Sight, SupportLevel
from .gate import CallRefused
from .intake import Given, RunIntake, SentBy
from .plain import as_text, plain
from .versions import version_of

EXTRA = "langgraph"
_AGENT_MARK = "langchain_create_agent"
_GRAPH_NAME = "LangGraph"


def langgraph_coverage() -> Coverage:
    return Coverage(
        framework="langgraph",
        version=version_of("langgraph"),
        level=SupportLevel.TRACEABLE,
        sees=[Sight.AGENTS, Sight.MODEL_CALLS, Sight.TOOL_RESULTS, Sight.HANDOFFS],
        gaps=[
            "A plain function called inside a node, and not through a LangChain tool, is not seen.",
            "What a node received from another is inferred from the state keys both used, so a "
            "node counts as a receiver even when it ignored the value.",
            "A node that pauses for input is recorded as cancelled, and as a new run when resumed.",
        ],
    )


@dataclass
class _Node:
    run_id: str
    scope: str
    whole: bool = False


@dataclass
class _Call:
    node: _Node
    call_id: str
    tool: str
    arguments: Any


@dataclass
class _Scope:
    """Which run last wrote each state key, by the hash of what it wrote."""

    writers: dict[str, dict[str, str]] = field(default_factory=dict)


class LangGraphRecorder:
    def __init__(self, intake: RunIntake) -> None:
        self.intake = intake
        self.unplaced: list[str] = []
        self._place: dict[Any, _Node | None] = {}
        self._roots: dict[Any, str] = {}
        self._calls: dict[Any, _Call] = {}
        self._own: set[Any] = set()
        self._scopes: dict[str, _Scope] = {}
        self._lock = threading.RLock()
        self.callback = _callback(self)

    def tool_wrapper(self) -> Callable[[Any, Callable[[Any], Any]], Any]:
        """``wrap_tool_call`` for a ``ToolNode``: a refused call comes back to the model as a
        message, where the callback alone could only stop the program."""

        def wrap(request: Any, handler: Callable[[Any], Any]) -> Any:
            refused = self._refusal(request)
            return handler(request) if refused is None else refused

        return wrap

    def async_tool_wrapper(self) -> Callable[[Any, Callable[[Any], Awaitable[Any]]], Any]:
        async def wrap(request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
            refused = self._refusal(request)
            return await handler(request) if refused is None else refused

        return wrap

    def middleware(self) -> Any:
        """The same as middleware for ``create_agent``."""

        base = require_optional_module("langchain.agents.middleware", EXTRA).AgentMiddleware
        sync_wrap, async_wrap = self.tool_wrapper(), self.async_tool_wrapper()

        class Gate(base):  # type: ignore[misc, valid-type]
            def wrap_tool_call(self, request: Any, handler: Any) -> Any:
                return sync_wrap(request, handler)

            async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
                return await async_wrap(request, handler)

        return Gate()

    def _refusal(self, request: Any) -> Any | None:
        call = request.tool_call
        node = self._node_of(getattr(request.runtime, "config", None))
        if node is None:
            reason: str | None = (
                "The call belongs to no recorded run: pass the recorder's callback in the config "
                "of the outermost invocation."
            )
        else:
            reason = self.intake.ask(node.run_id, call["id"], call["name"], call["args"])
        if reason is None:
            return None
        messages = require_optional_module("langchain_core.messages", EXTRA)
        return messages.ToolMessage(
            content=f"Refused: {reason}",
            name=call["name"],
            tool_call_id=call["id"],
            status="error",
        )

    def _node_of(self, config: Mapping[str, Any] | None) -> _Node | None:
        manager = (config or {}).get("callbacks")
        with self._lock:
            return self._place.get(getattr(manager, "parent_run_id", None))

    def _chain_started(
        self, name: str, inputs: Any, uid: Any, parent: Any, metadata: Mapping[str, Any]
    ) -> None:
        with self._lock:
            agent = metadata.get("lc_agent_name") or name
            whole = metadata.get("ls_integration") == _AGENT_MARK
            if parent is None:
                scope = str(metadata.get("thread_id") or uid)
                self._roots[uid] = scope
                self._place[uid] = (
                    self._start(uid, agent, inputs, scope, whole=True) if whole else None
                )
                return
            caller = self._calls.get(parent)
            if caller is not None and name in {_GRAPH_NAME, agent if whole else _GRAPH_NAME}:
                sender = SentBy(caller.node.run_id, caller.call_id, caller.tool, _argument(caller))
                self._place[uid] = self._start(uid, agent, inputs, str(uid), sender, whole=whole)
                return
            scope_name = self._roots.get(parent)
            top = scope_name is not None and self._place.get(parent) is None
            if top and metadata.get("langgraph_node") == name:
                assert scope_name is not None
                self._place[uid] = self._start(uid, name, inputs, scope_name)
                return
            self._place[uid] = self._place.get(parent)

    def _start(
        self,
        uid: Any,
        agent: str,
        inputs: Any,
        scope: str,
        sender: SentBy | None = None,
        *,
        whole: bool = False,
    ) -> _Node:
        task = said(inputs)
        given = self.intake.answers_in(task) if sender is not None else self._sources(inputs, scope)
        run_id = self.intake.started(agent, task=task, sent_by=sender, given=given)
        self._own.add(uid)
        return _Node(run_id, scope, whole)

    def _sources(self, inputs: Any, scope: str) -> list[Given]:
        if not isinstance(inputs, Mapping):
            return self.intake.answers_in(said(inputs))
        known = self._scopes.get(scope, _Scope()).writers
        found: dict[str, Given] = {}
        for key, value in inputs.items():
            written = known.get(str(key), {})
            for piece in _pieces(value):
                writer = written.get(piece)
                if writer is not None and writer not in found:
                    found[writer] = Given(writer, basis=Basis.INFERRED)
        return list(found.values())

    def _chain_ended(self, uid: Any, outputs: Any) -> None:
        with self._lock:
            node = self._place.pop(uid, None)
            self._roots.pop(uid, None)
            if node is None or uid not in self._own:
                return
            self._own.discard(uid)
            update = _update(outputs)
            if isinstance(update, Mapping):
                writers = self._scopes.setdefault(node.scope, _Scope()).writers
                for key, value in update.items():
                    pieces = dict.fromkeys(_pieces(value), node.run_id)
                    if isinstance(value, list | tuple):
                        writers.setdefault(str(key), {}).update(pieces)
                    else:
                        writers[str(key)] = pieces
            self.intake.finished(node.run_id, _last(update) if node.whole else said(update))

    def _chain_failed(self, uid: Any, error: BaseException) -> None:
        with self._lock:
            node = self._place.pop(uid, None)
            self._roots.pop(uid, None)
            if node is None or uid not in self._own:
                return
            self._own.discard(uid)
            kinds = {kind.__name__ for kind in type(error).__mro__}
            text = f"{type(error).__name__}: {error}"
            if "ParentCommand" in kinds:
                self.intake.finished(node.run_id, said(_update(error.args[0])))
            elif "GraphInterrupt" in kinds:
                self.intake.finished(
                    node.run_id, status="cancelled", error=f"The node paused for input. {text}"
                )
            else:
                self.intake.finished(node.run_id, status="failed", error=text)

    def _model_ended(self, parent: Any, response: Any) -> None:
        with self._lock:
            node = self._place.get(parent)
            if node is None:
                self.unplaced.append("model call")
                return
            for options in response.generations[:1]:
                message = getattr(options[0], "message", None) if options else None
                calls = [
                    (item["id"] or f"call-{position}", item["name"], item["args"])
                    for position, item in enumerate(getattr(message, "tool_calls", None) or [])
                ]
                text = said(message) if message is not None else options[0].text
                self.intake.turn(node.run_id, calls=calls, text=text)

    def _tool_started(self, name: str, inputs: Any, uid: Any, parent: Any, call_id: Any) -> None:
        with self._lock:
            node = self._place.get(parent)
            if node is None:
                self.unplaced.append(f'tool "{name}"')
                if self.intake.gated:
                    raise ValueError(f'Tool "{name}" ran outside every recorded node.')
                return
            call = _Call(node, str(call_id or uid), name, inputs)
            self._calls[uid] = call
            self._place[uid] = node
        reason = self.intake.ask(node.run_id, call.call_id, name, inputs)
        if reason is not None:
            raise CallRefused(self.intake.proposed(node.run_id, call.call_id, name, inputs), reason)

    def _tool_ended(self, uid: Any, output: Any, error: BaseException | None = None) -> None:
        with self._lock:
            call = self._calls.pop(uid, None)
            self._place.pop(uid, None)
            if call is None:
                return
            failed = None if error is None else f"{type(error).__name__}: {error}"
            if getattr(output, "status", None) == "error":
                failed = said(output)
            self.intake.result(
                call.node.run_id,
                call.call_id,
                call.tool,
                call.arguments,
                output=getattr(output, "content", output),
                error=failed,
            )


def said(value: Any) -> str:
    """The text of a state, a message or a value, without the identifiers messages carry."""

    if value is None:
        return ""
    if isinstance(value, str):
        return value
    content = getattr(value, "content", None)
    if content is not None and hasattr(value, "type"):
        return content if isinstance(content, str) else as_text(getattr(value, "text", content))
    if isinstance(value, Mapping):
        parts = [(str(key), said(item)) for key, item in value.items() if item is not None]
        return parts[0][1] if len(parts) == 1 else "\n".join(f"{k}: {v}" for k, v in parts)
    if isinstance(value, list | tuple) and any(hasattr(item, "content") for item in value):
        return "\n".join(said(item) for item in value)
    return as_text(value)


def _last(outputs: Any) -> str:
    """What an agent made with ``create_agent`` answers: its structured response or last message."""

    if isinstance(outputs, Mapping):
        if outputs.get("structured_response") is not None:
            return said(outputs["structured_response"])
        messages = outputs.get("messages")
        if isinstance(messages, list | tuple) and messages:
            return said(messages[-1])
    return said(outputs)


def _pieces(value: Any) -> list[str]:
    if value is None or value == "" or value == []:
        return []
    items = value if isinstance(value, list | tuple) else [value]
    return [
        canonical_hash(said(item) if hasattr(item, "content") else plain(item)) for item in items
    ]


def _update(outputs: Any) -> Any:
    if hasattr(outputs, "update") and hasattr(outputs, "goto"):
        return outputs.update
    if isinstance(outputs, list) and any(hasattr(item, "goto") for item in outputs):
        merged: dict[str, Any] = {}
        for item in outputs:
            part = _update(item)
            merged.update(part if isinstance(part, Mapping) else {})
        return merged
    return outputs


def _argument(call: _Call) -> str:
    if isinstance(call.arguments, Mapping):
        texts = [key for key, value in call.arguments.items() if isinstance(value, str)]
        if len(texts) == 1:
            return str(texts[0])
    return "task"


def _callback(recorder: LangGraphRecorder) -> Any:
    base = require_optional_module("langchain_core.callbacks", EXTRA).BaseCallbackHandler

    class Callback(base):  # type: ignore[misc, valid-type]
        raise_error = True
        run_inline = True

        def on_chain_start(
            self,
            serialized: Any,
            inputs: Any,
            *,
            run_id: Any,
            parent_run_id: Any = None,
            metadata: Any = None,
            **extra: Any,
        ) -> None:
            name = str(extra.get("name") or (serialized or {}).get("name") or "chain")
            recorder._chain_started(name, inputs, run_id, parent_run_id, metadata or {})

        def on_chain_end(self, outputs: Any, *, run_id: Any, **extra: Any) -> None:
            recorder._chain_ended(run_id, outputs)

        def on_chain_error(self, error: BaseException, *, run_id: Any, **extra: Any) -> None:
            recorder._chain_failed(run_id, error)

        def on_chat_model_start(self, serialized: Any, messages: Any, **extra: Any) -> None:
            return None

        def on_llm_end(self, response: Any, *, parent_run_id: Any = None, **extra: Any) -> None:
            recorder._model_ended(parent_run_id, response)

        def on_tool_start(
            self,
            serialized: Any,
            input_str: str,
            *,
            run_id: Any,
            parent_run_id: Any = None,
            inputs: Any = None,
            tool_call_id: Any = None,
            **extra: Any,
        ) -> None:
            name = str((serialized or {}).get("name") or extra.get("name") or "tool")
            given = inputs if inputs is not None else input_str
            recorder._tool_started(name, given, run_id, parent_run_id, tool_call_id)

        def on_tool_end(self, output: Any, *, run_id: Any, **extra: Any) -> None:
            recorder._tool_ended(run_id, output)

        def on_tool_error(self, error: BaseException, *, run_id: Any, **extra: Any) -> None:
            recorder._tool_ended(run_id, None, error)

    return Callback()
