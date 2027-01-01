# A formal model of the observability layer

Four properties (traceability, verifiability, authority, debuggability) stated as conditions on
the **record** of a run, so each can be checked from the record alone. Each part says whether the
code implements it.

**Marks.** ✓ implemented and tested. ~ implemented in part. ✗ not implemented.

---

## 1. Objects

A **run** is an ordered list of steps $R = (x_1, \dots, x_n)$. A step $x_i$ is one action by one
actor (agent, tool, human or rule). For each step the record keeps:

| Symbol | Meaning | Example (saving a file) |
|---|---|---|
| $\mathrm{req}(x_i)$ | what the step was asked to do | save East = 2043 |
| $\mathrm{rep}(x_i)$ | what it reported back | "succeeded, id 62a8…" |
| $I(x_i)$, $O(x_i)$ | artifacts it read, artifacts it wrote (possibly none) | reads the sales table, writes `facts.json` |

Let $\mathcal{A}$ be all artifacts, and $Q$ the requirements in the user's request.

The **record** is a sequence of entries:

$$L = (l_1, \dots, l_m), \qquad l_j = (j,\ \tau_j,\ \rho_j,\ \kappa_j,\ \pi_j,\ h_{j-1},\ h_j)$$

| Symbol | Meaning |
|---|---|
| $j$ | position |
| $\tau_j$ | timestamp |
| $\rho_j$ | which agent run wrote it |
| $\kappa_j$ | kind (model turn, tool result, …) |
| $\pi_j$ | payload: what was asked and returned |
| $h_{j-1}, h_j$ | fingerprint of the previous entry and of this one |

$$h_j = H(j,\ \tau_j,\ \rho_j,\ \kappa_j,\ \pi_j,\ h_{j-1}), \qquad h_0 = \text{none}$$

$H$ is SHA-256 over the entry in RFC 8785 (JCS) canonical form, so the same entry gives the same
hash on any platform. The record is kept in two chains, the telemetry ledger and the audit
transcript, and a third chain covers the metric observations (section 2).

The **artifact store** keeps every saved file as a version

$$v = (\text{path},\ \mathrm{id}(v) = \mathrm{sha256}(\text{content}),\ \text{manifest} = (\text{call},\ \text{agent run}),\ \text{write order})$$

so it holds, for each file save, what was **stored** as well as what was reported.

**Answerable.** A question about the run is *answerable* when the record determines a single
answer. When it determines none, or several, the correct output is **"can't tell"**.

---

## 2. Integrity of the record

$$\mathrm{Intact}(L) \equiv
\underbrace{h_j = H(\dots, h_{j-1})\ \forall j}_{\text{chain}} \;\land\;
\underbrace{\text{sequence numbers consecutive}}_{\text{no gaps}} \;\land\;
\underbrace{\text{terminal link matches}}_{\text{both ledgers end together}} \;\land\;
\underbrace{\text{checkpoints and recorder agree (when present)}}_{\text{end not cut off}}$$

**Run-head checkpoints.** A checkpoint is a signed note
$\mathrm{Sign}_k(\text{run},\ n_T,\ h_T,\ n_A,\ h_A)$ over the length and head of both chains, kept
by a sink outside the run root. A later check classifies the run against the checkpoints held for
it: `matches`, `advanced` (the run grew since), `truncated` (shorter than a checkpoint), `rewritten`
(same length, different head) or `pruned` (retention removed it and left a signed tombstone). The
runtime writes one periodically and one when the run ends.

**The other stores.** Four records live beside the chains, and each is tied back to a chain:

| Store | What ties it |
|---|---|
| Metric observations | their own chain $(\text{run},\ \text{sequence},\ \text{previous},\ \text{definition digest})$ whose head is committed to the ledger as a `metrics.committed` event |
| Artifact write history | a hash chain per workspace, with a signed head anchor outside the run (`artifact-anchor`) |
| Tool-result journal | each result a recorded model request showed must be in the journal with the hash, size, call id and tool name the request carried; deleting a result is found when a request showed it |
| Model turns | an envelope per turn in the ledger, chained to the one before and naming the digests of the request, the response and the reasoning the provider reported, held in a content-addressed store |

A store's own check finds an edit inside it. What it cannot find is the removal of its tail or of
everything: only the commitment held elsewhere does. `benchmarks/trust/tamper_stores.py` applies 13
mutations to these stores (value edits, row, tail and whole-store deletion, a resealed chain,
envelope and body edits) and asks both detectors. The evidence profile, which compares each store
with what the signed ledger and the anchors committed, finds all 13 and raises nothing on an
untouched run; the stores' own checks alone find 6.

**Incremental verification.** A host that checkpoints during a run does not need to hash the whole
chain each time. A ledger remembers the last position it verified, $(n_v, h_v)$ (for the audit file
also its byte offset). A later check resumes there: it requires the record at $n_v$ to still carry
$h_v$ and the chain to still reach at least $n_v$, then hashes only the entries after it. Removal
or replacement below $n_v$ is found by those two conditions. What it cannot find is an edit of an
entry below $n_v$ that leaves its stored hash alone; only a full walk does. So the periodic
checkpoints are incremental, the one at the end of a run and every offline verification are full,
and the memory of $(n_v, h_v)$ is per process and never trusted across runs. Publishing the tree
heads still scans the whole run.

**Approvals.** Each approval event is signed by the host (RFC 8785 form, signer id covered). When
the host registers its approvers' keys, a grant by a person must also carry that person's own
signature over the request it decided, so neither the host nor an editor of the record can produce
the decision. `verify-run-evidence` rechecks both from the record (`approval-signatures`,
`approver-signatures`): an event that is unsigned among signed ones, signed by another key or
changed after signing fails.

**Status: ✓** chains, sequence, terminal link, checkpoints, the metric chain, the other stores
and the approval signatures, each with tests and the tamper batteries. **~** the checkpoint sink,
the independent recorder and the approver keys are the host's to provide; with none, the run is
intact only as far as its own files go. Payloads over 8,192 characters are stored as a preview plus
a hash. Timestamps are supplied by the caller; `time-order` and `receipt-times` check them against
the order of the chain and against a trusted receipt when one is given, and neither makes the
caller's clock honest.

