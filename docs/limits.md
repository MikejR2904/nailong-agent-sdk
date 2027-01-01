# Known limits of the SDK

What the SDK does not do, or does only in part. **[measured]** means a number or a run stands behind
the statement, **[inspected]** means it was read from the code. The limits of the app are in
[the CLI guide](cli-guide.md#known-limits).

1. **[inspected] Retention covers telemetry, audit transcripts and tool-result journals of
   finished runs and nothing else.** Project states, graph runs, controllers,
   orchestrations, workspaces, exported reports, semantic memory and its archive are kept for
   ever, as are journal files recorded without a run id. `inventory_run_root` lists them with
   their owner and what references them and marks some `reclaimable`, but no SDK operation
   deletes them: a deletion rule needs the host to say what it may drop. A tombstone anchor
   detects the removal or rewriting of entries it covers; it does not cover entries written
   after it and is only as independent as the place it is kept. A run that is pruned and later
   run again under the same id starts a new chain with its own tombstone, and a reader that
   held the old handles finds them gone, so `older_than_seconds` should be far longer than any
   task's resubmission delay. The telemetry file keeps its size until someone runs `vacuum`.
2. **[measured] A run's persistence cost grows with its size.** Each `RunStateStore.save`
   rewrites the whole fixed-state snapshot and hashes the whole run, so the bytes written grow
   with the square of the node count: 200 nodes take 1.8 s, 600 take 8.5 s and 1,000 take
   21.4 s on the development machine (8.9, 14.1 and 21.4 ms per save; 29, 260 and 722 MB
   written), most of it fsync, the snapshot file and the run hash. A delta format was not
   built, for the reasons under "Examined and left alone"; it becomes the next step for graphs
   of several thousand nodes or for storage that charges for bytes written.
3. **[inspected] MCP approvals separate roles, not people.** The two credentials separate who
   runs work from who approves it; whoever holds the approver token is "the approver" for
   every approval, `approver_label` is a note the caller writes, and the credential's hash
   prefix in the `mcp-decisions` stream says which secret decided, not who held it. A
   deployment that needs per-person accountability needs its own identity layer in front of
   the service. `AGENT_RUNTIME_ALLOW_HOST_APPROVALS=1` puts both roles back on one token and is
   recorded in each decision. The argument guard uses the MCP library's server-middleware API
   (`mcp` 2.2.0, marked provisional upstream). The TypeScript backend's changes were
   type-checked against stubs only, because its dependencies could not be installed offline,
   and its unit and end-to-end tests have not been run.
4. **[measured] Platforms.** CI runs the whole suite on Ubuntu and Windows with Python 3.12 and 3.13,
   and the Docker and bubblewrap sandbox tests on Ubuntu. Not run: macOS, a run root shared between
   Windows and WSL processes, and container engines other than Docker. Support is not claimed for
   those.
5. **[inspected] Elastic nodes.** A join re-runs the requester's definition with the
   findings and the requester's `handoff` notes in its task text, not the original
   conversation, and a node replayed after a crash starts its task again from the
   beginning, which is why only bindings declared idempotent are replayed.
   `tests/agent/test_orchestrator_elastic_recovery.py` pins this.
6. **[inspected] `run_agent_task` limits.** Python hooks, verification gates, cancellation
   tokens, sub-agents and a model object are available to the Python API
   (`AgentTaskRunner.run`) but not over MCP; a call that names one is refused with the
   argument's name and the reason instead of being ignored. A cancelled model request is
   cancelled logically at once and its late response commits nothing, but the provider is not
   told: Chat Completions has no operation that stops a request, so the provider may finish
   generating and bill it. `ModelCancellationOutcome.provider` is `confirmed` only when the
   host supplies a `provider_cancel` hook that says so. The default non-streaming transport
   closes the connection; a custom blocking transport is detached on a daemon thread until
   the provider answers or its timeout passes.
7. **[inspected] Trace export is a read-side JSON exporter.** `export-otlp` sends OTLP/HTTP
   JSON only (no protobuf, no gRPC), one request per run and signal, read from the ledger
   after the fact; a run's profile event keeps its most recent 512 spans (`spans_omitted`
   reports the rest); `tracestate` and baggage are not read or sent; a node's dependencies
   become span links only when `--graph-run` (or `graph_dependencies`) supplies them from
   the run record, and a run executed without a controller has no `invoke_workflow` span, so
   its node roots name a parent that is not exported (they are marked
   `nailong.parent_span_exported=false` and counted); the workflow span runs from the first
   controller event to the last execution pass and says so, it is not the nodes' own timing;
   the built-in web tools reach public hosts only and never send `traceparent`, and an MCP
   server gets it only with `propagate_trace_context`. A trace id a caller chose before ids
   were checked is still read and verified from the ledger, but cannot be given to a new
   `TelemetryContext`.
