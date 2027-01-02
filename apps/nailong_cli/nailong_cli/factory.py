"""Assembling the agent from the settings, the mode and everything the session holds."""

from __future__ import annotations

import asyncio
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from nailong_agent_sdk import ContextProjectionPolicy
from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile
from nailong_agent_sdk.starter import (
    Agent,
    EffectRecorder,
    Forge,
    FunctionTool,
    McpTools,
    ModelSetup,
    SkillDefinition,
    ToolGroup,
    core_tools,
    dev_tools,
    notebook_tools,
    when_run_starts,
)
from nailong_agent_sdk.tools.authorization_policy import AuthorizationPolicy

from .agent_files import BackgroundAgents, ScopedApprover
from .apply_patch import patch_tool
from .approvals import Approver
from .assumptions import Assumptions
from .background import BackgroundJobs
from .checkpoints import CheckpointStore
from .claims import ArtifactClaims
from .config import PROJECT_DIRECTORY, CliConfig
from .console import Console
from .cost import Spending, price_table
from .custom_tools import CustomTools
from .debug import DebugLog
from .discoveries import DiscoveryStore
from .documents import VISION_INSTRUCTIONS, DocumentReader, document_tools
from .environment import environment_note
from .events import EventLog, ToolTracer
from .handing_over import TASK_NOTE, helper_instructions
from .hooks import LifecycleHooks
from .inquiry import Inquiries, Results
from .knowledge import KnowledgeBase
from .lessons import Lessons
from .live import LiveWork
from .lsp import navigation_tools
from .mcp_config import refusal_for
from .memory import MemoryFile, memory_text, nested_note
from .memory_refs import MemoryIndex, memory_status_tool
from .modes import ModeRef, parse_rule
from .notes import NotesStore
from .past_errors import PastErrors
from .pins import Pins
from .post_edit import PostEdit
from .project_state import ProjectState
from .recall import Recall
from .repeat_guard import RepeatGuard
from .rules import PermissionRules, Rule, rules_hook
from .run_status import RunStatus
from .shell_sessions import ShellSessions
from .skills import SkillScope, skill_tool, skills_index
from .taskstate import PlanJournal
from .telemetry_export import TelemetryExport
from .todo import TodoList, todo_tool
from .wiki import Wiki

DEFAULT_INSTRUCTIONS = (
    "You are a coding and research assistant working in the user's project directory. Read the "
    "relevant files before changing anything, make small focused edits, run the project's tests "
    "or checks after a change, and stop when the request is done. Say plainly what you did and "
    "what you could not.\n\n"
    "How to work:\n"
    "- Before a tool call, say in a sentence what you are looking for and why.\n"
    "- After a result, note only what is new in it and what you will do next. Do not restate "
    "what you already established; build on it.\n"
    "- If only the user can decide something, ask with ask_human_question instead of guessing.\n"
    "- Leave the project as you found it apart from what was asked. Do not add test or "
    "scratch files to check your work unless the user asked for tests; check with a "
    "command instead, and delete any file you made only for checking before you finish.\n"
    "- Never repeat a call you have already made. If a search returned nothing or a page was "
    "not useful, change the query or the source instead of retrying the same thing.\n"
    "- Independent lookups can go in one step; do not run several web searches at once.\n"
    "- Stop gathering as soon as the evidence answers the question, then answer once: lead with "
    "the answer, give the supporting facts with their source URLs or file paths, and say what "
    "is uncertain or could not be confirmed. When you chose between ways, say in a sentence what "
    "decided it and what you ruled out. Do not draft the answer before the final reply."
)
PLAN_NOTE = (
    "You are in plan mode: you can read and search but you cannot change anything or run "
    "commands. Investigate, then finish with a short numbered plan of exactly what you would "
    "change and why."
)
EXPLORE_NOTE = (
    "You can read, search and fetch pages but you cannot change anything or run commands. "
    "Do the task you are given and report what you found, with sources."
)
PROTECTED = (PROJECT_DIRECTORY, "NAILONG.md")


