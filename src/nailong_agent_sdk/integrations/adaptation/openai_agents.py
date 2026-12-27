# Copyright (c) 2026 David Michael Indraputra

"""Record a program built on the OpenAI Agents SDK through its run hooks.

Pass ``hooks=recorder.hooks`` to ``Runner.run`` and to every ``Agent.as_tool``. An agent run starts
with its first model call and ends with its answer or when it hands the conversation over.
"""

from __future__ import annotations

import dataclasses
import threading
from dataclasses import dataclass, field
from typing import Any

from .._utils import require_optional_module
from .coverage import Basis, Coverage, Sight, SupportLevel
from .gate import CallRefused
from .intake import Given, RunIntake, SentBy
from .plain import as_text, plain
from .versions import version_of

EXTRA = "openai-agents"
_LOCAL_CALLS = frozenset(
    {"computer_call", "shell_call", "local_shell_call", "apply_patch_call", "custom_tool_call"}
)


def openai_agents_coverage() -> Coverage:
    return Coverage(
        framework="openai-agents",
        version=version_of("openai-agents"),
        level=SupportLevel.TRACEABLE,
        sees=[Sight.AGENTS, Sight.MODEL_CALLS, Sight.TOOL_RESULTS, Sight.HANDOFFS],
        gaps=[
            "Tools hosted by the model provider run there: they are recorded from the reply and "
            "cannot be stopped.",
            "An agent used as a tool is recorded as a run only when as_tool is given the hooks.",
            "A function tool that failed reports its error text as an ordinary result unless it "
            "was made with failure_error_function=None.",
        ],
    )


@dataclass
class _Open:
    """One Runner.run in progress. ``anchor`` is kept so its id is not reused."""

    anchor: Any
    run_id: str
    agent: str
    leaving: SentBy | None = None
    local: list[tuple[str, str, Any]] = field(default_factory=list)


