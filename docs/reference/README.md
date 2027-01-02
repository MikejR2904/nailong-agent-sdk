# nailong-agent-sdk - workflow and function reference

This is a complete, per-file description of `src/nailong_agent_sdk`: what every module is
for, what each class and function does, and where it sits in the end-to-end workflow. It
covers **350 files, 1136 classes and 4,563 functions** (methods and nested closures included).
The structure and signatures were extracted from the source with Python's `ast` module and
every item carries a hand-written description; `tests/test_reference_docs.py` fails if any
class or function lacks an entry or an entry names one that no longer exists.

**How to read it.** Start with the workflows below, then open the page for the folder you are
changing. Each file entry has a one-line role, a *Role in the workflow* paragraph, a *Contents*
list (every class, method and function with who calls it), and, where a file implements an
algorithm or has a known limitation, an *Algorithms & invariants* note. "Called by" lists are
static: they are shown only when a name is unique in the package, and protocol hooks, validators
and MCP tools have none.

To find where a bug comes from or where a feature belongs, start from the symptom in
[`../where-things-live.md`](../where-things-live.md).

## Scope

This package is the agent a backend calls. It runs one scoped agent task, or a graph of
them, enforces the permissions it is handed, records what happened and returns the result.
It does not own sessions, review gates, the approval of a specification or version locks:
the interface that calls it decides when to ask a human and what counts as approved. No
specialist role is built in either; the tools (`AgentDefinition.tools`), skills
(`ScopedAgentTask.skills`) and permissions (`CapabilityGrant`) arrive from the caller, and
an `OrchestrationPolicy` carries them for a multi-agent run.