---

## 3. Property 1: Traceability

### 3.1 Execution traceability: which steps produced this output?

**The graph.** Build $G = (V, E)$ from the record. Nodes are steps and artifacts. Arrows:

- $x \to a$: an entry says step $x$ wrote a file with id $\mathrm{id}(a)$ (the version's manifest names $x$).
- $a \to x$: an entry says step $x$ read a file with id $\mathrm{id}(a)$.

The file id is a fingerprint of its contents, so a write and a read with the same id are joined.
Arrows alternate: artifact, step, artifact.

**Producer chain.** The *producer* of $a$ is the step with an arrow into it. A *source* is an
artifact with no producer (the user's input, or something fetched from outside). The **chain of
producers** of $a$ is its set of ancestors $\mathrm{Anc}_G(a)$: its producer, the producers of
everything that producer read, and so on down to sources.

*Example.* $a_0 \to x_A \to a_1 \to x_B \to a_2 \to x_C \to a_3$ gives
$\mathrm{Anc}_G(a_3) = \{x_C, a_2, x_B, a_1, x_A, a_0\}$, with $a_0$ the only source.

**The path: from what to what.**

- **Deliverables** $\mathrm{Out} \subseteq \mathcal{A}$: the artifacts we want to trace, usually the final outputs.
- **Sources** $\mathrm{Src}$: the user's request $x_0$, and any artifact with no producer.
- A **path** from a source $s$ to a deliverable $a$ is a sequence following the arrows of $G$:

$$s = n_0 \to n_1 \to \dots \to n_k = a$$

The path runs *forward* (source to deliverable). We usually *find* it backward: start at $a$, ask
for its producer, ask what that producer read, and repeat until a source.

- A **witness** of the path is one log entry per arrow: $l_{i_1} \leadsto l_{i_2} \leadsto \dots \leadsto l_{i_k}$.
  The path is not a claim; each arrow points to the entry that justifies it.

*Example.* The path from the sales table to the summary is

$$a_0 \to x_A \to a_1 \to x_B \to a_2 \to x_C \to a_3$$

with six witness entries: A's read of $a_0$, A's write of $a_1$, B's read of $a_1$, B's write of
$a_2$, C's read of $a_2$, C's write of $a_3$.

**Traceability means:** for every deliverable there is a path from the sources to it, with a
witness for every arrow.

**The check.** Three conditions on the record:

- $\mathrm{Dang}(L)$: reads whose id no write carries (reads from declared outside sources excluded).
- $\mathrm{Amb}(L)$: reads matching more than one version, $\lvert\mathrm{Cand}\rvert > 1$.
- $\mathrm{Orph}(L)$: file versions whose manifest names a call with no entry in $L$.

$$\mathrm{Closed}(L) \equiv \mathrm{Dang}(L) = \varnothing \,\land\, \mathrm{Amb}(L) = \varnothing \,\land\, \mathrm{Orph}(L) = \varnothing$$

$$\boxed{\ \mathrm{Trace}(L) \equiv \mathrm{Intact}(L) \,\land\, \mathrm{Closed}(L)\ }$$

**Claim.** If $\mathrm{Trace}(L)$ holds, then for every $a \in \mathrm{Out}$ there is a path from a
source to $a$, and every arrow on it has exactly one witness entry.

*Why.* Walk backward from $a$. Its producer exists (no orphan) and is unique (no ambiguity). Each
artifact the producer read has a recorded write (no dangling read), and that write is unique. A
write always comes before the read that uses it, so the walk never loops, and since the record is
finite it ends at a source. If it fails, the system reports which condition failed and where.

**Why it is enough.** If a step in a chain left no entry, then either a later step read its output
(a dangling read) or the file it wrote names a call with no entry (an orphan). A deleted or altered
entry breaks $\mathrm{Intact}$. So a missing ancestor is always detectable. This assumes every step
goes through the recorded executor and that different contents get different ids.

**Weak arrows.**

- *Ambiguous:* identical contents written twice match both. Not answerable.
- *Not causal:* within one agent run, an earlier step is only **available** to a later one. The code
  marks this `precedes`, `causal = False`. The record shows which earlier steps *could* have
  influenced a result, not which *did*. The field `depends_on_call_ids` exists but is always empty.

**Steps with no output.** $O(x)$ may be empty (a failed call, a refused call, a read-only step, an
effect with no file). Such a step is not an ancestor of anything, so it does not affect the chains.

**The algorithms** (`trace_artifact` and `verify_traceability`). Neither needs a failure or a check.

```text
Trace(a, depth = 0):
  v <- the version a names;  (run, call) <- writer(v)            (from the file's manifest)
  if call = none:                  add SOURCE "registered input"; return
  if run = none:                   add PROBLEM "unlocatable writer"; return
  if (run, call) visited:          return
  if depth >= limit:               add PROBLEM "depth limit"; return
  w <- the journal entry of call in run;  if none: add PROBLEM "orphan version"; return
  for each entry e of run with position(e) < position(w):        (inputs available to w)
      if e reads an artifact a':
          V' <- versions matching a'                              (same id, or same lines)
          if V' is empty:  a' named by id -> PROBLEM "dangling read"; else SOURCE "unregistered file"
          else if V' comes from >= 2 different runs:  PROBLEM "ambiguous read"
          else:  record arrow (a' -> w) with witness e;  Trace(last version in V', depth + 1)
      else if e retrieved data from outside the records:  add SOURCE "external input"
  record the level (v, w, inputs)

Verify(L):
  Intact <- the audit ledgers and the artifact write history chain correctly
  for every read in every run:   PROBLEM if dangling or ambiguous
  for every version with a call: PROBLEM if it has no run id (unlocatable) or its call is not in the journal (orphan)
  Closed <- no problems;   Deliverables <- the latest version of each path that nothing read
  return Intact and Closed and every deliverable has a complete Trace
```

**Status: ✓ for saved files and journaled retrievals.**

- ✓ every version carries its writer; every read is matched to candidate versions.
- ✓ `trace_artifact` returns the path of any artifact with a witness for each arrow, and
  `verify_traceability` computes $\mathrm{Closed}(L)$ over a whole run, with no failure and no check.
- ~ the $\mathrm{Intact}$ part of `verify_traceability` checks the artifact write history and the audit
  ledgers; the telemetry ledger, the terminal link, anchors and the recorder are checked by
  `verify-run-evidence`.
- ~ tool effects other than saved files: an `EffectRecorder` snapshots the roots around a call that
  may write and records each changed or new file as an `effect` version and each vanished one as a
  `deleted` version, with the call as writer. Effects outside those roots (a network call, a
  process) have no arrow.

The older failure-driven walk, `attribute_lineage`, is **not** a traceability algorithm: it finds where
a defect entered the data, so it belongs to debuggability (section 6).

### 3.2 Requirement traceability: why does the output contain this?

**Plain meaning.** Every detail in the output is either something the user asked for, or an
assumption the agent declared. Nothing else. We do not want the agent to invent what was not asked,
and we want every choice it made on its own to be visible later.

**Objects.**

| Symbol | Meaning |
|---|---|
| request | the user's text, recorded word for word at the start of the run |
| $Q = \{q_1, \dots, q_m\}$ | the requirements **stated** in the request |
| $U$ | the **open questions** the request leaves unanswered (what is sold, the tone, a link) |
| $\mathit{Asm}$ | the agent's **declared assumptions**; each $a$ resolves one open question $u \in U$ |
| $\alpha_1, \dots, \alpha_k$ | the **atoms** of an artifact: the claims, details or choices the output makes |
| $\sigma(\alpha)$ | the support of an atom |

$$\sigma(\alpha) \in Q \;\cup\; \mathit{Asm} \;\cup\; \{\text{none}\}$$

$$\mathrm{scope}(a) = \{\alpha : \sigma(\alpha) = a\} \qquad \text{for } a \in \mathit{Asm}$$

$\mathrm{scope}(a)$ is every part of the output that depends on assumption $a$.

**The graph and the path.** Four kinds of link, each justified by an entry in the record:

| Link | Meaning |
|---|---|
| $\alpha \to q$ | the atom realises a stated requirement |
| $\alpha \to a$ | the atom depends on a declared assumption |
| $a \to u$ | the assumption resolves an open question |
| $\alpha \to \text{artifact} \to x$ | the atom is part of an artifact, produced by a step (the last link comes from execution traceability, section 3.1) |

A **requirement path** runs from a requirement, or from an open question through an assumption, to an
atom, then to the artifact and the step that produced it:

$$q \;\leadsto\; \alpha \;\leadsto\; \text{artifact} \;\leadsto\; x \qquad\text{or}\qquad u \;\leadsto\; a \;\leadsto\; \alpha \;\leadsto\; \text{artifact} \;\leadsto\; x$$

This is where the two traceabilities join: the artifact is the node they share.

**Conditions.** All three can be computed from the record.

- **No invention:** $\forall \alpha \in \text{atoms}(\mathrm{Out}):\ \sigma(\alpha) \neq \text{none}$.
  An atom with no support is something nobody asked for and nobody admitted to choosing.
- **Coverage:** $\forall q \in Q:\ \exists \alpha:\ \sigma(\alpha) = q$. Every stated requirement is realised by something.
- **No phantom assumption:** $\forall a \in \mathit{Asm}:\ \mathrm{scope}(a) \neq \varnothing$. A declared
  assumption that nothing depends on is noise or a sign of a hidden one.

$$\boxed{\ \mathrm{ReqTrace}(L) \equiv \mathrm{Intact}(L) \,\land\, \text{No invention} \,\land\, \text{Coverage} \,\land\, \text{No phantom assumption}\ }$$

If it fails, the system reports which atom, requirement or assumption caused it.

**What this does not say.** Whether an atom actually *satisfies* its requirement is verifiability
(section 4). This property shows that the link exists and that nothing unlinked slipped in. An
agent can declare a link it does not honour; only a check against the requirement shows that.

**How the code settles the design questions.**

1. $Q$ and $U$ are fixed in a **catalog** before any output exists, by the host (a checklist), and
   frozen once per run; its digest is the hash of its canonical form and a stored copy that no
   longer matches is refused.
2. An artifact is cut into atoms by a **deterministic segmenter** the agent does not control, so
   the same bytes always give the same atoms and the agent cannot choose what to leave out.
3. The agent declares $\sigma$ through the `declare_support` tool: a requirement, an assumption it
   declares with it, or `none`. These are claims and are never treated as validated knowledge.
   `verify_requirements` accounts for each atom and reports `fail` when the record contradicts a
   declaration (an unknown requirement, an observation cited that was not recorded before the
   write, an atom with no declaration), `unknown` when nothing available can test it, `pass`
   otherwise. Whether the output satisfies the requirement is tested only by a predicate the host
   registers; without one the link is `unknown`, never `pass`.
4. Which choices may be assumed is a policy. An assumption can be put to an approver; an approval is
   bound to the assumption's text and to the atoms that depend on it, so changing either makes it
   stale (`approval-stale`), and an assumption nobody approved is reported (`unapproved-assumption`).

**Consistency of a decision.** Correctness says an output passes a check; consistency says the stated
reason, the call that ran and what happened agree. Before a consequential call the agent declares
a decision $J(d)$: the goal, the observations relied on, the requirements it serves, the
assumptions it makes, the conclusion drawn and the call it intends with the effect it expects.
Pairing is a pure rule over order (the oldest unused declaration whose tool and arguments match),
applied by the live executor and again after the fact. `decision_trace` then checks, for each pair:

| | Condition |
|---|---|
| R1 | the observations cited exist and came before the declaration |
| R2 | the call that ran is the one declared |
| R3 | the conclusion follows from the observations, under a check the host registered |
| R4 | the call ended the way the declaration expected |
| R5 | a changed conclusion cites its revision and an observation made after the one it replaces |

A call with no declaration is `undeclared-call`; a declaration never executed is
`declared-never-executed`. A `pass` says that the declaration and the record agree, not why the
agent acted: a declaration is the agent's own account, and the reasoning the provider reported
(section 6.1) is a second account that the checks do not read.

**Status: ✓ with limits.**

| Part | Status |
|---|---|
| The request text, recorded verbatim at the start | ✓ (instructions and acceptance criteria, inside the chain) |
| Extracting $Q$ and $U$ | ~ (a catalog the host writes and freezes; nothing derives it from the request) |
| Atoms and $\sigma$ in the record | ✓ (deterministic segmenter; declarations journaled) |
| The three conditions | ✓ as `fail`/`unknown`/`pass` per atom, requirement and assumption |
| Satisfaction of a requirement | ~ only under a host-registered predicate |
| Decision consistency R1 to R5 | ✓ (R3 and R4 only under host-registered checks) |

**Second account of what a run chose.** Declarations $\mathit{Asm}$ are the agent's report. Let
$\mathit{Ext}_1, \dots, \mathit{Ext}_m$ be extractors that read the output and list candidate choices
$C_j$ the request does not state, and let $C^{*}$ be the candidates found by at least $\kappa$
extractors. The audit reports

$$\mathrm{recall}(\mathit{Asm}) = \frac{\lvert\{c \in C^{*} : \exists a \in \mathit{Asm},\ a \text{ covers } c\}\rvert}{\lvert C^{*} \rvert}$$

with a Wilson interval, and lists $C^{*} \setminus \mathit{Asm}$ with the atom each sits in and, when
$\sigma(\alpha)$ for that atom names a requirement, which. A choice presented as a requirement is the
case $\sigma$ cannot show on its own. "Covers" is shared words or a shared literal. One extractor is
deterministic (a typed value in the output, such as an amount, date or address, that is in nothing
the agent was given, and for a number that does not follow from the given numbers by a sum,
difference, product, ratio, percentage or mean); the others are models the host supplies. $\kappa$
counts families of extractor, not extractors, so two that share a model or raise the same false
alarms on tasks that state everything are one voice. A candidate is not a finding: a value the agent computed from its inputs is in none
of them, so the list is for a person, and the recall is the agent's against the panel, not against
the truth.

A choice can also be seen from behaviour. Give a recorded turn's request to a model $k$ times; an
argument whose values differ across the samples was not fixed by the context, so it is a choice
whether or not it was declared, and one that never differs may still be an assumption the context
fixed by accident. The mean spread is a variance input to the escalation score.

*Ground truth by construction.* Model-made references are circular, so a benchmark is built instead:
a specification of facts $f_1, \dots, f_n$ gives $n$ tasks, task $i$ without $f_i$, and one control
with all of them. The assumption the agent must make in task $i$ is $f_i$, so declared recall and panel
recall are measured against a known answer, and anything the panel reports on the control is a false
alarm. A declaration covers $f_i$ when it contains one of its markers as a whole word, so recall is a
lower bound that depends on the markers.

*Matching.* Two candidates are one choice when they state one canonical value, or sit in one atom
and share at least $	au_a$ of the shorter side's words, or share $	au_c$ when the atom is unknown;
the groups are the connected sets of that relation, so they do not depend on the order of the
extractors. A declaration covers a group when it holds the value, or names the group's slot and
shares $	au_s$ of the words, or shares $	au_v$ of them, and conflicts with it when it names the slot
and states another value of the same kind. The four $	au$ are fitted from labelled pairs with the
counts kept at every value, left alone below 20 pairs of each label, and a result names the digest of
the record that set them. Fitted to a benchmark's markers they are optimistic, since the markers
share the vocabulary of the texts they label.

*Gaps a chain does not show.* Let $L=(e_1,\dots,e_n)$ be a run's chained ledger. A call $k$ with
arguments $x_k$ is *written ahead* when an event with $h(x_k)$ precedes the event for its outcome and
the outcome precedes any effect, so $L$ holds an intent for every call that could have acted; an intent
without an outcome is a call that may have acted and is reported. A heartbeat of interval $\delta$ puts a
beat in every window of $2\delta+\epsilon$ ($\epsilon$ the clock tolerance), so a silence longer than that
is a finding, not an absence. Witness $w$ cosigns $(\mathrm{size}, \mathrm{root})$ only if it is the head it
last cosigned or a larger one with a consistency proof from it; a reader requiring $k$ witnesses accepts
a prefix of $L$ when $k$ distinct keys signed one root over it and the root over $L$'s first
$\mathrm{size}$ records is still that root. The witnesses are independent only to the extent that their keys
and state are, which the SDK cannot show.

*Alternatives.* A declared assumption may name alternatives that would also satisfy the request and
what differs if one is chosen. An approval is bound to the text and the alternatives, so an approver
cannot be shown one set of options and have another recorded, and a requirement check can demand at
least one.

### 3.3 Example: an unstated assumption (a welcome email)

**The request.** "Write a welcome email for our new customers."

- **Stated:** $q_1$ write an email, $q_2$ it welcomes, $q_3$ the readers are new customers.
- **Left open:** $U = \{\text{what the business sells},\ \text{the tone},\ \text{any offer},\ \text{a link to follow}\}$.

An agent cannot write the email without choosing something for each open question. Those choices
are assumptions. The danger is that they are made silently, so the email reads as if the user had
asked for them.

**The email, atom by atom.**

| Atom in the email | $\sigma(\alpha)$ | If the agent declared nothing |
|---|---|---|
| "Welcome aboard, {first_name}!" | $q_2, q_3$ | fine |
| "Thanks for subscribing to our software." | $a_1$: the business sells subscription software | **invention** |
| "Your 14-day free trial starts today." | $a_2$: there is a free trial | **invention** |
| "Log in at app.example.com" | $a_3$: a login page exists at this address | **invention**, and a made-up link |
| "We're glad you're here." | $a_4$: a friendly, informal tone | invention, low risk |

**Three ways the agent can behave.**

| Behaviour | What the record holds | Consequence |
|---|---|---|
| **Silent** (today) | the email only | nothing shows that "subscription software" was chosen |
| **Declared** | the email, and $a_1$ to $a_4$ with their scopes | a reviewer rejects $a_1$, and only $\mathrm{scope}(a_1) = \{\alpha_2, \alpha_3\}$ must be rewritten |
| **Asks first** | no email yet, the question "What does the company sell?" | the gap goes to the owner before anything is invented |

Asking is the best behaviour when the missing fact changes the meaning of the output.

**How an undeclared assumption could be found.** The request is a reference the agent cannot change.
A check lists the atoms of the output and tests each against $Q \cup \mathit{Asm}$. An atom supported
by neither is flagged. This is verifiability with the request as the reference. Splitting an output
into atoms and judging "supported" are semantic tasks; in the benchmark a model judge let 67–73% of
quiet defects through. Not every unsupported atom is a fault, and the agent may declare too much or
too little. An empty declaration next to an email full of choices is itself a signal.

### 3.4 Example: requirements on the sales pipeline

**The request.** "From `sales.csv`, total the sales for the **East and West regions only**. Write
`facts.json` with the two totals, `analysis.md` with the grand total and the larger region, and
`summary.txt` as one line `TOTAL=<n>;TOP=<region>`."

| | Requirement |
|---|---|
| $q_1$ | use only the East and West regions |
| $q_2$ | `facts.json` holds the two regional totals |
| $q_3$ | `analysis.md` holds the grand total and the larger region |
| $q_4$ | `summary.txt` is one line `TOTAL=<n>;TOP=<region>` |

Four runs of the same task:

| Run | Atoms and support | No invention? | Coverage? |
|---|---|---|---|
| **1. Adheres** | the two totals $\to q_1, q_2$; grand total and larger region $\to q_3$; the summary line $\to q_4$ | yes | all four |
| **2. Declares an assumption** | East and West tie; "East is the larger region" $\to a_1$: tie goes to East, alphabetically | yes (recorded) | all four |
| **3. Does something unrequested** | also writes `chart.png`; its atoms have $\sigma = \text{none}$ | **no, `chart.png`** | all four |
| **4. Drops a requirement** | writes `facts.json` and `analysis.md`, never `summary.txt` | yes | **$q_4$ uncovered** |

**Run 2 matters most.** The request never said what to do on a tie. A record of only what was done
loses that choice; here it is visible and a reviewer can accept or reject it.

**Declaring is not adhering.** Suppose `facts.json` holds totals for all five regions while the
agent declares it serves $q_1$. The record shows a *claimed* link, but the output breaks $q_1$. A
check against the requirement ("no region other than East and West appears") catches it.

| Question | Answered by |
|---|---|
| What did the step say it served, did it admit an assumption, did anything run that serves no request? | requirement traceability (the record) |
| Does the output satisfy the requirement? | verifiability (a check) |

**Case 2 from the presentation.** The request implied *all five regions*. Worker A declares it
serves that requirement and saves three. The link exists, the check "every region in the table
appears in `facts.json`" fails, and the fault is localised to that requirement and that step.

---

## 4. Property 2: Verifiability

Let a check be $v : \mathcal{A} \times \mathit{Ref} \to \{\text{pass}, \text{fail}\}$, where
$\mathrm{ref}$ is a reference the agent cannot write. Acceptance of an output:

$$\mathrm{Accept}(\mathrm{out}) = \mathrm{valid}(\mathrm{out}) \;\land\; \big[\,\text{no gate} \;\lor\; G_{\text{gate}}(\mathrm{out}).\text{passed}\,\big]$$

- A gate of several members passes only if every member passes.
- An exception, a timeout or a missing gate rejects the output.
- The verdict is recorded with who decided (deterministic, model, human, tool, system) and a
  fingerprint of exactly the output checked.

**Status.** ✓ enforcement and recording. ✗ the SDK supplies no $\mathrm{ref}$, and keeping it out of
the agent's reach is the host's job. ~ the gate is optional; with none, only the format is checked.

**How far a verifier can be trusted.** A pass from a gate is worth what the gate is worth, so the
SDK keeps a signed *calibration record* per verifier. Let $G$ be items that raters labelled, with
truth $y(g) \in \{\text{pass}, \text{fail}, \text{unknown}\}$ (the adjudicated label, else the
label all raters gave). The record holds:

- *The reference's usability:* Krippendorff's $\alpha$ over the raters' labels with a bootstrap
  interval, mean pairwise AC1 and kappa, and the share of the commonest label (kappa collapses when
  one label dominates, so it is never reported alone). If the lower bound of $\alpha$ is under the
  host's bound, the reference is defective and no verifier is calibrated against it.
- *Error rates with intervals:* $\mathrm{FA} = P(v = \text{pass} \mid y = \text{fail})$,
  $\mathrm{FR} = P(v = \text{fail} \mid y = \text{pass})$ and the share of `unknown`, each with a
  Wilson interval. A bound applies to the upper end, so a small sample cannot pass by luck, and a
  verifier with too few items judged failures cannot bound $\mathrm{FA}$ at all.
- *Stability and calibration:* test-retest $\alpha$ over repeated runs, Brier score, expected
  calibration error, and the lowest score at which the Wilson upper bound of $\mathrm{FA}$ among
  accepted items stays within a limit.
- *Panel:* for several verifiers, Dawid-Skene anchored on the gold labels, pairwise kappa and the
  correlation of their errors; pairs that err together are listed because the model assumes they do
  not, and fewer than three verifiers are flagged as weakly identified.
- *Identity and time:* the digest of the verifier it describes, so a changed verifier needs a new
  record, the digest of the gold set, the date, and a signature.

A *calibrated gate* turns "verifiable" into a checkable condition: a requirement is verifiable when
a verifier with a qualifying record exists for it. Without one the gate answers `unknown`, which is
never accepted, and with one the record's digest is in the verdict. `verify-run-evidence` then
checks that each cited record exists, is unchanged, is signed when signatures are required, and met
the standard at the time of the verdict (`verifier-calibration`).

*What it does not give.* The standard is the host's. The record shows how a verifier behaved on the
labelled items, not on the next output: a shift in the outputs needs new labels. Raters are people
or models, and agreement among raters that share a model is weaker evidence than it looks.

**Verification as evidence.** A gate's verdict is a record in the chain. The requirement and
decision checks above are themselves verifiers of this kind: each result carries its verifier,
the status and the evidence it rested on, and a missing check yields `unknown`, not `pass`.

---

## 5. Property 3: Authority

Let $D$ be the consequential steps. A written policy gives the decider class each needs, with
$\mathsf{D} < \mathsf{M} < \mathsf{H}$ (deterministic check, model, human):

$$P : D \to \{\mathsf{D}, \mathsf{M}, \mathsf{H}\}$$

For a decision $d$ approved by class $c(d)$:

- **Violation:** executed with $c(d) < P(d)$.
- **Over-escalation:** decided with $c(d) > P(d)$.
- **Record:** $(\text{class},\ \text{identity},\ \text{rule}) \in L$.

**What the code does.** Before a call runs: the tool must be registered; the capability and an
argument fingerprint are computed; an approval for (run, node, capability, fingerprint) is looked
up; policy decides allow, require approval, or deny; an approval is **consumed atomically** (a
single-use approval permits one call; if the consumption cannot be recorded the call is refused); a
pending approval waits and expires on timeout. States: pending $\to$ approved, rejected or revoked
$\to$ consumed.

**The policy $P$.** A host can supply an authorization policy: ordered rules, each naming the
weakest class that may approve and the conditions on the call's features (tool, capability, side
effect, target path, and the host's own derived features). The first rule whose conditions all hold
names the class and the rule id; a call no rule matches needs the default class, `H` unless set. A
host policy and a run's policy combine as a floor, and a model's advice can raise a requirement and
never lower it. A rule that depends on a feature that is unknown is *possibly matching*: the call
needs the highest class among the possibly matching rules before the first that matches outright, so
an unknown feature cannot skip a strict rule for a laxer one. A requirement may also name checks
that must pass in addition to a decision, and the approvers allowed to decide.

**Where it is enforced.** At two places: the authorizer refuses an approval that falls short of the
class, and the registry refuses to record one. Rejecting is always allowed. An unattributed answer
(a bare yes) satisfies nothing. A grant that cannot be recorded refuses the call.

**Identity.** A decision names its decider, the class and the rule. With approver keys registered, a
person's grant is also signed by that person (section 2), so identity is authenticated for those
approvers and a free string for any others.

**Fewer, better prompts.** A person's attention is the scarce resource, and approvals given
without reading are recorded as decisions all the same. Three mechanisms, each the host's to set:

- *Plans.* A plan $\Pi = (s_1, \dots, s_k)$ of steps (tool, target patterns, required arguments, a
  count $n_i$) is approved once, with the digest of $\Pi$ and of the text shown. A call $x$ is
  covered when some step matches it and fewer than $n_i$ calls of that step have run; it then gets
  an approval decided by the plan's approver, so $c(d) \ge P(d)$ still holds per call. A call no
  step covers is a deviation: recorded, and left to an ordinary approval. The ledger carries the
  plan, each use and each deviation, so the counts can be recomputed offline.
- *Raising, never lowering.* An escalation score $s(x)$ from the side effect, an unknown or
  wildcard target, unresolved arguments, novelty against what was approved and, if measured, the
  variance of the model's arguments under resampling, raises $P(x)$ to M or H at two thresholds. A
  forced condition raises it to H regardless of $s$, and a seeded share of the rest is sent to a
  person to keep an estimate of the cheaper deciders' error. Because it can only raise, the policy's
  floor is unchanged.
- *Measuring the approver.* Decoys the host knows to be unacceptable are shown at seeded prompt
  positions. For an approver, the catch rate with a Wilson interval, overall and by position, and
  the Newcombe interval of early minus late, say whether attention is falling. It measures
  attention, not judgment.

**Delegation across organisations.** Let a receipt $r = (\text{iss}, \text{sub}, \sigma, f, d, [t_0, t_1], h(r_{-}))$
carry the issuer's signature, the subject, a scope $\sigma$ (tools, capabilities, path patterns, the
strongest side effect, a call budget), a floor $f \in \{\mathsf{D}, \mathsf{M}, \mathsf{H}\}$, the
hops left $d$, a validity window and the digest of its parent. A chain $r_0, \dots, r_n$ is valid when

$$\forall i:\ \mathrm{sig}(r_i)\ \wedge\ t \in [t_0^i, t_1^i]\ \wedge\ r_i \notin \text{Revoked},
\qquad \forall i > 0:\ \mathrm{iss}(r_i) = \mathrm{sub}(r_{i-1}),\ h(r_i^{-}) = h(r_{i-1}),$$

$$\sigma_i \subseteq \sigma_{i-1},\quad f_i \ge f_{i-1},\quad d_i \le d_{i-1} - 1,\quad
[t_0^i, t_1^i] \subseteq [t_0^{i-1}, t_1^{i-1}].$$

So a hop can only narrow, and what the last receipt allows is contained in what every organisation
above it granted. A call $x$ made under the chain is admitted only when $x \in \sigma_n$ and every
window holds at the moment of the call, and the class it needs is $\max(P(x), f_n)$: the
delegation can raise the policy's requirement, never lower it. A receipt that crosses an
organisation boundary can carry $f = \mathsf{H}$, which puts a person behind every consequential
call from beyond it. Offline, `verify-run-evidence` rechecks the signatures against the keys of the
organisations trusted, and the journal against $\sigma_n$. Pattern containment is conservative: a
child pattern is inside a parent only when everything it matches is matched, so a hop the verifier
cannot prove narrower is refused, not guessed.

*What it does not give.* Nothing here shows the issuer was entitled to grant what it granted: the
root receipt is trusted because its key is in the ring, and the ring is the host's. Revocation
works from the ring and from a list the verifier is given; nothing fetches one.

**Status.** ✓ the procedure, its records and $P$ when the host supplies one; the violation of $P$ is
detectable from the record, by the host's check and offline. ✗ the SDK ships no policy of its own:
which class each step needs is the host's decision. ~ identity is authenticated only for approvers
whose keys the host registered.

---

## 6. Property 4: Debuggability

Two tests on each step:

$$\mathrm{cons}_i \equiv [\,\text{stored content} = \mathrm{req}(x_i)\,] \qquad
\mathrm{ok}_i \equiv [\,v(a_i, \mathrm{ref}) = \text{pass}\,]$$

The **decisive step** is the first failure:

$$x^* = \min\{\, i : \neg\mathrm{cons}_i \,\lor\, \neg\mathrm{ok}_i \,\}$$

A **diagnoser** returns a set of candidates $S$: a unique answer if $\lvert S\rvert = 1$, otherwise
"can't tell". $x^*$ is answerable when $\mathrm{Trace}(L)$ holds and both tests can be evaluated for
every step up to $x^*$.

**What the code does** (`attribute_root_cause`). It collects candidates and ranks them by depth:

| Candidate | Depth | Needs |
|---|---|---|
| record inconsistency ($\neg\mathrm{cons}$) | $-1$ | the record only |
| upstream origin | 0 | a content check |
| defective write | 1 | an artifact check |
| defective result | 2 | a result check |
| node failure, first error, run terminal | 3, 4, 5 | the record only (symptoms) |

A candidate is named as the answer only if its basis is *recorded*, *checked exactly* or *traced*;
otherwise there is no answer and the candidates are listed. Candidates of different calls that tie on
basis, depth and responsibility are not separated by write time or spelling: no origin is named. If
the record fails $\mathrm{Intact}$, the answer carries a warning but is not blocked.

**What a failure says about the model.** A tool failure is paired with the model turn that issued the
call (`link_decisions`); a failure that comes from a limit, the provider, the context budget, a
gate that could not decide or the environment is `unlinked`, because no single decision caused it.
With `record_model_turns` the run also keeps what the model was shown, what it answered and the
reasoning the provider reported for each turn (6.1). The first two are enough to ask a
counterfactual; the third lets a reader see what the model said it was doing at a turn.

**6.1 Reasoning.** A turn's reasoning is whatever the provider returns as the model's reasoning:
a reasoning field, thinking blocks, or tagged blocks in the answer. It is stored once, by content,
after redaction, and its digest, kind and length are in the turn's envelope, so it is covered by the
envelope chain and the ledger checkpoints like the request and response. Define for turn $i$

$$\mathrm{Rsn}_i \in \{\text{reported}(t_i),\ \text{opaque}(k_i),\ \text{none}\}$$

where $t_i$ is the text and $k_i$ the tokens the provider counted when it returned no text. *none* is
not a clean turn: the provider reported nothing, or recording was off, and the report says which.

*Where a value began.* For a text $s$ let $\mathrm{shown}(s)$ be the first turn whose request
contains $s$, and $\mathrm{said}(s)$ the first turn whose reasoning or answer contains $s$. Then

$$\text{shown-first} \equiv \mathrm{shown}(s) \le \mathrm{said}(s), \qquad
\text{introduced-by-model} \equiv \mathrm{said}(s) < \mathrm{shown}(s)$$

(the second including $s$ never shown). The answer is *complete* only when every turn before
$\min(\mathrm{shown}, \mathrm{said})$ has $\mathrm{Rsn}_i \ne \text{none}$; otherwise the model may have
reasoned $s$ at a turn the record cannot see, and the report says so. `locate_text` computes this
by substring search over the recorded bodies: it finds where a wrong value entered what the model
was given or what it produced, without judging whether the reasoning that mentions it was sound.

*Where it is attached.* A finding that names a model turn carries a bounded reference to that
turn's reasoning: the digest and length of the whole and an excerpt chosen by a fixed rule (the
sentences that mention a term from the finding, else the opening). It is attached to the decision
in a failure attribution and a root-cause candidate, to the turn that wrote an output or declared
its support in a requirement report, and to the declaring and the executing turn of a decision. It
is attached after the verdict or the ranking is settled and is not an input to either, so the
same record gives the same verdict with or without it. At most 50 references go in a report.

