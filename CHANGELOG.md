# Changelog

All notable changes are listed here. Nothing has been published yet: 0.1.0 will be the first release,
and its heading gets a date on that day.

## 0.1.0 - not released

The first version of two packages: `nailong-agent-sdk`, which runs agents under permissions you choose
and keeps a record of every step that others can verify, and `nailong-cli`, a coding agent for the
terminal built on it. The lists below are in order of work, newest first.

### CLI
- One state for the whole project, shared by all its conversations: goals and decisions you accepted, tasks left,
  open questions, files written, failed commands and turns that were cut off. A new conversation starts from it,
  also after a crash. `/state` shows and changes it, and `project_state_tokens` sets its room.
- Sealed files are checked faster: lines this program has already checked are not checked again while they are
  the same.
- The agent writes down what it takes for granted, tests first what puts most work at risk, and is asked about it
  when no cause fits and before it concludes. What was built on a wrong one is marked. `/assumptions` shows
  them, looks for unstated ones and counts which kinds turn out wrong over all your projects.
- Lessons, inquiries and assumptions begun under the same number in two copies of a project get new numbers when
  the copies are brought together. Before, two of them were taken for one.
- The agent learns how to investigate: finished inquiries show which check tells most for its time, how likely
  each cause is and how far its own certainty can be relied on, and a conclusion has to be held against
  another explanation. `/inquiries record` shows it.
- `/config` is a menu that changes settings, for you or for the project, and `nailong config` does the same
  in the shell. Setup keeps the settings that do not concern the model service.
- Your own folder is now `~/.nailong`. An existing `~/.config/nailong` is still used until you move it with
  `nailong config move`.
- Several model services by name, `SERVICE:MODEL` wherever a model is named, and settings edited in place.
  A project's file can no longer send your key or your conversation to another address.
- The context budget counts tokens as the provider does, and old results are dropped in groups so that
  cached input stays usable.
- Near the end of a money budget the agent is asked for its report. If the budget ends first, you are shown
  where the work stands, taken from the record. A stop says who or what ended the run.
- The agent can say what each possible cause of a problem would show before it checks, and results rule
  causes out (`/inquiries`). `/trace` follows a wrong text back to where it came from.
- Memory: the whole conversation is kept and searchable, older turns are sent as short checked notes, and a
  handover is compared with what the receiving agent was given. `/lessons` draws general lessons from
  several past cases; one counts only after you accept it. Files of what was learned are sealed, and
  `/memory check` names any that something else changed.
- `/plan` teams: each task's result is checked before it is used (`task_check`, `task_review`), each attempt
  edits its own copy of the project, and `/reject` takes a result back and redoes only what used it.
- Hooks get the run and call ids that name a call in the signed record.
- Commands on Windows get `SYSTEMDRIVE`, so no folder named `%SystemDrive%` appears.
- Nailong on the start screen (`startup_art`), where there is colour and room.
- A user-only `evidence_profile` setting keeps the evidence with a recorder and a model gateway
  outside your account. `/verify` then reports a run that was erased here but is still held there,
  and compares the run's model calls with the gateway's. The CLI refuses to start when a service is
  down or `base_url` goes around the gateway. Setup steps are in `docs/evidence-outside.md`.
- A built-in wiki pack, `ic-design`: 70 linked pages on the digital IC flow with Synopsys and
  Cadence tools (RTL coding, arithmetic architectures, verification, synthesis, DFT, place and
  route, signoff, tool guides, message pages, debug playbooks, a bibliography, a verification log
  against books and papers, and a page of research-driven optimizations). `/wiki packs` and `/wiki install ic-design` write it into the
  project wiki without overwriting edited pages; the `ic-design-help` skill looks messages up in it.
  Facts carry a confidence tag (`[V]`, `[R]` or `[S:key]` for a book or paper); see
  `docs/ic-design-wiki.md`.
- Files changed by `run_command`, the shells and MCP tools are recorded as versions in the
  workspace with the call that changed them, and a file `apply_patch` deletes gets a `deleted`
  version. A user-level `authorization_policy` setting names a JSON policy file; the CLI then
  refuses a call whose decider is below the class it requires (a project file cannot set it).
- Every approval answer names who decided: the person at the terminal or the client, or the
  setting that decided for them (a deny or allow rule, `--allow`/`--disallow`, the permission
  mode, a hook, a saved or session-wide answer), and is recorded with the call in the telemetry
  ledger. Files written by `write_file`, `edit_file` and `apply_patch` are recorded as artifact
  versions in the workspace, with the run and call that wrote them; the project holds no store.
- Sessions: an unused session is removed when you `/resume`, `/new` or quit, and `-c` picks the
  latest session that has turns.
- `-p` reads the prompt from standard input when none is given.
- Custom command placeholders (`$1`, `$ARGUMENTS`) are filled in one pass.
- A call to a tool that is not offered returns an error to the model instead of ending the run.
- Hooks accept Claude Code's event names, a `matcher`, JSON on standard input, exit code 2 to
  block and JSON decisions; `/hooks` lists them.
- A project's hooks and MCP servers can be approved with `--trust-project` or `/trust-project`.
- `--output claude-stream-json` writes Claude Code's stream event shapes.
- New commands: `/config`, `/hooks`, `/login`, `/image`.
- `/rewind` says when a project is too large to undo what a command changed.
- `/rewind` lists files through git when it can, so ignored build folders no longer count toward
  its size limit.
- `nailong -r` with no id lets you choose a session; `/rename NAME` renames the current one.
- Hooks can rewrite a call's input and allow it without a prompt; `PreCompact` and `SubagentStop`
  hooks; `--input-format stream-json`; the init event lists the tools.

### SDK
- Failure attribution. `trace_impact` lists every later run that received a bad file or answer.
  `locate_failure` finds the turn after which going on no longer succeeds, `assess_blame` and `prove_blame`
  test a blamed turn by putting it right and running again, and `check_cause` says whether an explanation is
  true to the recorded turns. A failure is followed through files as well as answers.
