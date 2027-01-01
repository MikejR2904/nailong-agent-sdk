# Formalization audit of the SDK (nailong-cli, 2026-11-22)

What this is: a read of the code as it stands (branch `nailong-cli` at `891422f` **plus the
uncommitted tree**: `authorization_policy`, `requirement_support`/`requirement_trace`,
`decision_declaration`/`decision_trace`, `state_repair`, `trace_artifacts`, `references`), done to
prepare one mathematical formulation of the whole SDK for the paper. For each subsystem it gives
the algorithm as it actually runs, written as mathematics, then what is wrong, what is shallow, and
what the SDK does not answer.

Sources read: the CA2 report (EE4002R, 19 pages), `docs/research/observability-formal-model.md`, and the
modules cited below. Not read in depth: OTLP export, MCP client, profiler, the CLI's UI code,
semantic compaction internals, the optimization solvers beyond their contracts.

**Severity marks.** **E** an error: the code does not do what the report, the formal-model doc or
its own docstring says. **S** shallow: correct as code, too weak to carry the claim made on it.
**G** a gap: a question the SDK does not address. **✓** sound as is and worth stating as a result.

---

## 0. The headline problems

1. **The guarantees hold on one tool path only (E2, E3).** Artifact history, path-based policy and
   target binding key on a hard-coded set of three tool names (`write_draft`, `edit_draft`,
   `notebook_edit`). The CLI writes through `write_file`/`edit_file`/`apply_patch`, which write
   straight to disk with no version, digest or writer, and are approved through a separate boolean
   `approve=` callback with no decider class or rule. `verify_traceability` can then *pass* on a run
   with no provenance at all, because reads of unrecorded files are classed as sources.
2. **The artifact write log can be downgraded (E1).** A log with every `integrity_hash` stripped
   passes `verify_history`, and `verify_traceability` reports it as "each chained".
3. **The verified party chooses what is checked (E7).** A requirement's predicate runs only on the
   atoms the agent itself linked to that requirement.
4. **Abstention is not uniqueness (E5).** Root-cause analysis names the first item of a total
   lexicographic order whenever its basis is strong enough; ties are broken by responsibility,
   timestamp and the subject string, not reported as "can't tell".
5. **The policy's monotonicity claim is false (E4)** under first-match semantics.

Everything else is smaller or is a gap the paper should state as a limitation.

**Fixed after this audit (same day, uncommitted):**

| | Fix | Semantics now |
|---|---|---|
| E1 | `verify_history(accept_unchained_prefix=False)` | an unhashed record fails; legacy logs need the explicit flag |
| E4 | three-valued rule matching | $\Pi_P(c)=\max\big(\{\mathrm{first}_P(c)\}\cup\{\text{class}(r): r \text{ possibly matches before it}\}\big)$, so $\Pi_P(c)\ge \Pi_P(c[\text{unknown}:=x])$ for every completion $x$ |
| E5 | abstain on ties | named iff the top key (basis strength, depth, responsibility) is held by one origin (call, or subject when no call) |
| E6 | declarations name the bound arguments | $\mathrm{match}(d,c) \iff t_d=t_c \land d.\mathit{args}\subseteq c.\mathit{args} \land \mathrm{keys}(\beta(c))\subseteq \mathrm{dom}(d.\mathit{args})$ |
| E7 | `Requirement.applies_to` | $\mathrm{pred}_q$ runs on every atom of every artifact matching the owner's globs, independent of $\sigma$; without a scope the old $\sigma$-scoped behaviour remains |

| E2 | `RegisteredTool.target_arguments`; write records recognised by shape; `dev_tools(record_writes=)` | no tool name is special; a mutating tool without declared targets has an unknown `path`, so path rules possibly match it; CLI `write_file`, `edit_file`, `apply_patch` writes are versions with their writer, so I1 holds for them |
| E3 | `Decision` answers and an `approvals` sink on the starter `Toolbox`; the CLI approver names each source | every starter/CLI answer is an approval event $A(q)=(p,z,\eta)$ bound to the call by an argument digest; a bare `bool` is recorded as unattributed ($p=\bot$); a grant that cannot be recorded refuses the call |

