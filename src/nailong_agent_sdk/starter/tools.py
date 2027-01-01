# Copyright (c) 2026 David Michael Indraputra

"""Turn a plain Python function into a tool the SDK can declare, validate and run."""

from __future__ import annotations

import inspect
import typing
from collections.abc import Callable, Iterable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, create_model
from pydantic_core import to_jsonable_python

from ..foundations.contracts import (
    EpisodeKind,
    ToolConcurrency,
    ToolDefinition,
    ToolExecutionResult,
    UsedFile,
)
from ..foundations.detached import AbandonedCall, abandoned_calls, run_detached_tracked
from ..foundations.hashing import sha256_hex
from ..tools.policy import SideEffectClass
from ..tools.tools import ToolInvocationContext

_VALUE_KEYS = frozenset({"default", "const", "enum", "examples"})


@dataclass(frozen=True)
class FunctionTool:
    """A function the model may call. ``side_effect`` says how much harm it can do (unknown when
    None, unless the tool is read-only) and ``target_arguments`` names the arguments holding the
    paths it changes; an authorization policy reads both."""

    definition: ToolDefinition
    function: Callable[..., Any]
    arguments: type[BaseModel]
    needs_approval: bool
    side_effect: SideEffectClass | None = None
    target_arguments: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return self.definition.name

    @property
    def _changes_things(self) -> bool:
        return self.side_effect is not SideEffectClass.READ_ONLY

    def _in_the_way(self, scope: str) -> list[str]:
        """The abandoned calls of the same agent this one must wait for: its own function, and,
        when both may change something, any other."""

        return [
            item.label
            for item in abandoned_calls(scope)
            if item.label == self.name or (item.exclusive and self._changes_things)
        ]

    async def run(
        self, call_arguments: dict[str, Any], on_late_end: Callable[[], None] | None = None
    ) -> ToolExecutionResult:
        """Run the function. ``on_late_end`` is called if the caller stops waiting for a blocking
        function and it ends later."""

        context = CURRENT_CALL.get()
        scope = "" if context is None else context.agent_identity
        blocking = self._in_the_way(scope)
        if blocking:
            return ToolExecutionResult(
                status="failed",
                error=(
                    f'Tool "{self.name}" was not started: an earlier call to '
                    f"{', '.join(blocking)} was cancelled or timed out but its function is still "
                    "running in the background and cannot be stopped. Wait for it to finish."
                ),
            )
        noted: dict[str, str] = {}
        token = _FILES_USED.set(noted)
        try:
            parsed = self.arguments.model_validate(call_arguments)
            values = {field: getattr(parsed, field) for field in self.arguments.model_fields}
            if inspect.iscoroutinefunction(self.function):
                returned = await self.function(**values)
            else:
                returned = await run_detached_tracked(
                    AbandonedCall(self.name, scope, self._changes_things),
                    on_late_end,
                    self.function,
                    **values,
                )
            return ToolExecutionResult(
                status="succeeded", output=to_jsonable_python(returned), files_used=_listed(noted)
            )
        except Exception as error:
            message = f'Tool "{self.name}" raised {type(error).__name__}: {error}'
            return ToolExecutionResult(status="failed", error=message, files_used=_listed(noted))
        finally:
            _FILES_USED.reset(token)


CURRENT_CALL: ContextVar[ToolInvocationContext | None] = ContextVar(
    "nailong_current_tool_call", default=None
)


_FILES_USED: ContextVar[dict[str, str] | None] = ContextVar("nailong_files_used", default=None)


def note_files_used(root: Path, paths: Iterable[str]) -> None:
    """Say, from inside a tool, which files below ``root`` its result rests on.

    A tool that checks files, such as a simulator, a linter or a test runner, calls this with the
    files it is about to read. The digests go into the record of the call, so that a bad result can
    be followed to whoever wrote the files. Outside a tool call it does nothing.
    """

    noted = _FILES_USED.get()
    if noted is not None:
        noted.update(
            {Path(path).as_posix(): sha256_hex((root / path).read_bytes()) for path in paths}
        )


def _listed(noted: dict[str, str]) -> list[UsedFile]:
    return [UsedFile(path=path, sha256=digest) for path, digest in sorted(noted.items())]


def writer_manifest(tool_name: str) -> dict[str, Any]:
    """The writer of a file a tool saves: the agent, run, call and iteration of the call running
    now, or only the tool when it runs outside an agent's call."""

    context = CURRENT_CALL.get()
    if context is None:
        return {"tool": tool_name}
    return {
        "agent_identity": context.agent_identity,
        "agent_run_id": context.task.id,
        "tool": tool_name,
        "tool_call_id": context.call.id,
        "iteration": context.iteration,
    }


def tool(
    function: Callable[..., Any] | None = None,
    *,
    name: str | None = None,
    description: str | None = None,
    read_only: bool = False,
    needs_approval: bool = False,
    side_effect: SideEffectClass | None = None,
    target_arguments: Sequence[str] = (),
) -> Any:
    def build(target: Callable[..., Any]) -> FunctionTool:
        tool_name = name or target.__name__
        text = description or _first_paragraph(inspect.getdoc(target))
        if not text:
            raise ValueError(
                f'Tool function "{tool_name}" needs a docstring or description=: the model reads '
                "it to decide when to call the tool."
            )
        arguments = _argument_model(target, tool_name)
        definition = ToolDefinition(
            name=tool_name,
            description=text,
            input_schema=_without_titles(arguments.model_json_schema()),
            episode_kind=EpisodeKind.EXPLORATORY if read_only else EpisodeKind.ACTION,
            concurrency=ToolConcurrency.PARALLEL_SAFE if read_only else ToolConcurrency.SERIAL,
        )
        return FunctionTool(
            definition,
            target,
            arguments,
            needs_approval,
            SideEffectClass.READ_ONLY if read_only else side_effect,
            tuple(target_arguments),
        )

    return build if function is None else build(function)


def _first_paragraph(docstring: str | None) -> str:
    if not docstring:
        return ""
    return " ".join(docstring.strip().split("\n\n")[0].split())


def _argument_model(function: Callable[..., Any], tool_name: str) -> type[BaseModel]:
    hints = typing.get_type_hints(function)
    fields: dict[str, Any] = {}
    for parameter_name, parameter in inspect.signature(function).parameters.items():
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            raise ValueError(
                f'Tool function "{tool_name}" has the variadic parameter "{parameter_name}"; '
                "declare each argument by name so the model can be told its type."
            )
        default = ... if parameter.default is parameter.empty else parameter.default
        fields[parameter_name] = (hints.get(parameter_name, Any), default)
    return create_model(f"{tool_name}_arguments", __config__=ConfigDict(extra="forbid"), **fields)


def _without_titles(schema: Any) -> Any:
    if isinstance(schema, list):
        return [_without_titles(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    return {
        key: value if key in _VALUE_KEYS else _without_titles(value)
        for key, value in schema.items()
        if not (key == "title" and isinstance(value, str))
    }