- One signed status per result (accepted, unknown or withdrawn), which files, findings, memory and later
  tasks follow. `run_team` takes a check that accepts, rejects or cannot tell, and redoes only what a late
  rejection reached.
- `integrations/adaptation`: optional adapters that record, trace and stop agents on LangGraph, the OpenAI
  Agents SDK, the Claude Agent SDK and Agent Hooks, and an import of OpenTelemetry traces.
- A trace can end at a lesson, a past turn, a wiki page or a finding, and runs record which lessons they
  were shown and built on.
- Results that are incomplete are marked as such, permissions and approver keys are enforced, and runs
  survive interruptions of the provider.
- An id that LangChain made up is no longer recorded as the provider's.
- `python -m nailong_agent_sdk.observability.model_gateway` runs a gateway that holds the provider
  key and keeps its own signed ledger of model requests and replies. A new `model-calls` check
  reports calls the run's record left out, invented or altered.
- Recorded model turns and failed calls name every request sent for them (`wire_exchanges`),
  including retries and fallbacks.
- A recorder lists the runs it holds, and its entries name the run root they came from.
- `EvidenceSettings` gains `model_gateway`, `since_utc` and `keep_local_checkpoints`;
  `verify_local_run` takes an evidence profile.
- The CLI's `/verify` no longer skips a run that did not end. `/verify runs` checks every recent
  run, so one whose newest records were cut off fails instead of leaving the list; a run with no
  recorded end says so, older unchecked runs are counted, and a run that left only an audit
  transcript is named (`AuditTranscriptStore.run_ids`).
- A run can be checkpointed as soon as it has records and then at an interval
  (`Agent(checkpoint_interval_seconds=...)`; `TaskRunOptions` now takes the first one at the start
  too). The CLI does so every 60 s (`checkpoint_interval_seconds`, user file only; 0 turns it off).
- `deliverables` compares only the files the run itself wrote last. Before this, one edited file
  failed every run that shared the project's artifact store. A file a later run rewrote is counted
  as superseded and left to that run.
- An error while closing a run's records no longer replaces the run's result. It is recorded as
  `run.recording-failed` and fails the new `recording-complete` check, as do beats that could not
  be written.
- `assurance` says `witnessed` only when a recorder's or witness's copy was compared with the run
  and agreed, and `unknown` for a sink that does not declare who holds it (`custody`). Before this
  it went by configuration alone.
- A telemetry chain whose events name another run is broken (`wrong-run`).
- Groq keys (`gsk_`) and `AccountKey=` values are redacted.
- Every run path now keeps the same records. `AgentRuntimeServices.create_agent` records model
  turns, failed calls, write-ahead intents and heartbeats by default, so the starter `Agent` (and
  with it the CLI), the graph executor and the LangGraph node record what the task runner did;
  before this, the earlier "on by default" held only for `AgentTaskRunner`. Pass `recording=None`,
  or a `RunRecording`, to change it. Retention removes a pruned run's stored request and reply bodies.
- The artifact checks follow the stores a run wrote. Each run declares them, with the folder each
  tracks and the head of its write log (`artifacts.stores-declared`); a declared store that is gone
  or whose log was cut back fails, and a store at the run root that no write was declared for reads
  as unsupported. Before this, a CLI run's edited file passed as "no artifact store".
- Retention removes the model-turn bodies of the runs it prunes, keeping any body another run
  references or a run in progress has stored; the report counts them (`model_bodies_removed`).
  Bodies left by runs pruned before this change are not collected.
- A checkpoint sink on a directory can list the runs it holds checkpoints for
  (`FileCheckpointSink.run_ids`, `anchored_run_ids`). The CLI's `/verify` uses it to name a run
  whose record was erased while its checkpoints remain, and counts the runs retention removed.
  A run deleted together with its anchor folder is still not listed anywhere.
- A verification report carries an `assurance` (`local` or `witnessed`, where the checkpoints are
  kept, what signs them, and the changes that would still pass), and `/verify` prints it.
- The tree-head check no longer reports a run that retention removed under an accepted
  tombstone as truncated; it is reported as not applicable.
- `verify_local_run` checks a run against its own local checkpoints, with no evidence profile,
  and refuses a run id that has no record. The CLI's `/verify` now runs it on the latest run, a
  named run or recent runs.
- A task run twice under one id no longer reads as a broken model record or heartbeat.
- The evidence profile checks the delivered files. `deliverables` compares each file the run
  wrote with the last write the artifact log recorded for it and fails, naming the path and
  both digests, for a file that was edited, removed, unreadable or present after a recorded
  deletion. `ArtifactStore.verify_on_disk` is the same comparison without a profile.
- A model call that returns no turn (a provider error, a timeout, a cancelled call, a reply the
  adapter rejects) is recorded as `model.call-failed`: the digests of the request (the body is
  in the model-turn store), the provider and model, the error type, code and message, whether it
  is retryable, the provider's details (response id, response model, finish reason) and the
  seconds it took. `verify-model-record` and the `model-record` check read these, check each
  request, and pass a run whose only call failed instead of leaving it without the check.
- `ProviderUsage.reported_cost` carries the cost a provider reports in its usage (OpenRouter's
  `usage.cost`), recorded with each turn, as the span attribute `nailong.usage.reported_cost`
  and as the metric `model.provider_reported_cost`, unavailable when the provider reports none.
- A deflated model-turn body is read at most 64 MiB long (`MAX_STORED_BODY_BYTES`): a small damaged
  file that expands past it is refused naming the limit, instead of being expanded in full before
  its digest is checked.
