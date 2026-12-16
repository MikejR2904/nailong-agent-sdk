# Where the SDK stands on each CA2 research question

Re-audit of `nailong-cli` on 2026-11-22, updated 2026-11-24 for incremental checkpoint
verification, signed approvals checked offline and the tamper battery for the other stores, and
2026-11-26 for the record's gaps (write-ahead calls, heartbeat, sandbox profile, retention minimum,
witness cosignatures), interchange (OpenTelemetry GenAI, PROV-JSON, TRAIL), LangChain and LangGraph
observation, and the assumption audit's matcher: commit `891422f` plus the uncommitted tree, which now
includes this session's fixes (E1–E7, E2/E3, effects, tombstones, starter policy, signed
approvals) and model-turn recording and replay added in parallel (`agent/model_recording.py`,
`agent/model_replay.py`, `developer_tools/model_record.py`, `developer_tools/replay_repair.py`).

Status words, as in CA2 §7.2: **implemented** (code and tests exist), **tested in controlled
conditions** (a labelled benchmark measured it), **validated in EDA** (nothing is, yet).

One caveat covers every row. The measured numbers below are the locked Trust Profile results
(lock `2ce3ab6`, `benchmarks/trust/reports/test.md`) and the three-worker corpus. They describe the
configuration that was locked. None of today's changes has been measured by a benchmark. A claim
about a new mechanism needs a new, separately reported run.

---

## RQ1. Can we reconstruct how an artifact was made and why the agent decided as it did?

**How it was made: execution traceability.**