@dataclass
class Parts:
    config: CliConfig
    console: Console
    mode: ModeRef
    approver: Approver
    renderer: Any
    checkpoints: CheckpointStore
    todos: TodoList
    memory: list[MemoryFile]
    skills: list[SkillDefinition]
    sandbox_kwargs: dict[str, Any]
    spending: Spending
    forge: Forge | None = None
    mcp_groups: list[McpTools] = field(default_factory=list)
    # Put around every tool of the user and every MCP group, by a program that adds to nailong.
    around_tools: Callable[[Any], Any] | None = None
    hooks_before: list[Any] = field(default_factory=list)
    hooks_after: list[Any] = field(default_factory=list)
    lifecycle: LifecycleHooks | None = None
    background: BackgroundJobs | None = None
    shells: ShellSessions | None = None
    live: LiveWork = field(default_factory=LiveWork)
    model_for: Callable[..., ModelSetup] | None = None
    bg_agents: BackgroundAgents | None = None
    custom_tools: CustomTools | None = None
    permission_rules: PermissionRules | None = None
    post_edit: PostEdit | None = None
    knowledge: KnowledgeBase = field(kw_only=True)
    wiki: Wiki = field(kw_only=True)
    discoveries: DiscoveryStore = field(kw_only=True)
    claims: ArtifactClaims = field(kw_only=True)
    events: EventLog = field(kw_only=True)
    tracer: ToolTracer = field(kw_only=True)
    pins: Pins = field(kw_only=True)
    plans: PlanJournal = field(kw_only=True)
    memory_index: MemoryIndex = field(kw_only=True)
    current_agent: Any = None
    notes: NotesStore | None = None
    debug: DebugLog | None = None
    extra_dirs: dict[str, Path] = field(default_factory=dict)
    policy: AuthorizationPolicy | None = None
    evidence: EvidenceProfile | None = None
    json_schema: dict[str, Any] | None = None
    system_append: str | None = None
    repeat_guard: RepeatGuard = field(default_factory=RepeatGuard)
    fallbacks: list[ModelSetup] = field(default_factory=list)
    exporter: TelemetryExport | None = None
    skill_scope: SkillScope = field(default_factory=SkillScope)
    run_status: RunStatus | None = None
    recall: Recall | None = None
    lessons: Lessons | None = None
    errors: PastErrors | None = None
    inquiries: Inquiries | None = None
    assumptions: Assumptions | None = None
    project_state: ProjectState | None = None


def authorization_policy(config: CliConfig) -> AuthorizationPolicy | None:
    """The policy named by the user's ``authorization_policy`` setting, or None; the error names
    the file."""

    if not config.authorization_policy:
        return None
    return AuthorizationPolicy.load(Path(config.authorization_policy).expanduser())


def effect_recorder(parts: Any) -> EffectRecorder:
    """Record the file changes of commands and MCP tools in the workspace, like the write tools."""

    roots = {"project": parts.config.project, **parts.extra_dirs}
    return EffectRecorder(roots, parts.config.workspace)