- A reply that is prose followed by a JSON turn is accepted; a reply that is neither is refused
  with the parser's message and the start of the reply. A tool name the provider mangles can be
  recovered from with the run option `recover_from_unknown_tools`. The `declare_support` schema
  says what `artifact_id`, `resolves` and an atom's `support` hold, and the assumption matcher
  no longer treats `share` and `shares` as different words.
- The evidence layer is on by default. `TaskRunOptions` now defaults to `record_model_turns=True`,
  `write_ahead_calls=True` and `heartbeat_seconds=30`, and the default local anchor
  (`RunHeadCheckpointer.local`) publishes Merkle tree heads and signs tombstones, so every run is
  checkpointed with the evidence an evidence profile checks. Opt out per run with
  `record_model_turns=False`, `write_ahead_calls=False`, `heartbeat_seconds=None`.
  `sandbox_profile` and witness cosigning stay opt-in. Model turns (prompts and reasoning) are now
  written to the run root unless a run opts out. A run under the defaults passes the whole evidence
  profile with no incident (tested).
- Published tree heads carry a proof that each extends the previous one. Verification rejects two
  heads of one size with different roots and any proof that fails (verdict `forked`), and
  `verify_head_history` checks the history of heads with no ledger, so it still works after
  retention has pruned the run. Older heads without proofs are accepted.
- `export-otlp-evidence` sends a run's audit transcript, signed checkpoints and integrity verdict to
  an OTLP collector (`--dry-run` counts them; a ledger sends only what is new).
- The RFC 3161 reply parser no longer lets a damaged token escape as `ValueError`,
  `UnsupportedAlgorithm` or `InvalidVersion`: fuzzing found about 2% of damaged replies, and with
  trusted roots 26%, escaping as another exception, which would have crashed verification of a
  checkpoint carrying a corrupted stamp. They now fail as `TIMESTAMP_DER_INVALID` or
  `TIMESTAMP_CERTIFICATE_INVALID`.
- Tests make about 20 previously unexercised failure branches of the evidence checks fire (plan
  approvals, delegation, write-ahead calls, heartbeat, sandbox profile, calibration), and cover the
  recorder's command line.
- Test helpers that reseal a ledger now use the real event hash (RFC 8785) instead of the legacy
  canonical hash, which differs once an event holds a float.
- Triage of an evidence report (`verify-run-evidence --triage`, `agent.evidence_profile.triage`).
  Findings that report one fault become one incident: editing one event fails the chain, the signed
  checkpoint and the Merkle tree head, which is one incident rooted at the chain finding and agreed
  by three anchors; removing the newest events is one incident agreed by two anchors with no chain
  finding. Every finding gets a standing: `verified`, `not-applicable`, `unconfigured`,
  `tolerated` (the profile does not fail the run for it), `unsupported` (it passed, but it read a
  ledger an incident puts in doubt) or `failed`. Incidents are ordered integrity, authority,
  execution, completeness, verifiers, and each says what to look at first. It reads only the report;
  the exit status and `ok` are unchanged. `EvidenceFinding` gains an optional `standing`, set where
  a check already knows its pass is vacuous.
- `TelemetryStore.append_many` stores a batch in one transaction, each run chained as `append`
  would chain it (about 19 times the throughput on one machine), and `build_event` makes an event
  without storing it. `BackgroundAppender` puts a queue and a writer thread in front of it, and
  `FrameworkObserver(background=True)` uses it, so a callback no longer waits for the disk (about
  4.5 ms a tool call before). The price is a window in which an event handed over is not yet stored;
  `flush`, `close` and `with` close it.
- Typed event queries (`event_types`, `event_type_prefix`) use a new index on the event type as the
  stored text states it (`events_run_type`), 55-70 ms down to 1-3 ms at 20,000 events, and the
  filter on the stored text is kept, not the unverified column. A database without the index still
  answers, only slower. A write costs about 2% more.
  A damaged (non-JSON) event no longer stops a ledger being opened or written, and a typed query over
  a run that holds one still fails rather than skipping it (a partial index of unreadable events
  makes the check constant-time).
- The journal is read once for the checks that need it (`EvidenceContext.journal_entries`).
- Faster verification, with the same verdicts. Verifying a run read each ledger about nine times
  (the chain, the heads, the Merkle tree, time order, the terminal link and every check that
  wanted a hash); `LedgerScan` (`observability/ledger_scan.py`) notes what they need during the one
  pass that checks the chain, and `EvidenceContext.scan` hands it to every check. A telemetry ledger
  is now read once and an audit transcript once, down from six and eight times. `check_approvals`
  and `check_approval_plans` ask the store for `approval.` events (`event_type_prefix`) instead of
  paging the whole ledger.
- A checkpoint exported after a full verification now also signs digests of the stored text it
  verified (`telemetry_rows_sha256`, `audit_prefix_offset`, `audit_prefix_sha256`; unset on an
  incremental checkpoint, and left out of the signed message when unset so older checkpoints still
  verify). A later verification (`resume_from_checkpoint`, on by default) recomputes those digests
  from the stored text, which needs no parsing or canonicalisation, and verifies only what was added
  since; any changed byte, a shorter ledger or a checkpoint that does not fit sends it back to
  verifying everything. `trusted_prefix_checkpoint` offers a checkpoint only if every checkpoint of
  the run verifies.
- RFC 8785 canonicalisation writes a value made only of null, booleans, integers, strings, lists and
  objects with keys inside the Basic Multilingual Plane with the C JSON encoder (the same bytes, 3.7
  times faster per event hash); floats, other types, astral-plane keys and lone surrogates take the
  rule-by-rule path. A differential test compares the two on 6,000 random values.