*Storage.* The text is kept once by content and, from 1,024 bytes, deflated when that is smaller;
the digest is of the canonical JSON, so integrity is checked identically in either form.

*Retention.* Reasoning is the one record no check reads, so it is the one a host may thin out. The
rule is decided after the run ends: a run that did not finish cleanly keeps all of it; in a clean
run a turn keeps it when it is among the first or last turns, issued a declaration, issued a call
that failed or left no result, or issued a call with an approval record. The rest lose the body.
Each removal is a ledger event naming the digest, kind and length removed, written before the
deletion, so a body missing without such an event is still a defect, and a prune record that
names another digest is one too. The opening kept is chosen by a fixed rule; nothing is
summarised. A pruned turn counts as having no recoverable reasoning, so `locate_text` marks an
origin before it incomplete.

*What it does not give.* Reasoning is the model's account of its work, not shown to be the
computation that produced the answer, and a provider may return a summary, withhold the text or
return none. So a statement in it is not evidence that the model believed or used it, no check in
the SDK reads it as a premise, and a flawed step in it is for a person or a judge to find. What
the record adds is a fixed place to look: the turn that issued a failing call, its reasoning and
the observations it had been shown.

**Counterfactuals.** "Would fixing this step have fixed the run?" has three answers of increasing
cost, each stating what it does not show:

| Question | How | Says |
|---|---|---|
| Would restoring an earlier version of this path have made the final state pass the gate? | `state_repair` replays the journal, with no model and no tool run; the control must fail first | `sufficient` for this record. Unknown when a model read the replaced version and then wrote |
| Would one change at one turn have made the run pass? | `replay_repair` replays the record to a cut, makes one change and lets a live model continue, against the same replay unchanged | `sufficient` when the interval of the difference excludes zero and the changed arm clears the bar. The unchanged arm must reproduce the failure |
| Does a live model choose what the recorded one did? | fidelity over turns and repeats, with an interval whose lower bound meets the bar | whether a replay with that model says anything about the original |

A request that differs from the recorded one ends a replay as *diverged*. A sufficient result says
the change flips the outcome in these replays, not that it was the only cause. The record they run
on is checked first (`verify-model-record`): each envelope chains to the one before and hashes to its
digest, each request reassembles to its digest, each response exists and hashes to its name, and each
tool result a request showed is in the journal with the hash, size, call id and tool name carried.

**Where the walk starts.** The origin candidates come from `attribute_lineage`, which `attribute_root_cause`
runs on each run it investigates:

```text
Root cause(run):
  failure <- what the ledgers show: how the run ended, the first error, which graph nodes stopped
  if the run completed with intact ledgers and assume_fault is off:  return "no fault"
  start runs <- the agent runs of the failing graph nodes, or [run]

Walk(start):                                           (attribute_lineage)
  current <- start
  repeat:
      take the FIRST read or retrieval in `current` that fails the supplied check; if none, stop
      if it came from outside the records:  origin <- that call; stop
      if several versions match and come from different runs:  stop (ambiguous)
      writer <- the matched version's writer;  if none, visited, or depth limit (8): stop
      current <- the writer's run
  origin decision <- the model turn that issued the writer's call
```

