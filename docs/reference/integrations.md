# `integrations/` - optional, authority-preserving bridges to external frameworks and evaluators

Nothing in this package is imported by the core runtime. Each adapter loads its optional dependency lazily (`require_optional_module`) and keeps one rule: the SDK owns authority, evidence and durable state, and only a bounded, sanitised projection plus digests cross the boundary. `contracts.py` and `_utils.py` define that boundary (an `InteropRunEnvelope`, `InteropReceipt`, the sanitiser for key names and credential-shaped values, and the digest helper); `jev/` wraps the TypeSafe Jev evaluator as read-only advice (verification, exploration ordering, single-to-multi routing lift) that local policy may accept, reject or escalate; `langchain.py` and `langgraph.py` run SDK agents inside those frameworks or run a framework graph inside an SDK graph node.

| File | Lines | Role |
|---|---:|---|
| [`integrations/__init__.py`](#integrations__init__py---public-surface-of-the-integrations-package) | 109 | public surface of the integrations package |
| [`integrations/_utils.py`](#integrations_utilspy---private-sanitiser-digest-and-optional-import-helpers) | 152 | private sanitiser, digest and optional-import helpers |
| [`integrations/contracts.py`](#integrationscontractspy---framework-neutral-interop-contracts) | 98 | framework-neutral interop contracts |
| [`integrations/jev/__init__.py`](#integrationsjev__init__py---public-surface-of-the-jev-package) | 61 | public surface of the Jev package |
| [`integrations/jev/advisory.py`](#integrationsjevadvisorypy---verification-gate-that-adds-a-non-authoritative-jev-signal) | 143 | verification gate that adds a non-authoritative Jev signal |
| [`integrations/jev/architecture.py`](#integrationsjevarchitecturepy---monotonic-single-to-multi-routing-advice) | 164 | monotonic single-to-multi routing advice |
| [`integrations/jev/decision.py`](#integrationsjevdecisionpy---optional-typesafe-jev-evaluator) | 297 | optional TypeSafe Jev evaluator |
| [`integrations/jev/exploration.py`](#integrationsjevexplorationpy---optional-prioritisation-of-an-already-approved-candidate-set) | 149 | optional prioritisation of an already-approved candidate set |
| [`integrations/jev/models.py`](#integrationsjevmodelspy---jev-question-answer-request-result-and-receipt-contracts) | 171 | Jev question, answer, request, result and receipt contracts |
| [`integrations/jev/receipts.py`](#integrationsjevreceiptspy---receipt-sinks-for-jev-evaluations) | 57 | receipt sinks for Jev evaluations |
| [`integrations/langchain.py`](#integrationslangchainpy---optional-langchain-adapters) | 266 | optional LangChain adapters |
| [`integrations/langgraph.py`](#integrationslanggraphpy---optional-langgraph-adapters) | 317 | optional LangGraph adapters |
| [`integrations/observer.py`](#integrationsobserverpy---record-a-langchain-or-langgraph-run-in-the-ledger-and-as-opentelemetry-spans) | 601 | record a LangChain or LangGraph run in the ledger and as OpenTelemetry spans |
| [`integrations/receipts.py`](#integrationsreceiptspy---receipt-sinks-for-external-operations) | 65 | receipt sinks for external operations |
| [`integrations/adaptation/__init__.py`](#integrationsadaptation__init__py---public-surface-of-the-adaptation-package) | 39 | public surface of the adaptation package |
| [`integrations/adaptation/agent_hooks.py`](#integrationsadaptationagent_hookspy---record-and-gate-hosts-that-follow-the-agent-hooks-contract) | 92 | record and gate hosts that follow the Agent Hooks contract |
| [`integrations/adaptation/claude_agent.py`](#integrationsadaptationclaude_agentpy---record-and-gate-a-claude-agent-sdk-program) | 300 | record and gate a Claude Agent SDK program |
| [`integrations/adaptation/coverage.py`](#integrationsadaptationcoveragepy---what-an-adapter-can-and-cannot-show) | 97 | what an adapter can and cannot show |
| [`integrations/adaptation/files.py`](#integrationsadaptationfilespy---say-which-calls-of-another-sdk-read-or-write-a-file) | 81 | say which calls of another SDK read or write a file |
| [`integrations/adaptation/gate.py`](#integrationsadaptationgatepy---ask-a-rule-before-a-call-runs) | 68 | ask a rule before a call runs |
| [`integrations/adaptation/gateway_check.py`](#integrationsadaptationgateway_checkpy---compare-recorded-replies-with-those-the-gateway-saw) | 150 | compare recorded replies with those the gateway saw |
| [`integrations/adaptation/intake.py`](#integrationsadaptationintakepy---write-another-sdks-agents-as-ordinary-runs) | 571 | write another SDK's agents as ordinary runs |
| [`integrations/adaptation/kit.py`](#integrationsadaptationkitpy---the-checks-every-adapter-must-pass) | 212 | the checks every adapter must pass |
| [`integrations/adaptation/langgraph.py`](#integrationsadaptationlanggraphpy---record-and-gate-a-langgraph-or-langchain-program) | 388 | record and gate a LangGraph or LangChain program |
| [`integrations/adaptation/openai_agents.py`](#integrationsadaptationopenai_agentspy---record-and-gate-an-openai-agents-sdk-program) | 295 | record and gate an OpenAI Agents SDK program |
| [`integrations/adaptation/otel_traces.py`](#integrationsadaptationotel_tracespy---rebuild-runs-from-saved-opentelemetry-traces) | 276 | rebuild runs from saved OpenTelemetry traces |
| [`integrations/adaptation/plain.py`](#integrationsadaptationplainpy---values-of-another-sdk-as-json-and-text) | 59 | values of another SDK as JSON and text |
| [`integrations/adaptation/replies.py`](#integrationsadaptationrepliespy---read-a-providers-reply) | 126 | read a provider's reply |
| [`integrations/adaptation/results.py`](#integrationsadaptationresultspy---a-signed-status-for-any-agents-result) | 163 | a signed status for any agent's result |
| [`integrations/adaptation/rules.py`](#integrationsadaptationrulespy---ready-made-rules-for-the-gate) | 63 | ready-made rules for the gate |
| [`integrations/adaptation/versions.py`](#integrationsadaptationversionspy---the-installed-version-of-an-sdk) | 12 | the installed version of an SDK |

---

### `integrations/__init__.py` - public surface of the integrations package

*109 lines · depends on: `integrations/contracts.py`, `integrations/jev/__init__.py`, `integrations/langchain.py`, `integrations/langgraph.py`, `integrations/receipts.py` · used by: no other module (entry point or re-exported only) · not re-exported at the package root*

**Role in the workflow.** Re-exports the contracts, the Jev advisory classes, the LangChain and LangGraph adapters and the receipt sinks; importing it never imports LangChain, LangGraph or TypeSafe.

---

### `integrations/_utils.py` - private sanitiser, digest and optional-import helpers

*152 lines · depends on: `foundations/errors.py`, `foundations/hashing.py` · used by: `integrations/contracts.py`, `integrations/jev/decision.py`, `integrations/jev/models.py`, `integrations/langchain.py`, `integrations/langgraph.py` · not re-exported at the package root*

**Role in the workflow.** Every contract validator and every receipt digest in this package calls these.

**Contents**

- `_canonical_key(value: Any) -> str` - Normalises a key (camelCase, kebab, spaces, case) to lowercase snake form so variants of a forbidden name cannot slip through. · *Called by:* `integrations/_utils.py::assert_sanitized_interop_value`
- `assert_sanitized_interop_value(value: Any, *, _depth: int=0, _path: str='$') -> None` - Rejects values unsafe for a framework boundary: non-JSON types (tuples, sets, bytes and non-dict mappings raise `TypeError` naming the type and JSON path), nesting deeper than 16, lists over 256 items, objects over 128 entries, keys over 256 characters, strings over 16,384 characters, any dictionary key that is a credential or transcript name (token, secret, password, message, messages, approval, audit, capability and similar, including collapsed variants) and any string value that looks like a credential (`Bearer ...`, `sk-...`, `password=...`, private-key blocks, the shapes `redact_secrets` masks). Every message names the offending JSON path (`$.a[1].b`). · *Called by:* `integrations/_utils.py::canonical_digest`, `integrations/contracts.py::ExternalDecisionRequest.state_is_safe`, `integrations/contracts.py::ExternalDecisionResult.answers_are_safe`, `integrations/contracts.py::InteropRunEnvelope.projection_is_safe` (+5 more)
- `checked_interop_value(value: Any) -> Any` - Runs the sanitiser and re-raises its `TypeError` as `ValueError`, so a pydantic validator reports a `ValidationError` instead of leaking a raw `TypeError`; returns the value. · *Called by:* `integrations/contracts.py::InteropRunEnvelope.projection_is_safe`, `jev/models.py::JevDecisionRequest.state_is_redacted_json`
- **class `OptionalDependencyError`** *(exception; bases: RuntimeError)* - `RuntimeError` subclass raised when an optional dependency is missing; its message names the module and the exact `nailong-agent-sdk[<extra>]` install hint, and Jev reports it verbatim. · *Instantiated by:* `integrations/_utils.py::require_optional_module`
- `canonical_digest(value: Any) -> str` - Sanitises, then hashes with `canonical_hash`. Use it only for values that really cross the boundary; hashing a value whose keys include a forbidden name raises. · *Called by:* `integrations/contracts.py::InteropRunEnvelope.projection_digest_matches_projection`, `jev/models.py::JevDecisionRequest.state_digest`, `integrations/langgraph.py::LangGraphSdkNodeBinding.binding_digest`
- `require_optional_module(module_name: str, extra_name: str) -> Any` - Imports an optional dependency or raises `OptionalDependencyError` naming the module and the install hint `nailong-agent-sdk[<extra>]`. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._request_once`, `integrations/langchain.py::LangChainSdkRunnable.as_runnable`, `integrations/langchain.py::LangChainSdkToolFacade.as_tool`, `integrations/langgraph.py::build_langgraph_state_graph`

*Module-level names:* `_FORBIDDEN_KEYS`, `_FORBIDDEN_COLLAPSED_KEYS`, `_MAX_INTEROP_DEPTH`, `_MAX_INTEROP_LIST_ITEMS`, `_MAX_INTEROP_MAPPING_ENTRIES`, `_MAX_INTEROP_STRING_CHARS`

---

### `integrations/adaptation/__init__.py` - public surface of the adaptation package

*39 lines · used by: callers · not re-exported at the package root*

**Role in the workflow.** Names what callers need for any SDK. The adapters are imported from their own modules, so none of the SDKs they adapt is needed here.

---

### `integrations/adaptation/agent_hooks.py` - record and gate hosts that follow the Agent Hooks contract

*92 lines · depends on: `integrations/adaptation/intake.py`, `integrations/adaptation/coverage.py` · used by: callers · not re-exported at the package root*

**Role in the workflow.** One control for every host of that contract, at the level the contract allows.

**Contents**

- `agent_hooks_coverage() -> Coverage` - Level 1, recorded: the contract does not say which agent gave another its work.
- **class `AgentHooksControl`** - The interceptor to register with a host that follows the contract.
  - `AgentHooksControl.__init__(self, intake: RunIntake) -> None` - Keeps the intake and loads the optional `agent_hooks` package.
  - `AgentHooksControl.intercept(self, context: Mapping[str, Any]) -> Any` - Records what each point reports and answers `pre_tool_call` with allow or deny.
  - `AgentHooksControl._run(self, session: str, context: Mapping[str, Any]) -> str` - The run of a session, started when it is first seen.

---

### `integrations/adaptation/claude_agent.py` - record and gate a Claude Agent SDK program

*300 lines · depends on: `integrations/adaptation/intake.py`, `integrations/adaptation/coverage.py`, `integrations/adaptation/files.py` · used by: callers · not re-exported at the package root*

**Role in the workflow.** The adapter for that SDK, through its hooks and messages.

**Contents**

- `claude_agent_coverage() -> Coverage` - Level 2, traceable, with what the hooks do not show.
- `claude_files(tool: str, arguments: Mapping[str, Any], output: Any) -> FileUse | None` - The file rule for the SDK's own Read, Write, Edit and NotebookEdit tools.
- **class `_Spawn`** - A call that started a subagent and has not been tied to one yet.
  - fields: `run_id`, `call_id`, `tool`, `kind`, `prompt`
- **class `_Child`** - A subagent: its run, its type, the call that started it and its answer.
  - fields: `run_id`, `kind`, `spawned_by`, `answer`, `ended`
- **class `_Session`** - One client session: its current run, waiting spawns and subagents.
  - fields: `run_id`, `turns`, `spawns`, `children`
- **class `ClaudeAgentRecorder`** - Turns the hooks and messages of the Claude Agent SDK into runs.
  - `ClaudeAgentRecorder.__init__(self, intake: RunIntake, *, agent: str='main') -> None` - Keeps the intake and the name the main agent gets.
  - `ClaudeAgentRecorder.hooks(self) -> dict[str, list[Any]]` - The `hooks` option for `ClaudeAgentOptions`; with a gate, a hook that fails blocks the call.
  - `ClaudeAgentRecorder.handle(self, given: Any, tool_use_id: str | None, context: Any) -> dict[str, Any]` *(async)* - The one hook function: passes each event on by its name.
  - `ClaudeAgentRecorder.message(self, message: Any) -> None` - Take one message the client yielded; everything but the model's own is ignored.
  - `ClaudeAgentRecorder._prompted(self, session: _Session, prompt: str) -> None` - Starts a run for a new prompt and ends the one before it.
  - `ClaudeAgentRecorder._run_of(self, session: _Session, given: Mapping[str, Any]) -> str` - The run an event belongs to: the subagent's, or the session's.
  - `ClaudeAgentRecorder._before(self, session: _Session, given: Mapping[str, Any]) -> dict[str, Any]` - Asks the gate and remembers a call that will start a subagent.
  - `ClaudeAgentRecorder._child_started(self, session: _Session, given: Mapping[str, Any]) -> _Child` - Starts the run of a subagent, tied to its call when only one call fits.
  - `ClaudeAgentRecorder._link(self, session: _Session, child: _Child, spawn: _Spawn) -> None` - Records the handoff from the call to the subagent.
  - `ClaudeAgentRecorder._child_stopped(self, session: _Session, given: Mapping[str, Any]) -> None` - Keeps the answer and ends the run once its call is known.
  - `ClaudeAgentRecorder._end(self, child: _Child) -> None` - Ends a subagent's run with its answer.
  - `ClaudeAgentRecorder._after(self, session: _Session, given: Mapping[str, Any]) -> None` - Records what a call returned or how it failed.
  - `ClaudeAgentRecorder._returned(self, session: _Session, call_id: str, output: Any) -> Any` - The answer of the subagent as text, after tying the call to the subagent it names.
  - `ClaudeAgentRecorder._stopped(self, session: _Session, answer: Any) -> None` - Ends the session's run and any subagent still waiting to be tied.
- `_denied(reason: str) -> dict[str, Any]` - The hook answer that refuses a call with its reason.
- `_answer_text(output: Any) -> Any` - The text of a subagent's answer out of the call's structured result.
- `_can_block(sdk: Any) -> bool` - Whether the installed version can block a call when a hook fails.

---

### `integrations/adaptation/coverage.py` - what an adapter can and cannot show

*97 lines · depends on: `observability/telemetry_store.py` · used by: every adapter · not re-exported at the package root*

**Role in the workflow.** Every adapted run begins with this declaration, so a report can say what was not visible.

**Contents**

- **class `Basis`** *(bases: StrEnum)* - Whether the other SDK said a fact itself or the adapter worked it out.
- **class `SupportLevel`** *(bases: IntEnum)* - Recorded, traceable or controlled. Our own agent loop is above all three and declares nothing.
- **class `Sight`** *(bases: StrEnum)* - The kinds of fact an adapter can pass on.
- **class `Coverage`** *(bases: StrictModel)* - The framework, its version, the level, what is seen and the known gaps.
  - fields: `framework`, `version`, `level`, `sees`, `gaps`
  - `Coverage.level_is_backed_by_what_it_sees(self) -> Coverage` - Rejects a level whose needed facts are not all seen.
  - `Coverage.controlled(self) -> Coverage` - The same adapter with a gate that is asked before each call runs.
  - `Coverage.payload(self) -> dict[str, Any]` - The declaration as the event stores it.
- `declared_coverage(run_root: Path, run_id: str) -> Coverage | None` - What the adapter that recorded a run said it can see; None for a run of our own SDK.

---

### `integrations/adaptation/files.py` - say which calls of another SDK read or write a file

*81 lines · depends on: `foundations/` · used by: `integrations/adaptation/intake.py` · not re-exported at the package root*

**Role in the workflow.** The caller's rule turns file tools of another SDK into the reads and writes the tracing follows.

**Contents**

- **class `FileRead`** - `text` as the call returned it, starting at line `first_line` counted from 0.
  - fields: `path`, `text`, `first_line`
- **class `FileWrite`** - A call that left a file at this path.
  - fields: `path`
- `file_rule(*, reads: Mapping[str, str] | None=None, writes: Mapping[str, str] | None=None) -> FileRule` - A rule for tools that name the file in one argument: `reads` and `writes` map a tool name to that argument. A read must return the file's text and nothing else.
  - `file_rule.rule(tool: str, arguments: Mapping[str, Any], output: Any) -> FileUse | None` - Looks the tool up and returns the read or write it stands for.
- `inside(workspace: Path, path: str) -> str | None` - The path relative to the workspace, or None when it lies outside.
- `read_output(use: FileRead) -> dict[str, Any]` - The result shape in which our own file tool returns a window of lines.

---

### `integrations/adaptation/gate.py` - ask a rule before a call runs

*68 lines · used by: `integrations/adaptation/intake.py`, every adapter · not re-exported at the package root*

**Role in the workflow.** The one shape every rule has, whichever SDK is about to run the call.

**Contents**

- **class `ProposedCall`** - A call another SDK is about to run. `arguments` are what the tool will receive.
  - fields: `run_id`, `agent`, `tool`, `call_id`, `arguments`
- **class `CallRefused`** *(bases: Exception)* - Raised into the other SDK where raising is its only way to stop a call.
  - `CallRefused.__init__(self, call: ProposedCall, reason: str) -> None` - Keeps the call and the reason.
- `refusal_in(error: BaseException) -> CallRefused | None` - The refusal behind an error another SDK raised, which may have wrapped it.
- `every(*gates: Gate) -> Gate` - Refuse a call when any of the gates does, with the reason of the first that did.
  - `every.gate(call: ProposedCall) -> str | None` - Asks the gates in order.
- `verdict_of(gate: Gate, call: ProposedCall) -> str | None` - Asks a gate; an exception or an answer of the wrong type refuses the call.

---

### `integrations/adaptation/gateway_check.py` - compare recorded replies with those the gateway saw

*150 lines · depends on: `integrations/adaptation/replies.py`, `observability/model_gateway/` · used by: callers · not re-exported at the package root*

**Role in the workflow.** Finds model calls that the other SDK did not report to its hooks.

**Contents**

- **class `GatewayMatch`** *(bases: StrictModel)* - `hidden` replies passed the gateway and are in no record, `partial` ones are recorded in part, and `unseen` ones are recorded although the gateway never saw them.
  - fields: `received`, `matched`, `hidden`, `partial`, `unseen`, `unanswered`, `unreadable`
  - `GatewayMatch.ok(self) -> bool` *(property)* - Nothing hidden, partial or unseen.
  - `GatewayMatch.complete(self) -> bool` *(property)* - `ok`, and every reply could be read.
- `gateway_headers(origin: str) -> dict[str, str]` - The header another SDK's client must send so that the gateway files its calls together.
- `compare_with_gateway(run_root: Path, run_ids: Sequence[str], entries: Sequence[GatewayEntry], body: Body) -> GatewayMatch` - `entries` are the gateway's for the origin the runs were labelled with. Check them with `entries_problem` first: this compares what they say and does not verify them.
- `_recorded(run_root: Path, run_ids: Sequence[str]) -> list[tuple[str, str]]` - The replies in the audit logs of the runs, each with a label for the report.
- `_items(reply: Said) -> list[str]` - What a reply is matched by: each of its calls, or its text when it has none.
- `_texts(reply: Said) -> list[str]` - The hash of a reply's text, whatever its spacing.
- `_short(reply: Said) -> str` - A few words on a reply that do not repeat its text.

---

### `integrations/adaptation/intake.py` - write another SDK's agents as ordinary runs

*571 lines · depends on: `agent/runtime.py`, `tools/artifacts.py`, `integrations/adaptation/coverage.py`, `integrations/adaptation/gate.py` · used by: every adapter · not re-exported at the package root*

**Role in the workflow.** The one place that writes. The records are those of our own agent loop, so attribution, impact and status work on them unchanged.

**Contents**

- **class `Given`** - An earlier run whose answer is part of what an agent received.
  - fields: `run_id`, `label`, `basis`
- **class `SentBy`** - The call that handed an agent its work, and the argument that held the message.
  - fields: `run_id`, `call_id`, `tool`, `argument`
- **class `_Run`** - A run in progress: its turn, the calls asked for and settled, and whether its handoff is recorded.
  - fields: `agent`, `context`, `turn`, `issued`, `named`, `asked`, `settled`, `handed`
- **class `RunIntake`** - The one door through which adapters write. Safe to use from several threads.
  - `RunIntake.__init__(self, services: AgentRuntimeServices, coverage: Coverage, *, workspace: Path | None=None, file_rule: FileRule | None=None, gate: Gate | None=None) -> None` - Keeps the services, the coverage, the gate and the file rule; a gate raises the level.
  - `RunIntake.gated(self) -> bool` *(property)* - Whether a gate is set.
  - `RunIntake.open_runs(self) -> list[str]` *(property)* - The runs started and not ended.
  - `RunIntake.new_run_id(self, agent: str) -> str` - The agent's name with a random part.
  - `RunIntake.started(self, agent: str, *, run_id: str | None=None, task: str='', sent_by: SentBy | None=None, given: Sequence[Given]=(), parent_run_id: str | None=None) -> str` - Starts a run: declares the coverage, then records the start, the task and any handoff.
  - `RunIntake.handed(self, run_id: str, message: str, *, sent_by: SentBy | None=None, given: Sequence[Given]=()) -> None` - Record who gave a run its message. An adapter that learns it late may call this after `started`, once.
  - `RunIntake.turn(self, run_id: str, *, calls: Sequence[tuple[str, str, Any]]=(), text: str | None=None) -> None` - One reply of the model: the calls it asked for as (id, tool, arguments), or its text.
  - `RunIntake.ask(self, run_id: str, call_id: str, tool: str, arguments: Any) -> str | None` - The reason the gate refuses a call, or None when it may run. A refusal is recorded.
  - `RunIntake.proposed(self, run_id: str, call_id: str, tool: str, arguments: Any) -> ProposedCall` - The call as the gate is shown it.
  - `RunIntake.waiting(self, run_id: str) -> dict[str, str]` - The calls the model of a run asked for that have no result yet, id to tool.
  - `RunIntake.result(self, run_id: str, call_id: str, tool: str, arguments: Any, *, output: Any=None, error: str | None=None) -> None` - What a call gave back. A call the gate refused is already recorded and is skipped.
  - `RunIntake.finished(self, run_id: str, answer: Any=None, *, status: Ending='completed', error: str='') -> None` - End a run. `answer` is what other agents or the caller receive from it.
  - `RunIntake.abandon(self, reason: str) -> list[str]` - End every run still open as cancelled, for a program that stopped without saying so.
  - `RunIntake.answers_in(self, text: str, *, among: Sequence[str] | None=None) -> list[Given]` - Earlier runs whose whole answer appears in `text`. Answers shorter than `MIN_MATCHED_CHARS` are left out, since they can appear by chance.
  - `RunIntake._known(self, run_id: str) -> _Run` - The open run with this id, or an error that says whether it ended or never began.
  - `RunIntake._settle(self, run: _Run, call: ToolCall, result: ToolExecutionResult) -> None` - Records a call and its result in the events, the journal and the audit log.
  - `RunIntake._file_use(self, tool: str, arguments: Mapping[str, Any], output: Any) -> tuple[str, FileUse] | None` - What the file rule says of a call, when the path is inside the workspace.
  - `RunIntake._record_write(self, run: _Run, call: ToolCall, path: str) -> None` - Records the file version a call left.
  - `RunIntake._lifecycle(self, run: _Run, kind: str, *, iteration: int | None=None, severity: TelemetrySeverity=TelemetrySeverity.INFO, **details: Any) -> None` - Writes one lifecycle event of the agent.
  - `RunIntake._emit(self, run: _Run, event_type: str, status: str, payload: dict[str, Any], *, severity: TelemetrySeverity=TelemetrySeverity.INFO, audited: bool=True) -> Any` - Writes an event and, unless told otherwise, its audit entry.

---

### `integrations/adaptation/kit.py` - the checks every adapter must pass

*212 lines · depends on: `integrations/adaptation/intake.py`, `developer_tools/attribute_root_cause.py`, `developer_tools/trace_impact.py` · used by: the tests of the adapters, and authors of new ones · not re-exported at the package root*

**Role in the workflow.** An adapter's level is believed after its team passes these checks.

**Contents**

- **class `KitTask`** - What the adapter's team needs: the intake to record into and the tool to call.
  - fields: `intake`, `directory`, `calls`
  - `KitTask.look_up(self, item: str) -> str` - The tool the team must call; it counts its calls and returns the planted value.
- **class `KitReport`** *(bases: StrictModel)* - The declared coverage and what was not delivered.
  - fields: `coverage`, `problems`
  - `KitReport.ok(self) -> bool` *(property)* - Whether no problem was found.
- **class `_Findings`** - The problems found so far.
  - fields: `problems`
  - `_Findings.need(self, held: bool, problem: str) -> None` - Notes a problem when a condition does not hold.
- `run_kit(coverage: Coverage, team: Team, directory: Path, *, gated: bool=False) -> KitReport` - Run the team once and check the records; with `gated` run it again with a rule that refuses the tool. A team whose SDK stops with an error on a refusal must catch it.
- `_open_run(coverage: Coverage, team: Team, directory: Path, found: _Findings) -> Coverage` - Runs the team without a gate and checks everything its coverage declares.
- `_gated_run(coverage: Coverage, team: Team, directory: Path, found: _Findings) -> Coverage` - Runs the team with a rule that refuses the tool and checks that it did not run.
- `_refuse() -> Gate` - The rule that refuses the kit's tool.
  - `_refuse.gate(call: ProposedCall) -> str | None` - Asks the gate about the call; `None` lets it run.
- `_check_result(services: AgentRuntimeServices, finder: str, found: _Findings) -> None` - The call is recorded once, with its arguments and what came back.
- `_check_handoff(directory: Path, finder: str, writer: str, found: _Findings) -> None` - The writer's handoff names the finder and both sides agree.
- `_check_tracing(directory: Path, finder: str, writer: str, found: _Findings) -> None` - The planted value is traced to its call, and forward to the writer.
- `_runs(telemetry: TelemetryStore) -> dict[str, list[str]]` - The runs of each agent by name.

---

### `integrations/adaptation/langgraph.py` - record and gate a LangGraph or LangChain program

*388 lines · depends on: `integrations/adaptation/intake.py`, `integrations/adaptation/coverage.py` · used by: callers · not re-exported at the package root*

**Role in the workflow.** The adapter for that SDK, through its callbacks. `integrations/langgraph.py` is the other direction: our SDK driving a graph.

**Contents**

- `langgraph_coverage() -> Coverage` - Level 2, traceable, with what the callbacks do not show.
- **class `_Node`** - The run a callback belongs to and the state it shares.
  - fields: `run_id`, `scope`, `whole`
- **class `_Call`** - A tool call in progress.
  - fields: `node`, `call_id`, `tool`, `arguments`
- **class `_Scope`** - Which run last wrote each state key, by the hash of what it wrote.
  - fields: `writers`
- **class `LangGraphRecorder`** - Turns the callbacks of a LangGraph or LangChain program into runs.
  - `LangGraphRecorder.__init__(self, intake: RunIntake) -> None` - Keeps the intake and builds the callback handler.
  - `LangGraphRecorder.tool_wrapper(self) -> Callable[[Any, Callable[[Any], Any]], Any]` - `wrap_tool_call` for a `ToolNode`: a refused call comes back to the model as a message, where the callback alone could only stop the program.
  - `LangGraphRecorder.tool_wrapper.wrap(request: Any, handler: Callable[[Any], Any]) -> Any` - Asks the gate, then runs the call or returns the refusal.
  - `LangGraphRecorder.async_tool_wrapper(self) -> Callable[[Any, Callable[[Any], Awaitable[Any]]], Any]` - The same for async tools.
  - `LangGraphRecorder.async_tool_wrapper.wrap(request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any` *(async)* - Asks the gate, then runs the call or returns the refusal.
  - `LangGraphRecorder.middleware(self) -> Any` - The same as middleware for `create_agent`.
  - **class `LangGraphRecorder.middleware.Gate`** *(bases: base)* - The middleware class, made when it is asked for so that LangChain stays optional.
  - `LangGraphRecorder.middleware.Gate.wrap_tool_call(self, request: Any, handler: Any) -> Any` - Uses the wrapper.
  - `LangGraphRecorder.middleware.Gate.awrap_tool_call(self, request: Any, handler: Any) -> Any` *(async)* - Uses the async wrapper.
  - `LangGraphRecorder._refusal(self, request: Any) -> Any | None` - The message that tells the model a call was refused, or None.
  - `LangGraphRecorder._node_of(self, config: Mapping[str, Any] | None) -> _Node | None` - The run a tool request belongs to, from its callback config.
  - `LangGraphRecorder._chain_started(self, name: str, inputs: Any, uid: Any, parent: Any, metadata: Mapping[str, Any]) -> None` - Decides whether a chain is an agent of its own or part of one, and starts its run.
  - `LangGraphRecorder._start(self, uid: Any, agent: str, inputs: Any, scope: str, sender: SentBy | None=None, *, whole: bool=False) -> _Node` - Starts a run with the earlier runs its input came from.
  - `LangGraphRecorder._sources(self, inputs: Any, scope: str) -> list[Given]` - The runs that wrote the state values a node received.
  - `LangGraphRecorder._chain_ended(self, uid: Any, outputs: Any) -> None` - Remembers which run wrote which state value and ends the run.
  - `LangGraphRecorder._chain_failed(self, uid: Any, error: BaseException) -> None` - Ends the run as failed, as cancelled when it paused for input, or as done when it passed a command to its parent graph.
  - `LangGraphRecorder._model_ended(self, parent: Any, response: Any) -> None` - Records the model's reply.
  - `LangGraphRecorder._tool_started(self, name: str, inputs: Any, uid: Any, parent: Any, call_id: Any) -> None` - Asks the gate and stops the program when it refuses.
  - `LangGraphRecorder._tool_ended(self, uid: Any, output: Any, error: BaseException | None=None) -> None` - Records what a tool returned or how it failed.
- `said(value: Any) -> str` - The text of a state, a message or a value, without the identifiers messages carry.
- `_last(outputs: Any) -> str` - What an agent made with `create_agent` answers: its structured response or last message.
- `_pieces(value: Any) -> list[str]` - The hashes of a state value, one for each item of a list.
- `_update(outputs: Any) -> Any` - The state update in what a node returned, also inside a `Command`.
- `_argument(call: _Call) -> str` - The argument that held the message for a subagent: the only text one, or `task`.
- `_callback(recorder: LangGraphRecorder) -> Any` - The callback handler, made when it is asked for so that LangChain stays optional.
  - **class `_callback.Callback`** *(bases: base)* - Passes each callback to the recorder. Errors are raised, so a refusal stops the call.
  - `_callback.Callback.on_chain_start(self, serialized: Any, inputs: Any, *, run_id: Any, parent_run_id: Any=None, metadata: Any=None, **extra: Any) -> None` - A node or graph begins.
  - `_callback.Callback.on_chain_end(self, outputs: Any, *, run_id: Any, **extra: Any) -> None` - A node or graph ends.
  - `_callback.Callback.on_chain_error(self, error: BaseException, *, run_id: Any, **extra: Any) -> None` - A node or graph raises.
  - `_callback.Callback.on_chat_model_start(self, serialized: Any, messages: Any, **extra: Any) -> None` - Does nothing; without it LangChain would fall back to another callback.
  - `_callback.Callback.on_llm_end(self, response: Any, *, parent_run_id: Any=None, **extra: Any) -> None` - A model reply arrives.
  - `_callback.Callback.on_tool_start(self, serialized: Any, input_str: str, *, run_id: Any, parent_run_id: Any=None, inputs: Any=None, tool_call_id: Any=None, **extra: Any) -> None` - A tool is about to run.
  - `_callback.Callback.on_tool_end(self, output: Any, *, run_id: Any, **extra: Any) -> None` - A tool returned.
  - `_callback.Callback.on_tool_error(self, error: BaseException, *, run_id: Any, **extra: Any) -> None` - A tool raised.

---

### `integrations/adaptation/openai_agents.py` - record and gate an OpenAI Agents SDK program

*295 lines · depends on: `integrations/adaptation/intake.py`, `integrations/adaptation/coverage.py` · used by: callers · not re-exported at the package root*

**Role in the workflow.** The adapter for that SDK, through its run hooks and tool guardrails.

**Contents**

- `openai_agents_coverage() -> Coverage` - Level 2, traceable, with what the hooks do not show.
- **class `_Open`** - One Runner.run in progress. `anchor` is kept so its id is not reused.
  - fields: `anchor`, `run_id`, `agent`, `leaving`, `local`
- **class `OpenAIAgentsRecorder`** - Turns the run hooks of the OpenAI Agents SDK into runs.
  - `OpenAIAgentsRecorder.__init__(self, intake: RunIntake) -> None` - Keeps the intake and builds the hooks.
  - `OpenAIAgentsRecorder.guarded(self, agent: Any) -> Any` - A copy of the agent whose function tools ask the gate first, so the model is told why a call was refused. Without it the hooks still stop the call, by ending the run.
  - `OpenAIAgentsRecorder.guarded.check(data: Any) -> Any` - The guardrail: allows the call or returns the reason to the model.
  - `OpenAIAgentsRecorder.failed(self, error: BaseException) -> list[str]` - End the runs left open after `Runner.run` raised; the hooks do not report that.
  - `OpenAIAgentsRecorder._ask(self, call_id: str, tool: str, arguments: Any) -> str | None` - Asks the gate for the run that issued a call.
  - `OpenAIAgentsRecorder._model_started(self, context: Any, agent: Any, items: Any) -> None` - Starts a run at its first model call, or the next agent's after a handoff.
  - `OpenAIAgentsRecorder._sender(self, context: Any) -> SentBy | None` - The call that uses this agent as a tool, if one does.
  - `OpenAIAgentsRecorder._model_ended(self, context: Any, response: Any) -> None` - Records the reply, and the calls the provider ran itself.
  - `OpenAIAgentsRecorder._handed_over(self, context: Any, source: Any, target: Any) -> None` - Asks the gate about a handoff and records it as a call.
  - `OpenAIAgentsRecorder._tool_started(self, context: Any, tool: Any) -> None` - Asks the gate and ends the run when it refuses.
  - `OpenAIAgentsRecorder._local(self, context: Any, *, take: bool=False) -> tuple[str, str, Any] | None` - The next waiting shell, computer or patch call, whose hooks carry no call id.
  - `OpenAIAgentsRecorder._tool_ended(self, context: Any, result: Any) -> None` - Records what a tool returned.
  - `OpenAIAgentsRecorder._agent_ended(self, context: Any, agent: Any, output: Any) -> None` - Ends the run with its output.
- `_anchor(context: Any) -> Any` - What all hook contexts of one run share: the SDK gives each hook its own context object.
- `_key(context: Any) -> int` - The identity of that shared object.
- `_said(value: Any) -> str` - The text of an input, a message or an output.
- `_hooks(recorder: OpenAIAgentsRecorder) -> Any` - The hooks object, made when it is asked for so that the SDK stays optional.
  - **class `_hooks.Hooks`** *(bases: base)* - Passes each hook to the recorder.
  - `_hooks.Hooks.on_llm_start(self, context: Any, agent: Any, system_prompt: Any, input_items: Any) -> None` *(async)* - A model is about to be called.
  - `_hooks.Hooks.on_llm_end(self, context: Any, agent: Any, response: Any) -> None` *(async)* - A model reply arrives.
  - `_hooks.Hooks.on_handoff(self, context: Any, from_agent: Any, to_agent: Any) -> None` *(async)* - One agent passes the conversation to another.
  - `_hooks.Hooks.on_tool_start(self, context: Any, agent: Any, tool: Any) -> None` *(async)* - A tool is about to run.
  - `_hooks.Hooks.on_tool_end(self, context: Any, agent: Any, tool: Any, result: Any) -> None` *(async)* - A tool returned.
  - `_hooks.Hooks.on_agent_end(self, context: Any, agent: Any, output: Any) -> None` *(async)* - An agent gave its final output.

---

### `integrations/adaptation/otel_traces.py` - rebuild runs from saved OpenTelemetry traces

*276 lines · depends on: `integrations/adaptation/intake.py`, `integrations/adaptation/coverage.py` · used by: callers · not re-exported at the package root*

**Role in the workflow.** For a program that already exports GenAI traces and has no adapter.

**Contents**

- **class `Span`** - One span: its place in the tree, its times, its attributes and its error.
  - fields: `span_id`, `parent_id`, `name`, `start`, `end`, `attributes`, `failed`
  - `Span.operation(self) -> str | None` *(property)* - The GenAI operation name, or None.
  - `Span.json_value(self, name: str) -> Any` - An attribute that holds JSON, which exporters also write as a string.
- **class `ImportedTrace`** - The coverage the trace supports, the run of each agent span, and how many spans were left out.
  - fields: `coverage`, `runs`, `skipped`
- `read_spans(path: Path) -> list[Span]` - The spans of a file that holds one OTLP JSON object, or one on every line.
- `spans_of(document: Mapping[str, Any]) -> Iterable[Span]` - The spans of one OTLP JSON object.
- `import_trace(services: AgentRuntimeServices, spans: Iterable[Span], *, workspace: Path | None=None, file_rule: FileRule | None=None) -> ImportedTrace` - Replays the spans in time order into runs.
- `_coverage(spans: list[Span]) -> Coverage` - The level the contents of the trace support, with counts of what is missing.
- `_start(intake: RunIntake, known: dict[str, Span], runs: dict[str, str], span: Span) -> None` - Starts the run of an agent span, tied to the tool span around it.
- `_finish(intake: RunIntake, run_id: str, span: Span) -> None` - Ends that run with its answer or its error.
- `_tool(intake: RunIntake, run_id: str, span: Span) -> None` - Records a tool span as a call and its result.
- `_chat(intake: RunIntake, run_id: str, span: Span) -> None` - Records a chat span as a model reply.
- `_call(span: Span) -> tuple[str, str]` - The call id and tool name of a tool span.
- `_parts(messages: Any) -> list[Mapping[str, Any]]` - The parts of all messages.
- `_messages(messages: Any) -> str` - The text of the messages.
- `_owner(span: Span, known: dict[str, Span]) -> Span | None` - The nearest agent span above.
- `_depth(span: Span, known: dict[str, Span]) -> int` - How deep a span lies; a loop is an error.
- `_span(item: Mapping[str, Any]) -> Span` - A span out of its JSON form.
- `_value(value: Any) -> Any` - An attribute value out of its typed form.

---

### `integrations/adaptation/plain.py` - values of another SDK as JSON and text

*59 lines · depends on: `foundations/hashing.py` · used by: every adapter · not re-exported at the package root*

**Role in the workflow.** Keeps objects of another SDK out of the ledgers.

**Contents**

- `plain(value: Any, *, depth: int=0) -> Any` - The value as JSON data; anything with no JSON form becomes its text.
- `as_text(value: Any) -> str` - The value itself when it is text, else its canonical JSON.
- `as_arguments(value: Any) -> dict[str, Any]` - Call arguments as a mapping. Text that is not a JSON object is kept under `input`.

---

### `integrations/adaptation/replies.py` - read a provider's reply

*126 lines · depends on: `integrations/adaptation/plain.py` · used by: `integrations/adaptation/gateway_check.py` · not re-exported at the package root*

**Role in the workflow.** Lets the gateway comparison read the three common reply shapes, streamed or not.

**Contents**

- **class `Said`** - The text of a reply and its calls.
  - fields: `text`, `calls`
- `said_by(reply: Any) -> Said | None` - The text and the calls of a reply, or None when its shape is not known.
- `_chat(messages: Iterable[Any]) -> Said | None` - Records a chat span as a model reply.
- `_responses(output: list[Any]) -> Said` - A reply of the Responses API.
- `_blocks(content: Iterable[Mapping[str, Any]]) -> Said` - A reply of the Messages API.
- `_responses_events(events: list[dict[str, Any]]) -> Said | None` - The completed reply in a stream of the Responses API.
- `_messages_events(events: list[dict[str, Any]]) -> Said | None` - A Messages API reply put together from its stream.
- `_chat_events(events: list[dict[str, Any]]) -> Said | None` - A Chat Completions reply put together from its stream.

---

### `integrations/adaptation/results.py` - a signed status for any agent's result

*163 lines · depends on: `starter/status_record.py`, `developer_tools/trace_impact.py`, `observability/item_status.py` · used by: callers · not re-exported at the package root*

**Role in the workflow.** The accepted, unknown and withdrawn states of our task runner, for agents it did not start.

**Contents**

- **class `ResultStatus`** - The status record, the board that reads it and the reach of a result, for any recorded run.
  - `ResultStatus.__init__(self, services: AgentRuntimeServices, *, name: str | None=None) -> None` - Opens a new status record.
  - `ResultStatus.record_id(self) -> str` *(property)* - The run id of the status record.
  - `ResultStatus.__enter__(self) -> ResultStatus` - Returns itself.
  - `ResultStatus.__exit__(self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None) -> None` - Closes the record.
  - `ResultStatus.close(self, problem: str | None=None) -> None` - Closes the record, with the problem if one ended it.
  - `ResultStatus.of(self, run_id: str) -> ItemStatus | None` - The current status of a result, or None.
  - `ResultStatus.why_not(self, run_id: str) -> str | None` - Why a result must not be used now, or None when nothing says so.
  - `ResultStatus.accept(self, run_id: str, *, by: str, reason: str | None=None, checks: Sequence[CheckSupport]=()) -> None` - Accept a result. Refused while it rests on one that is withdrawn or unverified.
  - `ResultStatus.leave_unknown(self, run_id: str, *, by: str, reason: str, checks: Sequence[CheckSupport]=()) -> None` - Records that a result was looked at and could not be decided.
  - `ResultStatus.withdraw(self, run_id: str, *, by: str, reason: str, checks: Sequence[CheckSupport]=()) -> list[str]` - Withdraw a result and mark the runs it reached; their ids are returned.
  - `ResultStatus.gate(self) -> Gate` - Refuse the calls of a run that is withdrawn or unverified, or was given such a result.
  - `ResultStatus.gate.stop(call: ProposedCall) -> str | None` - Looks up the run and what it was given.
  - `ResultStatus._rests_on(self, run_id: str) -> dict[str, str]` - The runs whose answers a run was given.
  - `ResultStatus._note(self, run_id: str, state: ItemState, action: StatusAction, by: str, reason: str | None, rests_on: dict[str, str], checks: Sequence[CheckSupport]) -> None` - Writes one status entry with the answer that was judged.

---

### `integrations/adaptation/rules.py` - ready-made rules for the gate

*63 lines · depends on: `tools/policy.py`, `integrations/adaptation/gate.py` · used by: callers · not re-exported at the package root*

**Role in the workflow.** Lets the caller use a list of tools or our capability policy on another SDK's tools.

**Contents**

- **class `ToolCapability`** - What a tool of another SDK does, in the terms of a `CapabilityPolicy`. `path_arguments` names the arguments that hold a path.
  - fields: `capability`, `side_effect`, `path_arguments`
- `only_tools(allowed: Mapping[str, Collection[str]]) -> Gate` - Allow each agent the tools listed under its name and those listed under `*`.
  - `only_tools.gate(call: ProposedCall) -> str | None` - Asks the gate about the call; `None` lets it run.
- `capability_gate(policy: CapabilityPolicy, tools: Mapping[str, ToolCapability], workspace: Path) -> Gate` - Ask the policy with the agent's name as role. A tool the mapping does not describe is refused, and so is a call the policy would need an approval for.
  - `capability_gate.gate(call: ProposedCall) -> str | None` - Asks the gate about the call; `None` lets it run.

---

### `integrations/adaptation/versions.py` - the installed version of an SDK

*12 lines · used by: every adapter · not re-exported at the package root*

**Role in the workflow.** Part of the coverage each adapter declares.

**Contents**

- `version_of(package: str) -> str | None` - The installed version of a package, or None.

---

### `integrations/contracts.py` - framework-neutral interop contracts

*98 lines · depends on: `foundations/contracts.py`, `integrations/_utils.py` · used by: `integrations/__init__.py`, `integrations/jev/advisory.py`, `integrations/jev/architecture.py`, `integrations/jev/decision.py`, `integrations/jev/exploration.py`, `integrations/jev/models.py`, `integrations/jev/receipts.py`, `integrations/langchain.py` (+2 more) · re-exported at the package root: 4 name(s)*

**Role in the workflow.** `InteropRunEnvelope` carries sanitised state into a framework node, and `InteropReceipt` records what an external operation did; the Jev classes consume `JevDecisionProvider`, a read-only evaluator protocol over Jev's own request and result.

**Contents**

- **class `InteropFailureMode`** *(enum; bases: StrEnum)* - What a host wants when an optional external call is unavailable: escalate, reject or fall back to the deterministic result.
  - members: `ESCALATE`, `REJECT`, `FALLBACK_DETERMINISTIC`
- **class `InteropOperationStatus`** *(enum; bases: StrEnum)* - succeeded, rejected, escalated, unavailable or failed.
  - members: `SUCCEEDED`, `REJECTED`, `ESCALATED`, `UNAVAILABLE`, `FAILED`
- **class `InteropRunEnvelope`** *(pydantic model; bases: StrictModel)* - Sanitised state crossing a boundary: run, task and graph node ids, external thread id, remaining turn budget, state reference, projection and its digest.
  - fields: `schema_version`, `run_id`, `task_id`, `graph_node_id`, `external_thread_id`, `remaining_turn_budget`, `state_reference`, `projection`, `projection_digest`, `ledger_event_hash`
  - `InteropRunEnvelope.projection_is_safe(projection: dict[str, Any]) -> dict[str, Any]` *(validator, classmethod)* - Validator: the projection passes the sanitiser, and an unsupported type is reported as a `ValidationError`.
  - `InteropRunEnvelope.projection_digest_matches_projection() -> InteropRunEnvelope` *(validator)* - Validator: fills the digest when absent and rejects a wrong caller-supplied digest.
- **class `InteropReceipt`** *(pydantic model; bases: StrictModel)* - Digest-only evidence record of an external operation: provider, operation, status, run id, projection and result digests, model, request and checkpoint ids, duration, retries and a detail code. · *Instantiated by:* `integrations/langgraph.py::LangGraphSdkNode._emit_receipt`
  - fields: `schema_version`, `provider`, `operation`, `status`, `run_id`, `projection_digest`, `result_digest`, `provider_model`, `provider_request_id`, `external_checkpoint_id`, `external_parent_checkpoint_id`, `duration_ms`, `retry_count`, `detail_code`

**Algorithms & invariants.** `SanitizedStateProjector` and `AsyncSanitizedStateProjector` are callable type aliases defined here.

*Module-level names:* `SanitizedStateProjector`, `AsyncSanitizedStateProjector`

---

### `integrations/jev/__init__.py` - public surface of the Jev package

*61 lines · depends on: `integrations/jev/advisory.py`, `integrations/jev/architecture.py`, `integrations/jev/decision.py`, `integrations/jev/exploration.py`, `integrations/jev/models.py`, `integrations/jev/receipts.py` · used by: `integrations/__init__.py` · not re-exported at the package root*

**Role in the workflow.** Re-exports the Jev models, evaluator, advisory gate, architecture router, exploration advisor and receipt sinks. Jev is a typed evaluator, never an executor or an authority.

---

### `integrations/jev/advisory.py` - verification gate that adds a non-authoritative Jev signal

*144 lines · depends on: `agent/verification.py`, `foundations/contracts.py`, `integrations/contracts.py`, `integrations/jev/models.py`, `observability/telemetry_models.py` · used by: `integrations/jev/__init__.py` · re-exported at the package root: 2 name(s)*

**Role in the workflow.** Registered as a verification gate: the deterministic gate runs first and a failure is final; only after it passes is Jev asked, and Jev's answer can lower confidence but never accept a locally failed output.

**Contents**

- **class `JevAdvisoryPolicy`** *(pydantic model; bases: StrictModel)* - Fixed policy: the noul question id, the minimum probability, the unavailable mode and a version.
  - fields: `question_id`, `minimum_noul`, `on_unavailable`, `policy_version`
- **class `JevAdvisoryVerificationGate`** *(class)* - Composes a deterministic gate with Jev.
  - `JevAdvisoryVerificationGate.__init__(deterministic_gate: VerificationGate, evaluator: JevDecisionProvider, request_factory: JevRequestFactory, policy: JevAdvisoryPolicy) -> None` - Stores the gate, evaluator, request factory and policy.
  - `JevAdvisoryVerificationGate.verify(context: VerificationContext) -> VerificationReturn` *(async)* - Runs the deterministic gate, returns its failure, otherwise builds a request, evaluates it and applies the policy.
  - `JevAdvisoryVerificationGate._apply_policy(result: JevDecisionResult, local: VerificationDecision) -> VerificationDecision` - Unavailable results follow the failure mode; the named question must be a noul answer; passes when the probability meets the minimum. A decision names `jev-advisory` as its verifier, the model-mediated class and evidence (question id, probability, minimum, policy version and the local verifier's id); text in the evidence is cut to 512 characters so a long provider message cannot break the decision. · *Called by:* `jev/advisory.py::JevAdvisoryVerificationGate.verify`
- `_unavailable_decision(mode: InteropFailureMode, reason: str | None) -> VerificationDecision` - Fallback accepts, escalate rejects with `Escalation required`, reject rejects, each naming the reason. · *Called by:* `jev/advisory.py::JevAdvisoryVerificationGate._apply_policy`
- `_fallback(passed: bool, reason: str, evidence: dict[str, str]) -> VerificationDecision` - The decision of an unavailable evaluation: `verifier_id` `jev-advisory`, the deterministic class and the failure mode in its evidence. · *Called by:* `jev/advisory.py::_unavailable_decision`, `memory/semantic_compaction.py::SemanticCompactor.__init__`, `memory/semantic_compaction.py::SemanticCompactor._produce`, `memory/semantic_compaction.py::SemanticCompactor.with_archive`

*Module-level names:* `JevRequestFactory`, `JEV_ADVISORY_VERIFIER_ID`, `_EVIDENCE_TEXT_CHARS`

---

### `integrations/jev/architecture.py` - monotonic single-to-multi routing advice

*164 lines · depends on: `foundations/contracts.py`, `integrations/contracts.py`, `integrations/jev/models.py` · used by: `agent/orchestrator/models.py`, `agent/orchestrator/orchestrator.py`, `integrations/jev/__init__.py` · re-exported at the package root: 3 name(s)*

**Role in the workflow.** `Orchestrator.prepare` calls `advise` after the deterministic route; Jev may lift single-agent to multi-agent when its choice confidence meets the minimum and can never lower a multi-agent route.

**Contents**

- **class `JevArchitectureRoutingPolicy`** *(pydantic model; bases: StrictModel)* - Model, minimum confidence (default 0.8), unavailable mode (fallback-deterministic or reject; escalate is refused) and version.
  - fields: `model`, `minimum_confidence`, `on_unavailable`, `policy_version`
  - `JevArchitectureRoutingPolicy.on_unavailable_has_a_routing_meaning(mode: InteropFailureMode) -> InteropFailureMode` *(validator, classmethod)* - Validator: refuses `escalate`, because the router returns advice and has no escalation channel, naming the two supported modes.
- **class `JevArchitectureAdvice`** *(pydantic model; bases: StrictModel)* - Receipt-backed advice: deterministic and chosen architecture, whether the deterministic fallback was used, a reason and the Jev result. · *Instantiated by:* `jev/architecture.py::JevArchitectureRouter._unavailable_advice`, `jev/architecture.py::JevArchitectureRouter.advise`
  - fields: `deterministic_architecture`, `architecture`, `used_deterministic_fallback`, `reason`, `result`
- **class `JevArchitectureRouter`** *(class)* - Maps a typed Jev answer to a route under the local policy.
  - `JevArchitectureRouter.__init__(evaluator: JevDecisionProvider, policy: JevArchitectureRoutingPolicy) -> None` - Stores the evaluator and policy.
  - `JevArchitectureRouter.advise(*, run_id: str, deterministic_architecture: Literal['single-agent', 'multi-agent'], state: dict[str, Any], deadline_seconds: float=20) -> JevArchi...` *(async)* - Returns a no-op advice (no Jev call) for a deterministic multi-agent route; otherwise asks a fixed single-versus-multi choice question and lifts only on a high-confidence multi-agent answer. · *Called by:* `orchestrator/orchestrator.py::Orchestrator.prepare`
  - `JevArchitectureRouter._unavailable_advice(result: JevDecisionResult, detail: str | None=None) -> JevArchitectureAdvice` - Raises `RuntimeError` in reject mode; in fallback mode keeps the single-agent route with the reason. · *Called by:* `jev/architecture.py::JevArchitectureRouter.advise`

---

### `integrations/jev/decision.py` - optional TypeSafe Jev evaluator

*297 lines · depends on: `foundations/hashing.py`, `integrations/_utils.py`, `integrations/contracts.py`, `integrations/jev/models.py`, `integrations/jev/receipts.py` · used by: `integrations/jev/__init__.py` · re-exported at the package root: 1 name(s)*

**Role in the workflow.** `evaluate` runs up to `max_attempts` bounded calls to `typesafe_sdk`, normalises the response into typed answers checked against the question spec, records a digest-only receipt and returns the result; any failure becomes an UNAVAILABLE result whose reason is only `provider-<exception type>`.

**Contents**

- **class `JevResponseError`** *(exception; bases: ValueError)* - `ValueError` subclass for problems the SDK itself detects in a provider response; its message is safe to record. · *Instantiated by:* `jev/decision.py::_to_mapping`, `jev/decision.py::_validate_answers_match_spec`
- **class `TypeSafeJevDecisionEvaluator`** *(class)* - Concrete provider using `typesafe-sdk` only when selected; construction performs no call and infers no credentials.
  - `TypeSafeJevDecisionEvaluator.__init__(*, receipt_sink: JevReceiptSink, policy_version: str='jev-advisory-v1', client_factory: Callable[[], Any] | None=None) -> None` - Stores the receipt sink, policy version and optional client factory.
  - `TypeSafeJevDecisionEvaluator.evaluate(request: JevDecisionRequest) -> JevDecisionResult` *(async)* - Times the evaluation, converts any exception into an UNAVAILABLE result with a bounded reason, records a receipt and returns the result.
  - `TypeSafeJevDecisionEvaluator._evaluate_with_bounded_attempts(request: JevDecisionRequest) -> JevDecisionResult` *(async)* - Retries immediately up to `max_attempts`, each attempt under the request deadline, and re-raises the last error. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator.evaluate`
  - `TypeSafeJevDecisionEvaluator._request_once(request: JevDecisionRequest) -> Any` *(async)* - Lazily imports `typesafe_sdk`, builds the client (async-context-managed if supported) and calls `system_one` with the state, questions and model. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._evaluate_with_bounded_attempts`
  - `TypeSafeJevDecisionEvaluator._record_receipt(request: JevDecisionRequest, result: JevDecisionResult, *, policy_outcome: str) -> None` *(async)* - Builds the receipt and passes it to the sink (awaiting it if needed). · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator.evaluate`
- `_make_typesafe_questions(sdk: Any, spec: JevQuestionSpec) -> dict[str, Any]` - Converts the question spec into the SDK's Noul, Choice and Score objects. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._request_once`
- `_normalize_jev_response(response: Any, request: JevDecisionRequest, *, duration_ms: float, retry_count: int) -> JevDecisionResult` - Reads answers from `answers` or the grouped `nouls`, `choices`, `scores` collections, validates them, checks them against the spec and computes the response digest and token counts. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._evaluate_with_bounded_attempts`
- `_to_mapping(value: Any) -> Mapping[str, Any]` - Accepts a mapping, a pydantic-style object or any object with attributes; anything else raises `JevResponseError` naming the response type. · *Called by:* `jev/decision.py::_grouped_answers`, `jev/decision.py::_normalize_jev_response`
- `_grouped_answers(payload: Mapping[str, Any]) -> dict[str, Any]` - Flattens the grouped answer collections, filling in each answer's type. · *Called by:* `jev/decision.py::_normalize_jev_response`
- `_validate_answers_match_spec(answers: Mapping[str, JevAnswer], spec: JevQuestionSpec) -> None` - Requires the same question ids, matching answer types and, for choices, a valid choice and probabilities for exactly the declared options; each failure raises `JevResponseError` naming the spec, question and options. · *Called by:* `jev/decision.py::_normalize_jev_response`
- `_safe_provider_error(error: Exception) -> str` - Returns `provider-<exception class>`; the text after a colon is added only for errors whose messages are safe by construction: the SDK's own `JevResponseError` and `OptionalDependencyError`, a timeout (names the deadline), and pydantic validation errors (field paths and error codes, never the offending values). Any other exception contributes only its class name. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator.evaluate`
- `_duration_ms(started: float) -> float` - Elapsed milliseconds. · *Called within this file by:* `jev/decision.py::TypeSafeJevDecisionEvaluator.evaluate`
- `_string_or_none(value: Any) -> str | None` - A non-empty string or None. · *Called by:* `jev/decision.py::_normalize_jev_response`
- `_nonnegative_int_or_none(value: Any) -> int | None` - A non-negative integer or None. · *Called by:* `jev/decision.py::_normalize_jev_response`

---

### `integrations/jev/exploration.py` - optional prioritisation of an already-approved candidate set

*149 lines · depends on: `foundations/contracts.py`, `foundations/identifiers.py`, `integrations/contracts.py`, `integrations/jev/models.py` · used by: `integrations/jev/__init__.py` · re-exported at the package root: 2 name(s)*

**Role in the workflow.** A host passes candidates it already authorised; Jev picks one; the result cannot create nodes or change state, and failure falls back to the best deterministic rank.

**Contents**

- **class `ExplorationCandidate`** *(pydantic model; bases: StrictModel)* - A redacted candidate: id, summary, deterministic rank and provenance reference.
  - fields: `candidate_id`, `summary`, `deterministic_rank`, `provenance_ref`
- **class `JevExplorationAdvice`** *(pydantic model; bases: StrictModel)* - The selected candidate id (or None), whether the deterministic fallback was used and the Jev result. · *Instantiated by:* `jev/exploration.py::JevExplorationAdvisor.prioritize`
  - fields: `selected_candidate_id`, `used_deterministic_fallback`, `result`
- **class `JevExplorationAdvisor`** *(class)* - Prioritises a bounded candidate set with a Jev choice question.
  - `JevExplorationAdvisor.__init__(evaluator: JevDecisionProvider, *, model: str, max_candidates: int=64, on_unavailable: InteropFailureMode=InteropFailureMode.FALLBACK_DETERMINISTI...` - Rejects a `max_candidates` outside 2 to 255 (the options a Jev choice question can carry) with a `ValueError` naming the value; stores the evaluator, model, candidate limit and unavailable mode.
  - `JevExplorationAdvisor.prioritize(run_id: str, candidates: Sequence[ExplorationCandidate], *, instructions: str, deadline_seconds: float=20) -> JevExplorationAdvice` *(async)* - Rejects fewer than two candidates, more than the bound (messages give the counts) and repeated candidate ids, orders candidates by rank then id, asks a choice question over their ids, and returns Jev's pick if it names a known candidate; otherwise rejects or falls back to the first candidate. · *No in-package callers (public API, entry point, or protocol hook).*

---

### `integrations/jev/models.py` - Jev question, answer, request, result and receipt contracts

*171 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `integrations/_utils.py`, `integrations/contracts.py` · used by: `integrations/jev/__init__.py`, `integrations/jev/advisory.py`, `integrations/jev/architecture.py`, `integrations/jev/decision.py`, `integrations/jev/exploration.py`, `integrations/jev/receipts.py` · re-exported at the package root: 5 name(s)*

**Role in the workflow.** A host fixes a `JevQuestionSpec` per purpose; the Jev classes hand a `JevDecisionRequest` to a `JevDecisionProvider` (the shipped one is `TypeSafeJevDecisionEvaluator`), which validates the response into typed answers; a `JevDecisionReceipt` records the outcome.

**Contents**

- **class `JevQuestionKind`** *(enum; bases: StrEnum)* - noul, choice or score.
  - members: `NOUL`, `CHOICE`, `SCORE`
- **class `JevNoulQuestion`** *(pydantic model; bases: StrictModel)* - A yes/no probability question with optional true and false criteria.
  - fields: `type`, `instructions`, `criteria`
- **class `JevChoiceQuestion`** *(pydantic model; bases: StrictModel)* - A choice among 2-255 labelled options (`MAX_CHOICE_CRITERIA`). · *Instantiated by:* `jev/architecture.py::JevArchitectureRouter.advise`, `jev/exploration.py::JevExplorationAdvisor.prioritize`
  - fields: `type`, `instructions`, `criteria`
- **class `JevScoreQuestion`** *(pydantic model; bases: StrictModel)* - A score with 2-10 criteria.
  - fields: `type`, `instructions`, `criteria`
- **class `JevQuestionSpec`** *(pydantic model; bases: StrictModel)* - Host-owned, versioned set of up to 64 questions for one purpose. · *Instantiated by:* `jev/architecture.py::JevArchitectureRouter.advise`, `jev/exploration.py::JevExplorationAdvisor.prioritize`
  - fields: `spec_id`, `version`, `questions`
  - `JevQuestionSpec.question_ids_are_nonempty(questions: dict[str, JevQuestion]) -> dict[str, JevQuestion]` *(validator, classmethod)* - Validator: question ids are non-blank.
  - `JevQuestionSpec.digest() -> str` *(property)* - Property: content digest of the spec (option labels are not sanitised). · *Called by:* `agent/retention_anchor.py::_short`, `foundations/identifiers.py::file_safe_name`, `jev/decision.py::_normalize_jev_response`, `jev/models.py::JevDecisionResult.unavailable` (+26 more)
- **class `JevDecisionRequest`** *(pydantic model; bases: StrictModel)* - One bounded, redacted evaluation request: purpose, run id, sanitised state, question spec, model, deadline and up to three attempts. · *Instantiated by:* `jev/architecture.py::JevArchitectureRouter.advise`, `jev/exploration.py::JevExplorationAdvisor.prioritize`
  - fields: `schema_version`, `purpose`, `run_id`, `state`, `question_spec`, `model`, `deadline_seconds`, `max_attempts`
  - `JevDecisionRequest.state_is_redacted_json(state: dict[str, Any]) -> dict[str, Any]` *(validator, classmethod)* - Validator: the state passes the sanitiser, and an unsupported type is reported as a `ValidationError`.
  - `JevDecisionRequest.state_digest() -> str` *(property)* - Property: digest of the state. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._record_receipt`, `jev/decision.py::_normalize_jev_response`, `jev/models.py::JevDecisionResult.unavailable`
- **class `JevNoulAnswer`** *(pydantic model; bases: StrictModel)* - A probability in [0, 1].
  - fields: `type`, `noul`
- **class `JevChoiceAnswer`** *(pydantic model; bases: StrictModel)* - A chosen option, option probabilities and a confidence.
  - fields: `type`, `choice`, `probabilities`, `confidence`
- **class `JevScoreAnswer`** *(pydantic model; bases: StrictModel)* - A score with legend, probabilities and a confidence.
  - fields: `type`, `score`, `legend`, `probabilities`, `confidence`
- **class `JevDecisionResult`** *(pydantic model; bases: StrictModel)* - Typed result without the submitted state or question text: status, answers, digests, token counts, duration, retries and unavailable reason. · *Instantiated by:* `jev/decision.py::_normalize_jev_response`
  - fields: `schema_version`, `status`, `model`, `provider_request_id`, `answers`, `state_digest`, `question_spec_digest`, `response_digest`, `input_tokens`, `output_tokens`, `duration_ms`, `retry_count`, `unavailable_reason`
  - `JevDecisionResult.unavailable(request: JevDecisionRequest, reason: str, *, duration_ms: float) -> JevDecisionResult` *(classmethod)* - Builds an UNAVAILABLE result carrying the request's digests and a reason. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator.evaluate`
- **class `JevDecisionProvider`** *(Protocol; bases: Protocol)* - Read-only Jev evaluator protocol; implementations never receive authority objects. `JevAdvisoryVerificationGate`, `JevArchitectureRouter` and `JevExplorationAdvisor` take one, and `TypeSafeJevDecisionEvaluator` is the shipped implementation.
  - `JevDecisionProvider.evaluate(request: JevDecisionRequest) -> JevDecisionResult` *(async)* - Evaluate one Jev request and return the typed result.
- **class `JevDecisionReceipt`** *(class; bases: InteropReceipt)* - Interop receipt extended with the question spec identity, policy version and outcome and token counts. · *Instantiated by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._record_receipt`
  - fields: `schema_version`, `question_spec_id`, `question_spec_version`, `question_spec_digest`, `policy_version`, `policy_outcome`, `input_tokens`, `output_tokens`

**Algorithms & invariants.** The Jev gate, router and advisor are typed against `JevDecisionProvider`, whose `evaluate` receives the Jev request and returns the Jev result.

*Module-level names:* `JevQuestion`, `JevAnswer`, `_JEV_ANSWER_ADAPTER`

---

### `integrations/jev/receipts.py` - receipt sinks for Jev evaluations

*57 lines · depends on: `integrations/contracts.py`, `integrations/jev/models.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py` · used by: `integrations/jev/__init__.py`, `integrations/jev/decision.py` · re-exported at the package root: 2 name(s)*

**Role in the workflow.** `TypeSafeJevDecisionEvaluator` calls the sink once per evaluation; the telemetry sink records `interop.jev.decision` without the submitted state or questions.

**Contents**

- **class `InMemoryJevReceiptStore`** *(dataclass)* - Test and development sink.
  - fields: `receipts`
  - `InMemoryJevReceiptStore.__call__(receipt: JevDecisionReceipt) -> None` - Appends a receipt.
- **class `TelemetryJevReceiptSink`** *(class)* - Emits receipt metadata only.
  - `TelemetryJevReceiptSink.__init__(telemetry: TelemetryStore, context_factory: Callable[[JevDecisionReceipt], TelemetryContext]) -> None` - Stores the telemetry store and a context factory.
  - `TelemetryJevReceiptSink.__call__(receipt: JevDecisionReceipt) -> None` - Emits an evaluator-actor, tool-authority event (INFO when succeeded, WARNING otherwise).

*Module-level names:* `JevReceiptSink`

---

### `integrations/langchain.py` - optional LangChain adapters

*266 lines · depends on: `agent/base_agent/__init__.py`, `agent/model.py`, `foundations/contracts.py`, `foundations/errors.py`, `integrations/_utils.py`, `integrations/contracts.py`, `tools/tools.py` · used by: `integrations/__init__.py` · re-exported at the package root: 4 name(s)*

**Role in the workflow.** A LangChain Runnable can serve as the SDK model, an SDK run can be exposed as a Runnable, and an SDK tool can be exposed as a LangChain tool that re-enters the host's governed `ToolExecutor`. LangChain is never the security monitor.

**Contents**

- **class `AsyncLangChainRunnable`** *(Protocol; bases: Protocol)* - Structural protocol for a Runnable or chat model.
  - `AsyncLangChainRunnable.ainvoke(input: Any, config: Mapping[str, Any] | None=None) -> Any` *(async)* - Invoke asynchronously with input and optional config.
- **class `LangChainAgentModelAdapter`** *(class)* - Uses an injected Runnable as an SDK model adapter, with a host prompt projector and typed turn parser; never infers a tool call from prose.
  - `LangChainAgentModelAdapter.__init__(runnable: AsyncLangChainRunnable, prompt_projector: LangChainPromptProjector, turn_parser: LangChainTurnParser, *, config_factory: Callable[[Model...` - Stores the runnable, projector, parser and optional config factory.
  - `LangChainAgentModelAdapter.next_turn(context: ModelContext) -> AgentTurn | ModelTurnResponse` *(async)* - Projects the prompt, checks it with the chat-pair sanitiser, sanitises the config, invokes the runnable, parses and validates the turn.
- **class `LangChainSdkRunnable`** *(class)* - Exposes a host-built SDK agent as an async Runnable; by default it returns the run's outcome only, and `include_trace=True` adds the prompt context, episode summaries, events and profile.
  - `LangChainSdkRunnable.__init__(agent_factory: LangChainAgentFactory, *, include_trace: bool=False) -> None` - Stores the agent factory and whether the result keeps its trace.
  - `LangChainSdkRunnable.ainvoke(input: ScopedAgentTask | Mapping[str, Any], config: Mapping[str, Any] | None=None) -> dict[str, Any]` *(async)* - Builds or validates the task, runs the agent and returns the result projection: the outcome fields (status, task id, iterations, output, reason, failure, escalation), or the whole `AgentResult` dump when the runnable was built with `include_trace=True`; ignores framework config. · *Called within this file by:* `integrations/langchain.py::LangChainSdkRunnable.as_runnable`
  - `LangChainSdkRunnable.as_runnable() -> Any` - Wraps `ainvoke` in a real `RunnableLambda` (needs `langchain_core`). · *No in-package callers (public API, entry point, or protocol hook).*
- **class `LangChainSdkToolFacade`** *(class)* - A schema-only LangChain tool whose calls go through the SDK executor after a local preflight.
  - `LangChainSdkToolFacade.__init__(tool: ToolDefinition, executor: ToolExecutor, invocation_factory: LangChainToolInvocationFactory, *, preflight: LangChainToolPreflight | None=None...` - Stores the tool, executor, invocation factory and optional preflight.
  - `LangChainSdkToolFacade.ainvoke(arguments: Mapping[str, Any]) -> dict[str, Any]` *(async)* - Builds the invocation, checks it matches the declared tool and payload, validates the arguments against the tool's input schema (a mismatch returns a failed result naming the tool and the schema path, and the executor is never called), runs the optional preflight (a returned value short-circuits) and otherwise executes through the executor, dropping the `failure` field. · *Called within this file by:* `integrations/langchain.py::LangChainSdkToolFacade.as_tool.call`
  - `LangChainSdkToolFacade.as_tool() -> Any` - Builds a `StructuredTool` with the SDK JSON schema unchanged. · *No in-package callers (public API, entry point, or protocol hook).*
    - `LangChainSdkToolFacade.as_tool.call(**kwargs: Any) -> dict[str, Any]` *(async)* - The tool coroutine; dispatches only through `ainvoke`. · *Called by:* `base_agent/agent.py::BaseAgent._apply_tool_outcome_to_project_state`, `base_agent/agent.py::BaseAgent._effective_call`, `base_agent/agent.py::BaseAgent._episode_summary_text`, `base_agent/agent.py::BaseAgent._execute_profiled_tool_call` (+19 more)
  - `LangChainSdkToolFacade._validate_invocation(invocation: ToolInvocationContext, payload: dict[str, Any]) -> None` - Requires the invocation's tool name and arguments to equal the declared tool and dispatched payload. · *Called by:* `integrations/langchain.py::LangChainSdkToolFacade.ainvoke`
- `parse_structured_sdk_turn(response: Any, _: ModelContext) -> AgentTurn` - Accepts a mapping or pydantic-style response and validates it as an `AgentTurn`; anything else raises `TypeError`. · *No in-package callers (public API, entry point, or protocol hook).*
- `_assert_safe_langchain_prompt(prompt: Any) -> None` - Allows at most one system and one user message with only role and content, each a non-empty string of at most 16,384 characters (errors name the message index and what was found); everything else must pass the generic sanitiser. · *Called by:* `integrations/langchain.py::LangChainAgentModelAdapter.next_turn`
- `_agent_result_projection(result: AgentResult, *, include_trace: bool=False) -> dict[str, Any]` - The outcome fields of an `AgentResult` (`_RESULT_OUTCOME_FIELDS`), or its full JSON dump with `include_trace`. · *Called by:* `integrations/langchain.py::LangChainSdkRunnable.ainvoke`
- `_result_mapping(result: Any) -> dict[str, Any]` - Converts a preflight result (model or mapping) to a dictionary. · *Called by:* `integrations/langchain.py::LangChainSdkToolFacade.ainvoke`

*Module-level names:* `_AGENT_TURN_ADAPTER`, `_RESULT_OUTCOME_FIELDS`, `LangChainPromptProjector`, `LangChainTurnParser`, `LangChainAgentFactory`, `LangChainToolPreflight`, `LangChainToolInvocationFactory`

---

### `integrations/langgraph.py` - optional LangGraph adapters

*317 lines · depends on: `agent/base_agent/__init__.py`, `agent/model.py`, `agent/runtime.py`, `agent/verification.py`, `foundations/contracts.py`, `foundations/hashing.py`, `integrations/_utils.py`, `integrations/contracts.py`, `integrations/receipts.py`, `observability/telemetry_models.py`, `observability/trace_context.py`, `state/graph_models.py`, `tools/tools.py` · used by: `integrations/__init__.py` · re-exported at the package root: 6 name(s)*

**Role in the workflow.** `LangGraphSdkNode` runs a bounded SDK agent as a LangGraph node and returns a compact digest-bearing transition; `LangGraphNodeExecutor` does the reverse, running a compiled LangGraph inside an SDK graph node through a projector and a typed reducer.

**Contents**

- **class `LangGraphSdkNodeBinding`** *(dataclass)* - Host-owned binding for one LangGraph node: definition, task adapter, model factory, optional tool factory, gates, hooks and version.
  - fields: `node_name`, `definition`, `task_adapter`, `model_factory`, `tool_executor_factory`, `verification_gates`, `pre_tool_hooks`, `post_tool_hooks`, `binding_version`
  - `LangGraphSdkNodeBinding.binding_digest() -> str` *(property)* - Property: digest of node name, identity, instruction version and binding version. · *Called by:* `integrations/langgraph.py::LangGraphSdkNode.__call__`
- **class `LangGraphSdkNode`** *(class)* - A callable node that invokes a host-owned SDK agent from a sanitised envelope.
  - `LangGraphSdkNode.__init__(services: AgentRuntimeServices, binding: LangGraphSdkNodeBinding, envelope_factory: Callable[[Mapping[str, Any]], InteropRunEnvelope], *, receipt_...` - Stores the services, binding, envelope factory and receipt sink.
  - `LangGraphSdkNode.__call__(state: Mapping[str, Any]) -> dict[str, Any]` *(async)* - Builds and validates the envelope, runs the agent, emits a receipt and returns `{agent_sdk_transition: ...}` with the status, remaining budget and digests; on any exception emits a FAILED receipt (`sdk-node-<type>`) and re-raises. Result digests use `canonical_hash`, which does not apply the key sanitiser, so the agent's output keys never cause a spurious failure. The agent runs under the trace derived from the envelope's run id and names the envelope's `graph_node_id` (else the node name) as its node.
  - `LangGraphSdkNode._validate_envelope(envelope: InteropRunEnvelope) -> None` - Requires a positive remaining turn budget and a sanitised projection (outside the receipt-emitting try block). · *Called by:* `integrations/langgraph.py::LangGraphSdkNode.__call__`
  - `LangGraphSdkNode._emit_receipt(envelope: InteropRunEnvelope, status: InteropOperationStatus, *, result_digest: str, duration_ms: float, detail_code: str | None=None) -> None` *(async)* - Builds an interop receipt (with checkpoint ids from the projection) and passes it to the sink. · *Called by:* `integrations/langgraph.py::LangGraphSdkNode.__call__`
- **class `LangGraphApprovalChallenge`** *(pydantic model; bases: StrictModel)* - Display-safe, resumable approval payload; not a decision.
  - fields: `challenge_id`, `action_digest`, `policy_version`, `expires_at_utc`, `display_summary`, `idempotency_key`
- `langgraph_interrupt_payload(challenge: LangGraphApprovalChallenge) -> dict[str, Any]` - The only payload safe to pass to a LangGraph interrupt. · *No in-package callers (public API, entry point, or protocol hook).*
- **class `AsyncLangGraphRunnable`** *(Protocol; bases: Protocol)* - Structural protocol for a compiled LangGraph.
  - `AsyncLangGraphRunnable.ainvoke(input: Mapping[str, Any], config: Mapping[str, Any] | None=None) -> Any` *(async)* - Invoke asynchronously.
- **class `LangGraphNodeExecutor`** *(class)* - Adapts a compiled LangGraph to the SDK `NodeExecutor` protocol.
  - `LangGraphNodeExecutor.__init__(runnable: AsyncLangGraphRunnable, input_projector: LangGraphInputProjector, output_reducer: LangGraphOutputReducer, *, config_factory: Callable[[G...` - Stores the runnable, input projector, output reducer and optional config factory.
  - `LangGraphNodeExecutor.execute(node: GraphNode, context: GraphNodeExecutionContext) -> GraphNodeResult` *(async)* - Projects and sanitises input and config, invokes the runnable and requires the reducer to return a `GraphNodeResult`. · *Called within this file by:* `integrations/langgraph.py::LangGraphNodeExecutor.as_node_executor`
  - `LangGraphNodeExecutor.as_node_executor() -> NodeExecutor` - Returns `execute` as a `NodeExecutor`. · *No in-package callers (public API, entry point, or protocol hook).*
- `build_langgraph_state_graph(state_schema: type[Any], node_name: str, sdk_node: LangGraphSdkNode) -> Any` - Lazily imports LangGraph and builds a START to node to END graph around one SDK node. · *No in-package callers (public API, entry point, or protocol hook).*
- `_interop_status(status: AgentRunStatus) -> InteropOperationStatus` - Maps agent statuses to interop statuses (blocked maps to escalated, cancelled to rejected). · *Called by:* `integrations/langgraph.py::LangGraphSdkNode.__call__`
- `_duration_ms(started: float) -> float` - Elapsed milliseconds. · *Called within this file by:* `integrations/langgraph.py::LangGraphSdkNode.__call__`
- `_optional_string(value: Any) -> str | None` - A non-empty string or None. · *Called by:* `integrations/langgraph.py::LangGraphSdkNode._emit_receipt`

*Module-level names:* `LangGraphTaskAdapter`, `LangGraphModelFactory`, `LangGraphToolExecutorFactory`, `LangGraphInputProjector`, `LangGraphOutputReducer`

---

### `integrations/observer.py` - record a LangChain or LangGraph run in the ledger and as OpenTelemetry spans

*451 lines · depends on: `foundations/hashing.py`, `integrations/_utils.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `observability/trace_context.py` · used by: `integrations/__init__.py`, `developer_tools/prov_export.py`, `developer_tools/trail.py` · re-exported from `integrations`*

**Role in the workflow.** The other adapters here let the SDK drive a framework and keep authority. This one is the other direction: the application is a LangChain or LangGraph program the SDK does not run, and the SDK only watches. A callback handler passed as `config={"callbacks": [handler]}` (LangGraph uses LangChain's callbacks) writes each model call, tool call and graph node to the hash-chained telemetry ledger as a started event and a completed or failed one, with its parent, duration, the model and token counts the provider reported, and the digest and size of what went in and out. With a tracer, or `FrameworkObserver.with_opentelemetry`, it opens an OpenTelemetry span for each with the GenAI attributes and takes the ledger event's trace and span ids from the active span, so the ledger and the exported trace name the same things. A run observed this way can be verified for chain integrity, exported as PROV-JSON (`export-prov`) and read as a trace by a judge (`judge-trail`); the existing OTLP export of the SDK's own runs is separate.

**Algorithms & invariants.** This is observation, not control: the framework decides what runs and the ledger shows what it said it did, with the authority label of what produced the content (model-mediated for a model call, tool for a tool, deterministic for a node). Prompts and outputs are not stored, only digests and character counts, unless `excerpt_chars` is set. A node of a LangGraph graph is recorded as a chain with its `langgraph_node` and step; other chains only when `record_chains` is set or they are the root. Token counts, the response model and the stop reason are what the provider reported and are left out, not estimated, when it did not. A start with no end is a run that died or is running, listed by `unfinished()`; a failure to record or to open a span is counted in `failures` and never raised into the application. The handler's `raise_error` is False for the same reason.

**Contents**

- `FRAMEWORK_STARTED_EVENT` is `framework.started`, `FRAMEWORK_COMPLETED_EVENT` is `framework.completed` and `FRAMEWORK_FAILED_EVENT` is `framework.failed`; `KINDS` is `llm`, `tool` and `chain`; `MAX_NAME_CHARS` is `200`.
- **class `SpanLike`** *(Protocol; bases: Protocol)* - What the observer needs of a span: `set_attribute`, `end` and `get_span_context`.
  - `SpanLike.set_attribute(self, key: str, value: Any) -> None` - Sets one attribute.
  - `SpanLike.end(self) -> None` - Ends the span.
  - `SpanLike.get_span_context(self) -> Any` - The span's context, with `is_valid`, `trace_id` and `span_id`.
- **class `TracerLike`** *(Protocol; bases: Protocol)* - What the observer needs of a tracer: `start_span`.
  - `TracerLike.start_span(self, name: str, context: Any=None, attributes: Mapping[str, Any] | None=None) -> SpanLike` - Opens a span, with a parent context when one is given.
- **class `_Open`** *(dataclass)* - A run that has started and not ended: its kind, name, parent, start, ids, span and the digest of its input. · *Instantiated by:* `integrations/observer.py::FrameworkObserver.started`
- **class `FrameworkObserver`** *(class)* - Turns the lifecycle of a framework's model, tool and chain runs into ledger events and spans. · *Instantiated by:* `integrations/observer.py::FrameworkObserver.with_opentelemetry`
  - `FrameworkObserver.__init__(self, telemetry: TelemetryStore, run_id: str, *, framework: str='langchain', tracer: TracerLike | None=None, context_for: Callable[[SpanLike], Any] | None=None, excerpt_chars: int=0, record_chains: bool=False, trace_id: str | None=None, background: bool=False, queue_size: int=DEFAULT_QUEUE_SIZE, max_batch: int=DEFAULT_BATCH) -> None` - A negative `excerpt_chars` raises `ValueError`; without a tracer no span is opened. With `background` events go to a `BackgroundAppender`: a callback returns without waiting for the disk, and an event handed over and not yet stored is lost if the process dies, so call `flush` or `close` (or use `with`).
  - `FrameworkObserver.with_opentelemetry(cls, telemetry: TelemetryStore, run_id: str, **fields: Any) -> FrameworkObserver` *(classmethod)* - An observer that opens spans on the global OpenTelemetry tracer provider; without `opentelemetry-api` it raises `OptionalDependencyError` naming the `otel` extra.
  - `FrameworkObserver.callback_handler(self) -> Any` - A LangChain callback handler that reports to this observer.
  - `FrameworkObserver.started(self, kind: str, key: str, *, name: str, parent: str | None=None, attributes: Mapping[str, Any] | None=None, node: str | None=None, step: int | None=None, inputs: Any=None) -> None` - Records that a run began; a kind outside `KINDS` raises `ValueError`.
  - `FrameworkObserver.finished(self, key: str, *, outputs: Any=None, attributes: Mapping[str, Any] | None=None) -> None` - Records that a run ended well, with what the provider or tool reported.
  - `FrameworkObserver.failed(self, key: str, error: BaseException | str) -> None` - Records that a run ended with an error and marks its span.
  - `FrameworkObserver.unfinished(self) -> list[str]` - The framework ids of runs that started and have not ended.
  - `FrameworkObserver.written(self) -> int` *(property)* - How many events are in the ledger; with `background` fewer than `recorded` until `flush`.
  - `FrameworkObserver.flush(self, timeout: float | None=None) -> bool` - Waits until every event recorded so far is in the ledger; True at once when not in the background.
  - `FrameworkObserver.close(self, timeout: float | None=None) -> None` - Writes what is queued and stops the writer.
  - `FrameworkObserver.__enter__(self) -> FrameworkObserver` - Returns itself.
  - `FrameworkObserver.__exit__(self, *details: object) -> None` - Closes it.
  - `FrameworkObserver._wanted_chain(self, parent: str | None, node: str | None) -> bool` - Whether a chain is recorded: a graph node, a root, or any when `record_chains` is set.
  - `FrameworkObserver._open_span(self, kind: str, name: str, attributes: Mapping[str, Any] | None, enclosing: _Open | None) -> SpanLike | None` - Opens a span under its parent's, or None without a tracer or when opening fails.
  - `FrameworkObserver._ids(self, key: str, span: SpanLike | None) -> tuple[str, str]` - The trace and span ids of the active span, or ones derived from the run and the key.
  - `FrameworkObserver._close_span(self, opened: _Open, details: Mapping[str, Any], error: str | None) -> None` - Sets the final attributes and ends the span.
  - `FrameworkObserver._excerpt_of(self, label: str, text: str) -> dict[str, str]` - The excerpt entry for a payload, empty when excerpts are off.
  - `FrameworkObserver._record(self, event_type: str, status: str, key: str, opened: _Open, payload: Mapping[str, Any], *, severity: TelemetrySeverity=TelemetrySeverity.INFO) -> None` - Writes one event to the ledger, counting a failure instead of raising.
- `_span_name(kind: str, name: str, attributes: Mapping[str, Any] | None) -> str` - `chat gpt-x`, `execute_tool add` or `invoke_agent node`. · *Called by:* `integrations/observer.py::FrameworkObserver._open_span`
- `_text(value: Any) -> str` - A value as text for hashing and sizing. · *Called by:* `integrations/observer.py::FrameworkObserver.started`
- `_describe(value: Any) -> Any` - A JSON-able form of a framework object. · *Called by:* `integrations/observer.py::_text`
- `_plain_attributes(values: Mapping[str, Any]) -> dict[str, Any]` - Attribute values reduced to what OpenTelemetry accepts, without the ones that are None. · *Called by:* `integrations/observer.py::FrameworkObserver.finished`
- `llm_attributes(serialized: Mapping[str, Any] | None, metadata: Mapping[str, Any] | None, invocation: Mapping[str, Any] | None) -> dict[str, Any]` - The GenAI request attributes of a model call, from what LangChain passes at its start. · *Called by:* `integrations/observer.py::_handler_class`
- `llm_result_attributes(response: Any) -> dict[str, Any]` - The GenAI response attributes of a finished call from an `LLMResult`: model, id, stop reason, token counts; one the provider left out is None. · *Called by:* `integrations/observer.py::_handler_class`
- `_provider_id(message: Any) -> str | None` - The id of a message, or None when LangChain made it up (`lc_`, `run-`) because the provider gave none. · *Called by:* `integrations/observer.py::llm_result_attributes`
- `_first_generation(response: Any) -> tuple[Any, dict[str, Any]]` - The first generation's message and its generation info. · *Called by:* `integrations/observer.py::llm_result_attributes`
- `_identifier(serialized: Mapping[str, Any] | None) -> str | None` - The last part of a serialized object's id. · *Called by:* `integrations/observer.py::llm_attributes`
- `_handler_class() -> type` - The callback handler class, built once the first time it is needed so importing this module never imports LangChain. · *Called by:* `integrations/observer.py::FrameworkObserver.callback_handler`
  - **class `_handler_class.NailongCallbackHandler`** *(class; bases: BaseCallbackHandler)* - A LangChain callback handler that reports to a `FrameworkObserver`.
  - `_handler_class.NailongCallbackHandler.__init__(self, observer: FrameworkObserver) -> None` - Binds the observer.
  - `_handler_class.NailongCallbackHandler.on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: Any, parent_run_id: Any=None, tags: Any=None, metadata: Any=None, **kwargs: Any) -> None` - Records a chat model call starting.
  - `_handler_class.NailongCallbackHandler.on_llm_start(self, serialized: Any, prompts: Any, *, run_id: Any, parent_run_id: Any=None, tags: Any=None, metadata: Any=None, **kwargs: Any) -> None` - Records a completion model call starting.
  - `_handler_class.NailongCallbackHandler._llm_start(self, serialized: Any, inputs: Any, run_id: Any, parent_run_id: Any, metadata: Any, extra: Mapping[str, Any]) -> None` - Starts a model run with its GenAI request attributes.
  - `_handler_class.NailongCallbackHandler.on_llm_end(self, response: Any, *, run_id: Any, **kwargs: Any) -> None` - Records a model call ending with what the provider reported.
  - `_handler_class.NailongCallbackHandler.on_llm_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None` - Records a model call failing.
  - `_handler_class.NailongCallbackHandler.on_tool_start(self, serialized: Any, input_str: str, *, run_id: Any, parent_run_id: Any=None, tags: Any=None, metadata: Any=None, inputs: Any=None, **kwargs: Any) -> None` - Records a tool call starting with the GenAI tool attributes.
  - `_handler_class.NailongCallbackHandler.on_tool_end(self, output: Any, *, run_id: Any, **kwargs: Any) -> None` - Records a tool call ending.
  - `_handler_class.NailongCallbackHandler.on_tool_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None` - Records a tool call failing.
  - `_handler_class.NailongCallbackHandler.on_chain_start(self, serialized: Any, inputs: Any, *, run_id: Any, parent_run_id: Any=None, tags: Any=None, metadata: Any=None, **kwargs: Any) -> None` - Records a chain or graph node starting, when it is one that is recorded.
  - `_handler_class.NailongCallbackHandler.on_chain_end(self, outputs: Any, *, run_id: Any, **kwargs: Any) -> None` - Records a chain ending.
  - `_handler_class.NailongCallbackHandler.on_chain_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None` - Records a chain failing.
- `_node(metadata: Any) -> str | None` - The LangGraph node name in a run's metadata. · *Called by:* `integrations/observer.py::_handler_class`
- `_step(metadata: Any) -> int | None` - The LangGraph step in a run's metadata. · *Called by:* `integrations/observer.py::_handler_class`
- `_generations(response: Any) -> Any` - The texts of a result's generations, for hashing and sizing. · *Called by:* `integrations/observer.py::_handler_class`

### `integrations/receipts.py` - receipt sinks for external operations

*65 lines · depends on: `integrations/contracts.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py` · used by: `integrations/__init__.py`, `integrations/langgraph.py` · re-exported at the package root: 3 name(s)*

**Role in the workflow.** Adapters call a sink with each `InteropReceipt`; the telemetry sink persists it as an `interop.external_operation` event.

**Contents**

- **class `InMemoryInteropReceiptStore`** *(dataclass)* - Test and development sink that keeps receipts in a list.
  - fields: `receipts`
  - `InMemoryInteropReceiptStore.__call__(receipt: InteropReceipt) -> None` - Appends a receipt.
- **class `TelemetryInteropReceiptSink`** *(class)* - Persists digest-only receipts in the telemetry ledger.
  - `TelemetryInteropReceiptSink.__init__(telemetry: TelemetryStore, context_factory: Callable[[InteropReceipt], TelemetryContext]) -> None` - Stores the telemetry store and a context factory.
  - `TelemetryInteropReceiptSink.__call__(receipt: InteropReceipt) -> None` - Emits the receipt with INFO severity when it succeeded and WARNING otherwise.

*Module-level names:* `InteropReceiptSink`
