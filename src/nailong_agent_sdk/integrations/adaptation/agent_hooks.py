# Copyright (c) 2026 David Michael Indraputra

"""Record and gate any agent whose host follows the Agent Hooks contract.

Register ``AgentHooksControl`` as an interceptor at every point. The contract has no notion of one
agent handing work to another, so each session is one run and nothing ties the sessions together.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Any

from .._utils import require_optional_module
from .coverage import Coverage, Sight, SupportLevel
from .intake import RunIntake
from .plain import as_text, plain
from .versions import version_of

EXTRA = "agent-hooks"


def agent_hooks_coverage() -> Coverage:
    return Coverage(
        framework="agent-hooks",
        version=version_of("agent-hooks-sdk"),
        level=SupportLevel.RECORDED,
        sees=[Sight.AGENTS, Sight.MODEL_CALLS, Sight.TOOL_RESULTS],
        gaps=[
            "The contract does not say which agent gave another its work.",
            "The host decides which tools it announces; a call it does not announce is not seen "
            "and not stopped.",
        ],
    )


class AgentHooksControl:
    def __init__(self, intake: RunIntake) -> None:
        self.intake = intake
        self._sdk = require_optional_module("agent_hooks", EXTRA)
        self._runs: dict[str, str] = {}
        self._answers: dict[str, str] = {}
        self._lock = threading.RLock()

    def intercept(self, context: Mapping[str, Any]) -> Any:
        point = str(plain(context["interception_point"]))
        allow = self._sdk.Verdict.allow()
        with self._lock:
            session = str(context["session"]["id"])
            if point == "agent_shutdown":
                run_id = self._runs.pop(session, None)
                if run_id is not None:
                    self.intake.finished(run_id, self._answers.pop(session, None))
                return allow
            if point == "agent_startup":
                return allow
            run_id = self._run(session, context)
            if point == "output":
                self._answers[session] = as_text(context["output"].get("content"))
            elif point == "post_model_call":
                response = context["response"]
                calls = [(i["id"], i["name"], i.get("args")) for i in response["tool_calls"]]
                self.intake.turn(run_id, calls=calls, text=as_text(response.get("content")))
            elif point == "post_tool_call":
                call, result = context["tool_call"], context["tool_result"]
                failed = bool(result.get("is_error"))
                self.intake.result(
                    run_id,
                    call["id"],
                    call["name"],
                    call["args"],
                    output=None if failed else result.get("value"),
                    error=as_text(result.get("value")) if failed else None,
                )
        if point != "pre_tool_call":
            return allow
        call = context["tool_call"]
        reason = self.intake.ask(run_id, call["id"], call["name"], call["args"])
        if reason is None:
            return allow
        return self._sdk.Verdict.deny(reason="nailong:refused", message=reason)

    def _run(self, session: str, context: Mapping[str, Any]) -> str:
        if session not in self._runs:
            agent = context["agent"]
            given = context.get("input")
            task = as_text(given.get("content")) if isinstance(given, Mapping) else ""
            self._runs[session] = self.intake.started(
                str(agent.get("name") or agent["id"]), task=task
            )
        return self._runs[session]