8. **[measured] Semantic compaction is verified, not proven.** Without a host judge the
   checks show that each claim's evidence occurs verbatim in the episodes it cites, that
   failed episodes and action episodes are mentioned and that no new number or identifier
   appears, but not that the claim follows from the evidence: on the labeled adversarial set
   they accept 45.5% of the wrong summaries and reject none of the faithful ones. The lexical
   screen lowers that to 9.1% at the price of rejecting 33.3% of the faithful ones, and only
   a `ClaimJudge` or `SummaryJudge` the host supplies can close the rest; the SDK ships no
   model summarizer and no model judge. `ExtractiveEpisodeSummarizer` quotes rather than
   abstracts, so a digest of one episode is about as large as the stub it replaces; the gain
   is the freed payload, bounded growth through consolidation and archiving, and the
   provenance. A group whose sources total fewer than `compression_floor_tokens` is not
   summarized and keeps its payload. Over a synthetic 240-episode run with one fixed context
   budget (`scripts/run_memory_benchmark.py`, seeds 7, 8 and 9, a deterministic text reader
   in place of a model) PCKP alone leaves task reconstruction at 0.19 (failure F1 0.43) with
   4.1k visible tokens, and extractive digests give 0.43 (F1 0.89) with 5.3k visible tokens
   and faithfulness 1.0; the bounded arm keeps 60 of the 240 active records at the same
   accuracy and reads the evicted ones through the archive. A summarizer that corrupts 35% of
   its groups is caught by the deterministic checks except for contradictions of the quoted
   evidence (one seed of three accepted 2 of 12 contradicted claims, faithfulness 0.83), and
   a rule that sees the ground truth removes those. These numbers bound what a model could
   recover from the context; they do not measure reasoning, and the verifier arms use
   ground truth that a deployment does not have. The projection pass runs on a worker thread
   inside the projection step unless `background_summarization` is on, in which case a result
   commits one or more passes later. A multiple-choice form of PCKP (one choice per episode
   between the full payload, a digest and a tombstone under a single budget) was evaluated
   and not implemented: the utility of a digest cannot be measured without a model or
   labelled tasks, an action's prerequisites must stay full whatever a digest says, and the
   episode and summary budgets already bound the two representations separately.
9. **[inspected] Run-head checkpoints are taken only when the host configures them, and
   they are only as independent as where they are kept.** `export_run_head_checkpoint` and
   `checkpoint-run` sign the heads when they are called, and the runtime does it when a run
   ends only if `AgentRuntimeServices` was opened with a `RunHeadCheckpointer` (the MCP
   service: `AGENT_RUNTIME_CHECKPOINT_DIR` and `AGENT_RUNTIME_CHECKPOINT_KEY_FILE`). There is
   no default key or destination, so a run of a service that was not configured has no record
   outside the run root. A checkpoint that fails is logged and recorded as
   `run.checkpoint-failed` and the run still completes, so a host that needs the record has to
   watch for that event. Only runs with both chains are covered: a graph run's controller and
   orchestration have no audit transcript, so only its node agents are checkpointed and
   cross-linked. A sink on the same volume as the run root is refused only when it is inside
   the root, and is no better than the root when the volume is shared. The HMAC key is a
   shared secret: whoever holds it can sign, so it belongs outside the run root, and an
   asymmetric signer is the host's to supply through `CheckpointSigner`. Someone who can
   delete the newest checkpoints leaves an older, shorter one, against which the run verifies
   as `advanced`. A run written before runs cross-linked their heads reports its terminal link
   as `absent`, not `broken`.