Three mechanisms that act like gates remain because the agent loop needs them, and the
caller configures each: the output checks (an answer that fails the definition's output
schema goes back to the agent as an observation so it can correct itself, while a
verification gate registered in `agent/verification.py` that refuses it ends the run FAILED
with the gate's reason), the capability policy with typed tool approvals
(`tools/policy.py`, `tools/approvals.py`), and the plan and orchestration approval steps of
the controller, which the caller can answer at once.

## Layers

Folder-level imports, computed from the source (a folder is listed under what it imports):

```
foundations      imports nothing in the package: contracts, typed errors, PCKP optimiser,
                 atomic file IO, cycle finder
observability    foundations                      telemetry ledger, audit logs, metrics, profiler
specifications   foundations, observability       manifest -> trees -> evidence -> retrieval
memory           foundations, specifications      episodes, compaction, context projection
tools            foundations, observability, memory, state      tool definitions, policy, core tools
state            foundations, observability, tools              plan validator, graph, stores
agent            all of the above and integrations              BaseAgent, models, orchestrator
integrations     foundations, observability, tools, state, agent    Jev, LangChain, LangGraph
  adaptation     also developer_tools and starter; used by nothing  adapters for other agent SDKs
mcp              everything except integrations                 MCP server and client
developer_tools  foundations, observability, specifications, memory, tools, state, agent
                                                    catalogue, validate, inspect, diagnose, attribute
```

Two import cycles exist: `tools` with `state` (`tools/registry.py` imports `state/planning.py`;
`state/harness_coordinator.py` imports `tools/approvals.py`) and `agent` with `integrations`
(`agent/orchestrator` imports `integrations/jev/architecture.py`; the integrations import the
agent runtime). Neither is a loop between two modules; each works because the particular modules
involved import in a safe sequence. The package root imports nothing (it resolves names
lazily), so no module depends on its import order: every module imports cleanly as the first
import of a fresh interpreter, which the test suite checks for all of them.

## Workflow 1 - one agent task (`BaseAgent.run`)

1. **Validate and assemble.** The task is checked against the definition's input schema and the
   immutable prompt is built once (`memory/context.py`): identity, instructions, tool
   definitions, output schema, scoped task, skills.
2. **Open per-run state.** A fresh episode graph and episode store; the project state for
   `scope.boundaries["project_id"]` (else the task id); a profiler root span and the run's
   W3C trace id (the caller's, or a new one) stamped on every event; telemetry and
   audit entries `run-started`, `task-received`, `context-assembled`, `state-loaded`.
3. **Loop `iteration = 1..max_iterations`.** Stop if the run deadline passed (FAILED) or the
   caller cancelled (CANCELLED).
4. **Project context** (`ContextProjector.project`): compact episodes over budget, keep the
   newest observations that fit, and build the stubs of compacted episodes. With a semantic
   episode store (`SemanticCompactor`) the episodes PCKP did not keep are also archived,
   summarized and verified, on a worker thread under the run deadline and the cancellation
   token, and the verified summaries join the projection. Emit the `context-projected`
   event (and `semantic-compaction` when a pass ran) and the context metrics.
5. **Three guards** end the run BLOCKED before any model call: `CONTEXT_DEADLOCK` (nothing can
   be compacted), `PROJECT_STATE_BUDGET_EXCEEDED` (the stage fields alone exceed the 2,000-token
   view; decisions, questions and blockers are shortened or named instead) and `CONTEXT_BUDGET_EXCEEDED` (prompt plus state exceed the context budget); each is
   a typed failure carrying its numbers, as is every other FAILED or BLOCKED exit.
6. **Call the model** under the per-turn watchdog (streaming if a listener is set and the
   adapter supports it). A transient provider error (429, 5xx, connection) is retried: it
   becomes an `agent-error` observation, the run waits with exponential backoff (honouring
   `Retry-After`, capped) and repeats the turn at the cost of one iteration; any other error
   ends FAILED at once.
7. **Validate the response** as one of `final`, `blocked`, `tool-call`, `tool-batch`
   (`MODEL_TURN_INVALID` names up to five bad fields). Provider-reported usage becomes metrics.
8. **Act.** `blocked` ends BLOCKED. `final` is checked against the output schema (a mismatch
   becomes an observation and the loop continues), then the named verification gate (a
   rejection ends FAILED), then the run is COMPLETED. A tool turn runs a governed batch
   (Workflow 3) whose results become observations, episodes and project-state transitions.
9. **Terminate** (`_terminate`, the single exit): record the agent result in project state,
   escalate if the status is not COMPLETED and the definition names a target, seal the profile,
   emit telemetry and audit entries, return `AgentResult`.

### Recipe - accepting an output only when something outside the model agrees

`VerificationGate` is the extension point; the SDK ships no domain oracle. Two checks that need
no new API, composed so the run is COMPLETED only when both pass (the exit code of a
host-declared command through `ProcessSupervisor`, and the hash of a file the agent wrote):

```python
import hashlib

from nailong_agent_sdk import (
    AllOfVerificationGate,
    CallableVerificationGate,
    TelemetryAuthority,
    VerificationDecision,
    VerificationGateRegistry,
)


def exit_code(supervisor, template, cwd):
    async def check(context):
        record = await supervisor.execute(template, cwd=cwd)
        return VerificationDecision(
            record.successful,
            None if record.successful else f"{template} exited {record.return_code}",
            verifier_id=f"command:{template}",
            authority=TelemetryAuthority.TOOL,
            evidence={"return_code": record.return_code, "duration_ns": record.duration_ns},
        )

    return CallableVerificationGate(check)


def file_hash(path, digest):
    def check(context):
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        return VerificationDecision(
            actual == digest,
            None if actual == digest else f"{path.name} hashes to {actual[:12]}",
            verifier_id=f"sha256:{path.name}",
            authority=TelemetryAuthority.DETERMINISTIC,
            evidence={"expected": digest[:12], "actual": actual[:12]},
        )

    return CallableVerificationGate(check)


registry = VerificationGateRegistry()
registry.register(
    "release",
    AllOfVerificationGate(
        [exit_code(supervisor, "tests", workspace), file_hash(report, expected)],
        verifier_id="release-gate",
    ),
)
```

The `verification-completed` event records the composite's `verifier_id`, the member class
furthest from deterministic (`tool` here) and each member's outcome with its own evidence; a
rejection reads `<member>: <reason>`, and the run ends FAILED. A member gate that declares an
unknown `authority` or a blank `verifier_id` is refused when the composite is built, before any
member runs. The two checks were run against the final tree: with `exit-zero` and the right
hash the run completed with both members recorded, and with `exit-three` it failed with
`command:exit-three: exit-three exited 3`.

## Workflow 2 - what the model sees each turn

The Chat Completions adapter sends three messages plus any continuation:

* **system** - fixed instructions (untrusted proposal component, declared tools only, JSON
  `AgentTurn` otherwise, how to read the context below).
* **stable context** - task id and input, the immutable prompt, the output schema. It is
  byte-identical every turn so the provider's prompt cache can match the whole prefix.
* **volatile context** - the bounded *project state view*; the iteration number;
  `recent_observations` (the newest observations that fit the budget); `episode_summaries`
  (one line per retained episode); `compacted_episodes` (one-line stubs with a status and a
  `handle_id` for episodes whose content was dropped, within a 1,500-token allowance, newest
  first); `omitted_compacted_count`; and, only when a semantic episode store produced them,
  `semantic_summaries` (verified digests of groups of compacted episodes, each with the
  episode ids and journal handles it came from, at most 16 of each listed beside their
  counts, within a 1,200-token allowance) and `omitted_summary_count`.
* **continuation** - for providers that issued tool calls, the raw assistant tool calls and the
  matching bounded tool results, only for the latest batch.

Defaults: context budget 12,000 estimated tokens, episode budget 6,000, tool-result preview
1,024 characters, stub budget 1,500, stub summary 160 characters, semantic-summary budget
1,200, project-state view 2,000.
Estimates are characters divided by four. The model never sees raw tool output beyond the
preview: the full result is journalled and the model can fetch it with the `get_tool_result`
tool and a handle id.

**Compaction.** Episodes are OPEN, CLOSED or COMPACTED. When closed episodes exceed the episode
budget, the default strategy (exact PCKP, `foundations/optimization`) keeps a mandatory set
(the latest batch, active and open episodes, and
their prerequisites) and chooses the rest by solving a dependency-closed knapsack exactly
(a Pareto-frontier tree DP for rooted forests whose state count stays within 50,000, otherwise
branch and bound with a cap that degrades to BEST_EFFORT). Compacted episodes keep only a tombstone plus their summary; the
stub list keeps them findable.

**Semantic compaction** (opt-in: give the episode store a `SemanticCompactor`). PCKP's
choice is unchanged; what changes is what happens to the episodes it did not keep. They
keep their payloads until their group has been archived (`memory/episode_archive.py`:
content-addressed, read back and compared), summarized by the host's `EpisodeSummarizer`
(`ExtractiveEpisodeSummarizer` needs no model) and verified: the archive entries are
intact, dependencies resolve, every claim quotes its cited episodes verbatim, every failed
or blocked episode is mentioned, no number or identifier appears that the sources do not
contain, and the digest is small enough; an optional judge can then only veto. Only then
is the payload released and the record linked to its summary and archive entry. A group
that fails any step keeps its originals and is retried up to a limit; groups follow real
`depends_on` edges, never similarity. When more than 12 summaries are active they are
consolidated into parents (up to level 3, children kept for provenance), an optional
ceiling on active records and edges evicts archived, summarized records from the active
graph, and `rehydrate` (or `rehydration_token_budget`, for an action that consumes a
compacted episode) restores originals from the archive within a token budget.

## Workflow 3 - how a tool call is governed

`BaseAgent._execute_tool_call` rejects an undeclared tool (`TOOL_NOT_DECLARED`) and a missing
executor (`TOOL_EXECUTOR_MISSING`), each ending the run FAILED; arguments that violate the
declared JSON schema, or an action that consumes episodes that are unavailable, come back to the
model as a failed result so it can correct them. It then runs the pre-tool hooks (a denial ends
BLOCKED), then asks the agent's **tool authorizer**, if it has one, and only then the host's
`ToolExecutor` and the post-tool hooks, all under the tool watchdog. The authorizer is the point
where authority is decided: an authorizer that denies stops a custom executor before it is
called, one that raises refuses the call (`TOOL_AUTHORIZATION_FAILED`), and
`require_tool_authorization` defaults to true and fails a call (`TOOL_AUTHORIZER_MISSING`) whose
executor neither enforces authorization itself (`HarnessToolExecutor` does) nor has an authorizer.
`AgentTaskRunner` always sets one; a graph node sets one through
`GraphAgentBinding.tool_authorizer_factory` or uses a `HarnessToolExecutor`; a host that passes
`require_tool_authorization=False` with an executor of its own has chosen to run ungoverned (see
"Trust boundaries").

`CapabilityToolAuthorizer` (`tools/authorization.py`), which `HarnessToolExecutor` also holds and
whose stamp the executor accepts instead of asking twice, decides in this order: the tool must be
in the closed `HarnessToolRegistry` (`HARNESS_TOOL_UNKNOWN`); an approval of another run or node
is refused; `CapabilityPolicy` checks sensitive paths first, then the role's capability grant,
path containment and the approval (missing, pending, rejected, revoked, used up, or granted for
other arguments each have a reason); for a state-changing tool the approval is then consumed
inside the registry's transaction, so a single-use approval allows one call however many race for
it, and a consumption that cannot be recorded refuses the call. A pending approval returns a
`blocked` result (`TOOL_APPROVAL_REQUIRED`) and, once decided, `resume_run` re-opens the node, or
with `approval_mode` "wait" the call is held until a decision. Every grant, rejection, revocation,
expiry, consumption and denial is an `ApprovalEvent`, written to the hash-chained telemetry
ledger as `approval.<kind>`. An approver revokes over MCP with `revoke_run_approval` or
`revoke_task_approval`; an agent has no tool that grants or revokes anything. After the
authorizer the handler runs a core tool (`tools/core`), a supervised process
(`tools/supervisor.py`) or a sandbox backend. The result is stored in the journal, becomes an
episode and an observation with a handle, is reduced into project state, and is written to the
audit log and telemetry. `tool-batch-completed` lists every outcome and, for one that did not
succeed, its failure code and a message of at most 300 characters, so the reason a call never ran
(bad arguments, a denial) is in the ledger.

## Workflow 4 - several agents (`Orchestrator`)

`prepare` validates the plan, routes it single or multi-agent from deterministic thresholds (an
optional Jev advisory can only raise single to multi), compiles the execution plan and assigns
each task a profile, model, skills and tool subset from the user's policy. `submit_for_approval`
creates a controller and presents the plan; `approve` records the human decision;
`dispatch_and_execute` starts a graph run (`ControllerRuntime` -> `HarnessCoordinator` ->
`StateGraph`), builds and validates the host bindings, and runs waves: independent nodes run
concurrently up to the parallelism cap, each through `GraphAgentExecutor` -> a fresh `BaseAgent`;
results commit in node-id order and are reduced into project work items. Agents never exchange
conversation: lateral data moves only as typed discoveries and immutable values in the graph's
shared state, routed by exact reference to consumers that have not started. A failed node moves
the controller to bounded repair, then escalation. The orchestration ends FAILED, BLOCKED,
CANCELLED or EXECUTED according to the node statuses, and a controller cannot complete while a
node has not completed. An agent can also ask for exploration beyond the plan (Workflow 7).
A failure between two of the writes an operation makes (the run, then project state; the
controller, then the orchestration record) leaves the stores disagreeing. `reconcile` (MCP
`reconcile_orchestration` and `reconcile_controller`) derives each later store from the earlier
one, and `submit_for_approval`, `approve`, `cancel`, `dispatch_and_execute` and
`recover_execution` do it before they act, so retrying an operation that failed completes it.
After a crash, `recover_execution` continues a DISPATCHED orchestration: a node whose binding
is declared idempotent is replayed (elastic nodes included), any other interrupted node fails,
and the remaining waves run.

## Workflow 7 - exploring beyond the plan (elastic nodes)

An agent whose profile grants `graph.elastic.request` can declare the `request_elastic_node`
tool. Calling it queues a typed `ElasticSpawnRequest` (a request id, the scope it explores,
instructions, the reason, extra dependencies the agent can already see, and routing references
that may only narrow its own); the agent keeps working and finishes normally. When the node
completes, `GraphAgentExecutor` puts the queued requests in its `GraphNodeResult` and
`StateGraph.mark_terminal` judges them in the same commit that stores the result:

1. Each request is checked (unique id, visible dependencies, narrowing references, a free node
   id); an invalid one is refused and recorded, the rest continue.
2. The valid ones are checked together against the plan's caps, and the join counts: a batch of
   N requests costs N + 1 of `max_elastic_nodes` (default 3, so up to two requests fit by default).
   If they fit, the scheduler creates one exploration node per request
   (`elastic:<node>:<id>`, one level deeper) and one join (`join:<node>`) that waits for all
   of them, and puts the node's not-yet-started dependents behind the join. Every request
   gets a `GraphSpawnRecord`.
3. The children run in the following waves through `GraphAgentExecutor`, which builds their
   bindings (through the `Orchestrator`: the root's profile, model, skills, tools and
   capabilities, never more). A failed child does not stop the join; a blocked or cancelled
   one does.
4. The join resumes the requester: a fresh run of the same definition whose task text lists
   every child's status and output, marked as untrusted data. Dependents see the join's result.
5. A batch that exceeds the plan's depth or node cap is deferred as a whole: the join is blocked
   by its own result, so the controller cannot complete until someone calls
   `grant_elastic_capacity` (raise the caps and run the batch) or `decline_elastic_requests`
   (complete the join without running it). By default an agent is told at once when no room
   remains; a binding with `escalate_elastic_overflow` queues the request for that decision.
   Every run also has ceilings, which the orchestrator takes from `OrchestrationPolicy`, that
   bound a plan's caps and every grant. A batch that would pass a ceiling is never deferred:
   each of its requests is refused with `ELASTIC_NODE_CEILING_REACHED` or
   `ELASTIC_DEPTH_CEILING_REACHED`, and the agent is told at once.
6. **Siblings.** The agents of one wave run at the same time, so the scheduler keeps a per-wave
   ledger and hands each agent an `ElasticReservation`. `request_elastic_node` reserves the
   agent's whole queue (its requests plus the join) against what the other running agents
   already hold, first come, first served, and the receipt reports what is left. A node that
   does not complete gives its hold back. The commit stays the authority, but a request an
   agent was told is queued is not refused at commit because of a sibling.
7. **Crash.** A node persisted as RUNNING when the process died is replayed only when the
   caller names it or the replay policy accepts it (`GraphAgentExecutor.is_replayable`: the
   binding is declared idempotent, and an elastic node's binding is built from the factory
   for the check); every other one fails with `interrupted-non-idempotent`.
   `Orchestrator.recover_execution` does this for a DISPATCHED orchestration and runs the
   remaining waves.

## Workflow 5 - specification to retrievable evidence

`SpecificationPreprocessor` parses the manifest into source-preserving document trees;
`GroundedRetrievalService` ranks references (lexical or Qdrant) and re-verifies each against
local trees; `StructuralContextSelector` selects the required closure and packs optional
evidence with the exact PCKP solver. Nothing here approves, locks or versions a
specification: that belongs to the interface that calls the agent.

## Workflow 6 - evidence and integrity

| Evidence | Where it lives under the run root | Integrity mechanism |
|---|---|---|
| Telemetry events and metrics | `.agent-telemetry/` (SQLite, WAL) | per-run sequence plus previous-event hash |
| Audit transcript | `.agent-audit-logs/` (JSONL per run, Markdown on request) | previous-entry hash, fsync per entry, cross-process lock |
| Run profile | inside the result and telemetry | hash-sealed at `finish_run` |
| Full tool results | `.agent-tool-results/` | content hash in the handle (`verify-evidence` re-computes it) |
| Episode records | `.agent-memory/` | per-record state |
| Project state | `.agent-project-state/` | state hash plus hash-chained event file per revision, one cross-process lock per project |
| Graph runs | `.agent-runs/` | `run_hash` plus snapshot-named history-prefix hash, one cross-process lock per run |
| Approvals | `.agent-runs/<run>.approvals.json` | atomic replace under a cross-process lock |
| Controllers | `.agent-controllers/` | event-prefix hash named by the snapshot, one cross-process lock per controller |
| Orchestrations | `.agent-orchestrations/` | atomic replace under one cross-process lock per record, policy immutability |
| Run-head checkpoints | outside the run root, in a `CheckpointSink` (by default one file per run: `<destination>/<run>.checkpoints.jsonl`) | a signature (HMAC-SHA256, or a host signer) over the sequence and head hash of the telemetry and audit chains, appended under a lock, taken by the runtime when a `RunHeadCheckpointer` is configured and checked by `verify-checkpoints` against the run and, for a pruned run, retention's tombstone |
| Graph run-record anchors | outside the run root, in the same `CheckpointSink` (`<run>.run.checkpoints.jsonl`) | an HMAC-SHA256 signature over the run's history length, the hash of that history prefix and the record hash, appended when `HarnessCoordinator(anchorer=)` finishes `execute_run` and checked by `verify_run_anchor`; without it a record re-saved with consistent hashes passes the store's own check |
| Artifact write-log anchors | outside the workspace, in the same `CheckpointSink` (`<run>.artifacts.checkpoints.jsonl`) | an HMAC-SHA256 signature over the log's record count and head hash, appended when a task run ends (`anchor_artifacts_after_run`), every `checkpoint_interval_seconds` while it runs and when a graph node finishes (`GraphAgentBinding.artifact_store_factory`), and checked by `verify_artifact_anchor`; without it the log is tamper-evident only |

Each chain detects an edit in the middle; the artifact write log (`.agent-artifacts/history/writes.jsonl`) is chained the same way and checked by `ArtifactStore.verify_history`. The removal of the newest entries, or a rewrite that reseals a chain, is detected only against a record kept outside the run root: the tombstone anchor for the retention log, a signed anchor of the artifact write log (`anchor_artifact_log`) and a signed run-head checkpoint (`export_run_head_checkpoint`, `nailong-agent-sdk-dev checkpoint-run`) for a run. At the end of a run its `agent.profile-completed` event records the audit chain's head and a final `terminal-link` audit entry records that event's hash, so one intact store vouches for the other (`verify_terminal_link`); the link is an entry of its own so that a small audit payload bound cannot cut it. A run that retention pruned verifies as `pruned`, not `truncated`, when its tombstone holds the checkpoint's final heads. The runtime checkpoints by default: `AgentRuntimeServices.open` and `create_mcp_server` use `RunHeadCheckpointer.local` (a random key in `NAILONG_ANCHOR_HOME`, a sink per run root beside it) unless `checkpointer=` names another `RunHeadCheckpointer` (the MCP service: `AGENT_RUNTIME_CHECKPOINT_DIR` and `AGENT_RUNTIME_CHECKPOINT_KEY_FILE`) or `None` switches it off; `checkpoint-run` does it by hand.

Verifying the chains says whether the evidence can be trusted, not what the run did.
`nailong-agent-sdk-dev diagnose-run <root> <run-id>` (`diagnose_run`) reads the same ledgers and,
for a graph run, its record, and reports the terminal finding, the first problem and the first
error, and the failing nodes with the nodes each one held up; it writes nothing.

`nailong-agent-sdk-dev attribute-failure <root> <run-id>` (`attribute_failure`) goes one step
further. For a graph run it ranks the nodes that stopped it by how much of the stoppage each
explains (`responsibility`) and says what repairing each one alone would release
(`released_alone`) and what else it needs (`also_requires`); `--node <id>` explains why one
blocked node is blocked. For an agent run, and for the agent behind each of the ten most
responsible roots, it names the model turn in the audit transcript that issued the failing
call, produced the rejected output or reported itself blocked, and says plainly when the
failure came from a limit or the environment and no single decision caused it.
`nailong-agent-sdk-dev attribute-defect <dir> <path> --contains TEXT` (`attribute_defect`)
answers the file-level question: which write of an artifact introduced a defect, and which
agent, node, run, tool call and iteration made it.
`nailong-agent-sdk-dev attribute-result <root> <run-id> --contains TEXT` (`attribute_result_defect`)
answers the same question for a tool result: which result of an agent run first fails a check
you supply (a tool that reported success with a corrupted payload), and which model turn asked
for it. All three read only.
`attribute_lineage(run_root, workspace, run_id, check, is_defective_result=)` (a library call, no
command yet) follows data instead of the call stack. From the journal of a failing run it
recovers what the run retrieved, typed as an artifact version, a stored result fetched again
with `get_tool_result`, a registered command's output, a fetched page or a search, asks your
checks which are defective and follows every one, the first as the main path: an artifact to its writer and that
writer's own retrievals, a stored result to the run that recorded it, and a command output, page
or search to the call that retrieved it, where it stops because that data comes from outside the
SDK's records. It links the end of the trace to its model turn and names ambiguity instead of
guessing when several writes produced identical content. Every relation is labelled: a retrieval
that came before a write is *observed* and never causal, and with `infer_verbatim=True` an exact
repeat of a line is an *inferred* hint, also never causal; nothing is concluded from similarity.

## Trust boundaries - what the SDK enforces, what it only shows, and what it cannot touch

Three different things are easy to confuse. A **source-level guarantee** holds by construction
and is pinned by a test of the paths the test exercises. **Tamper evidence** shows that a record
was changed without preventing it. **Enforcement** stops an action before it happens. The SDK
does all three in different places, and only inside the boundaries below.

| What | How it works | Where it holds | Where it stops |
|---|---|---|---|
| No governed tool call runs without authority | `CapabilityToolAuthorizer` decides before the executor; a state-changing call consumes its approval first | Calls through `BaseAgent` with a `tool_authorizer` (always the case for `AgentTaskRunner`) and calls through `HarnessToolExecutor`; an agent or graph node with any other executor and no authorizer is refused by default | A host that passes `require_tool_authorization=False`; a custom tool whose side-effect class the host declared wrongly (tools bridged from MCP servers are classified `PROCESS`); whatever a registered command does with the host process's own privileges; a network call or a file write made outside the SDK's tools |
| A single-use approval allows one call | Consumption inside the registry's transaction (a cross-process lock on the approvals file) | One machine and one file system with working advisory locks; across threads and across registry instances on one file | Hosts that do not share the file; file systems without usable locks; an in-memory registry, which belongs to one process |
| An agent cannot grant or revoke its own approvals | No registered tool grants, revokes or authorizes; granting and revoking are host operations (`submit`, `revoke`, the approver credential over MCP) | The tools the SDK registers | A host that wires the approver credential or the registry into a tool it gives the agent |
| A changed record is noticed | Hash chains over telemetry, audit, artifact writes and graph history | An edit, insertion, deletion or reorder inside a record | Rewriting the whole chain (the hashes are unkeyed) and cutting the newest records |
| A rewritten or shortened record is noticed | Signed anchors and checkpoints kept outside the run root; `AgentRuntimeServices.open` and the MCP service create a local one by default (random key and sink under `NAILONG_ANCHOR_HOME`, `~/.nailong-agent-sdk` unless set) `RunHeadCheckpointer(tree_heads=True)` also publishes signed Merkle tree heads (`observability/transparency.py`), so a verifier with only a public key (`Ed25519Signer.verifier()`) can check one record's inclusion or that a newer head extends an older one from a proof of about 20 hashes, without reading the log; `HttpWitnessSink` keeps the heads in a remote append-only witness the writer cannot rewrite. `RecorderMirror` copies each record to a recorder in another process (`observability/recorder/`) that chains, stores and signs its own copy with a key the agent process never holds; `compare_with_recorder` then finds an edit, a deletion or a truncation of anything already sent, even when the local chain was resealed, and reads the lost records back. | Everything up to the newest anchor, taken at run end, every few seconds with `checkpoint_interval_seconds`, and at graph-node end | Writes after the newest anchor; an attacker who can rewrite both the evidence and the key or the sink; the default key and sink belong to the same OS user as the writer, so they cover a change made to the run root and not a process that can also read the anchor home; `checkpointer=None` or an unusable anchor home (logged with the path and the exception) leaves the run tamper-evident only |
| A crash does not corrupt the evidence | A torn final record is read as ending before it and discarded on the next append, with an `audit.tail-repaired` entry for the audit log; the artifact store can sync blob, manifests and log line (`durable=True`, set by the task runner when a checkpointer exists); audit entries and checkpoints are synced as written | Process death at any point of a write | A power loss can still drop what the operating system had not written; writes since the last checkpoint stay unprotected after any crash |
| A trace names where a defect came from | `attribute_lineage` over the tool-result journal, with every relation labelled observed or inferred | The retrievals the journal recorded: artifact reads, stored results, command outputs, fetched pages and searches | Data that reached a run by another path; an exact textual match is a hint and never causal; it needs the caller's checks |

None of this concerns what a model decides. The SDK records a model turn and can link a failure to
it; it does not judge the model's reasoning, and nothing in it makes a live model refuse a
request it should refuse. The batteries in `benchmarks/trust` (pre-registration v2) test the
rows above with scripted solvers and injected faults; a live-model run is a separate piece of
evidence that has not been made.

## Threat model - which evidence is protected, for how long, and what must live elsewhere

This section states what the SDK's integrity machinery assumes and what it cannot do. It
describes the code as it is; where a stronger guarantee needs something the SDK does not ship,
it says so.

### What each kind of protection means

* **Tamper evidence.** Every ledger is a hash chain (telemetry events, audit entries, artifact
  write log, graph run history). A change in the middle of a chain, an insertion, a reorder or a
  deletion in the middle is noticed by anyone who recomputes it. The hashes are unkeyed, so
  whoever can write the files can also recompute the whole chain: a rewrite that reseals it, and
  a cut that removes the newest records, leave a chain that verifies.
* **Anchoring.** A signed record of a chain's length and head hash, kept somewhere the writer of
  the chain cannot rewrite. Against it, a reseal, a truncation and a deletion of the newest
  records are noticed (`truncated`, `rewritten`, `missing`). Anchoring is what turns tamper
  evidence into detection of a rewrite.
* **Durability.** Surviving a crash is a separate property. Audit entries and checkpoints are
  synced as written, a torn final record is read as ending before it and repaired, and the
  artifact store syncs blob, manifests and log line when it runs with `durable=True` (the task
  runner does so whenever a checkpointer exists). A hash chain with no durable checkpoint cannot
  show that its newest records were lost in a crash.

### What is protected, and how long after the last checkpoint

| Evidence | Anchored by | Covered up to | Not covered |
|---|---|---|---|
| Telemetry chain and audit transcript of a run | signed run-head checkpoint (`RunHeadCheckpointer`) | the newest checkpoint: taken when a task run ends, when a graph node agent returns, and every `checkpoint_interval_seconds` while a task runs (no interval by default) | everything written after it. If the process dies before the first checkpoint, nothing outside the run root vouches for the run; with no interval a crash loses the whole run's protection. Cutting back exactly to a checkpoint is not detected (266 of 266 undetected in the crash battery) |
| Artifact write log | signed anchor (`anchor_artifact_log`) taken with the checkpoint | the newest anchor | writes after it; a file changed by anything but `ArtifactStore` has no record |
| Graph run record | `anchor_run_record`, taken when `execute_run` finishes | the final record of that execution | changes made while it runs |
| Tool-result journal | content hashes held by project-state evidence, checked by `verify_project_evidence` | an edit or deletion of a journal file whose hash a project-state event holds | the project-state events are not anchored: rewriting a file and the event that names it is not detected; a handle no event names has no hash to check |
| Retention | a hash-chained tombstone with final chain heads | the entries it covers | entries written after it; the tombstone is as independent as its place |

A change to evidence the checkpoint covers is detected only if the verifier has the key and the
sink the checkpoint was written with.

### Where the signing key and the anchors must live

The SDK signs with HMAC-SHA256: the same secret signs and verifies, so whoever holds it can
forge a checkpoint that matches rewritten evidence. Protection therefore reaches exactly as far as
the key and the sink are out of the writer's reach.

* **The default anchor** (`RunHeadCheckpointer.local`, used by `AgentRuntimeServices.open` and
  the MCP service when nothing else is passed) keeps a random key and the records under
  `NAILONG_ANCHOR_HOME`, outside the run root, owned by the same operating-system user that runs
  the agent. It protects against changes made to the run root alone: a bug, a tool or a model
  whose writes are bounded to the workspace, an editor, a restore of an old copy. It does not
  protect against a process of the same user, a compromised host, or anyone who can read that
  directory.
* **A host that must withstand a compromised host or a hostile operator** should not rely on a
  key readable by the writer's OS user. It should supply (a) a `CheckpointSigner` whose private key
  the writer cannot export, for example an asymmetric signer backed by a key-management service
  or hardware module, with only the public key given to verifiers, and (b) a `CheckpointSink`
  that appends to a remote service under credentials that can add records but not rewrite or
  delete them (an append-only or write-once store, or a transparency log). The signer and the
  sink are protocols (`CheckpointSigner`, `CheckpointSink`). The SDK ships an `Ed25519Signer`
  (needs the optional `cryptography` package; `verifier()` holds only the public key), an
  `HttpWitnessSink` whose append token cannot read, replace or delete, and a reference
  `WitnessServer`; it does not run a witness for you, and the key custody and the witness's own
  access control are the host's. Signed Merkle tree heads (`tree_heads=True`) let a verifier check
  a single record or an extension from a short proof. The recorder (`RecorderMirror`, `spawn_recorder`) keeps a signed
  copy of every record in another process, so a tool the host gave the agent that can edit or
  delete files under the run root cannot rewrite what the recorder already received; it does not
  protect against a process of the same account that can kill the recorder or delete its
  directory, which is why deployment on another account, container or machine is what makes it
  count. The MCP service takes a key file and a directory
  (`AGENT_RUNTIME_CHECKPOINT_KEY_FILE`, `AGENT_RUNTIME_CHECKPOINT_DIR`) and exits at start-up if
  the directory is inside the run root.
* **Trust anchors are not self-certifying.** An attacker who can rewrite both the evidence and its
  anchor is not resisted, whichever signer is used: keep the key and the sink on a machine or in
  a service the agent's host cannot write to, and keep the verifier's trust in the key outside
  the writer's reach as well.
* **If the anchor cannot be created** the service logs the path and the exception and runs
  tamper-evident only; `checkpointer=None` does the same on purpose.

### What is outside the SDK's control

* Anything done with the host process's own privileges: a tool the host registered, a command
  the host allowed, a library call, a network request, a file written outside `ArtifactStore`.
  The SDK sees only what passes its tool dispatch boundary, and only governs what the host puts
  behind it: a host that passes `require_tool_authorization=False` with an executor of its own
  has chosen to run ungoverned.
* A compromised host: root or the agent's own OS user can read the default key, delete the
  anchors, stop the process before the next checkpoint, replace the SDK or the verifier.
* Approvals across machines. Single-use consumption relies on a cross-process lock on the
  approvals file, so it holds on one machine and file system, not across hosts.
* Who an approver is. The approver credential separates roles, not people.
* What a model decides. The SDK records a turn and can link a failure to it; it does not judge the
  reasoning and cannot make a live model refuse. A live-model run supports no claim about how the
  boundary holds against a model that tries to cross it unless the model tried; the live runs so
  far did not.
* Power loss and storage that does not honour `fsync`.
* Confidentiality. Evidence is integrity-protected, not encrypted; audit payloads are redacted
  by pattern, and a long payload is kept by hash and preview (item 10 of [`../limits.md`](../limits.md)).

## Workflow 8 - calling the agent from a backend (`AgentTaskRunner`)

A backend sends three things to MCP `run_agent_task` (or `AgentTaskRunner.run`): an
`AgentDefinition` (identity, instructions, schemas, the tools the model may call, the model
binding with its fallbacks), a `ScopedAgentTask` (input, scope, acceptance criteria, skills) and
the run options. Everything else is a parameter too:

```json
{
  "model_endpoint": {"base_url": "https://api.example.com/v1", "api_key": "..."},
  "permissions": {
    "capabilities": ["filesystem.read", "draft.write", "mcp.backend"],
    "approved_capabilities": ["draft.write", "mcp.backend"]
  },
  "builtin_tools": ["read_file", "write_draft"],
  "declared_output_paths": ["report.md"],
  "mcp_servers": [{"name": "backend", "url": "https://backend.example/mcp",
                   "headers": {"Authorization": "Bearer ..."}}],
  "run_deadline_seconds": 600
}
```

1. The options are validated as a whole; a contradiction (an endpoint together with scripted
   turns, an MCP server whose `mcp.<name>` capability is not granted) is refused naming the
   field.
2. Options that start processes (`command_templates`, stdio MCP servers) are refused unless the
   operator started the service with `AGENT_RUNTIME_ALLOW_PROCESS_OPTIONS=1`.
3. The named MCP servers are connected and their tools are offered to the model as
   `mcp__<server>__<tool>`; a server that does not connect is named with the reason.
4. Every tool the definition (plus `builtin_tools`) declares must have an implementation, and
   each call goes through `CapabilityPolicy`: a capability that is not granted ends the run
   BLOCKED naming it, and a mutating or process capability also needs to be in
   `approved_capabilities`, or, with `permissions.approval_mode` `wait`, to be approved while
   the run is paused (`decide_task_approval`); a rejection, or no answer within
   `approval_timeout_seconds`, ends the run BLOCKED naming the approval.
5. File tools work inside the workspace (`workspaces/<task id>` unless `workspace` names another
   path below the service root).
6. The model is the OpenAI-compatible adapter for the definition's binding on the given
   endpoint; with fallbacks, each fallback adapter receives its own binding.
7. The result is the usual `AgentResult`. `cancel_agent_task` stops a running task and
   interrupts the model call, tool call or approval wait in flight; the files the run wrote
   are read back with `list_task_files` and `read_task_file`; a second run of the same task
   id is refused while one is running.

## Where do I change...?

| I want to | Start here |
|---|---|
| add a core tool | `tools/core/definitions.py` (schema), `tools/core/services.py` (dispatcher), `tools/registry.py` (capability and side-effect class) |
| define a specialist (its tools, skills, permissions) | nothing is built in: the caller passes `AgentDefinition.tools`, `ScopedAgentTask.skills` and a `CapabilityGrant`, or an `AgentExecutionProfile` inside an `OrchestrationPolicy` for a multi-agent run |
| change what a backend can pass for a run | `TaskRunOptions` and `AgentTaskRunner` in `agent/task_runner.py`; the MCP tool is a wrapper in `mcp/agent_tools.py` |
| gate a tool differently | `tools/policy.py` (`CapabilityPolicy`), `tools/approvals.py` |
| add a model provider | implement `AgentModel` (`agent/model.py`); use `agent/openai_compatible/chat.py` as the template; wrap several in `FailoverAgentModel` |
| change what the model sees | `agent/openai_compatible/chat.py::_chat_payload`, `memory/context_projection.py`, `foundations/contracts.py` (`ModelContext` fields live in `agent/model.py`) |
| change compaction | `memory/episode_store.py` (strategies), `memory/episode_scoring.py`, `foundations/optimization/` (solvers) |
| change how compacted episodes are summarized, verified, evicted or restored | `memory/semantic_compaction.py` (`SemanticCompactor` and its checks), `memory/episode_archive.py`, `SemanticCompactionPolicy` in `memory/episode_models.py`, `InMemoryEpisodeStore._semantic_pass` and `rehydrate` |
| add a verification gate | register on a `VerificationGateRegistry` (`agent/verification.py`); a gate may declare a `verifier_id`, an `authority` class and `evidence`, and `register_all_of` composes registered gates |
| record who decided an approval or a plan | pass a `DecisionSource` to `AgentTaskRunner.decide_approval`, `ApprovalRegistry.submit`, `ControllerRuntime.approve_plan`, `grant_elastic_capacity`, `decline_elastic_requests` or `Orchestrator.approve`; the MCP decision tools pass the principal |
| see who may do what | `nailong-agent-sdk-dev authority-matrix` or `authority_matrix()` (`mcp/authority_matrix.py`); the reducer's tables are in `state/project_state_engine.py` and the credential rules in `McpAuthorityPolicy.check` |
| keep proof outside the run root that a run was not cut short | `observability/run_checkpoints.py` (`export_run_head_checkpoint`, `verify_run_head_checkpoints`), `nailong-agent-sdk-dev checkpoint-run` and `verify-checkpoints` |
| have the runtime checkpoint every run when it ends | `agent/run_checkpointer.py` (`RunHeadCheckpointer`), `AgentRuntimeServices.open(checkpointer=)`, `AgentRuntimeServices.checkpoint_after_run`; for the MCP service `AGENT_RUNTIME_CHECKPOINT_DIR`, `AGENT_RUNTIME_CHECKPOINT_KEY_FILE` and `AGENT_RUNTIME_CHECKPOINT_SIGNER_ID` in `mcp/security.py` |
| keep checkpoints in a store other than a directory, or sign with another key scheme | implement `CheckpointSink` or `CheckpointSigner` (`observability/run_checkpoints.py`) |
| change how much of an audit payload is kept | `AuditTranscriptStore(max_payload_chars=)`, `AgentRuntimeServices.open(audit_max_payload_chars=)`, `AGENT_RUNTIME_AUDIT_MAX_PAYLOAD_CHARS` |
| add a project-state transition | `state/project_state_models.py` (`StateTransitionKind`), `ProjectStateReducer.apply` in `state/project_state_engine.py` |
| add a graph node kind or executor | `state/graph_models.py` (`GraphNodeKind`), the executor map passed to `execute_graph` |
| let agents explore beyond the plan, or change the elastic rules | `state/elastic.py` (requests, limits, admission checks), `StateGraph._apply_spawn_requests` (commit-time handling), `StateGraph._reserve_elastic` (per-wave ledger), `tools/elastic_requests.py` (agent queue), `agent/orchestrator/` (policy ceilings, derived bindings) |
| change what happens to nodes a crash interrupted | `StateGraph.recover_interrupted`, `GraphAgentExecutor.is_replayable`, `Orchestrator.recover_execution` |
| add a metric | `observability/metric_definitions.py` and the emit site (`record_metric_value`) |
| add an MCP tool | the matching `mcp/*_tools.py` `register_*` function, registering with `ctx.tool(server, name, exclusive=...)` |
| support a new specification format | `specifications/documents.py` (`DocumentFormat`) and `SpecificationPreprocessor._parse` |
| keep a run root from growing | `agent/retention.py` (`RunRetention.prune` with a `RetentionPolicy`), MCP `prune_runs`, `nailong-agent-sdk-dev prune-runs <root> --older-than-seconds N [--apply]` |
| fetch what a task wrote, or answer its approvals while it runs | `agent/task_files.py`, `AgentTaskRunner.workspace_for`, `approvals` and `decide_approval`; MCP `list_task_files`, `read_task_file`, `list_task_approvals`, `decide_task_approval` |
| debug a run | `nailong-agent-sdk-dev diagnose-run <root> <run-id or graph-run-id>` for where it first went wrong and what that held up; MCP `get_telemetry_events` / `get_audit_log` / `render_audit_transcript`, `nailong-agent-sdk-dev inspect-run <root> <run-id>` for the raw ledgers, or `nailong-agent-sdk-dev verify-evidence <root> <project-id>` |
| give a failure a typed code | the `AgentFailure(code=...)` at the exit in `agent/base_agent/agent.py` (a tool result carries it in `ToolExecutionResult.failure`); a graph node result carries it as a `failure-code:` diagnostic (`state/graph_models.py`) |
| change what a diagnosis reports | `developer_tools/diagnose.py` (`_EXTRACTORS` for the event types that become findings, `diagnose_graph` for roots and what they held up) |
| change how responsibility or a repair is computed | `developer_tools/attribute_failure.py` (`_tally`, `attribute_graph`) over the relation in `state/graph.py` (`root_cause_sets`, `released_by`, `blocking_path`) |
| change which failures are tied to a model decision | `developer_tools/decision_links.py` (`_CALL_CODES`, `_OUTPUT_CODES`, `_BLOCKED_CODES`, `_decision`) |
| find which tool result first went wrong | `nailong-agent-sdk-dev attribute-result <root> <run-id> --contains TEXT [--tool NAME]`, or `attribute_result_defect` with your own check; the results come from the journal under `.agent-tool-results/` |
| find the turn where a wrong value began | `nailong-agent-sdk-dev decision-origin <run_root> <run_id> <tool_call_id>`, or `decision_origin`; `attribute_root_cause` attaches it to the primary cause |
| read what the model said on the way to a bad call | `nailong-agent-sdk-dev reasoning-layout <run_root> <run_id> <tool_call_id>`, or `reasoning_layout`; `attribute_root_cause` attaches it |
| check each task of a team before its result is used | `run_team(check=...)`, with `review_with` for a reviewing agent and `TeamControl` to withdraw a result while the team runs |
| find which later runs received a bad result | `nailong-agent-sdk-dev trace-impact <run_root> <workspace> <run_id> [--from-call ID]`, or `trace_impact` with your own check |
| find who wrote a defect into a file | `nailong-agent-sdk-dev attribute-defect <dir> <path> --contains TEXT`, or `attribute_defect` with your own check; the history behind it is `ArtifactStore.history` |
| change what a write records about its writer | `tools/registry.py` (`HarnessToolExecutor.execute` builds the writer fields) and `tools/core/services.py` (`CoreToolDispatcher._manifest`) |

## Glossary

* **Episode** - one tool call and its result as a unit of memory; *exploratory* (read-only) or
  *action* (consumes other episodes). **Observation** - the model-facing message about a call.
* **Projection** - the bounded view of memory and state built for one turn. **Compaction** -
  dropping an episode's content while keeping a tombstone. **Stub** - the one-line, handle-bearing
  residue of a compacted episode. **Handle** - an opaque id of a journalled full result.
* **Semantic summary** - a verified, provenance-carrying digest of compacted episodes
  (`SemanticEpisodeSummary`): derived text that names its source episodes, their archived
  snapshots and journal handles, and is never evidence in itself. **Archive** - the
  content-addressed store of original episode snapshots. **Rehydration** - restoring an
  archived episode to live.
* **Wave** - the set of graph nodes that are runnable together. **Controller** - the vertical
  state machine (plan, approval, dispatch, repair, escalation). **Harness** - the deterministic
  runtime around the model: policy, journal, state, audit.
* **Discovery** - a closed, source-backed lateral finding published into graph state.
* **PCKP** - precedence-constrained knapsack: choose items under a budget when picking an item
  requires its prerequisites.

## File index

| File | Lines | Role |
|---|---:|---|
| [`__init__.py`](root.md#__init__py---the-public-api-surface-lazy-re-exports) | 931 | the public API surface (lazy re-exports) |
| [`agent/__init__.py`](agent.md#agent__init__py---package-marker-for-agent-execution) | 3 | package marker for agent execution |
| [`agent/anthropic_messages/__init__.py`](agent.md#agentanthropic_messages__init__py---public-surface-of-the-anthropic-messages-adapter) | 21 | public surface of the Anthropic Messages adapter |
| [`agent/anthropic_messages/endpoint.py`](agent.md#agentanthropic_messagesendpointpy---host-owned-connection-data-for-the-anthropic-messages-api) | 68 | host-owned connection data for the Anthropic Messages API |
| [`agent/anthropic_messages/messages.py`](agent.md#agentanthropic_messagesmessagespy---messages-api-adapter-for-the-agent-model-contract) | 515 | Messages API adapter for the agent model contract |
| [`agent/anthropic_messages/stream.py`](agent.md#agentanthropic_messagesstreampy---fold-messages-api-server-sent-events-into-one-response) | 154 | fold Messages API server-sent events into one response |
| [`agent/base_agent/__init__.py`](agent.md#agentbase_agent__init__py---public-surface-of-the-baseagent-runtime-package) | 30 | public surface of the BaseAgent runtime package |
| [`agent/base_agent/agent.py`](agent.md#agentbase_agentagentpy---the-single-task-agent-loop) | 2636 | the single-task agent loop |
| [`agent/base_agent/context_metrics.py`](agent.md#agentbase_agentcontext_metricspy---the-metrics-about-a-steps-context) | 103 | the metrics about a step's context |
| [`agent/base_agent/context_room.py`](agent.md#agentbase_agentcontext_roompy---how-much-of-the-context-budget-the-working-memory-may-fill) | 76 | how much of the context budget the working memory may fill |
| [`agent/base_agent/failure_table.py`](agent.md#agentbase_agentfailure_tablepy---what-a-run-does-about-each-kind-of-failure) | 133 | what a run does about each kind of failure |
| [`agent/base_agent/progress.py`](agent.md#agentbase_agentprogresspy---what-one-run-carries-from-step-to-step) | 62 | what one run carries from step to step |
| [`agent/base_agent/types.py`](agent.md#agentbase_agenttypespy---small-value-types-used-by-the-baseagent-loop) | 99 | small value types used by the BaseAgent loop |
| [`agent/continuity.py`](agent.md#agentcontinuitypy---write-a-call-down-before-it-runs-and-a-beat-while-the-run-is-alive) | 146 | write a call down before it runs and a beat while the run is alive |
| [`agent/cost_model.py`](agent.md#agentcost_modelpy---token-prices-per-call-and-per-run-cost-and-prefix-cache-forecasting) | 261 | token prices, per-call and per-run cost, and prefix-cache forecasting |
| [`agent/definition_digest.py`](agent.md#agentdefinition_digestpy---digests-of-an-agents-configured-identity-recorded-with-each-run) | 27 | digests of an agent's configured identity, recorded with each run |
| [`agent/elastic_context.py`](agent.md#agentelastic_contextpy---bounded-task-text-for-exploration-and-continuation-nodes) | 105 | bounded task text for exploration and continuation nodes |
| [`agent/evidence_profile/__init__.py`](agent.md#agentevidence_profile__init__py---package-entry-for-the-evidence-profile-re-exports-its-public-names) | 55 | package entry for the evidence profile: re-exports its public names |
| [`agent/evidence_profile/build.py`](agent.md#agentevidence_profilebuildpy---turning-settings-into-keys-sink-clients-authority-and-roots) | 282 | turning settings into keys, sink, clients, authority and roots |
| [`agent/evidence_profile/assurance.py`](agent.md#agentevidence_profileassurancepy---say-where-a-verified-runs-checkpoints-are-kept-and-what-that-cannot-catch) | 110 | say where a verified run's checkpoints are kept and what that cannot catch |
| [`agent/evidence_profile/checks.py`](agent.md#agentevidence_profilecheckspy---the-checks-run-on-a-run-one-function-each) | 1076 | the checks run on a run, one function each |
| [`agent/evidence_profile/checks_continuity.py`](agent.md#agentevidence_profilechecks_continuitypy---evidence-checks-for-write-ahead-calls-heartbeats-sandbox-profiles-retention-minimums-and-witness-cosignatures) | 313 | evidence checks for write-ahead calls, heartbeats, sandbox profiles, retention minimums and witness cosignatures |
| [`agent/evidence_profile/checks_outside.py`](agent.md#agentevidence_profilechecks_outsidepy---what-a-second-writer-changes-runs-this-machine-lost-and-model-calls-a-gateway-saw) | 142 | what a second writer changes: runs this machine lost and model calls a gateway saw |
| [`agent/evidence_profile/local.py`](agent.md#agentevidence_profilelocalpy---check-a-run-against-its-own-local-checkpoints) | 88 | check a run against its own local checkpoints |
| [`agent/evidence_profile/profile.py`](agent.md#agentevidence_profileprofilepy---the-evidence-profile-checkpointer-recorder-mirror-and-verification) | 150 | the evidence profile: checkpointer, recorder mirror and verification |
| [`agent/evidence_profile/triage.py`](agent.md#agentevidence_profiletriagepy---group-evidence-findings-into-incidents-give-each-pass-its-standing-and-order-what-to-act-on) | 357 | group evidence findings into incidents, give each pass its standing and order what to act on |
| [`agent/evidence_profile/settings.py`](agent.md#agentevidence_profilesettingspy---what-an-evidence-profile-is-told) | 103 | what an evidence profile is told |
| [`agent/graph_agent_executor.py`](agent.md#agentgraph_agent_executorpy---runs-registered-baseagent-bindings-as-graph-nodes) | 338 | runs registered BaseAgent bindings as graph nodes |
| [`agent/model.py`](agent.md#agentmodelpy---provider-neutral-model-contract-streaming-events-and-failover) | 456 | provider-neutral model contract, streaming events and failover |
| [`agent/model_call_comparison.py`](agent.md#agentmodel_call_comparisonpy---compare-a-runs-recorded-model-calls-with-a-gateways-own-ledger) | 244 | compare a run's recorded model calls with a gateway's own ledger |
| [`agent/model_recording.py`](agent.md#agentmodel_recordingpy---record-each-model-turn-so-a-run-can-be-served-back-from-its-record) | 752 | record each model turn so a run can be served back from its record |
| [`agent/model_replay.py`](agent.md#agentmodel_replaypy---serve-recorded-model-turns-and-tool-results-back-and-measure-how-well-a-model-reproduces-them) | 472 | serve recorded model turns and tool results back and measure how well a model reproduces them |
| [`agent/openai_compatible/__init__.py`](agent.md#agentopenai_compatible__init__py---public-surface-of-the-openai-compatible-adapters) | 42 | public surface of the OpenAI-compatible adapters |
| [`agent/openai_compatible/chat.py`](agent.md#agentopenai_compatiblechatpy---chat-completions-adapter-for-the-agent-model-contract) | 1142 | Chat Completions adapter for the agent model contract |
| [`agent/openai_compatible/embeddings.py`](agent.md#agentopenai_compatibleembeddingspy---synchronous-embedding-provider-for-retrieval-indexes) | 68 | synchronous embedding provider for retrieval indexes |
| [`agent/openai_compatible/transport.py`](agent.md#agentopenai_compatibletransportpy---json-http-transports-and-endpoint-configuration) | 550 | JSON HTTP transports and endpoint configuration |
| [`agent/openai_compatible/vision.py`](agent.md#agentopenai_compatiblevisionpy---image-proposals-through-a-verified-byte-loader) | 163 | image proposals through a verified byte loader |
| [`agent/orchestrator/__init__.py`](agent.md#agentorchestrator__init__py---public-surface-of-the-orchestrator-package) | 31 | public surface of the orchestrator package |
| [`agent/orchestrator/models.py`](agent.md#agentorchestratormodelspy---user-owned-orchestration-policy-request-and-record-contracts) | 319 | user-owned orchestration policy, request and record contracts |
| [`agent/orchestrator/orchestrator.py`](agent.md#agentorchestratororchestratorpy---deterministic-composition-of-policy-plan-controller-and-graph-execution) | 1096 | deterministic composition of policy, plan, controller and graph execution |
| [`agent/orchestrator/state_store.py`](agent.md#agentorchestratorstate_storepy---atomic-local-persistence-of-orchestration-records-and-policies) | 119 | atomic local persistence of orchestration records and policies |
| [`agent/periodic_checkpoints.py`](agent.md#agentperiodic_checkpointspy---signed-checkpoints-and-artifact-anchors-taken-while-a-run-is-going) | 102 | signed checkpoints and artifact anchors taken while a run is going |
| [`agent/provider_context.py`](agent.md#agentprovider_contextpy---the-provider-neutral-request-context-every-model-adapter-builds-its-messages-from) | 151 | the provider-neutral request context every model adapter builds its messages from |
| [`agent/references.py`](agent.md#agentreferencespy---reference-identity-and-an-approved-inputs-gate) | 205 | reference identity and an approved-inputs gate |
| [`agent/retention_bodies.py`](agent.md#agentretention_bodiespy---remove-the-stored-model-turn-bodies-of-pruned-runs) | 101 | remove the stored model-turn bodies of pruned runs |
| [`agent/retention.py`](agent.md#agentretentionpy---opt-in-pruning-of-finished-runs-with-a-hash-chained-tombstone-for-each) | 748 | opt-in pruning of finished runs with a hash-chained tombstone for each |
| [`agent/retention_anchor.py`](agent.md#agentretention_anchorpy---anchors-of-the-tombstone-chains-head-kept-outside-the-run-root) | 179 | anchors of the tombstone chain's head, kept outside the run root |
| [`agent/retention_inventory.py`](agent.md#agentretention_inventorypy---read-only-inventory-of-every-persistent-resource-class-under-a-run-root) | 980 | read-only inventory of every persistent resource class under a run root |
| [`agent/run_checkpointer.py`](agent.md#agentrun_checkpointerpy---opt-in-signed-checkpoints-of-a-runs-chain-heads-taken-when-a-run-ends) | 183 | opt-in signed checkpoints of a run's chain heads, taken when a run ends |
| [`agent/run_recording.py`](agent.md#agentrun_recordingpy---what-an-agent-run-records-wherever-the-agent-was-built) | 101 | what an agent run records, wherever the agent was built |
| [`agent/runtime.py`](agent.md#agentruntimepy---composition-root-for-the-durable-stores-around-an-agent) | 288 | composition root for the durable stores around an agent |
| [`agent/task_files.py`](agent.md#agenttask_filespy---bounded-paged-listing-and-reading-of-the-files-an-agent-task-left-in-its-workspace) | 213 | bounded, paged listing and reading of the files an agent task left in its workspace |
| [`agent/task_runner.py`](agent.md#agenttask_runnerpy---caller-driven-task-runner-model-tools-permissions-and-limits-all-come-from-the-caller) | 1163 | caller-driven task runner: model, tools, permissions and limits all come from the caller |
| [`agent/verification.py`](agent.md#agentverificationpy---host-registered-bounded-output-acceptance-gates) | 529 | host-registered, bounded output-acceptance gates |
| [`agent/verifier_calibration.py`](agent.md#agentverifier_calibrationpy---a-signed-record-of-how-far-a-verifier-can-be-trusted-and-a-gate-that-refuses-one-without-it) | 596 | a signed record of how far a verifier can be trusted, and a gate that refuses one without it |
| [`agent/wire_log.py`](agent.md#agentwire_logpy---what-an-adapter-really-sent-and-received-during-one-model-turn) | 77 | what an adapter really sent and received during one model turn |
| [`developer_tools/__init__.py`](developer_tools.md#developer_tools__init__py---public-surface-of-the-developer-utilities) | 442 | public surface of the developer utilities |
| [`developer_tools/files_behind_result.py`](developer_tools.md#developer_toolsfiles_behind_resultpy---which-files-a-rejected-tool-result-rests-on-who-wrote-them-and-which-had-to-change) | 179 | which files a rejected tool result rests on, who wrote them and which had to change |
| [`developer_tools/agent_handoffs.py`](developer_tools.md#developer_toolsagent_handoffspy---the-handoffs-between-agent-runs-with-both-sides-compared) | 207 | the handoffs between agent runs, with both sides compared |
| [`developer_tools/assumption_audit.py`](developer_tools.md#developer_toolsassumption_auditpy---find-the-choices-a-run-made-that-its-agent-did-not-declare-and-compare-the-two) | 825 | find the choices a run made that its agent did not declare, and compare the two |
| [`developer_tools/assumption_bench.py`](developer_tools.md#developer_toolsassumption_benchpy---a-benchmark-of-undeclared-assumptions-whose-answers-are-known-by-construction) | 217 | a benchmark of undeclared assumptions whose answers are known by construction |
| [`developer_tools/assumption_extractors.py`](developer_tools.md#developer_toolsassumption_extractorspy---two-more-extractors-for-the-assumption-audit-the-shape-of-the-output-and-the-agents-own-reasoning) | 145 | two more extractors for the assumption audit: the shape of the output and the agent's own reasoning |
| [`developer_tools/assumption_match.py`](developer_tools.md#developer_toolsassumption_matchpy---how-a-finding-is-compared-with-another-finding-and-with-a-declaration-in-layers) | 186 | how a finding is compared with another finding and with a declaration, in layers |
| [`developer_tools/attribute_defect.py`](developer_tools.md#developer_toolsattribute_defectpy---which-write-of-an-artifact-introduced-a-defect-and-which-agent-made-it) | 286 | which write of an artifact introduced a defect, and which agent made it |
| [`developer_tools/attribute_failure.py`](developer_tools.md#developer_toolsattribute_failurepy---which-failure-and-which-model-decision-stopped-a-run) | 390 | which failure, and which model decision, stopped a run |
| [`developer_tools/attribute_lineage.py`](developer_tools.md#developer_toolsattribute_lineagepy---trace-a-failing-run-back-through-what-it-read-to-the-write-or-the-retrieval-that-began-it) | 329 | trace a failing run back through what it read to the write or the retrieval that began it |
| [`developer_tools/attribute_result.py`](developer_tools.md#developer_toolsattribute_resultpy---which-tool-result-of-an-agent-run-first-failed-the-callers-check-and-which-model-turn-asked-for-it) | 207 | which tool result of an agent run first failed the caller's check, and which model turn asked for it |
| [`developer_tools/attribute_root_cause.py`](developer_tools.md#developer_toolsattribute_root_causepy---one-ranked-answer-to-where-a-failed-run-began) | 1312 | one ranked answer to where a failed run began |
| [`developer_tools/blame_proof.py`](developer_tools.md#developer_toolsblame_proofpy---prove-or-reject-a-blamed-turn-by-experiment) | 266 | prove or reject a blamed turn by experiment |
| [`developer_tools/blame_replay.py`](developer_tools.md#developer_toolsblame_replaypy---does-the-failure-go-away-when-the-blamed-turn-is-put-right) | 350 | does the failure go away when the blamed turn is put right |
| [`developer_tools/catalog.py`](developer_tools.md#developer_toolscatalogpy---public-api-catalogue-generation) | 88 | public API catalogue generation |
| [`developer_tools/cause_claim.py`](developer_tools.md#developer_toolscause_claimpy---an-explanation-of-a-failure-checked-against-the-run-it-explains) | 338 | an explanation of a failure, checked against the run it explains |
| [`developer_tools/cli.py`](developer_tools.md#developer_toolsclipy---the-nailong-agent-sdk-dev-command-line) | 1135 | the `nailong-agent-sdk-dev` command line |
| [`developer_tools/decision_links.py`](developer_tools.md#developer_toolsdecision_linkspy---which-model-turn-a-failing-finding-traces-back-to) | 355 | which model turn a failing finding traces back to |
| [`developer_tools/decision_records.py`](developer_tools.md#developer_toolsdecision_recordspy---the-verdicts-and-approvals-a-run-recorded) | 220 | the verdicts and approvals a run recorded |
| [`developer_tools/decision_trace.py`](developer_tools.md#developer_toolsdecision_tracepy---check-that-what-an-agent-declared-before-each-call-agrees-with-the-record) | 530 | check that what an agent declared before each call agrees with the record |
| [`developer_tools/decision_origin.py`](developer_tools.md#developer_toolsdecision_originpy---where-the-values-of-one-tool-call-were-first-stated) | 247 | where the values of one tool call were first stated |
| [`developer_tools/decision_sampling.py`](developer_tools.md#developer_toolsdecision_samplingpy---ask-a-model-the-same-question-again-and-see-which-of-its-choices-were-not-forced) | 184 | ask a model the same question again, and see which of its choices were not forced |
| [`developer_tools/diagnose.py`](developer_tools.md#developer_toolsdiagnosepy---where-a-run-first-went-wrong-what-ended-it-and-what-it-held-up) | 734 | where a run first went wrong, what ended it and what it held up |
| [`developer_tools/fault_set.py`](developer_tools.md#developer_toolsfault_setpy---name-several-faults-of-a-run-and-find-which-decided-it) | 403 | name several faults of a run and find which decided it |
| [`developer_tools/inspect.py`](developer_tools.md#developer_toolsinspectpy---read-only-run-evidence-inspection) | 226 | read-only run evidence inspection |
| [`developer_tools/lineage_records.py`](developer_tools.md#developer_toolslineage_recordspy---the-inputs-and-artifact-reads-a-runs-journal-holds-typed) | 375 | the inputs and artifact reads a run's journal holds, typed |
| [`developer_tools/lineage_walk.py`](developer_tools.md#developer_toolslineage_walkpy---follow-every-defective-input-of-a-run-to-the-origin-its-records-support) | 506 | follow every defective input of a run to the origin its records support |
| [`developer_tools/matcher_calibration.py`](developer_tools.md#developer_toolsmatcher_calibrationpy---fit-the-audits-word-share-thresholds-to-pairs-of-texts-a-person-or-a-specification-labelled) | 273 | fit the audit's word-share thresholds to pairs of texts a person or a specification labelled |
| [`developer_tools/model_record.py`](developer_tools.md#developer_toolsmodel_recordpy---check-that-a-runs-recorded-model-turns-are-intact) | 339 | check that a run's recorded model turns are intact |
| [`developer_tools/quality.py`](developer_tools.md#developer_toolsqualitypy---closed-ruff-quality-check) | 92 | closed Ruff quality check |
| [`developer_tools/reasoning_retention.py`](developer_tools.md#developer_toolsreasoning_retentionpy---remove-the-reasoning-bodies-of-a-finished-run-that-nothing-is-likely-to-need-and-say-so) | 334 | remove the reasoning bodies of a finished run that nothing is likely to need, and say so |
| [`developer_tools/prov_export.py`](developer_tools.md#developer_toolsprov_exportpy---export-a-runs-provenance-as-w3c-prov-json-with-its-approvals-and-delegation-chain) | 299 | export a run's provenance as W3C PROV-JSON with its approvals and delegation chain |
| [`developer_tools/reasoning_layout.py`](developer_tools.md#developer_toolsreasoning_layoutpy---what-a-model-said-on-the-way-to-one-tool-call-turn-by-turn) | 383 | what a model said on the way to one tool call, turn by turn |
| [`developer_tools/reasoning_trace.py`](developer_tools.md#developer_toolsreasoning_tracepy---read-the-reasoning-a-run-recorded-and-find-where-a-piece-of-text-first-entered-it) | 294 | read the reasoning a run recorded, and find where a piece of text first entered it |
| [`developer_tools/replay_repair.py`](developer_tools.md#developer_toolsreplay_repairpy---would-one-change-at-one-turn-have-made-the-final-state-pass-by-running-the-record-again) | 593 | would one change at one turn have made the final state pass, by running the record again |
| [`developer_tools/requirement_trace.py`](developer_tools.md#developer_toolsrequirement_tracepy---check-that-what-a-run-wrote-serves-a-requirement-or-a-declared-assumption) | 794 | check that what a run wrote serves a requirement or a declared assumption |
| [`developer_tools/state_repair.py`](developer_tools.md#developer_toolsstate_repairpy---would-restoring-an-earlier-version-have-made-the-final-state-pass) | 424 | would restoring an earlier version have made the final state pass |
| [`developer_tools/trace_artifacts.py`](developer_tools.md#developer_toolstrace_artifactspy---trace-any-artifact-to-its-sources-and-check-a-runs-records-for-gaps) | 638 | trace any artifact to its sources and check a run's records for gaps |
| [`developer_tools/trace_impact.py`](developer_tools.md#developer_toolstrace_impactpy---every-run-that-received-something-a-bad-run-produced) | 325 | every run that received something a bad run produced |
| [`developer_tools/trail.py`](developer_tools.md#developer_toolstrailpy---read-trail-traces-judge-spans-with-a-model-and-score-the-judgements) | 355 | read TRAIL traces, judge spans with a model and score the judgements |
| [`developer_tools/typed_values.py`](developer_tools.md#developer_toolstyped_valuespy---read-values-as-typed-normalised-values-and-say-whether-a-number-follows-from-the-given-ones) | 323 | read values as typed, normalised values and say whether a number follows from the given ones |
| [`developer_tools/validate.py`](developer_tools.md#developer_toolsvalidatepy---contract-file-validation) | 97 | contract-file validation |
| [`developer_tools/memory_effect.py`](developer_tools.md#developer_toolsmemory_effectpy---what-a-remembered-item-did-in-a-run) | 398 | what a remembered item did in a run |
| [`developer_tools/stated_reasons.py`](developer_tools.md#developer_toolsstated_reasonspy---what-the-action-of-a-turn-rested-on-against-the-reason-given-for-it) | 368 | what the action of a turn rested on, against the reason given for it |
| [`developer_tools/redo_report.py`](developer_tools.md#developer_toolsredo_reportpy---find-where-a-wrong-text-came-from-for-a-live-team) | 67 | find where a wrong text came from, for a live team |
| [`developer_tools/recorded_coverage.py`](developer_tools.md#developer_toolsrecorded_coveragepy---what-the-recorder-of-a-run-could-not-see) | 33 | what the recorder of a run could not see |
| [`developer_tools/turning_point.py`](developer_tools.md#developer_toolsturning_pointpy---belief-about-the-turn-that-spoilt-a-run) | 105 | belief about the turn that spoilt a run |
| [`foundations/__init__.py`](foundations.md#foundations__init__py---package-marker-for-the-dependency-free-layer) | 4 | package marker for the dependency-free layer |
| [`foundations/agreement.py`](foundations.md#foundationsagreementpy---agreement-between-raters-what-each-rater-gets-right-and-calibration-of-scores) | 386 | agreement between raters, what each rater gets right, and calibration of scores |
| [`foundations/atomic_io.py`](foundations.md#foundationsatomic_iopy---crash-safe-file-publication-exclusive-claims-and-cross-process-locks) | 174 | crash-safe file publication, exclusive claims and cross-process locks |
| [`foundations/benchmarks.py`](foundations.md#foundationsbenchmarkspy---reproducible-exact-vs-greedy-pckp-benchmark-harness) | 88 | reproducible exact-vs-greedy PCKP benchmark harness |
| [`foundations/contracts.py`](foundations.md#foundationscontractspy---the-serializable-baseagent-contract-definitions-tasks-turns-results-context-types) | 534 | the serializable BaseAgent contract: definitions, tasks, turns, results, context types |
| [`foundations/dependency_graph.py`](foundations.md#foundationsdependency_graphpy---deterministic-cycle-and-blast-radius-traversal-over-dependent-prerequisite-edges) | 104 | deterministic cycle and blast-radius traversal over (dependent, prerequisite) edges |
| [`foundations/detached.py`](foundations.md#foundationsdetachedpy---run-a-blocking-call-on-a-daemon-thread-that-the-awaiting-task-may-abandon) | 42 | run a blocking call on a daemon thread that the awaiting task may abandon |
| [`foundations/errors.py`](foundations.md#foundationserrorspy---typed-sdk-errors-and-secretreasoning-redaction-for-durable-records) | 285 | typed SDK errors and secret/reasoning redaction for durable records |
| [`foundations/hashing.py`](foundations.md#foundationshashingpy---canonical-json-encodings-sha-256-digests-and-the-token-estimate) | 56 | canonical JSON encodings, SHA-256 digests and the token estimate |
| [`foundations/identifiers.py`](foundations.md#foundationsidentifierspy---identifier-validation-injective-file-names-and-collision-free-sequential-ids) | 90 | identifier validation, injective file names and collision-free sequential ids |
| [`foundations/jcs.py`](foundations.md#foundationsjcspy---rfc-8785-json-canonicalization-for-evidence-hashes-and-signatures) | 127 | RFC 8785 JSON canonicalization for evidence hashes and signatures |
| [`foundations/json_limits.py`](foundations.md#foundationsjson_limitspy---depth-bound-for-untrusted-json-like-payloads) | 28 | depth bound for untrusted JSON-like payloads |
| [`foundations/logging.py`](foundations.md#foundationsloggingpy---opt-in-stdlib-logging-namespace-for-the-few-paths-outside-structured-telemetry) | 25 | opt-in stdlib logging namespace for the few paths outside structured telemetry |
| [`foundations/optimization/__init__.py`](foundations.md#foundationsoptimization__init__py---re-exports-the-pckp-models-and-solvers) | 17 | re-exports the PCKP models and solvers |
| [`foundations/optimization/models.py`](foundations.md#foundationsoptimizationmodelspy---pckp-problem-item-and-solution-contracts) | 90 | PCKP problem, item and solution contracts |
| [`foundations/optimization/solvers.py`](foundations.md#foundationsoptimizationsolverspy---exact-tree-dp--branch-and-bound-and-greedy-pckp-solvers) | 601 | exact (tree DP / branch-and-bound) and greedy PCKP solvers |
| [`foundations/paths.py`](foundations.md#foundationspathspy---comparison-of-windows-extended-length-path-spellings-as-one-location) | 40 | comparison of Windows extended-length path spellings as one location |
| [`foundations/proportions.py`](foundations.md#foundationsproportionspy---confidence-intervals-for-a-proportion-and-for-a-difference) | 41 | confidence intervals for a proportion and for a difference |
| [`foundations/record_locks.py`](foundations.md#foundationsrecord_lockspy---per-record-cross-process-locks-re-entrant-for-the-holding-thread) | 62 | per-record cross-process locks, re-entrant for the holding thread |
| [`foundations/run_fence.py`](foundations.md#foundationsrun_fencepy---per-run-write-fence-that-retention-raises-before-it-deletes-a-runs-records) | 139 | per-run write fence that retention raises before it deletes a run's records |
| [`foundations/suffix_search.py`](foundations.md#foundationssuffix_searchpy---where-a-defect-began-in-an-ordered-history-in-olog-d-probes) | 105 | where a defect began in an ordered history, in O(log d) probes |
| [`foundations/text.py`](foundations.md#foundationstextpy---newline-only-line-splitting-and-utf-8-well-formedness-for-durable-text) | 62 | newline-only line splitting and UTF-8 well-formedness for durable text |
| [`foundations/version.py`](foundations.md#foundationsversionpy---the-installed-package-name-and-version-and-the-identity-strings-derived-from-them) | 23 | the installed package name and version, and the identity strings derived from them |
| [`foundations/word_rank.py`](foundations.md#foundationsword_rankpy---ranking-texts-by-the-words-of-a-question) | 67 | ranking texts by the words of a question |
| [`integrations/__init__.py`](integrations.md#integrations__init__py---public-surface-of-the-integrations-package) | 109 | public surface of the integrations package |
| [`integrations/_utils.py`](integrations.md#integrations_utilspy---private-sanitiser-digest-and-optional-import-helpers) | 152 | private sanitiser, digest and optional-import helpers |
| [`integrations/contracts.py`](integrations.md#integrationscontractspy---framework-neutral-interop-contracts) | 98 | framework-neutral interop contracts |
| [`integrations/jev/__init__.py`](integrations.md#integrationsjev__init__py---public-surface-of-the-jev-package) | 61 | public surface of the Jev package |
| [`integrations/jev/advisory.py`](integrations.md#integrationsjevadvisorypy---verification-gate-that-adds-a-non-authoritative-jev-signal) | 144 | verification gate that adds a non-authoritative Jev signal |
| [`integrations/jev/architecture.py`](integrations.md#integrationsjevarchitecturepy---monotonic-single-to-multi-routing-advice) | 164 | monotonic single-to-multi routing advice |
| [`integrations/jev/decision.py`](integrations.md#integrationsjevdecisionpy---optional-typesafe-jev-evaluator) | 297 | optional TypeSafe Jev evaluator |
| [`integrations/jev/exploration.py`](integrations.md#integrationsjevexplorationpy---optional-prioritisation-of-an-already-approved-candidate-set) | 149 | optional prioritisation of an already-approved candidate set |
| [`integrations/jev/models.py`](integrations.md#integrationsjevmodelspy---jev-question-answer-request-result-and-receipt-contracts) | 171 | Jev question, answer, request, result and receipt contracts |
| [`integrations/jev/receipts.py`](integrations.md#integrationsjevreceiptspy---receipt-sinks-for-jev-evaluations) | 57 | receipt sinks for Jev evaluations |
| [`integrations/langchain.py`](integrations.md#integrationslangchainpy---optional-langchain-adapters) | 266 | optional LangChain adapters |
| [`integrations/langgraph.py`](integrations.md#integrationslanggraphpy---optional-langgraph-adapters) | 317 | optional LangGraph adapters |
| [`integrations/observer.py`](integrations.md#integrationsobserverpy---record-a-langchain-or-langgraph-run-in-the-ledger-and-as-opentelemetry-spans) | 601 | record a LangChain or LangGraph run in the ledger and as OpenTelemetry spans |
| [`integrations/receipts.py`](integrations.md#integrationsreceiptspy---receipt-sinks-for-external-operations) | 65 | receipt sinks for external operations |
| [`integrations/adaptation/__init__.py`](integrations.md#integrationsadaptation__init__py---public-surface-of-the-adaptation-package) | 39 | public surface of the adaptation package |
| [`integrations/adaptation/agent_hooks.py`](integrations.md#integrationsadaptationagent_hookspy---record-and-gate-hosts-that-follow-the-agent-hooks-contract) | 92 | record and gate hosts that follow the Agent Hooks contract |
| [`integrations/adaptation/claude_agent.py`](integrations.md#integrationsadaptationclaude_agentpy---record-and-gate-a-claude-agent-sdk-program) | 300 | record and gate a Claude Agent SDK program |
| [`integrations/adaptation/coverage.py`](integrations.md#integrationsadaptationcoveragepy---what-an-adapter-can-and-cannot-show) | 97 | what an adapter can and cannot show |
| [`integrations/adaptation/files.py`](integrations.md#integrationsadaptationfilespy---say-which-calls-of-another-sdk-read-or-write-a-file) | 81 | say which calls of another SDK read or write a file |
| [`integrations/adaptation/gate.py`](integrations.md#integrationsadaptationgatepy---ask-a-rule-before-a-call-runs) | 68 | ask a rule before a call runs |
| [`integrations/adaptation/gateway_check.py`](integrations.md#integrationsadaptationgateway_checkpy---compare-recorded-replies-with-those-the-gateway-saw) | 150 | compare recorded replies with those the gateway saw |
| [`integrations/adaptation/intake.py`](integrations.md#integrationsadaptationintakepy---write-another-sdks-agents-as-ordinary-runs) | 571 | write another SDK's agents as ordinary runs |
| [`integrations/adaptation/kit.py`](integrations.md#integrationsadaptationkitpy---the-checks-every-adapter-must-pass) | 212 | the checks every adapter must pass |
| [`integrations/adaptation/langgraph.py`](integrations.md#integrationsadaptationlanggraphpy---record-and-gate-a-langgraph-or-langchain-program) | 388 | record and gate a LangGraph or LangChain program |
| [`integrations/adaptation/openai_agents.py`](integrations.md#integrationsadaptationopenai_agentspy---record-and-gate-an-openai-agents-sdk-program) | 295 | record and gate an OpenAI Agents SDK program |
| [`integrations/adaptation/otel_traces.py`](integrations.md#integrationsadaptationotel_tracespy---rebuild-runs-from-saved-opentelemetry-traces) | 276 | rebuild runs from saved OpenTelemetry traces |
| [`integrations/adaptation/plain.py`](integrations.md#integrationsadaptationplainpy---values-of-another-sdk-as-json-and-text) | 59 | values of another SDK as JSON and text |
| [`integrations/adaptation/replies.py`](integrations.md#integrationsadaptationrepliespy---read-a-providers-reply) | 126 | read a provider's reply |
| [`integrations/adaptation/results.py`](integrations.md#integrationsadaptationresultspy---a-signed-status-for-any-agents-result) | 163 | a signed status for any agent's result |
| [`integrations/adaptation/rules.py`](integrations.md#integrationsadaptationrulespy---ready-made-rules-for-the-gate) | 63 | ready-made rules for the gate |
| [`integrations/adaptation/versions.py`](integrations.md#integrationsadaptationversionspy---the-installed-version-of-an-sdk) | 12 | the installed version of an SDK |
| [`mcp/__init__.py`](mcp.md#mcp__init__py---package-marker-for-the-mcp-surface) | 3 | package marker for the MCP surface |
| [`mcp/_shared.py`](mcp.md#mcp_sharedpy---shared-context-and-error-formatting-for-every-tool-group) | 156 | shared context and error formatting for every tool group |
| [`mcp/agent_tools.py`](mcp.md#mcpagent_toolspy---mcp-tools-for-agent-contract-validation-context-assembly-and-scripted-runs) | 261 | MCP tools for agent contract validation, context assembly and scripted runs |
| [`mcp/arguments.py`](mcp.md#mcpargumentspy---refuse-tool-arguments-the-mcp-surface-does-not-define-instead-of-dropping-them-silently) | 124 | refuse tool arguments the MCP surface does not define instead of dropping them silently |
| [`mcp/authority.py`](mcp.md#mcpauthoritypy---who-may-call-which-tool-host-and-approver-credentials-decision-binding-and-its-audit) | 445 | who may call which tool: host and approver credentials, decision binding and its audit |
| [`mcp/authority_matrix.py`](mcp.md#mcpauthority_matrixpy---one-export-of-who-may-do-what-state-transitions-mcp-credentials-and-tool-classes) | 118 | one export of who may do what: state transitions, MCP credentials and tool classes |
| [`mcp/client.py`](mcp.md#mcpclientpy---outbound-mcp-client-lifecycle) | 578 | outbound MCP client lifecycle |
| [`mcp/client_bridge.py`](mcp.md#mcpclient_bridgepy---opt-in-bridge-from-external-mcp-tools-to-governed-harness-tools) | 94 | opt-in bridge from external MCP tools to governed harness tools |
| [`mcp/client_types.py`](mcp.md#mcpclient_typespy---typed-configuration-and-status-for-the-outbound-mcp-client) | 90 | typed configuration and status for the outbound MCP client |
| [`mcp/controller_tools.py`](mcp.md#mcpcontroller_toolspy---mcp-tools-for-the-deterministic-controller) | 340 | MCP tools for the deterministic controller |
| [`mcp/orchestration_tools.py`](mcp.md#mcporchestration_toolspy---mcp-tools-for-plan-validation-graph-runs-and-orchestration-compilation) | 156 | MCP tools for plan validation, graph runs and orchestration compilation |
| [`mcp/project_state_tools.py`](mcp.md#mcpproject_state_toolspy---mcp-tools-for-project-working-memory) | 274 | MCP tools for project working memory |
| [`mcp/run_tools.py`](mcp.md#mcprun_toolspy---mcp-tools-for-graph-run-state-cancellation-approvals-and-resumption) | 152 | MCP tools for graph run state, cancellation, approvals and resumption |
| [`mcp/security.py`](mcp.md#mcpsecuritypy---bearer-token-authentication-and-host-checks-for-the-http-service) | 470 | bearer-token authentication and host checks for the HTTP service |
| [`mcp/server.py`](mcp.md#mcpserverpy---mcp-server-factory-and-loopback-entry-point) | 214 | MCP server factory and loopback entry point |
| [`mcp/specification_tools.py`](mcp.md#mcpspecification_toolspy---mcp-tool-for-specification-parsing) | 40 | MCP tool for specification parsing |
| [`mcp/telemetry_tools.py`](mcp.md#mcptelemetry_toolspy---mcp-tools-for-telemetry-audit-logs-and-metrics) | 212 | MCP tools for telemetry, audit logs and metrics |
| [`mcp/tool_groups.py`](mcp.md#mcptool_groupspy---the-ordered-tool-groups-every-mcp-server-registers) | 27 | the ordered tool groups every MCP server registers |
| [`memory/__init__.py`](memory.md#memory__init__py---package-marker-for-episode-memory-and-context-assembly) | 3 | package marker for episode memory and context assembly |
| [`memory/context.py`](memory.md#memorycontextpy---builds-the-fixed-initial-prompt-for-a-run) | 51 | builds the fixed initial prompt for a run |
| [`memory/context_projection.py`](memory.md#memorycontext_projectionpy---per-turn-bounded-context-projection-and-the-tool-result-journal) | 687 | per-turn bounded context projection and the tool-result journal |
| [`memory/entailment_screen.py`](memory.md#memoryentailment_screenpy---deterministic-lexical-screen-for-claims-that-contradict-or-outrun-their-cited-evidence) | 117 | deterministic lexical screen for claims that contradict or outrun their cited evidence |
| [`memory/episode_archive.py`](memory.md#memoryepisode_archivepy---content-addressed-archive-of-the-original-snapshots-of-compacted-episodes) | 290 | content-addressed archive of the original snapshots of compacted episodes |
| [`memory/episode_models.py`](memory.md#memoryepisode_modelspy---episode-records-compaction-policy-and-the-retention-contracts) | 672 | episode records, compaction policy and the retention contracts |
| [`memory/episode_scoring.py`](memory.md#memoryepisode_scoringpy---deterministic-lexical-relevance-and-cost-helpers-for-retention) | 77 | deterministic lexical relevance and cost helpers for retention |
| [`memory/episode_store.py`](memory.md#memoryepisode_storepy---episode-lifecycle-and-the-three-deterministic-compaction-strategies) | 2314 | episode lifecycle and the three deterministic compaction strategies |
| [`memory/episodes.py`](memory.md#memoryepisodespy---task-scoped-episode-graph-of-one-line-summaries) | 97 | task-scoped episode graph of one-line summaries |
| [`memory/learned_retention.py`](memory.md#memorylearned_retentionpy---opt-in-learned-utility-coefficients-for-dependency-closed-retention) | 215 | opt-in learned utility coefficients for dependency-closed retention |
| [`memory/memory_snapshot.py`](memory.md#memorymemory_snapshotpy---one-file-generation-numbered-snapshots-of-episodic-memory-and-their-validation) | 251 | one-file, generation-numbered snapshots of episodic memory and their validation |
| [`memory/retention_outcomes.py`](memory.md#memoryretention_outcomespy---retention-decisions-and-their-outcomes-recorded-for-offline-learning) | 201 | retention decisions and their outcomes, recorded for offline learning |
| [`memory/utility_objectives.py`](memory.md#memoryutility_objectivespy---generalized-training-objectives-regret-weighted-pairwise-listwise-regression-group-dro) | 404 | generalized training objectives: regret-weighted pairwise, listwise, regression, Group-DRO |
| [`memory/utility_calibration.py`](memory.md#memoryutility_calibrationpy---utility-calibration-distribution-shift-evidence-and-logged-static-fallback) | 288 | utility calibration, distribution-shift evidence and logged static fallback |
| [`memory/utility_features_v2.py`](memory.md#memoryutility_features_v2py---feature-schema-v2-task-conditioned-bipartite-graph-and-failure-propagation-features) | 225 | feature schema v2: task-conditioned, bipartite-graph and failure-propagation features |
| [`memory/tiered_retention.py`](memory.md#memorytiered_retentionpy---three-level-retention-keep-summarise-or-drop-under-one-budget) | 466 | three-level retention: keep, summarise or drop under one budget |
| [`memory/semantic_compaction.py`](memory.md#memorysemantic_compactionpy---dependency-aware-summarization-verification-and-safe-commit-of-compacted-episodes) | 1136 | dependency-aware summarization, verification and safe commit of compacted episodes |
| [`memory/summarization_scheduler.py`](memory.md#memorysummarization_schedulerpy---bounded-background-queue-for-summarization-work-that-never-blocks-its-caller) | 190 | bounded background queue for summarization work that never blocks its caller |
| [`memory/summary_ledger.py`](memory.md#memorysummary_ledgerpy---the-summaries-of-one-episode-store-and-where-each-one-lives) | 192 | the summaries of one episode store and where each one lives |
| [`memory/utility_features.py`](memory.md#memoryutility_featurespy---selection-time-features-for-learned-episode-utility) | 131 | selection-time features for learned episode utility |
| [`memory/utility_models.py`](memory.md#memoryutility_modelspy---additive-linear-and-mlp-utility-models-with-digest-checked-artifacts) | 293 | additive linear and MLP utility models with digest-checked artifacts |
| [`memory/utility_training.py`](memory.md#memoryutility_trainingpy---pairwise-logistic-ranking-loss-derivatives-and-explicit-trainers) | 339 | pairwise logistic ranking loss, derivatives and explicit trainers |
| [`memory/producers.py`](memory.md#memoryproducerspy---know-which-other-runs-an-episode-came-from) | 59 | know which other runs an episode came from |
| [`observability/__init__.py`](observability.md#observability__init__py---package-marker-for-the-observability-layer) | 3 | package marker for the observability layer |
| [`observability/append_listeners.py`](observability.md#observabilityappend_listenerspy---callbacks-a-ledger-runs-after-it-persists-a-record) | 46 | callbacks a ledger runs after it persists a record |
| [`observability/attestation.py`](observability.md#observabilityattestationpy---run-heads-signed-by-the-recorder-so-no-key-on-the-host-is-trusted) | 244 | run heads signed by the recorder, so no key on the host is trusted |
| [`observability/audit_log.py`](observability.md#observabilityaudit_logpy---append-only-hash-chained-per-run-jsonl-audit-transcript) | 685 | append-only, hash-chained, per-run JSONL audit transcript |
| [`observability/background_appender.py`](observability.md#observabilitybackground_appenderpy---write-telemetry-events-on-a-thread-of-their-own-many-to-a-commit) | 179 | write telemetry events on a thread of their own, many to a commit |
| [`observability/clock_check.py`](observability.md#observabilityclock_checkpy---detecting-a-ledger-whose-recorded-times-run-backwards) | 69 | detecting a ledger whose recorded times run backwards |
| [`observability/cosigning.py`](observability.md#observabilitycosigningpy---independent-witnesses-that-cosign-a-tree-head-only-if-it-extends-the-last-they-saw) | 451 | independent witnesses that cosign a tree head only if it extends the last they saw |
| [`observability/ed25519.py`](observability.md#observabilityed25519py---an-ed25519-checkpoint-signer-with-a-verify-only-form) | 162 | an Ed25519 checkpoint signer with a verify-only form |
| [`observability/keyring.py`](observability.md#observabilitykeyringpy---public-verification-keys-with-validity-windows-rotation-and-revocation) | 216 | public verification keys with validity windows, rotation and revocation |
| [`observability/ledger_scan.py`](observability.md#observabilityledger_scanpy---one-verified-pass-over-a-runs-two-ledgers-read-by-every-check) | 223 | one verified pass over a run's two ledgers, read by every check |
| [`observability/ledger_state.py`](observability.md#observabilityledger_statepy---what-a-runs-two-ledgers-hold-now) | 91 | what a run's two ledgers hold now |
| [`observability/merkle.py`](observability.md#observabilitymerklepy---merkle-tree-hashing-with-inclusion-and-consistency-proofs) | 225 | Merkle tree hashing with inclusion and consistency proofs |
| [`observability/metric_definitions.py`](observability.md#observabilitymetric_definitionspy---the-sdks-standard-metric-catalogue) | 450 | the SDK's standard metric catalogue |
| [`observability/metrics.py`](observability.md#observabilitymetricspy---record-metric-values-against-the-standard-catalogue) | 131 | record metric values against the standard catalogue |
| [`observability/model_gateway/__init__.py`](observability.md#observabilitymodel_gateway__init__py---package-entry-for-the-model-gateway-re-exports-its-public-names) | 19 | package entry for the model gateway: re-exports its public names |
| [`observability/model_gateway/__main__.py`](observability.md#observabilitymodel_gateway__main__py---entry-point-for-python--m-nailong_agent_sdkobservabilitymodel_gateway) | 10 | entry point for `python -m nailong_agent_sdk.observability.model_gateway` |
| [`observability/model_gateway/cli.py`](observability.md#observabilitymodel_gatewayclipy---the-gateways-command-line) | 110 | the gateway's command line |
| [`observability/model_gateway/client.py`](observability.md#observabilitymodel_gatewayclientpy---the-verifiers-read-only-handle-on-a-gateway) | 108 | the verifier's read-only handle on a gateway |
| [`observability/model_gateway/ledger.py`](observability.md#observabilitymodel_gatewayledgerpy---the-gateways-signed-chained-record-of-model-calls) | 252 | the gateway's signed, chained record of model calls |
| [`observability/model_gateway/protocol.py`](observability.md#observabilitymodel_gatewayprotocolpy---labels-paths-limits-and-errors-the-gateway-and-its-clients-share) | 52 | labels, paths, limits and errors the gateway and its clients share |
| [`observability/model_gateway/server.py`](observability.md#observabilitymodel_gatewayserverpy---the-gateways-network-face) | 337 | the gateway's network face |
| [`observability/otlp.py`](observability.md#observabilityotlppy---otlphttp-json-export-of-recorded-runs-spans-log-records-and-metric-points) | 1012 | OTLP/HTTP JSON export of recorded runs: spans, log records and metric points |
| [`observability/otlp_evidence.py`](observability.md#observabilityotlp_evidencepy---otlphttp-json-export-of-a-runs-audit-entries-and-integrity-records) | 322 | OTLP/HTTP JSON export of a run's audit entries and integrity records |
| [`observability/metric_chain.py`](observability.md#observabilitymetric_chainpy---make-a-runs-metric-observations-tamper-evident) | 222 | make a run's metric observations tamper-evident |
| [`observability/payload_bounds.py`](observability.md#observabilitypayload_boundspy---size-bounds-on-one-ledger-record-that-keep-the-fields-saying-who-and-what) | 45 | size bounds on one ledger record that keep the fields saying who and what |
| [`observability/profiler.py`](observability.md#observabilityprofilerpy---privacy-conscious-timing-profile-for-one-agent-run) | 330 | privacy-conscious timing profile for one agent run |
| [`observability/recorder/__init__.py`](observability.md#observabilityrecorder__init__py---package-entry-for-the-recorder-re-exports-its-public-names) | 139 | package entry for the recorder: re-exports its public names |
| [`observability/recorder/__main__.py`](observability.md#observabilityrecorder__main__py---entry-point-for-python--m-nailong_agent_sdkobservabilityrecorder) | 10 | entry point for `python -m nailong_agent_sdk.observability.recorder` |
| [`observability/recorder/cli.py`](observability.md#observabilityrecorderclipy---the-recorders-command-line) | 109 | the recorder's command line |
| [`observability/recorder/client.py`](observability.md#observabilityrecorderclientpy---the-agent-side-handle-on-a-recorder-connection-pool-and-calls) | 301 | the agent-side handle on a recorder: connection pool and calls |
| [`observability/recorder/compare.py`](observability.md#observabilityrecordercomparepy---comparing-a-runs-local-ledgers-with-the-recorders-copy) | 105 | comparing a run's local ledgers with the recorder's copy |
| [`observability/recorder/core.py`](observability.md#observabilityrecordercorepy---the-recorders-storage-rules-sequencing-chain-record-checks-attestation) | 541 | the recorder's storage rules: sequencing, chain, record checks, attestation |
| [`observability/recorder/mirror.py`](observability.md#observabilityrecordermirrorpy---feeding-each-persisted-record-to-a-recorder-and-what-happens-when-it-cannot) | 342 | feeding each persisted record to a recorder, and what happens when it cannot |
| [`observability/recorder/models.py`](observability.md#observabilityrecordermodelspy---what-the-recorder-holds-and-what-a-comparison-with-it-concludes) | 65 | what the recorder holds and what a comparison with it concludes |
| [`observability/recorder/process.py`](observability.md#observabilityrecorderprocesspy---starting-a-recorder-as-a-separate-process) | 116 | starting a recorder as a separate process |
| [`observability/recorder/protocol.py`](observability.md#observabilityrecorderprotocolpy---the-recorders-wire-protocol-version-limits-and-shared-names) | 43 | the recorder's wire protocol: version, limits and shared names |
| [`observability/recorder/server.py`](observability.md#observabilityrecorderserverpy---the-recorders-network-face-connections-tokens-operations) | 190 | the recorder's network face: connections, tokens, operations |
| [`observability/recorder/tls.py`](observability.md#observabilityrecordertlspy---tls-contexts-for-the-recorders-server-and-its-clients) | 36 | TLS contexts for the recorder's server and its clients |
| [`observability/run_checkpoints.py`](observability.md#observabilityrun_checkpointspy---signed-checkpoints-of-a-runs-chain-heads-kept-outside-the-run-root) | 706 | signed checkpoints of a run's chain heads, kept outside the run root |
| [`observability/signed_records.py`](observability.md#observabilitysigned_recordspy---the-one-check-every-signed-record-goes-through) | 106 | the one check every signed record goes through |
| [`observability/signers.py`](observability.md#observabilitysignerspy---what-signs-and-verifies-a-record-and-the-shared-secret-signer) | 53 | what signs and verifies a record, and the shared-secret signer |
| [`observability/sinks.py`](observability.md#observabilitysinkspy---where-signed-records-are-kept-outside-the-run-root) | 117 | where signed records are kept outside the run root |
| [`observability/telemetry_helpers.py`](observability.md#observabilitytelemetry_helperspy---tiny-constructors-for-timestamps-and-metric-observations-and-the-shared-hash-chain-checker) | 100 | tiny constructors for timestamps and metric observations, and the shared hash-chain checker |
| [`observability/telemetry_models.py`](observability.md#observabilitytelemetry_modelspy---telemetry-event-context-actor-and-metric-contracts) | 278 | telemetry event, context, actor and metric contracts |
| [`observability/telemetry_store.py`](observability.md#observabilitytelemetry_storepy---durable-telemetry-ledger-sqlite-events-with-a-per-run-hash-chain-plus-metrics) | 1253 | durable telemetry ledger: SQLite events with a per-run hash chain, plus metrics |
| [`observability/terminal_link.py`](observability.md#observabilityterminal_linkpy---the-cross-link-between-a-runs-last-telemetry-event-and-last-audit-entry) | 124 | the cross-link between a run's last telemetry event and last audit entry |
| [`observability/timestamp.py`](observability.md#observabilitytimestamppy---rfc-3161-trusted-timestamps-for-checkpoints-and-tree-heads) | 629 | RFC 3161 trusted timestamps for checkpoints and tree heads |
| [`observability/trace_context.py`](observability.md#observabilitytrace_contextpy---w3c-trace-context-ids-the-traceparent-header-and-the-process-resource) | 181 | W3C Trace Context ids, the traceparent header and the process resource |
| [`observability/transparency.py`](observability.md#observabilitytransparencypy---signed-merkle-tree-heads-over-a-runs-ledgers-with-inclusion-and-extension-proofs) | 506 | signed Merkle tree heads over a run's ledgers, with inclusion and extension proofs |
| [`observability/witness.py`](observability.md#observabilitywitnesspy---an-append-only-remote-witness-for-checkpoints) | 265 | an append-only remote witness for checkpoints |
| [`observability/item_status.py`](observability.md#observabilityitem_statuspy---the-status-of-a-result-read-back-from-the-signed-record) | 197 | the status of a result, read back from the signed record |
| [`specifications/__init__.py`](specifications.md#specifications__init__py---package-marker-for-the-specification-pipeline) | 3 | package marker for the specification pipeline |
| [`specifications/documents.py`](specifications.md#specificationsdocumentspy---manifest-document-node-and-source-locator-contracts) | 126 | manifest, document, node and source-locator contracts |
| [`specifications/evidence_graph.py`](specifications.md#specificationsevidence_graphpy---source-preserving-evidence-graph-with-required-closure-and-bounded-packing) | 371 | source-preserving evidence graph with required closure and bounded packing |
| [`specifications/preprocessing.py`](specifications.md#specificationspreprocessingpy---manifest-driven-source-preserving-specification-parsing) | 392 | manifest-driven, source-preserving specification parsing |
| [`specifications/retrieval.py`](specifications.md#specificationsretrievalpy---provenance-grounded-candidate-retrieval-with-caches-and-optional-vector-backends) | 568 | provenance-grounded candidate retrieval with caches and optional vector backends |
| [`specifications/retrieval_models.py`](specifications.md#specificationsretrieval_modelspy---retrieval-document-query-candidate-and-result-contracts) | 122 | retrieval document, query, candidate and result contracts |
| [`specifications/vision.py`](specifications.md#specificationsvisionpy---vision-extraction-adapter-protocol-and-trivial-adapters) | 43 | vision-extraction adapter protocol and trivial adapters |
| [`starter/__init__.py`](starter.md#starter__init__py---the-short-path-public-names-of-the-starter-layer) | 120 | the short path: public names of the starter layer |
| [`starter/agent.py`](starter.md#starteragentpy---one-object-that-builds-the-definition-runtime-and-task-runs-them-and-reports-plainly) | 591 | one object that builds the definition, runtime and task, runs them and reports plainly |
| [`starter/core_tools.py`](starter.md#startercore_toolspy---the-sdks-governed-file-tools-offered-to-an-agent-with-one-call) | 51 | the SDK's governed file tools, offered to an agent with one call |
| [`starter/models.py`](starter.md#startermodelspy---name-a-model-once-the-adapter-and-the-binding-the-agent-definition-needs) | 119 | name a model once: the adapter and the binding the agent definition needs |
| [`starter/team_run.py`](starter.md#starterteam_runpy---run-the-tasks-of-a-plan-check-each-result-and-contain-one-found-wrong-late) | 725 | run the tasks of a plan, check each result and contain one found wrong late |
| [`starter/toolbox.py`](starter.md#startertoolboxpy---everything-an-agent-may-call-behind-one-executor-that-runs-only-what-was-handed-to-it) | 393 | everything an agent may call, behind one executor that runs only what was handed to it |
| [`starter/task_checks.py`](starter.md#startertask_checkspy---judge-the-result-of-one-task-of-a-plan-before-any-other-task-uses-it) | 265 | judge the result of one task of a plan before any other task uses it |
| [`starter/tools.py`](starter.md#startertoolspy---turn-a-plain-python-function-into-a-tool-the-sdk-can-declare-validate-and-run) | 110 | turn a plain Python function into a tool the SDK can declare, validate and run |
| [`starter/cancel.py`](starter.md#startercancelpy---a-flag-a-caller-sets-to-stop-a-run-between-steps) | 16 | a flag a caller sets to stop a run between steps |
| [`starter/checks.py`](starter.md#startercheckspy---output-checks-as-plain-functions-accept-an-answer-only-when-something-else-agrees) | 40 | output checks as plain functions: accept an answer only when something else agrees |
| [`starter/handoffs.py`](starter.md#starterhandoffspy---record-which-run-handed-work-to-an-agent-run-and-what-came-back) | 150 | record which run handed work to an agent run, and what came back |
| [`starter/holds.py`](starter.md#starterholdspy---hold-back-calls-that-cannot-be-undone-while-the-work-behind-them-is-not-verified) | 51 | hold back calls that cannot be undone while the work behind them is not verified |
| [`starter/hooks.py`](starter.md#starterhookspy---tool-hooks-as-plain-functions-look-at-a-call-before-it-runs-or-at-its-result-after) | 79 | tool hooks as plain functions: look at a call before it runs, or at its result after |
| [`starter/images.py`](starter.md#starterimagespy---pictures-to-show-the-model-a-file-becomes-a-size-checked-base64-attachment) | 47 | pictures to show the model: a file becomes a size-checked, base64 attachment |
| [`starter/mcp_tools.py`](starter.md#startermcp_toolspy---tools-from-external-mcp-servers-offered-to-an-agent-like-any-other-tool) | 96 | tools from external MCP servers, offered to an agent like any other tool |
| [`starter/skill_files.py`](starter.md#starterskill_filespy---agent-skills-as-folders-a-skillmd-header-a-body-and-files-beside-it) | 220 | Agent Skills as folders: a SKILL.md header, a body and files beside it |
| [`starter/skills.py`](starter.md#starterskillspy---skills-as-files-a-markdown-file-becomes-task-context-the-model-is-given) | 23 | skills as files: a markdown file becomes task context the model is given |
| [`starter/chain_log.py`](starter.md#starterchain_logpy---an-append-only-jsonl-file-whose-records-are-chained-by-hash) | 79 | an append-only JSONL file whose records are chained by hash |
| [`starter/dev_tools.py`](starter.md#starterdev_toolspy---coding-tools-for-a-project-directory-read-search-write-edit-and-run-commands) | 286 | coding tools for a project directory: read, search, write, edit and run commands |
| [`starter/effects.py`](starter.md#startereffectspy---record-the-file-changes-of-calls-that-do-not-record-their-own-writes) | 196 | record the file changes of calls that do not record their own writes |
| [`starter/forge.py`](starter.md#starterforgepy---tools-an-agent-proposes-a-reviewer-approves-tests-prove-and-the-host-can-roll-back) | 571 | tools an agent proposes, a reviewer approves, tests prove and the host can roll back |
| [`starter/forge_execution.py`](starter.md#starterforge_executionpy---run-a-forged-tools-source-in-a-disposable-subprocess-and-read-back-its-json-result) | 131 | run a forged tool's source in a disposable subprocess and read back its JSON result |
| [`starter/forge_report.py`](starter.md#starterforge_reportpy---what-a-proposed-tools-source-reaches-for-as-a-note-for-the-reviewer) | 54 | what a proposed tool's source reaches for, as a note for the reviewer |
| [`starter/forge_runner.py`](starter.md#starterforge_runnerpy---standalone-script-a-forged-tool-runs-under) | 29 | standalone script a forged tool runs under |
| [`starter/notebook_tools.py`](starter.md#starternotebook_toolspy---edit-a-cell-of-a-jupyter-notebook-anywhere-in-a-project-without-running-it) | 60 | edit a cell of a Jupyter notebook anywhere in a project, without running it |
| [`starter/planner.py`](starter.md#starterplannerpy---turn-a-plain-request-into-a-validated-plan-then-run-it-as-one-agent-or-as-a-team) | 611 | turn a plain request into a validated plan, then run it as one agent or as a team |
| [`starter/session_store.py`](starter.md#startersession_storepy---a-sessions-turns-on-disk-as-a-hash-chain) | 118 | a session's turns on disk as a hash chain |
| [`starter/sessions.py`](starter.md#startersessionspy---sessions-continue-a-conversation-across-runs-and-processes-or-fork-it) | 330 | sessions: continue a conversation across runs and processes, or fork it |
| [`starter/status_record.py`](starter.md#starterstatus_recordpy---write-every-verdict-release-and-withdrawal-of-a-team-as-a-signed-event) | 165 | write every verdict, release and withdrawal of a team as a signed event |
| [`starter/task_files.py`](starter.md#startertask_filespy---give-each-attempt-its-own-copy-of-the-project-and-merge-it-once-accepted) | 537 | give each attempt its own copy of the project and merge it once accepted |
| [`starter/team_ledger.py`](starter.md#starterteam_ledgerpy---keep-one-status-per-result-and-apply-it-to-the-record-and-the-files) | 333 | keep one status per result and apply it to the record and the files |
| [`starter/check_basis.py`](starter.md#startercheck_basispy---say-what-a-check-rests-on-and-how-independent-it-is) | 91 | say what a check rests on and how independent it is |
| [`starter/copy_git.py`](starter.md#startercopy_gitpy---git-history-in-a-copy-and-joining-two-edits) | 67 | git history in a copy, and joining two edits |
| [`starter/redo_origin.py`](starter.md#starterredo_originpy---suggest-which-earlier-task-a-mistake-came-from) | 85 | suggest which earlier task a mistake came from |
| [`starter/team_checks.py`](starter.md#starterteam_checkspy---ask-the-check-about-results-and-about-suspects) | 144 | ask the check about results and about suspects |
| [`starter/unmentioned.py`](starter.md#starterunmentionedpy---find-tool-results-an-answer-leaves-out) | 158 | find tool results an answer leaves out |
| [`starter/handover.py`](starter.md#starterhandoverpy---what-a-worker-of-a-team-is-told) | 140 | what a worker of a team is told |
| [`starter/work_record.py`](starter.md#starterwork_recordpy---what-a-run-did-from-its-records) | 281 | what a run did, from its records |
| [`starter/turn_notes.py`](starter.md#starterturn_notespy---what-an-older-turn-of-a-session-comes-down-to) | 103 | what an older turn of a session comes down to |
| [`state/__init__.py`](state.md#state__init__py---package-marker-for-durable-run-state) | 3 | package marker for durable run state |
| [`state/controller_runtime.py`](state.md#statecontroller_runtimepy---durable-facade-over-the-controller-the-graph-run-project-state-and-telemetry) | 911 | durable facade over the controller, the graph run, project state and telemetry |
| [`state/coordination_records.py`](state.md#statecoordination_recordspy---durable-run-record-and-its-integrity-hash) | 42 | durable run record and its integrity hash |
| [`state/elastic.py`](state.md#stateelasticpy---typed-elastic-node-requests-specs-spawn-records-and-the-admission-checks) | 353 | typed elastic-node requests, specs, spawn records and the admission checks |
| [`state/graph.py`](state.md#stategraphpy---deterministic-wave-scheduler-and-authoritative-typed-run-state) | 1694 | deterministic wave scheduler and authoritative typed run state |
| [`state/graph_models.py`](state.md#stategraph_modelspy---typed-node-edge-event-and-shared-state-contracts-for-the-run-graph) | 260 | typed node, edge, event and shared-state contracts for the run graph |
| [`state/harness_coordinator.py`](state.md#stateharness_coordinatorpy---run-lifecycle-plan-validation-graph-start-wave-execution-approvals-cancel-and-recovery) | 433 | run lifecycle: plan validation, graph start, wave execution, approvals, cancel and recovery |
| [`state/orchestration.py`](state.md#stateorchestrationpy---controller-state-machine-and-its-crash-safe-store) | 453 | controller state machine and its crash-safe store |
| [`state/orchestration_models.py`](state.md#stateorchestration_modelspy---controller-phase-routing-rule-and-record-contracts) | 110 | controller phase, routing-rule and record contracts |
| [`state/planning.py`](state.md#stateplanningpy---typed-plan-contracts-and-the-deterministic-plan-validator) | 496 | typed plan contracts and the deterministic plan validator |
| [`state/project_state_engine.py`](state.md#stateproject_state_enginepy---mechanical-reducer-and-token-bounded-projector-over-projectstate) | 533 | mechanical reducer and token-bounded projector over `ProjectState` |
| [`state/project_state_models.py`](state.md#stateproject_state_modelspy---bounded-hash-sealed-working-memory-contracts) | 363 | bounded, hash-sealed working-memory contracts |
| [`state/project_state_store.py`](state.md#stateproject_state_storepy---in-memory-and-file-backed-project-state-stores-with-a-hash-chained-audit-trail) | 252 | in-memory and file-backed project-state stores with a hash-chained audit trail |
| [`state/run_anchor.py`](state.md#staterun_anchorpy---signed-anchors-of-a-graph-runs-record-kept-outside-the-run-root) | 231 | signed anchors of a graph run's record, kept outside the run root |
| [`state/run_state_store.py`](state.md#staterun_state_storepy---crash-safe-run-persistence-as-a-fixed-state-snapshot-plus-a-growing-state-sidecar) | 451 | crash-safe run persistence as a fixed-state snapshot plus a growing-state sidecar |
| [`state/shared_state.py`](state.md#stateshared_statepy---typed-lateral-state-payloads-exact-routing-references-and-provenance-records) | 240 | typed lateral-state payloads, exact routing references and provenance records |
| [`tools/__init__.py`](tools.md#tools__init__py---package-marker-for-governed-tool-execution) | 3 | package marker for governed tool execution |
| [`tools/approval_canary.py`](tools.md#toolsapproval_canarypy---measure-whether-the-person-approving-is-still-reading-by-showing-requests-that-must-be-refused) | 286 | measure whether the person approving is still reading, by showing requests that must be refused |
| [`tools/approval_plan.py`](tools.md#toolsapproval_planpy---approve-a-bounded-plan-of-calls-once-so-each-call-inside-it-needs-no-prompt-of-its-own) | 445 | approve a bounded plan of calls once, so each call inside it needs no prompt of its own |
| [`tools/approvals.py`](tools.md#toolsapprovalspy---typed-approval-gates-for-state-changing-actions) | 537 | typed approval gates for state-changing actions |
| [`tools/approval_audit.py`](tools.md#toolsapproval_auditpy---approval-lifecycle-events-written-to-the-hash-chained-telemetry-ledger) | 55 | approval lifecycle events written to the hash-chained telemetry ledger |
| [`tools/authorization.py`](tools.md#toolsauthorizationpy---the-capability-path-and-approval-check-every-governed-tool-call-passes) | 568 | the capability, path and approval check every governed tool call passes |
| [`tools/artifact_anchor.py`](tools.md#toolsartifact_anchorpy---signed-anchors-of-the-artifact-write-log-kept-outside-the-workspace) | 202 | signed anchors of the artifact write log, kept outside the workspace |
| [`tools/artifact_locations.py`](tools.md#toolsartifact_locationspy---which-artifact-stores-a-run-wrote-to-and-which-folder-each-tracks) | 48 | which artifact stores a run wrote to and which folder each tracks |
| [`tools/artifacts.py`](tools.md#toolsartifactspy---content-addressed-artifact-store-with-immutable-write-attribution-and-a-per-path-write-history) | 808 | content-addressed artifact store with immutable write attribution and a per-path write history |
| [`tools/core/__init__.py`](tools.md#toolscore__init__py---public-surface-of-the-portable-core-tools) | 25 | public surface of the portable core tools |
| [`tools/core/definitions.py`](tools.md#toolscoredefinitionspy---typed-declarations-of-the-governed-core-tool-set) | 497 | typed declarations of the governed core tool set |
| [`tools/core/helpers.py`](tools.md#toolscorehelperspy---private-validation-http-and-isolated-regex-helpers-behind-the-core-tools) | 762 | private validation, HTTP and isolated-regex helpers behind the core tools |
| [`tools/core/regex_worker.py`](tools.md#toolscoreregex_workerpy---standalone-regex-worker-run-in-an-isolated-interpreter) | 38 | standalone regex worker run in an isolated interpreter |
| [`tools/core/services.py`](tools.md#toolscoreservicespy---portable-governed-tools-dispatcher-services-and-web-search) | 664 | portable governed tools: dispatcher, services and web search |
| [`tools/decision_declaration.py`](tools.md#toolsdecision_declarationpy---what-an-agent-declares-before-a-consequential-call) | 156 | what an agent declares before a consequential call |
| [`tools/decision_signatures.py`](tools.md#toolsdecision_signaturespy---decisions-a-decider-signs-with-their-own-key) | 114 | decisions a decider signs with their own key |
| [`tools/delegation.py`](tools.md#toolsdelegationpy---delegated-sub-runs-on-isolated-git-worktrees) | 128 | delegated sub-runs on isolated git worktrees |
| [`tools/delegation_receipts.py`](tools.md#toolsdelegation_receiptspy---signed-delegation-receipts-authority-passed-on-narrowed-at-each-hop-checked-offline) | 477 | signed delegation receipts: authority passed on, narrowed at each hop, checked offline |
| [`tools/elastic_requests.py`](tools.md#toolselastic_requestspy---agent-side-queue-and-tool-executor-for-elastic-spawn-requests) | 164 | agent-side queue and tool executor for elastic spawn requests |
| [`tools/process_freeze.py`](tools.md#toolsprocess_freezepy---freeze-and-thaw-running-commands-in-place) | 187 | freeze and thaw running commands in place |
| [`tools/os_sandbox.py`](tools.md#toolsos_sandboxpy---sandbox-backends-built-on-the-operating-systems-own-tools-bubblewrap-and-seatbelt) | 188 | sandbox backends built on the operating system's own tools: bubblewrap and Seatbelt |
| [`tools/authorization_policy.py`](tools.md#toolsauthorization_policypy---which-class-of-decider-a-consequential-call-needs) | 234 | which class of decider a consequential call needs |
| [`tools/escalation.py`](tools.md#toolsescalationpy---decide-which-calls-a-person-must-look-at-so-that-the-prompts-that-remain-are-worth-reading) | 254 | decide which calls a person must look at, so that the prompts that remain are worth reading |
| [`tools/path_patterns.py`](tools.md#toolspath_patternspy---path-patterns-whose-star-stays-inside-one-folder) | 37 | path patterns whose star stays inside one folder |
| [`tools/policy.py`](tools.md#toolspolicypy---deny-by-default-capability-policy) | 214 | deny-by-default capability policy |
| [`tools/registry.py`](tools.md#toolsregistrypy---capability-bound-harness-tool-registry-and-its-baseagent-executor) | 438 | capability-bound harness tool registry and its BaseAgent executor |
| [`tools/requirement_proposal.py`](tools.md#toolsrequirement_proposalpy---propose-a-requests-requirements-and-open-questions-for-a-person-to-approve) | 259 | propose a request's requirements and open questions for a person to approve |
| [`tools/requirement_support.py`](tools.md#toolsrequirement_supportpy---the-requirement-catalog-atoms-and-declared-support) | 390 | the requirement catalog, atoms and declared support |
| [`tools/result_cache.py`](tools.md#toolsresult_cachepy---opt-in-cache-of-successful-results-of-read-only-tools) | 160 | opt-in cache of successful results of read-only tools |
| [`tools/sandbox.py`](tools.md#toolssandboxpy---pluggable-execution-backends-for-registered-command-templates) | 330 | pluggable execution backends for registered command templates |
| [`tools/sandbox_models.py`](tools.md#toolssandbox_modelspy---typed-configuration-for-sandbox-backends) | 63 | typed configuration for sandbox backends |
| [`tools/sandbox_profile.py`](tools.md#toolssandbox_profilepy---a-digest-of-the-isolation-a-run-was-declared-to-execute-tools-under) | 83 | a digest of the isolation a run was declared to execute tools under |
| [`tools/supervisor.py`](tools.md#toolssupervisorpy---registered-command-execution-with-timeout-bounded-output-and-process-tree-kill) | 575 | registered-command execution with timeout, bounded output and process-tree kill |
| [`tools/task_models.py`](tools.md#toolstask_modelspy---records-for-background-tasks) | 43 | records for background tasks |
| [`tools/tasks.py`](tools.md#toolstaskspy---background-task-lifecycle-start-poll-stop) | 258 | background task lifecycle: start, poll, stop |
| [`tools/tools.py`](tools.md#toolstoolspy---the-toolexecutor-protocol-and-two-deterministic-test-executors) | 101 | the ToolExecutor protocol and two deterministic test executors |
| [`tools/worktree_models.py`](tools.md#toolsworktree_modelspy---record-for-an-agents-git-worktree) | 20 | record for an agent's git worktree |
| [`tools/worktrees.py`](tools.md#toolsworktreespy---git-worktree-isolation-for-concurrent-agents) | 187 | git worktree isolation for concurrent agents |

*Coverage: 350 files, 1136 classes and 4563 functions (including methods and nested closures), each with a written description.*

## Files outside the package

| Path | What it is |
|---|---|
| `pyproject.toml` | Package metadata (`nailong-agent-sdk`, Python >= 3.12), hatchling build, console script `nailong-agent-sdk-dev`, optional extras `langgraph`, `langchain`, `jev`, `redis-cache`, `interop`, Ruff and pytest settings (strict markers; `docker` marks the tests that need a Docker daemon) |
| `examples/` | Thirteen scripts that run without a key, listed in `examples/README.md` |
| `benchmarks/` | The experiments, one folder each with its plan and results |
| `scripts/run_pckp_benchmark.py` | Runs the frozen PCKP comparison cases and writes `results/pckp-report.json` (not in the repository) |
| `scripts/run_memory_benchmark.py`, `scripts/run_state_save_benchmark.py` | The long-horizon memory comparison (PCKP alone, extractive digests, a bounded graph, and a corrupting summarizer with and without a verifier; it writes `benchmarks/results/memory-benchmark-report.json`) and the run-state save profile (`run-state-save-report.json`). `scripts/` is in `.gitignore`, so these scripts are not in the repository |
| `tests/` | The pytest suite (`python -m pytest tests`, more than 6,000 tests): unit and integration tests per package folder, cross-module, concurrency and long-run checks in `tests/links/`, and a spawned MCP server and a stub evaluator in `tests/support/`. No test calls a real model provider. `python -m pytest -m "not docker"` skips the live Docker sandbox tests, which also skip themselves when no daemon answers; Windows-only and POSIX-only tests skip on the other platform |
| `.github/workflows/ci.yml` | Ruff, the suite on ubuntu and windows for Python 3.12 and 3.13, and the Docker sandbox tests against a real daemon |
| `example_runs/` | Outputs of real-workload validation scenarios run against a live OpenAI-compatible provider (a generated game and documents, a research-tool run, a tool capability survey, and the university and house-fence scenarios; one folder each). It is not a pytest suite |
| `apps/sg_job_agent/` | A Singapore job-search application built on the SDK (separate `pyproject.toml`) |
| `docs/reference/` | This reference |

The reference above is kept in step with the source by `tests/test_reference_docs.py`; the
behavioural claims in it are exercised by the rest of `tests/`.

## Known limits

What the SDK does not do, or does only in part, is in [`../limits.md`](../limits.md). The problems that
earlier passes found and fixed are in [`../history/reference-audits.md`](../history/reference-audits.md).
