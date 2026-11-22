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
\underbrace{\text{anchor and recorder agree (when present)}}_{\text{end not cut off}}$$

The **anchor** is a signed note $\mathrm{Sign}_k(\text{run},\ \text{length},\ \text{head})$ kept outside
the run.

**Status: ✓** chain, sequence, terminal link. **~** the anchor and the independent recorder are
optional. Payloads over 8,192 characters are stored as a preview plus a hash, and timestamps are
supplied by the caller.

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
- ✗ tool effects other than saved files and journaled results have no arrow.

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

**Open design questions.**

1. **Who turns the request into $Q$:** the user as a checklist, or a model. A model's split is
   itself an unreliable step.
2. **What counts as an atom:** sentences, claims, or the fields of a structured output.
3. **Who sets $\sigma$:** the agent declares it (a claim), or a separate check derives it from the
   output. The second is a semantic task, so its result is a flag for review, not a verdict.
4. **Which choices may be assumed and which must be asked.** A tone may be assumed; a product, an
   offer, a price or a link should be asked. That is a policy, and it is an authority decision
   (section 5): the owner of the request decides.

**Status: ✗.**

| Part | Status |
|---|---|
| The request text, recorded verbatim at the start | ✓ (instructions and acceptance criteria, inside the chain) |
| Extracting $Q$ | ✗ |
| Atoms and $\sigma$ in the record | ✗ (no field for requirement links or assumptions; the model's reasoning is deliberately not stored) |
| The three conditions | ✗ |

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

**Status.** ✓ the procedure and its records. ✗ **$P$ is not in the SDK**: it records the class of
decider but does not enforce which class is required, so a violation is not detectable by the SDK
alone. ~ identity is a free string, not authenticated.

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
otherwise there is no answer and the candidates are listed. If the record fails $\mathrm{Intact}$,
the answer carries a warning but is not blocked. Why the model chose an action is not examined: its
reasoning is not recorded and nothing replays a run.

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
without one only the shallow stopping point is named.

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

- The reasoning behind a decision (not recorded, not replayed).
- Tool effects the system does not store itself (anything other than files).
- The agent's assumptions: modelled in §3.2, but not recorded by the system today.
- Designing the reference, the gate or the approval policy.
- A host compromised before it reported: only the silence can be detected.

## 10. Status

| Part | Status |
|---|---|
| Integrity | ✓ chain, sequence, terminal link; ~ anchor and recorder optional |
| Execution traceability | ✓ `trace_artifact`, `verify_traceability` (files and journaled retrievals only) |
| Requirement traceability | ✗ formulated in §3.2; nothing recorded or checked yet |
| Verifiability | ✓ enforcement and evidence; ✗ reference |
| Authority | ✓ procedure; ✗ $P$ |
| Debuggability | ~ |