def context_policy(config: CliConfig) -> ContextProjectionPolicy:
    return ContextProjectionPolicy(
        context_token_budget=config.context_tokens,
        episode_token_budget=config.context_tokens * 3 // 4,
        tool_result_preview_chars=config.tool_result_chars,
        compacted_summary_chars=400,
        compacted_stub_token_budget=min(3_000, config.context_tokens // 8),
        release_share=0.3,
        budget_in_provider_tokens=True,
    )


def visible_result_chars(config: CliConfig) -> int:
    """How much later tool output leaves an earlier result surely in the context: half of what the
    context keeps of tool results after it dropped some, at three characters a token."""

    policy = context_policy(config)
    return int(policy.episode_token_budget * (1 - policy.release_share)) * 3 // 2


@dataclass(frozen=True)
class Given:
    """The findings in an agent's instructions: the runs that produced them and their names."""

    runs: frozenset[str]
    refs: tuple[str, ...]


class AgentBuilder:
    def __init__(self, parts: Parts) -> None:
        self.parts = parts
        self._built: list[Agent] = []
        self.setup_in_use: ModelSetup | None = None
        self._given: weakref.WeakKeyDictionary[Agent, Given] = weakref.WeakKeyDictionary()

    def build(self, setup: ModelSetup, mode: str | None = None) -> Agent:
        parts = self.parts
        active = mode or parts.mode.value
        repeats = parts.repeat_guard.for_agent()
        before = [
            repeats.before_tool,
            parts.renderer.before_tool,
            parts.checkpoints.before_tool,
            parts.skill_scope.before_tool,
            parts.claims.before_tool,
            *(
                [rules_hook(parts.permission_rules, parts.approver)]
                if parts.permission_rules
                else []
            ),
            lambda event: refusal_for(parts.config.mcp_servers, event.tool),
            *parts.hooks_before,
            *([parts.tracer.before] if parts.tracer else []),
        ]
        after = [repeats.after_tool, parts.renderer.after_tool, *parts.hooks_after]
        results = Results()
        before.append(results.before_tool)
        after.append(results.after_tool)
        if parts.tracer is not None:
            after.append(parts.tracer.after)
        if parts.post_edit is not None and parts.post_edit.active:
            after.append(parts.post_edit.after_tool)
        if parts.project_state is not None and parts.project_state.room:
            after.append(parts.project_state.after_tool)
        if parts.debug is not None:
            before.append(parts.debug.before_tool)
            after.append(parts.debug.after_tool)
        agent = Agent(
            model=setup,
            context=context_policy(parts.config),
            fallbacks=parts.fallbacks,
            instructions=self.instructions_for(active),
            tools=self._tools(setup, active, results),
            approve=results.timed(parts.approver),
            recoverable_refusals=True,
            before_tool=before,
            after_tool=after,
            on_stream=self._on_stream(),
            output=parts.json_schema,
            prices=price_table(parts.config, setup),
            on_usage=parts.spending.on_usage,
            max_steps=parts.config.max_steps,
            invalid_output_retries=parts.config.invalid_output_retries,
            model_turn_timeout_seconds=parts.config.model_timeout_seconds or None,
            tool_timeout_seconds=parts.config.tool_timeout_seconds or None,
            deadline_seconds=parts.config.run_deadline_seconds or None,
            workspace=parts.config.workspace,
            evidence=parts.evidence,
            checkpoint_interval_seconds=parts.config.checkpoint_interval_seconds or None,
            name="nailong",
            authorization_policy=parts.policy,
            effects=effect_recorder(parts),
        )
        self._built.append(agent)
        if parts.discoveries is not None:
            self._given[agent] = Given(
                frozenset(parts.discoveries.projected_runs()),
                tuple(parts.discoveries.projected_refs()),
            )
        parts.current_agent = agent
        if parts.exporter is not None:
            parts.exporter.watch(agent.services)
        return agent

    @contextmanager
    def noting_what_it_was_given(self, agent: Agent) -> Iterator[None]:
        """Record that the next run of this agent starts with the findings in its instructions, so
        a withdrawal reaches it like any run that looked them up."""

        status, given = self.parts.run_status, self._given.get(agent)
        if status is None or given is None or not given.refs:
            yield
            return
        with when_run_starts(
            lambda run_id: status.note_given(run_id, given.runs, shown=given.refs)
        ):
            yield

    def was_given_something_withdrawn(self, agent: Agent) -> bool:
        status = self.parts.run_status
        given = self._given.get(agent)
        return status is not None and given is not None and any(status.of(r) for r in given.runs)

    async def _ask_user(self, question: str) -> str | None:
        console = self.parts.console
        if not console.interactive and console.remote_question is not None:
            return await asyncio.to_thread(console.remote_question, question)
        if not console.interactive:
            raise ValueError(
                "Nobody is at the terminal to answer (this run is not interactive). Do not ask "
                "again: decide for yourself, or finish and say what you could not do."
            )

        def read() -> str:
            console.line()
            console.line(console.style(f"? {question}", "bold"))
            return console.ask("> ")

        try:
            answer = await asyncio.to_thread(read)
        except EOFError:
            return None
        return answer or None

    def adopt(self, other: AgentBuilder) -> None:
        """Close the agents another builder made when this one closes."""

        self._built.extend(other._built)
        other._built.clear()

    def close(self) -> None:
        for agent in self._built:
            agent.close()
        self._built.clear()

    def instructions_for(self, mode: str) -> str:
        parts = self.parts
        pieces = [parts.config.instructions or DEFAULT_INSTRUCTIONS]
        pinned = parts.pins.text() if parts.pins is not None else ""
        if pinned:
            pieces.append(pinned)
        pieces.append(environment_note(parts.config.project, sandboxed=bool(parts.sandbox_kwargs)))
        if parts.shells is not None:
            pieces.append(
                "For work that needs state to carry over (a directory, variables, a login to a "
                "server), open a persistent shell with shell_open and use shell_run, instead of "
                "repeating run_command or logging in again for every step."
            )
        if any(
            spec.get("tools", "read-only") == "read-only" for spec in parts.config.agents.values()
        ):
            pieces.append(
                "Read-only subagents can work in parallel: call several agent_* tools in one step, "
                "or start one with agent_start and collect its answer later with agent_result "
                "while you do something else."
            )
        pieces.append(
            "Local PDF, Word, Excel and CSV files are read with read_document (a page or sheet at "
            "a "
            "time; search_document finds the pages first); look at a diagram or scanned page with "
            "interpret_page. Cite page numbers."
        )
        if parts.knowledge is not None and parts.knowledge.trees():
            pieces.append(
                "A knowledge base of project files is available: use knowledge_search before "
                "answering questions about them, and cite the path and location of each passage."
            )
        if parts.wiki is not None:
            pieces.append(
                "The project wiki holds what earlier work learned: check wiki_search first, and "
                "record durable findings as short linked pages with wiki_write."
            )
        if parts.recall is not None:
            pieces.append(
                "Earlier turns of this conversation are in session_history. One with "
                "cut_characters is shortened, and one with a note is only what it came down to: "
                "read it with recall_read before you rely on a detail of it. Do not try again "
                "what a note says was ruled out unless something changed. What was said or done "
                "in earlier conversations is not in front of you; when the user refers to it or "
                "it would settle a question, use recall_search."
            )
        if parts.lessons is not None:
            pieces.append(
                "Before you work on a problem that may have come up before, such as a failure or "
                "an optimisation, search past work with its observable facts, not its name. Look "
                "for the cause: what explains the attempts that failed as well as the one that "
                "worked. A lesson applies only when its signs are there and its limits are not; "
                "check them first, then report with lesson_outcome whether it held. When two or "
                "more cases share a cause, propose it with lesson_propose."
            )
        if parts.inquiries is not None and mode != "explore":
            pieces.append(
                "When the cause of a failure or of a poor result is not plain, or before a costly "
                "try, open an inquiry with inquiry_open: name the causes that could explain it, "
                "then write with inquiry_predict what each would make you see, before you look. "
                "Prefer the check that tells most for its time, and report what came out with "
                "inquiry_observe. Before you conclude, look for another explanation of the same "
                "results. Leave out checks that cannot change what you do next, and never "
                "one that done_when needs, such as running the tests again. When a prediction "
                "fails, your view was wrong: find out why before the next try. An ordinary edit "
                "or question needs no inquiry."
            )
            if kinds := parts.inquiries.experience().kinds():
                pieces.append(
                    "Kinds of causes looked at in this project before, the ones that were real "
                    f"most often first: {'; '.join(kinds)}. Use these names for kind when one fits."
                )
        if parts.assumptions is not None and mode != "explore":
            pieces.append(
                "Before work that would be costly to do again, ask what you take for granted that "
                "nobody checked: units, whether the limits given are complete, what a tool's "
                "output means, whether a test is like real use, whether a file is the current one. "
                "Write down with assumption_state what could be wrong and would cost work, and "
                "test it first when that is cheaper than the work it puts at risk. Name what "
                "builds on one with assumption_rely. In your answer, tell the user which ones you "
                "relied on and did not test. Small or obvious ones need no note."
            )
        if parts.project_state is not None and parts.project_state.room:
            pieces.append(
                "project_now says where the project stands over all conversations. Follow its "
                "goals and decisions; when the user asks for something against one, say so. "
                "Propose with project_propose a goal or a decision that later work must follow, "
                "and write down with project_open what stays open when you stop. When something is "
                "left to do, "
                "keep it in todo_write, which the next conversation goes on from."
            )
        if parts.discoveries is not None:
            pieces.append(
                "Publish a finding others should build on with discovery_publish (a claim plus the "
                "project files that support it); it becomes project knowledge only when a person "
                "accepts it, and a different claim on the same topic shows as a conflict. Check "
                "discovery_list before investigating a topic."
            )
            accepted = parts.discoveries.projection()
            if accepted:
                pieces.append("Accepted project knowledge (current evidence):\n" + accepted)
        if parts.notes is not None:
            pieces.append(
                "For a long task, keep notes with notes_write (goal, facts learned, what is done, "
                "what is next) and reread them with notes_read when you resume."
            )
        if parts.system_append:
            pieces.append(parts.system_append)
        if parts.memory:
            pieces.append(memory_text(parts.memory))
        nested = nested_note(parts.config.project)
        if nested:
            pieces.append(nested)
        if parts.extra_dirs:
            listing = "\n".join(f"- {name}: {path}" for name, path in parts.extra_dirs.items())
            pieces.append(
                "You can also use these added directories; name one in the root argument of the "
                f"file tools:\n{listing}"
            )
        index = skills_index(parts.skills)
        if index:
            pieces.append(index)
        if mode == "plan":
            pieces.append(PLAN_NOTE)
        elif mode == "explore":
            pieces.append(EXPLORE_NOTE)
        return "\n\n".join(pieces)

    def _on_stream(self):
        parts = self.parts
        if parts.debug is None:
            return parts.renderer.on_stream

        def fan_out(event):
            parts.renderer.on_stream(event)
            parts.debug.on_stream(event)

        return fan_out

    def _tools(
        self, setup: ModelSetup, mode: str, results: Results
    ) -> list[FunctionTool | ToolGroup]:
        parts = self.parts
        project = parts.config.project
        planning = mode in {"plan", "explore"}
        tools: list[Any] = [
            *dev_tools(
                project,
                allow_writes=not planning,
                allow_commands=not planning,
                protected=PROTECTED,
                extra_roots=parts.extra_dirs or None,
                record_writes=parts.config.workspace,
                **parts.sandbox_kwargs,
            ),
            todo_tool(parts.todos, parts.console),
            core_tools(project, only=("ask_human_question",), ask_human=self._ask_user),
        ]
        tools.extend(
            document_tools(
                DocumentReader(self._roots(), parts.config.workspace),
                self._vision(setup),
                fetchable=parts.config.web,
            )
        )
        if (
            parts.post_edit is not None
            and parts.post_edit.lsp is not None
            and parts.post_edit.lsp.active
        ):
            tools.extend(navigation_tools(parts.post_edit.lsp, project))
        if parts.pins is not None and not planning:
            tools.extend(parts.pins.tools())
        if parts.memory_index is not None:
            tools.append(memory_status_tool(parts.memory_index))
        if parts.discoveries is not None:
            tools.extend(
                parts.discoveries.tools(
                    "main", can_decide=not planning, can_publish=not planning, base=project
                )
            )
        if parts.knowledge is not None:
            tools.extend(parts.knowledge.tools())
        if parts.wiki is not None:
            tools.extend(
                item
                for item in parts.wiki.tools(base=project)
                if not planning or item.name != "wiki_write"
            )
        loader = skill_tool(parts.skills, parts.skill_scope)
        if loader is not None:
            tools.append(loader)
        if parts.config.web:
            tools.append(core_tools(project, only=("web_fetch",), needs_approval=True))
        if parts.config.web_search:
            tools.append(core_tools(project, only=("web_search",), needs_approval=True))
        if not planning:
            tools.append(notebook_tools(project, protected=PROTECTED))
            tools.append(patch_tool(project, PROTECTED, record_writes=parts.config.workspace))
            around = parts.around_tools or (lambda item: item)
            tools.extend(around(group) for group in parts.mcp_groups)
            if parts.forge is not None:
                tools.append(parts.forge)
            if parts.background is not None:
                tools.extend(parts.background.tools())
            if parts.shells is not None:
                tools.extend(parts.shells.tools())
        if parts.notes is not None:
            tools.extend(parts.notes.tools())
        if parts.recall is not None:
            tools.extend(parts.recall.tools())
        if parts.lessons is not None and not planning:
            tools.extend(parts.lessons.tools())
        if parts.inquiries is not None and mode != "explore":
            tools.extend(parts.inquiries.tools(results))
        if parts.assumptions is not None and mode != "explore":
            tools.extend(parts.assumptions.tools(results))
        if parts.project_state is not None and parts.project_state.room:
            tools.extend(parts.project_state.tools(changing=mode != "explore"))
        if not planning and parts.custom_tools is not None:
            tools.extend(self._custom(tools))
        tools.extend(self._subagents(setup))
        if not planning:
            tools.extend(self._background_agents(setup).tools())
        return tools

    def _helper(
        self, name: str, spec: dict[str, Any], setup: ModelSetup, *, background: bool = False
    ) -> Agent:
        parts = self.parts
        level = spec.get("tools", "read-only")
        extra = {"temperature": spec["temperature"]} if "temperature" in spec else None
        chosen = setup
        if parts.model_for is not None and (spec.get("model") or extra):
            chosen = parts.model_for(spec.get("model") or parts.config.model_ref, extra)
        denied = PermissionRules(
            [
                Rule("deny", (tool,), pattern, f"agent {name}")
                for tool, pattern in (parse_rule(text) for text in spec.get("deny", []))
            ]
        )
        approver = (
            ScopedApprover(name, spec.get("allow", []))
            if background and level != "read-only"
            else parts.approver
        )
        before, after = self._helper_hooks(approver, denied, background)
        return Agent(
            model=chosen,
            context=context_policy(parts.config),
            instructions=helper_instructions(spec["instructions"], parts),
            tools=cast(
                Any,
                [
                    *dev_tools(
                        parts.config.project,
                        allow_writes=level in {"edit", "all"},
                        allow_commands=level == "all",
                        protected=PROTECTED,
                        extra_roots=parts.extra_dirs or None,
                        record_writes=parts.config.workspace,
                        **(parts.sandbox_kwargs if level == "all" else {}),
                    ),
                    *(
                        parts.discoveries.tools(f"sub-{name}", base=parts.config.project)
                        if parts.discoveries
                        else []
                    ),
                ],
            ),
            approve=approver,
            recoverable_refusals=True,
            before_tool=before,
            after_tool=after,
            prices=price_table(parts.config, chosen),
            on_usage=parts.spending.on_usage,
            model_turn_timeout_seconds=parts.config.model_timeout_seconds or None,
            tool_timeout_seconds=parts.config.tool_timeout_seconds or None,
            max_steps=spec.get("steps") or parts.config.max_steps,
            workspace=parts.config.workspace,
            evidence=parts.evidence,
            checkpoint_interval_seconds=parts.config.checkpoint_interval_seconds or None,
            name=f"sub-{name}",
            authorization_policy=parts.policy,
            effects=effect_recorder(parts),
        )

    def _helper_hooks(
        self, approver: Any, denied: PermissionRules, background: bool
    ) -> tuple[list[Any], list[Any]]:
        """The user's rules, hooks, undo and file claims, which hold for a helper as for the agent
        that called it. What it changes, the others may read again."""

        parts = self.parts
        repeats = parts.repeat_guard.for_agent()
        rules = [rules_hook(item, approver) for item in (denied, parts.permission_rules) if item]
        before = [
            *([] if background else [parts.skill_scope.before_tool]),
            *rules,
            *parts.hooks_before,
            parts.claims.before_tool,
            parts.checkpoints.before_tool,
            *([parts.tracer.before] if parts.tracer else []),
        ]
        after = [repeats.after_tool, *parts.hooks_after]
        if parts.tracer is not None:
            after.append(parts.tracer.after)
        if parts.post_edit is not None and parts.post_edit.active and not background:
            after.append(parts.post_edit.after_tool)
        return before, after

    def _background_agents(self, setup: ModelSetup) -> BackgroundAgents:
        parts = self.parts
        agents = parts.config.agents
        readonly = {
            name
            for name, spec in agents.items()
            if spec.get("tools", "read-only") == "read-only" or spec.get("allow")
        }
        if parts.bg_agents is None:
            parts.bg_agents = BackgroundAgents(
                lambda name: self._helper(
                    name, parts.config.agents[name], self.setup_in_use or setup, background=True
                ),
                parts.live,
                readonly,
                parts.claims,
                parts.spending.add,
            )
        self.setup_in_use = setup
        return parts.bg_agents

    def _roots(self) -> dict[str, Path]:
        return {"project": self.parts.config.project, **self.parts.extra_dirs}

    def _vision(self, setup: ModelSetup):
        parts = self.parts

        async def look(image: Path, question: str) -> str:
            helper = Agent(
                model=setup,
                instructions=VISION_INSTRUCTIONS,
                max_steps=3,
                workspace=parts.config.workspace,
                evidence=parts.evidence,
                checkpoint_interval_seconds=parts.config.checkpoint_interval_seconds or None,
                name="vision",
            )
            try:
                answer = await helper.run(question, images=[image])
            finally:
                helper.close()
            if not answer.ok:
                raise ValueError(
                    f"The model {parts.config.model} could not read the image: {answer.reason}. "
                    "Use a model that accepts images."
                )
            return answer.text

        return look

    def _custom(self, existing: list[Any]) -> list[FunctionTool]:
        assert self.parts.custom_tools is not None
        names: set[str] = set()
        for item in existing:
            names.update(
                [item.name] if hasattr(item, "name") else [d.name for d in item.definitions]
            )
        kept = []
        for item in self.parts.custom_tools.tools:
            if item.name in names:
                self.parts.console.line(
                    self.parts.console.style(
                        f'  custom tool "{item.name}" is skipped: a built-in tool has that name',
                        "yellow",
                    )
                )
                continue
            around = self.parts.around_tools
            kept.append(item if around is None else around(item))
        return kept

    def _subagents(self, setup: ModelSetup) -> list[FunctionTool]:
        parts = self.parts
        tools: list[FunctionTool] = []
        for name, spec in parts.config.agents.items():
            level = spec.get("tools", "read-only")
            helper = self._helper(name, spec, setup)
            self._built.append(helper)
            tools.append(
                helper.as_tool(
                    name=f"agent_{name}",
                    description=spec["description"] + TASK_NOTE,
                    read_only=level == "read-only",
                    report_work=level != "read-only",
                    on_answer=parts.spending.add,
                )
            )
        return tools
