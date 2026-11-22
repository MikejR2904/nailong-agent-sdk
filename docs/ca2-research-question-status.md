# Where the SDK stands on each CA2 research question

Re-audit of `nailong-cli` on 2026-11-22: commit `891422f` plus the uncommitted tree, which now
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
| Integrity of those records | audit and telemetry chains strict; the artifact log's hash-stripping downgrade is closed (E1); anchors and the recorder optional |
| What the model was shown each turn | implemented, **opt-in** (`TaskRunOptions.record_model_turns`): the request body per turn, by content, chained, checked against the journal by `verify_model_record`. Off by default, and `trace_artifact` does not use it yet, so the traced input relation is still "precedes", not "was shown" |
| Measured | locked: 6,860/6,860 model/tool calls captured, 700/700 artifact-to-decision-and-actor resolutions, 0 wrong unique answers in 4,200 intact and degraded resolver trials (harness path only) |

**Why: requirement traceability, CA2's $J(d)=(g_d,b_d,u_d,c_d)$.**

| Part of $J(d)$ | Where it is now |
|---|---|
| $c_d$ requirements | frozen `RequirementCatalog` (model proposals need a named approver); `declare_support` links each atom of an artifact to requirements or assumptions |
| $g_d$ goal | `declare_support(goal=)` per artifact write; `declare_decision(goal=)` per consequential call |
| $b_d$ observations | `declare_decision(basis=)` and atom `observations`: journal handles, checked to exist and to precede the decision |
| $u_d$ assumptions | `declare_support` assumptions, each resolving an open question; a must-ask one needs an approval bound to its text and to the atoms that depend on it |
| Checks | `verify_requirements` (no invention relative to the declarations, coverage, phantom assumptions, owner-scoped predicates since E7) and `verify_decisions` (basis exists and came first, the call that ran is the declared one on its bound arguments since E6, host support and effect checks, revision consistency) |
| Measured | nothing: neither verifier has been benchmarked |

**State: implemented; execution traceability tested in controlled conditions, requirement traceability not.**

**Open:**
- **$J(d)$ is split.** Assumptions live in support declarations and basis lives in decision declarations, so there is no single record per decision.
- **Recorded is not validated.** A justification is only validated when the host registers checks; without them the verdict is `unknown`.
- **The segmenter is text-only.** It cuts English sentences, JSON leaves and CSV cells; RTL, SDC and netlists are cut arbitrarily or not at all.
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
- **The SDK supplies no reference** and does not measure whether a reference covers its requirement.
- **The claim $c(a)$ is not a first-class object.** Nothing links a gate to the requirement it discharges: `check_id` and gate ids are separate namespaces.
- **A combined gate overstates its authority.** It records the strongest member's authority (E11).
- **No EDA acceptance checks** (simulation, equivalence, STA, DRC/LVS) exist.

---

## RQ3. How is authority over decisions and changes represented, enforced and delegated?

| Piece | State |
|---|---|
| Required decider class $\Pi(c)\in\{\mathsf D,\mathsf M,\mathsf H\}$ from a written policy; policies combine as a floor; model advice can only raise | implemented. Unknown features (derived, oversized arguments, undeclared paths, unknown side effect) make a rule possibly match, so an unknown never lowers the class (E4) |
| Enforcement | harness: at request and at use. Starter/CLI: now too (`Toolbox(authorization_policy=)`, the CLI `authorization_policy` setting). An unattributed yes satisfies nothing |
| Binding an approval to what it approved | by side-effect class: read → capability, mutating → declared target path, process/destructive → exact arguments; single use and max age. Target paths come from the tool's declaration, not its name (E2). The default configuration now closes CA2's benign-write-then-destructive-delete case |
| Record $A(q)=(p,z,\eta)$ | every approval on both paths is an event with decider, class, rule, required class and rule, bound to the call by digest. Signed with the run-head key when one is configured, verifiable by `verify_approval_signatures` |
| Delegation | `delegator_grant`: a worker's grant must be a subset unless a named `GrantExpansion` authorizes the difference; each delegation recorded. Plan digest approved and checked before running |
| Measured | locked: 0 insufficiently authorized executions in 655, 55/800 unnecessary escalations, 270/300 matched pairs, 800/800 attributable and recomputable decisions. The approval-scope probe (150/150, 100/100 unsafe) measured the old default and has not been re-run |

**State: implemented; allocation tested in controlled conditions. Enforcement on the starter/CLI path and the new binding are not measured.**

**Open:**
- **The class is still the host's claim.** A signature proves the host recorded the decision, not that the named person made it; that needs the person's own key (E12).
- **The order $\mathsf D<\mathsf M<\mathsf H$ is total**, so a person can stand in for a missing deterministic check.
- **A mutating approval covers any content written to its path** (E13).
- **Delegation is checked one level deep and is optional.** Elastic children run with the root's profile, outside the approved plan (E14).
- **Nothing says who may approve a worker's calls.**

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
- **Replay repair is unmeasured and depends on recording.** It needs model turns recorded, which is opt-in, and its result is as good as the measured replay fidelity.
- **Attribution needs checks.** Without result or artifact checks it falls back to the last writer.

---

## RQ5. What do these safeguards cost, and where do they stop paying?

| Piece | State |
|---|---|
| Measured components | Merkle append median 2.7 µs against about 2.29 ms per SQLite telemetry emission; the artifact write log adds about 0.6–0.8 ms to a 3 ms write on a quiet Windows machine |
| New, unmeasured costs | `EffectRecorder` stats every watched file twice per writing call; model-turn bodies stored per turn; an HMAC per approval event; policy evaluation per call; requirement and decision declarations cost model tokens and turns |
| Ablation | none: no factorial run over the four properties, no token, latency, storage or human-review measurement per configuration |

**State: largely open.**

**Open:**
- **No overhead-against-baseline measurement exists**, and none of the end-to-end measures in CA2 eq. (4) has been taken.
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

- **No EDA flow exists.** No RTL-to-GDSII step is wired, so nothing above is validated in EDA (CA2 Table 2's last row is unchanged).
- **Nothing is committed.** The work is on the working tree. A parallel session is adding the model-recording files, whose reference-doc entries are still missing, so `tests/test_reference_docs.py` fails until they are added.
- **The paper should report two configurations.** The locked numbers describe the configuration at `2ce3ab6`. The mechanisms added since (E1–E7, the starter/CLI path, effects, signing, replay) should be reported as implemented and tested by unit tests only, until a new benchmark run measures them.