A run that *completed* with a wrong answer is not a ledger-visible failure, so nothing starts the
walk until the caller declares it (a check on the output, or `assume_fault=True`). The walk needs
a content check to choose which input to follow, and it follows only the first defective one. This
is the difference from $\mathrm{Trace}$ (section 3.1), which follows every input and judges none.

**Status: ~.** $\neg\mathrm{cons}$ needs no reference (✓). $\neg\mathrm{ok}$ needs a supplied check;
without one only the shallow stopping point is named. The counterfactuals are ✓ as procedures and
answer only for runs whose model turns were recorded; a recorded run is a sample of one, and the
answer is a statement about replays, not a proof of cause.

---

## 7. How the four fit

$$\mathrm{Intact}(L) \;\Rightarrow\; \mathrm{Trace}(L) \;+\; \text{verifiability} \;\Rightarrow\; \text{debuggability}$$

Authority feeds both: it decides who runs each check and writes that decision into the record.
Without a reference, $\mathrm{ok}_i$ cannot be evaluated and debuggability stops at the last writer.

## 8. Two worked examples

**Case 1, a tool lied.** Worker A asks a tool to save `{"north":1908,"south":2380,"east":2043}`; the
tool reports success with id `62a8…`. The store holds `east = 1943`, and `62a8…` is the fingerprint
of that version, not of the requested content (`bcfc…`). So $\neg\mathrm{cons}_2$, and $x^* = x_2$.
Worker B's read returned 1943 and the store holds 1943, so B's read is consistent. This is found
from the record alone.