| A1 | `EffectRecorder` around every call that may write | a file changed or removed by a command, a shell or an MCP tool becomes an `effect` or `deleted` version written by that call: $\forall p\in\delta(c)$ seen between the call's snapshots, $\exists v$ with writer $c$. This is an upper bound (a background process writing during another call is attributed to that call) and misses a change that keeps size and modification time; an incomplete scan records no deletions and says so |
| tombstones | `ArtifactStore.record_deletion` | a deletion is an empty version of kind `deleted`, so a path's history stays continuous |
| I3 on the starter path | `Toolbox(authorization_policy=)`, CLI `authorization_policy` setting | every call that may write needs $\mathrm{cls}(a)\ge\Pi(c)$; a call with $\Pi(c)=\mathsf D$ and no approval runs as registered and is recorded so; an unattributed answer satisfies nothing; unknown side effect or paths possibly match |
| E12, in part | signed approval events, `verify_approval_signatures` | each recorded decision carries an HMAC (or other `CheckpointSigner`) signature by the run-head key, so a decision added or edited afterwards by anyone without the key is detected |

What remains of E12: the signature proves the host's approver recorded the decision, not that the
person or rule it names made it. The class is still the host's claim; binding it to a person needs
the person's own key (the MCP approver credential path is the existing example). Effects of a
remote MCP server outside the watched roots are not seen. The rest below is unchanged.

---

## 1. A skeleton for the whole formulation

The existing formal-model doc describes the *record*. To cover the whole SDK the paper needs the
*system* that produces the record, so that each guarantee can be stated as an invariant of a
transition system and each limitation as a violated assumption. Proposed backbone:

**State.**
$$\sigma = (W,\ S,\ J,\ L_a,\ L_t,\ \mathit{Ap},\ K,\ \Pi,\ \Gamma,\ \Theta)$$

| Symbol | Component | Code |
|---|---|---|
| $W$ | workspace files (path $\to$ bytes) | the run root |
| $S$ | artifact versions $v=(\text{path}, \mathrm{sha}, \text{writer}=(\rho,c), \text{seq})$ | `tools/artifacts.py` |
| $J$ | tool-result journal (handles, full results) | `FileToolResultJournal` |
| $L_a, L_t$ | audit and telemetry ledgers (hash chains) | `audit_log.py`, `telemetry_store.py` |
| $\mathit{Ap}$ | approvals $a=(\rho,n,\kappa,\beta,\text{status},p,\text{id},\text{rule},t)$ | `tools/approvals.py` |
| $K$ | frozen requirement catalog $(Q, U, \text{policy}: U\to\{\textsf{assume},\textsf{ask}\})$ | `requirement_support.py` |
| $\Pi$ | effective authorization policy | `authorization_policy.py` |
| $\Gamma$ | task graph, plan digest, grants, elastic records | `orchestrator/`, `state/graph.py`, `state/elastic.py` |
| $\Theta$ | evidence settings, anchors, recorder | `run_checkpoints.py`, `recorder/` |

**A step.** A model turn $m$ sees a projection $\mathrm{Proj}_m \subseteq J$ and emits calls
$c = (\rho, n, t, \mathit{args})$. Each call goes through
$$\mathrm{Auth}(\sigma, c) \in \{\textsf{allow}(a), \textsf{block}(\text{request}), \textsf{deny}\}$$
and, if allowed, $\mathrm{Exec}(c)$ produces a result $r$ and effects $\delta(c)\subseteq \mathrm{dom}(W)$.
The recorder appends to $J, L_a, L_t$ and, for some tools, to $S$.

**The invariants the paper wants, and their status.**