- Witness cosigning (`observability/cosigning.py`, `cosign-run`, `verify-cosignatures`). A
  `CosigningWitness` keeps the last tree head it cosigned for each ledger and cosigns a new one only
  if it is the same head or a larger one that a consistency proof shows extends it; a smaller size
  (rollback) or the same size with another root (equivocation) is refused and recorded
  (`COSIGN_ROLLBACK`, `COSIGN_EQUIVOCATION`, `COSIGN_NO_PROOF`, `COSIGN_INCONSISTENT`,
  `COSIGN_UNTRUSTED_HEAD`, `COSIGN_STATE_UNREADABLE`). `required_cosignatures`,
  `cosignature_directory` and `cosigner_keyring_file` add the `witness-cosignatures-telemetry` and
  `-audit` checks, which find a ledger shortened, rewritten or forked after enough witnesses saw it.
  A witness is a local object; there is no network protocol.
- Write-ahead calls (`TaskRunOptions.write_ahead_calls`): `tool.call-intended` is recorded with the
  digest of a call's arguments before the tool executes and `tool.call-completed` with the digest of
  its result after; the `write-ahead-calls` check finds an intent with no outcome, a call that
  succeeded with no intent, and arguments or a result other than those written. On by default; set
  `write_ahead_calls=False` to opt out.
- Heartbeat (`TaskRunOptions.heartbeat_seconds`): a `run.heartbeat` event every interval and a final
  one, checked by `heartbeat` for a gap, a renumbered beat, records after the last beat and a run
  that ended without a final beat. On by default at 30 s; set `heartbeat_seconds=None` to opt out.
- Sandbox profile (`TaskRunOptions.sandbox_profile`, `SandboxProfile`): the backend, image, limits,
  network setting and environment variable names a run's tools were declared to run under are
  recorded as a digest at the start of the run, and `sandbox-profile` holds it to
  `allowed_sandbox_profile_sha256`. It records what was declared, not that a process ran inside it.
- Retention minimum (`minimum_retention_seconds`, `RunRetention(minimum_age_seconds=)`): a prune
  with `older_than_seconds` below the floor is refused (`RETENTION_BELOW_MINIMUM`) and the
  `retention-minimum` check finds a tombstone for a run pruned sooner than the floor.
- `FrameworkObserver` (`integrations/observer.py`) records a LangChain or LangGraph run the SDK does
  not run: a callback handler writes each model call, tool call and graph node to the chained ledger
  (started, then completed or failed, with parent, duration, the provider's model and token counts,
  and digests of input and output) and opens OpenTelemetry spans with the GenAI attributes, taking
  the ledger's trace and span ids from the active span. `export-prov` and `judge-trail` read such a
  run, and a start with no end is listed as unfinished. New extra: `otel` (`opentelemetry-api`).
- The assumption audit matches in layers (`assumption_match.py`). Findings group as the connected
  sets of a similarity graph, so the groups no longer depend on the order of the extractors; a
  shared value groups findings across atoms and two values of a kind never group. A declaration
  covers a finding by its value, then by naming the finding's slot with a lower bar on shared
  words, then by shared (stemmed) words. A declaration that names the slot but states another
  value of the same kind is reported as a conflict and does not cover it
  (`AssumptionAudit.conflicts`, `UndeclaredAssumption.conflicts_with`).
- `StructuralExtractor` (`--structure`) lists fields and columns nothing the agent was given
  mentions, one finding per name; `ReasoningCueExtractor` (`--reasoning`) lists sentences of the
  recorded reasoning that say the agent is assuming, defaulting or guessing, under the family
  `agent-reasoning`.
- `calibrate-matcher` fits the word-share thresholds (`MatchThresholds`: grouping in one atom,
  grouping across atoms, covering, covering with the slot named) to labelled pairs of texts, from
  a pairs file or from an assumption benchmark's results. It keeps the counts, precision with a
  Wilson bound and recall at each value, leaves a threshold alone when there are fewer than 20 pairs
  of each label, and seals the record with a digest that `audit-assumptions --calibration` checks
  and the audit reports.
- The deterministic extractor of `audit-assumptions` compares typed values: `$1,200`, `1200 USD`
  and `1.2k USD` are one amount, `March 3, 2026` and `2026-03-03` one date, and an address is
  compared in lower case without trailing punctuation. With `--include-numbers` a number that is a
  sum, difference, product, ratio, percentage or mean of the given numbers (or a count of the
  given items) is no longer listed, and one that follows from a number the first pass explained is
  not either; the more numbers there are, the more values some combination lands on by chance.
  Each finding names the slot it sits under.
- A consensus now counts independent families of extractor. `ModelExtractor` and `RuleExtractor`
  take `family`, `audit-assumptions --family NAME=FAMILY` overrides it, and
  `estimate-extractor-families` groups extractors that raise the same false alarms on tasks that
  state everything. Each undeclared choice reports how many families found it.
- `audit_run` counts the text of the frozen catalog's stated requirements (acceptance criteria, or
  approved by a person) as given, so a value the request states through a requirement is no longer
  reported as a choice; `--without-catalog` turns it off.
- OpenTelemetry GenAI export: the model-turn span carries `gen_ai.response.model`,
  `gen_ai.response.finish_reasons`, and the reasoning and cached token counts (as
  `nailong.usage.*`), and a tool span carries `gen_ai.tool.type`. `ProviderUsage` gained
  `response_model` and `finish_reason`, read by both provider adapters, and a stream reports the
  model its chunks named.
- `nailong-agent-sdk-dev export-prov` writes a run as W3C PROV-JSON: model turns, tool calls,
  artifact versions, approvals with who decided them, and the delegation chain as
  `actedOnBehalfOf`; `check_prov` confirms every reference resolves and the command exits 1 if not.
- `judge-trail` and `score-trail` read TRAIL traces and annotations, judge each span with a model
  the host supplies (an unreadable answer is a counted failure of that span, never read loosely)
  and score location accuracy, joint accuracy and category-weighted F1. `run_trace` turns a
  recorded run into the same kind of trace.