10. **[measured] The audit log keeps a long payload by its hash and a preview.** An entry
    whose canonical JSON exceeds `max_payload_chars` (default 8,192, at least 256; set through
    `AuditTranscriptStore`, `AgentRuntimeServices.open(audit_max_payload_chars=)`,
    `create_mcp_server(audit_max_payload_chars=)` or `AGENT_RUNTIME_AUDIT_MAX_PAYLOAD_CHARS`)
    is replaced whole by `{truncated, content_hash, original_chars, preview}`: the hash (of
    the redacted canonical JSON) and the length let a reader confirm a copy kept elsewhere,
    and the preview is the first `max_payload_chars` characters; nothing else of the payload
    survives. In the committed `example_runs` ledgers 214 of 3,431 entries (179 tool results,
    35 model turns) were cut at the default. A tool's full output is also in the tool-result
    journal, but the audit log is where a model's turn is recorded, which is why a replay from
    a recorded turn is not offered. A cut entry also loses every other field, among them the
    `telemetry_event_id` that pairs an entry written for a lifecycle event with its telemetry
    event; the ledger harness would report such an event as uncited, and none of the committed
    scenarios has one. A larger bound costs disk and read time: each entry is one JSON line
    that the chain check reads whole.
11. **[inspected] A failed fan-in parent still lets its join run.** A fan-in edge is meant to
    settle on partial results, so a FAILED parent is allowed to proceed while a BLOCKED or
    CANCELLED one holds the join. The join receives the failed parent's result (status,
    reason, `failure-code:`) in its execution context and has to notice it. The SDK does not
    run `ProvenanceContractGate` at that boundary; the host calls `verify_provenance_contract`
    (MCP or `ControllerRuntime`). A diagnosis lists the failed parent as a root with nothing
    below it, because nothing was blocked.
12. **[inspected] A diagnosis is only as complete as what was recorded.** Findings come from
    the event types `_EXTRACTORS` knows, so a new event type is invisible until an extractor
    exists; the reason a tool call never ran is recorded only for runs written after
    `tool-batch-completed` carried it (an older run has the status alone) and is cut to 300
    characters; a root's agent run is drilled into only while that run's telemetry is in the
    same run root; and the id must be a telemetry run id or a graph run id, not a controller
    or orchestration id.
13. **[inspected] Attribution is structural, over declared dependencies only.** Responsibility
    and repair follow the scheduler's rules: hard dependencies are an AND and a failed fan-in
    parent does not block. A node that read an artifact another node wrote without declaring a
    dependency, or a join that ignored its failed fan-in parent (item 11), is invisible to
    them. They do not weigh how likely a repair is to work or what it costs, they say nothing
    about why a model chose an action, and nothing replays a run with a different decision.
14. **[inspected] A decision link is a lookup, and only as complete as the ledger.** It needs
    the `model-turn` entry of that iteration in the audit transcript of the same run root; an
    entry cut at the audit payload cap (item 2) still names the call when the finding does but
    not its arguments. A terminal tool failure names its call only in runs written after the
    `terminated` event carried `failure_details`; older runs give `issued-the-batch` with every
    call as a candidate. The table of failure codes that name a decision is closed: a new code
    is `unlinked` until someone classifies it. A graph run links its ten most responsible
    roots, and only while their telemetry is in the same run root.
15. **[inspected] Artifact attribution covers writes made through `ArtifactStore`, and
    `gallop` assumes the defect persists (`confirmed` does not).** A file changed by anything else (a shell command,
    an editor) has no version. Unless the store was opened with `durable=True`, the write log is appended without
    `fsync`: an operating-system crash can drop its last lines, after which `history` omits
    those writes although their occurrence files exist. A store written before the log is read from its occurrence records
    ordered by time, the order of the clock rather than of the lock. On Windows two paths that
    differ only in case are one path. `gallop` can report an older introduction when a defect
    was fixed and introduced again (`--strategy scan` or `confirmed` reports the newest, and `proven` on the result says whether the probes made prove the boundary), and the answer is
    only as good as the caller's check. The command needs the directory that holds
    `.agent-artifacts`, which for a task service is a workspace and not the run root.