| | Invariant | Holds? |
|---|---|---|
| I1 Capture | $\forall c,\ \forall p\in\delta(c):\ \exists v\in S,\ v.\text{path}=p \land v.\text{writer}=c \land v.\mathrm{sha}=H(W'(p))$ | **only** for the three harness write tools (E2) |
| I2 Integrity | $\mathrm{Intact}(L_a)\land\mathrm{Intact}(L_t)\land\mathrm{Intact}(S)$, and anchors/recorder agree | audit/telemetry ✓; $S$ ✗ without an anchor (E1) |
| I3 Authority | $\mathrm{Exec}(c)\land \mathrm{side}(c)\neq\textsf{ro} \Rightarrow \exists a\in\mathit{Ap}:\ \beta(a)=\beta(c)\land \mathrm{cls}(a)\ge \Pi(c)\land \mathrm{fresh}(a)\land(\mathrm{su}(a)\Rightarrow\neg\mathrm{used}(a))$ | harness ✓ (class self-declared, E12); starter/CLI ✗ (E3) |
| I4 Acceptance | $\mathrm{accept}(o)\Rightarrow \bigwedge_g V_g(o)=\textsf{pass}$ | ✓ |
| I5 Requirement | $\mathrm{ReqTrace}$ of the formal-model doc §3.2 | implemented, but scope chosen by the agent (E7) |
| I6 Delegation | $G(\text{child})\subseteq G(\text{parent})\cup \mathrm{Exp}$ | one level, optional (E14) |

Writing the paper as "I1–I6 hold under assumptions A1–A$k$; here is what breaks when each
assumption fails" makes every benchmark result an instance of a stated theorem, and every
limitation a named assumption. The rest of this document supplies the material for that.

**Assumptions the theorems will need** (currently implicit):

- **A1 Closed world.** Every effect goes through a recorded executor. Violated by any tool not in
  the store's write set, by shell/process tools, and by MCP tools.
- **A2 Content addressing.** Distinct contents get distinct ids (SHA-256 collision resistance) and
  the canonical encoding is injective. The second is false for `canonical_json` (E9).
- **A3 Honest recorder at emission time.** A host compromised before it reports can only be caught
  by silence.
- **A4 Authentic decider.** The class and identity on an approval are who actually decided. Not
  enforced (E12).
- **A5 Protected reference.** The gate's reference is outside the agent's write set. Host's job.
- **A6 Single fault.** Diagnosis and the benchmark assume one cause.

---

## 2. Integrity of the record

### As implemented

Audit and telemetry: $h_i = \mathrm{SHA256}(\mathrm{enc}_{v}(e_i[\text{integrity}:=\text{""}]))$
with $e_i.\text{prev}=h_{i-1}$, where $\mathrm{enc}_v$ is RFC 8785 JCS for `-v2` schemas and
Python `json.dumps(sort_keys, separators, default=str)` otherwise (`foundations/jcs.py:39`).
`first_chain_break` (`observability/telemetry_helpers.py:18`) is strict: every record must carry
a matching hash and link. ✓

Artifact write log: one global chain over write records, hashed with `canonical_hash`
(`tools/artifacts.py:483`), anchored optionally by a signed (length, head) note
(`tools/artifact_anchor.py`).

### Findings

- **E1 Downgrade of the artifact log.** `_record_problem` (`tools/artifacts.py:572`) accepts a
  record without `integrity_hash` as long as no earlier record was chained. A log in which every
  hash is removed is therefore "intact" with `chained = 0`, and its manifests (the writer of each
  version) can be rewritten freely. `verify_traceability` reports
  "N record(s), each chained to the one before it" (`developer_tools/trace_artifacts.py:457`)
  without looking at `chained`. Only a prior anchor catches it. Fix: once the schema that
  introduced chaining is in force, require `chained == records`, or record a "chained from
  record $k$" marker in the first chained record and in the ledger.
- **E9 Two canonical encodings.** The CA2 report (Alg. 1) says ledger hashes use JCS. True only for
  v2 audit/telemetry entries. The artifact log, catalog digest, policy digest, approval binding
  digests and plan digests use `canonical_json` with `default=str` and `ensure_ascii`
  (`foundations/hashing.py:23`): `Path("x")` and `"x"` hash the same, a `datetime` and its string
  hash the same, `NaN` is accepted. `digest_of_value` silently falls back to a `legacy:` digest.
  For the paper: define $\mathrm{enc}$ once and say which stores use it, or move every digest to JCS.
- **S** Timestamps are caller wall-clock; ordering claims across stores rest on them (see G5).

### Worth stating as results ✓

- The recorder's append rule (CA2 Alg. 2) is a prefix-consistency protocol: the recorder accepts
  $e_i$ iff $i=n+1 \land e_i.\text{prev}=h_n$, or $i\le n \land h_i=\text{stored}_i$ (idempotent
  duplicate). Invariant: the recorder's copy is always a prefix of every honest local ledger. This
  is a clean lemma.

---

## 3. Execution traceability

### As implemented

$\mathrm{Trace}(a)$ walks backwards: the writer $w$ of version $v$; every journal entry $e$ of the
same run with $\mathrm{pos}(e) < \mathrm{pos}(w)$ that reads an artifact is an input; each read is
resolved to candidate versions $V'$; $|V'|$ from $\ge 2$ runs is "ambiguous", empty is "dangling"
or an "unregistered-file" source. `verify_traceability` computes
$\mathrm{Closed}(L) \equiv \mathrm{Dang}=\mathrm{Amb}=\mathrm{Orph}=\varnothing$.

### Findings

- **E2 Closed(L) is vacuous outside the harness write tools.** `_serve`
  (`trace_artifacts.py:396`) classes a read of a file with no recorded version as an
  `unregistered-file` **source**, not a problem, unless the tool reads by id. With the CLI's
  `write_file`/`edit_file` (`starter/dev_tools.py:107`), no write is recorded, so every read of
  a CLI-written file becomes a source and $\mathrm{Closed}(L)$ holds. The theorem in the formal doc
  ("a missing ancestor is always detectable") depends on A1, which the CLI path violates. Either
  make every write tool go through the store (the CLI already has git checkpoints per edit tool,
  `apps/nailong_cli/nailong_cli/checkpoints.py:16`, which could supply versions), or count
  unregistered reads as $\mathrm{Dang}$ when the file was modified during the run.
- **E10a Availability is over-approximated.** "Every earlier entry is available to $w$." The model
  saw only $\mathrm{Proj}_m$, and `ContextProjectionMetadata` (`foundations/contracts.py:383`)
  records how many observations were omitted, not which were included. So the relation cannot be
  tightened from "precedes" to "was shown". Recording the included handle set (or its digest) per
  turn would give $\mathrm{Avail}(w) = \mathrm{Proj}_{\mathrm{turn}(w)}$, a strictly better
  upper bound on influence and the natural input for any causal method.
- **E10b Within-run ambiguity picks the last version.** For reads matching several versions of the
  same run, `_read_input` takes `versions[-1]` (`trace_artifacts.py:319`) with no requirement
  that it was written before the read. Identical content rewritten later makes the arrow point
  to a write after the read, which breaks the acyclicity argument ("a write always comes before
  the read") the formal doc relies on. Restrict candidates to $\mathrm{seq}(v) <
  \mathrm{seq}(\text{read})$ and take the last of those.
- **S** Matching "by same lines" (fuzzy matching of read content to versions) needs a stated
  definition and a collision analysis if it is in the paper.

### Gap

- **G1 Influence.** The SDK has no notion stronger than "available". `depends_on_call_ids` is
  always empty and `causal_confirmed` is always false. The paper should define three relations and
  say which the SDK computes: $\textit{precedes}\supseteq\textit{shown}\supseteq\textit{used}$. The
  SDK computes the first; with E10a fixed it would compute the second; the third needs
  intervention (G6).

---

## 4. Requirement traceability (new, uncommitted)

### As implemented

Catalog $K=(Q,U,\pi_U)$ frozen with a digest and a `requirements.frozen` ledger event. Each
artifact version is cut into atoms by $\mathrm{seg}(\text{path},\text{bytes})$. The agent declares
$\sigma(\alpha)\subseteq Q\cup \mathit{Asm}$ (or none), a goal, and observation handles.
`verify_requirements` evaluates per atom:
$$\mathrm{st}(\alpha) = \bigsqcap \big(\{\,\mathrm{pred}_q(\alpha,\text{text}) : q\in\sigma(\alpha)\cap Q\} \cup \{\mathrm{ground}(\alpha,h) : h\in\mathrm{obs}(\alpha)\}\big)$$
over the lattice $\textsf{pass}<\textsf{unknown}<\textsf{fail}$ with meet = worst
(`requirement_trace.py:707`), plus coverage, phantom-assumption, must-ask approval bound to
$(\text{text}, \mathrm{scope})$ digests, unapproved model-proposed items, catalog drift, and
"frozen late".

### Findings

- **E7 The agent chooses which atoms each requirement is checked on.** `_target`
  (`requirement_trace.py:504`) runs $\mathrm{pred}_q$ only for atoms with $q\in\sigma(\alpha)$, and
  $\sigma$ is the agent's declaration. An atom that violates $q_1$ but is declared as serving $q_2$
  or an assumption is never checked against $q_1$. In the CA2 terms, the check's scope is under
  the control of the party being checked, which contradicts §3.2's own principle. Formally,
  requirement satisfaction should be a property of the artifact,
  $\mathrm{Sat}(q, a) = \mathrm{pred}_q(a)$, evaluated for every $q$ regardless of $\sigma$;
  $\sigma$-scoped checks are a second, weaker layer ("the declared link holds").
- **E8 Grounding is substring containment** (`requirement_trace.py:579`): `"1943"` is grounded in
  a record holding `19430`. Any number in a large tool result grounds almost anything short.
  Needs at least token boundaries and, for JSON, a pointer into the cited result.
- **E15 "Frozen late" compares wall-clock ISO strings** (`requirement_trace.py:321`). Compare
  ledger sequence positions (the `requirements.frozen` event versus the first write's journal
  position) instead; the order is then a fact of the record, not of two clocks.
- **S1 Segmentation does not fit the target domain.** `seg` (`requirement_support.py:184`) is
  JSON leaves, CSV cells, and English sentences split on `[.!?]` followed by a capital, plus a
  line rule that treats `name = value` and `name: value` lines as units. For Verilog/SDC, `assign
  x = a;` is a unit by accident, an `always` block is one atom, and non-UTF-8 artifacts (netlists,
  GDS, DEF) are unsegmentable (`unknown`). JSON keys and structure are not atoms, so a missing
  field is visible only through coverage. Atom ids are positional, so support cannot carry across
  versions. For the paper: make $\mathrm{seg}$ a parameter $\mathrm{seg}_\tau$ per artifact type and
  state the properties a segmenter must have (deterministic, total on the type, stable ids under
  edits elsewhere).
- **✓** The verdict lattice and the must-ask rule (approval bound to the assumption text and to the
  exact set of dependent atoms) are clean and can be stated as defined.

### Gaps

- **G8a** "No invention" is only as strong as $\sigma$: an agent that labels every atom with some
  $q$ passes it. The SDK has no independent derivation of $\sigma$ (semantic, so a model judge, so
  a flag rather than a verdict). The paper should say "No invention is checked relative to the
  declared support".
- **G8b** Completeness of $U$ cannot be checked; `discover_open_questions` only finds questions
  from atoms already unaccounted for.

---

## 5. Decision declarations (new, uncommitted)

### As implemented

A declaration $d=(\text{goal}, B, (\text{subject},\text{value},\text{check}), \text{action}, \text{expect}, \text{revises})$
is paired with a later call by `DeclarationBook.pair`: the oldest unused $d$ with
$\mathrm{match}(d.\text{action}, c)$. `verify_decisions` checks that basis handles exist and precede
$d$, a host support check on $(B, \text{conclusion})$, the expected status and an optional effect
check, and revision consistency per subject.

### Findings

- **E6 Matching is a subset test, not equality.** `action_matches`
  (`tools/decision_declaration.py:129`) holds when every *declared* argument equals the actual
  one. A declaration with `arguments={}` matches any call to that tool. So "the call that ran is
  the declared one" (CHANGELOG, and the implied claim $J(d)\to$ change) is really "the call that
  ran agrees with the declaration on the arguments the agent chose to declare". Either require the
  arguments that the authorization binding covers (target path for mutating, all for destructive,
  i.e. reuse $\beta(c)$) or report the unbound arguments.
- **S** When nothing matches, `DIFFERS` names `unused[-1]` (the newest unused declaration) as the
  one the call differs from, which is arbitrary when several are open.
- **S** Without a host-registered support check every conclusion is `unknown`; the SDK supplies
  none. Fine as design, but the paper's claim is then "declared and consistent with the record",
  never "justified".

---

## 6. Authority

### As implemented (harness path)

Every non-read-only call needs an approval. The binding is
$$\beta(c)=\begin{cases}\bot & \text{read-only (capability)}\\ H(t,\ \mathrm{targets}(c)) & \text{mutating, if targets known}\\ H(t,\ \mathit{args}) & \text{process, destructive, single-use, or no known target}\end{cases}$$
(`tools/authorization.py:104`). The policy gives the required class
$$\Pi(c)=\max_{P\in\mathcal P}\ \mathrm{first}_P(c), \qquad \mathrm{first}_P(c)=\text{class of the first rule of }P\text{ whose conditions hold, else }P.\text{default}$$
with $\textsf D<\textsf M<\textsf H$ and model advice able only to raise it
(`tools/authorization_policy.py:187`). An approval is usable iff run and node match, binding
matches, status is approved, age $\le$ limit, and $\mathrm{cls}(a)\ge\Pi(c)$; single-use approvals
are consumed in the registry transaction and refused if the consumption cannot be recorded.

### Findings

- **E3 Two authorization regimes.** The starter `Toolbox` (`starter/toolbox.py:104-140`) approves
  a call through an `approve=` callback that returns a boolean: no decider identity, no class, no
  rule, no binding record, no `ApprovalEvent`. The CLI uses this path and none of
  `CapabilityToolAuthorizer`, `ApprovalRegistry` or `ArtifactStore`
  (`apps/nailong_cli/nailong_cli/factory.py:187`). Its approver
  (`apps/nailong_cli/nailong_cli/approvals.py:61`) is itself a policy with about eight decision
  sources (sandbox requirement, `--disallow`, settings deny/ask/allow rules, a hook's one-shot
  allowance, the permission mode, `--allow`, the saved store, a session-wide "always" for the tool,
  and finally the person) and returns `True` without saying which one decided. Two consequences:
  the CA2 record $A(q)=(p,z,\eta)$ and invariant I3 hold only on the harness path, and the
  session-wide tool approval and `accept-edits` mode are capability-scoped approvals, the exact
  pattern the CA2 approval-scope probe showed to be unsafe. The paper must say which regime each
  experiment used; the SDK should route both through `CapabilityToolAuthorizer`, or at least make
  the callback return a `DecisionSource` (class, identity, rule) that is recorded.
- **E2 (authority side) Path conditions see only three tools.** `requested_paths`
  (`tools/authorization.py:130`) returns paths only for `write_draft`, `edit_draft`,
  `notebook_edit`. For any other tool a rule `{"path": "*.sdc"}` cannot match, so the protected
  constraint file of the CA2 example is not protected when written through `write_file`,
  `apply_patch`, a shell or an MCP tool: the call falls through to later, possibly laxer, rules.
  It also contradicts the project rule that tools come from the caller and are never hard-coded
  in the SDK. Fix: the registered tool declares how to extract its target paths.
- **E4 "A missing feature never lowers the requirement" is false.** Docstring at
  `authorization_policy.py:8`. With first-match semantics, a derived feature that is `None` makes
  a strict earlier rule not match, and a laxer later rule can then match. Counterexample:
  rule 1 `{x:risk: high} → H`, rule 2 `{tool: write_draft} → D`; with the deriver returning
  `None` for `risk`, the call needs `D`. The claim holds only against the *default*. Two sound
  alternatives for the paper: (i) $\Pi_P(c)=\max\{\text{class}(r): r \text{ matches } c\}$ (order
  irrelevant, monotone in matching), or (ii) three-valued matching where an unknown feature makes
  a rule "possibly matching" and the class is the max over possibly-matching rules.
- **E12 The decider class is a claim.** `DecisionSource.authority`
  (`observability/telemetry_models.py:68`) is set by whoever submits the decision; `identifier`
  is a free string. Class enforcement compares one claim with a rule. Only the MCP approver
  credential path binds a decision to a key. For the paper: A4 is an assumption, and the
  authority result is "no execution below the *claimed* class".
- **E13 Target binding binds the path, not the content.** A non-single-use approval for a mutating
  call to `constraints.sdc` covers every later write of any content to that path by the same node
  until it expires. This is the benign→destructive scope problem one level down. Also,
  `approved_capabilities` pre-approvals stay capability-wide. Options: bind mutating calls to
  (path, digest of the diff or new content) when the policy marks the path protected; or make
  protected-path approvals single-use.
- **S4 Features are shallow.** Equality on strings, `fnmatch` on paths, scalar arguments of at
  most 200 characters. Nothing about consequence: which requirement or reference the target
  backs, the size of the change, whether it changes a gate's input. For EDA, "this write changes
  the clock period" is the feature that matters and it is not expressible without a host deriver.

### Gaps

- **G3a The order $\textsf D<\textsf M<\textsf H$ conflates accountability with reliability.** It
  says an `H` decision suffices wherever a `D` check is required. For a checkable property a
  deterministic check is *more* reliable than a person; treating `D` as the weakest class means a
  person's click can stand in for a missing check. The paper should either justify the total
  order as an accountability order only, or model requirements as sets ("needs a `D` check *and*
  an `H` sign-off").
- **G3b Who may approve a worker's call** is not modelled: approvals are bound to (run, node), but
  nothing says a delegating agent may or may not decide as `M` for its workers.

---

## 7. Verification gates

### As implemented

$V_g(o)\in\{\textsf{pass},\textsf{unknown},\textsf{fail}\}$; `AllOf` returns fail if any member
failed, else unknown if any could not decide, else pass; an exception or timeout rejects; the
verdict is recorded with verifier id, authority and a digest of the checked output.
`ApprovedInputsGate` and `ReferenceIdentity` record which reference version was used. ✓

### Findings

- **E11 A conjunction's authority is recorded as the strongest member's**
  (`agent/verification.py:257`). A gate made of a deterministic check and a human sign-off is
  recorded as `H`, which overstates what the deterministic part established and hides which part
  decided what. The authority of a conjunction is the multiset of member authorities; the record
  already holds the members in `evidence`, so the top-level field should be dropped or made a list.
- **G4 The claim is not a first-class object.** CA2 writes $V(c(a), g; v)$. The code has the
  output, the gate and (optionally) the reference, but not the claim $c$ or a link from a gate to
  the requirement it discharges: `Requirement.check_id` (requirement predicates) and gate ids are
  separate namespaces. Linking them would let the paper state "every requirement in $Q$ is
  discharged by some gate with a protected reference", which is the verifiability theorem the
  report is reaching for.
- **G4b Reference adequacy** (does the reference cover the requirement) is outside the SDK, which
  is right, but the paper should say so in the definition, not only in the limitations.

---

## 8. Debuggability

### As implemented

`attribute_root_cause` collects candidates of kinds $k$ with a basis $b$ and orders them by
$$\big(\ [b\notin\{\textsf{recorded},\textsf{checked-exact},\textsf{traced}\}],\ \ \mathrm{depth}(k),\ \ -\mathrm{resp},\ \ t_{\text{write}},\ \ \text{subject}\ \big)$$
lexicographically (`attribute_root_cause.py:945`), where $\mathrm{depth}$ is a fixed table from
$-1$ (record inconsistency) to $5$ (run terminal) with $0.5$ steps (`:79`). The first item is named
if its basis is primary (`:959`); otherwise no origin is named.

### Findings

- **E5 Abstention is on basis, not on uniqueness.** The formal doc defines the answer as unique
  iff $|S|=1$. The code names `ordered[0]` even when other primary-basis candidates share its
  depth; the tie is broken by responsibility, write time and finally the subject string. Two
  independent faults of the same kind give an arbitrary "origin". The benchmark's 0 unsupported
  unique answers comes from the ambiguous cases producing an `ambiguous` basis, not from a tie
  test. Fix: abstain (or return a set) when the top key ties.
- **E5b The ranking is by kind, not by execution order.** The formal doc defines
  $x^*=\min\{i:\neg\mathrm{cons}_i\lor\neg\mathrm{ok}_i\}$, an earliest-position rule. The code
  ranks a record inconsistency (depth $-1$) anywhere in the run above an upstream origin (depth 0)
  at an earlier step. Either change the doc to the lexicographic rule and justify the table, or
  rank primarily by position in the happens-before order and use kind only to break ties.
- **S2 The depth table is hand-set.** $-1, 0, 0.5, 1, 2, 3, 4, 5$ with an adjustment of $-0.5$
  for results before a defective write. For the paper it needs either a derivation (each kind's
  position in the causal chain read → result → write → node → run) or to be presented as a
  heuristic.
- **✓ Responsibility is a Shapley value.** `_tally` (`attribute_failure.py:176`) gives each failed
  root $r$ the weight $w(r)=1+\sum_{b}\frac{[r\in C(b)]}{|C(b)|}$, where $C(b)$ is the set of failed
  roots blocking node $b$. That is exactly the Shapley value of the game
  $v=u_{\{r\}}+\sum_b u_{C(b)}$, a sum of unanimity games ("node $b$ is released iff every root in
  $C(b)$ is repaired"). State it that way: it inherits efficiency, symmetry and additivity.
- **✓ `assess_state_repairs`** has an explicit exactness condition (the replay reproduces every
  later recorded version and no model write followed a read of the replaced version). That is a
  correct, narrow counterfactual and can be stated as a proposition.

### Gaps

- **G6 Causal confirmation for model steps** is undefined: model turns are not replayable, so
  intervention on a decision has no semantics in the SDK. The paper can define it (rerun with
  fixed seeds and a recorded $\mathrm{Proj}_m$ under a model with temperature 0, accepting
  nondeterminism as noise) or leave it out explicitly.
- **G7 Multiple faults.** Both the ranking and the benchmark assume one cause. The natural
  formulation is set-valued: a minimal set of steps whose repair makes the final state pass, which
  `state_repair` already approximates for one and two paths.

---

## 9. Control layer

### As implemented

Plan $\to$ validated DAG $\to$ plan digest recorded at presentation and approval; refuse to run a
plan that changed. Workers get a profile (tools, capabilities, paths, model). Optional
`delegator_grant` with the check $G(\text{profile})\subseteq G(\text{delegator})\cup\mathrm{Exp}$
(`orchestrator/models.py:237`). Elastic nodes: agent-requested children and joins under caps
(depth, node count, ceilings, reservations).

### Findings

- **E14a Elastic children run outside the approved plan.** A child's task (scope, instructions) is
  written by the parent agent at run time and is not part of the plan digest the person approved;
  it inherits the root worker's whole profile (`orchestrator.py:808-850`). Plan approval therefore
  approves the root graph plus "up to $N$ nodes of depth $\le D$ of anything with the root's
  tools". The paper should say this, and the plan approval record could state the elastic caps it
  authorized.
- **E14b Delegation is checked one level deep and only when configured.** No `delegator_grant`
  means no subset check. There is no transitive check across elastic depth (trivially satisfied
  today because children copy the root profile, but it stops holding if children ever narrow or
  widen).
- **S** The DAG is a declared dependency graph; the actual data dependencies come from the
  artifact records. A worker that reads an artifact not produced by a declared predecessor is not
  flagged. Comparing declared edges with traced edges (§3) would be an easy, useful check.

---

## 10. Memory

### As implemented

Context projection under a token budget; three-tier retention (full, summary, drop) chosen by an
exact precedence-constrained knapsack: per episode a base item (summary, cost $s$, utility $fu$)
and an upgrade (cost $c-s$, utility $(1-f)u$) that requires the base
(`memory/tiered_retention.py:1-12`, `foundations/optimization/solvers.py:42`).

### Findings (all S)

- **Exact optimization of a heuristic objective.** The solver is exact; the objective is not
  measured. Relevance is query-term coverage $|T_q\cap T_e|/|T_q|$
  (`memory/episode_scoring.py:23`), provenance weights are constants $1.0/0.65/0.40$ (`:64`),
  tokens are $\lfloor|\mathrm{json}|/4\rfloor$ (`foundations/hashing.py`), and summary fidelity $f$
  is "information-weighted share of salient terms preserved". Utility is additive across
  episodes, which ignores redundancy (two near-identical episodes count twice); retention value is
  naturally submodular. The memory record notes that the learned variant has synthetic-only
  evidence and no measured downstream result.
- For the paper, either keep memory out of the formal core (it does not bear on the four
  properties except through E10a), or present it as "PCKP over a stated proxy utility" with the
  proxy's limitations listed.

---

## 11. Cross-cutting gaps

- **G2 Capture completeness is assumed, not enforced** (A1). It is the single assumption most of
  the traceability and debuggability results rest on, and the CLI violates it. Either enforce it
  (all writes through the store; process tools run in a sandbox whose file effects are diffed and
  versioned per call) or make it a measured quantity: $C_{\text{effect}} = |\{p\in\delta(c)\text{
  recorded}\}| / |\delta(c)|$ next to the existing $C_{\text{event}}$.
- **G5 There is no common order across stores.** Audit, telemetry, journal, artifact log and
  approvals each have their own sequence; cross-store comparisons use wall-clock strings. Formally
  the record is a set of total orders joined at known points (a call id appears in the journal, the
  audit ledger and an artifact manifest). The paper should define happens-before as the transitive
  closure of the per-store orders plus those join edges, and state every "before" in the
  algorithms in terms of it.
- **G9 The EDA domain is not yet representable.** Netlists, DEF and GDS are binary or huge;
  `segment` returns `None`, grounding is textual, tool effects are directories of reports. The
  formulation should treat an artifact as a typed object with a type-specific segmenter, digest
  and check, rather than as UTF-8 text.

---

## 12. Corrections the paper and the docs need

| Where | Says | Should say |
|---|---|---|
| CA2 §5.3.1, Alg. 1 | ledger hashes are $\mathrm{SHA256}(\mathrm{JCS}(\cdot))$ | JCS for v2 audit/telemetry entries; artifact log and every other digest use sorted-key `json.dumps` with `default=str` (E9) |
| CA2 §3.3, §5.6 | approval record $A(q)=(p,z,\eta)$ | on the harness path; the starter/CLI path records a boolean only (E3); $p$ is claimed, not authenticated (E12) |
| CA2 Table 2 | requirement traceability: Proposed | implemented on the uncommitted tree (catalog, `declare_support`, `verify_requirements`, `declare_decision`), with E6–E8 |
| CA2 Table 2, §5.6 | capability-scoped approval authorizes a later destructive call | default binding is now by side effect, so the probe case is closed; a path-bound approval still covers any later content at that path (E13) |
| formal-model doc §5 | "$P$ is not in the SDK" | `AuthorizationPolicy` exists and is enforced at request and use; monotonicity caveat (E4) |
| formal-model doc §3.1 | "a missing ancestor is always detectable" | under A1, which holds only for the harness write tools (E2) |
| formal-model doc §6 | $x^*=\min\{i:\dots\}$; unique iff $\lvert S\rvert=1$ | the implemented rule is lexicographic by kind; ties are not abstained on (E5) |
| `authorization_policy.py:8` | a missing feature never lowers the requirement | only relative to the default (E4) |
| `trace_artifacts.py:457` | "each chained to the one before it" | report `chained` of `records` (E1) |

---

## 13. Suggested order for the formulation

1. **Fix the definitions that the code contradicts** before writing theorems on them: E1, E5, E7,
   E4, E6 (each is small).
2. **State the system model and A1–A6** (§1). Decide whether A1 is enforced or measured; that
   decides whether traceability is a theorem or a metric.
3. **Write I2 (integrity) and the recorder lemma** first: they are closest to provable as is.
4. **I3 (authority)** with the policy semantics chosen in E4 and the binding function $\beta$.
5. **Traceability** with happens-before (G5) and the three influence relations (G1).
6. **Verifiability** with the claim–gate–requirement link (G4).
7. **Debuggability** as a set-valued diagnosis with abstention on ties, the responsibility Shapley
   result, and the state-repair proposition.

Memory and the CLI's interactive features can stay outside the formal core.