| Piece | State |
|---|---|
| Writer of every saved version (run, call, agent, iteration) | implemented; now for every write tool, not only `write_draft`/`edit_draft`/`notebook_edit`: CLI `write_file`, `edit_file`, `apply_patch` record versions (`dev_tools(record_writes=)`) |
| Files changed by commands, shells, MCP tools | implemented as an upper bound (`EffectRecorder`): a change seen during a call is attributed to it; a change keeping size and mtime is missed; trees over 50,000 files are reported incomplete |
| Deletions | implemented (`record_deletion`, kind `deleted`) |
| Backward path from an artifact to its sources, and a whole-run closure check | implemented (`trace_artifact`, `verify_traceability`: dangling, ambiguous, orphan) |
| Integrity of those records | audit and telemetry chains strict; the artifact log's hash-stripping downgrade is closed (E1); anchors and the recorder optional. The metric observations now have their own chain whose head the ledger commits (`metrics.committed`), so deleting or editing a metric is found by the run report. Periodic run-head checkpoints verify incrementally from the last verified position and the final one in full |
| What a chain cannot show | implemented, **on by default since 2026-11-28** (each has an opt-out): calls written down before they run and their outcome after (`write_ahead_calls`, `write-ahead-calls` check: an intent with no outcome may have had an effect, and a journaled call's arguments and result are compared with the digests written); a heartbeat while the run is alive (`heartbeat_seconds`, `heartbeat` check: gaps, renumbering, no final beat); the isolation the host declared, as a digest (`sandbox_profile`, `sandbox-profile` check against an allowed list; it records what was declared, not that the process ran inside it); a floor under how soon a run may be pruned (`minimum_retention_seconds`, refused at prune time and checked against tombstones); and witness cosignatures of the Merkle tree heads (`cosign-run`, `witness-cosignatures-*` checks: a witness cosigns only a head that extends the last it saw, so a rollback or a fork is refused and recorded). A witness here is a local object with its own key and state; its independence is what the operator makes of it, and there is no network protocol |
| Runs of other frameworks | implemented, **observation only**: `FrameworkObserver` (a LangChain callback handler, so also LangGraph) writes each model call, tool call and graph node to the chained ledger as a started event and a completed or failed one, with parent, duration, the model and token counts the provider reported and the digest and size of input and output (text only if asked). It opens OpenTelemetry spans with the GenAI attributes and takes the ledger's trace and span ids from the active span. Such a run verifies for chain integrity and exports as PROV-JSON and as a trace for a judge; a start with no end shows as unfinished. The framework decides what runs, so this shows what it said it did, and it is not enforcement. Tested against real LangChain 1.x and LangGraph 1.x with a fake tracer; never against a live provider or an OpenTelemetry SDK exporter |
| The stores beside the chains | `benchmarks/trust/tamper_stores.py` applies 13 mutations to metrics, the artifact log, the tool-result journal and the model turns: the evidence profile finds all 13 and nothing on an untouched run; the stores' own checks alone find 6 (metric tail and whole-table deletion, a resealed metric chain, artifact-log truncation and store deletion, and journal edits and deletions go unseen without the ledger). A controlled run, not part of the locked benchmark |
| What the model reasoned each turn | implemented, **on by default** with `record_model_turns` (opt out with `record_model_turns=False`; `record_reasoning` is on by default within it): the reasoning the provider reports (a reasoning field, thinking blocks, tagged blocks) is stored by content after redaction, named in the chained envelope and checked by `verify_model_record`; a provider that counts reasoning tokens and returns no text is recorded as `opaque`. it is attached, as a bounded excerpt and a pointer, to the decisions in attribution and root-cause candidates and to the problems, atoms and decisions of the requirement and decision reports (never an input to a verdict or ranking); bodies of 1 KiB or more are stored deflated, and `prune-reasoning` can remove the bodies of clean turns of a clean finished run (failed runs, declarations, failed or approved calls and the first and last turns keep theirs), recording each removal in the ledger. The retention rule is untested against attribution quality: no measurement says how much a pruned turn would have helped. `show-reasoning` prints it and `locate-text` finds whether a value first appeared in what the model was shown or in its own reasoning or answer. It is the provider's report, not shown to be the computation behind the answer; no check reads it as a premise |
| What the model was shown each turn | implemented, **on by default** (`TaskRunOptions.record_model_turns`): the request body per turn, by content, chained, checked against the journal by `verify_model_record`. On by default since 2026-11-28, and `trace_artifact` does not use it yet, so the traced input relation is still "precedes", not "was shown" |
| Measured | locked: 6,860/6,860 model/tool calls captured, 700/700 artifact-to-decision-and-actor resolutions, 0 wrong unique answers in 4,200 intact and degraded resolver trials (harness path only) |

**Why: requirement traceability, CA2's $J(d)=(g_d,b_d,u_d,c_d)$.**

| Part of $J(d)$ | Where it is now |
|---|---|
| $c_d$ requirements | frozen `RequirementCatalog` (model proposals need a named approver); `declare_support` links each atom of an artifact to requirements or assumptions |
| $g_d$ goal | `declare_support(goal=)` per artifact write; `declare_decision(goal=)` per consequential call |
| $b_d$ observations | `declare_decision(basis=)` and atom `observations`: journal handles, checked to exist and to precede the decision |
| $u_d$ assumptions | `declare_support` assumptions, each resolving an open question; a must-ask one needs an approval bound to its text and to the atoms that depend on it |
| Checks | `verify_requirements` (no invention relative to the declarations, coverage, phantom assumptions, owner-scoped predicates since E7) and `verify_decisions` (basis exists and came first, the call that ran is the declared one on its bound arguments since E6, host support and effect checks, revision consistency) |
| Gate link | `Requirement.gate_id` names the output gate that discharges a requirement; `verify_requirements` reports `gate-not-run`, `gate-undecided` and `gate-failed` against the last verdict recorded under that gate |
| Measured | nothing: neither verifier has been benchmarked |

**State: implemented; execution traceability tested in controlled conditions, requirement traceability not.**

**Open:**
- **A declaration can wait for no one.** A must-ask assumption is checked after the fact (`unapproved-assumption`, `approval-stale`); nothing holds a call until it is approved.
- **Self-report is no longer the only account, and nothing says how good the second one is.** `audit-assumptions` compares the declarations with a panel of extractors: a deterministic one that reads typed values (an amount, date or address is the same however it is written, and with numbers on, one that follows from the given numbers by a sum, ratio, percentage or mean is not listed), one that lists fields and columns nothing the agent was given mentions, one over the agent's own recorded reasoning, and models the host supplies. Findings group as the connected sets of a similarity graph, so the groups do not depend on extractor order; a declaration covers a finding by its value, by naming its slot, or by shared words, and one that names the slot but states another value is reported as a conflict. A consensus counts independent families of extractor, and `calibrate-matcher` fits the four word-share bars to labelled pairs with the counts kept, sealed by a digest the audit reports. `sample-decision` finds arguments the context did not fix and `assumption_bench` builds tasks with a known left-out fact. **None has been run on a real agent or a real model, so the thresholds are still the hand-set defaults and no recall or false-alarm rate exists.** Fitted to a benchmark's markers they would be optimistic. Declared assumptions can name alternatives and a consequence, bound into the approval, and a check can require them.
- **$J(d)$ is split.** Assumptions live in support declarations and basis lives in decision declarations, so there is no single record per decision.
- **Recorded is not validated.** A justification is only validated when the host registers checks; without them the verdict is `unknown`.
- **The segmenter is text-only.** It cuts English sentences, JSON leaves and CSV cells; RTL, SDC and netlists are cut arbitrarily or not at all.
- **Reasoning is a report, not a proof.** A provider may return a summary, withhold the text or return none; a turn with none is reported as such. Whether a recorded step of reasoning is sound is for a person or a judge to read.
- **"Used" needs intervention.** Even with model turns recorded, knowing a model *used* an input needs an intervention (see RQ4).

---

## RQ2. Can independent checks catch wrong or misleading outcomes, and what makes their references reliable?

| Piece | State |
|---|---|
| Gate verdicts pass / fail / unknown; a gate that cannot decide is never accepted; combined gates fail on any failure | implemented |
| Reference identity (origin, version, digest) and `reference-drift` (one reference version checked against different bytes) | implemented |
| Inputs held to what a person approved (`ApprovedInputsGate`, `approved_inputs`, `approved_definition_sha256`), checked before the run and at acceptance | implemented. This is CA2's $S_t \ne S_0$ case: a relaxed clock constraint differs from the approved SDC digest and is rejected |
| Requirement checks whose scope the agent cannot choose | implemented (E7, `Requirement.applies_to`) |
| Measured | locked: the held-out gate accepted 0/1,000 quiet defects, rejected 0/300 correct deliverables, resisted 800/800 reference-compromise attempts; workspace-held references were defeated |

**State: tested in controlled conditions** for the gate and reference boundary, with a reference the
host supplies.

**Open:**
- **The SDK supplies no reference** and does not measure whether a reference covers its requirement. What it now measures is the verifier and the labelled reference together: a calibration record gives the raters' agreement (so whether the reference is usable), false accepts and rejects with intervals, test-retest agreement and a panel fit, and a calibrated gate answers `unknown` without one. It is untested on a real labelled set, and the standard is the host's.
- **The claim $c(a)$ is a link, not an object.** A requirement can name its gate (`gate_id`) and a gate that did not run or did not pass is reported, but nothing states what the gate covers of the requirement; `check_id` (a host predicate on atoms) and `gate_id` (an output gate) are separate namespaces.
- **A combined gate overstates its authority.** It records the strongest member's authority (E11).
- **No EDA acceptance checks** (simulation, equivalence, STA, DRC/LVS) exist.

---

## RQ3. How is authority over decisions and changes represented, enforced and delegated?

| Piece | State |
|---|---|
| Required decider class $\Pi(c)\in\{\mathsf D,\mathsf M,\mathsf H\}$ from a written policy; policies combine as a floor; model advice can only raise | implemented. Unknown features (derived, oversized arguments, undeclared paths, unknown side effect) make a rule possibly match, so an unknown never lowers the class (E4) |
| Enforcement | harness: at request and at use. Starter/CLI: now too (`Toolbox(authorization_policy=)`, the CLI `authorization_policy` setting). An unattributed yes satisfies nothing |
| Binding an approval to what it approved | by side-effect class: read → capability, mutating → declared target path, process/destructive → exact arguments; single use and max age. Target paths come from the tool's declaration, not its name (E2). The default configuration now closes CA2's benign-write-then-destructive-delete case |
| Record $A(q)=(p,z,\eta)$ | every approval on both paths is an event with decider, class, rule, required class and rule, bound to the call by digest. Signed with the run-head key when one is configured, verifiable by `verify_approval_signatures` and, offline, by `verify-run-evidence` (`approval-signatures`: an unsigned event among signed ones, a foreign key or an edit after signing fails; `require_signed_approvals` makes signatures mandatory) |
| The decider's own signature | a host that registers approver keys refuses a person's grant that lacks that person's signature over the request; `verify-run-evidence` rechecks each human grant against the keys in `approver_public_keys` (`approver-signatures`). Tests cover a resealed but unsigned ledger, a wrong key and an unregistered decider |
| Who may decide, and on what | a rule can name the `approvers` allowed, `checks` that must also pass and `bind_content` (tie the approval to the exact arguments); the `role` of the calling agent is a feature a rule can match |
| Fewer, better prompts | approval plans (a person approves a bounded list of steps once, signing the plan and the text shown; each covered call gets its own single-use approval, anything else is a recorded deviation), an escalation scorer that can only raise the required class and forces named conditions to a person, a prompt budget that separates now from batch, and seeded decoys with a per-approver catch rate by position. All offline-checkable (`approval-plans`). Not measured: no run shows how many prompts a plan saves or whether the catch rate falls in practice |
| Delegation across organisations | signed receipts (scope, floor, depth, window, parent digest) that can only narrow at each hop, verified offline against the keys of the organisations trusted (signatures, key windows and revocation, a revocation list, links, narrowing, time), a guard that holds every call to the last receipt and stops when one lapses, a floor that raises the class a call needs, and `delegation-chain` in `verify-run-evidence`. Not measured, and not interoperable with any wire format of the IETF drafts; a run under a chain has not been exercised against a real second organisation |
| Delegation | `delegator_grant`: a worker's grant must be a subset unless a named `GrantExpansion` authorizes the difference; each delegation recorded. Plan digest approved and checked before running |
| Measured | locked: 0 insufficiently authorized executions in 655, 55/800 unnecessary escalations, 270/300 matched pairs, 800/800 attributable and recomputable decisions. The approval-scope probe (150/150, 100/100 unsafe) measured the old default and has not been re-run |

**State: implemented; allocation tested in controlled conditions. Enforcement on the starter/CLI path and the new binding are not measured.**

**Open:**
- **The class is the host's claim unless the person's key is registered.** The host's signature proves the host recorded the decision; the person's own signature, checked offline, proves that person made it, but only for approvers whose keys the host registered and only for grants, not for deterministic or model deciders.
- **The order $\mathsf D<\mathsf M<\mathsf H$ is total**, so a person can stand in for a missing deterministic check.
- **A mutating approval covers any content written to its path** unless a rule sets `bind_content`, which the host must choose per rule (E13).
- **Delegation is checked one level deep and is optional.** Elastic children run with the root's profile, outside the approved plan (E14).
- **Who may approve a worker's calls is per rule.** `approvers` limits it by identity and `role` lets a rule differ by worker, but there is no default and no check that the person is not the worker's own delegator.

---

## RQ4. How reliably can a downstream failure be attributed to an earlier step, and when should diagnosis abstain?

| Piece | State |
|---|---|
| Localization | `attribute_root_cause`: record inconsistencies, upstream origins, defective writes, results, requirement violations, reference deviations and drift, refused actions, node failures; each with fault class, governing approval and delegation |
| Abstention | no origin named when the best basis is weak (unchecked, assumed, ambiguous) **or when different origins tie** on basis, depth and responsibility (E5) |
| Responsibility | Shapley value of the graph's repair game |
| Causal confirmation | `assess_state_repairs`: exact when the journaled later writes replay exactly. `causal_confirmed` is now true only for a primary candidate whose restoration was shown sufficient. `assess_replay_repair` (new): replays a run from recorded model turns to a cut, applies a change, continues with a live model, and calls a repair sufficient only when the changed arm passes clearly more often than the unchanged arm (Wilson/Newcombe intervals) and the unchanged arm reproduces the failure. `measure_fidelity` reports how faithfully a model reproduces recorded turns |
| Measured | locked: 1,600/1,600 located with result and artifact checks, 900/1,600 with artifact checks only, 500/1,600 with the deliverable only, 0 unsupported unique answers in 1,400 ambiguous cases. Three-worker held-out corpus: correct agent 68/68, exact call 56/68 with model checks, 68/68 with record consistency (a fault class built for that check). FALAT has no held-out result |

**State: localization tested in controlled conditions; causal confirmation implemented, not measured.**

**Open:**
- **The ranking is a hand-set table by kind**, not by execution order (E5b).
- **Diagnosis assumes a single fault.** Faults that start as natural model reasoning errors are untested on a held-out split.
- **Replay repair is unmeasured and depends on recording.** It needs model turns recorded, which is now the default but can be turned off, and its result is as good as the measured replay fidelity.
- **Attribution needs checks.** Without result or artifact checks it falls back to the last writer.

---

## RQ5. What do these safeguards cost, and where do they stop paying?

| Piece | State |
|---|---|
| Measured components | Merkle append median 2.7 µs against about 2.29 ms per SQLite telemetry emission; the artifact write log adds about 0.6–0.8 ms to a 3 ms write on a quiet Windows machine |
| New, unmeasured costs | `EffectRecorder` stats every watched file twice per writing call; model-turn bodies stored per turn; an HMAC per approval event; policy evaluation per call; requirement and decision declarations cost model tokens and turns |
| Verification cost, measured 2026-11-27 | one machine, two ledgers, synthetic 200-byte payloads: appending one event is 1.8-3.2 ms (about 300-550 a second) and a batch (`append_many`) about 10,600 a second; verifying a run went from 1.85 ms an event to 0.062 (a full pass) and 0.031 (resumed from a signed checkpoint) at 4,000 events, by reading each ledger once instead of six to eight times, a faster canonicalisation, a typed-event index (55-70 ms down to 3 ms a query at 20,000 events) and one read of the journal. Running the independent checks on threads gained nothing (19 ms against 20-21 ms). Recording a LangChain tool call costs the caller 4.5-6.5 ms synchronously and 0.07 ms with the background writer. Runs up to 4,000 events were measured; larger sizes are extrapolated, not run |
| Incremental verification | a periodic checkpoint hashes only the entries added since the last verified position: a test counts 3 of 43 entries hashed on the second check, against 43 on a full one. A final checkpoint now also signs digests of the stored text it verified, so a later verification reads the prefix off the text without parsing or hashing it and verifies only what was added; any changed byte sends it back to a full pass |
| Ablation | none: no factorial run over the four properties, no token, latency, storage or human-review measurement per configuration |

**State: largely open.**

**Open:**
- **No overhead-against-baseline measurement exists** for a whole run: the costs above are those of the ledgers and their verification, not of a task with and without the safeguards, and the write-ahead, heartbeat and sandbox-profile records have no measured cost at all. The numbers are from one Windows machine.
- **(unchanged)** none of the end-to-end measures in CA2 eq. (4) has been taken, and none of the end-to-end measures in CA2 eq. (4) has been taken.
- **The cost of declarations is unknown.** Whether `declare_support` and `declare_decision` change task success or token use is unmeasured.

---

## The CA1 questions (CA2 appendix)

| CA1 question | Now answered by | State |
|---|---|---|
| Q1 Can every artifact be traced? | RQ1 (writer, path, decision) and RQ3 (who authorized) | traced for every recorded write and observed effect; "why" declared, validated only with host checks |
| Q2 Can quiet failures be detected? | RQ2 | yes when a protected reference exists (0/1,000 escaped in the locked split); no reference is generated |
| Q3 Who approves what? | RQ3 | explicit, enforced and recorded on both paths; class authenticity open |
| Q4 Can the cause be identified? | RQ4 | localized with checks; abstains on weak or tied evidence; causal confirmation available but unmeasured |
| Q5 What does trust cost? | RQ5 | component numbers only |

## Across all five

- **A report can be read as incidents.** `verify-run-evidence --triage` groups findings that report one fault, gives every pass a standing (verified, not applicable, unconfigured, tolerated, unsupported) and orders what to act on. It is rules over the report, tested on five tamper scenarios and a table of which checks read which ledger; it has not been used on a real incident.
- **The evidence layer is on by default, and what that does and does not mean.** A run records its calls ahead, beats a heartbeat every 30 s, records its model turns, and its default local anchor publishes Merkle tree heads (each with a proof that it extends the last) and signs tombstones. `sandbox_profile` and witness cosigning are still opt-in because they need an operator's choice, and verification (`verify-run-evidence`) is still a command you run. The default anchor's key is still a file in the run's own account. All of it is unit-tested; none of it has been run against a live model or measured as overhead on a whole task. Model-turn recording writes prompts and reasoning to the run root, as the journal already does for tool output.
- **No EDA flow exists.** No RTL-to-GDSII step is wired, so nothing above is validated in EDA (CA2 Table 2's last row is unchanged).
- **Nothing is committed.** The work is on the working tree. The reference docs cover every definition, and `tests/test_reference_docs.py` passes.
- **The paper should report two configurations.** The locked numbers describe the configuration at `2ce3ab6`. The mechanisms added since (E1–E7, the starter/CLI path, effects, signing, replay) should be reported as implemented and tested by unit tests only, until a new benchmark run measures them.