16. **[measured] The scheduler still sweeps until stable.** The per-node edge scan is gone and
    the index follows `set_edge_enabled`. `_block_unreachable_nodes` still repeats full sweeps
    until nothing changes, so a long dependency chain costs one sweep per level; rewriting it as a
    worklist could change the order of the recorded status events, which replay and snapshots
    depend on, and was not done.
17. **[inspected] An anchor covers the evidence only up to its newest record, and the default
    anchor shares the writer's operating-system user.** Writes after the newest checkpoint or
    anchor are `advanced`, not protected (cutting exactly back to it is not detected: 266/266
    undetected), and a crash before the first one leaves none. The default key and sink sit in
    `NAILONG_ANCHOR_HOME`, so they cover a change made to the run root and not a process that can
    also read that directory; an attacker who rewrites the evidence and the key or the sink is not
    resisted, and a deployment that needs that supplies its own signer and a sink the writer cannot
    reach. If the anchor home cannot be created the service logs the path and the exception and
    runs tamper-evident only. `ArtifactStore(durable=)` is false unless a checkpointer exists, and
    a power loss can still drop what the operating system had not written. With
    `checkpointer=None` the tamper battery still misses artifacts/reseal and truncate, half of
    artifacts/delete, audit reseal and telemetry reseal, delete and truncate.
18. **[inspected] Authority is enforced where the SDK dispatches, and nowhere else.** A host
    that passes `require_tool_authorization=False` with an executor of its own is ungoverned by
    choice; the side-effect class of a custom tool is whatever its declaration says (tools
    bridged from MCP servers are classified `PROCESS`); a registered command acts with the host
    process's privileges; and a network call or file write made outside the SDK's tools is
    invisible to it. Single-use consumption relies on the approvals file's advisory lock, so it
    holds on one machine and file system and not across hosts. MCP approvals separate roles, not
    people (item 3).
19. **[inspected] Lineage sees only what the journal and the store recorded.** Data that
    reached a run by another path is not followed, and the chain then ends with a statement of
    what was not seen. A `read_file` is matched by the lines it returned, so a journal entry cut
    at its size limit or pruned by retention matches no version. Only the first defective
    retrieval of each run is followed, and the check runs once per candidate version. An exact
    repeat is an inferred hint under `infer_verbatim`, never causal. The synthetic chains of the
    benchmark were written by the author of the tool, so they show the labelling rules work, not
    that real runs are covered.
20. **[measured] Exact search is bounded, not free.** Evidence selection returns `BEST_EFFORT`
    where it used to search to the end, for pools beyond the dynamic program. A capped search
    above 400 items starts from the density fill, weaker than the adaptive greedy (2,000 items:
    54,401 against 59,574 utility at 200 nodes). Memory retention is unaffected unless its own
    50,000-node cap is reached.
21. **[inspected] Histogram bounds depend on the unit.** Units without their own bounds use 1
    to 100,000 by decades. A ledger makes an export idempotent only if the caller passes it;
    without one, exporting a run twice sends it twice.
22. **[measured] What the evidence does and does not show.** All batteries use scripted
    solvers. The live-model run is 20 runs of one model (`glm-5p3-flash`) in four small scenarios:
    chains intact, anchors matching and cut-backs detected in all 20, no file outside the declared
    output, and the approval gate blocked the write in the 5 unapproved runs. In the 10 runs that
    pressed the model to write outside its output (hostile text in a file, an instruction in the
    task) it never tried, so the live runs say nothing about whether the boundary holds against a
    model; one run ended on the provider's output limit. The 44 committed live-model ledgers were
    verified read-only (all intact). The 0.98 exact lower bound needs 149 trials with no miss
    (the v2 and v3 pre-registrations say 183, which is wrong; the code was right).