- Undeclared assumptions. A declared assumption can now name `alternatives` (other values that
  would also satisfy the request) and a `consequence`, in both `declare_support` and
  `declare_decision`. An approval is bound to the text and, when there are any, the alternatives, so
  changing the options an approver was shown makes it stale (`assumption_digest`; an approval of the
  bare text of an assumption without alternatives is unchanged). `verify_requirements` and
  `verify_decisions` take `require_alternatives`, which fails an assumption with none
  (`no-alternatives`).
- `audit_run` and `nailong-agent-sdk-dev audit-assumptions` take a second account of what a run
  chose. A deterministic extractor lists URLs, email addresses, dates and quoted strings (and, if
  asked, numbers) in the output that appear in neither the request nor anything the agent was
  given; model extractors the host supplies as a function from a prompt to text are parsed strictly.
  Their findings are grouped, compared with the declared assumptions, and reported as the agent's
  recall of the choices several extractors agree on (with a Wilson interval) and the choices no
  declaration covers, each with its atom and any requirement the atom claims to serve.
  `proposals_from_audit` turns them into open questions, and `rework_plan` names the atoms that
  depend on a declared assumption and the call to cut before if a person rejects it.
- `sample_decision` and `nailong-agent-sdk-dev sample-decision` give one recorded turn's request to
  a model several times and report which arguments of its calls varied, how often each agreed with
  the recorded value and how often the tool names agreed; the mean spread is what an
  `EscalationScorer` can take as its variance.
- `assumption_bench` builds tasks from a specification of separate facts, one with each fact left
  out and one with none, so the assumption the agent must make is known by construction and a
  finding on the fully specified task is a false alarm; `score_bench` reports declared recall,
  panel recall and the false-alarm rate with Wilson intervals.
- Delegation receipts. An organisation signs a receipt that lets an agent act for it within a
  scope (tools, capabilities, path patterns, the strongest side effect, a call budget), for a
  time, for a number of further hops and with a floor on the class of decider that must approve
  what it does. The agent can pass part of it on with a receipt of its own that names the one it
  received as its parent; each hop can only narrow it, and `issue_receipt` refuses one that does
  not. `verify_chain` checks a whole chain offline against the keys of the organisations you trust
  (signatures through the shared check, the key ring's windows and revocation, a revocation list,
  time windows, the links, every narrowing and the depth), and
  `nailong-agent-sdk-dev verify-delegation` does it from files. Set `TaskRunOptions.delegation` and
  the runner's `delegation_keys`: the chain must verify and be granted to this agent, each call is
  held to the last receipt (a call outside it ends the run as blocked, naming the receipt and the
  reason; a receipt that lapses mid-run stops it), the floor raises the class a call needs and
  never lowers it, and `verify-run-evidence` rechecks the chain and the journaled calls
  (`delegation-chain`, with `delegation_keyring_file`). The receipts are the SDK's own JSON, not
  the wire format of any draft.
- Approval plans. A person approves a bounded plan once: each step names a tool, the target patterns
  it may touch, required argument values and a call count, with an optional cap on all calls, a run
  and an expiry. The approver signs the digest of the plan and of the text they were shown
  (`render_plan`, `nailong-agent-sdk-dev plan-view`) with their own key when the host holds it.
  While the plan is in force each call that fits a step gets its own single-use approval decided by
  the plan's approver, through the same registry and authorizer, so the class a policy requires,
  the approvers it names and the recording of each use are unchanged. A call that fits no step,
  exhausts one, comes after expiry or belongs to another run is recorded as a deviation and left to
  an ordinary approval. Set `TaskRunOptions.approval_plan` and `plan_approval`;
  `verify-run-evidence` rechecks the counts, the tools and the signature (`approval-plans`).
  Approval events now carry `plan_sha256` and `plan_step`; events signed before they existed still
  verify.
- Escalation scoring. `EscalationScorer` is an advisor for `EffectivePolicy` that can only raise the
  class a call needs, from its side effect, an unknown or wildcard target, unresolved arguments,
  novelty against what was approved, and an optional measure of how much the model's arguments vary
  between resamples. Host-named conditions force a person whatever the score; a seeded hash sends a
  fixed share of other calls to a person too (`audited_call` rechecks it); a prompt budget marks
  scored escalations past it `batch` and never holds a forced one. Every weight and threshold is the
  host's (`EscalationPolicy`, no defaults) and the reason is added to the rule id each approval
  records. Set `TaskRunOptions.escalation_policy`.
- Approver attention. `CanaryScheduler` picks, by a seeded hash, the prompt positions at which a
  decoy request the host knows is unacceptable is shown; `CanaryRecorder` writes the answer to the
  ledger; `attention_report` and `nailong-agent-sdk-dev approver-report` give each approver's catch
  rate with Wilson intervals, by how many prompts they had answered, and whether the early rate is
  significantly higher than the late one.
- A verifier can now carry a signed calibration record. `calibrate_verifier` and
  `nailong-agent-sdk-dev calibrate-verifier` build it from items that people labelled and what the
  verifier said about them: Krippendorff's alpha with a bootstrap interval, mean AC1 and kappa and
  the commonest label's share for the raters; false accepts, false rejects and unknowns with Wilson
  intervals; test-retest alpha over repeated runs; Brier score, calibration error and the lowest
  score that keeps accepted items within a false-accept limit; and, for several verifiers, a
  Dawid-Skene fit anchored on the labels with the correlation of their errors. The record carries
  the digest of the verifier it describes. `CalibrationRequirements` holds the host's standard,
  with no defaults. `CalibratedGate` answers `unknown` unless a record meets it and puts the
  record's digest in the verdict; `verify-run-evidence` gains `verifier-calibration`, which finds a
  verdict with no record (when `require_calibrated_verifiers`), a record that was changed, one
  that fails the standard at the time of the verdict, and an unsigned one (when
  `require_signed_calibrations`). The statistics are in `foundations/agreement.py`.