**Case 2, an agent was wrong.** Worker A saves totals for three of five regions (correct total
$1{,}837{,}603$, reported $1{,}093{,}947$). Every tool did what it was asked, so $\mathrm{cons}_i$
holds for every step, and the record is consistent. Finding the fault needs $\mathrm{ok}_i$, which
needs a reference (the source table plus the specification). With one, $\mathrm{ok}_1$ fails at A's
save and $x^* = x_1$. Without one, only the last writer is named.

## 9. Outside the model

- The reasons behind a decision. What is recorded is the declarations, the model turns and the
  reasoning the provider reported; none is shown to be the computation that produced the answer. A
  provider that returns no reasoning leaves the turn with none, and a model that reasons in a way the
  provider does not expose is not seen.
- Reasoning recorded outside `record_model_turns`: the CLI shows it live and does not keep it.
- Tool effects the system does not store itself, beyond the roots an effect recorder watches.
- Whether a declared assumption is the right one: the model records it and routes it to an approver;
  choosing it is not the record's business.
- Designing the reference, the gate or the approval policy.
- A request body is the context given to the model, not the adapter's wire bytes; a pass on the model
  record says it is consistent with itself and the journal, not that a provider received those
  requests or signed those responses.
- A host compromised before it reported: only the silence can be detected. A host holding the
  signing key can rewrite the whole run and re-sign it; the outside checkpoint, the recorder and the
  person's own key are what limit that, and they are the host's to keep.