class OpenAIAgentsRecorder:
    def __init__(self, intake: RunIntake) -> None:
        self.intake = intake
        self._open: dict[int, _Open] = {}
        self._issuer: dict[str, _Open] = {}
        self._lock = threading.RLock()
        self.hooks = _hooks(self)

    def guarded(self, agent: Any) -> Any:
        """A copy of the agent whose function tools ask the gate first, so the model is told why a
        call was refused. Without it the hooks still stop the call, by ending the run."""

        sdk = require_optional_module("agents", EXTRA)

        def check(data: Any) -> Any:
            context = data.context
            reason = self._ask(context.tool_call_id, context.tool_name, context.tool_arguments)
            output = sdk.ToolGuardrailFunctionOutput
            if reason is None:
                return output.allow()
            return output.reject_content(f"Refused: {reason}")

        guard = sdk.ToolInputGuardrail(guardrail_function=check, name="nailong-gate")
        tools = [
            dataclasses.replace(
                tool, tool_input_guardrails=[guard, *(tool.tool_input_guardrails or [])]
            )
            if isinstance(tool, sdk.FunctionTool)
            else tool
            for tool in agent.tools
        ]
        return agent.clone(tools=tools)

    def failed(self, error: BaseException) -> list[str]:
        """End the runs left open after ``Runner.run`` raised; the hooks do not report that."""

        with self._lock:
            left = [item.run_id for item in self._open.values()]
            for run_id in left:
                self.intake.finished(
                    run_id, status="failed", error=f"{type(error).__name__}: {error}"
                )
            self._open.clear()
            self._issuer.clear()
            return left

    def _ask(self, call_id: str, tool: str, arguments: Any) -> str | None:
        with self._lock:
            owner = self._issuer.get(call_id)
        if owner is None:
            return "The call belongs to no recorded run." if self.intake.gated else None
        return self.intake.ask(owner.run_id, call_id, tool, arguments)

    def _model_started(self, context: Any, agent: Any, items: Any) -> None:
        with self._lock:
            key = _key(context)
            current = self._open.get(key)
            if current is not None and current.leaving is None:
                return
            message = _said(items)
            if current is not None:
                self.intake.finished(current.run_id, message)
                run_id = self.intake.started(
                    agent.name,
                    task=message,
                    sent_by=current.leaving,
                    given=[Given(current.run_id, basis=Basis.REPORTED)],
                )
            else:
                run_id = self.intake.started(
                    agent.name,
                    task=message,
                    sent_by=self._sender(context),
                    given=self.intake.answers_in(message),
                )
            self._open[key] = _Open(_anchor(context), run_id, agent.name)

    def _sender(self, context: Any) -> SentBy | None:
        call_id = getattr(context, "tool_call_id", None)
        owner = self._issuer.get(call_id) if isinstance(call_id, str) else None
        if owner is None or not isinstance(call_id, str):
            return None
        return SentBy(owner.run_id, call_id, context.tool_name, "input")

    def _model_ended(self, context: Any, response: Any) -> None:
        with self._lock:
            current = self._open[_key(context)]
            calls: list[tuple[str, str, Any]] = []
            hosted: list[tuple[str, str, Any]] = []
            texts: list[str] = []
            for position, item in enumerate(response.output):
                known = plain(item)
                kind = known.get("type", "") if isinstance(known, dict) else ""
                call_id = str(known.get("call_id") or known.get("id") or position) if kind else ""
                if kind == "function_call":
                    calls.append((call_id, known["name"], known.get("arguments")))
                    self._issuer[call_id] = current
                elif kind in _LOCAL_CALLS:
                    call = (call_id, known.get("name") or kind, known.get("action") or known)
                    calls.append(call)
                    current.local.append(call)
                    self._issuer[call_id] = current
                elif kind.endswith("_call"):
                    calls.append((call_id, kind, known))
                    hosted.append((call_id, kind, known))
                elif kind == "message":
                    texts.append(_said(known.get("content")))
            self.intake.turn(current.run_id, calls=calls, text="\n".join(texts))
            for call_id, kind, known in hosted:
                self.intake.result(current.run_id, call_id, kind, known, output=known)

    def _handed_over(self, context: Any, source: Any, target: Any) -> None:
        handoff = require_optional_module("agents", EXTRA).Handoff
        names = {handoff.default_tool_name(target)} | {
            item.tool_name
            for item in source.handoffs
            if isinstance(item, handoff) and item.agent_name == target.name
        }
        with self._lock:
            current = self._open[_key(context)]
            waiting = self.intake.waiting(current.run_id)
            matching = [(key, name) for key, name in waiting.items() if name in names]
            if not matching:
                raise ValueError(
                    f'"{source.name}" handed over to "{target.name}", but its model asked for '
                    f"none of {sorted(names)}; waiting calls: {sorted(waiting.values())}."
                )
            call_id, name = matching[0]
        reason = self.intake.ask(current.run_id, call_id, name, {"agent": target.name})
        if reason is not None:
            proposed = self.intake.proposed(current.run_id, call_id, name, {"agent": target.name})
            raise CallRefused(proposed, reason)
        with self._lock:
            self.intake.result(
                current.run_id, call_id, name, {}, output={"conversation_passed_to": target.name}
            )
            current.leaving = SentBy(current.run_id, call_id, name)

    def _tool_started(self, context: Any, tool: Any) -> None:
        call_id = getattr(context, "tool_call_id", None)
        if not isinstance(call_id, str):
            local = self._local(context)
            if local is None:
                return
            call_id, name, arguments = local
        else:
            name, arguments = context.tool_name, context.tool_arguments
        reason = self._ask(call_id, name, arguments)
        if reason is not None:
            with self._lock:
                owner = self._issuer[call_id]
            proposed = self.intake.proposed(owner.run_id, call_id, name, arguments)
            raise CallRefused(proposed, reason)

    def _local(self, context: Any, *, take: bool = False) -> tuple[str, str, Any] | None:
        with self._lock:
            current = self._open.get(_key(context))
            if current is None or not current.local:
                return None
            return current.local.pop(0) if take else current.local[0]

    def _tool_ended(self, context: Any, result: Any) -> None:
        call_id = getattr(context, "tool_call_id", None)
        if isinstance(call_id, str):
            name, arguments = context.tool_name, context.tool_arguments
        else:
            local = self._local(context, take=True)
            if local is None:
                return
            call_id, name, arguments = local
        with self._lock:
            owner = self._issuer.get(call_id)
            if owner is not None:
                self.intake.result(owner.run_id, call_id, name, arguments, output=result)

    def _agent_ended(self, context: Any, agent: Any, output: Any) -> None:
        with self._lock:
            key = _key(context)
            current = self._open.pop(key, None)
            if current is None:
                raise ValueError(
                    f'Agent "{agent.name}" ended and none of the {len(self._open)} open run(s) '
                    "belongs to it."
                )
            self.intake.finished(current.run_id, output)
            for call_id in [k for k, owner in self._issuer.items() if owner is current]:
                del self._issuer[call_id]


def _anchor(context: Any) -> Any:
    """What all hook contexts of one run share: the SDK gives each hook its own context object."""

    shared = getattr(context, "_approvals", None)
    return context if shared is None else shared


def _key(context: Any) -> int:
    return id(_anchor(context))


def _said(value: Any) -> str:
    if isinstance(value, str):
        return value
    known = plain(value)
    if isinstance(known, list):
        return "\n".join(text for text in map(_said, known) if text)
    if isinstance(known, dict):
        for name in ("text", "content", "output", "refusal"):
            if known.get(name) is not None:
                return _said(known[name])
        if known.get("type") == "function_call":
            return f"{known.get('name')} {known.get('arguments')}"
    return as_text(known)


def _hooks(recorder: OpenAIAgentsRecorder) -> Any:
    base = require_optional_module("agents", EXTRA).RunHooks

    class Hooks(base):  # type: ignore[misc, valid-type]
        async def on_llm_start(
            self, context: Any, agent: Any, system_prompt: Any, input_items: Any
        ) -> None:
            recorder._model_started(context, agent, input_items)

        async def on_llm_end(self, context: Any, agent: Any, response: Any) -> None:
            recorder._model_ended(context, response)

        async def on_handoff(self, context: Any, from_agent: Any, to_agent: Any) -> None:
            recorder._handed_over(context, from_agent, to_agent)

        async def on_tool_start(self, context: Any, agent: Any, tool: Any) -> None:
            recorder._tool_started(context, tool)

        async def on_tool_end(self, context: Any, agent: Any, tool: Any, result: Any) -> None:
            recorder._tool_ended(context, result)

        async def on_agent_end(self, context: Any, agent: Any, output: Any) -> None:
            recorder._agent_ended(context, agent, output)

    return Hooks()