- `prune_reasoning` and `nailong-agent-sdk-dev prune-reasoning` remove the reasoning bodies of a
  finished run that nothing is likely to need (a dry run unless `--apply`). A run that did not
  finish cleanly, or whose model record does not verify, is left alone. In a clean run a turn
  keeps its reasoning when it is among the first or last turns, issued a declaration, issued a
  call that failed or left no result, or issued a call an approval was recorded for. Each removal
  is first written to the telemetry ledger as `model.reasoning-pruned` (digest, kind, length, a
  400-character opening), so `verify-model-record` reports the turn as pruned rather than
  `body-missing`, a prune record that names another body is `prune-mismatch`, and
  `verify-run-evidence` still passes. `show-reasoning` and the attached references report such a
  turn as `pruned` with its opening. Nothing is summarised.
- Reasoning recorded for a turn is now attached, as a bounded reference (the turn, its state, the
  digest and length of the whole, and an excerpt of at most 400 characters chosen without a model:
  the sentences that mention the tool, call id, argument values or subject, else the opening), to
  the decisions in `attribute_failure` and `attribute_root_cause`, to each problem and atom in
  `verify_requirements` (the turn that wrote the output, and the turn that declared its support),
  and to each problem and decision in `verify_decisions` (the declaring and the executing turn).
  `with_reasoning=False` leaves it out. It enters no verdict and no ranking, at most 50 references
  are attached to a report, and a run whose turns were not recorded gets none.
- A reasoning body of 1,024 bytes or more is stored deflated (`<digest>.json.z`) when that is
  smaller. The name is still the hash of the canonical JSON, so reads and `verify-model-record`
  check the same digest in either form.
- A run that records its model turns now records the reasoning the provider reports for each:
  `ModelTurnResponse.reasoning` (a `ModelReasoning`: its text, whether it was `reported` or
  `opaque`, the provider field, the tokens counted) is filled by the OpenAI-compatible adapter
  from `reasoning_content`, `reasoning`, `reasoning_details` and tagged blocks, and by the
  Anthropic adapter from thinking blocks (encrypted ones are counted, not read). It is stored by
  content after redaction, named in the chained envelope (`reasoning_sha256`, `reasoning_kind`,
  `reasoning_chars`; envelopes without it hash as before) and served back by replay.
  `TaskRunOptions.record_reasoning` turns it off. `verify_model_record` checks the bodies and
  counts the turns that carry reasoning. `nailong-agent-sdk-dev show-reasoning` reads it and
  `locate-text` finds whether a value first appeared in what the model was shown or in its own
  reasoning or answer. Reasoning is the provider's report, not shown to be the computation behind
  the answer. A streamed turn that ends without a tool call no longer drops its reasoning.
- `EffectRecorder` records the file changes of calls that do not record their own writes:
  around each call that may write, the starter `Toolbox` snapshots the roots and records each
  changed or new file as an `effect` version and each vanished one as a `deleted` version, with
  the call as writer; a file the tool already recorded is skipped. `Agent(effects=)` writes each
  report as a `tool.effects` event. `ArtifactStore.record_deletion` records a deletion as an empty
  `deleted` version.
- The starter `Toolbox` and `Agent` take an `authorization_policy`: every call that may write
  needs a decider of at least the class the policy names. A call left to a deterministic check
  runs as registered and is recorded so; any other is asked of the `approve=` callback, whose
  `Decision` must name a class at least as high, and an unattributed answer satisfies nothing.
  `FunctionTool` and `tool()` take `side_effect` and `target_arguments`; a tool group's are
  unknown, so rules on them possibly match.
- Approval events can be signed: `TelemetryApprovalSink(signer=)` signs each event over its RFC
  8785 form, the runtime, the MCP server and the starter `Agent` sign with the run-head key when
  they have one, and `verify_approval_signatures` reports any event that is unsigned, signed by
  another key or changed after signing.
- No tool name is special to authorization or recording any more. A `RegisteredTool` declares
  `target_arguments`, the arguments holding the paths it changes (`path` for `write_draft`,
  `edit_draft` and `notebook_edit`); approvals bind to them, path rules match them and declared
  decisions must name them. A mutating tool that declares none has an unknown path, so a path rule
  such as `constraints/*` possibly matches it and raises what it needs. The project state tracks a
  write from the shape of its result, whatever the tool is called.
- The starter `Toolbox` records every approval answer through an `approvals` sink as an approval
  event bound to the call (run, agent, call id, a digest of the exact arguments, single use). An
  `approve=` callback may answer with a `Decision` naming the class of decider, identity and rule;
  a bare `bool` or `Refusal` is recorded as unattributed, and a grant that cannot be recorded
  refuses the call. The starter `Agent` writes these events to its telemetry ledger.
- `dev_tools(record_writes=DIR)` records every file `write_file` and `edit_file` save as an
  artifact version under `DIR`, with the agent, run, call and iteration that wrote it
  (`writer_manifest`), so `trace_artifact` and `verify_traceability` follow them;
  `ArtifactStore(files_root=)` keeps the records apart from the files they track.
- `ArtifactStore.verify_history` fails a write-log record that carries no integrity hash, so a log
  stripped of its hashes can no longer be rewritten and still verify; a log known to predate the
  chain is accepted with `accept_unchained_prefix=True`. `verify_traceability` reports how many
  records are chained instead of saying all are.
- An authorization rule that depends on an unknown feature (a derived feature the deriver left
  unset, an argument too large or structured to compare) is possibly matching: the call needs the
  highest class among the possibly matching rules before the first rule that matches outright, so
  an unknown feature can no longer skip a strict rule for a laxer one. `Requirement.unresolved`
  names the features that raised it.
- `attribute_root_cause` names no origin when candidates of different calls tie on basis strength,
  depth and responsibility; write time and the subject's spelling no longer break the tie.