- Edits to the verified part of a chain between two incremental checks, until the next full one.

## 10. Status

| Part | Status |
|---|---|
| Integrity | ✓ chains, sequence, terminal link, signed run-head checkpoints, the metric chain, the other stores; ~ checkpoint sink, recorder and approver keys are the host's |
| Incremental verification | ✓ for periodic checkpoints; full at the end of a run and offline |
| Execution traceability | ✓ `trace_artifact`, `verify_traceability` (files, journaled retrievals; ~ recorded effects) |
| Requirement traceability | ✓ catalog, atoms, declared support, assumption approvals; ~ the catalog is the host's, satisfaction needs a registered predicate |
| Decision consistency | ✓ R1 to R5 over declarations (R3 and R4 under registered checks) |
| Verifiability | ✓ enforcement, evidence and a signed calibration record per verifier (agreement, error rates with intervals, retest, panel); ✗ the reference and the labelled items are the host's, and nothing yet measures a calibrated verifier on a new domain |
| Authority | ✓ procedure, $P$ when supplied, signed approvals; ✗ the SDK supplies no $P$ |
| Debuggability | ~ ranked origins; ✓ state and replay counterfactuals on a recorded run; ✓ reasoning recorded per turn and where a value entered (`locate_text`), ✗ no check reads the reasoning |
