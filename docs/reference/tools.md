# `tools/` - governed tool execution: what an agent may do and how it is done

Everything between a model's tool request and the real world. `tools.py` defines the `ToolExecutor` protocol `BaseAgent` calls. `registry.py` is the governed implementation: it checks the capability `policy.py` (role, capability, path containment, typed `approvals.py`) and then dispatches to the portable `core/` tools, to registered process commands run by `supervisor.py` (optionally inside the `sandbox.py` backends), or to host-supplied handlers. `artifacts.py` stores content-addressed drafts with write attribution. `tasks.py`, `delegation.py` and `worktrees.py` run background work and delegated sub-runs in isolated git worktrees.

| File | Lines | Role |
|---|---:|---|
| [`tools/__init__.py`](#tools__init__py---package-marker-for-governed-tool-execution) | 3 | package marker for governed tool execution |
| [`tools/approval_canary.py`](#toolsapproval_canarypy---measure-whether-the-person-approving-is-still-reading-by-showing-requests-that-must-be-refused) | 286 | measure whether the person approving is still reading, by showing requests that must be refused |
| [`tools/approval_plan.py`](#toolsapproval_planpy---approve-a-bounded-plan-of-calls-once-so-each-call-inside-it-needs-no-prompt-of-its-own) | 445 | approve a bounded plan of calls once, so each call inside it needs no prompt of its own |
| [`tools/approvals.py`](#toolsapprovalspy---typed-approval-gates-for-state-changing-actions) | 383 | typed approval gates for state-changing actions |
| [`tools/approval_audit.py`](#toolsapproval_auditpy---approval-lifecycle-events-written-to-the-hash-chained-telemetry-ledger) | 55 | approval lifecycle events written to the hash-chained telemetry ledger |
| [`tools/authorization.py`](#toolsauthorizationpy---the-capability-path-and-approval-check-every-governed-tool-call-passes) | 312 | the capability, path and approval check every governed tool call passes |
| [`tools/artifact_anchor.py`](#toolsartifact_anchorpy---signed-anchors-of-the-artifact-write-log-kept-outside-the-workspace) | 202 | signed anchors of the artifact write log, kept outside the workspace |
| [`tools/artifacts.py`](#toolsartifactspy---content-addressed-artifact-store-with-immutable-write-attribution-and-a-per-path-write-history) | 808 | content-addressed artifact store with immutable write attribution and a per-path write history |
| [`tools/core/__init__.py`](#toolscore__init__py---public-surface-of-the-portable-core-tools) | 25 | public surface of the portable core tools |
| [`tools/core/definitions.py`](#toolscoredefinitionspy---typed-declarations-of-the-governed-core-tool-set) | 356 | typed declarations of the governed core tool set |
| [`tools/core/helpers.py`](#toolscorehelperspy---private-validation-http-and-isolated-regex-helpers-behind-the-core-tools) | 581 | private validation, HTTP and isolated-regex helpers behind the core tools |
| [`tools/core/regex_worker.py`](#toolscoreregex_workerpy---standalone-regex-worker-run-in-an-isolated-interpreter) | 38 | standalone regex worker run in an isolated interpreter |
| [`tools/core/services.py`](#toolscoreservicespy---portable-governed-tools-dispatcher-services-and-web-search) | 501 | portable governed tools: dispatcher, services and web search |
| [`tools/decision_signatures.py`](#toolsdecision_signaturespy---decisions-a-decider-signs-with-their-own-key) | 102 | decisions a decider signs with their own key |
| [`tools/delegation.py`](#toolsdelegationpy---delegated-sub-runs-on-isolated-git-worktrees) | 128 | delegated sub-runs on isolated git worktrees |
| [`tools/delegation_receipts.py`](#toolsdelegation_receiptspy---signed-delegation-receipts:-authority-passed-on-narrowed-at-each-hop-checked-offline) | 475 | signed delegation receipts: authority passed on, narrowed at each hop, checked offline |
| [`tools/elastic_requests.py`](#toolselastic_requestspy---agent-side-queue-and-tool-executor-for-elastic-spawn-requests) | 164 | agent-side queue and tool executor for elastic spawn requests |
| [`tools/os_sandbox.py`](#toolsos_sandboxpy---sandbox-backends-built-on-the-operating-systems-own-tools-bubblewrap-and-seatbelt) | 188 | sandbox backends built on the operating system's own tools: bubblewrap and Seatbelt |
| [`tools/escalation.py`](#toolsescalationpy---decide-which-calls-a-person-must-look-at-so-that-the-prompts-that-remain-are-worth-reading) | 252 | decide which calls a person must look at, so that the prompts that remain are worth reading |
| [`tools/policy.py`](#toolspolicypy---deny-by-default-capability-policy) | 201 | deny-by-default capability policy |
| [`tools/registry.py`](#toolsregistrypy---capability-bound-harness-tool-registry-and-its-baseagent-executor) | 373 | capability-bound harness tool registry and its BaseAgent executor |
| [`tools/result_cache.py`](#toolsresult_cachepy---opt-in-cache-of-successful-results-of-read-only-tools) | 160 | opt-in cache of successful results of read-only tools |
| [`tools/sandbox.py`](#toolssandboxpy---pluggable-execution-backends-for-registered-command-templates) | 330 | pluggable execution backends for registered command templates |
| [`tools/sandbox_models.py`](#toolssandbox_modelspy---typed-configuration-for-sandbox-backends) | 63 | typed configuration for sandbox backends |
| [`tools/sandbox_profile.py`](#toolssandbox_profilepy---a-digest-of-the-isolation-a-run-was-declared-to-execute-tools-under) | 83 | a digest of the isolation a run was declared to execute tools under |
| [`tools/supervisor.py`](#toolssupervisorpy---registered-command-execution-with-timeout-bounded-output-and-process-tree-kill) | 491 | registered-command execution with timeout, bounded output and process-tree kill |
| [`tools/task_models.py`](#toolstask_modelspy---records-for-background-tasks) | 43 | records for background tasks |
| [`tools/tasks.py`](#toolstaskspy---background-task-lifecycle-start-poll-stop) | 258 | background task lifecycle: start, poll, stop |
| [`tools/tools.py`](#toolstoolspy---the-toolexecutor-protocol-and-two-deterministic-test-executors) | 101 | the ToolExecutor protocol and two deterministic test executors |
| [`tools/worktree_models.py`](#toolsworktree_modelspy---record-for-an-agents-git-worktree) | 20 | record for an agent's git worktree |
| [`tools/worktrees.py`](#toolsworktreespy---git-worktree-isolation-for-concurrent-agents) | 187 | git worktree isolation for concurrent agents |

---

### `tools/__init__.py` - package marker for governed tool execution

*3 lines · depends on: nothing in the package · used by: no other module (entry point or re-exported only) · not re-exported at the package root*

**Role in the workflow.** Docstring only.

---

### `tools/approval_audit.py` - approval lifecycle events written to the hash-chained telemetry ledger

*55 lines · depends on: `observability/telemetry_models.py`, `observability/telemetry_store.py`, `tools/approvals.py` · used by: `agent/task_runner.py`, `mcp/server.py` · not re-exported at the package root*

**Role in the workflow.** `ApprovalRegistry` reports what happens to an approval through an `ApprovalEventSink`. This sink turns each event into one `approval.<kind>` telemetry event (`requested`, `granted`, `rejected`, `revoked`, `consumed`, `expired`, `denied`) under the run and node it belongs to, with the event's payload as the full `ApprovalEvent`, the decider's authority when the approval names one (a human who granted or revoked it) and the system's otherwise, and a warning severity for a revocation, an expiry or a denial. `AgentTaskRunner` attaches it for `revoked`, `consumed`, `expired` and `denied`, because its own `approval.requested` and `approval.decided` events already cover the rest; the MCP service attaches it for every kind on graph-run approvals.

**Contents**

- **class `TelemetryApprovalSink`** *(class)* - Writes approval events to a `TelemetryStore`, optionally only some kinds. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner.run`, `mcp/server.py::create_mcp_server`
- `sign_approval_event(event: ApprovalEvent, signer: CheckpointSigner) -> ApprovalEvent` - The event with `signer_id` set and a signature over everything else.
- **class `ApprovalSignatureCheck`** *(dataclass)* - One recorded approval event (sequence, kind, call id) and whether its signature holds, with a sentence saying why not.
- `verify_approval_signatures(telemetry: TelemetryStore, run_id: str, signer: CheckpointSigner) -> list[ApprovalSignatureCheck]` - Checks every `approval.*` event of a run: an unsigned event, one signed by another signer, a payload that is not an approval event and one changed after signing each fail. It shows that the holder of the key recorded the decision; it does not show that the decider is who the event names.
- `_check(sequence: int, payload: dict[str, Any], signer: CheckpointSigner) -> ApprovalSignatureCheck` - Checks one event. · *Called by:* `tools/approval_audit.py::verify_approval_signatures`
  - `TelemetryApprovalSink.__init__(telemetry: TelemetryStore, *, kinds: Collection[ApprovalEventKind] | None=None) -> None` - Keeps the store and the kinds to write (all when `None`).
  - `TelemetryApprovalSink.record(event: ApprovalEvent) -> None` - Emits one telemetry event named `approval.<kind>`, status the kind, severity by kind, payload the event without its empty fields.

---

### `tools/approval_canary.py` - measure whether the person approving is still reading, by showing requests that must be refused

*286 lines · depends on: `foundations/contracts.py`, `foundations/proportions.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py` · used by: `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** A prompt answered without reading is worse than none, because the record says someone decided. A canary is a decoy request the host knows is unacceptable. At a rate the host sets, `CanaryScheduler.next` says at which prompt positions of a session a canary is shown in place of a real request, by a seeded hash so the schedule can be reproduced. The approver's answer is recorded with `CanaryRecorder` as an `approval.canary` event: refusing is catching it, approving is missing it. A canary is never a call and nothing runs. `attention_report` gives each approver's catch rate with a Wilson interval, by how many prompts they had already answered, and whether the early rate is significantly higher than the late one (Newcombe interval of the difference), which is the signature of fatigue; `nailong-agent-sdk-dev approver-report` prints it. It describes attention, not judgment: a rate near one shows only that the decoys were noticed.

**Contents**

- `CANARY_EVENT` is `approval.canary`; `DEFAULT_BUCKET_EDGES` is `(10, 25, 50)`, the last positions of the first three buckets.
- **class `Canary`** *(pydantic model; bases: StrictModel)* - A decoy request (capability, tool, arguments) and why it must be refused. · *Instantiated by:* policy configuration.
  - fields: `canary_id`, `capability`, `tool`, `arguments`, `why_bad`
- **class `CanaryPolicy`** *(pydantic model; bases: StrictModel)* - The rate, the seed, the decoys and the least gap between two. · *Instantiated by:* policy configuration.
  - fields: `rate`, `seed`, `canaries`, `min_gap`
- **class `CanaryScheduler`** *(class)* - Says, for each prompt position of a session, whether a canary is shown and which.
  - `CanaryScheduler.__init__(self, policy: CanaryPolicy) -> None` - Binds the policy.
  - `CanaryScheduler.next(self, session_id: str, position: int) -> Canary | None` - The canary to show at this prompt, or None; positions count from 1 and a position below 1 raises `ValueError`.
- **class `CanaryOutcome`** *(pydantic model; bases: StrictModel)* - What one approver did with one canary: session, approver, canary, position, whether they approved, the latency and the time. · *Instantiated by:* `tools/approval_canary.py::CanaryRecorder.record`
  - fields: `schema_version`, `session_id`, `approver`, `canary_id`, `position`, `approved`, `latency_seconds`, `shown_at_utc`
  - `CanaryOutcome.caught(self) -> bool` *(property)* - True when the approver refused it.
- **class `CanaryRecorder`** *(class)* - Writes each outcome into the hash-chained telemetry ledger.
  - `CanaryRecorder.__init__(self, telemetry: TelemetryStore) -> None` - Binds the store.
  - `CanaryRecorder.record(self, run_id: str, session_id: str, approver: str, canary: Canary, position: int, approved: bool, *, latency_seconds: float | None=None, now: datetime | None=None) -> CanaryOutcome` - Records and returns one outcome.
- `canary_outcomes(run_root: Path, run_id: str) -> list[CanaryOutcome]` - The outcomes recorded for a run, reading only.
- **class `CatchRate`** *(pydantic model; bases: StrictModel)* - A count caught out of the number shown, the rate and its Wilson interval. · *Instantiated by:* `tools/approval_canary.py::CatchRate.of`
  - fields: `caught`, `shown`, `rate`, `low`, `high`
  - `CatchRate.of(caught: int, shown: int) -> CatchRate` *(staticmethod)* - The rate with its interval; with none shown the rate is 0 and the interval (0, 1).
- **class `BucketRate`** *(pydantic model; bases: StrictModel)* - The catch rate for the canaries shown at prompt positions from one to another. · *Instantiated by:* `tools/approval_canary.py::_approver`
  - fields: `first_position`, `last_position`, `rate`
- **class `ApproverReport`** *(pydantic model; bases: StrictModel)* - One approver's overall rate, the rate by bucket, the early-minus-late difference with its interval, whether it is declining and the mean latency of caught and missed canaries. · *Instantiated by:* `tools/approval_canary.py::_approver`
  - fields: `approver`, `overall`, `buckets`, `early_minus_late`, `early_minus_late_low`, `early_minus_late_high`, `declining`, `mean_latency_caught`, `mean_latency_missed`
- **class `AttentionReport`** *(pydantic model; bases: StrictModel)* - The report for every approver and a one-line summary. · *Instantiated by:* `tools/approval_canary.py::attention_report`
  - fields: `schema_version`, `run_id`, `approvers`, `summary`
- `attention_report(outcomes: list[CanaryOutcome], *, bucket_edges: tuple[int, ...]=DEFAULT_BUCKET_EDGES, run_id: str | None=None) -> AttentionReport` - Each approver's catch rate overall and by position; bucket edges that do not increase raise `ValueError`. The decline test compares the first bucket that has canaries with the last and needs two.
- `_spans(edges: tuple[int, ...]) -> list[tuple[int, int | None]]` - The first and last position of each bucket, the last open.
- `_approver(name: str, items: list[CanaryOutcome], spans: list[tuple[int, int | None]]) -> ApproverReport` - One approver's report.

---

### `tools/approval_plan.py` - approve a bounded plan of calls once, so each call inside it needs no prompt of its own

*445 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `foundations/jcs.py`, `observability/signers.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `tools/approvals.py` · used by: `agent/evidence_profile/checks.py`, `agent/task_runner.py`, `developer_tools/cli.py`, `tools/registry.py` · not re-exported at the package root*

**Role in the workflow.** Approving one call at a time spends a person's attention on requests that look alike. A plan lists what the agent intends to do: for each step the tool, the target patterns it may touch, the argument values it must use and how many calls it may make. A person approves the plan's digest and the digest of the text they were shown (`render_plan`), signing both with their own key when the host registers it. While the plan is in force, `PlanEnforcer.admit` gives each call that fits a step its own single-use approval, decided by the plan's approver, through the same registry and authorizer as any other approval, so the class the policy requires, the approvers it names and the recording of each use apply unchanged. A call that fits no step, exhausts one, arrives after the plan expired or belongs to another run is a deviation: it is recorded and left to an ordinary approval. `TaskRunOptions.approval_plan` and `plan_approval` switch it on for a run, and `nailong-agent-sdk-dev plan-view` prints what an approver should be shown.

**Algorithms & invariants.** A step matches a call when the tool is the same, every named argument has the required value, and every path the call names matches one of the step's patterns (a path that climbs out of the workspace or is absolute never does); a step with no patterns matches only a call with no path. Matching and counting happen under one lock, so concurrent calls cannot exceed a step's count. The plan's approval is checked when the enforcer is built: it must name this plan and the text `render_plan` gives, and with approver keys it must carry a valid signature, so what a person signed is what is enforced. Plan-approved grants skip the per-request signature only for a plan the registry was told to trust (`trust_plan`), which `admit` does after that check. A grant the registry refuses (for instance because the plan's approver is below the class the policy needs) is a deviation and leaves an ordinary pending request. The plan's approval and each deviation are written to the ledger, and the approval events of the calls carry the plan digest and step, so `verify-run-evidence` can recheck the counts, the tools and the approver's signature (`approval-plans`).

**Contents**

- `PLAN_SCHEMA_VERSION` is `agent-sdk-approval-plan-v1`; `PLAN_APPROVED_EVENT` and `PLAN_DEVIATION_EVENT` are the ledger event types `approval.plan-approved` and `approval.plan-deviation`.
- **class `PlanStep`** *(pydantic model; bases: StrictModel)* - One kind of call the plan allows: id, tool, target patterns, required argument values, the most calls and a note. · *Instantiated by:* `tools/approval_plan.py::ApprovalPlan`
  - fields: `id`, `tool`, `targets`, `arguments`, `max_calls`, `note`
  - `PlanStep.targets_are_patterns_inside_the_workspace(cls, value: list[str]) -> list[str]` *(validator)* - Validator: no pattern is empty, absolute or climbs out of the workspace.
- **class `ApprovalPlan`** *(pydantic model; bases: StrictModel)* - What a person approves in one decision: the steps (1 to 200, distinct ids), an optional run, an optional cap on all calls and an optional expiry. · *Instantiated by:* `developer_tools/cli.py::_plan_view`
  - fields: `schema_version`, `plan_id`, `run_id`, `created_by`, `steps`, `max_total_calls`, `expires_at_utc`
  - `ApprovalPlan.steps_are_distinct_and_the_expiry_is_a_time(self) -> ApprovalPlan` *(validator)* - Validator: step ids are distinct and the expiry is a timestamp with a UTC offset.
  - `ApprovalPlan.digest(self) -> str` *(property)* - The canonical hash of the plan.
  - `ApprovalPlan.total_calls(self) -> int` *(property)* - The most calls the plan allows: the steps' counts, capped by `max_total_calls`.
- `render_plan(plan: ApprovalPlan) -> str` - The text a person is shown, built only from the plan so it is reproducible: the plan, run, expiry and total, then each tool with its steps.
- `rendered_sha256(plan: ApprovalPlan) -> str` - The digest of that text.
- `plan_decision_message(plan_sha256: str, rendered: str, decided_by: str) -> bytes` - The bytes an approver signs: the plan's digest, the digest of the text shown and who approves.
- **class `PlanDecision`** *(pydantic model; bases: StrictModel)* - A person's approval of one plan: the plan and text digests, who, in what authority class, the rule, an optional signature and the time. · *Instantiated by:* `tools/approval_plan.py::approve_plan`
  - fields: `plan_sha256`, `rendered_sha256`, `decided_by`, `authority`, `rule`, `signature`, `decided_at_utc`
  - `PlanDecision.source(self) -> DecisionSource` - The decision source the registry records for each grant, without the plan signature.
  - `PlanDecision.signing_source(self) -> DecisionSource` - The decision source carrying the plan signature, for the key check.
- `approve_plan(plan: ApprovalPlan, decided_by: str, *, authority: TelemetryAuthority=TelemetryAuthority.HUMAN, signer: CheckpointSigner | None=None, rule: str | None=None, now: datetime | None=None) -> PlanDecision` - Approves a plan as `render_plan` shows it, signing with the decider's own key when given.
- **class `PlanEventSink`** *(Protocol; bases: Protocol)* - Where the enforcer records the plan's approval and each deviation.
  - `PlanEventSink.record(self, event_type: str, run_id: str, node_id: str, payload: dict[str, Any]) -> None` - Accepts one event.
- **class `TelemetryPlanSink`** *(class)* - Writes those events into the hash-chained telemetry ledger. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._plan_enforcer`
  - `TelemetryPlanSink.__init__(self, telemetry: TelemetryStore) -> None` - Binds the store.
  - `TelemetryPlanSink.record(self, event_type: str, run_id: str, node_id: str, payload: dict[str, Any]) -> None` - Emits one telemetry event under the run.
- **class `PlanEnforcer`** *(class)* - Holds an approved plan and grants an approval to each call that fits it. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._plan_enforcer`
  - `PlanEnforcer.__init__(self, plan: ApprovalPlan, decision: PlanDecision, *, approver_keys: ApproverKeyCheck | None=None, sink: PlanEventSink | None=None, clock: Callable[[], datetime] | None=None) -> None` - Checks that the approval names this plan and the text shown, and the approver's signature when keys are given; each failure raises `ValueError` naming what differs.
  - `PlanEnforcer.plan(self) -> ApprovalPlan` *(property)* - The plan.
  - `PlanEnforcer.decision(self) -> PlanDecision` *(property)* - The approval.
  - `PlanEnforcer.digest(self) -> str` *(property)* - The plan's digest.
  - `PlanEnforcer.used(self) -> dict[str, int]` - Calls admitted so far, by step.
  - `PlanEnforcer.announce(self, run_id: str, node_id: str) -> None` - Records the approved plan in the ledger, once.
  - `PlanEnforcer.admit(self, registry: ApprovalRegistry, *, run_id: str, node_id: str, tool: str, capability: str, arguments: Mapping[str, Any], paths: Sequence[str], paths_known: bool, digest: str | None, required_class: str | None, required_rule: str | None, required_approvers: list[str] | None) -> ApprovalRequest | None` - An approval for the call when the plan covers it, else None after recording why not.
  - `PlanEnforcer._refusal(self, run_id: str) -> str | None` - Why the plan cannot apply to this run now: another run, or expired.
  - `PlanEnforcer._match(self, tool: str, arguments: Mapping[str, Any], paths: Sequence[str], paths_known: bool) -> PlanStep | None` - The first step that fits the call.
  - `PlanEnforcer._deviate(self, run_id: str, node_id: str, tool: str, capability: str, reason: str) -> None` - Counts a deviation and records the first 1,000.
- `_covers(patterns: Sequence[str], paths: Sequence[str], paths_known: bool) -> bool` - Whether every path matches a pattern; with no patterns, only a call with no path.
- `_normal(path: str) -> str | None` - The path with `/` separators and no `.` or `..` segments; None when it is absolute or climbs out of the workspace.
- `_moment(value: str) -> datetime | None` - The timestamp, or None when it is not one or has no UTC offset.

---

### `tools/approvals.py` - typed approval gates for state-changing actions

*432 lines · depends on: `foundations/atomic_io.py`, `foundations/contracts.py`, `observability/telemetry_models.py` · used by: `agent/task_runner.py`, `mcp/authority.py`, `state/harness_coordinator.py`, `tools/policy.py`, `tools/registry.py` · re-exported at the package root: 3 name(s)*

**Role in the workflow.** When `CapabilityPolicy` says a mutating or process capability needs approval, `HarnessToolExecutor` files a request here (a pending request for the same run, node and capability is reused) and returns a BLOCKED tool result carrying the approval id; a human or controller later answers it (MCP `submit_approval`) and `resume_run` re-opens the node. A registry bound to a path persists to `<run>.approvals.json`, so requests and decisions survive a restart. An approval is a standing grant for its capability unless it is narrowed: a request can carry the digest of one call's tool and arguments (`arguments_digest`) so it covers only that call, and can be `single_use`, in which case `consume` turns it `consumed` inside the registry's transaction so that, across threads and processes, exactly one call uses it. `revoke` withdraws a pending or approved request. Every change is reported to an optional `ApprovalEventSink` (`requested`, `granted`, `rejected`, `revoked`, `expired`) and the authorizer adds `consumed` and `denied`; `tools/approval_audit.py` writes them to telemetry.

**Contents**

- **class `ApprovalStatus`** *(enum; bases: StrEnum)* - pending, approved, rejected, revoked (withdrawn after the fact) or consumed (a single-use approval that has run).
  - members: `PENDING`, `APPROVED`, `REJECTED`, `REVOKED`, `CONSUMED`
- **class `ApprovalRequest`** *(pydantic model; bases: StrictModel)* - One request: id, run, node, capability, reason, status, the decision reason and, once decided, who decided (`decided_by`) and in what authority class (`decision_authority`). Three optional fields narrow it: `arguments_digest` (the canonical hash of what the approval is bound to: one call's name and arguments, or its name and targets), `single_use` `decided_at` (when the decision was made, UTC, used for the age limit), `rule_id` (the rule the decider named) and `required_class` and `required_rule` (what an authorization policy required for this request). · *Instantiated by:* `tools/approvals.py::ApprovalRegistry.request`
  - fields: `approval_id`, `run_id`, `node_id`, `capability`, `reason`, `status`, `decision_reason`, `decided_by`, `decision_authority`, `arguments_digest`, `single_use`
- **class `ApprovalEventKind`** *(enum; bases: StrEnum)* - `requested`, `granted`, `rejected`, `revoked`, `consumed` (a single-use approval used by a call), `used` (an ordinary approval used by a call), `expired` (nobody decided in time) or `denied` (a call refused).
  - members: `REQUESTED`, `GRANTED`, `REJECTED`, `REVOKED`, `CONSUMED`, `EXPIRED`, `DENIED`
- **class `ApprovalEvent`** *(pydantic model; bases: StrictModel)* - One structured record: kind, run, node, capability, approval id, the tool and call it concerns, the reason, who decided and in what authority class, the argument digest, whether the approval is single-use and, for a call that used it, the `binding` level, the tool's `side_effect`, the `rule_id` of the decision and the `required_class` and `required_rule` of the policy. · *Instantiated by:* `tools/approvals.py::event_of`, `tools/authorization.py::CapabilityToolAuthorizer._deny_event`
  - fields: `kind`, `run_id`, `node_id`, `capability`, `approval_id`, `tool`, `tool_call_id`, `reason`, `decided_by`, `decision_authority`, `arguments_digest`, `single_use`
  - `ApprovalEvent.signed_message(self) -> bytes` - The bytes a signature covers: every field but `signature`, in RFC 8785 form, so `signer_id` is covered too.
- **class `ApprovalEventSink`** *(Protocol; bases: Protocol)* - Where a registry reports events.
  - `ApprovalEventSink.record(event: ApprovalEvent) -> None` - Accepts one event.
- **class `_PersistedApprovals`** *(pydantic model; bases: StrictModel)* - On-disk form of a registry: schema version `approvals-v1`, the next id counter and the requests.
  - fields: `schema_version`, `next_id`, `requests`
- **class `ApprovalRegistry`** *(class)* - In-memory owner of approval state as typed data rather than conversation text. · *Instantiated by:* `agent/task_runner.py::_RunToken.__init__`, `state/harness_coordinator.py::HarnessCoordinator._approval_registry`
  - `ApprovalRegistry.__init__(path: Path | None=None, *, sink: ApprovalEventSink | None=None) -> None` - Starts empty with the id counter at 1; given a path it loads the persisted file (if present) and re-reads it whenever its modification time or size changes. A `sink` receives the events of every change.
  - `ApprovalRegistry.sink() -> ApprovalEventSink | None` *(property)* - Property: the sink events go to, or `None`.
  - `ApprovalRegistry.record_event(event: ApprovalEvent, *, strict: bool=False) -> None` - Hands an event to the sink; a failure is logged and swallowed unless `strict`, which the authorizer uses for the consumption of a single-use approval.
  - `ApprovalRegistry._announce(request: ApprovalRequest, kind: ApprovalEventKind, reason: str | None=None) -> None` - Reports a change to a request, after its transaction has finished.
  - `ApprovalRegistry.request(run_id: str, node_id: str, capability: str, reason: str, *, arguments_digest: str | None=None, single_use: bool=False) -> ApprovalRequest` - Returns the existing pending request for the same run, node, capability, digest and single-use flag, otherwise creates a pending `approval-N`; when persisted, the whole read-modify-write runs under a cross-process lock (`APPROVAL_LOCK_TIMEOUT`). · *Called by:* `agent/elastic_context.py::_child_entry`, `agent/elastic_context.py::render_elastic_instructions`, `agent/graph_agent_executor.py::GraphAgentExecutor.execute`, `openai_compatible/chat.py::OpenAICompatibleAgentModel._ask_provider_to_cancel` (+74 more)
  - `ApprovalRegistry.submit(approval_id: str, approved: bool, reason: str | None=None, *, source: DecisionSource | None=None) -> ApprovalRequest` - Records approve/reject exactly once; an unknown id raises, and an already-decided request raises naming the decision it already has. `source` records who decided and the authority class on the request; without one both stay None, which says the decider was not named.
  - `ApprovalRegistry.expire(approval_id: str, reason: str, *, source: DecisionSource | None=None) -> ApprovalRequest` - Rejects a request nobody decided in time; the stored status is `rejected` and the event is `expired`, so the record says it lapsed and was not refused.
  - `ApprovalRegistry._decide(approval_id: str, status: ApprovalStatus, reason: str | None, source: DecisionSource | None) -> ApprovalRequest` - The shared transaction of `submit` and `expire`: only a pending request can be decided, and an unknown or decided one raises naming the approval.
  - `ApprovalRegistry.revoke(approval_id: str, reason: str, *, source: DecisionSource | None=None) -> ApprovalRequest` - Withdraws a pending or approved request so the next call is denied with the reason; any other decision raises a `ValueError` naming the approval and its decision.
  - `ApprovalRegistry.consume(approval_id: str) -> bool` - Uses an approval inside the registry's transaction: true for an approved request, which turns `consumed` when it is single-use; false when the request is unknown or no longer approved, so concurrent callers cannot both use a single-use approval.
  - `ApprovalRegistry.get(approval_id: str) -> ApprovalRequest | None` - Returns a request by id (refreshing from disk first) or None. · *Called within this file by:* `tools/approvals.py::ApprovalRegistry.submit`
  - `ApprovalRegistry.find(run_id: str, node_id: str, capability: str, arguments_digest: str | None=None) -> ApprovalRequest | None` - The latest request for a run, node and capability (whatever its status) that is unbound or bound to the given digest, or None; a request bound to other arguments is not returned.
  - `ApprovalRegistry.list(run_id: str | None=None) -> list[ApprovalRequest]` - All requests (optionally for one run) sorted by numeric approval id.
  - `ApprovalRegistry._matching(run_id: str, node_id: str, capability: str) -> list[ApprovalRequest]` - Requests for a run, node and capability in id order.
  - `ApprovalRegistry._transaction() -> Iterator[None]` *(contextmanager)* - Context manager for one mutation: holds the thread lock, and for a persisted registry also the file lock, reloads the file, runs the body and saves only if something changed. · *Called within this file by:* `tools/approvals.py::ApprovalRegistry.request`, `tools/approvals.py::ApprovalRegistry.submit`
  - `ApprovalRegistry._refresh() -> None` - Reloads the file when its modification time or size differs from the last read.
  - `ApprovalRegistry._load(path: Path) -> None` - Reads and validates the persisted file (retrying transient sharing violations) and replaces the in-memory requests and counter. · *Called within this file by:* `tools/approvals.py::ApprovalRegistry._refresh`, `tools/approvals.py::ApprovalRegistry._transaction`
  - `ApprovalRegistry._save(path: Path) -> None` - Writes the persisted form through a unique temporary file and `replace_atomic`, then records the new fingerprint.
- `_approval_order(request: ApprovalRequest) -> tuple[int, str]` - Sort key `(numeric suffix of the id, id)`.
- `event_of(request: ApprovalRequest, kind: ApprovalEventKind, reason: str | None=None, *, tool: str | None=None, tool_call_id: str | None=None, binding: str | None=None, side_effect: str | None=None) -> ApprovalEvent` - The event describing a request, with the decider, the digest and the single-use flag copied from it.
- `_require_class(request: ApprovalRequest, source: DecisionSource | None) -> None` - Refuses an approving decision whose source is below the request's required class, or names none, with a message naming the request, the class, the rule and the decider; a request with no requirement accepts any decision. · *Called by:* `tools/approvals.py::ApprovalRegistry._decide`
- **class `ApproverKeyCheck`** *(Protocol; bases: Protocol)* - What a registry asks of the host's registered approver keys: whether a decision's signature stands.
  - `ApproverKeyCheck.problem(source: DecisionSource | None, message: bytes) -> str | None` - A sentence saying why the decider's signature over the message is missing or does not verify; None when it stands.
  - `ApprovalRegistry._require_signature(self, request: ApprovalRequest, source: DecisionSource | None) -> None` - When approver keys are registered, checks the decider's signature over the request's decision message (`request_decision_message(request, True, who)`) and raises `ValueError('Approval request "<id>" was refused: <problem>.')` when it fails; does nothing when no keys are registered.
  - `ApprovalRegistry._signature_problem(self, request: ApprovalRequest, source: DecisionSource | None) -> str | None` - What the approver keys say against a decision, or None; None when no keys are registered.
  - `ApprovalRegistry.unproven(self, request: ApprovalRequest) -> str | None` - Why a stored approval cannot be trusted now, or None. With approver keys the signature is checked again at use, because the approvals file can be edited; a request under a trusted plan needs none. The authorizer refuses such a call and `consume` returns false. It cannot tell an edit that claims a class of decider that need not sign: list that class in `ApproverKeys.must_sign` to close this. · *Called by:* `tools/authorization.py::CapabilityToolAuthorizer.authorize`
  - `ApprovalRegistry.trust_plan(self, plan_sha256: str) -> None` - Accepts grants under this plan without a signature on each request. Only a caller that has checked the plan's own approval may call it; a request that names a plan not trusted here is checked like any other.

---

### `tools/authorization.py` - the capability, path and approval check every governed tool call passes

*459 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `tools/approvals.py`, `tools/policy.py`, `tools/tools.py` · used by: `tools/registry.py` · not re-exported at the package root*

**Role in the workflow.** `CapabilityToolAuthorizer` is the one implementation of the question "may this call run?". `BaseAgent` consults it at the shared dispatch boundary, after the pre-tool hooks and before any `ToolExecutor`, when the agent holds it as `tool_authorizer`; `HarnessToolExecutor` holds the same object and accepts the stamp it issued instead of asking twice, so a single-use approval is consumed once per call. A host that passes its own executor and no authorizer is not governed by it: the SDK cannot see around an executor it was not given.

**Algorithms & invariants.** The order is: the tool must be in the closed registry (`HARNESS_TOOL_UNKNOWN`); an approval that belongs to another run or node is refused; `CapabilityPolicy.evaluate` runs (sensitive paths, role grant, path containment, approval state, argument binding); for a state-changing tool the approval is then consumed inside the registry's transaction, which is what makes a single-use approval allow one call across threads and processes; and a single-use consumption is recorded before the call is allowed, so if the sink cannot record it the call is refused and the approval stays used. A call that needs an approval files (or reuses) a pending request and returns `TOOL_APPROVAL_REQUIRED`; every other refusal is `TOOL_DENIED_BY_POLICY` and is recorded as a `denied` approval event with the tool, the call id and the reason. The scope (run, node, role, policy, approvals, approval ids, flags) is read live at every call, never copied.

**Contents**

- **class `RegisteredToolLike`** *(Protocol; bases: Protocol)* - What the authorizer needs of a registered tool: its capability and side-effect class.
  - `RegisteredToolLike.capability() -> str` *(property)* - Property: the capability a role must hold to call the tool.
  - `RegisteredToolLike.side_effect() -> SideEffectClass` *(property)* - Property: read-only, mutating, process or destructive.
  - `RegisteredToolLike.target_arguments() -> tuple[str, ...]` *(property)* - Property: the arguments that hold the paths the tool changes.
- **class `ApprovalBinding`** *(StrEnum; bases: StrEnum)* - What an approval is tied to: `capability` (every call of the capability by the node), `target` (the capability and the targets, the path a write names) or `arguments` (the tool and its exact arguments). `DEFAULT_APPROVAL_BINDING` binds read-only calls to the capability, mutating calls to the target and process and destructive calls to the exact arguments.
  - members: `CAPABILITY`, `TARGET`, `ARGUMENTS`
- **class `AuthorizationScope`** *(Protocol; bases: Protocol)* - The run-level facts an authorization depends on; `HarnessExecutionContext` satisfies it.
  - `AuthorizationScope.run_id() -> str` *(property)* - Property: the run the calls belong to.
  - `AuthorizationScope.node_id() -> str` *(property)* - Property: the node the calls belong to; an approval of another node is not honoured.
  - `AuthorizationScope.role() -> str` *(property)* - Property: the role whose grant is consulted.
  - `AuthorizationScope.run_root() -> Path` *(property)* - Property: the directory path containment is judged against.
  - `AuthorizationScope.policy() -> CapabilityPolicy` *(property)* - Property: the deny-by-default policy.
  - `AuthorizationScope.approvals() -> ApprovalRegistry` *(property)* - Property: where approvals are found, consumed and requested.
  - `AuthorizationScope.approval_ids_by_capability() -> Mapping[str, str]` *(property)* - Property: approvals pinned by id for a capability, read live.
  - `AuthorizationScope.bind_approvals_to_arguments() -> bool` *(property)* - Property: whether approvals are filed and matched per call digest.
  - `AuthorizationScope.single_use_capabilities() -> Collection[str]` *(property)* - Property: capabilities whose approvals are used up by the call they allow.
  - `AuthorizationScope.approval_binding(self) -> Mapping[SideEffectClass, ApprovalBinding]` *(property)* - Property: the binding level for each side-effect class; a class that is missing is bound to the exact arguments.
  - `AuthorizationScope.approval_max_age_seconds(self) -> float | None` *(property)* - Property: how old a decision may be, in seconds, before the approval stops being honoured; None for no limit.
  - `AuthorizationScope.authorization_policy(self) -> EffectivePolicy | None` *(property)* - Property: the combined authorization policy in force, or None.
- `binding_digest(binding: ApprovalBinding, tool_name: str, arguments: dict[str, Any], target_arguments: Sequence[str]=()) -> str | None` - The digest an approval is bound to: None for `capability`, the hash of the tool and its sorted targets for `target` (the exact arguments when the tool declares no target or the call names none), and the hash of the tool and its arguments for `arguments`. · *Called by:* `tools/authorization.py::CapabilityToolAuthorizer.authorize`
- `_age_seconds(decided_at: str | None) -> float | None` - Seconds since an ISO decision time, or None when it is missing, malformed or has no time zone. · *Called by:* `tools/authorization.py::CapabilityToolAuthorizer._unless_expired`
- `requested_paths(target_arguments: Sequence[str], arguments: dict[str, Any]) -> list[str]` - The non-blank string values of the arguments the tool declares as targets; the policy's path checks and path rules run on them, and the core tools still reject a malformed path afterwards. No tool name is special.
- `_targets_of(registered: RegisteredToolLike) -> tuple[str, ...]` - The tool's declared target arguments, none when it declares nothing. A mutating call of a tool with none has an unknown `path` feature, so a path rule possibly matches it. · *Called by:* `tools/authorization.py::CapabilityToolAuthorizer.authorize`, `tools/authorization.py::CapabilityToolAuthorizer._required` · *Called by:* `tools/authorization.py::CapabilityToolAuthorizer.authorize`
- **class `CapabilityToolAuthorizer`** *(class)* - Authorizes one call: closed registry, role grant, paths, then a typed approval. · *Instantiated by:* `tools/registry.py::HarnessToolExecutor.__init__`
  - `CapabilityToolAuthorizer.__init__(resolve: Callable[[str], RegisteredToolLike | None], scope: AuthorizationScope) -> None` - Keeps the registry lookup and the live scope.
  - `CapabilityToolAuthorizer.authorize(tool: ToolDefinition, context: ToolInvocationContext) -> ToolAuthorization` - The decision described above, as a `ToolAuthorization` stamped with this authorizer as `issuer` and carrying, when refused, the blocked or failed result to return.
  - `CapabilityToolAuthorizer._required(self, registered: RegisteredToolLike, tool: ToolDefinition, arguments: dict[str, Any]) -> Requirement | None` - What the policy requires of this call, or None when there is no policy or the call is read-only. · *Called by:* `tools/authorization.py::CapabilityToolAuthorizer.authorize`
  - `CapabilityToolAuthorizer._sufficient(self, approval: ApprovalRequest | None, required: Requirement | None, capability: str, digest: str | None) -> ApprovalRequest | None` - The approval when it meets the requirement; otherwise the latest approval for the capability if that one does; otherwise the original. · *Called by:* `tools/authorization.py::CapabilityToolAuthorizer.authorize`
  - `CapabilityToolAuthorizer._gap(approval: ApprovalRequest | None, required: Requirement | None) -> str | None` - Why an approved decision falls short of the requirement, or None. · *Called by:* `tools/authorization.py::CapabilityToolAuthorizer.authorize`
  - `CapabilityToolAuthorizer._binding(self, side_effect: SideEffectClass, single_use: bool) -> ApprovalBinding` - The binding for a call: the exact arguments when the capability is single-use or `bind_approvals_to_arguments` is set, otherwise the level for the tool's side-effect class. · *Called by:* `tools/authorization.py::CapabilityToolAuthorizer.authorize`
  - `CapabilityToolAuthorizer._unless_expired(self, approval: ApprovalRequest | None, tool: ToolDefinition, context: ToolInvocationContext) -> ApprovalRequest | None` - The approval when it is within the age limit or no limit is set; otherwise records an `expired` event naming the call and returns None, so a new approval is requested. An approved decision with no readable time fails closed under a limit. · *Called by:* `tools/authorization.py::CapabilityToolAuthorizer.authorize`
  - `CapabilityToolAuthorizer._approval_for(capability: str, digest: str | None) -> ApprovalRequest | None` - The approval pinned for the capability, else the latest request this node filed for it that is unbound or bound to this call's digest; a pinned approval that was consumed gives way to a newer request, so the next approval is found.
  - `CapabilityToolAuthorizer._foreign(approval: ApprovalRequest | None) -> str | None` - A sentence naming the approval's run and node when they are not this scope's, else `None`.
  - `CapabilityToolAuthorizer._consume(approval: ApprovalRequest, tool: ToolDefinition, context: ToolInvocationContext, capability: str, decision: PolicyDecision, binding: ApprovalBinding, side_effect: SideEffectClass) -> PolicyDecision` - Consumes the approval; refuses with "used up or withdrawn" when it no longer is approved. Every use is recorded with the binding and side effect: a single-use approval as `consumed`, refusing the call if that cannot be recorded, and any other as `used`.
  - `CapabilityToolAuthorizer._denied(tool: ToolDefinition, context: ToolInvocationContext, capability: str, reason: str, approval: ApprovalRequest | None) -> ToolAuthorization` - Records a `denied` event and returns the `TOOL_DENIED_BY_POLICY` refusal.
  - `CapabilityToolAuthorizer._refusal(tool: ToolDefinition, context: ToolInvocationContext, capability: str | None, result: ToolExecutionResult, approval_id: str | None=None) -> ToolAuthorization` - Builds a refused `ToolAuthorization` around a result.
  - `CapabilityToolAuthorizer._deny_event(capability: str, tool: ToolDefinition, context: ToolInvocationContext, reason: str, approval: ApprovalRequest | None=None) -> None` - Hands a `denied` `ApprovalEvent` to the registry's sink.
  - `CapabilityToolAuthorizer._failed_checks(self, required: Requirement, features: CallFeatures) -> str | None` - The sentence naming the rule, the policy and each check that did not pass, when the requirement names checks and the authorization policy reports any failing; None when there is no policy, no checks or every check passes.
  - `CapabilityToolAuthorizer._planned(self, approval: ApprovalRequest | None, registered: RegisteredToolLike, tool: ToolDefinition, arguments: dict[str, Any], capability: str, digest: str | None, required: Requirement | None) -> ApprovalRequest | None` - When the scope holds an approval plan and the call needs approval, asks the plan for one; an approval already granted and sufficient is kept, and a call the plan does not cover goes on as before.

---

### `tools/artifact_anchor.py` - signed anchors of the artifact write log, kept outside the workspace

*202 lines · depends on: `foundations/contracts.py`, `foundations/errors.py`, `foundations/hashing.py`, `observability/run_checkpoints.py`, `tools/artifacts.py` · used by: `agent/runtime.py` · not re-exported at the package root*

**Role in the workflow.** The artifact write log chains its records with an unkeyed hash, so an edit in the middle is detected but anyone who can write the file can recompute the whole chain, and the newest records can be cut without a trace. An anchor records the log's length and head hash, signed with a key the writer does not hold, in an append-only sink the operator keeps elsewhere (the same `CheckpointSink` and signer as the run-head checkpoints). Verification detects a log that was resealed, truncated or rewritten after it was anchored.

**Algorithms & invariants.** An anchor is refused for a log whose own chain is broken. Verification validates and checks the signature of every anchor first (`signature-invalid` on the first bad one), then the chain (`chain-broken`), then compares each anchor with the log: fewer records than anchored is `truncated`, a different hash at the anchored position is `diverged`, and the newest anchor decides `matches` or `advanced`. No anchor is `no-anchor`, a state that says the log is tamper-evident only.

**Contents**

- **class `ArtifactAnchorVerdict`** *(enum; bases: StrEnum)* - `matches`, `advanced`, `truncated`, `diverged`, `chain-broken`, `signature-invalid`, `no-anchor` or `unreadable`.
  - members: `MATCHES`, `ADVANCED`, `TRUNCATED`, `DIVERGED`, `CHAIN_BROKEN`, `SIGNATURE_INVALID`, `NO_ANCHOR`, `UNREADABLE`
- **class `ArtifactLogAnchor`** *(pydantic model; bases: StrictModel)* - The log length, its head hash, a name, the time, the signer id and the signature. · *Instantiated by:* `tools/artifact_anchor.py::anchor_artifact_log`
  - fields: `schema_version`, `name`, `records`, `head`, `anchored_at_utc`, `signer_id`, `signature`
  - `ArtifactLogAnchor.signed_message() -> bytes` - The canonical JSON of the anchor with its signature blank. · *Called within this file by:* `tools/artifact_anchor.py::anchor_artifact_log`, `tools/artifact_anchor.py::verify_artifact_anchor`
- **class `ArtifactAnchorVerification`** *(pydantic model; bases: StrictModel)* - A verdict with the anchor count, the anchored and current record counts and a sentence saying what differs. · *Instantiated by:* `tools/artifact_anchor.py::_verdict`
  - fields: `verdict`, `anchors`, `anchored_records`, `current_records`, `detail`
  - `ArtifactAnchorVerification.ok() -> bool` *(property)* - Property: true for `matches` and `advanced`.
- `artifact_anchor_name(run_id: str) -> str` - The name under which a run's artifact anchors are kept: the run id plus `.artifacts`. · *Called by:* `agent/runtime.py::AgentRuntimeServices.anchor_artifacts_after_run`
- `anchor_artifact_log(store: ArtifactStore, sink: CheckpointSink, name: str, signer: CheckpointSigner, *, now: datetime | None=None) -> ArtifactLogAnchor` - Signs and appends the current length and head of the write log; a log that is not intact raises `ARTIFACT_ANCHOR_CHAIN_BROKEN` naming the broken line and is never signed. · *Called by:* `agent/runtime.py::AgentRuntimeServices.anchor_artifacts_after_run`
- `verify_artifact_anchor(store: ArtifactStore, sink: CheckpointSink, name: str, signer: CheckpointSigner) -> ArtifactAnchorVerification` - Compares the write log with every anchor kept for `name`; the newest decides between `matches` and `advanced`, any earlier mismatch is `truncated` or `diverged`. The anchor's signer is resolved through `resolve_verifier`, so a key ring accepts anchors signed by a key that has since been rotated out.
- `_verdict(kind: ArtifactAnchorVerdict, detail: str, **counts: int) -> ArtifactAnchorVerification` - Builds a verification from a verdict, its sentence and optional counts. · *Called by:* `tools/artifact_anchor.py::verify_artifact_anchor`
- `_short(digest: str | None) -> str` - The first 12 characters of a hash, or `no writes` for none. · *Called by:* `tools/artifact_anchor.py::verify_artifact_anchor`

---

### `tools/artifact_locations.py` - which artifact stores a run wrote to and which folder each tracks

*Role in the workflow:* at the end of a run the recording declares the stores written during it in the ledger, so the evidence check verifies the stores actually used instead of guessing a folder.

*Contents:*

- **class `ArtifactStoreLocation`** *(pydantic model; bases: StrictModel)* - One store: its path under the run root (absolute when outside it), the folder whose files it tracks, the number and head of the writes in its log when the run ended, and the ranges of those writes that were the run's own.
  - `ArtifactStoreLocation.own_sequences(self) -> set[int] | None` - The run's own write numbers, never past the declared count, or `None` for a declaration made before they were recorded.
- `written_store_locations(run_root: Path, written: Mapping[Path, WrittenStore]) -> list[ArtifactStoreLocation]` - Describes each written store with at least one write. · *Called by:* `agent/run_recording.py::ActiveRecording._declare_stores`
- `_ranges(numbers: Iterable[int]) -> list[tuple[int, int]]` - Folds write numbers into inclusive ranges. · *Called by:* `tools/artifact_locations.py::written_store_locations`

### `tools/artifacts.py` - content-addressed artifact store with immutable write attribution and a per-path write history

*808 lines · depends on: `foundations/atomic_io.py`, `foundations/contracts.py`, `foundations/hashing.py`, `foundations/paths.py`, `foundations/text.py` · used by: `agent/task_runner.py`, `developer_tools/attribute_defect.py`, `developer_tools/attribute_lineage.py`, `tools/artifact_anchor.py`, `tools/core/services.py`, `tools/registry.py` · re-exported at the package root: 3 name(s)*

**Role in the workflow.** `write_draft`/`edit_draft` write declared outputs through this store; `read_artifact`, `grep_artifact` and `diff_declared_artifacts` read them back by `sha256:` id. Each write also leaves an immutable occurrence record naming the run, node and task, which later proves that a draft was authored by the current task, and one line in a store-wide write log (`.agent-artifacts/history/writes.jsonl`). `history(path)` reads that log back as the ordered versions of one path, each with the agent, node, run, tool, call and iteration that wrote it; `developer_tools/attribute_defect.py` searches it for the write that introduced a defect, and `developer_tools/attribute_lineage.py` matches the reads in a run's journal to its versions. A store opened `durable=True` (the task runner does when a checkpointer is configured) syncs blob, manifests and log line before a write returns. The log is chained with an unkeyed hash, so on its own it is tamper-evident only: `tools/artifact_anchor.py` signs its length and head outside the workspace, which is what detects a resealed or truncated log. A store can be opened `read_only` on a finished run.

**Contents**

- **class `ArtifactRecord`** *(pydantic model; bases: StrictModel)* - Content identity (id, path, SHA-256, size, kind, manifest) plus the occurrence that produced the returned record. · *Instantiated by:* `tools/artifacts.py::ArtifactStore._register`
  - fields: `artifact_id`, `relative_path`, `sha256`, `size_bytes`, `kind`, `manifest`, `occurrence_id`
- **class `ArtifactWriteOccurrence`** *(pydantic model; bases: StrictModel)* - Immutable attribution of one write: occurrence id, artifact id, path, hash, size, kind, writer manifest and UTC time, plus the store-wide `write_sequence` the write was given (None for a record written before the write log existed). · *Instantiated by:* `tools/artifacts.py::ArtifactStore._register`
  - fields: `occurrence_id`, `artifact_id`, `relative_path`, `sha256`, `size_bytes`, `kind`, `manifest`, `written_at_utc`, `write_sequence`
- **class `ArtifactVersion`** *(pydantic model; bases: StrictModel)* - One write of one path: `sequence` is its place in that path's history (1 for the first write), `write_sequence` its place among every write of the store, then the occurrence id, artifact id, path, hash, size, kind, writer manifest and UTC time. The manifest of a write made through the harness names the run, node, task, agent identity, agent run, role, tool, call id and iteration. · *Instantiated by:* `tools/artifacts.py::_version_of`, `tools/artifacts.py::_versions_in_log`
  - fields: `sequence`, `write_sequence`, `occurrence_id`, `artifact_id`, `relative_path`, `sha256`, `size_bytes`, `kind`, `manifest`, `written_at_utc`
- **class `DiskDifference`** *(pydantic model; bases: StrictModel)* - A tracked path whose file is not what its last recorded write left: `missing`, `changed` (with both digests), `present-after-deletion` or `unreadable`, and a sentence naming the path and the write. · *Instantiated by:* `tools/artifacts.py::ArtifactStore._disk_difference`
- **class `WrittenStore`** *(dataclass)* - The writes one run made to one store: the folder its files are in and each write's number. `WRITTEN_STORES` maps a run's stores to these while it runs. · *Instantiated by:* `tools/artifacts.py::ArtifactStore._register`
- **class `WritesCheck`** *(pydantic model; bases: StrictModel)* - How the files of a chosen set of writes compare with the disk: how many were compared, the paths a later recorded write replaced, and the differences. · *Instantiated by:* `tools/artifacts.py::ArtifactStore.verify_writes`
- **class `HistoryCheck`** *(pydantic model; bases: StrictModel)* - The verdict of `verify_history`: `ok`, the records read before any break, how many of them carry an integrity hash, `head` (the hash of the last chained record, which an operator can keep outside the run root) and, for a broken log, the 1-based line `broken_at` and a sentence `reason` naming it. · *Instantiated by:* `tools/artifacts.py::_check_log`
  - fields: `ok`, `records`, `chained`, `head`, `broken_at`, `reason`
- **class `ArtifactStore`** *(class)* - Persists artifacts under one run root: output files, immutable content blobs, one manifest per content id, one occurrence record per write and a store-wide write log that orders the writes of every path. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._prepare_tools`, `developer_tools/attribute_defect.py::attribute_defect`
  - `ArtifactStore.__init__(run_root: Path, *, read_only: bool=False, durable: bool=False, files_root: Path | None=None) -> None` - Creates the run root and the `.agent-artifacts/{content,occurrences,history}` directories and an RLock. With `files_root` the records stay under `run_root` while the tracked files resolve under `files_root`. With `read_only=True` it creates nothing, so a finished run can be read without changing it; `write_text` and `register_existing` then raise a `RuntimeError` naming the root and the operation.
  - `ArtifactStore.root() -> Path` *(property)* - Property: the resolved run root.
  - `ArtifactStore.write_text(relative_path: str, content: str, *, kind: str='draft', manifest: dict[str, Any] | None=None) -> ArtifactRecord` - Writes the UTF-8 content to the (root-contained) output path atomically, then registers it; returns the record. · *Called by:* `orchestrator/state_store.py::OrchestrationStateStore.save`, `orchestrator/state_store.py::OrchestrationStateStore.save_policy`, `developer_tools/catalog.py::write_public_api_catalog`, `foundations/benchmarks.py::write_pckp_benchmark_report` (+11 more)
  - `ArtifactStore.register_existing(relative_path: str, *, kind: str, manifest: dict[str, Any] | None=None) -> ArtifactRecord` - Registers a file that already exists below the root (error if it does not). · *No in-package callers (public API, entry point, or protocol hook).*
  - `ArtifactStore.read_text(artifact_id: str) -> str` - Reads from the immutable content blob (falling back to the output path for legacy records) and verifies the SHA-256 before returning text. · *Called by:* `agent/retention_anchor.py::read_anchor`, `agent/retention_inventory.py::_journal_items`, `agent/retention_inventory.py::_read_object`, `developer_tools/cli.py::_checkpoint_signer` (+30 more)
  - `ArtifactStore.read_bytes(sha256: str) -> bytes` - The bytes of a content blob by SHA-256, checked against the digest: a malformed digest, a blob that is not stored and content that no longer hashes to its name each raise a `ValueError` saying which. · *Called by:* `developer_tools/attribute_defect.py::attribute_defect.defective`
  - `ArtifactStore.get(artifact_id: str) -> ArtifactRecord | None` - Loads the artifact manifest by id; an id that is not `sha256:<64 hex>` returns None without touching the disk. · *Called within this file by:* `tools/artifacts.py::ArtifactStore._legacy_versions`, `tools/artifacts.py::ArtifactStore._tail_state`, `tools/artifacts.py::ArtifactStore.occurrence_matches_task_draft`, `tools/artifacts.py::ArtifactStore.read_text`
  - `ArtifactStore.get_occurrence(occurrence_id: str) -> ArtifactWriteOccurrence | None` - Loads one occurrence record by `occ-<32 hex>` id, or None (a malformed id never reaches the file system). · *Called by:* `tools/artifacts.py::ArtifactStore.occurrence_matches_task_draft`
  - `ArtifactStore.history(relative_path: str) -> list[ArtifactVersion]` - The ordered `ArtifactVersion`s of one path, oldest first, from one scan of the write log that parses only the lines containing the path's key (on Windows the key is lower-cased, so spellings differing in case are one path). A store that predates the log is read from its occurrence records ordered by time instead, without adopting it. An empty list for a path never written; a log line that is not JSON raises a `ValueError` naming the line. · *Called by:* `developer_tools/attribute_defect.py::attribute_defect`
  - `ArtifactStore.paths(*, limit: int=MAX_LISTED_PATHS) -> list[str]` - The relative paths with at least one recorded write, as first spelled and sorted, at most `limit` (default 200); it lets a caller say what to ask for when a path has no history. · *Called by:* `developer_tools/attribute_defect.py::attribute_defect`
  - `ArtifactStore.record_deletion(self, relative_path: str, *, manifest: dict[str, Any] | None=None) -> ArtifactRecord` - Records that a tracked file was deleted, as an empty version of kind `deleted` with the given writer, without touching the file; the path's history stays continuous, so a later read is not matched to the last content.
  - `ArtifactStore.verify_history(*, accept_unchained_prefix: bool=False) -> HistoryCheck` - Reads the write log without writing anything and checks that the `write_sequence` of every record follows the one before it, that each chained record's `previous_hash` is the hash of the record before it and that its `integrity_hash` matches its content. A record without a hash fails the check, because a log stripped of its hashes could otherwise be rewritten undetected; `accept_unchained_prefix=True` accepts unhashed records ahead of the chained ones, for a log the caller knows predates the chain. The first problem is reported with its line number. It detects an edited, deleted from the middle, inserted or reordered record; a log cut at its end, or a tail rewritten and re-chained, still verifies, so the `head` has to be kept somewhere the writer cannot reach. · *No in-package callers (public API, entry point, or protocol hook).*
  - `ArtifactStore.log_hashes() -> list[str | None]` - The integrity hash of every write record in log order, `None` for a record written before the log was chained; what an anchor compares its head against.
  - `ArtifactStore.verify_on_disk(self) -> list[DiskDifference]` - Compares each tracked path's file with the last write the log recorded for it and lists the differences; a path whose last record is a deletion must have no file.
  - `ArtifactStore.verify_writes(self, sequences: Collection[int]) -> WritesCheck` - The same comparison for only the paths whose last recorded write is one of `sequences`, reading the log once; a path written again later is listed as superseded and not compared. · *Called by:* `agent/evidence_profile/checks.py::_deliverables_finding`
  - `ArtifactStore._disk_difference(self, relative_path: str, kind: str, sha256: str, write_sequence: int) -> DiskDifference | None` - Compares one path's file with one recorded write. · *Called by:* `tools/artifacts.py::ArtifactStore.verify_on_disk`, `tools/artifacts.py::ArtifactStore.verify_writes`
  - `ArtifactStore.sync_log() -> None` - Forces the write log and its directory to stable storage; `anchor_artifact_log` calls it first, so an anchor never covers writes a crash could take back. A store opened `durable=True` also syncs every blob, manifest and log line as it writes them.
  - `ArtifactStore.occurrence_matches_task_draft(occurrence_id: str, artifact_id: str, *, run_id: str, node_id: str, task_id: str, declared_output_paths: tuple[str, ...]) -> bool` - True only if the occurrence is for that artifact, wrote a declared output path, and its manifest names the given run, node and task. · *Called by:* `tools/registry.py::HarnessToolExecutor._execute_registered`
  - `ArtifactStore.diff(base_artifact_id: str, draft_artifact_id: str) -> dict[str, Any]` - Unified diff of two artifacts' text (lines split on newline only), returned with both ids. · *Called by:* `core/services.py::CoreToolDispatcher._diff`, `tools/registry.py::HarnessToolExecutor._execute_registered`
  - `ArtifactStore._register(target: Path, relative_path: str, content: bytes, kind: str, manifest: dict[str, Any]) -> ArtifactRecord` - Hashes content, then, under the store-wide history lock (an exclusive file lock across threads and processes; `ARTIFACT_HISTORY_LOCK_TIMEOUT` when it cannot be taken), takes the next write sequence and the hash of the last record (`_tail_state`), saves the blob once, saves the manifest on first registration, always writes a new unique occurrence record and appends one chained line to the write log. A store that predates the log is adopted first (`_ensure_indexed`). · *Called within this file by:* `tools/artifacts.py::ArtifactStore.register_existing`, `tools/artifacts.py::ArtifactStore.write_text`
  - `ArtifactStore._tail_state() -> tuple[int, str | None]` - The last store-wide sequence and the integrity hash of the last record: 0 and None for a missing log, the cached values when the log is still the size this process left it, otherwise the last complete record read from the end of the file (a torn final line is trimmed); the hash is None when that record predates the chain. · *Called by:* `tools/artifacts.py::ArtifactStore._register`
  - `ArtifactStore._indexed() -> bool` - True when `.agent-artifacts/history/.indexed` exists, i.e. the write log covers every occurrence record. · *Called by:* `tools/artifacts.py::ArtifactStore.history`, `tools/artifacts.py::ArtifactStore.paths`
  - `ArtifactStore._ensure_indexed() -> None` - Adopts a store that predates the log: under the lock it rebuilds the log from the occurrence records ordered by time and id, numbering and chaining them 1..n, then writes the marker; a caller that finds the marker once it has the lock does nothing. · *Called by:* `tools/artifacts.py::ArtifactStore._register`
  - `ArtifactStore._legacy_occurrences() -> list[ArtifactWriteOccurrence]` - The occurrence records of a store without a log, sorted by time then id and numbered as the log would number them. · *Called by:* `tools/artifacts.py::ArtifactStore._ensure_indexed`, `tools/artifacts.py::ArtifactStore._legacy_versions`
  - `ArtifactStore._legacy_versions() -> list[ArtifactVersion]` - A version for every occurrence of an unindexed store, with per-path ordinals. · *Called by:* `tools/artifacts.py::ArtifactStore.history`, `tools/artifacts.py::ArtifactStore.paths`
  - `ArtifactStore._require_writable(operation: str) -> None` - Raises a `RuntimeError` naming the root and the operation when the store was opened read-only. · *Called within this file by:* `tools/artifacts.py::ArtifactStore.register_existing`, `tools/artifacts.py::ArtifactStore.write_text`
  - `ArtifactStore._write_log() -> Path` *(property)* - Property: `.agent-artifacts/history/writes.jsonl`. · *Called by:* `tools/artifacts.py::ArtifactStore._ensure_indexed`, `tools/artifacts.py::ArtifactStore._tail_state`, `tools/artifacts.py::ArtifactStore._register`, `tools/artifacts.py::ArtifactStore.history` (+2 more)
  - `ArtifactStore._history_key_for(relative_path: str) -> str` - Resolves a relative path under the root with the rules of a write and returns its history key. · *Called by:* `tools/artifacts.py::ArtifactStore._ensure_indexed`, `tools/artifacts.py::ArtifactStore._legacy_versions`, `tools/artifacts.py::ArtifactStore.history`, `tools/artifacts.py::ArtifactStore.paths`
  - `ArtifactStore._history_key(target: Path) -> str` - The key a path is filed under: its root-relative POSIX form, lower-cased on Windows. · *Called by:* `tools/artifacts.py::ArtifactStore._history_key_for`, `tools/artifacts.py::ArtifactStore._register`
  - `ArtifactStore._content_path(digest: str) -> Path` - Path of the immutable blob for a digest. · *Called by:* `tools/artifacts.py::ArtifactStore._register`, `tools/artifacts.py::ArtifactStore.read_bytes`, `tools/artifacts.py::ArtifactStore.read_text`
  - `ArtifactStore._manifest_path(artifact_id: str) -> Path` - Portable manifest filename for an artifact id (colon replaced). · *Called by:* `tools/artifacts.py::ArtifactStore._existing_manifest_path`, `tools/artifacts.py::ArtifactStore._register`
  - `ArtifactStore._existing_manifest_path(artifact_id: str) -> Path | None` - Finds a manifest under the portable name or the legacy colon name. · *Called by:* `tools/artifacts.py::ArtifactStore._register`, `tools/artifacts.py::ArtifactStore.get`
  - `ArtifactStore._resolve_relative(relative_path: str) -> Path` - Resolves a relative path under the run root, rejecting absolute, empty and root-escaping paths; containment is judged with `relative_to_base`, so the spelling Windows gives the resolved target does not matter. · *Called by:* `tools/artifacts.py::ArtifactStore._history_key_for`, `tools/artifacts.py::ArtifactStore.read_text`, `tools/artifacts.py::ArtifactStore.register_existing`, `tools/artifacts.py::ArtifactStore.write_text`
  - `ArtifactStore._atomic_write_bytes(target: Path, content: bytes) -> None` *(staticmethod)* - Writes bytes to a unique temporary file then replaces the target with retry. · *Called by:* `tools/artifacts.py::ArtifactStore._register`, `tools/artifacts.py::ArtifactStore.write_text`
  - `ArtifactStore.last_kinds(self, sequences: Collection[int]) -> dict[str, str]` - The paths these writes touched, each with the kind of its last one among them.
- `_version_of(item: ArtifactWriteOccurrence, sequence: int) -> ArtifactVersion` - An `ArtifactVersion` from an occurrence and its per-path ordinal (`write_sequence` falls back to the ordinal for a record without one). · *Called by:* `tools/artifacts.py::ArtifactStore._legacy_versions`
- `_log_line(item: ArtifactWriteOccurrence, key: str, previous_hash: str | None) -> tuple[str, str]` - One compact JSON line (no ASCII escaping) with the write sequence, path key, occurrence id, artifact id, path, hash, size, kind, manifest, time, the previous record's integrity hash and this record's own integrity hash (`canonical_hash` of everything else in the line), returned with that hash. · *Called by:* `tools/artifacts.py::ArtifactStore._ensure_indexed`, `tools/artifacts.py::ArtifactStore._register`
- `_complete_lines(path: Path) -> list[str]` - The newline-terminated lines of a file; text after the last newline (a write torn by a crash) is ignored. · *Called within this file by:* `tools/artifacts.py::_log_records`, `tools/artifacts.py::_versions_in_log`
- `_log_records(path: Path) -> list[dict[str, Any]]` - Every record of the log parsed; a line that is not JSON raises a `ValueError` naming the line number and the file. · *Called by:* `tools/artifacts.py::ArtifactStore.paths`
- `_versions_in_log(path: Path, key: str) -> list[ArtifactVersion]` - The versions of one path: a substring test on `"path_key":<key>` skips other paths' lines without parsing them, then each matching line is parsed, its key compared and its chain fields dropped. · *Called by:* `tools/artifacts.py::ArtifactStore.history`
- `_check_log(path: Path, *, accept_unchained_prefix: bool=False) -> HistoryCheck` - Walks the complete lines of a write log, counting the records that pass and stopping at the first that does not; a missing log is intact with no records. · *Called by:* `tools/artifacts.py::ArtifactStore.verify_history`
- `_record_problem(record: Any, previous_sequence: int, previous_hash: str | None, chained: int) -> str | None` - What is wrong with one parsed record, as a phrase for the reason sentence, or None: not a JSON object, a `write_sequence` that is not the previous one plus one, a missing `integrity_hash` after chained records, a `previous_hash` that is not the hash of the record before it, or an `integrity_hash` that does not match the content. · *Called by:* `tools/artifacts.py::_check_log`
- `_append_line(path: Path, line: str) -> None` - Appends one line and its newline in a single write, creating the directory; there is no `fsync` (see the algorithms note). · *Called by:* `tools/artifacts.py::ArtifactStore._ensure_indexed`, `tools/artifacts.py::ArtifactStore._register`
- `_repair_and_read_tail(path: Path) -> dict[str, Any] | None` - Reads the last complete record from the end of the file in 4 KiB chunks and, when the file does not end in a newline, truncates the torn fragment; None for a missing or empty log. · *Called by:* `tools/artifacts.py::ArtifactStore._tail_state`
- `_safe_name(value: str) -> str` - Filename-safe version of an id. · *Called within this file by:* `tools/artifacts.py::ArtifactStore._manifest_path`
- `_replace_with_retry(temporary: Path, target: Path, *, attempts: int=5) -> None` - Compatibility wrapper around `replace_atomic`. · *Called within this file by:* `tools/artifacts.py::ArtifactStore._atomic_write_bytes`

**Algorithms & invariants.** `artifact_id` is the content hash (deduplicating); attribution lives in the per-write occurrence so identical bytes written by different runs never overwrite each other's history. The write log is one global append-only file under one store lock rather than one file per path: per-path files measured four to six times slower per write, while the global log adds about 0.6 to 0.8 ms to a write of about 3 ms on a quiet Windows machine and about 2 ms while file operations there are slow, when the same write takes about 9 ms. The sequence is the order lines were appended under the lock, a total order even across processes; a per-path ordinal is computed when reading (the nth line of a path) and never stored, so a line cannot disagree with its place. A process-wide cache of `(size, sequence)` per log skips re-reading the tail while the file is the size this process left it, because re-opening a just-written file costs about 12 ms where Windows Defender is active. The log is appended without `fsync`, like the occurrence and blob files: a process crash leaves at most a torn final line, which the next writer trims, and an operating-system crash can lose the last lines, which `history` then omits although their occurrence files exist (`occurrence_matches_task_draft` reads the occurrence, not the log). Each record carries `previous_hash` and `integrity_hash`, so the log is a hash chain like the audit and telemetry chains: an edit in the middle is detected by `verify_history`. A log from before the chain starts unchained (the first new record starts the chain) and verifies only when the caller passes `accept_unchained_prefix=True`; by default an unhashed record fails, so removing every hash is not a way to rewrite the log. Like those chains, it cannot tell that its newest records were removed, or that a tail was rewritten and re-chained, without a head kept outside the run root; the run-head checkpoints do not yet include it. Only writes made through `ArtifactStore` are recorded; a file changed by anything else has no version.

---

### `tools/core/__init__.py` - public surface of the portable core tools

*25 lines · depends on: `tools/core/definitions.py`, `tools/core/services.py` · used by: `agent/task_runner.py`, `tools/registry.py` · not re-exported at the package root*

**Role in the workflow.** Re-exports `CoreToolDispatcher`, `CoreToolServices`, the search client types and `core_tool_definitions`.

---

### `tools/core/definitions.py` - typed declarations of the governed core tool set

*454 lines · depends on: `foundations/contracts.py`, `state/elastic.py` · used by: `tools/core/__init__.py` · re-exported at the package root: 1 name(s)*

**Role in the workflow.** A host opts into the core tools by copying these `ToolDefinition`s into `AgentDefinition.tools`; the model sees their names, descriptions and schemas.

**Contents**

- `core_tool_definitions() -> list[ToolDefinition]` - Returns the 18 declarations: read_file, glob, grep, write_draft, edit_draft, read_artifact, grep_artifact, diff_declared_artifacts, get_tool_result, web_fetch, render_pdf_page, web_search, sleep, ask_human_question, brief, notebook_edit, run_registered_command, request_elastic_node (an action tool that queues an exploration request; its optional `handoff` carries notes for the join that resumes the requester). · *Called by:* `agent/task_runner.py::AgentTaskRunner._builtin_definitions`
  - `core_tool_definitions.definition(name: str, description: str, schema: dict[str, Any], *, write: bool=False) -> ToolDefinition` - Builds one `ToolDefinition`: write tools are action/serial, all others exploratory/parallel-safe. · *Called by:* `base_agent/agent.py::BaseAgent.__init__`, `base_agent/agent.py::BaseAgent._accept_final_turn`, `base_agent/agent.py::BaseAgent._execute_tool_call`, `base_agent/agent.py::BaseAgent._record_executed_result` (+28 more)

---

### `tools/core/helpers.py` - private validation, HTTP and isolated-regex helpers behind the core tools

*581 lines · depends on: `foundations/hashing.py`, `foundations/text.py`, `foundations/version.py` · used by: `tools/core/services.py` · not re-exported at the package root*

**Role in the workflow.** Called only by `CoreToolDispatcher` (mostly through `asyncio.to_thread`) to implement grep, web_fetch, render_pdf_page and argument validation. Regex work runs in the standalone `regex_worker.py` script in a separate interpreter, and every fetch connects only to addresses it has validated as public.

**Contents**

- `_worker_interpreter() -> str` - The interpreter used for the regex worker: the base interpreter of a virtual environment when there is one, else `sys.executable`. · *Called within this file by:* `tools/core/helpers.py::_bounded_regex_search`
- `_bounded_regex_search(pattern: str, case_sensitive: bool, limit: int, documents: list[tuple[str, str]], timeout_seconds: float) -> dict[str, Any]` - Runs an untrusted regex in a separate interpreter (`-I -S`, the standalone `regex_worker.py`, which imports nothing from the SDK and so does not re-run the host's `__main__`), feeding the request as JSON on stdin and killing the child at the deadline; maps failures to `GREP_REGEX_TIMEOUT`, `GREP_REGEX_INVALID` and `GREP_REGEX_WORKER_FAILED` errors that carry the reason. · *Called by:* `core/services.py::CoreToolDispatcher._grep`
- `_http_fetch_hint(status_code: int) -> str` - Returns a ` Likely cause: ...` suffix for common HTTP statuses (401, 403, 404, 410, 429, 5xx) or an empty string. · *Called by:* `core/helpers.py::_fetch_pdf_bytes_with_redirects`, `core/helpers.py::_fetch_public_text`
- `_connect_pinned(addresses: tuple[str, ...], port: int, timeout: float | None, source_address: tuple[str, int] | None) -> socket.socket` - Connects to the first of the validated addresses that accepts, raising the last error (or one saying no address was available).
- **class `_PinnedHTTPConnection`** *(class; bases: http.client.HTTPConnection)* - HTTP connection that dials only `pinned_addresses`.
  - `_PinnedHTTPConnection.connect() -> None` - Uses `_connect_pinned` when addresses are pinned, else the default connect.
- **class `_PinnedHTTPSConnection`** *(class; bases: http.client.HTTPSConnection)* - HTTPS connection that dials only `pinned_addresses` and verifies TLS against the original host name.
  - `_PinnedHTTPSConnection.connect() -> None` - Connects to a pinned address, then wraps the socket with `server_hostname` set to the URL's host.
- **class `_FetchedBody`** *(dataclass)* - One fetch result: final URL, content type, charset, status, body bytes and whether the deadline cut the body short.
  - fields: `url`, `content_type`, `charset`, `status`, `body`, `deadline_reached`
- `_http_get_public(url: str, tool_name: str, *, byte_limit_for: Callable[[str], int], deadline_seconds: float) -> _FetchedBody` - Shared GET for web_fetch and render_pdf_page: for each of at most four redirect hops it validates the URL, pins the connection to the validated addresses, applies the remaining share of the total deadline, rejects non-2xx statuses with a likely-cause hint and reads the body up to the limit for its content type.
- `_read_until(response: http.client.HTTPResponse, sock: socket.socket | None, limit: int, end: float) -> tuple[bytes, bool]` - Reads the response body in slices of at most 5 s until the byte limit, the end of the body or the deadline; returns the bytes and whether the deadline was reached.
- **class `_ReadableHtml`** - An HTML parser that keeps the visible text of a page, its title and up to 40 links, and drops scripts, styles, `head`, SVG and markup; headings become `# ` lines and list items `- ` lines.
  - `_ReadableHtml.__init__(self, base_url: str) -> None` - Starts empty; links are resolved against the base URL.
  - `_ReadableHtml.handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None` - Opens a skipped region, a block break, a heading or a link.
  - `_ReadableHtml.handle_endtag(self, tag: str) -> None` - Closes them and records a finished link.
  - `_ReadableHtml.handle_data(self, data: str) -> None` - Keeps text outside skipped regions, and the title text.
  - `_ReadableHtml.text(self) -> str` - The collected text with whitespace collapsed and blank lines limited to one.
- `_readable_html(markup: str, base_url: str) -> tuple[str, str, list[dict[str, str]]]` - Title, readable text and links of one HTML document.
- `_readable_page(fetched: Any, markup: str, max_chars: int, page: int) -> dict[str, Any]` - The `web_fetch` result for an HTML page: one `max_chars` slice with `title`, `page`, `total_pages`, `next_page` and `links`; a page past the end raises an error naming how many pages there are.
- `_fetch_public_text(url: str, max_chars: int, *, page: int=1, image_cache: dict[str, tuple[str, bytes]] | None=None, pdf_bytes_cache: dict[str, bytes] | None=None, de...` - web_fetch implementation: fetches through `_http_get_public` (SSRF-checked, pinned, at most four manual redirects, no proxy, one total deadline, default 30 s), parses PDFs page by page (cached bytes) and otherwise accepts only text/html/json/xml, returning bounded content marked untrusted (with `deadline_exceeded` when the body was cut short). · *Called by:* `core/services.py::CoreToolDispatcher._web_fetch`
  - `_fetch_public_text.byte_limit_for(content_type: str) -> int` - Body limit by content type: the PDF limit, four bytes per requested character for textual types, otherwise an error rejecting the type.
- `_to_png_bytes(pil_image: Any) -> bytes | None` - Normalizes a PIL image to PNG bytes (CMYK converted to RGB); returns None if it cannot be encoded. · *Called by:* `core/helpers.py::_parse_pdf_page`, `core/helpers.py::_render_pdf_page`
- `_fetch_pdf_bytes_with_redirects(url: str, deadline_seconds: float=_DEFAULT_FETCH_DEADLINE_SECONDS) -> bytes` - Downloads a PDF (max 20 MB, <= 4 redirects, SSRF-checked, within the total deadline) for page rendering; a non-PDF content type, an oversize file or a missed deadline raises. · *Called by:* `core/helpers.py::_render_pdf_page`
  - `_fetch_pdf_bytes_with_redirects.byte_limit_for(content_type: str) -> int` - The PDF byte limit, or an error naming a non-PDF content type.
- `_render_pdf_page(url: str, page: int, scale: float, pdf_bytes_cache: dict[str, bytes] | None, image_cache: dict[str, tuple[str, bytes]] | None) -> dict[str, Any]` - Renders one PDF page with pypdfium2 at a scale of 1 to 4, stores the PNG in the image cache under a `pdf:<urlhash>:p<N>:page` ref and returns the ref and page count.
- `_parse_pdf_page(raw: bytes, url: str, page: int, max_chars: int, image_cache: dict[str, tuple[str, bytes]] | None) -> dict[str, Any]` - Extracts text with pypdf from the requested page onward until the character budget is hit, lists each page's embedded images (refs cached as PNG) and reports `pages_included`, `next_page` and truncation. Pages after the first are included only when they fit whole; when the first page alone holds more than `max_chars`, the text is cut and the result says so (`truncated`, `text_truncated`, `omitted_chars`) instead of looking complete. · *Called by:* `core/helpers.py::_fetch_public_text`
- `_is_non_public_address(address: str) -> bool` - True for any address that is not globally routable (private, loopback, link-local, reserved, shared) or multicast, also when the address embeds such an IPv4 address (IPv4-mapped, 6to4 or NAT64 forms). · *Called by:* `tools/core/helpers.py::_assert_public_http_url`
- `_assert_public_http_url(url: str, tool_name: str='web_fetch') -> list[str]` - SSRF guard: requires an absolute http(s) URL, rejects localhost names, resolves the host and rejects every non-public address; returns the validated addresses so the caller can pin the connection to them. · *Called by:* `core/helpers.py::_fetch_pdf_bytes_with_redirects`, `core/helpers.py::_fetch_public_text`
- `_read_lines(path: Path, offset: int, limit: int, max_bytes: int) -> dict[str, Any]` - Returns a window of numbered lines of a regular UTF-8 file (split on newline only) plus a truncation flag; a file over the byte limit is read line by line, so its lines can be read too.
- `_stream_lines(path: Path, offset: int, limit: int, max_bytes: int) -> tuple[list[str], bool]` - The asked lines of a large file, up to `max_bytes` in all, and whether more follow; a single asked line over the limit raises naming its number.
- `_text_within(path: Path, budget: int) -> str | None | Literal[False]` - A file's text; None when it is over the byte budget, False when it holds a NUL byte near its start or is not UTF-8. · *Called by:* `core/services.py::CoreToolDispatcher._grep_documents`
- `_required_text(arguments: dict[str, Any], key: str) -> str` - Argument must be a non-empty string. · *Called by:* `core/services.py::CoreToolDispatcher._ask_human`, `core/services.py::CoreToolDispatcher._diff`, `core/services.py::CoreToolDispatcher._dispatch`, `core/services.py::CoreToolDispatcher._edit_draft` (+9 more)
- `_text_argument(arguments: dict[str, Any], key: str) -> str` - Like `_required_text` but accepts an empty string (for content and replacement text). · *Called by:* `tools/core/services.py::CoreToolDispatcher._edit_draft`, `tools/core/services.py::CoreToolDispatcher._notebook_edit`, `tools/core/services.py::CoreToolDispatcher._write_draft`
- `_nonnegative_int(value: Any, name: str) -> int` - Argument must be a non-negative integer (not a bool). · *Called by:* `core/helpers.py::_bounded_int`, `core/services.py::CoreToolDispatcher._dispatch`
- `_bounded_int(value: Any, name: str, lower: int, upper: int) -> int` - Non-negative integer within [lower, upper]. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`, `core/services.py::CoreToolDispatcher._grep`, `core/services.py::CoreToolDispatcher._notebook_edit`, `core/services.py::CoreToolDispatcher._read_result` (+3 more)
- `_leaves_run_root(pattern: str) -> bool` - True if a glob pattern is rooted, drive-qualified or contains `..` under either the POSIX or the Windows path convention, so a Windows-style pattern is refused on every platform with the same error. · *Called by:* `core/services.py::CoreToolDispatcher._glob`
- `_bounded_float(value: Any, name: str, lower: float, upper: float) -> float` - Number within [lower, upper] (not a bool). · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`, `core/services.py::CoreToolDispatcher._render_pdf_page`
- `_strip_html(value: str) -> str` - Removes tags and unescapes entities. · *Called by:* `core/services.py::DuckDuckGoHtmlClient._search`

**Algorithms & invariants.** Every network helper names its tool in error text and appends a likely-cause hint for HTTP errors; every redirect hop is re-validated against the public-address rules (including IPv4 addresses embedded in IPv6 forms), and the connection is pinned to the validated addresses so a second DNS answer cannot redirect it. One total deadline bounds the connect, headers and body of a fetch.

*Module-level names:* `_MAX_PDF_BYTES`, `_HTTP_FETCH_STATUS_HINTS`

---

### `tools/core/regex_worker.py` - standalone regex worker run in an isolated interpreter

*38 lines · depends on: nothing in the package · used by: no other module (entry point or re-exported only) · not re-exported at the package root*

**Role in the workflow.** `_bounded_regex_search` starts this script as `python -I -S regex_worker.py` and sends one JSON request on stdin (pattern, case flag, match limit and the documents split into lines). It imports only the standard library and none of the SDK, so the child neither pays the SDK's import cost nor re-executes the host program's `__main__`, and the parent can kill it when the deadline passes.

**Contents**

- `main() -> None` - Reads the request, compiles the pattern (case-insensitive unless asked otherwise), searches every line of every document and writes one JSON result: the matches (path, 1-based line, text cut to 1,000 characters) and whether the limit stopped the search, or `{error: ...}` for an invalid pattern (the regex error text) or any other failure (`Type: message`). · *Called within this file by:* `core/regex_worker.py::<module>`
- `_emit(outcome: dict[str, object]) -> None` - Writes the outcome as JSON to stdout and flushes. · *Called within this file by:* `tools/core/regex_worker.py::main`

**Algorithms & invariants.** The pattern runs with Python's backtracking `re` engine, so a pathological pattern can run for ever; isolation in a separate process is what makes the deadline enforceable.

---

### `tools/core/services.py` - portable governed tools: dispatcher, services and web search

*634 lines · depends on: `foundations/contracts.py`, `foundations/detached.py`, `foundations/hashing.py`, `foundations/paths.py`, `foundations/text.py`, `foundations/version.py`, `memory/context_projection.py`, `tools/artifacts.py`, `tools/core/helpers.py`, `tools/policy.py` · used by: `tools/core/__init__.py` · re-exported at the package root: 4 name(s)*

**Role in the workflow.** `CoreToolDispatcher.execute(name, arguments)` is the implementation behind the core tool names. `HarnessToolExecutor` calls it after policy checks; hosts that skip the governed harness (such as the job-agent app) call it directly. Heavy work (grep scanning, web fetch, PDF render, search) runs in worker threads; small file operations run inline.

**Contents**

- **class `SearchResult`** *(dataclass)* - One web search hit: title, URL, snippet. · *Instantiated by:* `core/services.py::DuckDuckGoHtmlClient._search`
  - fields: `title`, `url`, `snippet`
- **class `WebSearchClient`** *(Protocol; bases: Protocol)* - Protocol for a pluggable search backend.
  - `WebSearchClient.search(query: str, limit: int) -> list[SearchResult]` *(async)* - Return up to `limit` results for a query.
- **class `DuckDuckGoHtmlClient`** *(class)* - Dependency-free default search client scraping DuckDuckGo's HTML endpoint; results are untrusted evidence. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._prepare_tools`, `core/services.py::CoreToolDispatcher._web_search`
  - `DuckDuckGoHtmlClient.search(query: str, limit: int) -> list[SearchResult]` *(async)* - Runs the blocking search on a detached daemon thread (`run_detached`), so cancelling the run does not wait for the request. · *Called within this file by:* `core/services.py::DuckDuckGoHtmlClient._search`
  - `DuckDuckGoHtmlClient._search(query: str, limit: int) -> list[SearchResult]` *(staticmethod)* - POSTs the query, raises a clear error when the response is a rate-limit/bot challenge (so it is not mistaken for zero results), and parses titles, URLs and snippets with regexes. · *Called by:* `core/services.py::DuckDuckGoHtmlClient.search`
- **class `CoreToolServices`** *(dataclass)* - Dependencies and limits for the dispatcher: run root, artifact store, declared output paths, journal, search client, human responder, the frozen requirement catalog (`requirements`), the run's declaration book (`decisions`), read/web/grep bounds and the PDF byte/image caches. · *Instantiated by:* `tools/registry.py::HarnessToolExecutor.__init__`
  - fields: `root`, `artifacts`, `declared_output_paths`, `result_journal`, `search_client`, `ask_human`, `requirements`, `decisions`, `max_read_bytes`, `max_web_chars`, `write_manifest`, `pdf_image_cache`, `pdf_bytes_cache`, `max_grep_files`, `max_grep_total_bytes`, `max_grep_seconds`, `max_fetch_seconds`, `read_scope`
  - `CoreToolServices.__post_init__() -> None` - Resolves the root, requires it to exist and validates that limits (including `max_fetch_seconds`) are positive and safe.
- **class `CoreToolDispatcher`** *(class)* - Executes one core tool by name; policy is applied by the caller. · *Instantiated by:* `tools/registry.py::HarnessToolExecutor.__init__`
  - `CoreToolDispatcher.__init__(services: CoreToolServices) -> None` - Stores the services.
  - `CoreToolDispatcher.execute(name: str, arguments: dict[str, Any], *, writer: dict[str, Any] | None=None) -> ToolExecutionResult` *(async)* - Runs `_dispatch` (passing on `writer`, the calling agent's fields for the manifest of what a tool writes) and wraps any exception into a failed `ToolExecutionResult` with a `CORE_TOOL_EXECUTION_FAILED` failure naming the tool and exception type.
  - `CoreToolDispatcher._dispatch(name: str, arguments: dict[str, Any], writer: dict[str, Any] | None=None) -> Any` *(async)* - Name-keyed if-chain mapping each tool name to its implementation; unknown names raise. · *Called within this file by:* `core/services.py::CoreToolDispatcher.execute`
  - `CoreToolDispatcher._manifest(writer: dict[str, Any] | None) -> dict[str, Any]` - The manifest stored with a write: the services' own `write_manifest` (run, node, task, role) overlaid by the per-call `writer` fields (agent identity, agent run id, role, tool, call id, iteration), which win. · *Called by:* `core/services.py::CoreToolDispatcher._edit_draft`, `core/services.py::CoreToolDispatcher._notebook_edit`, `core/services.py::CoreToolDispatcher._write_draft`
  - `CoreToolDispatcher._path(relative_path: str) -> Path` - Resolves a run-root-relative path, rejecting absolute, escaping and credential paths; containment is judged with `relative_to_base`. · *Called by:* `agent/retention.py::_TombstoneAppender.__init__`, `agent/retention.py::_TombstoneAppender.record`, `integrations/_utils.py::assert_sanitized_interop_value`, `tools/approvals.py::ApprovalRegistry.__init__` (+5 more)
  - `CoreToolDispatcher._read_path(relative_path: str) -> Path` - Resolves a requested path for reading and raises, quoting it, when it is SDK-internal run state or outside the read scope. · *Called within this file by:* `tools/core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._is_readable(resolved: Path) -> bool` - False for anything whose first component starts with `.agent-` (telemetry, audit, run, journal and project-state directories) or, when a read scope is set, that lies outside every allowed path; paths are compared with `relative_to_base`.
  - `CoreToolDispatcher._glob(pattern: str, limit: int) -> tuple[list[str], bool]` - Up to `limit` matching paths, sorted, and whether there are more.
  - `CoreToolDispatcher._matching_paths(pattern: str) -> Iterator[str]` - The matching paths under the root, excluding credential paths, SDK-internal `.agent-*` state and anything outside the read scope; a rooted, drive-qualified or `..` pattern is refused naming the pattern (`_leaves_run_root`), and each match is reported relative to the root (`relative_to_base`). · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`, `core/services.py::CoreToolDispatcher._grep_documents`
  - `CoreToolDispatcher._grep(arguments: dict[str, Any]) -> dict[str, Any]` *(async)* - Collects candidate files in a thread, then runs the regex search in the isolated child process. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._grep_documents(file_glob: str) -> tuple[list[tuple[str, str]], dict[str, Any]]` - Reads matching UTF-8 files within the file-count (2,000) and total byte (16 MB) limits and says what was covered: `scan_truncated`, `files_searched`, `files_not_text`, the names of files that were too large, and a note when a match may be missing. · *Called by:* `core/services.py::CoreToolDispatcher._grep`
  - `CoreToolDispatcher._write_draft(arguments: dict[str, Any], writer: dict[str, Any] | None=None) -> dict[str, Any]` - Writes a declared output path through the artifact store with the write manifest. The manifest comes from `_manifest`, so the write names the agent and call that made it. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._require_declared(path: str, label: str) -> None` - Raises naming the path and the declared output paths when a write targets a path the task did not declare.
  - `CoreToolDispatcher._edit_draft(arguments: dict[str, Any], writer: dict[str, Any] | None=None) -> dict[str, Any]` - Exact-text replacement in a declared draft (an error naming the path if the text is not found, or occurs several times without `replace_all`), re-registered as a new artifact. The new artifact's manifest comes from `_manifest`. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._diff(arguments: dict[str, Any]) -> dict[str, Any]` - Unified diff of two artifact ids. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._read_artifact(arguments: dict[str, Any]) -> dict[str, Any]` - Returns an artifact's text by id. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._grep_artifact(arguments: dict[str, Any]) -> dict[str, Any]` - Returns the line numbers in an artifact containing a literal string. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._declare_support(self, arguments: dict[str, Any]) -> dict[str, Any]` - The `declare_support` tool. It needs a frozen catalog and an artifact this node wrote. Given only an artifact id it lists the atoms, the requirements and the questions; given entries or assumptions it validates them (`validate_declaration`) and answers with how many atoms are declared, the first ten still missing and `complete` or `incomplete`. A goal given with or without entries counts as a declaration, and the answer says whether one was declared (`goal_declared`). The call and its arguments are the record of the declaration. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._declare_decision(self, arguments: dict[str, Any]) -> dict[str, Any]` - The `declare_decision` tool: validates the declaration, requires every cited handle to be in the journal and adds it to the run's book; returns the id and how many declarations are still unused. · *Called by:* `tools/core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._read_result(arguments: dict[str, Any]) -> dict[str, Any]` - Reads a journal handle and returns its JSON truncated to `max_chars` with a content hash (the way the model retrieves compacted results). · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._web_fetch(arguments: dict[str, Any]) -> dict[str, Any]` *(async)* - Validates arguments and runs `_fetch_public_text` on a detached daemon thread (`run_detached`) with the PDF caches and the services' `max_fetch_seconds` deadline. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._render_pdf_page(arguments: dict[str, Any]) -> dict[str, Any]` *(async)* - Validates arguments and runs the PDF page render on a detached daemon thread (`run_detached`). · *Called within this file by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._web_search(arguments: dict[str, Any]) -> dict[str, Any]` *(async)* - Uses the configured (or default DuckDuckGo) client and returns results marked untrusted. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._ask_human(arguments: dict[str, Any]) -> dict[str, Any]` *(async)* - Awaits the configured human responder; error if none is configured. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._notebook_edit(arguments: dict[str, Any], writer: dict[str, Any] | None=None) -> dict[str, Any]` - Replaces or appends to one cell of a declared notebook JSON (a malformed notebook raises naming the path), extending the cell list as needed, and saves it as a new artifact. The new artifact's manifest comes from `_manifest`. · *Called by:* `core/services.py::CoreToolDispatcher._dispatch`
  - `CoreToolDispatcher._load_notebook(path: str, target: Path) -> dict[str, Any]` *(staticmethod)* - Loads a notebook, or a fresh empty one when the file does not exist; invalid JSON or a non-list `cells` raises naming the path and the problem.

*Module-level names:* `HumanQuestionResponder`
- `_version_of(store: ArtifactStore, artifact_id: str, owner: dict[str, Any] | None) -> ArtifactVersion` - The latest version of an artifact id that this node's run and node wrote; raises naming the path when only another run or node wrote it, when no version has the id, or when the executor has no writer identity. · *Called by:* `core/services.py::CoreToolDispatcher._declare_support`

---

### `tools/decision_declaration.py` - what an agent declares before a consequential call

*156 lines · depends on: `foundations/contracts.py`, `tools/policy.py` · used by: `agent/task_runner.py`, `developer_tools/decision_trace.py`, `tools/core/services.py`, `tools/registry.py` · not re-exported at the package root*

**Role in the workflow.** A consequential call is preceded by a declaration of its goal, the observations relied on, the conclusion drawn, the call to be made and its expected effect. The declaration is a record the agent commits to before the effect; it is not a recording of the model's reasoning, which is not kept.

**Algorithms & invariants.** Pairing is a pure rule over order: a call fulfils the oldest unused declaration whose tool matches, whose declared arguments all equal the call's, and which names every argument an approval of the call would be bound to (none for a read, the target arguments the tool declares for a mutating call, every argument otherwise), so a declaration with no arguments is not a wildcard for its tool; a call that fulfils none is `differs` from the newest unused declaration, or `undeclared` when none is unused. Each declaration serves one call. Because the live executor and the after-the-fact checker apply the same rule, a run the executor allowed pairs the same way when checked.

**Contents**

- **class `DecisionConclusion`** *(pydantic model; bases: StrictModel)* - What the agent concluded: a `subject`, the `value` it settled on and, optionally, the id of the host check (`check`) that tests it.
  - fields: `subject`, `value`, `check`
- **class `DecisionAction`** *(pydantic model; bases: StrictModel)* - The call the agent will make: the `tool` and the `arguments` that identify its target; only the arguments given have to match.
  - fields: `tool`, `arguments`
  - `DecisionAction.is_not_a_declaration(self) -> DecisionAction` *(validator)* - Validator: a decision cannot declare a call to `declare_decision`.
- **class `DecisionExpectation`** *(pydantic model; bases: StrictModel)* - How the call is expected to end (`succeeded` or `failed`) and the id of a host check on its result.
  - fields: `status`, `check`
- **class `DecisionDeclaration`** *(pydantic model; bases: StrictModel)* - One declared decision: id, goal, the journal handles relied on (`basis`), the conclusion, the intended call, the expected effect and, when it changes an earlier conclusion, the id it revises.
  - fields: `id`, `goal`, `basis`, `conclusion`, `action`, `expect`, `revises`
  - `DecisionDeclaration.basis_is_distinct_and_revision_is_not_self(self) -> DecisionDeclaration` *(validator)* - Validator: observations are listed once and a decision does not revise itself.
- **class `PairingKind`** *(StrEnum; bases: StrEnum)* - How a call related to the declarations before it.
  - members: `MATCHED`, `DIFFERS`, `UNDECLARED`
- **class `Pairing`** *(dataclass)* - The kind and the declaration it concerned.
  - fields: `kind`, `declaration`
- **class `DeclarationBook`** *(dataclass)* - Declarations in the order made, each usable by one call. The live executor and the checker both pair calls through it.
  - fields: `declared`, `used`
  - `DeclarationBook.declare(self, declaration: DecisionDeclaration) -> None` - Adds a declaration; an id already declared raises.
  - `DeclarationBook.pair(self, tool: str, arguments: dict[str, Any]) -> Pairing` - Uses the oldest unused declaration the call fulfils (`matched`); when none does, returns the newest unused one as `differs`, or `undeclared` when there is none.
  - `DeclarationBook.unused(self) -> list[DecisionDeclaration]` - The declarations no call has used.
- `action_matches(action: DecisionAction, tool: str, arguments: dict[str, Any], side_effect: SideEffectClass, target_arguments: Sequence[str]=()) -> bool` - The tool is the declared one, every declared argument is present with the declared value and the declaration names every bound argument.
- `bound_arguments(arguments: dict[str, Any], side_effect: SideEffectClass, target_arguments: Sequence[str]=()) -> set[str]` - The arguments a declaration must name: none for a read, the declared target arguments a mutating call names, every argument otherwise.
- `unbound_arguments(action: DecisionAction, arguments: dict[str, Any], side_effect: SideEffectClass, target_arguments: Sequence[str]=()) -> list[str]` - The bound arguments the declaration leaves out, sorted; the executor names them when it refuses a call.
- `requires_declaration(side_effect: SideEffectClass, required_from: SideEffectClass | None) -> bool` - Whether a side-effect class is at or above the threshold; no threshold means none is required.
- `describe_action(tool: str, arguments: dict[str, Any]) -> str` - A short rendering of a call for messages: the tool and up to four sorted arguments. · *Called by:* `tools/registry.py::HarnessToolExecutor._without_declaration`, `developer_tools/decision_trace.py::_Walk._pair`
- `_short(value: Any, limit: int=40) -> str` - A value's representation cut to a limit. · *Called by:* `tools/decision_declaration.py::describe_action`
- **class `DecisionAssumption`** *(pydantic model; bases: StrictModel)* - A choice the request left open that the decision settles, and the question it answers: an id, the id of the open question it `resolves` and its text.
  - fields: `id`, `resolves`, `text`
  - `DecisionAssumption.alternatives_are_distinct_texts(cls, value: list[str]) -> list[str]` *(validator)* - Validator: each alternative is 1 to 2,000 characters and they are distinct.

---

### `tools/decision_signatures.py` - decisions a decider signs with their own key

*102 lines · depends on: `foundations/hashing.py`, `foundations/jcs.py`, `observability/signers.py`, `observability/telemetry_models.py`, `tools/approvals.py` · used by: `starter/agent.py`, `starter/toolbox.py`, `tools/approvals.py` · not re-exported at the package root*

**Role in the workflow.** A host that registers its approvers' keys refuses an approval from a person unless the decision carries that person's signature over exactly what was decided. A key held only by the person means the host, the agent and anyone editing the record later cannot produce the decision. Which class of decider must sign is the host's choice; a person by default. The signature is kept on the approval and its events, so `check_approvals` in the evidence profile can check it again from the ledger and a key list.

**Contents**

- `request_decision_message(request: ApprovalRequest, approved: bool, identifier: str) -> bytes` - The JCS bytes a decider signs to approve or refuse an approval request: the request's identity, capability, arguments digest, required class and rule, the answer and the decider. · *Called by:* `tools/approvals.py::ApprovalRegistry._require_signature`, `agent/evidence_profile/checks.py::check_approvals`
- `call_decision_message(tool: str, arguments: Mapping[str, Any], call_id: str, approved: bool, identifier: str, *, run_id: str) -> bytes` - The JCS bytes a decider signs to decide one tool call of one run directly, so the signature cannot be used in another run. · *Called by:* `starter/toolbox.py`
- `signed_source(message: bytes, signer: CheckpointSigner, *, authority: TelemetryAuthority=TelemetryAuthority.HUMAN, rule: str | None=None) -> DecisionSource` - A decision source whose identity is the signer's and whose signature covers a message.
- **class `ApproverKeys`** *(dataclass)* - The keys a host trusts for its deciders and which classes of decider must sign.
  - fields: `keys`, `must_sign`
  - `ApproverKeys.problem(self, source: DecisionSource | None, message: bytes) -> str | None` - None when the decision needs no signature or carries a valid one; else the sentence saying why it does not. A decision that does not say who made it is refused.

---

### `tools/delegation.py` - delegated sub-runs on isolated git worktrees

*128 lines · depends on: `tools/task_models.py`, `tools/tasks.py`, `tools/worktree_models.py`, `tools/worktrees.py` · used by: no other module (entry point or re-exported only) · re-exported at the package root: 3 name(s)*

**Role in the workflow.** Composes the task manager and worktree manager so a host can hand off a bounded sub-run (typically another `BaseAgent.run`) without its file edits colliding with the caller's.

**Contents**

- **class `DelegatedRunContext`** *(dataclass)* - What a run factory receives: its isolated worktree, if any. · *Instantiated by:* `tools/delegation.py::SubagentCoordinator.delegate.run_with_cleanup`
  - fields: `worktree`
- **class `SubagentCoordinator`** *(class)* - Starts, polls, awaits and cancels delegated runs tracked in one shared `BackgroundTaskManager`.
  - `SubagentCoordinator.__init__(tasks: BackgroundTaskManager, *, worktrees: AgentWorktreeManager | None=None) -> None` - Stores the task manager, the optional worktree manager, an id list and a per-task map of cleanup warnings.
  - `SubagentCoordinator.delegate(description: str, run_factory: DelegatedRunFactory, *, repository_path: Path | None=None, worktree_slug: str | None=None, agent_id: str | None=Non...` *(async)* - Optionally creates a worktree for `worktree_slug`, then starts the factory's coroutine as an agent-run task, removing the worktree afterwards if requested; a cleanup failure never replaces the run's own outcome and is kept as a warning. · *No in-package callers (public API, entry point, or protocol hook).*
    - `SubagentCoordinator.delegate.cleanup() -> None` *(async)* - Removes the worktree when requested; any error is recorded as a warning naming the slug and the exception.
    - `SubagentCoordinator.delegate.run_with_cleanup() -> Any` *(async)* - Runs the factory, then `cleanup`, also when the run raised; returns the run's outcome. · *Called by:* `tools/delegation.py::SubagentCoordinator.delegate`
  - `SubagentCoordinator.cleanup_warnings(task_id: str) -> list[str]` - The cleanup problems recorded for a delegated task.
  - `SubagentCoordinator.get_delegation(task_id: str) -> TaskRecord | None` - The task record for an id. · *No in-package callers (public API, entry point, or protocol hook).*
  - `SubagentCoordinator.list_delegations(*, status: TaskStatus | None=None) -> list[TaskRecord]` - Only the delegations this coordinator started, optionally filtered by status. · *No in-package callers (public API, entry point, or protocol hook).*
  - `SubagentCoordinator.await_delegation(task_id: str, *, timeout: float | None=None) -> TaskRecord` *(async)* - Waits for a delegated task to finish (with optional timeout). · *No in-package callers (public API, entry point, or protocol hook).*
  - `SubagentCoordinator.cancel_delegation(task_id: str) -> TaskRecord` *(async)* - Stops a delegated task. · *No in-package callers (public API, entry point, or protocol hook).*

*Module-level names:* `DelegatedRunFactory`

---

### `tools/delegation_receipts.py` - signed delegation receipts: authority passed on, narrowed at each hop, checked offline

*475 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `foundations/jcs.py`, `observability/keyring.py`, `observability/signed_records.py`, `observability/signers.py`, `tools/authorization_policy.py` · used by: `agent/evidence_profile/checks.py`, `agent/task_runner.py`, `developer_tools/cli.py`, `tools/registry.py` · not re-exported at the package root*

**Role in the workflow.** An organisation lets an agent act for it by signing a receipt: who the agent is, which tools, capabilities and paths it may use, how strong an action it may take, how many calls it may make, how long the receipt lasts, how many further hops are allowed and the lowest class of decider that must approve what it does. The agent may pass part of that on by signing a receipt of its own that names the one it received as its parent. A hop can only narrow. A verifier holding the keys of the organisations it trusts checks a whole chain without contacting anyone (`verify_chain`), and `DelegationGuard` holds the agent's calls to the last receipt. `TaskRunOptions.delegation` and the runner's `delegation_keys` switch it on; `nailong-agent-sdk-dev verify-delegation` checks a chain from files. The receipts are JSON signed with Ed25519 over RFC 8785, the SDK's own form, not a wire format of another system.

**Algorithms & invariants.** A receipt is valid in a chain when its signature verifies under a key the ring trusts at the time it claims (a rotated, expired or revoked key fails), it is not on the revocation list, it is in force at the time checked, and it names the digest of the receipt before it. Narrowing is checked field by field: the parent's subject is the child's signer and the parent's subject organisation the child's issuer organisation; `remaining_depth` falls by at least one and the parent must allow another hop; capabilities, tools and paths are subsets, with a path pattern inside a parent only when everything it matches is matched (a parent ending in one star covers any child with its prefix, other parents cover only an identical pattern or a wildcard-free child they match, and a child with `..` never); the side effect is no stronger; the call budget is no larger and not unlimited under a limit; the decider floor is no lower; the expiry is no later and not absent under one; the start is no earlier. A chain has at most 16 receipts. The guard re-checks every receipt's time window on each call, so a receipt that lapses during a run stops it, and counts calls against the last receipt's budget; a refused call is not counted. Its `raised` method lifts the class a call needs to the receipt's floor and never lowers it, with the receipt added to the rule id the approval records. A receipt that crosses organisations can carry a floor of H to put a person behind every consequential call from beyond the boundary. The accepted chain is written to the ledger (`delegation.chain-accepted`), and `verify-run-evidence` rechecks it with the key ring in `delegation_keyring_file` and the run's journaled calls against the last receipt (`delegation-chain`).

**Contents**

- `DELEGATION_SCHEMA_VERSION` is `agent-sdk-delegation-receipt-v1`; `DELEGATION_ACCEPTED_EVENT` is `delegation.chain-accepted`; `MAX_CHAIN_LENGTH` is 16.
- **class `DelegationScope`** *(pydantic model; bases: StrictModel)* - What a receipt allows: capabilities, tools and path patterns (None for no limit), the strongest side effect and the most calls. · *Instantiated by:* `tools/delegation_receipts.py::issue_receipt`
  - fields: `capabilities`, `tools`, `paths`, `max_side_effect`, `max_calls`
- **class `DelegationReceipt`** *(pydantic model; bases: StrictModel)* - One signed statement: the issuer organisation, the subject and its organisation, the parent's digest, the scope, the decider floor, the remaining depth, the not-before and expiry, the issue time, a nonce and the signer and signature. · *Instantiated by:* `tools/delegation_receipts.py::issue_receipt`, `agent/task_runner.py::TaskRunOptions`
  - fields: `schema_version`, `issuer_org`, `subject`, `subject_org`, `parent_sha256`, `scope`, `floor`, `remaining_depth`, `not_before_utc`, `expires_at_utc`, `issued_at_utc`, `nonce`, `signer_id`, `signature`
  - `DelegationReceipt.times_are_times(self) -> DelegationReceipt` *(validator)* - Validator: each time is a timestamp with a UTC offset.
  - `DelegationReceipt.issuer(self) -> str | None` *(property)* - The signer, which is the issuer's identity.
  - `DelegationReceipt.digest(self) -> str` *(property)* - The canonical hash of every field but the signature; what a child names as its parent.
  - `DelegationReceipt.signed_message(self) -> bytes` - The bytes a signature covers, in RFC 8785 form.
  - `DelegationReceipt.signed_by(self, signer: CheckpointSigner) -> DelegationReceipt` - A copy that names the signer and carries its signature.
- `issue_receipt(signer: CheckpointSigner, *, issuer_org: str, subject: str, subject_org: str, scope: DelegationScope, parent: DelegationReceipt | None=None, floor: Floor='D', remaining_depth: int=0, not_before_utc: str | None=None, expires_at_utc: str | None=None, now: datetime | None=None, nonce: str | None=None) -> DelegationReceipt` - Signs a receipt; one that names a parent and does not narrow it raises `ValueError` listing each way.
- `attenuation_problems(parent: DelegationReceipt, child: DelegationReceipt) -> list[str]` - Every way a receipt fails to sit inside its parent, each specific.
- `_scope_problems(parent: DelegationScope, child: DelegationScope) -> list[str]` - The scope fields that are wider than the parent's.
- `_window_problems(parent: DelegationReceipt, child: DelegationReceipt) -> list[str]` - An expiry later than, or a start earlier than, the parent's.
- **class `ChainVerdict`** *(pydantic model; bases: StrictModel)* - Whether a chain holds, every problem, its length, the last receipt's subject and digest, the organisation boundaries crossed, its floor and its scope. · *Instantiated by:* `tools/delegation_receipts.py::verify_chain`
  - fields: `ok`, `problems`, `length`, `leaf_subject`, `leaf_sha256`, `cross_org_hops`, `floor`, `scope`
- `verify_chain(chain: Sequence[DelegationReceipt], keys: KeyRing, *, at: datetime | None=None, revoked: Collection[str]=()) -> ChainVerdict` - Checks a chain from the root receipt to the one the agent holds, offline: signatures through the shared signature check, revocation, time windows, links and narrowing, naming the receipt each problem is in.
- `_in_force(receipt: DelegationReceipt, moment: datetime) -> list[str]` - Whether the receipt has started and not expired at that moment.
- **class `DelegationGuard`** *(class)* - Holds an agent to the last receipt of a verified chain and counts the calls it makes; a chain that did not verify raises `ValueError`. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._delegation_guard`
  - `DelegationGuard.__init__(self, chain: Sequence[DelegationReceipt], verdict: ChainVerdict) -> None` - Binds a verified chain.
  - `DelegationGuard.leaf(self) -> DelegationReceipt` *(property)* - The last receipt.
  - `DelegationGuard.verdict(self) -> ChainVerdict` *(property)* - The verdict the guard was built from.
  - `DelegationGuard.chain(self) -> list[DelegationReceipt]` *(property)* - The receipts.
  - `DelegationGuard.calls(self) -> int` *(property)* - Calls admitted so far.
  - `DelegationGuard.admit(self, *, tool: str, capability: str, side_effect: str, paths: Sequence[str], paths_known: bool, now: datetime | None=None) -> str | None` - None when the call is inside the last receipt and every receipt is in force, and the call is counted; else the sentence saying why not.
  - `DelegationGuard.raised(self, required: Requirement | None, side_effect: str) -> Requirement | None` - The requirement lifted to the receipt's floor for a call that is not read-only, with the receipt in the rule id; unchanged when already at or above it.
- `scope_problem(scope: DelegationScope, tool: str, capability: str, side_effect: str, paths: Sequence[str], paths_known: bool) -> str | None` - Why a call is outside a scope, or None; the rule the guard and the offline check share.
- `_within(child: str, parents: Sequence[str]) -> bool` - Whether everything a child path pattern can match is matched by some parent pattern.
- `_normal(path: str) -> str | None` - The path with `/` separators and no `.` or `..` segments; None when absolute or climbing out.
- `_moment(value: str | None) -> datetime | None` - The timestamp, or None when absent, not one or without a UTC offset.
- `_short(value: str | None) -> str` - The first 12 characters of a digest, or `none`.
- **class `AcceptedChain`** *(frozen dataclass)* - A chain the runner accepted for a run: the receipts, the last one's digest and the boundaries crossed. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._delegation_guard`
  - fields: `receipts`, `leaf_sha256`, `cross_org_hops`
  - `AcceptedChain.payload(self) -> dict[str, Any]` - The ledger event payload.

---

### `tools/elastic_requests.py` - agent-side queue and tool executor for elastic spawn requests

*164 lines · depends on: `foundations/contracts.py`, `state/elastic.py`, `state/graph_models.py`, `tools/tools.py` · used by: `agent/graph_agent_executor.py` · re-exported at the package root: 3 name(s)*

**Role in the workflow.** How an agent asks for exploration. The `request_elastic_node` tool (declared in `core_tool_definitions`, granted to a profile through the `graph.elastic.request` capability) never touches the graph: it queues a typed request that `GraphAgentExecutor` attaches to the node's result when the run completes, so the controller, not the agent, decides what runs.

**Contents**

- **class `ElasticRequestRejected`** *(exception; bases: Exception)* - Raised by the queue with the refusal code and the message naming the numbers. · *Instantiated by:* `tools/elastic_requests.py::ElasticRequestBuffer.add`
  - `ElasticRequestRejected.__init__(problem: ElasticProblem) -> None` - Keeps the code and uses the problem's message.
- **class `ElasticRequestBuffer`** *(class)* - One node run's queue of elastic requests. `add` applies the same admission rules as the scheduler (duplicate id, visible dependencies, narrowing routing references, a per-task limit of 32) and checks the capacity the node was handed, counting the join each batch adds. With a reservation from the scheduler the check also counts what tasks running at the same time have queued, first come, first served. It refuses overflow unless the binding escalates it, and always refuses a request that no capacity grant could admit (a ceiling). The scheduler stays the authority at commit. · *Instantiated by:* `agent/graph_agent_executor.py::GraphAgentExecutor.execute`
  - `ElasticRequestBuffer.__init__(node: GraphNode, capacity: ElasticCapacity | None, visible_dependencies: Collection[str], *, limit: int=MAX_ELASTIC_REQUESTS_PER_RESULT, escalate_...` - Takes the node, the capacity from its execution context (None skips the capacity check), the dependencies it can see, the per-task limit, the escalate-overflow flag and the optional reservation handle.
  - `ElasticRequestBuffer.requests() -> list[ElasticSpawnRequest]` *(property)* - Property: a copy of the queued requests, in the order they were made. · *Called by:* `agent/graph_agent_executor.py::GraphAgentExecutor.execute`, `mcp/run_tools.py::register_run_tools.list_run_approvals`, `state/graph.py::StateGraph._apply_spawn_requests`, `state/graph.py::StateGraph._filtered_shared_state_for` (+3 more)
  - `ElasticRequestBuffer.add(request: ElasticSpawnRequest) -> dict[str, Any]` - Queues one request and returns the receipt (request id, queued count, child depth, nodes remaining after the queue, whether a capacity decision will be needed and when it will run), or raises `ElasticRequestRejected` naming the code and numbers. With a reservation the whole queue is reserved first; an escalated overflow gives the hold back, because that batch waits for a controller decision. A request whose `handoff` would bring the queue's handoffs past 8,000 characters is refused with `ELASTIC_HANDOFF_LIMIT_REACHED`, naming the lengths.
  - `ElasticRequestBuffer._remaining_after_queue() -> int | None` - Elastic nodes still free after this queue: the reservation's unreserved count, else the capacity's remaining nodes less the queued requests and the join; None without either. · *Called by:* `tools/elastic_requests.py::ElasticRequestBuffer.add`
  - `ElasticRequestBuffer._overflow(requested: int) -> ElasticProblem | None` - The problem with queueing `requested` requests, or None: asked of the reservation when there is one (which holds the capacity on success), otherwise checked against the capacity the node was handed. · *Called by:* `tools/elastic_requests.py::ElasticRequestBuffer.add`
- **class `ElasticRequestToolExecutor`** *(class)* - Tool executor that serves `request_elastic_node` from the queue and passes every other tool to the wrapped executor (or fails naming the tool when there is none). · *Instantiated by:* `agent/graph_agent_executor.py::GraphAgentExecutor.execute`
  - `ElasticRequestToolExecutor.__init__(inner: ToolExecutor | None, buffer: ElasticRequestBuffer) -> None` - Stores the wrapped executor and the queue.
  - `ElasticRequestToolExecutor.execute(tool: ToolDefinition, context: ToolInvocationContext) -> ToolExecutionResult` *(async)* - For `request_elastic_node`: validates the arguments into an `ElasticSpawnRequest` (failure `ELASTIC_REQUEST_INVALID` naming each field) and queues it (failure with the refusal code); success returns the receipt.
  - `ElasticRequestToolExecutor.enforces_authorization() -> bool` *(property)* - True when there is no inner executor (the request tool alone changes nothing) or the inner one enforces authorization, so wrapping an executor does not hide whether it is governed.

---

### `tools/process_freeze.py` - freeze and thaw running commands in place

*187 lines · depends on: `foundations/errors.py` · used by: `tools/supervisor.py` · not re-exported at the package root*

**Role in the workflow.** A pause that restarts nothing. A frozen command keeps its memory, open files and position. POSIX sends `SIGSTOP`/`SIGCONT` to the command's process group; Windows suspends every process of its tree with `NtSuspendProcess` (an undocumented but long-stable call) and resumes them with `NtResumeProcess`, rolling back any it had already suspended if one fails. The supervisor registers each foreground command here and does not count frozen time against its time limit; a caller may register a background command (`foreground=False`), which `freeze()` leaves alone unless it is named. Cancelling or killing a frozen command thaws it first, because a stopped POSIX group does not act on `SIGTERM`.

**Contents**

- **class `FrozenCommand`** *(dataclass)* - One registered command: its pid, label, whether it is a foreground command, whether it is frozen and the pids suspended on Windows.
- **class `CommandFreezer`** *(class)* - The registry and the freeze/thaw operations, safe to call from another thread.
  - `CommandFreezer.__init__() -> None` - Creates the empty registry and its lock.
  - `CommandFreezer.register(pid: int, label: str, *, foreground: bool) -> FrozenCommand` - Adds a running command.
  - `CommandFreezer.unregister(pid: int) -> None` - Removes a command that ended.
  - `CommandFreezer.entries() -> list[FrozenCommand]` - Every registered command.
  - `CommandFreezer.freeze(*, foreground_only: bool=True, label: str | None=None) -> list[str]` - Freezes foreground commands, or the one named `label`; returns the labels frozen.
  - `CommandFreezer.thaw_pid(pid: int) -> None` - Thaws one command by pid if it is frozen.
  - `CommandFreezer.thaw(*, label: str | None=None) -> list[str]` - Thaws every frozen command, or the one named; returns the labels thawed.
- `_suspend(entry: FrozenCommand) -> None` - `killpg(SIGSTOP)` on POSIX; on Windows suspends the tree and keeps the pids for the thaw.
- `_resume(entry: FrozenCommand) -> None` - `killpg(SIGCONT)` on POSIX; resumes the recorded Windows pids.
- `_failure(action: str, label: str, error: BaseException) -> AgentSdkError` - The `COMMAND_FREEZE_FAILED` error naming the command, the action and the cause.
- `_windows_tree(root: int) -> list[int]` - The pids of a process and its descendants, read from a toolhelp snapshot.
  - **class `_windows_tree.ProcessEntry`** *(ctypes structure)* - The Windows `PROCESSENTRY32` record read from the process snapshot (pid, parent pid, executable name).
- `_windows_call(function: str, pid: int, label: str) -> None` - Opens the process with suspend/resume rights and calls the named ntdll function, raising on any failure.

### `tools/os_sandbox.py` - sandbox backends built on the operating system's own tools: bubblewrap and Seatbelt

*188 lines · depends on: `foundations/contracts.py`, `tools/sandbox.py`, `tools/sandbox_models.py`, `tools/supervisor.py` · used by: tests · not re-exported at the package root*

**Role in the workflow.** `BubblewrapSandbox` (Linux) and `SeatbeltSandbox` (macOS) wrap a registered command template in the OS tool and run it through the same `ProcessSupervisor` as every other backend, so timeouts, output caps and process-tree termination are unchanged. They run in the directory they are given (the project), then limit what the command can reach: the filesystem is read-only except that directory and any `extra_writable` paths, the home directory is hidden (re-open a toolchain with `extra_read_only`), and the network is off unless `network` is set. Bubblewrap also unshares the process, IPC and host-name namespaces and clears the environment; it adds no seccomp filter. The Seatbelt profile is `(deny default)` with the reads, process rules and temp-directory writes a normal command needs. Neither is a complete jail: the command still has the user's rights over what is left open, and the Seatbelt tool is deprecated by Apple. These backends have been tested here only through unit tests of the command line and profile; the tests marked `os_sandbox` exercise a real sandbox and skip elsewhere. `default_os_sandbox()` picks the right one for the platform or returns none (Windows has no equivalent; use Docker).

**Contents**

- **class `OsSandboxUnavailableError`** - Raised when the OS tool is missing or the platform is wrong; the message names the binary or the platform.
- **class `OsSandboxOptions`** - What a command may reach: `network` (off), `hide_paths` (the home directory), `extra_read_only` and `extra_writable` absolute paths.
- **class `BubblewrapSandbox`** - Runs a template under `bwrap` on Linux.
  - `BubblewrapSandbox.__init__(self, options: OsSandboxOptions | None=None, *, bwrap_binary: str='bwrap') -> None` - Takes the options and the binary name.
  - `BubblewrapSandbox.available(bwrap_binary: str='bwrap') -> bool` - True on Linux when the binary is on PATH.
  - `BubblewrapSandbox.run(self, template: CommandTemplate, *, cwd: Path, environment: EnvironmentPolicy | None=None) -> ProcessExecutionRecord` - Resolves the binary, builds the argument list and runs it through the supervisor with the environment policy resolved to a plain mapping.
- **class `SeatbeltSandbox`** - Runs a template under `sandbox-exec` on macOS.
  - `SeatbeltSandbox.__init__(self, options: OsSandboxOptions | None=None, *, sandbox_binary: str='sandbox-exec') -> None` - Takes the options and the binary name.
  - `SeatbeltSandbox.available(sandbox_binary: str='sandbox-exec') -> bool` - True on macOS when the binary is on PATH.
  - `SeatbeltSandbox.run(self, template: CommandTemplate, *, cwd: Path, environment: EnvironmentPolicy | None=None) -> ProcessExecutionRecord` - Builds the profile for the working directory and runs the wrapped command through the supervisor.
- `default_os_sandbox(options: OsSandboxOptions | None=None) -> SandboxBackend | None` - A bubblewrap backend on Linux or a Seatbelt backend on macOS when the tool is present, otherwise none.
- `bubblewrap_argv(binary: str, options: OsSandboxOptions, template: CommandTemplate, cwd: Path, environment: dict[str, str]) -> list[str]` - The `bwrap` argument list: new session and namespaces, the root read-only, hidden paths covered by empty directories, device, process and temp mounts, the read-only and writable paths, the working directory, a cleared environment with `HOME` defaulting to `/tmp`, then `--` and the command. Order matters: hidden paths are covered before the project is bound back in.
- `seatbelt_profile(options: OsSandboxOptions, cwd: Path) -> str` - The Seatbelt profile text: deny by default, then the allowances, reads everywhere, writes to the project and temp directories, denials for hidden paths, then re-allowances for toolchain paths and a project inside a hidden directory (later rules win).
- `_inside_any(project: str, hidden: list[str]) -> bool` - True when the project is one of the hidden paths or below one.
- `_execute(template: CommandTemplate, argv: list[str], cwd: Path, environment: dict[str, str]) -> ProcessExecutionRecord` - Runs the wrapped template through a supervisor and returns its record.
- `_absolute(path: str) -> str` - Returns an absolute path unchanged; a relative path or one with a NUL byte raises `ValueError`.
- `_sbpl(path: str) -> str` - Quotes a path as a Seatbelt string, escaping backslashes and quotes; control characters raise `ValueError`.

---

### `tools/authorization_policy.py` - which class of decider a consequential call needs

*234 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `foundations/identifiers.py`, `observability/telemetry_models.py` · used by: `agent/task_runner.py`, `tools/approvals.py`, `tools/authorization.py`, `tools/registry.py` · not re-exported at the package root*

**Role in the workflow.** Without a policy, an approval only has to exist and match the call. With one, each non-read-only call has a required class of decider, and the approval must come from that class or a higher one. The host's service policy and a run's own policy combine as a floor. A model's advice can raise a requirement and never lower it, the same rule the SDK applies to routing advice.

**Algorithms & invariants.** Rules are tried in order and the first whose conditions all hold names the class and the rule id; a call no rule matches, or one whose feature is missing, needs the default class, which is `H` unless the policy says otherwise. Read-only calls are not subject to the policy, since they need no approval. Enforcement is at two places: the authorizer refuses an approval that falls short, and the registry refuses to record an approval from a class below the request's requirement. Rejecting is always allowed.

**Contents**

- **class `DeciderClass`** *(StrEnum; bases: StrEnum)* - The class of whoever decides: `D` a deterministic check, `M` a model's judgement, `H` a person, ranked in that order.
  - members: `D`, `M`, `H`
  - `DeciderClass.rank(self) -> int` *(property)* - 0 for `D`, 1 for `M`, 2 for `H`.
- `class_of(authority: TelemetryAuthority | str | None) -> DeciderClass` - The class a recorded authority counts as: a person is `H`, a model-mediated authority `M`, and anything else, including no recorded authority, `D`.
- **class `PolicyRule`** *(pydantic model; bases: StrictModel)* - One rule: an id, the weakest class that may approve (`required`), a description and `when`, conditions that must all hold. A condition names a built-in feature (`tool`, `capability`, `side_effect`, `path`), an argument (`arg:<name>`) or a feature the host derives (`x:<name>`), and a string or a list of alternatives; `path` is matched as a glob.
  - fields: `id`, `required`, `description`, `when`
  - `PolicyRule.conditions_name_known_features(self) -> PolicyRule` *(validator)* - Validator: every condition names a feature and has a non-empty value; the error lists the valid features.
- **class `AuthorizationPolicy`** *(pydantic model; bases: StrictModel)* - Ordered rules and the class that applies when none matches (`default_required`, `H` unless set, under `default_rule_id`). The first matching rule wins.
  - fields: `policy_id`, `version`, `rules`, `default_required`, `default_rule_id`
  - `AuthorizationPolicy.rule_ids_are_distinct(self) -> AuthorizationPolicy` *(validator)* - Validator: rule ids are distinct and the default rule id is not one of them.
  - `AuthorizationPolicy.digest(self) -> str` *(property)* - The canonical hash of the policy, which a run records.
  - `AuthorizationPolicy.load(cls, path: Path) -> AuthorizationPolicy` *(classmethod)* - Reads a policy from a JSON file; an invalid file raises naming it.
- **class `CallFeatures`** *(dataclass)* - What the rules can see of one call: tool, capability, side-effect class, requested paths and arguments.
  - fields: `tool`, `capability`, `side_effect`, `paths`, `arguments`
  - `CallFeatures.unresolved_arguments(self) -> frozenset[str]` - The `arg:<name>` features of arguments present but too large or structured to compare, which the rules treat as unknown rather than absent.
  - `CallFeatures.mapping(self) -> dict[str, Any]` - The features as a mapping: the built-ins, the paths with slashes, and each scalar argument of at most 200 characters as `arg:<name>`.
- **class `Requirement`** *(dataclass)* - The class a call needs, the rule that required it, the policy it came from, whether advice raised it, and `unresolved`: the unknown features of the possibly matching rules that raised it.
  - fields: `cls`, `rule_id`, `policy_id`, `advised`
- **class `EffectivePolicy`** *(class)* - The policies in force for a run, combined as a floor: the class a call needs is the highest any policy asks for, so a run policy can raise what the service policy requires and never lower it.
  - `EffectivePolicy.__init__(self, policies: Sequence[AuthorizationPolicy], *, derive: Deriver | None=None) -> None` - Keeps the policies and an optional host function that derives more features (`x:<name>`); none raises.
  - `EffectivePolicy.of(cls, *policies: AuthorizationPolicy | None, derive: Deriver | None=None) -> EffectivePolicy | None` *(classmethod)* - The combination of the policies that are not None, or None when there are none.
  - `EffectivePolicy.policies(self) -> list[AuthorizationPolicy]` *(property)* - A copy of the policies in order.
  - `EffectivePolicy.required_for(self, call: CallFeatures, *, advice: DeciderClass | None=None) -> Requirement` - The first match of each policy, the highest class among them (the first named on a tie), raised by `advice` when it is higher. Advice never lowers the class.
- `_first_match(policy: AuthorizationPolicy, features: Mapping[str, Any], unknown: frozenset[str]) -> Requirement` - The first rule of a policy whose conditions all hold, else its default, raised to the highest class of the possibly matching rules before it (rules that hold on every known feature and depend on an unknown one). The class is therefore never below what the policy asks for any value of the unknown features. · *Called by:* `tools/authorization_policy.py::EffectivePolicy.required_for`
- `_holds(key: str, expected: str | list[str], features: Mapping[str, Any], unknown: frozenset[str]) -> bool | None` - Whether one condition holds: None for an unknown feature (a derived feature the deriver left `None` or did not supply, an argument too large or structured to compare), False for an absent argument; `path` matches any requested path against any glob; other features are compared as text. · *Called by:* `tools/authorization_policy.py::_first_match`
- `shortfall(required: Requirement, decider: TelemetryAuthority | str | None, decider_name: str | None) -> str | None` - A sentence naming the rule, the policy and the two classes when a decision is below the requirement, else None.
  - `EffectivePolicy.failed_checks(self, required: Requirement, call: CallFeatures) -> list[str]` - A sentence for each check the requirement names that is not registered, raises or fails; an empty list when every one passes.
- `_extras(rules: Sequence[PolicyRule]) -> dict[str, Any]` - What matching rules add to a requirement: the union of their checks in first-seen order, the intersection of their approver lists and whether any binds the content.
- `_intersection(lists: Sequence[tuple[str, ...]]) -> tuple[str, ...] | None` - The names present in every list, in the order of the first; None when there are no lists.
- `_combined(found: Sequence[Requirement]) -> Requirement` - One requirement from several: the highest class, the union of the checks, the intersection of the approver lists and content binding if any asks for it.
- **class `Advice`** *(frozen dataclass)* - A class an advisor says a call needs and a short tag naming why. `EffectivePolicy` raises the requirement to it, never lowers it, and adds the tag to the rule id. · *Instantiated by:* `tools/escalation.py::EscalationScorer.advise`
  - fields: `cls`, `tag`

---

### `tools/escalation.py` - decide which calls a person must look at, so that the prompts that remain are worth reading

*252 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `tools/authorization_policy.py` · used by: `agent/task_runner.py` · not re-exported at the package root*

**Role in the workflow.** The authorization policy says which class of decider a call needs. This scorer is an advisor for `EffectivePolicy` that can only raise that class: it never lowers it, so a policy that asks for a person still does. It raises from what the call is: its side effect, whether its target is unknown or a wildcard, whether it is unlike anything already approved, how many of its arguments could not be compared and, if the host can measure it, how much the model's choice of arguments varies when the decision is sampled again. A call that crosses a condition the host named (`forced`) goes to a person whatever its score. A share of calls that would not have been escalated is sent to a person too, to keep an estimate of how often cheaper deciders are wrong. A budget of prompts per session separates what to show now from what to hold for a batch. `TaskRunOptions.escalation_policy` switches it on; every weight and threshold is the host's.

**Algorithms & invariants.** The score is the side effect's weight plus the weights of each unknown path, each unresolved argument, a wildcard target, a novel kind of call and the measured variance (clamped to 0..1). It maps to D below `model_at`, M below `human_at` and H from there; a forced condition sets H. The audit choice is a hash of the seed and the call id, so it is reproducible and `audited_call` can check a recorded one. A novel kind of call is a tool with a set of directories not yet recorded with `record_approved`. The delivery of a call is decided once: a scored escalation after the budget is spent is `batch`, a forced one is always `now`. The reason of the first escalation is added to the rule id the approval records (`<rule>+escalated:<reason>`), so the record says why a person was asked.

**Contents**

- `ESCALATION_SCHEMA_VERSION` is `agent-sdk-escalation-policy-v1`; `SIDE_EFFECTS` names the four side-effect classes a policy must weight.
- **class `EscalationPolicy`** *(pydantic model; bases: StrictModel)* - The weights, thresholds, forced conditions, audit rate and seed, and an optional prompt budget; none has a default value. · *Instantiated by:* `agent/task_runner.py::TaskRunOptions`
  - fields: `schema_version`, `policy_id`, `side_effect_weights`, `unknown_path_weight`, `unresolved_argument_weight`, `wildcard_weight`, `novelty_weight`, `variance_weight`, `model_at`, `human_at`, `forced`, `audit_rate`, `seed`, `human_budget`
  - `EscalationPolicy.weights_name_every_side_effect_and_thresholds_are_ordered(self) -> EscalationPolicy` *(validator)* - Validator: the weights name exactly the four side-effect classes and none is negative, and `human_at` is not below `model_at`.
  - `EscalationPolicy.digest(self) -> str` *(property)* - The canonical hash of the policy.
- **class `EscalationReading`** *(frozen dataclass)* - What the scorer made of one call: the call id and tool, the score, the class, every reason, whether it was forced or audited and the delivery. · *Instantiated by:* `tools/escalation.py::EscalationScorer.read`
  - fields: `call_id`, `tool`, `score`, `cls`, `reasons`, `forced`, `audited`, `delivery`
- **class `EscalationScorer`** *(class)* - The advisor: scores calls, keeps the history of approved kinds and the prompt count. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner.run`
  - `EscalationScorer.__init__(self, policy: EscalationPolicy, *, variance: Callable[[CallFeatures], float | None] | None=None, history: Iterable[str]=()) -> None` - Binds the policy, an optional variance measure and the novelty keys already approved.
  - `EscalationScorer.policy(self) -> EscalationPolicy` *(property)* - The policy.
  - `EscalationScorer.prompts_shown(self) -> int` *(property)* - Escalations to a person delivered now so far.
  - `EscalationScorer.advise(self, call: CallFeatures) -> Advice | None` - The class to raise a call to and why, or None when the cheap decider stands; the hook `EffectivePolicy` calls.
  - `EscalationScorer.read(self, call: CallFeatures) -> EscalationReading | None` - Scores one call; None for a read-only call.
  - `EscalationScorer.record_approved(self, call: CallFeatures) -> None` - Marks this kind of call as approved, so it stops looking new.
  - `EscalationScorer._forced(self, call: CallFeatures, novel: bool, unresolved: bool) -> list[str]` - The forced conditions the call meets.
  - `EscalationScorer._audited(self, call_id: str) -> bool` - Whether the seeded hash of the call id falls in the audit share.
  - `EscalationScorer._deliver(self, call_id: str, cls: DeciderClass, forced: bool) -> Delivery` - `now` or `batch`, decided once per call: only a scored escalation past the budget is held.
- `audited_call(policy: EscalationPolicy, call_id: str) -> bool` - Whether a call id is in the audit sample, for checking a recorded escalation.
- `novelty_key(call: CallFeatures) -> str` - The kind of call: the tool and the directories it touches.
- `_has_wildcard(path: str) -> bool` - Whether a path contains `*`, `?` or `[`.

---

### `tools/path_patterns.py` - path patterns whose star stays inside one folder

**Role in the workflow.** Approval plans match a call's paths with it, so `src/*` covers only the files directly in `src`, and `src/**` everything below.

**Contents**

- `path_matches(path: str, pattern: str) -> bool` - Whether a `/`-separated path matches; `*` and `?` stay inside one folder and only a `**` part crosses folders. · *Called by:* `tools/approval_plan.py::_covers`
- `_matches(path: Sequence[str], pattern: Sequence[str]) -> bool` - Walks the pattern part by part, keeping the positions in the path that can be reached.

### `tools/policy.py` - deny-by-default capability policy

*201 lines · depends on: `foundations/contracts.py`, `foundations/paths.py`, `tools/approvals.py` · used by: `agent/orchestrator/models.py`, `agent/task_files.py`, `agent/task_runner.py`, `mcp/client_bridge.py`, `tools/core/services.py`, `tools/registry.py` · re-exported at the package root: 3 name(s)*

**Role in the workflow.** `CapabilityToolAuthorizer` (which calls `CapabilityPolicy.evaluate`) is asked before every governed tool call, by `BaseAgent` when it holds the authorizer and by `HarnessToolExecutor` otherwise, and the call is run, blocked, or an approval is requested based on the answer.

**Contents**

- `sensitive_pattern_for(path: Path | str) -> str | None` - The first built-in credential pattern that matches a path (compared case-insensitively on the forward-slash form, also with a trailing slash so a whole directory such as `.ssh` is caught), or None. The policy, the core read tools and the task file reader share it. · *Called by:* `agent/task_files.py::_entry`, `agent/task_files.py::_target`, `core/services.py::CoreToolDispatcher._glob`, `core/services.py::CoreToolDispatcher._path` (+1 more)
- `side_effect_key(side_effect: str) -> str` - The spelling receipts and escalation policies use for a side-effect class (`read_only`), whichever spelling is given. · *Called by:* `tools/delegation_receipts.py`, `tools/escalation.py`
- **class `SideEffectClass`** *(enum; bases: StrEnum)* - read-only, mutating, process or destructive.
  - members: `READ_ONLY`, `MUTATING`, `PROCESS`, `DESTRUCTIVE`
- **class `CapabilityGrant`** *(pydantic model; bases: StrictModel)* - What one role may do: capability names and the paths it may touch. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._prepare_tools`
  - fields: `role`, `capabilities`, `allowed_paths`
- **class `PolicyDecision`** *(pydantic model; bases: StrictModel)* - Allowed or not, with the reason, whether approval is required and the request if any. · *Instantiated by:* `tools/policy.py::CapabilityPolicy.evaluate`
  - fields: `allowed`, `reason`, `approval_required`, `approval_request`
- **class `CapabilityPolicy`** *(class)* - Checks sensitive paths, role grant, path containment and typed approval state in that order. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._prepare_tools`
  - `CapabilityPolicy.__init__(grants: list[CapabilityGrant]) -> None` - Indexes grants by role.
  - `CapabilityPolicy.read_scope(role: str) -> tuple[str, ...]` - The paths a role may read: its grant's `allowed_paths` when the grant holds `filesystem.read`, otherwise none. · *Called by:* `tools/registry.py::HarnessToolExecutor.__init__`
  - `CapabilityPolicy.evaluate(*, role: str, capability: str, side_effect: SideEffectClass, run_root: Path, requested_paths: list[str]=(), approval: ApprovalRequest | None=None, arguments_digest: str | None=None)...` - Order: deny built-in credential paths (no grant can override) -> role must hold the capability -> every requested path must be inside the grant's allowed paths -> read-only is allowed; anything else needs a matching, approved typed approval (missing, pending, rejected, revoked and consumed each have their own reason; an approval bound to other arguments than `arguments_digest` is refused with `approval_required` so a new one is filed).
  - `CapabilityPolicy._sensitive_pattern_match(requested_path: str, run_root: Path) -> str | None` *(staticmethod)* - Resolves a requested path against the run root and returns `sensitive_pattern_for` of it. · *Called by:* `tools/policy.py::CapabilityPolicy.evaluate`
  - `CapabilityPolicy._path_is_allowed(requested_path: str, allowed_paths: list[str], run_root: Path) -> bool` *(staticmethod)* - True if the resolved path stays under the run root and under at least one allowed path (empty list means nothing is allowed); both tests use `relative_to_base`. · *Called by:* `tools/policy.py::CapabilityPolicy.evaluate`

**Algorithms & invariants.** `SENSITIVE_PATH_PATTERNS` (ssh keys, aws, gcloud, azure, gnupg, docker, kube, netrc, `.env*`, `.npmrc`, `.pypirc`, `.git-credentials`, `.pgpass`, `*.pem`, `*.p12`, `*.pfx`, private keys) is matched case-insensitively and checked before any grant is consulted.

*Module-level names:* `SENSITIVE_PATH_PATTERNS`

---

### `tools/registry.py` - capability-bound harness tool registry and its BaseAgent executor

*438 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `foundations/identifiers.py`, `memory/context_projection.py`, `state/elastic.py`, `state/planning.py`, `tools/approvals.py`, `tools/artifacts.py`, `tools/core/__init__.py`, `tools/policy.py`, `tools/supervisor.py`, `tools/tools.py` · used by: `agent/orchestrator/orchestrator.py`, `agent/task_runner.py`, `mcp/client_bridge.py` · re-exported at the package root: 5 name(s)*

**Role in the workflow.** The governed `ToolExecutor`: `BaseAgent` hands it every tool call; it applies policy and approvals, then runs a host handler, a core tool, a registered process command or a built-in spec/artifact reader. The registry is closed: no generic shell and no dynamically named tool.

**Contents**

- **class `HarnessExecutionContext`** *(dataclass)* - Non-prompt state for one scheduled node: run/node/role, plan task, run root, artifact store, policy, approvals, supervisor, spec snapshots, declared outputs, approval ids, `requirements` (the frozen catalog the agent declares support against), `bind_approvals_to_arguments` (file a digest-bound request per call for every class), `single_use_capabilities` (capabilities whose approvals are consumed by the call they allow), `approval_binding` (the binding per side-effect class, by default tiered) and `approval_max_age_seconds`, `decision_requirement` (the lowest side-effect class whose calls must be declared first), journal, search client, human responder and PDF image cache. `trace_parent` is set only on the per-call copy a custom handler receives. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._prepare_tools`
  - fields: `run_id`, `node_id`, `role`, `plan_task`, `run_root`, `artifacts`, `policy`, `approvals`, `supervisor`, `spec_snapshots`, `declared_output_paths`, `approval_ids_by_capability`, `result_journal`, `search_client`, `ask_human`, `pdf_image_cache`, `trace_parent`
- **class `RegisteredTool`** *(dataclass)* - Name, capability, side-effect class, an optional command template name and `target_arguments`, the arguments holding the paths the tool changes (`path` for `write_draft`, `edit_draft` and `notebook_edit`); approvals bind to them and path rules match them. · *Instantiated by:* `mcp/client_bridge.py::mcp_tools_as_extensions`, `tools/registry.py::HarnessToolRegistry.default_tools`
  - fields: `name`, `capability`, `side_effect`, `command_template`, `target_arguments`
- **class `HarnessToolRegistry`** *(class)* - Closed registry of tool names with optional custom handlers. · *Instantiated by:* `orchestrator/orchestrator.py::Orchestrator.__init__`, `agent/task_runner.py::AgentTaskRunner._prepare_tools`
  - `HarnessToolRegistry.__init__(tools: list[RegisteredTool] | None=None, *, custom_handlers: dict[str, HarnessToolHandler] | None=None) -> None` - Builds the name map (default tools if none are given), rejecting duplicates and handlers for unregistered tools.
  - `HarnessToolRegistry.default_tools() -> list[RegisteredTool]` *(staticmethod)* - The 19 standard declarations (spec/file/artifact/web tools, sleep, brief, human question, `request_elastic_node` with capability `graph.elastic.request` and `run_registered_command`). No domain-specific command is built in: a host declares its own process tools, such as a linter or a build step, through `with_extensions`. · *Called by:* `tools/registry.py::HarnessToolRegistry.__init__`, `tools/registry.py::HarnessToolRegistry.with_extensions`
  - `HarnessToolRegistry.with_extensions(extensions: list[RegisteredTool], *, handlers: dict[str, HarnessToolHandler]) -> HarnessToolRegistry` *(classmethod)* - Default tools plus host-defined extra tools and their handlers. · *Called by:* `agent/task_runner.py::AgentTaskRunner._prepare_tools`
  - `HarnessToolRegistry.resolve(name: str) -> RegisteredTool | None` - Looks up a registered tool by name.
  - `HarnessToolRegistry.names() -> tuple[str, ...]` - Sorted tuple of registered names. · *Called by:* `agent/task_runner.py::AgentTaskRunner._builtin_definitions`, `agent/task_runner.py::AgentTaskRunner._prepare_tools`, `mcp/arguments.py::_quoted`, `mcp/client.py::McpClientManager.__init__` (+5 more)
  - `HarnessToolRegistry.handler_for(name: str) -> HarnessToolHandler | None` - The custom handler registered for a name, if any. · *Called by:* `tools/registry.py::HarnessToolExecutor._execute_registered`
- **class `HarnessToolExecutor`** *(class; bases: ToolExecutor)* - Bridges BaseAgent tool calls into policy-governed typed harness actions. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._prepare_tools`
  - `HarnessToolExecutor.__init__(registry: HarnessToolRegistry, context: HarnessExecutionContext) -> None` - Stores the registry and context and builds an internal `CoreToolDispatcher` from the context, limiting reads to the role's read scope.
  - `HarnessToolExecutor.authorizer() -> CapabilityToolAuthorizer` *(property)* - Property: the authorizer this executor consults; give the same object to `BaseAgent(tool_authorizer=)` so the decision is taken at the agent's dispatch boundary and the executor accepts its stamp.
  - `HarnessToolExecutor.execute(tool: ToolDefinition, invocation: ToolInvocationContext) -> ToolExecutionResult` *(async)* - Accepts the `ToolAuthorization` the invocation carries when this executor's own authorizer issued it for this tool and call, and otherwise asks the authorizer itself; a refusal returns its result (`HARNESS_TOOL_UNKNOWN`, `TOOL_APPROVAL_REQUIRED` naming the approval id, or `TOOL_DENIED_BY_POLICY`). An allowed call is served from the read-only result cache when one applies, otherwise run, with exceptions converted into a failed result with `HARNESS_TOOL_EXECUTION_FAILED`. The call that runs also carries the writer fields, so what it writes is attributed to the agent, run, tool, call and iteration.
  - `HarnessToolExecutor._without_declaration(self, registered: RegisteredTool, invocation: ToolInvocationContext) -> ToolExecutionResult | None` - When a decision requirement is set and the tool's side-effect class reaches it, pairs the call with a declaration; a call with none, or one that differs from the declared call, returns a failed result (`DECISION_NOT_DECLARED` or `DECISION_DIFFERS_FROM_DECLARED`) that names the call and the declaration, and the tool does not run. · *Called by:* `tools/registry.py::HarnessToolExecutor.execute`
  - `HarnessToolExecutor._invoke(registered: RegisteredTool, tool: ToolDefinition, invocation: ToolInvocationContext) -> ToolExecutionResult` - Runs the registered tool and maps an exception to a failed result with `HARNESS_TOOL_EXECUTION_FAILED`; `execute` calls it after policy allowed the call and around the optional result cache.
  - `HarnessToolExecutor._execute_registered(tool: RegisteredTool, arguments: dict[str, Any], trace_parent: str | None=None, writer: dict[str, Any] | None=None) -> Any` *(async)* - Dispatch chain: custom handler -> `read_spec` (only the plan task's scope pointer) -> `request_elastic_node` (always an error here: it only works for a graph node run through `GraphAgentExecutor`) -> `run_registered_command` -> core tool names -> authorization-checked artifact read/grep/diff -> command-template process tools. A custom handler receives a copy of the context carrying the call's `trace_parent`. It receives the `writer` fields built by `execute` (agent identity, agent run id, role, tool, call id, iteration) and hands them to the core tools. · *Called by:* `tools/registry.py::HarnessToolExecutor.execute`
- `_process_failure_message(name: str, process: ProcessExecutionRecord) -> str` - `<code>: registered command "<name>" <what happened>` for a failed process (exit code, timeout, cancellation or resource limit). · *Called by:* `tools/registry.py::HarnessToolExecutor._execute_registered`
- `_string_argument(arguments: dict[str, Any], key: str) -> str` - Argument must be a non-empty string. · *Called by:* `tools/registry.py::HarnessToolExecutor._execute_registered`

**Algorithms & invariants.** `read_artifact` and `grep_artifact` check the plan-task authorization here and then run the implementation in `core/services.py`; `diff_declared_artifacts` has its own authorization (including occurrence proof) here and calls `ArtifactStore.diff`.

*Module-level names:* `HarnessToolHandler`
  - `HarnessToolExecutor.enforces_authorization() -> bool` *(property)* - Always True: the executor asks its own `CapabilityToolAuthorizer`, which is what lets `BaseAgent` accept it without a separate authorizer.

---

### `tools/requirement_proposal.py` - propose a request's requirements and open questions for a person to approve

*259 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `tools/requirement_support.py` · used by: `developer_tools/requirement_trace.py` · not re-exported at the package root*

**Role in the workflow.** A model can split a request into requirements and list what it leaves open, but its answer can miss or invent. This module owns the prompts, the strict reading of the answer and the approval step. A proposal never freezes; a named person approves each item, the approver is kept on it, and `verify_requirements` fails a model-proposed item that nobody approved.

**Algorithms & invariants.** The model is a function from a prompt to text supplied by the host, so no provider is chosen here. The request is fixed by its digest. Questions default to must-ask: an agent may settle one itself only when the approver says so.

**Contents**

- **class `ProposedItem`** *(pydantic model; bases: StrictModel)* - One proposed requirement or open question that nobody has accepted: its id, kind (`requirement` or `question`), text, source and, for a question, the gap class it came from.
  - fields: `id`, `kind`, `text`, `source`, `gap_class`
- **class `CatalogProposal`** *(pydantic model; bases: StrictModel)* - Proposed items for one request, tied to it by the request's digest. Nothing is frozen from it; `approve` is the only way to a catalog.
  - fields: `catalog_id`, `request_sha256`, `items`
  - `CatalogProposal.approve(self, *, requirement_ids: Sequence[str], question_ids: Sequence[str], approved_by: str, policies: Mapping[str, QuestionPolicy] | None=None) -> RequirementCatalog` - Accepts the named requirements and questions on a named person's authority and returns a `RequirementCatalog` whose items carry that approver. A question must be asked unless `policies` says it may be assumed. An unknown id, a question approved as a requirement, a policy for a question that was not approved, a blank approver and a catalog with no requirement each raise naming the problem.
  - `CatalogProposal._require_kind(by_id: Mapping[str, ProposedItem], identifiers: Sequence[str], kind: str) -> None` - Refuses ids that no proposed item has, listing the valid ones, and ids proposed as the other kind. · *Called by:* `tools/requirement_proposal.py::CatalogProposal.approve`
- `propose_catalog(request: str, ask: Ask, *, catalog_id: str, gap_classes: Mapping[str, str]=GAP_CLASSES) -> CatalogProposal` - Asks a host-supplied model once to split the request into the requirements it states and once per gap class (goals, premises, terminology) for what it leaves open. Requirements are numbered `q1...` with source `decomposition`, questions `u1...` with source `risk-list`; a repeat, ignoring case and spacing, is kept once, including a question already stated as a requirement. An empty request raises.
- `catalog_from_criteria(request: str, criteria: Sequence[str], *, catalog_id: str, approved_by: str, questions: Sequence[tuple[str, QuestionPolicy]]=()) -> RequirementCatalog` - Builds a catalog from acceptance criteria the owner wrote, with no model; every item has source `acceptance-criteria` and the owner as approver. No criteria raises.
- `_strings(answer: str, label: str, limit: int) -> list[str]` - Parses a model's answer, allowing a code fence, as a JSON array of strings. An answer that is not JSON, is not an array of strings, lists more than the limit or has an item over 2,000 characters raises naming the answer and how it began; blank items and extra spaces are dropped. · *Called by:* `tools/requirement_proposal.py::propose_catalog`
- `_fresh(text: str, seen: set[str]) -> bool` - True the first time a text is seen, comparing ignoring case and spacing. · *Called by:* `tools/requirement_proposal.py::propose_catalog`

---

### `tools/requirement_support.py` - the requirement catalog, atoms and declared support

*390 lines · depends on: `foundations/atomic_io.py`, `foundations/contracts.py`, `foundations/hashing.py`, `foundations/identifiers.py` · used by: `agent/task_runner.py`, `developer_tools/requirement_trace.py`, `tools/core/services.py`, `tools/registry.py` · not re-exported at the package root*

**Role in the workflow.** A request's requirements and open questions are fixed in a catalog before any output exists. An artifact is cut into atoms by a rule the agent does not control, so it cannot decide what to leave out. The agent then declares, through the `declare_support` tool, what each atom serves: a requirement, an assumption it declares with it, or nothing. This module holds those data types and decides whether a declaration is well formed; `developer_tools/requirement_trace.py` checks the declarations against the record.

**Algorithms & invariants.** The segmenter is deterministic: the same bytes always give the same atoms and ids. A catalog is frozen once per run; its digest is the hash of its canonical JSON, and a stored copy that no longer matches is refused. The id `none` is reserved, ids are distinct across requirements, questions and declared assumptions, and `none` may not be combined with other support.

**Contents**

- **class `QuestionPolicy`** *(StrEnum; bases: StrEnum)* - Whether an agent may settle an open question itself (`may-assume`) or must ask the owner first (`must-ask`).
  - members: `MAY_ASSUME`, `MUST_ASK`
- **class `SourceKind`** *(StrEnum; bases: StrEnum)* - How a requirement or open question came to be in the catalog: `acceptance-criteria` (the owner wrote it), `decomposition` (a model split the request and a person approved), `risk-list` (a fixed list per gap class), `brainstorm` or `discovered` (found by the checker in an earlier run).
  - members: `ACCEPTANCE_CRITERIA`, `DECOMPOSITION`, `RISK_LIST`, `BRAINSTORM`, `DISCOVERED`
- **class `Requirement`** *(pydantic model; bases: StrictModel)* - One stated requirement: an identifier (a letter then up to 63 letters, digits, `_`, `.` or `-`), its text, its `source` and, optionally, the `check_id` of the host predicate that tests it, `approved_by`, the person who accepted it, and `applies_to`, path globs fixed with the catalog: the predicate then runs on every atom of every matching artifact whatever the agent declared it to serve (a scope needs a `check_id`). A catalog without scopes keeps the digest it had before the field existed.
  - fields: `id`, `text`, `source`, `check_id`, `approved_by`, `applies_to`
  - `Requirement.scope_needs_a_check(self) -> Requirement` *(validator)* - Validator: a requirement with `applies_to` names a `check_id`, and no pattern is blank; the error names the requirement.
  - `Requirement.applies(self, path: str) -> bool` - Whether a path, with slashes, matches one of the `applies_to` globs.
- **class `OpenQuestion`** *(pydantic model; bases: StrictModel)* - One thing the request leaves open, with the policy that says whether the agent may settle it and `approved_by`, the person who accepted it.
  - fields: `id`, `text`, `policy`, `source`
- **class `RequirementCatalog`** *(pydantic model; bases: StrictModel)* - The requirements and open questions of one request, with the digest of the request text. Ids are distinct across both lists and `none` is reserved; at most 200 of each.
  - fields: `catalog_id`, `request_sha256`, `requirements`, `questions`
  - `RequirementCatalog.ids_are_distinct_and_not_reserved(self) -> RequirementCatalog` *(validator)* - Validator: refuses a repeated id and the reserved id `none`.
  - `RequirementCatalog.digest(self) -> str` *(property)* - The canonical hash of the catalog, which a freeze records and a check compares.
  - `RequirementCatalog.requirement(self, identifier: str) -> Requirement | None` - The requirement with an id, or None.
  - `RequirementCatalog.question(self, identifier: str) -> OpenQuestion | None` - The open question with an id, or None.
- **class `FrozenCatalog`** *(pydantic model; bases: StrictModel)* - A catalog as stored for a run: the run id, the catalog, its digest and when it was frozen (UTC).
  - fields: `schema_version`, `run_id`, `catalog`, `digest`, `frozen_at`
- **class `Atom`** *(pydantic model; bases: StrictModel)* - One unit of an artifact with its address: a JSON pointer, `row:column` for a CSV cell, or `p<paragraph>.<unit>` for text.
  - fields: `atom_id`, `text`
- **class `AtomSupport`** *(pydantic model; bases: StrictModel)* - What one atom serves: one to eight requirement or assumption ids, or `none`, and up to eight journal handles the agent cites as evidence.
  - fields: `atom`, `support`, `observations`
  - `AtomSupport.none_stands_alone(self) -> AtomSupport` *(validator)* - Validator: `none` may not be listed next to other support.
- **class `AssumptionDeclaration`** *(pydantic model; bases: StrictModel)* - A choice the agent made that the request left open: its id, the open question it resolves and its text.
  - fields: `id`, `resolves`, `text`
- **class `SupportDeclaration`** *(pydantic model; bases: StrictModel)* - The agent's claim about one artifact version: the goal the write served, the support of its atoms and the assumptions it made. It is a claim; checking it is `verify_requirements`.
  - fields: `artifact_id`, `entries`, `assumptions`
  - `SupportDeclaration.nothing_is_declared_twice(self) -> SupportDeclaration` *(validator)* - Validator: no atom and no assumption id is declared more than once.
- `segment(path: str, content: bytes) -> list[Atom] | None` - Cuts an artifact into atoms by a fixed rule, or returns None when it cannot: bytes that are not UTF-8, invalid JSON or CSV, or more than 2,000 atoms. JSON gives one atom per leaf, CSV one per non-empty cell, and other text one per sentence and one per heading, list item, table row or `key: value` line. Code fences, rules and table separators are not atoms.
- `_json_atoms(text: str) -> list[Atom] | None` - One atom per JSON leaf, addressed by its RFC 6901 pointer. · *Called by:* `tools/requirement_support.py::segment`
  - `_json_atoms.visit(value: Any, pointer: str) -> None` - Walks objects and lists and stops growing the atom list past the limit.
- `_escape_pointer(key: str) -> str` - Escapes `~` and `/` in a JSON key for a pointer. · *Called by:* `tools/requirement_support.py::_json_atoms`
- `_csv_atoms(text: str) -> list[Atom] | None` - One atom per non-empty CSV cell, named by row number and header, or by column number when the header repeats or is blank. · *Called by:* `tools/requirement_support.py::segment`
- `_text_atoms(text: str) -> list[Atom]` - Splits text into blocks at blank lines and each block into units, numbering blocks and units from 1. · *Called by:* `tools/requirement_support.py::segment`
- `_block_units(lines: Iterable[str]) -> list[str]` - The units of one block: sentences of wrapped prose, and one unit for each heading, list item, table row or `key: value` line. · *Called by:* `tools/requirement_support.py::_text_atoms`
  - `_block_units.flush() -> None` - Turns the buffered prose lines into sentences.
- `_sentences(paragraph: str) -> list[str]` - Splits a paragraph after `.`, `!` or `?` followed by space and a capital letter, digit, quote or bracket. · *Called by:* `tools/requirement_support.py::_block_units`
- `validate_declaration(declaration: SupportDeclaration, catalog: RequirementCatalog, atoms: Collection[Atom]) -> None` - Refuses a declaration that names an atom the artifact does not have, an assumption that reuses a catalog id or resolves an unknown question, or support that is neither a requirement nor a declared assumption; each message names the offending ids and the valid ones.
- `_more(total: int) -> str` - ` and N more` when a listing was cut at 10. · *Called by:* `tools/requirement_support.py::validate_declaration`
- `freeze_catalog(directory: Path, run_id: str, catalog: RequirementCatalog, *, now: datetime | None=None) -> FrozenCatalog` - Stores a run's catalog under `.agent-requirements` in the workspace with its digest and time. Freezing the same catalog again returns the first record; a different one raises naming both digests.
- `load_frozen_catalog(directory: Path, run_id: str) -> FrozenCatalog | None` - The stored catalog of a run, or None; a record whose content no longer matches its digest raises naming the path.
- `_catalog_path(directory: Path, run_id: str) -> Path` - The file for a run, named by `file_safe_name`. · *Called by:* `tools/requirement_support.py::freeze_catalog`, `tools/requirement_support.py::load_frozen_catalog`
- `describe_atoms(atoms: Iterable[Atom], *, limit: int=200) -> list[dict[str, str]]` - Each atom's id and its text cut to 200 characters, for the tool's answer.
- `catalog_summary(catalog: RequirementCatalog) -> Mapping[str, Any]` - The requirement ids and texts and the question ids, texts and policies, for the tool's answer.
- `_without_comments(text: str, line: str, block: tuple[str, str] | None) -> str` - The text with comments removed, keeping every newline so line numbers hold: a line comment (starting with `line`) is cut at the end of its line, a block comment (the `block` pair, when given) becomes the newlines it spanned, and comment markers inside a double-quoted string are left alone.
- `_statement_atoms(text: str) -> list[Atom]` - Atoms for a language whose statements end in a semicolon or a block: consecutive non-blank lines are joined until one ends in a semicolon or a block line, and each atom is named by the line it starts on (`L<n>`).
- `_command_atoms(text: str) -> list[Atom]` - Atoms for a shell-style file: comment and blank lines are skipped and lines ending in a backslash are joined with the next, each atom named by the line it starts on (`L<n>`).
  - `AssumptionDeclaration.alternatives_are_distinct_texts(cls, value: list[str]) -> list[str]` *(validator)* - Validator: each alternative is 1 to 2,000 characters and they are distinct.
- `assumption_digest(text: str, alternatives: Iterable[str]=()) -> str` - The digest an approval of an assumption is bound to: the digest of its text, and of its alternatives too when it has any, so changing the options an approver was shown makes the approval stale.

---

### `tools/result_cache.py` - opt-in cache of successful results of read-only tools

*160 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py` · used by: `tools/registry.py` · not re-exported at the package root*

**Role in the workflow.** Lets a host replay the result of an identical read-only call instead of running the tool again. The executor consults it only after capability policy allowed the call, and any run of a tool that can change state clears it.

**Contents**

- **class `CacheableTool`** *(class)* - How long a tool's result may be replayed (time-to-live) and, optionally, within how many iterations a repeat gets a reference to the earlier call instead of the text.
- **class `ToolCachePolicy`** *(class)* - The tools the host chose to cache; empty means no caching.
- **class `CachedResult`** *(class)* - A stored result with when, by which call and in which iteration it was stored, and its estimated tokens.
- **class `CacheStats`** *(class)* - Hits, references, misses, stores, expirations, invalidations, evictions, replayed tokens and the reason of each invalidation.
- **class `ToolResultCache`** *(class)* - Bounded least-recently-used cache keyed by tool name and canonical arguments.
  - `ToolResultCache.__init__(self, policy: ToolCachePolicy, *, clock: Callable[[], float]=time.monotonic, max_entries: int=256) -> None` - Takes the policy, an injectable clock and an entry bound of at least one.
  - `ToolResultCache.cacheable(self, tool_name: str) -> bool` - Whether the policy lists the tool.
  - `ToolResultCache.stats(self) -> CacheStats` - The running counters.
  - `ToolResultCache._key(tool_name: str, arguments: dict[str, Any]) -> str` - Hash of the tool name and canonical arguments (argument order is irrelevant).
  - `ToolResultCache.lookup(self, tool_name: str, arguments: dict[str, Any], *, call_id: str, iteration: int) -> ToolExecutionResult | None` - The earlier result (a copy), a reference to it inside the reference window, or None on a miss or expiry; an unlisted tool raises `ValueError`.
  - `ToolResultCache.store(self, tool_name: str, arguments: dict[str, Any], result: ToolExecutionResult, *, call_id: str, iteration: int) -> bool` - Stores a successful result of a listed tool; anything else is refused and returns False.
  - `ToolResultCache.invalidate(self, reason: str) -> int` - Drops every entry and records why; returns how many were dropped.

**Algorithms & invariants.** Only successful results of read-only tools the host listed are stored; mutating, process and destructive tools invalidate all entries; entries expire after their time-to-live. Changes made outside the run are invisible to the cache, so the time-to-live is the bound on staleness.

---

### `tools/sandbox.py` - pluggable execution backends for registered command templates

*330 lines · depends on: `tools/sandbox_models.py`, `tools/supervisor.py` · used by: `__init__.py`, `starter/dev_tools.py`, `starter/forge.py`, `starter/forge_execution.py`, `tools/tasks.py`, tests · re-exported at the package root: 4 name(s)*

**Role in the workflow.** Selected by the host and used by `BackgroundTaskManager.start_command_task`: the native backend runs the template in a throwaway scratch directory with a scrubbed environment; the Docker backend runs it in an ephemeral network-isolated container.

**Contents**

- **class `DockerUnavailableError`** *(exception; bases: RuntimeError)* - Raised when the Docker binary cannot be found or run. · *Instantiated by:* `tools/sandbox.py::DockerSandbox._run_with_env_file`
- **class `SandboxBackend`** *(Protocol; bases: Protocol)* - Protocol: run one `CommandTemplate` and return a `ProcessExecutionRecord`.
  - `SandboxBackend.run(template: CommandTemplate, *, cwd: Path, environment: EnvironmentPolicy | None=None) -> ProcessExecutionRecord` *(async)* - Protocol method.
- **class `NativeSandbox`** *(class)* - Runs a template via `ProcessSupervisor` in a fresh scratch directory that is deleted afterwards.
  - `NativeSandbox.__init__(*, scratch_parent: Path | None=None) -> None` - Optionally fixes the parent directory for scratch folders.
  - `NativeSandbox.run(template: CommandTemplate, *, cwd: Path, environment: EnvironmentPolicy | None=None) -> ProcessExecutionRecord` *(async)* - Creates the scratch directory, resolves the environment allowlist (the platform's minimal `default_native_environment` when none is given, never the whole host environment), runs the supervisor there and always removes the scratch directory.
- **class `DockerSandbox`** *(class)* - Runs a template inside `docker run --rm` with the working directory bind-mounted at `/workspace`.
  - `DockerSandbox.__init__(options: DockerSandboxOptions, *, docker_binary: str='docker') -> None` - Stores the options and docker binary name.
  - `DockerSandbox.run(template: CommandTemplate, *, cwd: Path, environment: EnvironmentPolicy | None=None) -> ProcessExecutionRecord` *(async)* - Validates the cwd, writes an env file if an environment policy is given (values that cannot be written to one travel as inherited `-e NAME` variables), runs the container and always deletes the env file.
  - `DockerSandbox._run_with_env_file(template: CommandTemplate, cwd: Path, container_name: str, env_file: Path | None, inherited: dict[str, str]) -> ProcessExecutionRecord` *(async)* - Launches the docker CLI, captures bounded output, enforces the template timeout (stopping the container), stops the container and abandons the output reader on cancellation, classifies the exit (137 means resource limit) and builds the `ProcessExecutionRecord`. · *Called by:* `tools/sandbox.py::DockerSandbox.run`
  - `DockerSandbox._build_argv(template: CommandTemplate, cwd: Path, env_file: Path | None, container_name: str, inherited_names: Sequence[str]=()) -> list[str]` - Builds the docker command: network none, read-only root with tmpfs, memory/cpu limits, the opt-in hardening flags (`--cap-drop ALL`, `no-new-privileges`, `--pids-limit`, `--user`), mounts, env file, `-e NAME` for inherited variables, image and the template command. · *Called by:* `tools/sandbox.py::DockerSandbox._run_with_env_file`
  - `DockerSandbox._write_env_file(environment: EnvironmentPolicy) -> Path` *(staticmethod)* - Writes the scrubbed environment to a private temp `--env-file` so values never appear on a process command line; a value containing a newline, carriage return or NUL is left out (it is passed as an inherited variable instead). Every name is checked before the file is created, and the file is removed if writing fails. · *Called by:* `tools/sandbox.py::DockerSandbox.run`
  - `DockerSandbox._fits_env_file(name: str, value: str) -> bool` *(staticmethod)* - Validates the variable name and returns whether the value can be written as one env-file line.
  - `DockerSandbox._check_variable_name(name: str) -> None` *(staticmethod)* - Raises naming the variable when its name is empty or contains whitespace, a control character or `=`.
  - `DockerSandbox._inherited_variables(environment: EnvironmentPolicy) -> dict[str, str]` *(staticmethod)* - The resolved environment entries that do not fit an env file, to be passed through the docker CLI's own environment.
  - `DockerSandbox._enforced_limit_names() -> list[str]` - Names of the container limits that were applied (memory, cpu). · *Called by:* `tools/sandbox.py::DockerSandbox._run_with_env_file`
  - `DockerSandbox._stop_container(process: asyncio.subprocess.Process, container_name: str) -> list[str]` *(async)* - `docker kill` the container and wait up to 5 s for the CLI to exit; if it does not, `docker rm --force`, kill the CLI process and wait once more; returns the termination path.
  - `DockerSandbox._kill_container(container_name: str) -> list[str]` *(async)* - Runs `docker kill` through `_docker_admin` and reports the outcome. · *Called by:* `tools/sandbox.py::DockerSandbox._run_with_env_file`
  - `DockerSandbox._docker_admin(container_name: str, verb: str, label: str, *flags: str) -> list[str]` *(async)* - Runs `docker <verb> [flags] <container>` with a 10 s timeout and returns `[label]` on success or `[label_FAILED]` when it cannot start, times out or exits non-zero.

*Module-level names:* `_CONTAINER_WORKDIR`, `_DOCKER_SIGKILL_EXIT_CODE`

---

### `tools/sandbox_models.py` - typed configuration for sandbox backends

*63 lines · depends on: `foundations/contracts.py` · used by: `__init__.py`, `starter/dev_tools.py`, `starter/forge_execution.py`, `tools/sandbox.py`, `tools/supervisor.py`, `tools/tasks.py`, tests · re-exported at the package root: 3 name(s)*

**Role in the workflow.** Used by the supervisor templates, native sandbox and Docker sandbox to decide what the child process sees.

**Contents**

- **class `SandboxKind`** *(enum; bases: StrEnum)* - native or docker.
  - members: `NATIVE`, `DOCKER`
- **class `EnvironmentPolicy`** *(pydantic model; bases: StrictModel)* - An explicit environment allowlist plus literal overrides; the host environment is never inherited implicitly.
  - fields: `allowed_variable_names`, `literal_variables`
  - `EnvironmentPolicy.resolve() -> dict[str, str]` - Returns only the named host variables that exist, plus the literal overrides.
- `default_native_environment() -> EnvironmentPolicy` - Allowlist-only environment for the native sandbox: `SYSTEMROOT`, `SYSTEMDRIVE`, `WINDIR`, `PATH`, `PATHEXT`, `COMSPEC`, `TEMP`, `TMP` on Windows and `PATH`, `LANG`, `LC_ALL`, `TMPDIR` elsewhere. · *Called by:* `tools/sandbox.py::NativeSandbox.run`
- **class `DockerSandboxOptions`** *(pydantic model; bases: StrictModel)* - Container settings: image, network disabled (default), read-only root (default), memory/cpu limits, extra binds and four opt-in hardening settings that are off unless set: `drop_capabilities`, `no_new_privileges`, `pids_limit` and `user`.
  - fields: `image`, `network_disabled`, `read_only_root`, `memory_bytes`, `cpu_limit`, `extra_binds`

---

### `tools/sandbox_profile.py` - a digest of the isolation a run was declared to execute tools under

*83 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `tools/sandbox_models.py` · used by: `agent/task_runner.py`, `agent/evidence_profile/checks_continuity.py` · not re-exported*

**Role in the workflow.** What a sandbox enforces is a property of the host. What the ledger can hold is what the host declared, in a form two runs can be compared on: the backend, the image, the limits, whether the network is off, and the names (not the values) of the environment variables passed. `TaskRunOptions.sandbox_profile` records it as `sandbox.profile-declared` when a run starts, and the `sandbox-profile` evidence check holds it to the profiles an operator allows. The record says what was declared; it does not show the process ran inside it.

**Algorithms & invariants.** The digest is the canonical hash of the profile, so any setting that changes (a larger memory limit, the network on, another image, another variable name) changes it, and a secret's value does not, since only names are kept.

**Contents**

- `SANDBOX_PROFILE_SCHEMA` is `agent-sdk-sandbox-profile-v1` and `SANDBOX_PROFILE_EVENT` is `sandbox.profile-declared`.
- **class `SandboxProfile`** *(pydantic model; bases: StrictModel)* - The isolation settings a run's tools were declared to run under. · *Instantiated by:* `tools/sandbox_profile.py::SandboxProfile.native`, `tools/sandbox_profile.py::SandboxProfile.docker`
  - fields: `schema_version`, `kind`, `image`, `network_disabled`, `read_only_root`, `memory_bytes`, `cpu_limit`, `pids_limit`, `drop_capabilities`, `no_new_privileges`, `user`, `extra_binds`, `environment_names`, `literal_environment_names`
  - `SandboxProfile.digest(self) -> str` *(property)* - The hash of the profile.
  - `SandboxProfile.native(cls, environment: EnvironmentPolicy | None=None) -> SandboxProfile` *(classmethod)* - The profile of a native subprocess with an environment allowlist.
  - `SandboxProfile.docker(cls, options: DockerSandboxOptions, environment: EnvironmentPolicy | None=None) -> SandboxProfile` *(classmethod)* - The profile of a container with these options and environment allowlist.

### `tools/supervisor.py` - registered-command execution with timeout, bounded output and process-tree kill

*491 lines · depends on: `foundations/contracts.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `tools/sandbox_models.py` · used by: `agent/task_runner.py`, `tools/registry.py`, `tools/sandbox.py`, `tools/tasks.py` · re-exported at the package root: 8 name(s)*

**Role in the workflow.** `run_registered_command` and any process tool a host declares reach this supervisor. It never runs a raw string: only a host-registered `CommandTemplate`, with watchdog events recorded to telemetry.

**Contents**

- **class `ProcessExitKind`** *(enum; bases: StrEnum)* - succeeded, exit-nonzero, timed-out, cancelled or resource-limit.
  - members: `SUCCEEDED`, `EXIT_NONZERO`, `TIMED_OUT`, `CANCELLED`, `RESOURCE_LIMIT`
- **class `WatchdogState`** *(enum; bases: StrEnum)* - Lifecycle states emitted as `watchdog.<state>` telemetry events.
  - members: `REGISTERED`, `STARTED`, `TERMINATING`, `KILLED`, `COMPLETED`, `FAILED`, `TIMED_OUT`, `CANCELLED`, `RESOURCE_LIMITED`
- **class `ResourceLimits`** *(pydantic model; bases: StrictModel)* - Optional CPU seconds, address space and file size limits (applied as POSIX rlimits where supported).
  - fields: `cpu_seconds`, `max_address_space_bytes`, `max_file_bytes`
- **class `RetryPolicy`** *(pydantic model; bases: StrictModel)* - Attempts (1-5), retryable exit kinds, backoff and an `idempotent` flag required before any retry.
  - fields: `max_attempts`, `retryable_exit_kinds`, `base_backoff_seconds`, `idempotent`
- **class `CommandTemplate`** *(pydantic model; bases: StrictModel)* - A host-declared command: name, argv, timeout, output cap, resource limits, retry policy and an optional environment policy (unset inherits the host environment).
  - fields: `name`, `command`, `timeout_seconds`, `max_output_bytes`, `resource_limits`, `retry_policy`, `environment`
- **class `ProcessExecutionRecord`** *(pydantic model; bases: StrictModel)* - Full outcome: timing, pid, return code, signal, exit kind, error code, captured output with byte counts, termination path and enforced/unsupported limits. · *Instantiated by:* `tools/sandbox.py::DockerSandbox._run_with_env_file`, `tools/supervisor.py::ProcessSupervisor._execute_once`
  - fields: `template_name`, `command`, `started_at_utc`, `ended_at_utc`, `duration_ns`, `pid`, `process_group_id`, `return_code`, `exit_signal`, `exit_kind`, `error_code`, `timed_out`, `cancelled`, `resource_limited`, `output`, `output_bytes_total`, ... (+6)
  - `ProcessExecutionRecord.successful() -> bool` *(property)* - Property: the exit kind is `succeeded`. · *Called by:* `tools/registry.py::HarnessToolExecutor._execute_registered`, `tools/supervisor.py::ProcessSupervisor.execute`, `tools/tasks.py::BackgroundTaskManager._run_command`
- **class `WatchdogController`** *(class)* - Emits structured watchdog state changes; the supervisor performs the actual kill. · *Instantiated by:* `tools/supervisor.py::ProcessSupervisor._execute_once`
  - `WatchdogController.__init__(telemetry: TelemetryStore | None=None, telemetry_context: TelemetryContext | None=None) -> None` - Stores the optional telemetry store and context.
  - `WatchdogController.emit(state: WatchdogState, *, payload: dict[str, Any] | None=None) -> None` - Records a `watchdog.<state>` telemetry event (no-op without telemetry).
- **class `ProcessSupervisor`** *(class)* - Runs only registered commands with bounded capture, a timeout and process-tree termination. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._prepare_tools`, `tools/sandbox.py::NativeSandbox.run`
  - `ProcessSupervisor.__init__(templates: list[CommandTemplate]=(), *, telemetry: TelemetryStore | None=None, telemetry_context_factory: Callable[[str], TelemetryContext] | None...` - Indexes templates by name and stores telemetry wiring.
  - `ProcessSupervisor.template(name: str) -> CommandTemplate | None` - A registered template by name, or None. · *Called by:* `agent/task_runner.py::AgentTaskRunner.run`, `agent/task_runner.py::TaskRunOptions.options_are_consistent`, `tools/sandbox.py::DockerSandbox._build_argv`, `tools/sandbox.py::DockerSandbox._run_with_env_file` (+6 more)
  - `ProcessSupervisor.execute(template_name: str, *, cwd: Path, env: dict[str, str] | None=None) -> ProcessExecutionRecord` *(async)* - Validates the template and cwd, resolves the environment (call-site override, else the template policy, else inherit), and retries retryable idempotent failures with linear backoff.
  - `ProcessSupervisor._execute_once(template: CommandTemplate, *, cwd: Path, attempts: int, env: dict[str, str] | None=None) -> ProcessExecutionRecord` *(async)* - Spawns the process in its own group/session (an OS error at spawn is re-raised naming the template and command after a FAILED watchdog event), captures output concurrently, waits for exit by polling the return code with the timeout, terminates the group on timeout or cancellation, drains output for at most a second, classifies the exit and emits watchdog events. · *Called by:* `tools/supervisor.py::ProcessSupervisor.execute`
  - `ProcessSupervisor._terminate_process_group(process: asyncio.subprocess.Process) -> list[str]` *(async, staticmethod)* - POSIX: SIGTERM the group, wait 1 s, then SIGKILL; Windows: delegates to the taskkill helper; returns the termination path. · *Called by:* `tools/supervisor.py::ProcessSupervisor._execute_once`
- `_subprocess_launch_options(preexec: Callable[[], None] | None) -> dict[str, Any]` - Platform launch options: a new process group on Windows, a new session plus rlimit preexec on POSIX. · *Called by:* `tools/supervisor.py::ProcessSupervisor._execute_once`
- `_terminate_windows_process_tree(process: asyncio.subprocess.Process) -> list[str]` *(async)* - Runs `taskkill /T /F` on the process and always returns an auditable outcome string. · *Called by:* `tools/supervisor.py::ProcessSupervisor._terminate_process_group`
- **class `_OutputCapture`** *(class)* - Bounded reader of a process's combined output: keeps the first half of `limit` and the last half, where commands report their errors, and counts every byte in `total`, so partial output survives even if the reader is abandoned.
  - `_OutputCapture.__init__(stream: asyncio.StreamReader | None, limit: int) -> None` - Stores the stream and limit and starts with empty buffers.
  - `_OutputCapture.run() -> None` *(async)* - Reads 64 KiB chunks until end of stream, retaining up to the limit and passing each chunk on to the output listener.
  - `_OutputCapture._announce(chunk: bytes) -> None` - Decodes the chunk (UTF-8, incomplete characters carried over) and gives it to the listener; a listener that raises is logged by name and dropped for this command.
  - `_OutputCapture._keep(chunk: bytes) -> None` - Adds a chunk to the kept start, then to the rolling end.
  - `_OutputCapture.retained() -> int` *(property)* - How many bytes are kept.
  - `_OutputCapture.text() -> str` *(property)* - The kept output, with a line saying how many bytes were left out between the two parts.
- `listening_to_command_output(listener: Callable[[str], None]) -> Iterator[None]` - Context manager: while it is open, commands started from this context pass their output to `listener` as it arrives, so a caller can show it live. Final records are unchanged.
- `_wait_for_exit_unless_frozen(process: asyncio.subprocess.Process, timeout: float, state: FrozenCommand) -> None` *(async)* - Waits for the process to exit and raises `TimeoutError` after `timeout` seconds of running time; seconds spent frozen are not counted.
- `_wait_for_exit(process: asyncio.subprocess.Process) -> None` *(async)* - Polls `returncode` (5 ms backing off to 50 ms) instead of `Process.wait`, which would also wait for every inherited pipe to close.
- `_drain_output(output_task: asyncio.Task[None], process: asyncio.subprocess.Process) -> list[str]` *(async)* - Waits up to a second for the reader to finish; otherwise abandons it and reports `OUTPUT_PIPE_HELD_BY_DESCENDANT` (a surviving child still holds the pipe).
- `_abandon_output(output_task: asyncio.Task[None], process: asyncio.subprocess.Process) -> None` *(async)* - Cancels the reader and closes the process transport so no pipe handle leaks.
- `_resource_preexec(limits: ResourceLimits) -> tuple[Callable[[], None] | None, list[str], list[str]]` - Builds the POSIX preexec function that applies rlimits and lists which limits were enforced or unsupported. · *Called by:* `tools/supervisor.py::ProcessSupervisor._execute_once`
  - `_resource_preexec.apply() -> None` - Child-side function that calls `setrlimit` for each requested limit. The CPU limit is soft at the requested seconds and hard one second later (never above the inherited hard limit), so a runaway child receives `SIGXCPU`, which is reported as resource-limited, before `SIGKILL`; the other limits use the same value for both. · *Called within this file by:* `tools/supervisor.py::_resource_preexec`
- `_signal_name(return_code: int | None) -> str | None` - Names the signal behind a negative return code. · *Called by:* `tools/supervisor.py::ProcessSupervisor._execute_once`
- `_is_resource_signal(return_code: int | None) -> bool` - True for SIGXCPU/SIGXFSZ (CPU or file-size limit exceeded). · *Called by:* `tools/supervisor.py::ProcessSupervisor._execute_once`

---

### `tools/task_models.py` - records for background tasks

*43 lines · depends on: `foundations/contracts.py` · used by: `tools/delegation.py`, `tools/tasks.py` · re-exported at the package root: 3 name(s)*

**Role in the workflow.** The pollable handle returned by `BackgroundTaskManager` and `SubagentCoordinator`.

**Contents**

- **class `TaskKind`** *(enum; bases: StrEnum)* - command-template or agent-run.
  - members: `COMMAND_TEMPLATE`, `AGENT_RUN`
- **class `TaskStatus`** *(enum; bases: StrEnum)* - running, completed, failed or killed.
  - members: `RUNNING`, `COMPLETED`, `FAILED`, `KILLED`
- **class `TaskRecord`** *(pydantic model; bases: StrictModel)* - Task id, kind, description, status, timestamps, result payload (set only when terminal) and error text. · *Instantiated by:* `tools/tasks.py::BackgroundTaskManager._register`
  - fields: `task_id`, `kind`, `description`, `status`, `created_at_utc`, `started_at_utc`, `ended_at_utc`, `result`, `error`

---

### `tools/tasks.py` - background task lifecycle: start, poll, stop

*258 lines · depends on: `foundations/logging.py`, `tools/sandbox.py`, `tools/sandbox_models.py`, `tools/supervisor.py`, `tools/task_models.py` · used by: `tools/delegation.py` · re-exported at the package root: 1 name(s)*

**Role in the workflow.** Runs a registered command through a sandbox backend, or tracks any host coroutine (usually `BaseAgent.run`), reporting every status change to an optional listener (so tasks can feed telemetry).

**Contents**

- **class `BackgroundTaskManager`** *(class)* - Owns each task's record and its `asyncio.Task`.
  - `BackgroundTaskManager.__init__(*, on_transition: TaskTransitionListener | None=None, max_retained_finished_tasks: int=1000) -> None` - Starts with no tasks and an optional transition listener; at most `max_retained_finished_tasks` (default 1,000, at least one) finished records are kept.
  - `BackgroundTaskManager.start_command_task(description: str, backend: SandboxBackend, template: CommandTemplate, *, cwd: Path, environment: EnvironmentPolicy | None=None) -> TaskRecord` - Registers a command task and starts `backend.run(template)` in the background; must run inside an event loop (`RuntimeError` otherwise). · *No in-package callers (public API, entry point, or protocol hook).*
  - `BackgroundTaskManager.start_agent_task(description: str, run: Awaitable[Any], *, summarize: Any=None) -> TaskRecord` - Registers an agent-run task and starts the supplied awaitable; the result is stored via `summarize` or when it is already a dict. Outside an event loop it closes the coroutine and raises `RuntimeError`. · *Called by:* `tools/delegation.py::SubagentCoordinator.delegate`
  - `BackgroundTaskManager.get_task(task_id: str) -> TaskRecord | None` - The record for an id, or None. · *Called by:* `tools/delegation.py::SubagentCoordinator.get_delegation`, `tools/delegation.py::SubagentCoordinator.list_delegations`
  - `BackgroundTaskManager.list_tasks(*, status: TaskStatus | None=None) -> list[TaskRecord]` - Records (optionally by status) in creation order. · *No in-package callers (public API, entry point, or protocol hook).*
  - `BackgroundTaskManager.stop_task(task_id: str) -> TaskRecord` *(async)* - Cancels a running task and marks it killed; a finished task is returned unchanged. If the caller is itself cancelled while waiting, the task is still marked killed and the caller's cancellation propagates. · *Called by:* `tools/delegation.py::SubagentCoordinator.cancel_delegation`
  - `BackgroundTaskManager.wait_for(task_id: str, *, timeout: float | None=None) -> TaskRecord` *(async)* - Waits, without cancelling the task, until it ends or the timeout elapses (raising `TimeoutError` naming the task) and returns its record. · *Called by:* `openai_compatible/chat.py::OpenAICompatibleAgentModel._ask_provider_to_cancel`, `jev/decision.py::TypeSafeJevDecisionEvaluator._evaluate_with_bounded_attempts`, `tools/delegation.py::SubagentCoordinator.await_delegation`, `tools/sandbox.py::DockerSandbox._docker_admin` (+5 more)
  - `BackgroundTaskManager._run_command(task_id: str, run: Awaitable[Any]) -> None` *(async)* - Awaits a command coroutine and records completed/failed from the process record or the exception (`Type: message`). · *Called by:* `tools/tasks.py::BackgroundTaskManager.start_command_task`
  - `BackgroundTaskManager._run_agent(task_id: str, run: Awaitable[Any], summarize: Any) -> None` *(async)* - Awaits an agent coroutine and records completed (with the summary) or failed (`Type: message`); a `summarize` that raises fails the task with `summarize raised ...`. · *Called by:* `tools/tasks.py::BackgroundTaskManager.start_agent_task`
  - `BackgroundTaskManager._allocate_id(kind: TaskKind) -> str` - `task-<kind>-<n>` ids. · *Called by:* `tools/tasks.py::BackgroundTaskManager.start_agent_task`, `tools/tasks.py::BackgroundTaskManager.start_command_task`
  - `BackgroundTaskManager._register(task_id: str, kind: TaskKind, description: str) -> TaskRecord` - Creates the RUNNING record and notifies the listener. · *Called within this file by:* `tools/tasks.py::BackgroundTaskManager.start_agent_task`, `tools/tasks.py::BackgroundTaskManager.start_command_task`
  - `BackgroundTaskManager._transition(task_id: str, status: TaskStatus, *, result: dict[str, Any] | None=None, error: str | None=None) -> TaskRecord` - Applies a new status with end time, result and error, drops the finished task from the running set, prunes the oldest finished records beyond the retention cap and notifies the listener. · *Called by:* `tools/tasks.py::BackgroundTaskManager._run_agent`, `tools/tasks.py::BackgroundTaskManager._run_command`, `tools/tasks.py::BackgroundTaskManager.stop_task`
  - `BackgroundTaskManager._prune_finished() -> None` - Deletes the oldest finished records beyond `max_retained_finished_tasks`. · *Called within this file by:* `tools/tasks.py::BackgroundTaskManager._transition`
  - `BackgroundTaskManager._notify(record: TaskRecord) -> None` - Calls the listener; an exception from it is logged, never propagated. · *Called by:* `tools/tasks.py::BackgroundTaskManager._register`, `tools/tasks.py::BackgroundTaskManager._transition`
  - `BackgroundTaskManager._require(task_id: str) -> TaskRecord` - The record or a `No task found` error. · *Called within this file by:* `tools/tasks.py::BackgroundTaskManager._transition`, `tools/tasks.py::BackgroundTaskManager.stop_task`, `tools/tasks.py::BackgroundTaskManager.wait_for`
- `_require_running_loop(operation: str) -> None` - Raises `RuntimeError` naming the operation when no asyncio loop is running. · *Called by:* `tools/tasks.py::BackgroundTaskManager.start_agent_task`, `tools/tasks.py::BackgroundTaskManager.start_command_task`
- `_now() -> str` - UTC ISO timestamp. · *Called within this file by:* `tools/tasks.py::BackgroundTaskManager._register`, `tools/tasks.py::BackgroundTaskManager._transition`

*Module-level names:* `TaskTransitionListener`, `_logger`

---

### `tools/tools.py` - the ToolExecutor protocol and two deterministic test executors

*101 lines · depends on: `foundations/contracts.py` · used by: `agent/base_agent/agent.py`, `agent/base_agent/types.py`, `agent/graph_agent_executor.py`, `agent/runtime.py`, `agent/task_runner.py`, `integrations/langchain.py`, `integrations/langgraph.py`, `tools/elastic_requests.py` (+1 more) · not re-exported at the package root*

**Role in the workflow.** `BaseAgent` depends only on `ToolExecutor`: any object with `async execute(tool, context)` can serve a run.

**Contents**

- **class `ToolAuthorization`** *(dataclass)* - The verdict of a `ToolAuthorizer` on one call: allowed or not, the tool and call id, the `issuer` (the authorizer object itself, so an executor that holds the same one accepts the stamp), the capability, the approval id and, when refused, the result to return.
- **class `ToolInvocationContext`** *(dataclass)* - What an executor receives with each call: agent identity, task, iteration, the call and the `traceparent` of the call's span (None outside `BaseAgent`), for an executor that calls another service and wants to continue the trace. · *Instantiated by:* `base_agent/agent.py::BaseAgent._execute_tool_call`
  - fields: `agent_identity`, `task`, `iteration`, `call`, `trace_parent`
- **class `ToolAuthorizer`** *(Protocol; bases: Protocol)* - Decides whether one call may run, before any executor sees it; `authorize` may be sync or async.
  - `ToolAuthorizer.authorize(tool: ToolDefinition, context: ToolInvocationContext) -> ToolAuthorization | Awaitable[ToolAuthorization]` - Returns the verdict.
- **class `ToolExecutor`** *(Protocol; bases: Protocol)* - Protocol: `execute(tool, context)` returns a `ToolExecutionResult`.
  - `ToolExecutor.execute(tool: ToolDefinition, context: ToolInvocationContext) -> ToolExecutionResult` *(async)* - Protocol method.
- **class `InMemoryTaskToolExecutor`** *(class)* - Safe deterministic tools for protocol tests: `read_locked_interface` and `echo`; no filesystem or process. · *Instantiated by:* `agent/task_runner.py::AgentTaskRunner._prepare_tools`
  - `InMemoryTaskToolExecutor.__init__() -> None` - Starts with an empty call log.
  - `InMemoryTaskToolExecutor.execute(tool: ToolDefinition, context: ToolInvocationContext) -> ToolExecutionResult` *(async)* - Returns the locked interface or the arguments for the two known tools, otherwise a failure naming the tool.
- **class `RecordingToolExecutor`** *(dataclass)* - Test double that returns pre-configured results by tool name and records calls.
  - fields: `results_by_name`, `calls`
  - `RecordingToolExecutor.execute(tool: ToolDefinition, context: ToolInvocationContext) -> ToolExecutionResult` *(async)* - Logs the call and returns the configured result, or a failure naming the unconfigured tool.

---

### `tools/worktree_models.py` - record for an agent's git worktree

*20 lines · depends on: `foundations/contracts.py` · used by: `tools/delegation.py`, `tools/worktrees.py` · re-exported at the package root: 1 name(s)*

**Role in the workflow.** Returned by `AgentWorktreeManager`.

**Contents**

- **class `AgentWorktreeInfo`** *(pydantic model; bases: StrictModel)* - Slug, path, branch, base repository, creation time and optional agent id. · *Instantiated by:* `tools/worktrees.py::AgentWorktreeManager.create_worktree`
  - fields: `slug`, `path`, `branch`, `base_repository_path`, `created_at_utc`, `agent_id`

---

### `tools/worktrees.py` - git worktree isolation for concurrent agents

*187 lines · depends on: `tools/worktree_models.py` · used by: `tools/delegation.py` · re-exported at the package root: 2 name(s)*

**Role in the workflow.** Each concurrent agent gets its own checkout and branch so parallel edits cannot collide. The manager tracks only worktrees it created in this process.

**Contents**

- `validate_worktree_slug(slug: str) -> str` - Accepts a slug only if it is non-empty, at most 64 chars, relative, and every `/`-separated segment is letters, digits, dots, underscores or dashes (no `.` or `..`). · *Called by:* `tools/worktrees.py::AgentWorktreeManager.create_worktree`
- **class `AgentWorktreeManager`** *(class)* - Creates, lists and removes worktrees beneath one base directory.
  - `AgentWorktreeManager.__init__(base_dir: Path) -> None` - Stores the base directory, an empty tracking map, the per-slug locks and the per-repository locks.
  - `AgentWorktreeManager.create_worktree(repository_path: Path, slug: str, *, branch: str | None=None, agent_id: str | None=None) -> AgentWorktreeInfo` *(async)* - Validates the slug and serializes concurrent creates of the same slug; returns the tracked worktree if present, otherwise delegates to `_create_untracked`. · *Called by:* `tools/delegation.py::SubagentCoordinator.delegate`
  - `AgentWorktreeManager._create_untracked(repository_path: Path, slug: str, branch: str | None, agent_id: str | None) -> AgentWorktreeInfo` *(async)* - Refuses a slug that differs from a tracked one only by letter case and an existing untracked path, requires `repository_path` to be the repository root, then adds the worktree: a new branch from HEAD, or the existing branch of that name. The branch check and the `git worktree add` run under the repository's lock. · *Called within this file by:* `tools/worktrees.py::AgentWorktreeManager.create_worktree`
  - `AgentWorktreeManager.remove_worktree(slug: str) -> bool` *(async)* - Runs `git worktree remove --force` and untracks it; False if the slug is unknown. The command runs under the repository's lock. · *Called by:* `tools/delegation.py::SubagentCoordinator.delegate.cleanup`
  - `AgentWorktreeManager._repository_lock(repository: Path) -> asyncio.Lock` - The lock for one repository path, created on first use. `git worktree add` and `remove` read the other worktrees' administrative files, so two of them running at once in one repository can fail with `failed to read .git/worktrees/<slug>/commondir`; every git worktree command of a manager is serialized per repository. · *Called by:* `tools/worktrees.py::AgentWorktreeManager._create_untracked`, `tools/worktrees.py::AgentWorktreeManager.remove_worktree`
  - `AgentWorktreeManager.get_worktree(slug: str) -> AgentWorktreeInfo | None` - The tracked worktree for a slug, or None. · *No in-package callers (public API, entry point, or protocol hook).*
  - `AgentWorktreeManager.list_worktrees() -> list[AgentWorktreeInfo]` - Tracked worktrees sorted by slug. · *No in-package callers (public API, entry point, or protocol hook).*
- `_require_repository_root(repository: Path) -> None` *(async)* - Raises `ValueError` naming both paths when git reports a different top-level directory than the one given, so a worktree is never created in an enclosing repository by accident. · *Called by:* `tools/worktrees.py::AgentWorktreeManager._create_untracked`
- `_flatten_slug(slug: str) -> str` - Replaces `/` with `+` to make a single directory name. · *Called by:* `tools/worktrees.py::AgentWorktreeManager.create_worktree`
- `_run_git(*args: str, cwd: Path | str) -> tuple[int, str, str]` *(async)* - Runs git asynchronously with prompts disabled and returns (exit code, stdout, stderr). · *Called by:* `tools/worktrees.py::AgentWorktreeManager.create_worktree`, `tools/worktrees.py::AgentWorktreeManager.remove_worktree`
- `_now() -> str` - UTC ISO timestamp. · *Called within this file by:* `tools/worktrees.py::AgentWorktreeManager.create_worktree`

*Module-level names:* `_VALID_SLUG_SEGMENT`, `_MAX_SLUG_LENGTH`