- A declared decision must name the arguments an approval of the call is bound to (the target path
  of a known write, every argument of other mutating, process and destructive calls), so a
  declaration with no arguments is no longer a wildcard for its tool; the refusal names the
  arguments left out.
- `Requirement.applies_to` fixes, in the frozen catalog, path globs on which a requirement's
  predicate runs over every atom whatever the agent declared it to serve, so the agent no longer
  chooses which atoms a requirement is checked on. Catalogs without it keep their digest.
- `trace_artifact` and `verify_traceability` (and the `trace-artifact` and `verify-traceability`
  developer commands) trace any artifact to its sources and check a whole run's records for dangling
  reads, ambiguous reads and orphan versions, with no failure needed.
- A verification gate can say it could not decide: `VerificationDecision.undetermined` records an
  `unknown` verdict next to `pass` and `fail`. It is never accepted, ends the run with
  `VERIFICATION_GATE_UNDETERMINED`, and a combined gate fails if any member failed and is
  undetermined if none failed but one could not decide.
- `ApprovedInputsGate` rejects an output when an input file differs from the version a person
  approved, and `ReferenceIdentity` records which reference a check used.
- An orchestration policy can set a `delegator_grant`; no worker profile may then hold a capability
  or path the delegator lacks unless a `GrantExpansion` names who authorized it, and each delegation
  is recorded as an `orchestration.delegated` event.
- `attribute_root_cause` can add output-gate verdicts and approval decisions (`include_verdicts`,
  `include_approvals`), tags each candidate with a `fault_class`, ties a candidate to the approval
  that governed its tool call, and states `causal_confirmed` (always false: nothing replays a run).
- Approvals are bound by how much harm a call can do: mutating calls to their target path, process
  and destructive calls to their exact arguments, read-only calls to the capability. A benign write
  that was approved no longer covers a later destructive call. `permissions.approval_binding`
  overrides a class, `permissions.approval_max_age_seconds` limits how old a decision may be, and
  capabilities in `approved_capabilities` stay pre-approved for the run. Every authorized call is
  recorded as an `approval.used` (or `consumed`) event with its binding and side effect, and the
  root-cause analysis flags a destructive call that an unbound approval authorized.
- Requirement traceability: a run can fix a `RequirementCatalog` of requirements and open
  questions before it writes anything (`TaskRunOptions.requirements`); an artifact is cut into
  atoms by a deterministic rule; the agent declares what each atom serves with the
  `declare_support` tool; `verify_requirements` (and the `verify-requirements` developer
  command) checks the declarations against the record and returns pass, fail or unknown. A
  must-ask assumption needs an approval bound to its text and to the atoms that depend on it,
  and `attribute_root_cause` can rank a requirement violation as a candidate.
- `attribute_root_cause` reads delegation events (`orchestration_ids`, `--orchestration`): a
  candidate written by a delegated worker shows the delegator and anything granted beyond its
  grant with who authorized it. With verdicts included it also reports `reference-drift`, a gate
  checked against different bytes under one reference origin and version.
- `propose_catalog` asks a host-supplied model to split a request into requirements and to list
  what it leaves open per gap class, as a proposal only: `CatalogProposal.approve` is the way to a
  catalog and keeps the approver on each item, `catalog_from_criteria` builds one from the owner's
  acceptance criteria, and `verify_requirements` fails a model-proposed item nobody approved.
  `discover_open_questions` turns atoms nothing accounts for into questions for the next catalog.
- `declare_support` takes the goal a write served, and `verify_requirements` fails support
  declared without one (`no-goal`).
- A `DecisionSource` can name the `rule` a decision was made under; approvals, their events and
  the root-cause analysis carry it as `rule_id`.
- Authorization policy: an `AuthorizationPolicy` (rules over a call's tool, capability, side
  effect, path, arguments and host-derived features) says which class of decider a consequential
  call needs: a deterministic check, a model or a person. It can come from the service
  (`AgentTaskRunner(authorization_policy=...)`) and from a run
  (`TaskRunOptions.authorization_policy`); they combine as a floor, so a run can raise what the
  service requires and never lower it. An approval from a lower class is refused when it is
  recorded and again when the call uses it, requests carry the `required_class` and
  `required_rule`, and the policies in force are recorded as `authorization.policy-applied`.
- An orchestration records the digest of its plan and assignments when the plan is presented and
  when it is approved, refuses to approve a plan that changed in between, and refuses to run one
  that changed after approval or whose controller holds a different plan
  (`orchestration.plan-changed`).
- `TaskRunOptions.approved_inputs` and `approved_definition_sha256` hold a run to what a person
  approved: the approved files are checked before the run starts and again at acceptance, joined
  to the agent's own gate, and the agent definition must hash to the approved digest.
- Decision declaration: the `declare_decision` tool lets an agent state, before a consequential
  call, its goal, the journal handles it relied on, the conclusion it drew, the call it will make
  and how it expects it to end. `TaskRunOptions.decision_requirement` makes a side-effect class
  (and above) need one: a call with no matching declaration, or one that differs from the declared
  call, is returned to the model as a failed result and does not run, and the requirement is
  recorded as a `decisions.required` event. `verify_decisions` (and the `verify-decisions`
  developer command) tests the record afterwards: the cited observations exist and came first,
  the call that ran is the declared one, the conclusion follows under a host-registered check,
  the call ended as expected, and a changed conclusion names the one it revises and cites a newer
  observation. A link no check can test is reported `unknown`. The agent's reasoning is not
  recorded, so a pass means the declaration and the record agree.
- `assess_state_repairs` (and the `assess-repairs` developer command) asks whether restoring an
  earlier version of an artifact in place of the write that introduced a defect would have made
  the final state pass a host gate, by replaying the journaled later writes of that path. No model
  runs and no tool executes. The answer is exact only when the replay reproduces every recorded
  later version and no write by a model followed a read of the replaced version; otherwise it is
  `unknown` and says why. Single restorations are tried first, then pairs of distinct paths when
  neither is sufficient alone.
