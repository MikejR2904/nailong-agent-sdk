# `starter/` - the short path: a model, instructions and a few tools, then one call

A wrapper over the existing parts for a caller who wants a working agent without assembling an `AgentDefinition`, `AgentRuntimeServices`, `ScopedAgentTask`, executor and model binding by hand. It chooses nothing for the caller: the model, every tool, the approval callback and the workspace are arguments. The full API underneath stays available through `Agent.definition`, `Agent.services` and `Answer.result`.

| File | Lines | Role |
|---|---:|---|
| [`starter/__init__.py`](#starter__init__py---the-short-path-public-names-of-the-starter-layer) | 120 | the short path: public names of the starter layer |
| [`starter/agent.py`](#starteragentpy---one-object-that-builds-the-definition-runtime-and-task-runs-them-and-reports-plainly) | 585 | one object that builds the definition, runtime and task, runs them and reports plainly |
| [`starter/cancel.py`](#startercancelpy---a-flag-a-caller-sets-to-stop-a-run-between-steps) | 16 | a flag a caller sets to stop a run between steps |
| [`starter/checks.py`](#startercheckspy---output-checks-as-plain-functions-accept-an-answer-only-when-something-else-agrees) | 40 | output checks as plain functions: accept an answer only when something else agrees |
| [`starter/chain_log.py`](#starterchain_logpy---an-append-only-jsonl-file-whose-records-are-chained-by-hash) | 79 | an append-only JSONL file whose records are chained by hash |
| [`starter/dev_tools.py`](#starterdev_toolspy---coding-tools-for-a-project-directory-read-search-write-edit-and-run-commands) | 228 | coding tools for a project directory: read, search, write, edit and run commands |
| [`starter/forge.py`](#starterforgepy---tools-an-agent-proposes-a-reviewer-approves-tests-prove-and-the-host-can-roll-back) | 533 | tools an agent proposes, a reviewer approves, tests prove and the host can roll back |
| [`starter/forge_execution.py`](#starterforge_executionpy---run-a-forged-tools-source-in-a-disposable-subprocess-and-read-back-its-json-result) | 131 | run a forged tool's source in a disposable subprocess and read back its JSON result |
| [`starter/forge_report.py`](#starterforge_reportpy---what-a-proposed-tools-source-reaches-for-as-a-note-for-the-reviewer) | 54 | what a proposed tool's source reaches for, as a note for the reviewer |
| [`starter/forge_runner.py`](#starterforge_runnerpy---standalone-script-a-forged-tool-runs-under) | 29 | standalone script a forged tool runs under |
| [`starter/handoffs.py`](#starterhandoffspy---record-which-run-handed-work-to-an-agent-run-and-what-came-back) | 150 | record which run handed work to an agent run, and what came back |
| [`starter/holds.py`](#starterholdspy---hold-back-calls-that-cannot-be-undone-while-the-work-behind-them-is-not-verified) | 51 | hold back calls that cannot be undone while the work behind them is not verified |
| [`starter/hooks.py`](#starterhookspy---tool-hooks-as-plain-functions-look-at-a-call-before-it-runs-or-at-its-result-after) | 79 | tool hooks as plain functions: look at a call before it runs, or at its result after |
| [`starter/images.py`](#starterimagespy---pictures-to-show-the-model-a-file-becomes-a-size-checked-base64-attachment) | 47 | pictures to show the model: a file becomes a size-checked, base64 attachment |
| [`starter/mcp_tools.py`](#startermcp_toolspy---tools-from-external-mcp-servers-offered-to-an-agent-like-any-other-tool) | 96 | tools from external MCP servers, offered to an agent like any other tool |
| [`starter/notebook_tools.py`](#starternotebook_toolspy---edit-a-cell-of-a-jupyter-notebook-anywhere-in-a-project-without-running-it) | 60 | edit a cell of a Jupyter notebook anywhere in a project, without running it |
| [`starter/planner.py`](#starterplannerpy---turn-a-plain-request-into-a-validated-plan-then-run-it-as-one-agent-or-as-a-team) | 618 | turn a plain request into a validated plan, then run it as one agent or as a team |
| [`starter/session_store.py`](#startersession_storepy---a-sessions-turns-on-disk-as-a-hash-chain) | 118 | a session's turns on disk as a hash chain |
| [`starter/sessions.py`](#startersessionspy---sessions-continue-a-conversation-across-runs-and-processes-or-fork-it) | 330 | sessions: continue a conversation across runs and processes, or fork it |
| [`starter/skills.py`](#starterskillspy---skills-as-files-a-markdown-file-becomes-task-context-the-model-is-given) | 23 | skills as files: a markdown file becomes task context the model is given |
| [`starter/core_tools.py`](#startercore_toolspy---the-sdks-governed-file-tools-offered-to-an-agent-with-one-call) | 51 | the SDK's governed file tools, offered to an agent with one call |
| [`starter/models.py`](#startermodelspy---name-a-model-once-the-adapter-and-the-binding-the-agent-definition-needs) | 92 | name a model once: the adapter and the binding the agent definition needs |
| [`starter/team_run.py`](#starterteam_runpy---run-the-tasks-of-a-plan-check-each-result-and-contain-one-found-wrong-late) | 735 | run the tasks of a plan, check each result and contain one found wrong late |
| [`starter/toolbox.py`](#startertoolboxpy---everything-an-agent-may-call-behind-one-executor-that-runs-only-what-was-handed-to-it) | 129 | everything an agent may call, behind one executor that runs only what was handed to it |
| [`starter/task_checks.py`](#startertask_checkspy---judge-the-result-of-one-task-of-a-plan-before-any-other-task-uses-it) | 265 | judge the result of one task of a plan before any other task uses it |
| [`starter/tools.py`](#startertoolspy---turn-a-plain-python-function-into-a-tool-the-sdk-can-declare-validate-and-run) | 110 | turn a plain Python function into a tool the SDK can declare, validate and run |
| [`starter/status_record.py`](#starterstatus_recordpy---write-every-verdict-release-and-withdrawal-of-a-team-as-a-signed-event) | 165 | write every verdict, release and withdrawal of a team as a signed event |
| [`starter/task_files.py`](#startertask_filespy---give-each-attempt-its-own-copy-of-the-project-and-merge-it-once-accepted) | 537 | give each attempt its own copy of the project and merge it once accepted |
| [`starter/team_ledger.py`](#starterteam_ledgerpy---keep-one-status-per-result-and-apply-it-to-the-record-and-the-files) | 333 | keep one status per result and apply it to the record and the files |
| [`starter/check_basis.py`](#startercheck_basispy---say-what-a-check-rests-on-and-how-independent-it-is) | 91 | say what a check rests on and how independent it is |
| [`starter/copy_git.py`](#startercopy_gitpy---git-history-in-a-copy-and-joining-two-edits) | 67 | git history in a copy, and joining two edits |
| [`starter/redo_origin.py`](#starterredo_originpy---suggest-which-earlier-task-a-mistake-came-from) | 85 | suggest which earlier task a mistake came from |
| [`starter/team_checks.py`](#starterteam_checkspy---ask-the-check-about-results-and-about-suspects) | 144 | ask the check about results and about suspects |
| [`starter/unmentioned.py`](#starterunmentionedpy---find-tool-results-an-answer-leaves-out) | 158 | find tool results an answer leaves out |
| [`starter/handover.py`](#starterhandoverpy---what-a-worker-of-a-team-is-told) | 140 | what a worker of a team is told |
| [`starter/work_record.py`](#starterwork_recordpy---what-a-run-did-from-its-records) | 281 | what a run did, from its records |
| [`starter/turn_notes.py`](#starterturn_notespy---what-an-older-turn-of-a-session-comes-down-to) | 103 | what an older turn of a session comes down to |

---

### `starter/__init__.py` - the short path: public names of the starter layer

*Re-exports the starter layer's public names so one import line is enough: `from nailong_agent_sdk.starter import Agent, tool, openai_chat`.*

**Role in the workflow.** The entry point for a caller who wants a working agent in a few lines. Everything it names is built from existing SDK parts; it adds no tool, permission or model of its own.

**Contents**

- (no definitions)

---

### `starter/agent.py` - one object that builds the definition, runtime and task, runs them and reports plainly

*585 lines · depends on: `agent/base_agent/types.py`, `agent/cost_model.py`, `agent/evidence_profile/__init__.py`, `agent/model.py`, `agent/runtime.py`, `agent/verification.py`, `foundations/contracts.py`, `memory/context_projection.py`, `memory/episode_store.py`, `starter/checks.py`, `starter/hooks.py`, `starter/models.py`, `starter/session_store.py`, `starter/sessions.py`, `starter/toolbox.py`, `starter/tools.py` · used by: `starter/__init__.py`, `starter/sessions.py` · not re-exported at the package root*

**Role in the workflow.** `Agent` is the wrapper over `AgentDefinition`, `AgentRuntimeServices`, `ScopedAgentTask` and `BaseAgent`. Its constructor takes a `ModelSetup`, instructions and the tools the caller hands over, and builds the definition once (default output: an object with `status` `"complete"` and a string `answer`; or a JSON Schema dict; or a pydantic class). Each `run` makes a fresh task id and a fresh `BaseAgent`, so one `Agent` can serve concurrent runs. The result is an `Answer`: `ok`, `text`, `output`, `reason`, `steps`, and the full `AgentResult` in `result`.

**Contents**

- **class `Answer`** - What a run returns: `status`, `output`, `reason`, `steps`, the full `AgentResult` in `result`, the `session` (project id) it ran under and `cost` (the cost ledger as JSON when the agent was given prices, otherwise none).
  - `Answer.ok(self) -> bool` - Property: true only when the run's status is `completed`.
  - `Answer.text(self) -> str` - Property: the output's `answer` string, a pydantic output as JSON, other output as sorted JSON, or an empty string when there is none.
  - `Answer.__str__(self) -> str` - The text of a completed run, otherwise the status and the recorded reason on one line.
- **class `Agent`** - Builds the definition and runtime once and runs tasks on them. The caller supplies the model, every tool and any approval callback; nothing is chosen for it.
  - `Agent._record_effects(self, report: EffectReport, context: ToolInvocationContext) -> None` - Writes a `tool.effects` telemetry event for the call: the paths recorded and deleted, how many the tool recorded itself, whether the snapshots were complete (a warning when not) and any errors.
  - `Agent.__init__(self, *, model: ModelSetup, instructions: str, tools: Sequence[FunctionTool | ToolGroup]=(), fallbacks: Sequence[ModelSetup]=(), output: dict[str, Any] | type[BaseModel] | None=None, approve: Approver | None=None, recoverable_refusals: bool=False, before_tool: Sequence[BeforeTool]=(), after_tool: Sequence[AfterTool]=(), check: OutputCheck | None=None, on_stream: ModelStreamListener | None=None, skills: Sequence[SkillContext]=(), max_steps: int=12, deadline_seconds: float | None=None, model_turn_timeout_seconds: float | None=None, tool_timeout_seconds: float | None=None, context: ContextProjectionPolicy | None=None, memory: Callable[[], InMemoryEpisodeStore] | None=None, history_limit: int | None=None, prices: PriceTable | None=None, workspace: Path=DEFAULT_WORKSPACE, evidence: EvidenceProfile | None=None, services: AgentRuntimeServices | None=None, name: str='agent') -> None` - Builds the tool box, the model (a failover chain when `fallbacks` is given), the optional hooks, output check, skills, watchdog limits, context policy, memory factory, history limit and price table, then opens the durable stores below `workspace` (with `evidence` applied) unless `services` is given, and the session store beside them. `recoverable_refusals` runs the before-hooks inside the executor and returns refusals and declined approvals as failed results, so the model can adapt and the run goes on (an interactive application wants this); the default keeps the core's behaviour, where a refusal ends the run as blocked. Passing both `services` and `evidence` raises `ValueError`. `max_steps` becomes the termination policy's iteration limit. `authorization_policy=` makes every call that may write need a decider of the class the policy names (the toolbox enforces it and records each decision, signed with the run-head key when the services have one); `effects=` takes an `EffectRecorder`, and each call's report becomes a `tool.effects` telemetry event. `checkpoint_interval_seconds=` signs a checkpoint once a run has started and then at that interval, so a run that is killed can still be checked; None (the default) takes one only when the run ends.
  - `Agent.name(self) -> str` - Property: the agent's name, used in task ids and session records.
  - `Agent.definition(self) -> AgentDefinition` - Property: the `AgentDefinition` built from the agent's settings and its tools as they are now, so tools a forge activated since the last run are included.
  - `Agent.session(self, name: str | None=None, *, history_turns: int=DEFAULT_HISTORY_TURNS, history_chars: int | None=None, whole_turns: int=DEFAULT_WHOLE_TURNS) -> Session` - Starts a new, empty session under this agent (a generated id when no name is given); an existing id raises `SESSION_EXISTS`.
  - `Agent.resume(self, name: str, *, history_turns: int=DEFAULT_HISTORY_TURNS, history_chars: int | None=None, whole_turns: int=DEFAULT_WHOLE_TURNS) -> Session` - Opens an existing session after verifying its hash chain; raises `SESSION_NOT_FOUND` or `CHAIN_LOG_BROKEN` naming the session and line.
  - `Agent.sessions(self) -> list[str]` - The ids of the sessions saved in this workspace.
  - `Agent.latest_session(self) -> str | None` - The id of the session written most recently, or none when there are no sessions.
  - `Agent.delete_session(self, session_id: str) -> None` - Deletes a saved session's log for good; raises `SESSION_NOT_FOUND` naming the saved sessions when there is none by that id. The caller decides whether to ask first and which session is in use.
  - `Agent.has_check(self) -> bool` *(property)* - Whether an output check must accept an answer before a run completes.
  - `Agent.run(self, prompt: str, *, input: dict[str, Any] | None=None, criteria: Sequence[str]=(), skills: Sequence[SkillContext]=(), session: str | None=None, resume_from: Answer | None=None, cancellation: CancellationToken | None=None, run_id: str | None=None) -> Answer` - Runs one prompt (under `run_id` when a replay needs the recorded name) as a `ScopedAgentTask` with a new id on a new `BaseAgent` from the runtime services; `input`, `criteria`, `skills`, `session`, `resume_from` and `cancellation` pass through. Raises only what `BaseAgent.run` raises.
  - `Agent.stream(self, prompt: str, *, input: dict[str, Any] | None=None, criteria: Sequence[str]=(), skills: Sequence[SkillContext]=(), session: str | None=None, resume_from: Answer | None=None, cancellation: CancellationToken | None=None) -> AsyncIterator[ModelStreamEvent | Answer]` - Runs like `run` but yields each model stream event (`ModelTextDelta`, `ModelToolCallDelta`, `ModelStreamCompleted`) as it arrives and the `Answer` last. A model that cannot stream yields only the `Answer`. Leaving the loop early cancels the run.
  - `Agent.stream.listener(event: ModelStreamEvent) -> None` - Passes each event to the `on_stream` callback, then to the queue the generator reads.
  - `Agent.stream.drive() -> Answer` - Runs the task in the background and always signals the generator when it ends, so the loop cannot hang.
  - `Agent.run_sync(self, prompt: str, *, input: dict[str, Any] | None=None, criteria: Sequence[str]=(), skills: Sequence[SkillContext]=(), session: str | None=None, resume_from: Answer | None=None) -> Answer` - `asyncio.run` of `run` for scripts; inside a running event loop, or with MCP tools whose connections belong to one loop, it raises a `RuntimeError` that says to await `run` instead.
  - `Agent.as_tool(self, *, name: str, description: str, needs_approval: bool=False, read_only: bool=False, report_work: bool=False, on_answer: Callable[[Answer], None] | None=None) -> FunctionTool` - Wraps this agent as a tool for another agent: the call runs a new task and returns its text, and a run that does not complete raises an error naming the agent and the reason, which the parent sees as a failed tool result.
  - `Agent.as_tool.delegate(task: str) -> str` - The function the parent calls: runs the task and returns the answer text.
  - `Agent.say(self, message: str) -> None` - Tells the running agent something; it reads the message at its next step, or at the start of the next run if none is active. Raises `ValueError` from `MessageInbox.put` when the message is empty, too long or the queue is full.
  - `Agent.close(self) -> None` - Closes the audit-log handles and the telemetry connection so the workspace can be moved or deleted, which Windows refuses while they are open; repeated calls are safe. Tool groups the caller connected, such as MCP, are the caller's to close.
  - `Agent.__enter__(self) -> Agent` - Returns the agent, so `with Agent(...) as agent:` closes it on exit.
  - `Agent.__exit__(self, *exception: object) -> None` - Calls `close`; an exception from the block still propagates.
  - `Agent._execute(self, prompt: str, input: dict[str, Any] | None, criteria: Sequence[str], skills: Sequence[SkillContext], session: str | None, resume_from: Answer | None, cancellation: CancellationToken | None, listener: ModelStreamListener | None) -> Answer` - Builds the task (skills from the agent and the call; `session` becomes the project id so project state accumulates; `resume_from` adds the earlier answer as `previous_answer` and reuses its session), creates a fresh `BaseAgent` with the hooks, gate, watchdog, memory and price settings, runs it, and reads the cost ledger.
  - `Agent._answer(self, result: AgentResult, session: str, cost: dict[str, Any] | None) -> Answer` - Turns an `AgentResult` into an `Answer`; with a pydantic output class, validates the output and turns a validation error into a failed answer that names the class and the error.
  - `Agent._followed_memory(self) -> InMemoryEpisodeStore` - Builds the agent's episode memory and connects it to `StatusBoard.withdrawn`, so a withdrawal hides what came from that run on the next turn.
  - `Agent.model_names(self) -> tuple[str, ...]` *(property)* - The models that may answer for this agent: its own, then its fallbacks.
- `_model_for(model: ModelSetup, fallbacks: Sequence[ModelSetup]) -> AgentModel` - The primary adapter alone, or a `FailoverAgentModel` over the primary and the fallbacks with one binding each, primary first.
- `_output_schema(output: dict[str, Any] | type[BaseModel] | None) -> dict[str, Any]` - The default answer schema, a pydantic class's JSON Schema, or the dict as given.
- `_gates_for(check: OutputCheck | None) -> VerificationGateRegistry | None` - A verification-gate registry holding the caller's output check under one id, or none when there is no check.
- `_watchdog_for(deadline: float | None, model_turn: float | None, tool_call: float | None) -> AgentWatchdogPolicy | None` - An `AgentWatchdogPolicy` from the three optional limits, or none when none is set.
- `_json_safe(value: Any) -> Any` - A pydantic output as plain JSON data, otherwise the value unchanged.

---

### `starter/cancel.py` - a flag a caller sets to stop a run between steps

**Role in the workflow.** `CancelToken` satisfies the core `CancellationToken` protocol: pass it as `cancellation=` to `Agent.run`, call `cancel()` from anywhere, and the run ends with status `cancelled` at its next check.

**Contents**

- **class `CancelToken`** - A one-way flag: once cancelled it stays cancelled.
  - `CancelToken.__init__(self) -> None` - Starts not cancelled.
  - `CancelToken.cancel(self, because: AgentFailure | None=None) -> None` - Marks the token cancelled. `because` says who or what stopped the run (a code and a sentence); the first one given is kept in `stopped_because` and goes into the recorded end of the run.
  - `CancelToken.is_cancelled(self) -> bool` - True after `cancel` was called.

---

### `starter/checks.py` - output checks as plain functions: accept an answer only when something else agrees

**Role in the workflow.** `Agent(check=fn)` registers `fn` as the agent's verification gate. `fn` gets the candidate output and returns `True` to accept it, `False` or a non-empty reason string to reject it, or `(accepted, reason)`; sync or async. Any other return, including `None`, is an error that names the check, so a forgotten `return` cannot pass an output.

**Contents**

- `gate_callback(check: OutputCheck) -> Callable[..., Any]` - Adapts a check to the core gate callback shape and enforces the allowed return values.
- `gate_callback.callback(context: VerificationContext) -> VerificationReturn` - Calls the check (awaiting it when async) and converts its verdict to `(accepted, reason)`, raising `TypeError` for an unsupported return.

---

### `starter/chain_log.py` - an append-only JSONL file whose records are chained by hash

**Role in the workflow.** Each record carries the hash of the one before it and its own hash over the RFC 8785 form of its content, so changing, removing or reordering a line is found when the file is read. Sessions and the forge's event log both use it. It detects edits; it does not stop them, and the whole file can be rewritten consistently by someone who recomputes every hash.

**Contents**

- **class `ChainedLog`** - One chained file and the label that names it in error messages.
  - `ChainedLog.__init__(self, path: Path, label: str) -> None` - Remembers the path and the label.
  - `ChainedLog.path(self) -> Path` - Property: the file's path.
  - `ChainedLog.exists(self) -> bool` - True when the file exists.
  - `ChainedLog.append(self, record: dict[str, Any], *, new: bool=False) -> dict[str, Any]` - Seals the record with the previous hash and its own, then writes and syncs one line; `new=True` creates the file and fails if it exists.
  - `ChainedLog.read(self) -> list[dict[str, Any]]` - Every record in order, verified; raises `CHAIN_LOG_BROKEN` naming the log, the line and what is wrong (not JSON, does not follow, content does not match its hash).
  - `ChainedLog._last_hash(self) -> str` - The hash of the newest record, or the genesis value for an empty log.
  - `ChainedLog._repair_tail() -> None` - Before an append, moves a last line that a crash cut off into `<name>.torn`, so the log goes on from its last whole record.
- `_torn_length(text: str) -> int` - How many characters at the end belong to a line that was never finished; 0 for a whole log.
  - `ChainedLog._broken(self, line_number: int, why: str) -> AgentSdkError` - The error for a failed verification.
- `_digest(record: dict[str, Any]) -> str` - The SHA-256 of a record's RFC 8785 form.
- `_seal(record: dict[str, Any]) -> dict[str, Any]` - The record with its hash added.

---

### `starter/dev_tools.py` - coding tools for a project directory: read, search, write, edit and run commands

*228 lines · depends on: `foundations/atomic_io.py`, `starter/core_tools.py`, `starter/tools.py`, `tools/policy.py`, `tools/sandbox.py`, `tools/sandbox_models.py`, `tools/supervisor.py` · used by: `starter/__init__.py` · not re-exported at the package root*

**Role in the workflow.** `dev_tools(root)` returns tools to pass in `Agent(tools=...)`: the core read tools (`read_file`, `glob`, `grep`), `write_file` and `edit_file` confined to the project directory, and `run_command`. Writes refuse paths outside the project, credential paths, `.git` and the SDK's own `.agent-*` directories. Writes and commands need approval by default (`approve_writes`, `approve_commands`). Commands run through the core `ProcessSupervisor` with a time limit, an output cap and an environment limited to a short allowlist, so API keys in the host environment do not reach them. On Windows the command is written to a temporary batch file because `cmd.exe` does not understand the escaping argument lists use. Natively a command can still read any file the host user can and use the network; for isolation pass `docker_image=` (network disabled, project mounted) or a `sandbox=` backend.

**Contents**

- `dev_tools(root: Path, *, allow_writes: bool=True, approve_writes: bool=True, allow_commands: bool=True, approve_commands: bool=True, command_timeout_seconds: float=120.0, max_output_bytes: int=65536, cpu_seconds: int | None=None, environment: Sequence[str]=(), docker_image: str | None=None, sandbox: SandboxBackend | None=None, max_file_bytes: int=MAX_FILE_BYTES, protected: Sequence[str]=(), extra_roots: Mapping[str, Path] | None=None, record_writes: Path | None=None) -> list[FunctionTool | CoreTools | MultiRootCoreTools]` - The read tools, the write tools unless `allow_writes` is false, and the command tool unless `allow_commands` is false. With `record_writes` every file the write tools save is also recorded as an artifact version in a store under that directory (the project keeps no store), with the agent, run, call and iteration of the call that wrote it, so `trace_artifact` and `verify_traceability` can follow these writes like the harness's own. `protected` names directory or file names the write tools refuse anywhere in a path (an application protects its own settings this way). Refuses a missing directory and `docker_image` together with `sandbox`.
- `_write_tools(roots: Mapping[str, Path], needs_approval: bool, max_file_bytes: int, protected: frozenset[str], stores: Mapping[str, ArtifactStore]) -> list[FunctionTool]` - Builds `write_file` and `edit_file` with the size limit, the approval setting, the protected names and the stores that record their writes.
- `_write_tools.save(root: str, target: Path, text: str, tool_name: str) -> None` - Writes the file atomically, through the root's artifact store with the running call as writer when writes are recorded.
- `_write_tools.write_file(path: str, content: str) -> dict[str, Any]` - Writes a UTF-8 file atomically, creating parent directories; refuses content over the size limit.
- `_write_tools.edit_file(path: str, old_text: str, new_text: str, replace_all: bool=False) -> dict[str, Any]` - Replaces exact text in an existing file: a miss, an empty `old_text` and an ambiguous match each raise an error that says what to change.
- `_command_tool(base: Path, needs_approval: bool, timeout_limit: float, max_output_bytes: int, cpu_seconds: int | None, extra_variables: Sequence[str], backend: SandboxBackend | None) -> FunctionTool` - Builds `run_command` for a project directory with its timeout, output cap, CPU limit, environment allowlist and optional sandbox backend.
- `_command_tool.run_command(command: str, timeout_seconds: float | None=None) -> dict[str, Any]` - Runs one shell command and returns exit code, outcome, output, truncated byte count and seconds; a non-zero exit is a result, not an error. The requested timeout is capped by the tool's limit.
- `shell_argv(command: str, *, containerized: bool) -> tuple[list[str], Path | None]` - The argument list for the platform shell, and the temporary script to delete afterwards on Windows. Public so an application can run a user's own command the same way.
- `_batch_file(command: str) -> Path` - Writes the command into a temporary `.cmd` file so Windows runs it exactly as written.
- `_confined(base: Path, relative_path: str, protected: frozenset[str]=frozenset()) -> Path` - Resolves a relative path inside the project, refusing escapes, credential paths, `.git`, `.agent-*` directories and any protected name.
- `_write_bytes(target: Path, data: bytes) -> None` - Atomic write through a temporary file.
- `_root_for(roots: Mapping[str, Path], name: str) -> Path` - The directory for a root name, refusing a name that was not given.
- `_roots(base: Path, extra: Mapping[str, Path]) -> dict[str, Path]` - The project directory plus the extra directories, by name.

---

### `starter/effects.py` - record the file changes of calls that do not record their own writes

*196 lines · depends on: `starter/core_tools.py`, `starter/tools.py`, `tools/artifacts.py` · used by: `starter/__init__.py`, `starter/agent.py`, `starter/dev_tools.py`, `starter/toolbox.py` · not re-exported at the package root*

**Role in the workflow.** A command, an MCP tool or any host tool can change files without going through an artifact store. With `Toolbox(effects=EffectRecorder(roots, record_writes))` (or `Agent(effects=...)`) every call that may write (a tool whose episode kind is an action) is bracketed by a snapshot of the size and modification time of each file in the roots; afterwards each changed or new file becomes a version of kind `effect` and each vanished file a version of kind `deleted`, written by the running call. A file whose newest version already holds the same bytes was recorded by the tool itself and is counted, not recorded again.

**Contents**

- **class `Snapshot`** *(dataclass)* - The size and modification time of every watched file per root, and whether the scan covered the whole tree.
- **class `EffectReport`** *(dataclass)* - What one call changed that it had not recorded itself: the tool, the paths recorded, the paths deleted, how many were already recorded, whether the snapshots were complete, and any file that could not be recorded with its error.
- `write_stores(roots: Mapping[str, Path], record_writes: Path) -> dict[str, ArtifactStore]` - One artifact store per root: the main root's under `record_writes`, an added root's under `record_writes/roots/<name>`, each tracking files in its root. · *Called by:* `starter/dev_tools.py::dev_tools`, `starter/effects.py::EffectRecorder.__init__`
- **class `EffectRecorder`** *(class)* - Snapshots the roots before a call and records what changed after it.
  - `EffectRecorder.__init__(self, roots: Mapping[str, Path], record_writes: Path, *, ignored: frozenset[str]=DEFAULT_IGNORED, max_files: int=MAX_WATCHED_FILES, notify: Callable[[EffectReport], None] | None=None) -> None` - Keeps the roots and their stores; `ignored` names directories never scanned (version control, virtual environments, caches, `.nailong`), and `.agent-*` directories and the record directory are skipped too. `max_files` below 1 raises, naming the value.
  - `EffectRecorder.snapshot(self) -> Snapshot` - Stats every watched file, up to `max_files` across all roots.
  - `EffectRecorder.record(self, before: Snapshot, tool_name: str) -> EffectReport` - Takes a second snapshot and records each change; deletions are recorded only when both snapshots are complete, so a file the scan did not reach is never taken for deleted. Calls `notify` with the report.
  - `EffectRecorder._scan(self, root: Path, remaining: int) -> tuple[dict[str, Stat], int, bool]` - Walks one root in sorted order, pruning ignored directories, until the budget runs out.
  - `EffectRecorder._record_change(store: ArtifactStore, root: Path, relative: str, tool_name: str) -> bool` *(staticmethod)* - Records the file as an `effect` version unless its newest version already has these bytes.
  - `EffectRecorder._record_removal(store: ArtifactStore, relative: str, tool_name: str) -> bool` *(staticmethod)* - Records a `deleted` version unless the newest version already is one.

**Algorithms & invariants.** The attribution is an upper bound: a change seen between the two snapshots of a call is attributed to it, so a background process that writes while another call runs is attributed to that call, and a change that keeps both size and modification time is not seen. Calls that may write run one at a time (their concurrency is serial), so two such calls never share a window.

---

### `starter/forge.py` - tools an agent proposes, a reviewer approves, tests prove and the host can roll back

**Role in the workflow.** The forge is the SDK's answer to an agent that wants a tool it does not have. It is a tool group: `propose_tool` (source, schema, description and test cases), `use_forged_tool` and `list_forged_tools`, plus every approved tool under its own name (`forged_<name>`) from the next run. A proposal never runs by itself: a `reviewer` callback (or the host calling `approve`) decides first; only then are the proposer's tests run in a disposable subprocess, and only if they all pass is the tool activated. Changing a tool is a new version with a diff against the active one and a note on what the code reaches for. The agent can propose but cannot approve, roll back or retire; the host can. Every step is in a hash-chained event log, and each activation records the source hash that is checked again before every call. Tests and calls run in a Docker container by default (no network, read-only root, the forge directory mounted read-only, capabilities dropped, no new privileges, 64 processes, memory and CPU limits, an unprivileged user). `isolation="native"` runs them as a subprocess with your rights and must be asked for. Limits: the container path needs a reachable Docker daemon and an image with `python` and has been tested here only with a recording backend, so run `pytest -m docker` where Docker works; the static note is not a security check; tools are stdlib-only functions of their arguments.

**Contents**

- **class `ToolProposal`** - A proposed tool as the reviewer sees it: id, full name, version, parent version, description, schema, source, tests, reason, source hash, a unified diff against the active version and the code note.
- **class `Forge`** - Stores proposals, versions and the active set under one directory and serves them as a tool group.
  - `Forge.__init__(self, directory: Path, *, reviewer: Reviewer | None=None, approved_by: str='reviewer-callback', isolation: Literal['docker', 'native']='docker', docker_image: str=DEFAULT_IMAGE, memory_bytes: int=DEFAULT_MEMORY_BYTES, cpu_limit: float=1.0, backend: SandboxBackend | None=None, timeout_seconds: float=10.0, max_tools: int=20, max_pending: int=5, min_tests: int=1) -> None` - Takes the directory, an optional reviewer, the isolation (`docker` by default, `native` only when asked for), the image, memory and CPU limits, an optional backend override for tests, the per-run timeout and the caps on active tools, waiting proposals and minimum tests; refuses nonsensical limits and any other isolation value. Docker isolation copies the runner into the directory so it is inside the read-only mount.
  - `Forge.definitions(self) -> list[ToolDefinition]` - Property: the three meta tools followed by one declaration per active forged tool, read from disk each time.
  - `Forge.run(self, name: str, call_arguments: dict[str, Any]) -> ToolExecutionResult` - Dispatches a tool call; any exception becomes a failed result naming the tool and the exception.
  - `Forge.propose(self, name: str, description: str, input_schema: dict[str, Any], source: str, tests: list[dict[str, Any]], reason: str='') -> dict[str, Any]` - Validates the proposal, stores it, then asks the reviewer; without a reviewer it stays pending. Refuses when too many are waiting.
  - `Forge.approve(self, proposal_id: str, by: str='host') -> dict[str, Any]` - Runs the proposal's tests and activates it if they pass (`approve` is the only path to activation); a failing test ends the proposal as `failed-tests` with each failure.
  - `Forge.reject(self, proposal_id: str, reason: str, by: str='host') -> dict[str, Any]` - Ends a pending proposal with a reason.
  - `Forge.rollback(self, name: str, version: int, by: str='host') -> None` - Makes an earlier activated version the active one again; refuses a version that was never active.
  - `Forge.retire(self, name: str, by: str='host') -> None` - Removes a tool from the active set; its versions stay on disk.
  - `Forge.call(self, name: str, arguments: dict[str, Any]) -> Any` - Runs an active tool after checking its entry and source against the event log and the arguments against its schema.
  - `Forge.listing(self) -> dict[str, Any]` - The active tools and the ids of proposals waiting for review.
  - `Forge.pending(self) -> list[ToolProposal]` - The proposals no one has decided.
  - `Forge.verify(self) -> dict[str, int]` - Verifies the event log's chain and, against it, every active entry and source; returns counts or raises.
  - `Forge._require_approved(self, name: str, entry: dict[str, Any], events: list[dict[str, Any]]) -> None` - Refuses a tool whose version, entry or source is not what the chained event log last made active (`FORGE_ENTRY_CHANGED`, `FORGE_SOURCE_CHANGED`). The log is chained, not signed, so rewriting the whole log is not detected here.
  - `Forge._check(self, name: str, description: str, schema: dict[str, Any], source: str, tests: Any) -> None` - Refuses a malformed proposal before anything is stored: name, description, size, schema, parseable source with a top-level `run`, and well-formed tests whose arguments match the schema.
  - `Forge._record(self, name: str, description: str, schema: dict[str, Any], source: str, tests: list[dict[str, Any]], reason: str) -> ToolProposal` - Assigns the id and version, builds the diff and code note, writes the proposal and logs it.
  - `Forge._run_tests(self, proposal: ToolProposal) -> list[dict[str, Any]]` - Runs each test in the sandbox and returns the failures (an error, or expected against got).
  - `Forge._activate(self, proposal: ToolProposal, by: str) -> None` - Copies the source into the active set, logs the activation and updates the active record.
  - `Forge._entry(self, proposal: ToolProposal) -> dict[str, Any]` - The active-set record for a proposal.
  - `Forge._activated_versions(self, name: str) -> dict[int, str]` - The versions of a tool that were ever activated, with the proposal of each.
  - `Forge._pending(self) -> list[ToolProposal]` - Proposals with no rejection, activation or failed-test event.
  - `Forge._require_pending(self, proposal: ToolProposal) -> None` - Raises when a proposal was already decided.
  - `Forge._all_proposals(self) -> list[ToolProposal]` - Every stored proposal in id order.
  - `Forge._proposal(self, proposal_id: str) -> ToolProposal` - One stored proposal by id.
  - `Forge._active(self) -> dict[str, Any]` - The active set from disk.
  - `Forge._write_active(self, active: dict[str, Any]) -> None` - Atomically writes the active set.
  - `Forge._write_json(path: Path, value: Any) -> None` - Atomic JSON write.
- `_answer(proposal: ToolProposal, status: str, note: str, **extra: Any) -> dict[str, Any]` - The result an agent gets back for a proposal: status, ids, version and a note.
- `_sha256(text: str) -> str` - The SHA-256 of a text.
- `_meta_definition(name: str) -> ToolDefinition` - The declaration of one of the three meta tools.

---

### `starter/forge_execution.py` - run a forged tool's source in a disposable subprocess and read back its JSON result

**Role in the workflow.** Builds a command template that starts the current Python in isolated mode on `forge_runner.py` with the source path and the arguments as JSON, runs it through a sandbox backend (a fresh scratch directory, a short environment allowlist, a time limit and an output cap) and reads the marked result line. A failure reports the outcome kind, exit code and the last 500 characters of output.

**Contents**

- **class `ExecutionTarget`** - Where and how a forged tool runs: the Python to start, the runner script, the environment policy and, for a container, the host directory that is mounted at `/forge`.
  - `ExecutionTarget.locate(self, source_path: Path) -> str` - The source path as the process sees it: unchanged natively, or under `/forge` in a container.
- `native_target() -> ExecutionTarget` - The current interpreter, the runner in the package and the short native environment allowlist.
- `container_target(forge_directory: Path) -> ExecutionTarget` - Copies the runner into the forge directory (so it is inside the read-only mount) and describes running `python` there with no inherited environment.
- `container_options(forge_directory: Path, image: str, memory_bytes: int, cpu_limit: float) -> DockerSandboxOptions` - The container settings for forged tools: no network, read-only root, memory and CPU limits, the forge directory mounted read-only at `/forge`, all capabilities dropped, no new privileges, a process limit of 64 and an unprivileged user.
- `run_source(backend: SandboxBackend, scratch_parent: Path, target: ExecutionTarget, source_path: Path, arguments: dict[str, Any], timeout_seconds: float) -> tuple[bool, Any]` - Runs the source in the backend from a fresh working directory (deleted afterwards) and returns `(succeeded, value or message)`; refuses arguments over 16,000 characters.
- `_outcome(record: ProcessExecutionRecord) -> tuple[bool, Any]` - Reads the result line from a successful run, or describes the failure.

---

### `starter/forge_report.py` - what a proposed tool's source reaches for, as a note for the reviewer

**Role in the workflow.** Lists the imports, which of them are network or process/file modules, and the dynamic calls (`eval`, `exec`, `open` and similar), and builds the unified diff against the active version. It helps a person read the code and is explicitly not a security boundary.

**Contents**

- `code_report(source: str) -> dict[str, Any]` - The imports and risky names found in the source, with a note that the scan is not a security check.
- `source_diff(old: str | None, new: str, old_label: str, new_label: str) -> str` - A unified diff of two sources.

---

### `starter/forge_runner.py` - standalone script a forged tool runs under

**Role in the workflow.** Runs in the subprocess, imports only the standard library, loads the tool's source as a module, calls its `run(**arguments)` and prints the JSON result on a marked line. A missing `run` or an uncaught exception exits non-zero with the reason on stderr.

**Contents**

- `main(source_path: str, arguments_json: str) -> int` - Loads the source, calls `run` with the JSON arguments and prints the marked result; returns the exit code.

---

### `starter/handoffs.py` - record which run handed work to an agent run, and what came back

*150 lines · depends on: `foundations/hashing.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `starter/tools.py` · used by: `starter/agent.py`, `starter/team_run.py` · not re-exported at the package root*

**Role in the workflow.** When an agent's tool call starts another agent, or a plan hands a task the answers of earlier tasks, the receiving run writes `agent.handoff-received` into its own hash-chained event stream at the start and `agent.handoff-returned` at the end. They name the sending agent, run and call and hold digests of the message, of each earlier answer and of the result. A run a person starts directly writes neither. `developer_tools/agent_handoffs.py` compares them with the sender's own record.

**Contents**

- **class `AnswerSource`** *(dataclass)* - An earlier answer put into a message: its label, the run that gave it (None when a task was not run again) and the text.
  - `AnswerSource.payload(self) -> dict[str, Any]` - What the event holds: label, run id and digest, never the text.
- `answers_given(sources: Sequence[AnswerSource], *, started: Callable[[str], None] | None=None) -> Iterator[None]` *(context manager)* - Names the answers the next run started inside the block is given; that run takes them, so a run it starts itself does not. `started` is told that run's id as it begins. · *Called by:* `starter/team_run.py`
- **class `HandoffRecord`** *(dataclass)* - The handoff that started one run, or an empty one.
  - `HandoffRecord.begin(cls, telemetry: TelemetryStore, run_id: str, agent: str, message: str) -> HandoffRecord` *(classmethod)* - Finds the sending call from the current tool call and writes the received event if there is one. · *Called by:* `starter/agent.py`
  - `HandoffRecord.linked(self) -> bool` *(property)* - Whether an agent's call or an earlier answer started the run.
  - `HandoffRecord.finish(self, status: str, answer: str) -> None` - Writes the returned event with the outcome and the answer's digest.
  - `HandoffRecord._emit(self, event_type: str, status: str, payload: dict[str, Any]) -> None` - Writes one event with the sender's fields.
- `when_run_starts(watcher: Callable[[str], None]) -> Iterator[None]` - Tell `watcher` the id of the next agent run started inside this block, as it begins. Runs that run starts in turn are not reported.

### `starter/images.py` - pictures to show the model: a file becomes a size-checked, base64 attachment

*47 lines · depends on: `agent/provider_context.py` · used by: `starter/agent.py`, `starter/sessions.py` · not re-exported at the package root*

**Role in the workflow.** `Agent.run(prompt, images=[path])` and `Session.run(..., images=...)` call `with_images`, which puts the loaded pictures in the task input under the shared key; the provider adapters send them as image parts. Types are PNG, JPEG, GIF and WebP, one image up to 5 MB, at most 10 per call; every refusal names the file and the limit.

**Contents**

- `load_image(path: Path) -> dict[str, str]` - Reads an image file into a media type and base64 data, refusing a wrong type, a missing file or one over 5 MB.
- `with_images(task_input: dict[str, Any], images: Sequence[Path | dict[str, str]]) -> None` - Attaches up to 10 images to a task input under the shared key; a path is loaded, a dict is copied.

---

### `starter/holds.py` - hold back calls that cannot be undone while the work behind them is not verified

*51 lines · depends on: `tools/policy.py` · used by: `starter/planner.py`, `starter/team_run.py`, `starter/toolbox.py` · not re-exported at the package root*

**Role in the workflow.** A context variable carries a rule into every run started inside `holding`, subagents included. `Toolbox` asks `hold_reason` before it asks for approval, for every call that is not read-only, and refuses with the reason. `run_team` uses it so that a task relying on a result whose check could not decide cannot take a step that cannot be taken back.

**Algorithms & invariants.** A tool that does not declare its side effect counts as irreversible. A host that can undo more, or trusts some commands, passes its own rule as `hold=`.

**Contents**

- **class `HeldCall`** - A call that may write: the tool, its declared side effect or None, and its arguments.
  - fields: `tool`, `side_effect`, `arguments`
- `irreversible(call: HeldCall) -> bool` - The default rule: everything but reads and workspace edits, and any undeclared effect.
- `holding(reason: HoldReason) -> Iterator[None]` *(context manager)* - Applies a rule to the runs started inside the block.
- `hold_reason(call: HeldCall) -> str | None` - Why the current rule refuses a call, or None.

---

### `starter/hooks.py` - tool hooks as plain functions: look at a call before it runs, or at its result after

*79 lines · depends on: `agent/base_agent/types.py`, `foundations/contracts.py`, `tools/tools.py` · used by: `starter/__init__.py`, `starter/agent.py`, `starter/toolbox.py` · not re-exported at the package root*

**Role in the workflow.** `Agent(before_tool=[fn])` runs `fn(ToolEvent)` before each tool call: `None` or `True` allows it, `False` or a reason string refuses it and the reason reaches the model. `Agent(after_tool=[fn])` sees the event with its result. Both may be sync or async. A before-hook returning anything else raises an error naming the hook.

**Contents**

- **class `ToolEvent`** - One call as a hook sees it: tool name, arguments, iteration and, for after-hooks, the result.
- `before_tool_hooks(callbacks: Sequence[BeforeTool]) -> list[PreToolHook]` - Wraps each callback as a core `PreToolHook`.
- `after_tool_hooks(callbacks: Sequence[AfterTool]) -> list[PostToolHook]` - Wraps each callback as a core `PostToolHook`.
- `refusal_reason(callback: BeforeTool, event: ToolEvent) -> str | None` - Calls a before-hook (awaiting it when async) and returns the reason to refuse the call, or none to allow it; any other return raises `TypeError` naming the hook.
- `event_for(context: ToolInvocationContext, result: ToolExecutionResult | None=None) -> ToolEvent` - A `ToolEvent` from the core invocation context and an optional result.
- `_before(callback: BeforeTool) -> PreToolHook` - Builds the core pre-tool hook for one callback; a refusal ends the run as blocked, which is the core's contract.
- `_before.hook(context: ToolInvocationContext) -> ToolHookDecision | None` - Asks `refusal_reason` and turns a reason into a `ToolHookDecision` that denies the call.
- `_after(callback: AfterTool) -> PostToolHook` - Builds the post-tool hook for one callback.
- `_after.hook(context: ToolInvocationContext, result: ToolExecutionResult) -> None` - Calls the callback with the event and the result, awaiting it when async.

---

### `starter/mcp_tools.py` - tools from external MCP servers, offered to an agent like any other tool

**Role in the workflow.** `await connect_mcp(configs)` connects the servers with the core `McpClientManager` and returns `McpTools`, a tool group. Names follow the core bridge (`mcp__server__tool`). Output is marked untrusted. Because the SDK cannot know an external tool's side effects, calls default to needing approval (`needs_approval=True`); pass `False` for a server you trust. The connections belong to one event loop, so use `await agent.run(...)` in the same loop and close the group yourself (`async with await connect_mcp(...)` or `await mcp.aclose()`); `run_sync` refuses it.

**Contents**

- **class `McpTools`** - The declared tools of connected servers, a route from each to its server and tool, and the approval setting.
  - `McpTools.run(self, name: str, call_arguments: dict[str, Any]) -> ToolExecutionResult` - Calls the MCP tool and returns its text as untrusted output, or a failed result that names the server, tool and exception.
  - `McpTools.aclose(self) -> None` - Closes every server connection.
  - `McpTools.__aenter__(self) -> McpTools` - Returns the group, for `async with`.
  - `McpTools.__aexit__(self, *exception: object) -> None` - Closes the connections.
- `connect_mcp(servers: Sequence[McpServerConfig], *, needs_approval: bool=True) -> McpTools` - Connects every server; if any does not connect, closes the rest and raises `ConnectionError` naming each failed server, its state and its detail. A tool whose schema the SDK cannot declare raises `ValueError` naming it.

---

### `starter/notebook_tools.py` - edit a cell of a Jupyter notebook anywhere in a project, without running it

*Starter layer · depends on: `tools/core/services.py`, `tools/artifacts.py`, `starter/tools.py` · not re-exported at the package root*

**Role in the workflow.** The core `notebook_edit` tool only edits notebooks declared in advance as output paths. A coding agent works on whichever notebook the project has, so `notebook_tools(root, protected=..., needs_approval=True)` returns one tool that checks the path itself (inside the project, a `.ipynb` file that exists, not under a protected folder) and then runs the core edit with exactly that path declared. A cell is replaced or appended to by index; a far index adds empty cells. The notebook is never executed, and every refusal names the path and the rule.

**Contents**

- `notebook_tools(root: Path, *, protected: Sequence[str]=(), needs_approval: bool=True) -> FunctionTool` - Builds the `notebook_edit` tool for a project directory; protected names are top-level folders or files the agent may not edit.
  - `notebook_tools.notebook_edit(path: str, new_source: str, cell_index: int=0, mode: str='replace') -> dict[str, Any]` *(async)* - Validates the path, declares it, runs the core edit and returns its record, or raises with the reason.

---

### `starter/planner.py` - turn a plain request into a validated plan, then run it as one agent or as a team

*Starter layer · depends on: `state/planning.py`, `starter/agent.py` · not re-exported at the package root*

**Role in the workflow.** `Planner(model=..., roles=[Role(...)]).plan(request)` asks a model for a small draft: tasks, each with a role, instructions, a done-when and the results it produces and needs. Code, not the model, turns the draft into a core `Plan`: dependencies follow from who produces what, the proofs are generated, and tasks of writable roles are chained so they never run together. `PlanValidator` is the authority; a draft it or the compiler refuses goes back to the model with the exact problems. The architecture is chosen from the finished plan (a team for two or more roles or two independent tasks, else one agent), not from anything the model claims, and the caller decides: `run_team` or `run_solo`. No specification is needed: the request is the specification.

**Contents**

- **class `Role`** - A kind of worker the caller offers the planner: a name, what it is for, optional tools and whether it changes things (`writable`).
- **class `DraftTask`** - One task as the model writes it: id, role, instructions, done_when, and the results it produces and needs.
- **class `PlanDraft`** - The model's whole answer: a rationale and the tasks; it never writes dependencies, signals or proofs.
- **class `PlanDraftError`** - A draft that cannot become a plan; carries every problem found, each naming the task and the rule.
  - `PlanDraftError.__init__(self, problems: Sequence[str]) -> None` - Keeps the list of problems and joins them as the message.
- **class `PlannerError`** - Raised when no valid plan came out of the allowed attempts.
- **class `PlannedTask`** - A task after compiling: its dependencies, and the results it produces and needs including the ordering results added for writers.
- **class `ArchitectureChoice`** - Whether the plan should run as a team, with the reasons that were found.
  - `ArchitectureChoice.architecture(self) -> str` - Property: `team` or `single`.
- `_slug(text: str, joiner: str) -> str` - Lowercases text and joins its letters and digits with the given character, so `Read_And Summarize` becomes `read-and-summarize`.
- `_normalised(draft: PlanDraft, roles: Sequence[Role]) -> PlanDraft` - Fixes harmless naming slips in a draft: task ids to kebab-case, result names to snake_case, role names to the offered spelling.
- `compile_draft(draft: PlanDraft, request: str, roles: Sequence[Role], max_tasks: int=DEFAULT_MAX_TASKS) -> tuple[Plan, tuple[PlannedTask, ...]]` - Turns a draft into a core `Plan` and its planned tasks, refusing a draft with an unknown role, a duplicate id or producer, a need nobody produces or tasks that wait on each other, then runs `PlanValidator`. The request text stands in for a specification: each signal cites its first 60 characters.
- `_order(tasks: Sequence[DraftTask], producers: dict[str, str]) -> list[str]` - Orders tasks so every task follows the ones that produce what it needs; names the tasks that wait on each other.
- `_writer_chain(tasks: Sequence[DraftTask], order: list[str], by_role: dict[str, Role]) -> dict[str, str | None]` - Chains the tasks of writable roles one after another in data order, so two tasks that change things never run together.
- `_task(tasks: Sequence[DraftTask], task_id: str) -> DraftTask` - Finds a draft task by id.
- `_turn_signal(task_id: str) -> str` - The name of the ordering result a writer task hands to the next writer.
- `_planned(task: DraftTask, producers: dict[str, str], chain: dict[str, str | None]) -> PlannedTask` - One compiled task: its ordering result, and its dependencies from the producers of what it needs.
- `_plan(planned: Sequence[PlannedTask], request: str) -> Plan` - Builds the core `Plan`: signals, their uses, and one dependency proof per producing and consuming pair. A result several tasks need is one signal for each, so they may run side by side.
- `choose_architecture(tasks: Sequence[PlannedTask]) -> ArchitectureChoice` - A team when two or more roles are involved or two tasks are independent of each other; otherwise a single agent, with the reasons.
- `_ancestors(tasks: Sequence[PlannedTask]) -> dict[str, set[str]]` - For each task, every task it depends on directly or through others.
  - `_ancestors.visit(task_id: str) -> set[str]` - Collects one task's ancestors, remembering the result.
- `topological(tasks: Sequence[PlannedTask]) -> tuple[PlannedTask, ...]` - Tasks ordered so a task comes after everything it depends on.
- **class `PlanProposal`** - A validated plan awaiting a decision: the request, rationale, tasks, core plan, suggested architecture and roles. It runs nothing until `run_team` or `run_solo` is called.
  - `PlanProposal.gap_metadata(self) -> GapMetadata` - Property: the plan's roles and task count as the `GapMetadata` the core `Orchestrator` expects, for callers who want the governed path.
  - `PlanProposal.summary(self) -> str` - The plan as text for a person: the rationale, each task with its role and what it waits for, and the suggestion with its reasons.
  - `PlanProposal.solo_prompt(self) -> str` - The request followed by every task as a numbered step in dependency order, for one agent to work through.
  - `PlanProposal.run_solo(self, factory: SoloFactory, *, close: bool=True) -> Answer *(async)*` - Runs the steps in one agent built by the caller's factory from all the roles, and closes it.
  - `PlanProposal.run_team(self, factory: WorkerFactory, *, max_parallel: int=DEFAULT_PARALLEL, on_task: TaskEvent | None=None, close: bool=True, completed: Mapping[str, str | TaskOutcome] | None=None, attempts: int=1, notes: Mapping[str, str] | None=None, should_retry: Callable[[PlannedTask], bool] | None=None, check: TaskCheck | None=None, hold: HoldRule=irreversible, redos: int=1, reached: Reached | None=None, control: TeamControl | None=None, record: StatusRecord | None=None, files: TaskFiles | None=None, behind: Behind | None=None, should_check: ShouldCheck | None=None) -> TeamResult` *(async)* - Runs the tasks as a team through `starter/team_run.py`. `check` judges each result, `hold` says which calls wait for a verified one, `redos` bounds withdrawals, `reached` adds links through files and `control` is the host's handle. Results in `completed` are replayed, `notes` go into a task's first prompt and `should_retry` can stop retries. `should_check` picks which finished tasks `check` is asked about; the others are used unchecked.
  - `PlanProposal.worker_prompt(self, task: PlannedTask, outcomes: Mapping[str, TaskOutcome]) -> str` - A task's prompt: the original request, its instructions, when it is done and the earlier results, an unverified one labelled as such.
  - `PlanProposal.final_text(self, outcomes: Mapping[str, TaskOutcome]) -> str` - The answer of the final task, or each final task's answer under its name when there are several.
- `_signal(name: str, taker: str, takers: Mapping[str, Sequence[str]]) -> str` - The name of one hand-over: the result, or the result and the taker when several tasks need it.
- `planner_instructions(roles: Sequence[Role], max_tasks: int, guidance: str='') -> str` - The planner model's instructions: keep plans small, one task when the job is simple, how to name tasks and results, and the roles available.
- **class `Planner`** - Asks a model for a plan draft, compiles and validates it, and feeds problems back for a corrected draft, up to `max_attempts` times. Roles come from the caller; with none, a single generic worker.
  - `Planner.__init__(self, *, model: ModelSetup, roles: Sequence[Role]=(), max_tasks: int=DEFAULT_MAX_TASKS, max_attempts: int=DEFAULT_ATTEMPTS, workspace: Path=DEFAULT_WORKSPACE / 'planner', guidance: str='') -> None` - Takes the model, roles, task and attempt limits and the workspace; rejects a limit below one and duplicate role names.
  - `Planner.plan(self, request: str, *, context: str='') -> PlanProposal` - Returns a `PlanProposal` for a request, or raises `PlannerError` naming the last problems; an empty request is refused.
  - `Planner.plan_sync(self, request: str, *, context: str='') -> PlanProposal` - `asyncio.run` of `plan`.
  - `Planner._ask(self, prompt: str, problems: list[str]) -> PlanDraft | None *(async)*` - One planner run for one prompt; returns the draft or records why there was none.
- `_retry_prompt(request: str, previous: str, problems: Sequence[str]) -> str` - The request, the previous draft and the problems, asking for a corrected plan.

**Algorithms & invariants.** `PlanValidator` accepts a task that needs a result nobody produces, so `compile_draft` rejects that itself. Naming slips (case, underscores, spaces) are fixed rather than retried, because live models repeated them. A task id or result name that has no letters or digits, a role that does not exist, a duplicate producer and a cycle are refused with the task named. A team task starts as soon as its inputs are ready, up to `max_parallel` at once; one that fails makes its dependents `skipped`.

---

### `starter/session_store.py` - a session's turns on disk as a hash chain

**Role in the workflow.** One JSONL file per session under `.agent-sessions/` in the workspace: a start record (agent, time, and where it was forked from) then one record per turn (prompt, status, answer, steps, a one-line summary per tool call). Records are chained, so editing or dropping one is found when the session is resumed. A fork copies the turns up to a point into a new session and records the source, the turn and the source turn's hash. The retention inventory lists this directory as unclassified and retention does not prune it.

**Contents**

- `validate_session_id(session_id: str) -> str` - Accepts 1 to 64 letters, digits, dots, underscores and dashes, starting with a letter or digit; anything else raises `ValueError` saying so (the id becomes a file name).
- **class `SessionStore`** - The sessions of one workspace.
  - `SessionStore.__init__(self, root: Path) -> None` - Remembers the sessions directory; nothing is created until a session is.
  - `SessionStore.exists(self, session_id: str) -> bool` - True when the session's file exists.
  - `SessionStore.ids(self) -> list[str]` - The saved session ids, sorted.
  - `SessionStore.delete(self, session_id: str) -> None` - Removes one session's log file under the store's lock; raises `SESSION_NOT_FOUND` naming the saved sessions when it is missing.
  - `SessionStore.latest(self) -> str | None` - The id of the session file modified most recently, or none.
  - `SessionStore.create(self, session_id: str, agent: str, forked_from: dict[str, Any] | None=None) -> dict[str, Any]` - Writes the start record; an existing id raises `SESSION_EXISTS`.
  - `SessionStore.append(self, session_id: str, turn: dict[str, Any]) -> dict[str, Any]` - Adds the next numbered turn.
  - `SessionStore.records(self, session_id: str) -> list[dict[str, Any]]` - The verified records of a session; an unknown id raises `SESSION_NOT_FOUND`.
  - `SessionStore.fork(self, source: str, target: str, agent: str, at_turn: int | None) -> dict[str, Any]` - Creates the target session from the first `at_turn` turns of the source (all by default), keeping their times; a turn beyond what exists raises `SESSION_TURN_UNKNOWN`.
  - `SessionStore.verify(self, session_id: str) -> int` - Verifies the chain and returns the number of turns.
  - `SessionStore._log(self, session_id: str) -> ChainedLog` - The chained log for a validated id.
  - `SessionStore._existing(self, session_id: str) -> ChainedLog` - The log for a session that must exist.
  - `SessionStore._copy(self, session_id: str, kind: str, fields: dict[str, Any]) -> None` - Copies a session's turns and the summaries they cover into a new session.
  - `SessionStore.add_summary(self, session_id: str, text: str, upto: int, *, run_id: str | None=None) -> dict[str, Any]` - Appends a summary record covering turns up to a number, on the same hash chain, with the run that wrote it (`written_by`) when given.
  - `SessionStore.add_notes(self, session_id: str, notes: dict[int, dict[str, Any]], run_id: str | None=None) -> dict[str, Any]` - Store what each of these turns comes down to; a later note of a turn replaces it.
- `_now() -> str` - The current UTC time as ISO text.

---

### `starter/sessions.py` - sessions: continue a conversation across runs and processes, or fork it

**Role in the workflow.** A `Session` runs the agent with the session id as the project and gives the model a bounded digest of earlier turns (`session_history` in the task input): each turn's prompt, status, answer and a few tool summaries, newest kept first within `history_turns` (200) and `history_chars` (about a quarter of the context, and never less than 8,000), with the number left out stated. It is a deterministic digest, not a model summary and not a transcript. The turn is recorded after the run ends, so a run that crashes leaves no record. `fork` branches from any turn; the branches do not affect each other.

**Contents**

- `history_room(context: ContextProjectionPolicy | None) -> int` - How many characters of earlier turns fit well in a context: about a quarter of it.
- **class `Session`** - A named conversation on one agent.
  - `Session.__init__(self, agent: Agent, store: SessionStore, session_id: str, history_turns: int, history_chars: int, whole_turns: int=DEFAULT_WHOLE_TURNS) -> None` - Takes the agent, the store, the id and the two history bounds, each at least 1.
  - `Session.turns(self) -> list[dict[str, Any]]` - Property: the recorded turns, verified.
  - `Session.forked_from(self) -> dict[str, Any] | None` - Property: the source session, turn and hash if this session is a fork, otherwise none.
  - `Session.history(self) -> dict[str, Any]` - The bounded digest of earlier turns given to the model, oldest first, with `omitted_turns`.
  - `Session.run(self, prompt: str, *, input: dict[str, Any] | None=None, criteria: Sequence[str]=(), skills: Sequence[SkillContext]=(), cancellation: CancellationToken | None=None) -> Answer` - Runs the prompt with the digest and this session's id, then records the turn (also when it failed).
  - `Session.run_sync(self, prompt: str, *, input: dict[str, Any] | None=None, criteria: Sequence[str]=(), skills: Sequence[SkillContext]=()) -> Answer` - `asyncio.run` of `run`; inside a running loop it raises an error that says to await it.
  - `Session.fork(self, name: str | None=None, at_turn: int | None=None) -> Session` - A new session holding the turns up to `at_turn`, under the given name or a generated one.
  - `Session.verify(self) -> int` - Verifies the chain and returns the turn count.
  - `Session.compact(self, summary: str, upto: int | None=None, *, run_id: str | None=None) -> int` - Records a summary of the turns not yet covered and returns how many turns it covers.
  - `Session.summary(self) -> dict[str, Any] | None` - Property: the latest summary record, or none.
  - `Session.uncompacted_turns(self) -> list[dict[str, Any]]` - The recorded turns after the last summary.
  - `Session.add_turn(self, prompt: str, answer: str, *, status: str='completed', run_ids: Sequence[str]=(), steps: int=0, work: WorkRecord | None=None) -> None` - Add a turn that other agents did, such as a team, so that the next turn knows of it. `run_ids` names the runs its answer came from.
  - `Session.notes(self) -> dict[int, TurnNote]` *(property)* - What each noted turn comes down to, by its number.
  - `Session.turns_to_note(self) -> list[dict[str, Any]]` - The turns that are sent at length though they are not among the last: no summary covers them, they have no note, and one would be shorter.
  - `Session.add_notes(self, notes: Mapping[int, TurnNote], *, run_id: str | None=None) -> None` - Keep a note for each turn number; `run_id` names the agent run that wrote them.
- `_turn_record(prompt: str, answer: Answer, work: WorkRecord) -> dict[str, Any]` - The stored fields of a finished turn, with what the record says was done and what the answer leaves out.
- `_digest_turn(record: dict[str, Any], room: int) -> dict[str, Any]` - One turn as the model sees it, cut to the room there is, with what was done.
- `_clip(text: str, limit: int) -> str` - Truncates text with a marker.
- `runs_of(turn: dict[str, Any]) -> tuple[str, ...]` - The runs a turn of a session came from.
- `_work_of(work: WorkRecord, answer: str) -> dict[str, Any]` - The fields of a turn that hold its recorded work and what its answer leaves out.
- `_size(entry: dict[str, Any]) -> int` - The length of an entry as it is sent.
- `notes_in(records: Sequence[Mapping[str, Any]]) -> dict[int, TurnNote]` - The latest note of each turn in a session's records.
- `_noted_turn(record: dict[str, Any], note: TurnNote) -> dict[str, Any]` - One turn as its note, with what was done and what its answer left out.
- `_what_happened(record: dict[str, Any]) -> dict[str, Any]` - What the record says of a turn beside its answer.

---

### `starter/skill_files.py` - Agent Skills as folders: a SKILL.md header, a body and files beside it

*Starter layer · 220 lines · depends on: `foundations/contracts.py` · not re-exported at the package root*

**Role in the workflow.** Reads the open Agent Skills layout that Claude Code and Codex also use, so a skill written for either works here. `<name>/SKILL.md` starts with a `---` header holding `name` (lowercase letters, digits and single hyphens, equal to the folder name) and `description`, and optionally `allowed-tools`, `disable-model-invocation` and `argument-hint`; a Codex `agents/openai.yaml` with `allow_implicit_invocation: false` also makes a skill manual-only. A single `name.md` is still a skill, with its first line as the description. The module only finds, parses and renders; which skills a caller offers and what a skill may use stay with the caller. Every refusal names the file and the problem.

**Contents**

- **class `SkillDefinition`** *(dataclass)* - One skill: name, description, body, path, source label, folder, manual-only flag, allowed tools, argument hint and the bundled files (at most 50, relative paths).
- `parse_frontmatter(text: str, label: str) -> tuple[dict[str, Any], str]` - Splits a `---` header from the body; reads it as YAML with values kept as text (folded text, lists, nested values, true/false), or line by line when it is not valid YAML; an unclosed header or a line that is not `key: value` raises naming `label` and the line.
- `_yaml_header(text: str) -> dict[str, Any] | None` - The header read as YAML with every value kept as text, or None when it is not YAML or uses aliases.
- `_flag(value: Any) -> Any` - `true` and `false` as booleans, other text trimmed, anything else unchanged.
- `_plain_header(lines: Sequence[str], label: str) -> dict[str, Any]` - Reads `key: value` lines one by one, for headers whose text YAML refuses, such as a description with a colon in it.
- `_hint(value: Any) -> str | None` - The argument hint as text; a list becomes `[a] [b]`.
- `_scalar(text: str) -> str` - Trims a value and removes one pair of matching quotes.
- `_value(text: str) -> Any` - Turns a header value into a list, a boolean or a string.
- `_words(value: Any) -> tuple[str, ...]` - Splits `allowed-tools` into entries, keeping `Tool(pattern)` entries whole.
- `load_skill_definition(path: Path, source: str) -> SkillDefinition` - Reads and validates one skill file (not empty, at most 20,000 characters, valid name, description of at most 1,024 characters).
- `discover_skills(roots: Sequence[tuple[str, Path]], on_problem: Callable[[str], None] | None=None) -> list[SkillDefinition]` - A file that is not a readable skill is left out and reported to `on_problem` (a log warning without one). Finds folder and single-file skills in each root; a later root overrides an earlier one with the same name; returns them sorted by name.
- `render_skill(definition: SkillDefinition, arguments: str='') -> str` - The text to give the model: `$ARGUMENTS` and `$1` to `$9` replaced (a number without an argument is left as it is), `ARGUMENTS:` appended when the body does not use them, and the skill folder and its bundled files listed.
- `split_arguments(text: str) -> list[str]` - The words of an argument text, a quoted phrase as one. A backslash is kept and text with a lone quote, such as an apostrophe, is split at its spaces.
- `render_skill.fill(found: re.Match[str]) -> str` - The text for one placeholder; `$3` stays as it is when there is no third argument.
- `skill_file_text(definition: SkillDefinition, relative: str) -> str` - Reads a bundled file; a path that leaves the folder, a missing file or a single-file skill raises naming the choices.
- `skill_context_of(definition: SkillDefinition, arguments: str='') -> SkillContext` - The rendered text as a run context with a version that follows its content.

### `starter/skills.py` - skills as files: a markdown file becomes task context the model is given

**Role in the workflow.** `skill(path)` reads a file into the core `SkillContext` (id from the file name, version from a hash of its content). Pass skills to `Agent(skills=[...])` for every run or to a single `run(..., skills=[...])`.

**Contents**

- `skill(path: Path, *, skill_id: str | None=None) -> SkillContext` - Reads a file into a `SkillContext`; an empty file raises `ValueError` naming the path.

---

### `starter/core_tools.py` - the SDK's governed file tools, offered to an agent with one call

*51 lines · depends on: `foundations/contracts.py`, `tools/artifacts.py`, `tools/core/definitions.py`, `tools/core/services.py` · used by: `starter/__init__.py`, `starter/dev_tools.py`, tests · not re-exported at the package root*

**Role in the workflow.** `core_tools(root)` declares `read_file`, `glob` and `grep` over a directory and runs them with the existing `CoreToolDispatcher`. Passing `writable=("out.txt",)` adds `write_draft` and `edit_draft` for exactly those declared paths; with none, the artifact store is opened read-only so nothing is written.

**Contents**

- **class `CoreTools`** - The declarations and the dispatcher for the chosen core tools, and whether each call needs approval.
  - `CoreTools.run(self, name: str, call_arguments: dict[str, Any]) -> ToolExecutionResult` - Runs one core tool by name through the dispatcher and returns its `ToolExecutionResult`.
- `core_tools(root: Path, *, writable: Sequence[str]=(), only: Sequence[str] | None=None, needs_approval: bool=False, ask_human: HumanQuestionResponder | None=None) -> CoreTools` - Builds `CoreTools` for a directory: read tools always, write tools only for the declared writable paths, or exactly the tools named in `only` (for example just `web_fetch`); `needs_approval` makes every call to the group ask first.
- **class `MultiRootCoreTools`** - The governed file tools over several named directories, each call naming its root.
  - `MultiRootCoreTools.run(self, name: str, call_arguments: dict[str, Any]) -> ToolExecutionResult` - Routes a call to the single-root tool group for the root it names.
- `_dispatcher(root: Path, writable: Sequence[str], ask_human: HumanQuestionResponder | None=None) -> CoreToolDispatcher` - Builds the executor that sends each call to the right root's tools.
- `multi_root_read_tools(roots: Mapping[str, Path]) -> MultiRootCoreTools` - Read-only file tools over several named roots, with the first named `project`.

---

### `starter/models.py` - name a model once: the adapter and the binding the agent definition needs

**Role in the workflow.** A `ModelSetup` keeps an adapter together with the provider and model names the definition's `ModelBinding` must carry, so the two cannot disagree. `openai_chat` builds one for an OpenAI-compatible endpoint (OpenAI, OpenRouter, Gemini, xAI and similar) and `anthropic_messages` builds one for the Claude Messages API, each from an explicit key and model; there is no environment lookup and no default model, matching the adapters underneath.

**Contents**

- **class `ModelSetup`** - An `AgentModel`, its provider name, its model name and optional request parameters.
  - `ModelSetup.binding(self) -> FallbackModelBinding` - Property: the `FallbackModelBinding` for this setup, used for the primary binding's fallbacks and for failover.
- `default_text_answer(text: str) -> dict[str, Any]` - The starter's default answer object for a plain-text reply: status complete and the text as the answer.
- `openai_chat(*, base_url: str, api_key: str, model: str, provider: str='openai-compatible', timeout_seconds: float=60.0, allow_insecure_http: bool=False, json_mode: bool=True, parameters: dict[str, Any] | None=None, text_answer: Callable[[str], dict[str, Any]] | None=default_text_answer, tool_mode: str='auto') -> ModelSetup` - Builds a `ModelSetup` around `OpenAICompatibleAgentModel` (plain-text and unwrapped replies become the final answer through `text_answer`; pass `None` to require strict JSON turns) for an explicit endpoint; the endpoint rejects an empty key or a plain-HTTP URL unless `allow_insecure_http` is set. `json_mode=False` omits `response_format` for providers that reject it.
- `anthropic_messages(*, api_key: str, model: str, provider: str='anthropic', base_url: str=DEFAULT_BASE_URL, max_tokens: int=DEFAULT_MAX_TOKENS, timeout_seconds: float=120.0, allow_insecure_http: bool=False, cache_stable_prefix: bool=True, extra_headers: dict[str, str] | None=None, parameters: dict[str, Any] | None=None) -> ModelSetup` - Builds a `ModelSetup` around `AnthropicMessagesAgentModel` for the Anthropic Messages API from an explicit key and model; `max_tokens` is the per-turn output limit, `extra_headers` carries beta headers, and `cache_stable_prefix` controls the prompt-cache marker.

---

### `starter/team_run.py` - run the tasks of a plan, check each result and contain one found wrong late

*735 lines · depends on: `starter/agent.py`, `starter/cancel.py`, `starter/handoffs.py`, `starter/holds.py`, `starter/task_checks.py` · used by: `starter/__init__.py`, `starter/planner.py` · not re-exported at the package root*

**Role in the workflow.** The engine behind `PlanProposal.run_team`. A task starts as soon as everything it needs is done. A result the check rejects is tried again before any other task sees it. A result found wrong later, by the check of a task that used it or by the host through `TeamControl`, is withdrawn: every task it reached is stopped or has its result dropped, it is redone with the reason in its prompt, and those tasks run again. Other tasks keep running.

**Algorithms & invariants.** What a result reached is followed over the plan's links and, when `reached` is given (for example `runs_reached`), over files shared through the records. A redo waits until every stopped task has ended, so two runs of one task never overlap. A stopped `Agent` ends at its next step; a stand-in without `cancel` is cancelled at once. After `redos` withdrawals the task fails and its dependents are skipped. Changes a stopped task already made are not undone; its next prompt says so. A task's own irreversible calls run before its own check, so only later tasks are held.

**Contents**

- **class `TaskOutcome`** - How a task ended: `completed`, `failed` or `skipped`, its text, reason and run id, whether a check accepted it, the verdict, and the calls that were held.
  - fields: `status`, `text`, `reason`, `run_id`, `checked`, `verdict`, `held`, `support`, `combined`, `work`
- **class `Containment`** - One withdrawn result: why, the tasks it reached, which were stopped while running, which started tasks were left alone, whether it was redone, and a note when file links could not be read.
  - fields: `task`, `reason`, `reached`, `stopped`, `kept`, `redone`, `note`, `left`
- **class `TeamResult`** - Whether every task completed, the final text, the outcomes, the order tasks started and the containments.
  - fields: `ok`, `text`, `outcomes`, `order`, `containments`, `unmerged`, `suggestions`, `changed_directly`
  - `TeamResult.unchecked(self) -> tuple[str, ...]` *(property)* - The completed tasks no check accepted.
  - `TeamResult.unverified(self) -> tuple[str, ...]` *(property)* - The completed tasks whose check could not decide.
- **class `TeamControl`** - The host's handle on a running team; its methods may be called from any thread.
  - `TeamControl.__init__(self) -> None` - Starts unbound.
  - `TeamControl.reject(self, task_id: str, reason: str) -> None` - Withdraws a task's result and what it reached.
  - `TeamControl.accept(self, task_id: str) -> None` - Accepts a result its check could not decide, which releases held calls.
  - `TeamControl.outcome(self, task_id: str) -> TaskOutcome | None` - The outcome of a task so far, or None.
  - `TeamControl.problem(self, task_id: str) -> str | None` - Why a task's last attempt was not good enough.
  - `TeamControl.containments(self) -> tuple[Containment, ...]` *(property)* - The withdrawals so far.
  - `TeamControl.bind(self, run: TeamRun) -> None` - Ties the handle to a run and its event loop.
  - `TeamControl.release(self) -> None` - Ends that tie when the run is over.
  - `TeamControl._send(self, task_id: str, action: Callable[[TeamRun], None]) -> None` - Passes a change to the run's own thread; an unknown task or no running team raises `ValueError`.
  - `TeamControl.settle(self, task_id: str) -> dict[str, str]` - Accepts an undecided result after the team ended and before its files and record are closed; returns the tasks whose files could not be added, with why.
- **class `_Live`** - A running task: its cancel token, agent, future, run id and held calls.
  - fields: `token`, `agent`, `future`, `run_id`, `stopping`, `then`, `held`
- **class `TeamOptions`** - The options of `run_team` in one object.
  - fields: `max_parallel`, `on_task`, `close`, `attempts`, `should_retry`, `check`, `hold`, `redos`, `reached`, `record`, `files`, `behind`, `should_check`
- **class `TeamRun`** - One run of a plan.
  - `TeamRun.__init__(self, proposal: PlanProposal, factory: WorkerFactory, options: TeamOptions, known: Mapping[str, str | TaskOutcome], notes: Mapping[str, str]) -> None` - Takes the proposal, factory, options, results already known and notes.
  - `TeamRun.run(self) -> TeamResult` *(async)* - Starts what is ready, waits for a change and repeats until nothing is left.
  - `TeamRun.withdraw(self, task_id: str, reason: str, by: str=HOST) -> None` - Takes back a used result with everything it reached.
  - `TeamRun.accept(self, task_id: str) -> None` - Marks an undecided result as accepted.
  - `TeamRun._worth_checking(self, task: PlannedTask, live: _Live, ended: _Ended) -> bool` - Whether the caller wants this result checked; yes when it gave no rule.
  - `TeamRun._notify(self, event: str, task: PlannedTask, answer: Answer | None) -> None` - Tells `on_task`: `start`, `replayed`, `done`, `retry`, `failed`, `skipped`, `contained` or `stopped`.
  - `TeamRun._settled_order(self) -> list[str]` - The outcomes in the order the tasks first started.
  - `TeamRun._start_ready(self) -> None` - Starts ready tasks up to the limit; tasks being redone wait for stopped ones to end.
  - `TeamRun._redoing(self, name: str) -> bool` - Whether a task belongs to a withdrawal.
  - `TeamRun._ready(self, task: PlannedTask) -> bool` - Whether everything a task needs completed.
  - `TeamRun._parents(self, task: PlannedTask) -> frozenset[str]` - The tasks whose results a task is given.
  - `TeamRun._skip_rest(self) -> None` - Marks the tasks that can no longer run.
  - `TeamRun._wait(self) -> None` *(async)* - Waits for a task to end or a withdrawal, and settles the ended ones.
  - `TeamRun._abandon(self) -> None` *(async)* - Cancels what is still running when the run itself is cut off.
  - `TeamRun._reset(self, name: str, then: TaskOutcome | None) -> None` - Drops one task's result or stops it, to run again or to fail.
  - `TeamRun._stop(live: _Live) -> None` *(static)* - Asks a running worker to stop.
  - `TeamRun._reach(self, task_id: str) -> tuple[set[str], str | None]` - Everything a result reached, and a note when only plan links could be followed.
  - `TeamRun._work(self, task: PlannedTask, live: _Live) -> None` *(async)* - One task with its attempts, checks and events.
  - `TeamRun._upstream(self, name: str) -> frozenset[str]` - Every task whose result fed a task, directly or not.
  - `TeamRun._judged(self, task: PlannedTask, live: _Live, ended: _Ended, inputs: Mapping[str, str], attempt: int) -> tuple[TaskVerdict | None, tuple[str, ...]]` *(async)* - The check's verdict, or None without a check.
  - `TeamRun._attempt(self, task: PlannedTask, live: _Live, extra: str) -> _Ended` *(async)* - Builds a worker and runs it once, with its sources named and its calls held when needed.
    - `TeamRun._attempt.started(run_id: str) -> None` - Keeps the id of the run as it begins.
  - `TeamRun._held(self, task: PlannedTask, live: _Live, call: HeldCall) -> str | None` - Why a call must wait for a verified result, or None.
  - `TeamRun.settle(self, task_id: str) -> dict[str, str]` - Marks the result accepted and tells the ledger.
  - `TeamRun._run_of(self, name: str) -> str | None` - The run id behind a task's current result.
  - `TeamRun._after_withdrawal(self, left: tuple[str, ...]) -> str` - The note about files that were not put back.
  - `TeamRun._carried(self, task: PlannedTask) -> bool` - Whether a kept result still stands, with the verdict the signed record has for it.
  - `TeamRun._tried(self, task: PlannedTask, live: _Live, extra: str, number: int) -> tuple[Answer | None, str | None]` *(async)* - Runs one attempt and settles its result; returns the answer and why it cannot be used, if it cannot.
  - `TeamRun._wrong_inputs(self, task: PlannedTask, live: _Live, verdict: TaskVerdict, reason: str) -> dict[str, str]` *(async)* - The earlier results to take back, with why: those the check blamed, or the earlier one the mistake came from when the check rejects that one too.
- **class `_Ended`** - How one attempt ended, before its result is judged.
  - fields: `answer`, `error`, `has_check`, `directory`, `work`

---

### `starter/toolbox.py` - everything an agent may call, behind one executor that runs only what was handed to it

*129 lines · depends on: `foundations/contracts.py`, `starter/holds.py`, `starter/hooks.py`, `starter/tools.py`, `tools/tools.py` · used by: `starter/__init__.py`, `starter/agent.py` · not re-exported at the package root*

**Role in the workflow.** `Toolbox` is the `ToolExecutor` the agent gets. It holds the function tools and core tools the caller passed, refuses two tools with one name, and answers a call to anything else with a failed result. A tool marked `needs_approval` asks the `approve=` callback first; with no callback, or when the callback says no, the call returns a `blocked` result that says which. A call that is not read-only is first checked against the hold in force (`starter/holds.py`).

**Contents**

- **class `ApprovalRequest`** - The tool name and the arguments of a call that needs approval, with the run and call ids a signed decision covers.
- **class `Refusal`** - What an `approve=` callback returns to say no and why: it is false in a condition, and its `reason` is added to the declined result the model reads.
- **class `Decision`** - An `approve=` answer that names who decided: `approved`, a `DecisionSource` (class of decider, identity, rule) and a `reason`. The toolbox records it with the call; a bare `bool` or `Refusal` is recorded as unattributed.
  - `Decision.__bool__(self) -> bool` - True when it approves.
  - `Refusal.__bool__(self) -> bool` - Always false, so a refusal reads as a refusal wherever the verdict is tested.
- **class `ToolGroup`** - Anything that declares several tools and runs them by name, such as `CoreTools` and `McpTools`. A group may carry `needs_approval`, which asks the `approve=` callback before every call to it.
  - `ToolGroup.run(self, name: str, call_arguments: dict[str, Any]) -> ToolExecutionResult` - Runs one of the group's tools by name and returns its `ToolExecutionResult`.
- **class `Toolbox`** - Runs the function tools and tool groups it was given; `enforces_authorization` is true because only handed-over tools can run and approval is checked inside.
  - `Toolbox.__init__(self, tools: Sequence[FunctionTool | ToolGroup], approve: Approver | None=None, *, guards: Sequence[BeforeTool]=(), refusal_status: Literal['blocked', 'failed']='blocked') -> None` - Registers function tools and tool groups, raising `ValueError` when two tools share a name. `guards` are before-hooks run inside the executor; `refusal_status` is the status a refused or declined call returns (`blocked` ends the run, `failed` lets the model see the refusal and continue).
  - `Toolbox.definitions(self) -> list[ToolDefinition]` - Property: every function tool's declaration plus every group's, read fresh each time so a group whose tools change (the forge) is current; raises `ValueError` naming a duplicated tool.
  - `Toolbox._collect(self) -> list[ToolDefinition]` - The declarations of the function tools followed by those of each group.
  - `Toolbox._unique(found: list[ToolDefinition]) -> list[ToolDefinition]` - Returns the declarations after checking that no tool name appears twice.
  - `Toolbox.execute(self, tool: ToolDefinition, context: ToolInvocationContext) -> ToolExecutionResult` - Runs the guards (a refusal returns a result with the refusal status), then a function tool or a group's tool (after approval when either requires it), or returns a failed result naming a tool the agent was not given.
- `Toolbox.execute.note_effects() -> None` - Records the files the call changed, once, whether it returned, raised, was stopped, or ended after it was given up on.
  - `Toolbox._group_for(self, name: str) -> ToolGroup | None` - The group that currently declares a tool name, or none.
  - `Toolbox._refusal(self, name: str, arguments: dict[str, Any], context: ToolInvocationContext) -> ToolExecutionResult | None` - None when the call may run; otherwise a `blocked` result for a missing callback or a declined call. The callback may be sync or async. Each answer is recorded through the `approvals` sink (`granted`, `rejected`, or `denied` when there is no callback); a grant that cannot be recorded refuses the call and names the error.
  - `Toolbox._required(self, name: str, arguments: dict[str, Any], function: FunctionTool | None) -> Requirement | None` - The class the authorization policy needs for a call that may write, from the tool's name, its declared side-effect class and target arguments (both unknown for a tool group such as MCP tools, so rules on them possibly match); None without a policy.
  - `Toolbox._registered(self, name: str, arguments: dict[str, Any], context: ToolInvocationContext, required: Requirement) -> ToolExecutionResult | None` - A call the policy leaves to a deterministic check and whose tool needs no approval runs on the strength of its registration: the grant is recorded with `tool registration` as the decider and the rule; a recording failure refuses the call.
  - `Toolbox._refused(self, error: str, code: str=CALL_REFUSED) -> ToolExecutionResult` - The result of a call that was not made: `CALL_DECLINED` when the approve callback said no, `CALL_REFUSED` when a rule or a hook did. `diagnose` lists both as warnings and never as the first error; the model sees the reason only.
  - `Toolbox._record(self, kind: ApprovalEventKind, name: str, arguments: dict[str, Any], context: ToolInvocationContext, reason: str, source: DecisionSource | None, *, strict: bool=False) -> None` - Writes one approval event bound to the call: run, agent, call id, a digest of the tool and its exact arguments, single use, and the decider when the answer named one; `strict` lets a recording failure reach the caller.

---

### `starter/task_checks.py` - judge the result of one task of a plan before any other task uses it

*265 lines · depends on: `starter/agent.py` and `starter/planner.py` (types only) · used by: `starter/planner.py`, `starter/team_run.py` · not re-exported at the package root*

**Role in the workflow.** `run_team(check=...)` calls the caller's check with a `TaskReview`. It returns True, False, None, a reason string, `(accepted, reason)` or a `TaskVerdict`. `review_with(factory)` makes a check from an agent the caller builds with `output=ReviewReply`; that reviewer always sees the original request and the inputs of the task, since a reviewer shown only the answer cannot see that the answer drifted from the request.

**Algorithms & invariants.** A check that raises, returns something else, or blames a task that gave no result could not decide, so the verdict is `unknown` and never `accepted`. Retries after a rejection count as attempts.

**Contents**

- **class `TaskReview`** - What a check is shown: the request, the task, the answer, the run id, the earlier results it was given and the attempt.
  - fields: `request`, `task`, `text`, `run_id`, `inputs`, `attempt`, `directory`, `unmentioned`, `unmentioned_omitted`, `unmentioned_problem`, `combined`, `suspected`, `work`
- **class `TaskVerdict`** - `accepted`, `rejected` or `unknown`, the reason, and in `blames` the earlier tasks whose results are the real problem.
  - fields: `verdict`, `reason`, `blames`, `wrong_text`, `basis`
- `judge(check: TaskCheck, review: TaskReview, upstream: frozenset[str] | None) -> TaskVerdict` *(async)* - Calls a check, sync or async, and turns whatever it does into a verdict.
- `_verdict(name: str, answer: Any) -> TaskVerdict` - Reads the accepted return forms; anything else is `unknown` with the type named.
- **class `ReviewReply`** *(bases: BaseModel)* - The output a reviewing agent gives: verdict, reason and the names of wrong earlier results.
  - fields: `verdict`, `reason`, `wrong_inputs`, `wrong_text`
- `review_with(factory: Callable[[], Agent]) -> TaskCheck` - A check that asks an agent the caller builds; a review that does not complete is `unknown`.
  - `review_with.review(item: TaskReview) -> TaskVerdict` *(async)* - Builds the reviewer, runs it once and closes it.
- `_prompt(item: TaskReview) -> str` - The reviewer's instructions for one task.
- `_material(item: TaskReview) -> dict[str, Any]` - The request, task, inputs and answer as the reviewer's input.
- `checked_by(method: CheckMethod, check: TaskCheck, *, name: str | None=None) -> TaskCheck` - The same check, declared to rest on `method`: "program" for one that runs something, "human" for one that asks a person. A check that declares nothing counts as undeclared.
  - `checked_by.declared(review: TaskReview) -> TaskVerdict` *(async)* - Asks the check and names its method.
- `check_all(*checks: TaskCheck) -> TaskCheck` - One check made of several, asked in order: the first rejection decides, and the result is accepted only when every one accepts. The verdict rests on all that were asked.
  - `check_all.all_checks(review: TaskReview) -> TaskVerdict` *(async)* - Asks the checks in order and joins what they rest on.
- `_declared(check: TaskCheck, name: str) -> CheckBasis` - The basis of a check that says nothing about itself.
- `_model_basis(agent: Any, answer: Any) -> CheckBasis` - The basis of an agent's review: its models, its run and the tools it used.

---

### `starter/status_record.py` - write every verdict, release and withdrawal of a team as a signed event

*165 lines · depends on: `observability/item_status.py`, `agent/runtime.py` · used by: `starter/team_ledger.py`, `starter/team_run.py`, `starter/__init__.py` · not re-exported at the package root*

**Role in the workflow.** The record is a run of its own beside the workers' runs, chained and checkpointed like them, so `verify_local_run` covers it. The closing entry holds the count and the final states, which is how a missing verdict is noticed.

**Contents**

- **class `StatusRecord`** - The signed record of one team, a run of its own named `team-…`. A record left open reads as a run with no end.
  - `StatusRecord.__init__(self, services: AgentRuntimeServices, *, name: str | None=None) -> None` - Starts the record in the caller's runtime services.
  - `StatusRecord.services(self) -> AgentRuntimeServices` *(property)* - The services the record is written to.
  - `StatusRecord.__enter__(self) -> StatusRecord` - Returns the record.
  - `StatusRecord.__exit__(self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None) -> None` - Closes it, with the error as the problem if there was one.
  - `StatusRecord.note(self, item: str, run_id: str | None, state: ItemState, action: StatusAction, *, by: str, reason: str | None=None, rests_on: Mapping[str, str | None] | None=None, seen: Mapping[str, str] | None=None, checks: Sequence[CheckSupport]=()) -> None` - Writes one decision and signs a checkpoint. `seen` maps what the decider was shown to its text; only the digests are kept.
  - `StatusRecord.files(self, action: str, item: str, run_id: str | None, changes: Sequence[Mapping[str, Any]], reason: str | None=None) -> None` - Writes what happened to the files of a result: merged, waiting, discarded, conflict, put back or not put back, with their digests.
  - `StatusRecord.close(self, problem: str | None=None) -> None` - Writes the number of entries and the final state of each result, ends the run and signs the last checkpoint.
  - `StatusRecord._emit(self, event_type: str, status: str, payload: dict[str, Any]) -> Any` - Appends one event to the record's own run.
  - `StatusRecord._context(self) -> TelemetryContext` - The telemetry context of that run.
  - `StatusRecord._checkpoint(self, *, final: bool=False) -> None` - Signs the head of the run where checkpoints are kept.
  - `StatusRecord.suggested(self, found: OriginSuggestion, run_id: str | None) -> None` - Record a suggested start for a redo, whether or not the check agreed with it.

---

### `starter/task_files.py` - give each attempt its own copy of the project and merge it once accepted

*537 lines · depends on: `foundations/atomic_io.py`, `foundations/hashing.py`, `tools/artifacts.py`, `starter/effects.py` · used by: `starter/team_ledger.py`, `starter/team_run.py`, `starter/__init__.py` · not re-exported at the package root*

**Role in the workflow.** A rejected attempt leaves the project unchanged. Two accepted tasks that edit the same file are joined when they changed different lines, and the check is then shown the joined file; edits to the same lines are a conflict. The copy is not a sandbox: a full path, a network call or a shared folder is still reached, but project files that change while an attempt runs are named. With `git=True` the copy can read the project's history, and commits made in it are not kept.

**Contents**

- **class `FileChange`** - One file an attempt changed: its digest before and after, None where it did not exist, and its mode.
  - fields: `path`, `before`, `after`, `mode`
  - `FileChange.payload(self) -> dict[str, Any]` - The change as the status record stores it.
- **class `MergeReport`** - The tasks whose files were added to the project, and why any other could not be.
  - fields: `merged`, `conflicts`
- **class `UndoReport`** - The files put back per task, and those left because they changed again since.
  - fields: `restored`, `kept`
- **class `_Copy`** - The folder of one attempt and the digests it began with.
  - fields: `directory`, `base`, `stamps`, `project`
- **class `_Kept`** - Changes kept aside, the tasks they were built on, and whether they are approved.
  - fields: `changes`, `upstream`, `approved`
- **class `TaskFiles`** - The separate copies of one team. The caller chooses the folders to leave out (`ignored`), the folders to share (`link`) and the size limits.
  - `TaskFiles.__init__(self, project: Path, *, directory: Path | None=None, ignored: frozenset[str]=DEFAULT_IGNORED, link: Sequence[str]=(), max_files: int=MAX_COPIED_FILES, max_bytes: int=MAX_COPIED_BYTES, record_writes: Path | None=None, before_write: Callable[[str], None] | None=None, git: bool=False) -> None` - Makes the temporary folder. `before_write` is told each project file about to change; `record_writes` is where the agents' tools record file versions.
  - `TaskFiles.problem(self) -> str | None` - Why the project cannot be copied, such as its size, or None.
  - `TaskFiles.open(self, task: str, upstream: Iterable[str]=()) -> Path` - A fresh copy for one attempt, with the changes of the tasks before it that are not in the project yet.
  - `TaskFiles.submit(self, task: str, upstream: Iterable[str]=()) -> tuple[FileChange, ...]` - Keeps aside what the attempt changed; the project is not touched.
  - `TaskFiles.approve(self, task: str) -> MergeReport` - Adds a task's changes once those it was built on are in. Approving one task can let others that waited for it in too.
  - `TaskFiles.drop(self, task: str) -> tuple[FileChange, ...]` - Forgets changes that were not merged.
  - `TaskFiles.undo(self, tasks: Iterable[str]) -> UndoReport` - Puts back what the merged changes replaced, newest first. A file that has changed since is left alone and named.
  - `TaskFiles.finish(self, task: str) -> None` - Deletes the copy of one task; what it did not submit is discarded.
  - `TaskFiles.pending(self) -> dict[str, tuple[str, ...]]` - The changed files per task that are not in the project.
  - `TaskFiles.close(self) -> str | None` - Deletes every copy; the path of what could not be deleted, or None.
  - `TaskFiles._delete(self, directory: Path) -> None` - Removes the shared-folder links first, so deleting a copy never follows one into the project.
  - `TaskFiles._listing(self, root: Path) -> dict[str, Path]` - The files to copy; raises ValueError when they pass the limits.
  - `TaskFiles._changes(self, task: str) -> tuple[FileChange, ...]` - Compares a copy with the digests it began with and keeps the new contents.
  - `TaskFiles._digest(self, relative: str) -> str | None` - The digest of a project file now, or None.
  - `TaskFiles._conflict(self, changes: Sequence[FileChange]) -> str | None` - Names the files that changed in the project after the attempt began, and the task that changed them.
  - `TaskFiles._apply(self, changes: Sequence[FileChange]) -> str | None` - Writes a set of changes, all or none: a failed write puts the earlier ones back.
  - `TaskFiles._put(self, target: Path, digest: str | None, mode: int | None) -> None` - Writes the kept content for a digest, or deletes the file.
  - `TaskFiles._settle(self, paths: Iterable[str]) -> None` - Makes the project's own content the newest recorded version of each path, keeping its writer, so an attempt's private writes never read as the project's.
  - `TaskFiles.combine(self, task: str) -> tuple[str, ...]` - Join the submitted changes with what the project's files hold now, where both changed different lines. The changes then build on the project as it is. All files or none; the project is not touched.
  - `TaskFiles.changed_directly(self, task: str) -> tuple[str, ...]` - The project files that changed since the task's copy was made and not by a merge. They may be the task's doing, through a full path, or anyone else's.
  - `TaskFiles._keep(self, digest: str, data: bytes) -> None` - Stores a content under its digest.
  - `TaskFiles._joined(self, change: FileChange, now: str | None) -> bytes | None` - Both edits of one file, or None when they touch the same lines or when the content they started from is not known.
- `_write(target: Path, data: bytes | None, mode: int | None) -> None` - Replaces or deletes one file atomically.
- `_link_directory(source: Path, target: Path) -> None` - Links a shared folder into a copy: a junction on Windows, a symlink elsewhere.
- `_unlink_directory(target: Path) -> None` - Removes such a link without touching what it points at.
- `_make_writable(action: Callable[..., Any], path: str, error: BaseException) -> None` - Git keeps its objects read-only, which stops Windows from deleting them.
- `_stamp(path: Path) -> Stamp` - Size, modification time and file number, which tell an untouched file without reading it.

---

### `starter/team_ledger.py` - keep one status per result and apply it to the record and the files

*333 lines · depends on: `starter/status_record.py`, `starter/task_files.py`, `starter/task_checks.py`, `observability/item_status.py` · used by: `starter/team_run.py` · not re-exported at the package root*

**Role in the workflow.** `TeamRun` reports what happened to each attempt; the ledger records it, merges, keeps aside, discards or puts back its files, and marks what it reached.

**Contents**

- **class `Attempt`** - One attempt as the ledger needs it: its run, the runs it was given results of, and what was judged.
  - fields: `task`, `run_id`, `rests_on`, `seen`, `checks`
- **class `Carried`** - What the signed record says of a result kept from an earlier run; `usable` is false when it was withdrawn since.
  - fields: `verdict`, `reason`, `usable`
- **class `TeamLedger`** - Applies one rule to the record and the files together. With neither, it does nothing.
  - `TeamLedger.__init__(self, record: StatusRecord | None, files: TaskFiles | None, reached: Callable[[str], Iterable[str]] | None, parents: Mapping[str, Sequence[str]]) -> None` - Takes the record, the files, the caller's `reached` lookup and which task needs which.
  - `TeamLedger.separate(self) -> bool` *(property)* - Whether attempts work in separate copies.
  - `TeamLedger.open(self, task: str) -> Path | None` *(async)* - Opens the copy of one attempt in a worker thread, or returns None.
  - `TeamLedger.carried(self, attempt: Attempt, verdict: str | None, text: str) -> Carried` - Takes an earlier result as the signed record has it, not as the caller's notes do: a verdict the record does not hold, or holds for another text, is unknown.
  - `TeamLedger.failed(self, attempt: Attempt, reason: str) -> None` - Discards the files of an attempt that gave no usable result and records it as unknown.
  - `TeamLedger.rejected(self, attempt: Attempt, reason: str, by: str) -> None` - Discards the files, records the withdrawal and marks what the run reached.
  - `TeamLedger.completed(self, attempt: Attempt, verdict: TaskVerdict | None, by: str) -> str | None` - Records a result that may be used and adds its files when they may be added; returns why it cannot stand after all, or None.
  - `TeamLedger.released(self, task: str) -> dict[str, str]` - The host accepted an undecided result; returns the tasks whose files could not go in.
  - `TeamLedger.withdrawn(self, task: str, runs: Mapping[str, str | None], reason: str, by: str) -> tuple[str, ...]` - Takes back a result and what the tasks it reached produced; returns the files left because they changed again.
  - `TeamLedger.finish(self, task: str, run_id: str | None) -> None` - Deletes the copy of one task.
  - `TeamLedger._upstream(self, task: str) -> frozenset[str]` - Every task a task depends on, directly or not.
  - `TeamLedger._merge(self, task: str) -> dict[str, str]` - Approves the files of a task and records each merge and conflict.
  - `TeamLedger._waiting(self, attempt: Attempt) -> None` - Records that the files of an undecided result are kept out.
  - `TeamLedger._discard(self, attempt: Attempt, reason: str) -> None` - Records the changes of a refused attempt and drops them.
  - `TeamLedger._reach(self, task: str, run_id: str | None, reason: str, known: Sequence[str]) -> None` - Marks as unknown the runs that are not tasks, such as helpers, that a withdrawn run is linked to.
  - `TeamLedger._note(self, attempt: Attempt, state: ItemState, action: StatusAction, by: str, reason: str | None) -> None` - Writes one status entry, when there is a record.
  - `TeamLedger._files_note(self, action: str, task: str, run_id: str | None, changes: Sequence[FileChange], reason: str | None) -> None` - Writes one files entry, when there is a record.
  - `TeamLedger.note(self) -> str` *(property)* - What a worker is told about its copy.
  - `TeamLedger.open_result(self, task: str) -> Path | None` *(async)* - A copy of the project as one completed task left it, to judge that task again.
  - `TeamLedger.close_result(self, task: str) -> None` - Deletes that copy.
  - `TeamLedger.submit(self, task: str) -> None` *(async)* - Keep aside what the attempt changed; raises when it cannot be collected.
  - `TeamLedger.combine(self, task: str) -> tuple[str, ...]` - Join the task's edits, line by line, with those another task has added to the same files meanwhile, and name the files joined. A file that cannot be joined stays as it is and is reported as a conflict later. Nothing else runs between this and a merge right after it, so no edit can come in unseen.
  - `TeamLedger.suggested(self, found: OriginSuggestion, run_id: str | None) -> None` - Record where a mistake seemed to begin and what the check then said.

---

### `starter/check_basis.py` - say what a check rests on and how independent it is

*91 lines · used by: `starter/task_checks.py`, `starter/team_run.py`, `starter/team_ledger.py`, `starter/status_record.py` · not re-exported at the package root*

**Role in the workflow.** Every accepted result carries this, so a check by the worker's own model does not read as independent support.

**Contents**

- **class `Independence`** *(bases: StrEnum)* - How a check differs from the worker, the furthest first.
- **class `CheckBasis`** - What one check used: its method, the `models` that may have answered, its run and the tools it called. A model check with no tools judged from the text it was shown.
  - fields: `method`, `name`, `models`, `run_id`, `tools`
- **class `CheckSupport`** - One check and how it differs from the worker.
  - fields: `basis`, `independence`
  - `CheckSupport.payload(self) -> dict[str, Any]` - The support as the status record stores it.
- `support_of(bases: Iterable[CheckBasis], worker_models: Sequence[str]) -> tuple[CheckSupport, ...]` - Places each check by comparing its models with the worker's.
- `kinds_of_support(support: Iterable[CheckSupport]) -> tuple[Independence, ...]` - The different kinds of evidence that count as extra support, the furthest from the worker first. Two checks of one kind count once, and a check by the worker's own model not at all.
- `model_names(agent: Any) -> tuple[str, ...]` - The models that may answer for an agent, its fallbacks included; empty when it says none.
- `_independence(basis: CheckBasis, worker_models: Sequence[str]) -> Independence` - A shared model, fallbacks included, counts as the same model; an unnamed one as undeclared.

---

### `starter/copy_git.py` - git history in a copy, and joining two edits

*67 lines · used by: `starter/task_files.py` · not re-exported at the package root*

**Role in the workflow.** Lets a task read the project's history in its copy without being able to change the project's repository, and joins edits to different lines of one file.

**Contents**

- `add_history(git: str, project: Path, directory: Path, scratch: Path) -> bool` - Give a copy a repository of its own that borrows the project's objects. It has no remote, no hooks and no shared branch, so nothing done in it reaches the project. The copy works without one too, so a failure only leaves it out.
- `join_edits(git: str, ours: Path, base: Path, theirs: Path) -> bytes | None` - Both edits of one text file, or None when they touch the same lines.
- `_run(command: list[str], directory: Path) -> subprocess.CompletedProcess[bytes] | None` - Runs git with no prompts, a time limit and none of the caller's repository variables; None when it cannot run.

---

### `starter/redo_origin.py` - suggest which earlier task a mistake came from

*85 lines · used by: `starter/team_checks.py`, `starter/team_run.py`, `starter/team_ledger.py`, `starter/status_record.py` · not re-exported at the package root*

**Role in the workflow.** Follows the text a check quotes to the earliest task that already gave it. A suggestion alone never starts a redo.

**Contents**

- **class `OriginSuggestion`** - `task` is where the mistake seems to begin; `verdict` is what the check then said of it, with its own words in `said`.
  - fields: `task`, `seen_in`, `reason`, `verdict`, `said`
- `usable_quotes(quotes: Iterable[str], request: str) -> tuple[str, ...]` - The quotes worth following: long enough, and not simply words of the request.
- `suggest_origin(seen_in: str, quotes: tuple[str, ...], order: Sequence[str], answers: Mapping[str, str], runs: Mapping[str, str | None], behind: Behind | None) -> OriginSuggestion | None` - The earliest task before `seen_in` the quoted text leads to. `order` lists the tasks `seen_in` depends on, the earliest first, and `runs` the run of each task.
- `_plain(text: str) -> str` - One spelling of a text for comparing: single spaces, no case.
- `_holds(plain: str, quote: str) -> bool` - Whether the text has the quote as whole words, so "10" is not found in "100".

---

### `starter/team_checks.py` - ask the check about results and about suspects

*144 lines · depends on: `starter/task_checks.py`, `starter/redo_origin.py`, `starter/unmentioned.py` · used by: `starter/team_run.py` · not re-exported at the package root*

**Role in the workflow.** Stands between the team runner and the caller's check.

**Contents**

- **class `Work`** - What a check needs to know of a finished attempt beside its answer.
  - fields: `models`, `unmentioned`, `record`
- **class `Earlier`** - A completed earlier task, as a check is asked about it again.
  - fields: `task`, `text`, `run_id`, `inputs`
- `work_of(agent: Any, answer: Any) -> Work` - The models behind an attempt and the results its answer leaves out. An agent that keeps no records, such as a stand-in of the caller, gives none.
- **class `TaskJudge`** - Asks the caller's check about a result, and about where a rejected one went wrong.
  - `TaskJudge.__init__(self, check: TaskCheck, request: str, behind: Behind | None) -> None` - Keeps the check, the request and `behind`.
  - `TaskJudge.review(self, task: PlannedTask, text: str, run_id: str | None, inputs: Mapping[str, str], upstream: frozenset[str], *, attempt: int=1, directory: Path | None=None, work: Work | None=None, combined: tuple[str, ...]=(), suspected: str | None=None) -> TaskVerdict` *(async)* - Builds the `TaskReview` and asks the check.
  - `TaskJudge.origin(self, task_id: str, run_id: str | None, verdict: TaskVerdict, order: Sequence[str], earlier: Mapping[str, Earlier], open_copy: Callable[[str], Awaitable[Path | None]]) -> OriginSuggestion | None` *(async)* - Look for an earlier start than the one the check blamed, and ask the check about it.

---

### `starter/unmentioned.py` - find tool results an answer leaves out

*158 lines · depends on: `memory/context_projection.py` · used by: `starter/team_checks.py`, `starter/task_checks.py` · not re-exported at the package root*

**Role in the workflow.** Points the check at evidence the worker saw and did not report.

**Contents**

- **class `UnmentionedResult`** - One result: `why` says the call failed, its text has a warning, or it was left out.
  - fields: `tool`, `call_id`, `arguments`, `status`, `why`, `excerpt`
  - `UnmentionedResult.payload(self) -> dict[str, str]` - The result as a check is shown it.
- **class `Unmentioned`** - The results to show, and why any could not be read or did not fit.
  - fields: `results`, `omitted`, `problem`
- `unmentioned_results(journal: FileToolResultJournal, run_id: str, answer: str, *, limit: int=MAX_RESULTS, max_chars: int=MAX_EXCERPT_CHARS) -> Unmentioned` - The results of one run its answer leaves out: failed calls first, then results with a warning in them, then the rest, each newest first. Only the last of several equal calls counts, so a test that failed and later passed is not listed.
- `tools_used(journal: FileToolResultJournal, run_id: str) -> tuple[str, ...]` - The tools a run got a result from, each once.
- `_examine(call: dict[str, Any], result: dict[str, Any], said: set[str], max_chars: int) -> UnmentionedResult | None` - Decides whether one result is failed, has a warning, was left out, or is mentioned.
- `_tokens(text: str) -> set[str]` - The particular words of a text: those with a digit, an underscore, a slash, a dot or a capital inside. Ordinary words say too little about which result is meant.
- `_text(value: Any) -> str` - A tool output or its arguments as plain text.
- `_cut(text: str, limit: int) -> str` - Shortens a text and says how much was left out.

---

### `starter/handover.py` - what a worker of a team is told

*140 lines · depends on: `starter/task_checks.py` · used by: `starter/planner.py`, `starter/team_run.py` · not re-exported at the package root*

**Role in the workflow.** Writes the task text of a worker. Beside its own task it gets each earlier answer with the recorded files, commands and verdict behind it, the results from further back in short, what was said before the request, and which later task needs what from it. It is asked to pass on what must hold as exactly that.

**Contents**

- `background(request: str, context: str) -> str` - The request, with what was said before it when there is any.
- `handover(request: str, context: str, task: PlannedTask, tasks: Sequence[PlannedTask], outcomes: Mapping[str, TaskOutcome]) -> str` - The whole task text of a worker.
- `named_results(task: PlannedTask) -> list[str]` - The results a task was asked for by name, without the ones that only set the order.
- `_has_text(name: str, outcomes: Mapping[str, TaskOutcome]) -> bool` - Whether an earlier task left an answer.
- `_behind(names: Sequence[str], by_id: Mapping[str, PlannedTask]) -> list[str]` - The tasks behind these, the nearest first.
- `_result(task: PlannedTask, outcome: TaskOutcome, limit: int | None=None) -> str` - One earlier result: its answer, what the record has of its work and what its check said.
- `_what_follows(task: PlannedTask, tasks: Sequence[PlannedTask]) -> str` - Who works on from this task and what each needs from it.

---

### `starter/work_record.py` - what a run did, from its records

*281 lines · depends on: `memory/context_projection.py`, `tools/artifact_locations.py`, `tools/artifacts.py` · used by: `starter/sessions.py`, `starter/agent.py`, `starter/team_run.py`, `starter/task_checks.py`, `starter/team_checks.py` · not re-exported at the package root*

**Role in the workflow.** An answer is what an agent says happened. This reads what did happen: the files the run changed, from its signed list of writes, and how each command ended, from the stored tool results. The next turn, the next agent, a check and the user get it beside the answer. `unsaid` names a command whose last run failed when no word of the answer admits a failure; it compares words, so it says where to look and decides nothing.

**Contents**

- **class `CommandRun`** - The last run of one command. `exit_code` is None when it was stopped, and then `outcome` says how.
  - fields: `command`, `exit_code`, `outcome`
  - `CommandRun.failed(self) -> bool` *(property)* - Whether it ended badly; exit 1 of a search or a comparison is an answer, not a failure.
  - `CommandRun.ended(self) -> str` *(property)* - How it ended, in words.
  - `CommandRun.__str__(self) -> str` - The command with how it ended.
- **class `WorkRecord`** - `problem` says why part of the record could not be read; the rest still holds.
  - fields: `files`, `commands`, `problem`
  - `WorkRecord.__bool__(self) -> bool` - Whether it holds anything.
  - `WorkRecord.failures(self) -> tuple[CommandRun, ...]` - The commands that ended badly and that no later run of the same program made good. A later run on fewer files counts, so this can miss a failure; it does not invent one.
  - `WorkRecord.unsaid(self, answer: str) -> tuple[CommandRun, ...]` - Those failures, when nothing in the answer says that something failed. It compares words, so it is a reason to look and not a verdict.
  - `WorkRecord.lines(self) -> list[str]` - The record in short, for a prompt.
  - `WorkRecord.payload(self) -> dict[str, Any]` - The record as JSON; `WorkRecord.of` reads it back.
  - `WorkRecord.of(cls, body: Any) -> WorkRecord` - The record a payload holds; an empty one when it holds none.
- `work_record(services: AgentRuntimeServices, run_id: str) -> WorkRecord` - What one run did, with the work of agents it called that reported theirs.
- `_files_written(services: AgentRuntimeServices, run_id: str) -> list[str]` - The files the run declared as its own writes, a deleted one marked so.
- `_add_call(call: Any, result: Any, files: dict[str, None], commands: dict[str, CommandRun]) -> None` - Adds what one tool result says of a command, or of the work of an agent it called.
- `_command_text(call: Mapping[str, Any]) -> str` - The command of a call, cut when long.
- `_program(command: str) -> str` - What a command runs, without its folder, variables and arguments: `pytest` for `cd app && python -m pytest -q`.
- `_bare(word: str) -> str` - A program's name without its folder and suffix.
- `_some(names: Sequence[str], limit: int) -> str` - The first names of a list and how many are left.

---

### `starter/turn_notes.py` - what an older turn of a session comes down to

*103 lines · depends on: `foundations/contracts.py` · used by: `starter/sessions.py` · not re-exported at the package root*

**Role in the workflow.** Holds the note that stands in for an older turn: the conclusion, the reasoning behind it, what was ruled out, what is open and the user's own limits. `Session.history` sends it instead of the turn; the turn stays in the session. The caller writes the note, usually with a cheap model, and `checked_note` refuses one with a figure the turn does not have.

**Contents**

- **class `TurnNote`** *(bases: StrictModel)* - The use of one turn. All of it empty says that the turn left nothing worth keeping.
  - fields: `concluded`, `because`, `ruled_out`, `still_open`, `user_said`
  - `TurnNote.__bool__(self) -> bool` - Whether the turn left anything.
  - `TurnNote.payload(self) -> dict[str, str | list[str]]` - The filled fields as JSON.
  - `TurnNote.text(self) -> str` - The note as lines of text.
- `checked_note(note: TurnNote, prompt: str, sources: Sequence[str], *, must_keep: Sequence[str]=()) -> TurnNote` - The note as it may be kept. A figure that is in none of `sources` raises `ValueError`. A quotation the user did not write is left out, and `must_keep` is added to the quotations. Long fields are cut.
- `_items(values: Sequence[str]) -> list[str]` - The items that are not blank, each cut and at most six.
- `_cut(text: str, limit: int) -> str` - Text cut to a limit, marked when it was.
- `_flat(text: str) -> str` - Text without case and extra spaces, to compare wordings.

---

### `starter/tools.py` - turn a plain Python function into a tool the SDK can declare, validate and run

**Role in the workflow.** `@tool` reads a function's name, docstring and type hints and produces a `FunctionTool`: a `ToolDefinition` whose JSON Schema comes from a pydantic model of the signature (no extra arguments allowed), the model itself for coercion, and the function. `read_only=True` declares an exploratory, parallel-safe tool; otherwise it is an action and runs serially. Sync functions run in a worker thread, async ones are awaited, and any exception becomes a failed result that names the tool and the exception type.

**Contents**

- **class `FunctionTool`** - A declared function: its `ToolDefinition`, the function, the argument model and whether each call needs approval.
  - `FunctionTool.name(self) -> str` - Property: the declared tool name.
  - `FunctionTool.run(self, call_arguments: dict[str, Any], on_late_end: Callable[[], None] | None=None) -> ToolExecutionResult` - Validates the arguments with the argument model, calls the function (a thread for sync, awaited for async) and returns its JSON-safe value, or a failed result naming the exception.
  - `FunctionTool._changes_things() -> bool` - Whether the tool may change something, by its side-effect class.
  - `FunctionTool._in_the_way(scope: str) -> list[str]` - Labels of the same agent's abandoned calls this call has to wait for: the same tool, or any that may change things when this one may too.
- `writer_manifest(tool_name: str) -> dict[str, Any]` - The writer of a file a tool saves: the agent, run, call and iteration of the call the toolbox is running (held in a context variable that reaches detached threads), or only the tool outside a call.
- `note_files_used(root: Path, paths: Iterable[str]) -> None` - Called from inside a tool that checks files (a simulator, a linter, a test runner) with the files it is about to read. Their digests go into `files_used` of the result, also when the tool then raises, so `attribute-result` can follow a bad result to the calls that wrote the files. Outside a tool call it does nothing.
- `_listed(noted: dict[str, str]) -> list[UsedFile]` - The noted files, sorted by path. · *Called by:* `starter/tools.py::FunctionTool.run`
- `tool(function: Callable[..., Any] | None=None, *, name: str | None=None, description: str | None=None, read_only: bool=False, needs_approval: bool=False) -> Any` - Decorator, bare or with `name=`, `description=`, `read_only=` and `needs_approval=`. Raises `ValueError` for a missing description or a variadic parameter, naming the function.
- `tool.build(target: Callable[..., Any]) -> FunctionTool` - Builds the `FunctionTool` for one function: description, argument model, schema and the read-only or action declaration.
- `_first_paragraph(docstring: str | None) -> str` - The first paragraph of a docstring on one line, or an empty string.
- `_argument_model(function: Callable[..., Any], tool_name: str) -> type[BaseModel]` - A pydantic model of the function's parameters (type hints resolved, defaults kept, extras forbidden); refuses `*args` and `**kwargs`.
- `_without_titles(schema: Any) -> Any` - The schema without pydantic's generated `title` strings, leaving values under `default`, `const`, `enum` and `examples` untouched.

---