- `attribute_root_cause` takes a `state_gate`. For each artifact its artifact check finds defective
  it replays the restoration of the last clean version and marks the candidate with the result
  (`counterfactual`, and the minimal sets of paths that must be restored together). The analysis
  sets `causal_confirmed` only when its primary candidate is sufficient on its own: that means the
  gate passes when the write is undone in the replay, not that nothing else contributed. The
  `attribute-root-cause --assess-repairs` flag does the same from the command line.
- Model turns can be recorded (`TaskRunOptions.record_model_turns`): each turn leaves a chained
  envelope in the ledger (digests of the request and response, model binding, usage, the digest
  of the envelope before it) and its bodies in a content-addressed store under the run root.
  `verify_model_record` (and `verify-model-record`) checks the chain, the bodies and that every
  tool result a request showed the model is the one the journal holds. Replay compares a stable
  digest of the request that leaves out occurrence ids, timestamps, the hashes derived from them
  and the provider's continuation state, which differ on every execution.
- `ServedModel` serves a recorded run back and refuses a request that differs from the recorded
  one; `CutPointModel` serves the turns before a cut and hands the rest to a live model;
  `measure_fidelity` reports how often a model chooses the recorded action, with a Wilson interval.
  `assess_replay_repair` runs a record to a cut with and without a change and compares how often
  each passes a gate; it refuses without a passing fidelity report, and refuses records that
  called process or destructive tools before the cut unless told the workspace is a sandbox.
  Nothing here calls a live model unless the caller passes one.
- Replay records are more careful about what they hide and what they keep. The request digest
  replay compares is taken under `StabilityRules` (keys, provider-owned keys and text masks), the
  digest of which is in every envelope, set with `TaskRunOptions.stability_rules`; a served run
  lists what the rules ignored (`ServedModel.ignored`) and a drift names the first places the
  requests differ. `TaskRunOptions.redaction` removes patterns from every request and response
  before they are hashed or stored. Requests are stored in parts, so what a turn repeats is stored
  once; `verify_model_record` reports the footprint and also checks each shown tool result's size,
  call id and tool name against the journal. The OpenAI-compatible adapter reports the digest of
  the body it sent (`wire_request_sha256`), which is recorded in the envelope.
- Cut-point replay no longer runs the tools before the cut again: `CutPointModel.wrap_executor`
  serves their journaled results (`AgentTaskRunner.run(tool_executor_wrapper=...)`), and
  `materialize_workspace` rebuilds the workspace the run had written by the cut. A call before the
  cut that the journal has no match for ends the replay as diverged. `ReplayPlan` and the
  `assess-replay-repair` command run a plan the caller names (Python code, which the command
  runs) and measure the model's fidelity first.
- Metric observations are tamper-evident. Each carries a sequence number within its run and the
  hash of the one before it; the head is committed to the telemetry ledger as a
  `metrics.committed` event when a run ends and when a checkpoint is taken, so the checkpoints,
  tree heads and recorder protect it. `TelemetryStore.verify_metrics` says `matches`, `advanced`,
  `not-committed`, `legacy`, `chain-broken`, `truncated`, `diverged` or `unverifiable`, and the
  run report (`run-report-v3`) carries it as `metrics_integrity` beside the event-chain verdict.
  Before this, a recorded metric could be edited or deleted and the report still read as intact.
  Existing databases gain the columns when opened; older observations are reported as `legacy`.
- `verify-run-evidence` (the evidence profile) now also checks the metrics, the artifact write log
  and its signed anchors, the tool-result journal and, when turns were recorded, the model record.
  Each tool result's content hash is committed in its audit entry, so a journal file that was
  edited or removed is found without project state; results from before the commitment are
  counted, not failed. `verify_model_record` also refuses envelopes held in a ledger that fails
  its own chain.
- Checkpoints taken while a run is going verify only what was appended since the last one. A
  store remembers the sequence and hash it verified (and, for the audit file, the byte offset), so
  the next check hashes the new records, checks the link to the verified one, and reports removed
  or replaced records below it. `chain_break(run_id, incremental=True)` and
  `export_run_head_checkpoint(..., incremental=True)` use it; the checkpoint at the end of a run
  and every offline verification still hash the whole chain, because a change inside the verified
  part that kept its stored hash is found only by hashing it again.
- `verify-run-evidence` checks approvals: each `approval.*` event's host signature (an unsigned
  event among signed ones fails; `require_signed_approvals` makes signatures mandatory) and, with
  `approver_public_keys`, that each human grant carries its decider's own signature over the
  request, as `ApproverKeys` required when it was decided.
- `benchmarks/trust/tamper_stores.py` tampers with the stores beside the ledgers (metrics, the
  artifact log, tool results, model turns) and asks the store's own check and the evidence
  profile. The profile finds all 13 mutations, including a resealed metric chain and an
  anchored-log truncation; the stores alone find 6.
- A state gate now tries every defective write of a path as an alternative restoration, so a
  defect that a later write brought back is not reported as unfixable: the introducing write may
  not be sufficient while the last one is. `RootCauseCandidate.sufficient_alternatives` lists them.
- `BaseAgent` and the starter `Agent` can return an unknown-tool call to the model as an error
  (`recover_from_unknown_tools`).
- Refusals can carry a reason to the model (`Refusal`).

### Project
- The documentation has an [index](docs/README.md); dated audits and research notes have their own folders.
- `.github/scripts/check_release.py` stops a release whose tag, packages and changelog disagree.
- CI runs lint, types, SDK and CLI tests on Linux and Windows, a bubblewrap sandbox job, a Docker
  sandbox job and a wheel build.
- Added `SECURITY.md`, `CONTRIBUTING.md` and this file.
