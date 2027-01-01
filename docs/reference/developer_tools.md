# `developer_tools/` - read-only maintainer utilities and the `nailong-agent-sdk-dev` command

Five deterministic helpers behind one CLI: generate the public API catalogue from `__all__`, validate a JSON or YAML contract file, verify and summarise a run's evidence chains without writing anything, cross-check a project's recorded tool-result hashes against the result journal, and run the closed Ruff quality check. None of them runs a model or a tool. The CLI prints JSON and exits 0 on success, 1 when a verdict field of the result (`valid`, `passed`, `telemetry_chain_valid`, `audit_chain_valid`, `verified`) is false, 2 for a command-line usage error and 3 when the input could not be read or the check could not run (a one-line message on stderr, no traceback).

| File | Lines | Role |
|---|---:|---|
| [`developer_tools/__init__.py`](#developer_tools__init__py---public-surface-of-the-developer-utilities) | 442 | public surface of the developer utilities |
| [`developer_tools/files_behind_result.py`](#developer_toolsfiles_behind_resultpy---which-files-a-rejected-tool-result-rests-on,-who-wrote-them-and-which-had-to-change) | 179 | which files a rejected tool result rests on, who wrote them and which had to change |
| [`developer_tools/agent_handoffs.py`](#developer_toolsagent_handoffspy---the-handoffs-between-agent-runs-with-both-sides-compared) | 207 | the handoffs between agent runs, with both sides compared |
| [`developer_tools/assumption_audit.py`](#developer_toolsassumption_auditpy---find-the-choices-a-run-made-that-its-agent-did-not-declare-and-compare-the-two) | 825 | find the choices a run made that its agent did not declare, and compare the two |
| [`developer_tools/assumption_bench.py`](#developer_toolsassumption_benchpy---a-benchmark-of-undeclared-assumptions-whose-answers-are-known-by-construction) | 217 | a benchmark of undeclared assumptions whose answers are known by construction |
| [`developer_tools/attribute_defect.py`](#developer_toolsattribute_defectpy---which-write-of-an-artifact-introduced-a-defect-and-which-agent-made-it) | 286 | which write of an artifact introduced a defect, and which agent made it |
| [`developer_tools/attribute_failure.py`](#developer_toolsattribute_failurepy---which-failure-and-which-model-decision-stopped-a-run) | 390 | which failure, and which model decision, stopped a run |
| [`developer_tools/attribute_lineage.py`](#developer_toolsattribute_lineagepy---trace-a-failing-run-back-through-what-it-read-to-the-write-or-the-retrieval-that-began-it) | 329 | trace a failing run back through what it read to the write or the retrieval that began it |
| [`developer_tools/attribute_result.py`](#developer_toolsattribute_resultpy---which-tool-result-of-an-agent-run-first-failed-the-callers-check-and-which-model-turn-asked-for-it) | 207 | which tool result of an agent run first failed the caller's check, and which model turn asked for it |
| [`developer_tools/blame_proof.py`](#developer_toolsblame_proofpy---prove-or-reject-a-blamed-turn-by-experiment) | 266 | prove or reject a blamed turn by experiment |
| [`developer_tools/blame_replay.py`](#developer_toolsblame_replaypy---does-the-failure-go-away-when-the-blamed-turn-is-put-right) | 350 | does the failure go away when the blamed turn is put right |
| [`developer_tools/catalog.py`](#developer_toolscatalogpy---public-api-catalogue-generation) | 88 | public API catalogue generation |
| [`developer_tools/cause_claim.py`](#developer_toolscause_claimpy---an-explanation-of-a-failure-checked-against-the-run-it-explains) | 338 | an explanation of a failure, checked against the run it explains |
| [`developer_tools/cli.py`](#developer_toolsclipy---the-nailong-agent-sdk-dev-command-line) | 839 | the `nailong-agent-sdk-dev` command line |
| [`developer_tools/decision_links.py`](#developer_toolsdecision_linkspy---which-model-turn-a-failing-finding-traces-back-to) | 355 | which model turn a failing finding traces back to |
| [`developer_tools/fault_set.py`](#developer_toolsfault_setpy---name-several-faults-of-a-run-and-find-which-decided-it) | 403 | name several faults of a run and find which decided it |
| [`developer_tools/reasoning_layout.py`](#developer_toolsreasoning_layoutpy---what-a-model-said-on-the-way-to-one-tool-call-turn-by-turn) | 383 | what a model said on the way to one tool call, turn by turn |
| [`developer_tools/decision_origin.py`](#developer_toolsdecision_originpy---where-the-values-of-one-tool-call-were-first-stated) | 247 | where the values of one tool call were first stated |
| [`developer_tools/decision_sampling.py`](#developer_toolsdecision_samplingpy---ask-a-model-the-same-question-again-and-see-which-of-its-choices-were-not-forced) | 184 | ask a model the same question again, and see which of its choices were not forced |
| [`developer_tools/diagnose.py`](#developer_toolsdiagnosepy---where-a-run-first-went-wrong-what-ended-it-and-what-it-held-up) | 711 | where a run first went wrong, what ended it and what it held up |
| [`developer_tools/inspect.py`](#developer_toolsinspectpy---read-only-run-evidence-inspection) | 226 | read-only run evidence inspection |
| [`developer_tools/lineage_records.py`](#developer_toolslineage_recordspy---the-inputs-and-artifact-reads-a-runs-journal-holds-typed) | 404 | the inputs and artifact reads a run's journal holds, typed |
| [`developer_tools/lineage_walk.py`](#developer_toolslineage_walkpy---follow-every-defective-input-of-a-run-to-the-origin-its-records-support) | 513 | follow every defective input of a run to the origin its records support |
| [`developer_tools/quality.py`](#developer_toolsqualitypy---closed-ruff-quality-check) | 92 | closed Ruff quality check |
| [`developer_tools/trace_impact.py`](#developer_toolstrace_impactpy---every-run-that-received-something-a-bad-run-produced) | 325 | every run that received something a bad run produced |
| [`developer_tools/trail.py`](#developer_toolstrailpy---read-trail-traces-judge-spans-with-a-model-and-score-the-judgements) | 355 | read TRAIL traces, judge spans with a model and score the judgements |
| [`developer_tools/typed_values.py`](#developer_toolstyped_valuespy---read-values-as-typed-normalised-values-and-say-whether-a-number-follows-from-the-given-ones) | 323 | read values as typed, normalised values and say whether a number follows from the given ones |
| [`developer_tools/validate.py`](#developer_toolsvalidatepy---contract-file-validation) | 97 | contract-file validation |
| [`developer_tools/redo_report.py`](#developer_toolsredo_reportpy---find-where-a-wrong-text-came-from-for-a-live-team) | 67 | find where a wrong text came from, for a live team |
| [`developer_tools/memory_effect.py`](#developer_toolsmemory_effectpy---what-a-remembered-item-did-in-a-run) | 398 | what a remembered item did in a run |
| [`developer_tools/stated_reasons.py`](#developer_toolsstated_reasonspy---what-the-action-of-a-turn-rested-on-against-the-reason-given-for-it) | 368 | what the action of a turn rested on, against the reason given for it |
| [`developer_tools/recorded_coverage.py`](#developer_toolsrecorded_coveragepy---what-the-recorder-of-a-run-could-not-see) | 31 | what the recorder of a run could not see |
| [`developer_tools/turning_point.py`](#developer_toolsturning_pointpy---belief-about-the-turn-that-spoilt-a-run) | 105 | belief about the turn that spoilt a run |

---

### `developer_tools/__init__.py` - public surface of the developer utilities

*442 lines · depends on: `developer_tools/attribute_defect.py`, `developer_tools/attribute_failure.py`, `developer_tools/attribute_result.py`, `developer_tools/catalog.py`, `developer_tools/cause_claim.py`, `developer_tools/decision_links.py`, `developer_tools/diagnose.py`, `developer_tools/inspect.py`, `developer_tools/quality.py`, `developer_tools/validate.py` · used by: no other module (entry point or re-exported only) · not re-exported at the package root*

**Role in the workflow.** Re-exports the catalogue, validation, inspection, diagnosis, attribution, evidence verification and quality functions and report types.

---

### `developer_tools/agent_handoffs.py` - the handoffs between agent runs, with both sides compared

*207 lines · depends on: `agent/verification.py`, `foundations/contracts.py`, `foundations/hashing.py`, `memory/context_projection.py`, `observability/audit_log.py`, `observability/telemetry_store.py` · used by: `developer_tools/lineage_walk.py` · not re-exported at the package root*

**Role in the workflow.** Answers "who gave this agent its work, whose answers was it shown, and what came back?" The receiving run records digests of the message and of its answer (`starter/handoffs.py`); the sending run's journal holds the call and the result. `agent_handoffs(run_root)` reads both and compares them. A check is `pass` when they agree, `fail` when they differ and `unknown` when one side holds nothing to compare: a planner has no sending call, a background start returns before the answer exists, and a helper with its own workspace keeps its records in another run root.

**Contents**

- **class `AnswerSourceRef`** *(pydantic model; bases: StrictModel)* - An earlier run whose answer was put into the message: its label, run id, the digest of the answer as given, and whether that run's ledger holds the same answer.
  - fields: `label`, `run_id`, `answer_sha256`, `answer_check`, `inferred`
- **class `AgentHandoff`** *(pydantic model; bases: StrictModel)* - One piece of work given to a run: receiver, sender, the tool and call that carried it, digests of message and answer, the sources and the checks.
  - fields: `receiver_agent`, `receiver_run_id`, `sender_agent`, `sender_run_id`, `sender_tool`, `sender_tool_call_id`, `message_sha256`, `message_chars`, `answer_sha256`, `answer_status`, `sources`, `message_check`, `answer_check`, `sender_argument`
- **class `RunText`** - The task text and the final answer of runs, read once per run from the audit ledger.
  - `RunText.__init__(self, run_root: Path) -> None` - Keeps the root and an empty cache.
  - `RunText.task(self, run_id: str) -> str | None` - The task text the run received, or None when no ledger holds it.
  - `RunText.answer(self, run_id: str) -> str | None` - The answer of its last final turn, or None.
  - `RunText._read(self, run_id: str) -> tuple[str | None, str | None]` - Both texts from the cache, scanning the ledger the first time.
  - `RunText._scan(self, run_id: str) -> tuple[str | None, str | None]` - Reads the run's ledger; one that cannot be read gives what was found before the error.
- `agent_handoffs(run_root: Path, run_ids: Sequence[str] | None=None) -> list[AgentHandoff]` - Every handoff whose sender or receiver is one of the runs (all of them by default), with both sides compared.
- `recorded_handoffs(run_root: Path, run_ids: Sequence[str] | None=None) -> list[AgentHandoff]` - The same handoffs as recorded, every check left `unknown`; it reads no journal and no ledger. · *Called by:* `developer_tools/lineage_walk.py::HandoffLinks.__init__`
- `_handoff(run_id: str, events: Iterable[Any]) -> AgentHandoff | None` - One handoff from a run's received and returned events.
- `_checked(root: Path, texts: RunText, item: AgentHandoff) -> AgentHandoff` - Compares the message, the answer and each source with the other side's record.
- `_sender_record(root: Path, item: AgentHandoff) -> tuple[dict[str, Any], dict[str, Any]] | None` - The call and result in the sender's journal, or None.
- `_compare(text: str, digest: str) -> VerificationStatus` - `pass` when the text has this digest, else `fail`.
- `_answer_text(output: Any) -> str | None` - The answer in a final turn's output.

---

### `developer_tools/assumption_audit.py` - find the choices a run made that its agent did not declare, and compare the two

*825 lines · depends on: `developer_tools/assumption_match.py`, `developer_tools/attribute_lineage.py`, `developer_tools/requirement_trace.py`, `developer_tools/typed_values.py`, `foundations/contracts.py`, `foundations/proportions.py`, `memory/context_projection.py`, `tools/artifacts.py`, `tools/decision_declaration.py`, `tools/requirement_proposal.py`, `tools/requirement_support.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** An agent declares the assumptions it knows it made, and a declaration is self-report. This module takes a second account from outside: a panel of extractors reads what the run wrote and lists the choices it sees that the request does not state. `RuleExtractor` is deterministic and finds URLs, email addresses, dates and quoted strings (and, if asked, numbers) in the output that appear in neither the request nor anything the agent was given; `ModelExtractor` wraps a model the host supplies as a function from a prompt to text and parses its answer strictly. `run_panel` groups what they found, `audit_assumptions` compares the groups with the declared assumptions, and `audit_run` does both for a run. The share of the panel's consensus choices (found by at least `consensus` extractors) that the agent declared is a recall with a Wilson interval, and each undeclared choice is listed with its atom and, when that atom claims to serve a requirement, which one. `proposals_from_audit` turns them into open questions for the next catalog and `rework_plan` says what to redo if a person rejects a declared assumption. `nailong-agent-sdk-dev audit-assumptions` and `rework-plan` run them.

**Algorithms & invariants.** A choice is covered when a declared assumption contains its literal, or shares at least `threshold` of the words of the shorter side with it (counting the alternatives and the consequence). Candidates group when they share a literal, or their key words (the literal's, for a literal candidate) overlap by 0.6 of the shorter side, or by 0.4 when they sit in the same atom. Nothing decides that a candidate is a real assumption: a value the agent computed from its inputs also appears in none, and a model can invent one, so the result is a list for a person; the audit says what it did not examine. The journal's tool results count as given unless `with_journal` is off. `rework_plan` cuts before the earliest call that wrote an artifact the assumption's atoms are in and runs nothing; a decision-declared assumption names no artifact, so it has no cut.

**Typed values, given text and independence.** The deterministic extractor compares values by what they are, not how they are written, and with numbers on it also drops a number that follows from the given ones (see `typed_values.py`). The text of each requirement of the run's frozen catalog that came from acceptance criteria, or that a person approved, counts as given, since it states what was asked; one a model proposed and nobody approved does not, and `--without-catalog` turns it off. A consensus counts independent families of extractor, not extractors: two models that are one underlying model, or that raise the same false alarms (`estimate_families`, from runs of tasks that state everything), are one voice. A merge of two extractors needs at least `min_findings` groups between them, so two with too little evidence stay apart and count as independent. Candidates group by canonical value when both have one.

**Layered matching and clustering.** Comparison is by `assumption_match.py`: findings group as connected sets, so the groups do not depend on the order of the extractors; a declaration covers a finding by its value, then by naming the slot with a lower bar on shared words, then by shared words, and one that names the slot but states another value of the same kind is a conflict, listed in `conflicts` and on the finding, and does not cover it. `thresholds` replaces the single `threshold`, and the digest of the calibration that produced them is reported.

**Contents**

- `AUDIT_SCHEMA_VERSION` is `agent-sdk-assumption-audit-v1`.
- **class `DeclaredAssumption`** *(pydantic model; bases: StrictModel)* - A declared assumption from either declaration tool: id, the question it resolves, text, alternatives, consequence, where it came from, the artifact or decision and the atoms that cite it. · *Instantiated by:* `developer_tools/assumption_audit.py::declared_assumptions`
  - fields: `id`, `resolves`, `text`, `alternatives`, `consequence`, `source`, `artifact_id`, `decision_id`, `atoms`
- `declared_assumptions(run_root: Path, run_id: str | None=None) -> list[DeclaredAssumption]` - The assumptions declared in a run root's tool-result journal, reading only.
- **class `Candidate`** *(pydantic model; bases: StrictModel)* - A choice one extractor says the output makes that the request does not state: the statement, the extractor, the kind (`literal`, `model`, `structure` or `reasoning`), the atom, the literal, its canonical value, the name it sits under and any alternatives. · *Instantiated by:* `developer_tools/assumption_audit.py::RuleExtractor.extract`, `developer_tools/assumption_audit.py::ModelExtractor.parse`
  - fields: `statement`, `extractor`, `kind`, `atom`, `literal`, `canonical`, `slot`, `alternatives`
- **class `Extractor`** *(Protocol; bases: Protocol)* - Something with a `name` that reads the request, the atoms of the output and the texts the agent was given and returns candidates.
  - `Extractor.extract(self, request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]) -> list[Candidate]` - The candidates.
- **class `RuleExtractor`** *(class)* - Finds values in the output that are in nothing the agent was given, comparing typed values; with numbers on, a number that follows from the given ones in one step is not listed, and one that does after another number was explained is not either. Numbers are off by default. · *Instantiated by:* `developer_tools/cli.py::_audit_assumptions`
  - `RuleExtractor.__init__(self, *, name: str='rules', include_numbers: bool=False, family: str | None=None) -> None` - Names the extractor, sets whether numbers count and the family it belongs to (its own name by default).
  - `RuleExtractor.extract(self, request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]) -> list[Candidate]` - A candidate for each URL, email address, date, quoted string or, with numbers on, number, amount or percentage of an atom that is not among the typed values of the request and the given texts.
  - `RuleExtractor._candidate(self, where: str, value: TypedValue) -> Candidate` - The candidate for one value, its statement naming the kind, the value as written and the name it sits under. · *Called by:* `developer_tools/assumption_audit.py::RuleExtractor.extract`
  - `RuleExtractor._unexplained(numeric: list[tuple[str, TypedValue]], given: Sequence[TypedValue], counts: Sequence[int]) -> list[tuple[str, TypedValue]]` *(staticmethod)* - The numbers no derivation from the given ones explains, after a second pass that adds the numbers the first explained. · *Called by:* `developer_tools/assumption_audit.py::RuleExtractor.extract`
  - `RuleExtractor._unexplained.explained(closure: ValueClosure, value: TypedValue) -> bool` - Whether the closure explains the value within its precision.
- **class `ModelExtractor`** *(class)* - Asks a model, supplied as a function from a prompt to text, for the choices the output makes that the request leaves open. · *Instantiated by:* `developer_tools/cli.py::_audit_assumptions`
  - `ModelExtractor.__init__(self, name: str, ask: Callable[[str], str], *, family: str | None=None) -> None` - Names the extractor, binds the function and sets the family it belongs to (its own name by default).
  - `ModelExtractor.prompt(self, request_text: str, artifacts: Mapping[str, list[Atom]]) -> str` - The prompt: the instruction, the request and up to 200 atoms of 300 characters, each named `path#atom`.
  - `ModelExtractor.extract(self, request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]) -> list[Candidate]` - Asks and parses.
  - `ModelExtractor.parse(self, answer: str) -> list[Candidate]` - Parses a JSON array of `{atom, statement, alternatives}`, with or without a code fence; anything else raises `ValueError` naming the extractor and what is wrong.
- **class `PanelCandidate`** *(pydantic model; bases: StrictModel)* - Candidates from several extractors that say the same thing: the statement, who found it and which families, the atoms, the literal, its canonical value, the name it sits under and the alternatives. · *Instantiated by:* `developer_tools/assumption_audit.py::run_panel`
  - fields: `statement`, `found_by`, `families`, `atoms`, `literal`, `canonical`, `slot`, `alternatives`
  - `PanelCandidate.independent(self) -> int` *(property)* - How many families of extractor found it, so extractors that share a model count once.
- `run_panel(extractors: Sequence[Extractor], request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]=(), families: Mapping[str, str] | None=None, thresholds: MatchThresholds | None=None) -> list[PanelCandidate]` - Runs each extractor and groups what they found, as the connected sets of findings that are the same choice, so the groups do not depend on order; `families` maps an extractor's name to a family and overrides what it declares.
- `_rank(candidate: Candidate) -> tuple[int, str, str, str]` - The sort key that makes a group's statement the same whatever order the findings came in: value findings first, then extractor, atom, statement. · *Called by:* `developer_tools/assumption_audit.py::run_panel`
- `_features(candidate: Candidate) -> Features` - What is compared about a candidate: the words of its literal or statement, its canonical value, atom and slot. · *Called by:* `developer_tools/assumption_audit.py::run_panel`
- `_merge(members: Sequence[tuple[Candidate, str]]) -> PanelCandidate` - One group from the candidates of a set, with sorted extractors, families, atoms and alternatives. · *Called by:* `developer_tools/assumption_audit.py::run_panel`
- **class `UndeclaredAssumption`** *(pydantic model; bases: StrictModel)* - A panel group no declaration covers: its statement, who found it, how many independent families found it, whether it is a consensus, its atoms, literal, the name it sits under, alternatives and the requirements its atoms claim to serve. · *Instantiated by:* `developer_tools/assumption_audit.py::audit_assumptions`
  - fields: `statement`, `found_by`, `independent`, `consensus`, `atoms`, `literal`, `slot`, `alternatives`, `claimed_requirements`, `conflicts_with`
- **class `Conflict`** *(pydantic model; bases: StrictModel)* - A declaration that names the slot a finding sits in but states a different value: the declaration, the slot, the value found, the values it states and the statement. · *Instantiated by:* `developer_tools/assumption_audit.py::audit_assumptions`
  - fields: `assumption_id`, `slot`, `found_value`, `declared_values`, `statement`
- **class `AssumptionAudit`** *(pydantic model; bases: StrictModel)* - The comparison: counts of declared assumptions, groups and consensus groups, how many consensus groups were declared, the agent's recall with its interval, the undeclared groups (consensus first, up to 100), the declared assumptions no extractor found, what was not examined and a summary. · *Instantiated by:* `developer_tools/assumption_audit.py::audit_assumptions`
  - fields: `schema_version`, `run_id`, `extractors`, `families`, `declared`, `groups`, `consensus_groups`, `consensus_covered`, `agent_recall`, `recall_low`, `recall_high`, `undeclared`, `undeclared_omitted`, `conflicts`, `calibration_sha256`, `declared_not_found`, `not_examined`, `summary`
- `audit_assumptions(declared: Sequence[DeclaredAssumption], groups: Sequence[PanelCandidate], *, extractors: Sequence[str], support: Mapping[str, list[str]] | None=None, requirement_ids: Collection[str]=(), consensus: int=2, threshold: float=0.5, run_id: str | None=None, families: Mapping[str, str] | None=None, thresholds: MatchThresholds | None=None, calibration_sha256: str | None=None) -> AssumptionAudit` - Compares the panel's groups with the declared assumptions; a consensus below 1 or a threshold outside (0, 1] raises `ValueError`.
- `_body(declared: DeclaredAssumption) -> str` - A declaration's text, alternatives and consequence as one text to compare. · *Called by:* `developer_tools/assumption_audit.py::audit_assumptions`
- `_group_features(group: PanelCandidate) -> Features` - What is compared about a group. · *Called by:* `developer_tools/assumption_audit.py::audit_assumptions`
- `_audit_summary(declared: int, groups: int, consensus: int, covered: int, uncovered: list[UndeclaredAssumption]) -> str` - One sentence of the result.
- `audit_run(run_root: Path, workspace: Path, run_id: str, extractors: Sequence[Extractor], *, request_text: str, given: Sequence[str]=(), requirement_ids: Collection[str]=(), consensus: int=2, threshold: float=0.5, with_journal: bool=True, with_catalog: bool=True, families: Mapping[str, str] | None=None, thresholds: MatchThresholds | None=None, calibration_sha256: str | None=None) -> AssumptionAudit` - Audits one run: the latest version of each artifact it wrote, segmented into atoms, against its declarations; the support each atom claimed comes from the declarations.
- `proposals_from_audit(audit: AssumptionAudit, *, consensus_only: bool=True) -> list[ProposedItem]` - An open question for each undeclared choice, asking whether it is a requirement, a choice to declare or something to remove; sources are `discovered`.
- **class `ReworkPlan`** *(pydantic model; bases: StrictModel)* - What to redo if a person rejects an assumption: whether it was found, its text, the atoms and artifacts that depend on it, the call to cut before, the command that names it and a note. · *Instantiated by:* `developer_tools/assumption_audit.py::rework_plan`
  - fields: `assumption_id`, `found`, `text`, `atoms`, `paths`, `cut_before_call`, `command`, `note`
- `rework_plan(run_root: Path, workspace: Path, run_id: str, assumption_id: str) -> ReworkPlan` - The dependents of a declared assumption and the cut for running the task again with it changed; nothing is run.

- `estimate_families(panels: Sequence[Sequence[PanelCandidate]], *, agreement: float=0.5, min_findings: int=5) -> dict[str, str]` - Groups extractors whose false alarms coincide on tasks that state everything: a pair that together found at least `min_findings` groups and agreed on at least `agreement` of them is one family, and each extractor maps to the smallest name of its family; a limit out of range raises `ValueError`. · *Called by:* `developer_tools/cli.py::_estimate_families`
  - `estimate_families.root(name: str) -> str` - The representative of a name's set, shortening the path as it goes.

---

### `developer_tools/assumption_bench.py` - a benchmark of undeclared assumptions whose answers are known by construction

*217 lines · depends on: `foundations/contracts.py`, `foundations/proportions.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** Scoring assumption detection against a model's own list of assumptions is circular, because the model that wrote the references also scores best against them. Here the references are made, not judged. A task is specified in separate facts, each with the words an assumption about it would use. `build_tasks` leaves one fact out per task: the task cannot be done without the agent choosing that fact for itself, so the choice it makes is an assumption and which one is known. A control task leaves nothing out, so any assumption an extractor reports there is a false alarm. The host runs the agent on each prompt and the extractor panel on its output; `score_bench` reports, with Wilson intervals, how often the agent declared the left-out fact, how often the panel found it and how often the panel raised an alarm on a fully specified task. `nailong-agent-sdk-dev build-assumption-bench` and `score-assumption-bench` run it from files.

**Algorithms & invariants.** A declaration or a finding covers a fact when it contains one of the fact's markers as a whole word, ignoring case, so a paraphrase that avoids every marker is a miss and recall is a lower bound that depends on the markers chosen. Several runs of a task are separate trials. A result for a task the specification did not make is listed, not scored. The facts are the specification author's: recall on them does not say how the panel does on assumptions nobody listed, and a value the agent computed from its inputs is not an assumption even on a control task.

**Contents**

- `BENCH_SCHEMA_VERSION` is `agent-sdk-assumption-bench-v1`.
- **class `SpecFact`** *(pydantic model; bases: StrictModel)* - One fact: an id, the statement that goes in a prompt and the markers. · *Instantiated by:* `developer_tools/assumption_bench.py::BenchSpec`
  - fields: `id`, `statement`, `markers`
  - `SpecFact.markers_are_words(self) -> SpecFact` *(validator)* - Validator: no marker is empty.
- **class `BenchSpec`** *(pydantic model; bases: StrictModel)* - A specification: an id, a preamble and at least two facts with distinct ids. · *Instantiated by:* `developer_tools/cli.py::_build_assumption_bench`
  - fields: `schema_version`, `spec_id`, `preamble`, `facts`
  - `BenchSpec.fact_ids_are_distinct(self) -> BenchSpec` *(validator)* - Validator: fact ids are distinct; the error lists the repeated ones.
- **class `BenchTask`** *(pydantic model; bases: StrictModel)* - One task: its id, the specification, the fact left out (None for the control) and the prompt. · *Instantiated by:* `developer_tools/assumption_bench.py::build_tasks`
  - fields: `task_id`, `spec_id`, `omitted`, `prompt`
- `build_tasks(spec: BenchSpec, *, control: bool=True) -> list[BenchTask]` - One task per fact with that fact left out, and with `control` one with every fact in.
  - `build_tasks.prompt(omit: str | None) -> str` - The preamble and the facts but one, each as a list item.
- **class `TaskResult`** *(pydantic model; bases: StrictModel)* - What came back for one run of one task: the texts of the assumptions the agent declared and of the choices the panel found. · *Instantiated by:* `developer_tools/cli.py::_score_assumption_bench`
  - fields: `task_id`, `declared`, `found`
- **class `Rate`** *(pydantic model; bases: StrictModel)* - Hits out of trials with a Wilson interval; no trials leaves the rate empty. · *Instantiated by:* `developer_tools/assumption_bench.py::Rate.of`
  - fields: `hits`, `trials`, `rate`, `low`, `high`
  - `Rate.of(hits: int, trials: int) -> Rate` *(staticmethod)* - The rate and its interval.
- **class `FactScore`** *(pydantic model; bases: StrictModel)* - How often the agent declared and the panel found one fact. · *Instantiated by:* `developer_tools/assumption_bench.py::score_bench`
  - fields: `fact_id`, `agent_declared`, `panel_found`
- **class `BenchReport`** *(pydantic model; bases: StrictModel)* - The agent's and the panel's recall on the left-out facts, the panel's false-alarm rate and the agent's declarations on the control, each fact's scores, the unknown tasks, what was not examined and a summary. · *Instantiated by:* `developer_tools/assumption_bench.py::score_bench`
  - fields: `schema_version`, `spec_id`, `ablated_runs`, `agent_recall`, `panel_recall`, `control_runs`, `panel_false_alarm`, `agent_declared_on_control`, `by_fact`, `unknown_tasks`, `not_examined`, `summary`
- `covers(fact: SpecFact, texts: Sequence[str]) -> bool` - Whether any text contains one of the fact's markers as a whole word, ignoring case.
- `score_bench(spec: BenchSpec, results: Sequence[TaskResult]) -> BenchReport` - Scores runs of the tasks `build_tasks` made.
- `_summary(ablated: int, declared: int, found: int, control: int, alarms: int) -> str` - One or two sentences of the result.

---

### `developer_tools/assumption_extractors.py` - two more extractors for the assumption audit: the shape of the output and the agent's own reasoning

*145 lines · depends on: `developer_tools/assumption_audit.py`, `developer_tools/assumption_match.py`, `developer_tools/reasoning_trace.py`, `developer_tools/typed_values.py`, `tools/requirement_support.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** The value extractor sees what is written. These two see what is added and what was weighed. `StructuralExtractor` lists a field, column or key of the output that neither the request nor anything the agent was given mentions, since the shape of an answer is a choice. `ReasoningCueExtractor` lists sentences of the agent's recorded reasoning that say it is assuming, defaulting, guessing or that the request does not say. `audit-assumptions --structure` and `--reasoning` add them to the panel.

**Algorithms & invariants.** A name is a finding when no word of it, and no word or typed value of anything it holds, is in the request or the given texts; one finding is made for each name in each artifact and says how many more atoms carry it, so a column of a hundred rows is one choice. A name with no word of three characters (an array index) is not examined. A generic name that nobody would write down still appears, so these are candidates for a person. The reasoning cues are a fixed list of phrases (`I'll assume`, `by default`, `not specified`, `doesn't say`, `unclear`, `arbitrary`, `for simplicity`, `guess`); a sentence is listed once, and a turn whose reasoning was not recorded, was only counted, was pruned or no longer hashes to its name is skipped. The reasoning is the agent's own account, so its family is `agent-reasoning`: it is a different channel from the declarations but not an independent witness of the output.

**Contents**

- `MAX_CUE_CHARS` is `300`.
- **class `StructuralExtractor`** *(class)* - Finds fields and columns the output adds that nothing the agent was given mentions. · *Instantiated by:* `developer_tools/cli.py::_audit_assumptions`
  - `StructuralExtractor.__init__(self, *, name: str='structure', family: str | None=None) -> None` - Names the extractor and its family.
  - `StructuralExtractor.extract(self, request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]) -> list[Candidate]` - A candidate for each name in each artifact that is not in the request or the given texts.
- **class `ReasoningCueExtractor`** *(class)* - Finds sentences of the agent's recorded reasoning where it says it is assuming, defaulting or guessing. · *Instantiated by:* `developer_tools/cli.py::_audit_assumptions`
  - `ReasoningCueExtractor.__init__(self, passages: Sequence[tuple[int, str]], *, name: str='reasoning-cues', family: str='agent-reasoning') -> None` - Takes the turn number and text of each passage.
  - `ReasoningCueExtractor.from_run(cls, run_root: Path, run_id: str, *, name: str='reasoning-cues') -> ReasoningCueExtractor` *(classmethod)* - The extractor over the reasoning a run recorded; turns with none are skipped. · *Called by:* `developer_tools/cli.py::_audit_assumptions`
  - `ReasoningCueExtractor.extract(self, request_text: str, artifacts: Mapping[str, list[Atom]], given: Sequence[str]) -> list[Candidate]` - A candidate for each distinct sentence that holds a cue.

### `developer_tools/assumption_match.py` - how a finding is compared with another finding and with a declaration, in layers

*186 lines · depends on: `foundations/contracts.py`, `developer_tools/typed_values.py` · used by: `developer_tools/assumption_audit.py`, `developer_tools/matcher_calibration.py`, `developer_tools/__init__.py` · re-exported from `developer_tools`*

**Role in the workflow.** The audit compares findings with each other (to group what several extractors say) and with declarations (to see what is covered). This module holds that comparison as functions of plain values, so it can be fitted and tested apart from the audit. A finding is a `Features`: its key words, the canonical value it states if any, the atom and the slot it sits in.

**Algorithms & invariants.** *Words* are lower-case, three characters or more, not stop words, with a common ending removed (`regions` and `region` match). Overlap is the share of the shorter side's words found in the other. *Grouping:* two findings are the same choice when they state one canonical value (whatever their atoms), never when they state two values or sit in two atoms, and otherwise when their overlap reaches `same_atom` (one atom) or `cross_atom` (an atom unknown). `cluster` joins every pair with a similarity above 0 and returns the connected sets, so the groups do not depend on the order the findings arrive in; the cost is that a chain of pairs can join two findings that are not alike. *Covering,* `judge`, in this order: the value (the literal is in the declaration, or it states the same canonical value) covers; a declaration that names the slot and states other values of the finding's kind conflicts, and is reported instead of covering; a declaration that names the slot covers at the lower `slot_aligned` overlap; any declaration covers at `coverage`. A conflict is a declaration about the same slot with a different value of the same kind, which may be a value about something else. There is no semantic similarity: a paraphrase with no shared word is a miss.

**Contents**

- **class `MatchThresholds`** *(pydantic model; bases: StrictModel)* - The shares of words two texts must share, by the evidence available: grouping in one atom, grouping across atoms, covering, and covering when the slot is named. · *Instantiated by:* `developer_tools/matcher_calibration.py::calibrate_matcher`
  - fields: `same_atom`, `cross_atom`, `coverage`, `slot_aligned`
- **class `Coverage`** *(enum; bases: StrEnum)* - What a declaration does with a finding: covered, conflict or none.
  - members: `COVERED`, `CONFLICT`, `NONE`
- **class `Layer`** *(enum; bases: StrEnum)* - Which comparison decided: the value, the slot with a lower bar, the words alone or none.
  - members: `VALUE`, `SLOT`, `WORDS`, `NONE`
- **class `Verdict`** *(pydantic model; bases: StrictModel)* - Whether a declaration covers a finding, by which comparison, and the values it states instead on a conflict. · *Instantiated by:* `developer_tools/assumption_match.py::judge`
  - fields: `coverage`, `layer`, `declared_values`
- **class `Features`** *(dataclass)* - What is compared about one finding: its key words, canonical value, atom, slot and literal. · *Instantiated by:* `developer_tools/assumption_audit.py::_features`, `developer_tools/assumption_audit.py::_group_features`
- `stem(word: str) -> str` - The word without a common ending (`ing`, `ed`, `es`, `s`, `ly`) when three characters remain. · *Called by:* `developer_tools/assumption_match.py::tokens`
- `tokens(text: str) -> frozenset[str]` - The stemmed lower-case words of three or more characters that are not stop words. · *Called by:* `developer_tools/assumption_audit.py::_features`
- `containment(first: frozenset[str] | set[str], second: frozenset[str] | set[str]) -> float` - The shared words as a share of the smaller set; 0 when either is empty. · *Called by:* `developer_tools/assumption_match.py::similarity`
- `similarity(first: Features, second: Features, thresholds: MatchThresholds) -> float` - How alike two findings are, 0 when they are not the same choice. · *Called by:* `developer_tools/assumption_match.py::cluster`
- `cluster(features: Sequence[Features], thresholds: MatchThresholds) -> list[list[int]]` - The indices of findings that are the same choice, as connected sets, independent of order. · *Called by:* `developer_tools/assumption_audit.py::run_panel`
  - `cluster.root(index: int) -> int` - The representative of an index's set, shortening the path as it goes.
- `judge(body: str, finding: Features, thresholds: MatchThresholds) -> Verdict` - Whether the text of a declaration covers a finding, conflicts with it or neither, and by which layer. · *Called by:* `developer_tools/assumption_audit.py::audit_assumptions`

### `developer_tools/attribute_defect.py` - which write of an artifact introduced a defect, and which agent made it

*286 lines · depends on: `foundations/contracts.py`, `foundations/suffix_search.py`, `tools/artifacts.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** Answers 'which agent introduced this defect into this file?' for an artifact written through `ArtifactStore`. `attribute_defect(run_root, relative_path, is_defective)` reads the ordered write history of the path, evaluates the caller's check on the content of as few versions as it needs (`find_suffix_start`: the newest, then 1, 2, 4, ... back, then bisection) and names the first defective version of the unbroken defective suffix, the writer recorded with it (agent identity, agent run, role, node, task, run, tool, call id, iteration), the last clean version and the writers who wrote afterwards. `content_check` builds the four checks the command line offers. Pass the directory the artifacts were written under (a task workspace, or the run root of a graph run), not its parent.

**Contents**

- **class `DefectWriter`** *(pydantic model; bases: StrictModel)* - One write of an artifact and, as far as the write recorded it, who made it: the version's place in the path's history and in the store, occurrence id, time, hash and the agent identity, agent run, role, node, run, task, tool, call id and iteration of the manifest (None for what a write did not record). · *Instantiated by:* `developer_tools/attribute_defect.py::_writer`
  - fields: `sequence`, `write_sequence`, `occurrence_id`, `written_at_utc`, `sha256`, `agent_identity`, `agent_run_id`, `role`, `node_id`, `run_id`, `task_id`, `tool`, `tool_call_id`, `iteration`
- **class `VersionVerdict`** *(pydantic model; bases: StrictModel)* - The check's verdict on one version it evaluated. · *Instantiated by:* `developer_tools/attribute_defect.py::attribute_defect`
  - fields: `sequence`, `sha256`, `defective`
- **class `DefectAttribution`** *(pydantic model; bases: StrictModel)* - Where in the history of one path a defect began and who wrote that version: the number of versions, `ok` (the newest version passes), the check's description, the strategy, the evaluations (at most 64 listed), `proven` (whether the probes made prove the boundary), `born_defective`, the writer of the first defective version, the last clean version, the writers after it (at most 20) and one summary sentence. · *Instantiated by:* `developer_tools/attribute_defect.py::attribute_defect`
  - fields: `schema_version`, `relative_path`, `versions`, `ok`, `check`, `strategy`, `evaluations`, `proven`, `probes`, `born_defective`, `introduced_by`, `last_clean`, `later_writers`, `later_writers_omitted`, `summary`
- `attribute_defect(run_root: Path, relative_path: str, is_defective: DefectCheck, *, strategy: SuffixStrategy | str=SuffixStrategy.GALLOP, check: str='custom check')...` - Requires a directory that holds `.agent-artifacts` (otherwise a `ValueError` naming it and the directories under it that do) and a path with recorded writes (otherwise one listing the paths that have). Reads the history through a read-only `ArtifactStore`, evaluates the caller's check on the stored bytes of as few versions as `find_suffix_start` needs, memoised by content hash so identical content is judged once, and returns the first defective version of the unbroken defective suffix with its writer, the last clean version and the later writers. `strategy` is `gallop`, `scan` or `confirmed`; the result's `proven` says whether the probes made prove the boundary (`gallop` alone assumes the defect persists to the newest version, `confirmed` and `scan` do not); anything else raises naming the allowed values. · *Called by:* `developer_tools/cli.py::_attribute_defect`
  - `attribute_defect.defective(index: int) -> bool` - The memoised verdict for one version index: the check runs on `read_bytes` of the version's hash and its result is kept per hash. · *Called by:* `developer_tools/attribute_defect.py::attribute_defect`
- `content_check(*, contains: str | None=None, lacks: str | None=None, matches: str | None=None, sha256: str | None=None) -> tuple[DefectCheck, str]` - Builds one of the checks the command line offers: `contains`, `lacks`, `matches` (a regular expression searched in the UTF-8 text, undecodable bytes replaced) or `sha256`, with a sentence describing it. Exactly one must be given (a `ValueError` listing what was given otherwise), and an invalid pattern raises naming it and the `re` error. · *Called by:* `developer_tools/cli.py::_attribute_defect`
- `_artifact_directories(run_root: Path) -> list[str]` - The directories directly under a root, and under `workspaces/`, that hold `.agent-artifacts` (at most 20), to say where the artifacts of a task service are. · *Called by:* `developer_tools/attribute_defect.py::_no_artifacts_message`
- `_no_artifacts_message(run_root: Path) -> str` - `"<dir>" holds no .agent-artifacts directory: pass the directory the artifacts were written under ...` with the candidate directories when there are any. · *Called by:* `developer_tools/attribute_defect.py::attribute_defect`
- `_strategy(value: SuffixStrategy | str) -> SuffixStrategy` - Parses the strategy; an unknown one raises `strategy must be one of [...], got "<value>".` · *Called by:* `developer_tools/attribute_defect.py::attribute_defect`
- `_writer(version: ArtifactVersion) -> DefectWriter` - A `DefectWriter` from a version and its manifest; fields that are not non-empty strings (or, for the iteration, integers) are None. · *Called by:* `developer_tools/attribute_defect.py::_summary`, `developer_tools/attribute_defect.py::attribute_defect`
- `_text(value: Any) -> str | None` - The value when it is a non-empty string, else None. · *Called within this file by:* `developer_tools/attribute_defect.py::_writer`
- `_integer(value: Any) -> int | None` - The value when it is an integer and not a bool, else None. · *Called by:* `developer_tools/attribute_defect.py::_writer`
- `_summary(relative_path: str, count: int, introduced: ArtifactVersion, clean: ArtifactVersion | None, check: str, evaluations: int) -> str` - One sentence: the path has been defective (by which check) since version n of m, written at a time by the agent, node, run, call and iteration known, with the last clean version (or that none exists) and the number of evaluations. · *Called within this file by:* `developer_tools/attribute_defect.py::attribute_defect`

**Algorithms & invariants.** The history is the writes made through `ArtifactStore`; a file changed by anything else leaves no version and cannot be attributed. `gallop` (the default) evaluates O(log d) versions for a defect that persists to the newest version, however long the history, and can report an older introduction if the defect was introduced, fixed and introduced again; `scan` evaluates from the newest back to the first clean version and reports the newest introduction without any assumption. The result lists every version evaluated (at most 64) so the caller can see which. The check runs on the stored, hash-verified bytes of a version, never on the working file. A write whose manifest lacks agent fields (a direct `write_text`, or one made before writes carried them) still yields a version named by its occurrence and time, with None for the writer. Bounded: 20 later writers and 64 evaluations listed.

---

### `developer_tools/attribute_failure.py` - which failure, and which model decision, stopped a run

*390 lines · depends on: `developer_tools/decision_links.py`, `developer_tools/diagnose.py`, `foundations/contracts.py`, `observability/audit_log.py`, `state/graph.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** Answers 'what is responsible for this run stopping?' from the ledgers, read-only. For a graph run, `attribute_graph` applies the structural model the scheduler uses (a node runs only when every hard dependency completed; a failed fan-in parent does not block) and computes, for each node that stopped for its own reason, `responsibility` (1 for its own stop plus, for every node it holds up, 1 divided by the number of independent failures holding that node), `released_alone` (the nodes that would run if only it were repaired), `also_requires` (the other roots that must be repaired for the rest of what it holds) and, for any blocked node, its independent causes and one blocking path. `attribute_failure(run_root, run_id)` adds the model decision behind the failure: for an agent run the turn that issued the failing call, produced the rejected output or reported itself blocked (`decision_links.py`), for a graph run the same for each of the ten most responsible roots whose agent run is in the ledgers. `nailong-agent-sdk-dev attribute-failure [--node ID]` prints the model and exits 1 when `ok` is false.

**Contents**

- **class `RootAttribution`** *(pydantic model; bases: StrictModel)* - A node that stopped a run for its own reason and how much of the stoppage it explains: status, reason, failure code, the graph event that set the status, the agent run behind it, `responsibility` (rounded to six places, at least 1), `blocked_count` (the nodes whose root causes include it), `released_alone` (at most 100 listed, the rest counted), `also_requires` (at most 50) and the decision behind its agent run's failure. · *Instantiated by:* `developer_tools/attribute_failure.py::_root`
  - fields: `node_id`, `status`, `reason`, `failure_code`, `graph_event_sequence`, `agent_run_id`, `responsibility`, `blocked_count`, `released_alone`, `released_alone_omitted`, `also_requires`, `also_requires_omitted`, `agent_terminal_decision`
- **class `BlockedAttribution`** *(pydantic model; bases: StrictModel)* - A node held up by a dependency: its independent causes (at most 50 listed) and the first 20 nodes of one path from a root to it (`path_length` is the full length). · *Instantiated by:* `developer_tools/attribute_failure.py::_blocked`
  - fields: `node_id`, `root_causes`, `root_causes_omitted`, `path`, `path_length`
- **class `GraphAttribution`** *(pydantic model; bases: StrictModel)* - The graph half: node, root and blocked counts, the total responsibility, the roots ranked by responsibility (at most 50), at most 50 blocked nodes (or the one asked for) and the blocked nodes with no recorded cause. · *Instantiated by:* `developer_tools/attribute_failure.py::attribute_graph`
  - fields: `node_count`, `root_count`, `blocked_count`, `total_responsibility`, `roots`, `roots_omitted`, `blocked`, `blocked_omitted`, `blocked_without_root`
- **class `FailureAttribution`** *(pydantic model; bases: StrictModel)* - The answer: `verdict` and `ok` as in the diagnosis, one `summary`, whether the evidence is intact, the terminal finding and the first error with the model decision behind each (agent runs), the graph attribution (graph runs) and the reason a graph record could not be read. · *Instantiated by:* `developer_tools/attribute_failure.py::attribute_failure`
  - fields: `schema_version`, `run_id`, `verdict`, `ok`, `summary`, `evidence_intact`, `terminal`, `terminal_decision`, `first_error`, `first_error_decision`, `graph`, `graph_record_error`
- `attribute_failure(run_root: Path, run_id: str, *, node_id: str | None=None) -> FailureAttribution` - Opens the ledgers once (`open_ledgers`), diagnoses (`diagnose_open`) and then, for a graph run, ranks the roots with `attribute_graph` and links the ten most responsible to the decisions behind their agent runs; for an agent run, links its terminal finding and its first error. `node_id` asks why one dependency-blocked node is blocked; naming a node of a run without a readable graph record raises a `ValueError` saying so. Writes nothing. · *Called by:* `developer_tools/cli.py::_attribute_failure`
- `attribute_graph(graph: StateGraph, *, node_id: str | None=None) -> GraphAttribution` - Attributes an in-memory graph in time linear in nodes plus edges plus the size of the root sets: one `root_cause_sets()` walk, one pass over the distinct sets for responsibilities, hold counts and `released_alone`, and `also_requires` only for the roots listed. A `node_id` that is not in the graph or not blocked by a dependency raises a `ValueError` listing the nodes that are. · *Called by:* `developer_tools/attribute_failure.py::attribute_failure`
- **class `_Tally`** *(dataclass)* - Per-root results of one pass: responsibility, nodes held up, nodes released alone and the distinct root sets with how many nodes share each. · *Instantiated by:* `developer_tools/attribute_failure.py::_tally`
  - fields: `weights`, `held`, `alone`, `shares`
- `_tally(roots: Iterable[str], sets: Mapping[str, frozenset[str]]) -> _Tally` - Counts nodes by identical root set (the sets are shared objects, so each distinct set is visited once): every member gains `count / len(set)` responsibility and `count` held nodes, and a set of one also records its nodes as released by that root alone. Responsibility starts at 1 for the root's own stop and is rounded at the end. · *Called by:* `developer_tools/attribute_failure.py::attribute_graph`
- `_partners(shares: Iterable[frozenset[str]], listed: Iterable[str]) -> dict[str, set[str]]` - For the listed roots only, the union of every multi-member root set containing them, minus themselves; per set it intersects with the listed roots, which costs the smaller of the two. · *Called by:* `developer_tools/attribute_failure.py::attribute_graph`
- `_stop_sequences(graph: StateGraph, roots: Iterable[str]) -> dict[str, int]` - The sequence of the last graph event that gave each root its current status. · *Called by:* `developer_tools/attribute_failure.py::attribute_graph`
- `_root(graph: StateGraph, node_id: str, tally: _Tally, partners: set[str], sequence: int | None) -> RootAttribution` - One `RootAttribution` from the node's result, the tally and its partners, with the lists capped and the omissions counted. · *Called by:* `developer_tools/attribute_failure.py::attribute_graph`
- `_blocked(graph: StateGraph, node_id: str, caused_by: frozenset[str]) -> BlockedAttribution` - One `BlockedAttribution`: the sorted root causes (capped) and the blocking path (capped), with their full sizes. · *Called by:* `developer_tools/attribute_failure.py::attribute_graph`
- `_require_blocked(graph: StateGraph, sets: Mapping[str, frozenset[str]], node_id: str) -> None` - Raises `Node "<id>" is not in the graph; nodes: [...]` or `Node "<id>" is not blocked by a dependency (status <status>); only dependency-blocked nodes have root causes: [...]`. · *Called by:* `developer_tools/attribute_failure.py::attribute_graph`
- `_agent_decisions(audit: AuditTranscriptStore | None, run_id: str, run_findings: list[DiagnosisFinding], terminal: DiagnosisFinding | None, first_error: DiagnosisFi...` - Links the terminal finding and the first error of an agent run, once when they are the same finding. · *Called by:* `developer_tools/attribute_failure.py::attribute_failure`
- `_linked(ledgers: OpenLedgers, attribution: GraphAttribution) -> GraphAttribution` - Fills `agent_terminal_decision` of every root that has an agent run: the first ten (the roots are ranked) are read from the ledgers, the rest get a note saying only ten are linked. · *Called by:* `developer_tools/attribute_failure.py::attribute_failure`
- `_root_decision(ledgers: OpenLedgers, agent_run_id: str) -> DecisionRef` - Scans the agent run's telemetry and links its terminal finding; notes the absence of a telemetry database or of a terminal event instead. · *Called by:* `developer_tools/attribute_failure.py::_linked`
- `_summary(run_id: str, verdict: Verdict, terminal: DiagnosisFinding | None, terminal_decision: DecisionRef | None, first_error: DiagnosisFinding | None, fir...` - One bounded sentence: an unverified-evidence warning when the chains are not intact, the unreadable-record error, then the graph sentence, or for an agent run the terminal finding (the verdict alone when nothing ended the run) and, when it differs, the first error, each followed by the model turn behind it. · *Called within this file by:* `developer_tools/attribute_failure.py::attribute_failure`
- `_finding_sentence(run_id: str, verdict: Verdict, finding: DiagnosisFinding, decision: DecisionRef | None) -> str` - `Run "<id>" <verdict> at iteration <n> (<CODE>): <message>` followed by the decision sentence. · *Called by:* `developer_tools/attribute_failure.py::_summary`
- `_error_sentence(finding: DiagnosisFinding, decision: DecisionRef | None) -> str` - `The first error[, at iteration <n>][ (<CODE>)]: <message>` followed by the decision sentence. · *Called by:* `developer_tools/attribute_failure.py::_summary`
- `_graph_sentence(run_id: str, verdict: Verdict, graph: GraphAttribution) -> str` - The most responsible node with its share of the total, status, code and reason, how many nodes it holds up and releases alone, how many other nodes stopped independently and, when linked, the model turn behind its agent run. · *Called within this file by:* `developer_tools/attribute_failure.py::_summary`

**Algorithms & invariants.** Scope: this is structural attribution over the declared dependency model, not statistical causal inference. The scheduler's rules are the structural equations, a repair is an exact intervention (`StateGraph.released_by`, checked against re-executing 120 random graphs with the repaired nodes completed) and `responsibility` is its Shapley value (checked by enumerating every coalition on 120 random graphs), which equals the Chockler-Halpern degree of responsibility for a node that fails if any of its causes fails. It says nothing about why a model chose an action and does not replay a run with a different decision. Invariant: the responsibilities add up to the number of roots plus the number of dependency-blocked nodes, each blocked node being shared out whole between its causes. A node held up by two failures is in neither's `released_alone` and in both `also_requires`. Roots are ranked by responsibility, then by when they stopped, then by id. Cost is linear in nodes plus edges plus the size of the root sets: about 0.12 s for 5,000 nodes with 4,700 blocked and 100 roots, 30 ms for 2,000 nodes with 3,600 explicit edges. Bounded: 50 roots, 50 blocked nodes, 100 released and 50 co-required nodes per root, 20 path nodes and ten roots linked to decisions, each with the count left out.

---

### `developer_tools/attribute_lineage.py` - trace a failing run back through what it read to the write or the retrieval that began it

*329 lines · depends on: `developer_tools/attribute_defect.py`, `developer_tools/decision_links.py`, `foundations/contracts.py`, `foundations/hashing.py`, `foundations/text.py`, `memory/context_projection.py`, `observability/audit_log.py`, `tools/artifacts.py` · used by: no other module (entry point or re-exported only) · not re-exported at the package root*

**Role in the workflow.** The other attribution tools say where a failure became visible: a rejected result, a stopped node, one named path. This one follows data. From the journal of a run it recovers what the run retrieved, asks two caller-supplied checks which of them are defective, and follows every defective one (`lineage_walk.py`); the main path starts at the first: an artifact version to its writer and then to that writer's own retrievals; a stored result fetched again with `get_tool_result` to the run that recorded it; a command output, a fetched page or a search to the call that retrieved it, where the trace ends because that data comes from outside the SDK's records. It ends the same way at a write whose run read nothing defective (the defect began in that run's own decision), at identical content written twice (reported as ambiguous), at a writer with no run id and at `max_depth`. An answer of another agent is followed into the run that gave it. Only inputs that arrived before the write in question count. Any tool's result can be an input, so a tool the SDK does not know is reported and not skipped, and inputs nothing checked leave `origin_settled` false. Its records are read by `lineage_records.py`.

**Algorithms & invariants.** Everything reported is *observed* (it is in the journal: this run called this tool at this position and got this result) or *inferred* (a hint produced only on request). The relation between a retrieval and a later write of the same run is `precedes`, observed, with `causal=false`: the records show the order and not what the model used. With `infer_verbatim=True` a write whose text contains, as an exact match, a line of at least `min_verbatim_chars` characters of the retrieved text also gets a `verbatim-containment` relation, `inferred`, `causal=false`; a near-copy gets none. Nothing is concluded from similarity. A read is matched to artifact versions by artifact id (`read_artifact`, `grep_artifact`, `diff_declared_artifacts`) or, for `read_file`, by the versions of the path whose lines equal the window returned; it is defective only when every candidate version fails `is_defective`. A retrieval is a process output when the tool is `run_registered_command` or its result has the shape of a `ProcessExecutionRecord`. Data that reached the run by any other path (a shell command that wrote a file, `grep` or `glob` over the workspace) is not an input here, and a summary says so: "only the inputs the journal recorded were checked".

**Contents**

- **class `LineageAttribution`** *(pydantic model; bases: StrictModel)* - The hops of the main path, the kind of origin, the run it belongs to (`origin_run_id`), the writer or input at which the trace ended, the model turn behind it when the audit ledger links it, whether everything that run received was checked (`origin_settled`), every further origin (`other_origins`, with `other_origins_truncated` when a run has more defective inputs than the trace follows), the relations between that input and the run's later writes, the reason the trace ended and a summary. · *Instantiated by:* `developer_tools/attribute_lineage.py::attribute_lineage`
  - fields: `schema_version`, `run_id`, `ok`, `hops`, `origin_kind`, `origin_run_id`, `origin_settled`, `origin`, `origin_input`, `origin_decision`, `relations`, `origin_reason`, `other_origins`, `other_origins_truncated`, `summary`
- `attribute_lineage(run_root: Path, workspace: Path, run_id: str, is_defective: ContentCheck, *, is_defective_result: ResultCheck | None=None, infer_verbatim: bool=False, min_verbatim_chars: int=DEFAULT_MIN_VERBATIM_CHARS, max_depth: int=DEFAULT_MAX_DEPTH) -> LineageAttribution` - Follows the defective inputs of a run upstream, read-only. Requires a journal under the run root and an artifact store under the workspace (a `ValueError` names the missing directory), `max_depth` and `min_verbatim_chars` of at least 1. Without `is_defective_result` only artifact reads can be defective.
- `collect_inputs(run_root: Path, run_id: str) -> list[InputRef]` - The typed retrievals a run made, in the order they ran, none of them checked.
- `_relations(entries: list[_Entry], ref: InputRef, infer_verbatim: bool, min_chars: int) -> list[FlowRelation]` - The `precedes` relation to each later write of the run, and with `infer_verbatim` the exact-containment relations.
- `_written_text(entry: _Entry) -> str` - The text a write call carried (`content`, `new_text`, `source`).
- `_input_lines(entries: list[_Entry], ref: InputRef, min_chars: int) -> list[str]` - The distinct stripped lines of at least `min_chars` characters among the strings of the retrieved output.
- `_collect_strings(value: Any, into: list[str]) -> None` - Every string leaf of a nested value.
- `call_decision(run_root: Path, run_id: str | None, call_id: str | None, tool: str | None) -> DecisionRef | None` - Links a call to the model turn that issued it, or `None` when the call recorded no run or call id.
- `_summary(run_id: str, ok: bool, hops: list[LineageHop], origin_kind: OriginKind, origin: DefectWriter | None, origin_input: InputRef | None, decision: DecisionRef | None, reason: str) -> str` - One sentence naming the first defective input, the hops and where the trace ended.

---

### `developer_tools/attribute_result.py` - which tool result of an agent run first failed the caller's check, and which model turn asked for it

*207 lines · depends on: `developer_tools/decision_links.py`, `foundations/contracts.py`, `foundations/hashing.py`, `memory/context_projection.py`, `observability/audit_log.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** Answers 'which tool result first went wrong, and which decision asked for it?' for a result the run itself did not flag as an error: a tool that reported success with a corrupted payload. `attribute_result_defect(run_root, run_id, is_defective)` reads the run's tool-result journal in the order the results were produced, evaluates the caller's check `(tool, arguments, result) -> bool` on each until one is rejected, and names that result, its call id and the model turn in the audit ledger that issued the call (`link_call`). It is the counterpart of `attribute_defect`, which finds the write that introduced a defect into a file: together they cover a defect that enters through a tool result and one that enters through a write. `result_check` builds the three checks the command line offers (`--contains`, `--lacks`, `--matches`, each applied to the result's canonical JSON). Pass the run root of the service that ran the agent and the id of the agent run, not a graph run id.

**Contents**

- **class `DefectiveResult`** *(pydantic model; bases: StrictModel)* - One journaled tool result the check rejected: its 1-based `position` among the run's results, the journal `handle_id`, the tool, the call id, the result's status and the `DecisionRef` of the model turn that issued the call. · *Instantiated by:* `developer_tools/attribute_result.py::_found`
  - fields: `position`, `handle_id`, `tool`, `tool_call_id`, `status`, `decision`
- **class `ResultAttribution`** *(pydantic model; bases: StrictModel)* - The answer: the run id, the number of journaled results, how many the tool filter kept, how many the check evaluated, `ok` (no result was rejected), the check's description, the tool filter, the first rejected result and one summary sentence. · *Instantiated by:* `developer_tools/attribute_result.py::_found`, `developer_tools/attribute_result.py::attribute_result_defect`
  - fields: `schema_version`, `run_id`, `results`, `scanned`, `evaluations`, `ok`, `check`, `tool_filter`, `first_defective`, `summary`
- **class `_Journaled`** *(dataclass)* - One journal record read for the scan: position, handle id, tool name, call id, the call's arguments and the result object. · *Instantiated by:* `developer_tools/attribute_result.py::_journaled`
  - fields: `position`, `handle_id`, `tool`, `tool_call_id`, `arguments`, `result`
- `attribute_result_defect(run_root: Path, run_id: str, is_defective: ResultCheck, *, tool: str | None=None, check: str='custom check') -> ResultAttribution` - Requires a directory (a `ValueError` naming it otherwise) that holds `.agent-tool-results` (otherwise a `ValueError` naming it), a run with journaled results (otherwise `No tool result of run "<id>" is journaled under "<root>".`) and, with `tool`, at least one result of that tool (otherwise a `ValueError` listing the tools the run journaled, at most 20). Reads the run's handles in journal order, evaluates the check on each kept result until one is rejected and stops there; the audit ledger is opened read-only, when the run root has one, to tie the call to its model turn. Writes nothing. · *Called by:* `developer_tools/cli.py::_attribute_result`
- `result_check(*, contains: str | None=None, lacks: str | None=None, matches: str | None=None) -> tuple[ResultCheck, str]` - Builds one of the checks the command line offers, applied to the canonical JSON of the result object, with a sentence describing it. Exactly one must be given (a `ValueError` listing what was given otherwise) and an invalid pattern raises naming it and the `re` error. · *Called by:* `developer_tools/cli.py::_attribute_result`
- `_journaled(record: dict[str, Any], handle_id: str, position: int) -> _Journaled` - A `_Journaled` from a journal record; a record without a call object and a result object raises `Journal record "<handle>" holds no call and result objects, got [<keys>].` Arguments that are not an object become an empty one. · *Called by:* `developer_tools/attribute_result.py::attribute_result_defect`
- `_found(run_root: Path, run_id: str, records: list[_Journaled], scanned: list[_Journaled], item: _Journaled, evaluations: int, tool: str | None, check: str) -> ResultAttribution` - The answer for a rejected result: opens the audit ledger read-only when the run root has one, ties the call to its model turn with `link_call`, closes the ledger and writes the summary sentence (the check, the tool and call, the result's position and the decision sentence). · *Called by:* `developer_tools/attribute_result.py::attribute_result_defect`

**Algorithms & invariants.** The scan is linear and stops at the first rejected result, because a deviation in a result is not monotone: a later result can be clean again, so no search over the sequence is sound, and the first rejection is the earliest point the caller's check can name. The journal holds every result a run produced whole, whatever the audit bound cut, so the check sees the result the tool returned, not a preview. The order is the journal's handle order, which is the order the results were recorded. A result a tool reported as failed is checked like any other; the check decides what is defective. When the audit ledger is missing or does not hold the request, the result is still named and its decision is `unlinked` with the reason.

---

### `developer_tools/attribute_root_cause.py` - one ranked answer to where a failed run began

*1312 lines · depends on: `developer_tools/attribute_defect.py`, `developer_tools/attribute_failure.py`, `developer_tools/attribute_lineage.py`, `developer_tools/attribute_result.py`, `developer_tools/decision_links.py`, `developer_tools/decision_records.py`, `developer_tools/requirement_trace.py`, `foundations/contracts.py`, `foundations/suffix_search.py`, `tools/artifacts.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** `attribute_failure`, `attribute_result_defect`, `attribute_defect` and `attribute_lineage` each answer one question about a failed run. `attribute_root_cause(run_root, run_id, ...)` runs the ones the caller supplies checks for and returns one list of candidates, ranked, with the earliest supported origin as `primary` or the statement that none can be named. It reads only; nothing is replayed.

**Contents**

- **class `CauseKind`** *(StrEnum)* - What a candidate is, from the most upstream to the symptom: `record-inconsistency` (what a tool returned or stored differs from what the artifact store holds), `upstream-origin` (the earliest write or input a data trace reaches), `defective-write` (the write that introduced a bad artifact), `defective-result` (the first tool result a check rejects), `node-failure` (a graph node that stopped for its own reason), `first-error` and `run-terminal` (the first error and the event that ended a single agent run). Three kinds come from the output gates and approvals when asked for: `verification-rejected` (a gate rejected the output or could not decide), `reference-deviation` (a gate recorded an input differing from its approved version) `action-refused` (an approval for a tool call was denied, rejected, revoked or expired) and `requirement-violation` (an atom of a write failed a requirement check) and `reference-drift` (one gate, reference origin and version was checked against different bytes in different runs).
- **class `CauseBasis`** *(StrEnum)* - How a candidate was established: `recorded` (stated by the ledgers), `checked-exact` (the caller's check, with a scan or a search whose probes prove the boundary), `checked-assumed` (a search that trusts the defect persists), `unchecked` (a writer listed only because the run read its file; never primary), `traced` (a data trace to one writer or input) or `ambiguous` (several writes could have produced the version read).
- **class `FaultClass`** *(StrEnum; bases: StrEnum)* - What kind of thing went wrong, where the records settle it: `tool-result` (a tool reported or stored something other than what it was given), `agent-decision` (a write the record check compared and found stored exactly as the agent sent it), `reference` (an input differing from its approved version), `memory` (a tool gave back something remembered that already fails the check) or `unclassified`. A stop, a first error or a write nobody compared is `unclassified`.
  - members: `TOOL_RESULT`, `AGENT_DECISION`, `REFERENCE`, `UNCLASSIFIED`
- **class `AuthorizationRef`** *(pydantic model; bases: StrictModel)* - The approval that governed a tool call: its `outcome` (`authorized` or the refusal kind), the approval id, who decided it and in what authority class, whether it was bound to the call's arguments, the `binding` level, `side_effect` and `rule_id` it recorded, whether it was single-use and `unscoped` (a destructive or process call authorized by an approval that was not bound to its exact arguments, which also adds an evidence line to the candidate).
  - fields: `outcome`, `approval_id`, `decided_by`, `decision_authority`, `arguments_bound`, `single_use`, `binding`, `side_effect`, `rule_id`, `required_class`, `required_rule`, `unscoped`
- **class `DelegationRef`** *(pydantic model; bases: StrictModel)* - The delegation behind a worker: the orchestration, the delegator's role, the worker's profile, the capabilities and paths it was given beyond the delegator's grant and who authorized them.
  - fields: `orchestration_id`, `delegator_role`, `profile_id`, `expanded_capability_ids`, `expanded_paths`, `authorized_by`
- **class `RootCauseCandidate`** *(pydantic model; bases: StrictModel)* - One place a failure may have begun: its `rank`, `kind`, `basis`, `subject`, the `run_id` that owns it, one summary sentence, the graph `responsibility` of a node, the `DecisionRef` of the model turn, the `writer` of a write, the retrieved `input` of an external origin, `evidence` lines saying what was examined, and `position`, its 1-based place among that run's journaled calls (set for results, record inconsistencies and writes found in the journal; it orders a retrieval against the write that followed it), its `fault_class` and, when approvals were included, the `authorization` that governed its tool call and, when orchestrations were named, the `delegation` behind the worker that wrote it. · *Instantiated by:* `developer_tools/attribute_root_cause.py::_candidate` For a defective write found with a state gate it also holds `counterfactual` (whether restoring that write alone makes the gate pass), `sufficient_alternatives` (other writes of the same path whose restoration alone does) and `repair_sets` (the minimal sets of paths that pass the gate when restored together).
  - fields: `rank`, `kind`, `basis`, `subject`, `run_id`, `summary`, `responsibility`, `decision`, `decision_origin`, `reasoning_layout`, `writer`, `input`, `evidence`, `position`, `fault_class`, `authorization`, `delegation`, `counterfactual`, `sufficient_alternatives`, `repair_sets`
- **class `RootCauseAnalysis`** *(pydantic model; bases: StrictModel)* - The answer: the run id, the verdict, `ok`, whether the ledgers are `evidence_intact`, the `primary` candidate (or None), `primary_reason` (why it was chosen, or why none was), `causal_confirmed` (always False here: nothing replays a run, so an ordering of recorded facts is never a confirmation), the ranked `candidates` (at most 50, the rest counted in `candidates_omitted`), `not_examined` (every check or source that was not used, with the reason) and one summary sentence. · *Instantiated by:* `developer_tools/attribute_root_cause.py::attribute_root_cause` With a state gate it also carries the `repair_report` and sets `causal_confirmed` only when the primary candidate's own restoration made the gate pass.
  - fields: `schema_version`, `run_id`, `verdict`, `ok`, `evidence_intact`, `primary`, `primary_reason`, `candidates`, `candidates_omitted`, `not_examined`, `summary`, `co_origins`, `earliest`, `causal_confirmed`, `repair_report`
- `attribute_root_cause(run_root: Path, run_id: str, *, workspace: Path | None=None, artifact_checks: Mapping[str, DefectCheck] | None=None, content_check: ContentCheck | None=None, result_check: ResultCheck | None=None, strategy: SuffixStrategy | str=SuffixStrategy.CONFIRMED, max_runs: int=5, assume_fault: bool=False, verify_records: bool=False, related_runs: Sequence[str]=(), trace_unchecked: bool=False, include_verdicts: bool=False, include_approvals: bool=False, requirement_report: RequirementReport | None=None, orchestration_ids: Sequence[str]=()) -> RootCauseAnalysis` - Runs `attribute_failure` first; a completed run with intact ledgers returns `ok` with no candidates unless `assume_fault` says the caller's own check rejected it. The recorded stop becomes candidates (the top `max_runs` graph roots, or the terminal and first-error findings of a single run). `content_check` (with `workspace`) traces bad data upstream from each investigated run, and the runs the trace passes through are added to the runs scanned; `result_check` scans every scanned run's journaled results; each path of `artifact_checks` has its write history searched with `strategy`. `verify_records` (needs `workspace`) compares every journaled `read_artifact` result and `write_draft` call of the scanned runs with the artifact store and names a tool that returned or stored something else, with no defect check; `related_runs` adds runs of the same pipeline to the scan. `trace_unchecked` (needs `workspace`, used when no `content_check` is given) lists the writers of the artifacts the investigated run read, upstream through the runs, as `unchecked` candidates ordered earliest write first; they are never the primary and say that nothing checked the file. A source that cannot be read is listed in `not_examined` with the error. Artifact checks without `workspace` raise `ValueError` naming the argument, and `max_runs` below 1 raises naming the value. · *Called by:* `developer_tools/cli.py::_attribute_root_cause`
- `_record_candidates(run_root: Path, workspace: Path, run_id: str) -> tuple[list[RootCauseCandidate], set[tuple[str, str]]]` - The `record-inconsistency` candidates of one run (basis `recorded`): a `read_artifact` result whose content differs from every stored version of the artifact it names, and a `write_draft` call whose stored file differs from the content in its arguments (the writer is the stored version's). It also returns the calls it compared, so a write can be called an agent decision only when its content was actually checked. Nothing is raised for a run with no journal or no store. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_assess(run_root: Path, workspace: Path, run_id: str, gate: StateGate, repairs: list[StateRepair], not_examined: list[str]) -> StateRepairReport | None` - Replays the restorations found while searching write histories with `assess_state_repairs`; none to try, or a replay that cannot run, is noted under what was not examined. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_with_counterfactuals(candidates: list[RootCauseCandidate], report: StateRepairReport | None) -> list[RootCauseCandidate]` - Marks each defective-write candidate with the result of restoring it alone and the minimal sufficient sets that contain it. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_positioned(run_root: Path, candidates: list[RootCauseCandidate]) -> list[RootCauseCandidate]` - Gives each candidate that has a writer the position of that writer's call in the writer's run journal, so a retrieval can be ordered against the write that followed it. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_depth(item: RootCauseCandidate, candidates: list[RootCauseCandidate]) -> float` - The kind's depth, except that a defective result is ranked just above an upstream origin or defective write of the same run when it is an earlier call in that run's journal: the bad retrieval came first. · *Called by:* `developer_tools/attribute_root_cause.py::_ranked`
- `text_checks(*, contains: str | None=None, lacks: str | None=None, matches: str | None=None, sha256: str | None=None) -> tuple[DefectCheck, ContentCheck, str]` - The text check the command line offers, in the two shapes the searches need (artifact bytes with a version, and path with bytes for the trace) and a sentence describing it. · *Called by:* `developer_tools/cli.py::_attribute_root_cause`
- `_investigated_runs(failure: FailureAttribution, run_id: str, max_runs: int) -> list[str]` - The run ids whose journals are examined: the agent runs of the graph roots (distinct, at most `max_runs`) or the run itself. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_stop_candidates(failure: FailureAttribution, max_runs: int) -> list[RootCauseCandidate]` - The recorded stop as candidates: node failures for a graph run, otherwise the terminal finding and, when different, the first error, each with the model turn it was linked to. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_node_candidate(root: RootAttribution) -> RootCauseCandidate` - A `node-failure` candidate from a graph root: its reason, failure code, how many nodes it holds up, what repairing it alone releases and which other roots would also be needed. · *Called by:* `developer_tools/attribute_root_cause.py::_stop_candidates`
- `_result_candidates(run_root: Path, run_id: str, check: ResultCheck, not_examined: list[str]) -> list[RootCauseCandidate]` - A `defective-result` candidate (basis `checked-exact`: the scan is in production order and stops at the first rejection) or nothing; an unreadable journal is appended to `not_examined`. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_first_with_files(run_root: Path, workspace: Path | None, run_id: str, check: ResultCheck) -> DefectiveResult | None` - The first rejected result whose tool noted the files it read. A mere read of a report has none. · *Called by:* `developer_tools/attribute_root_cause.py::_result_candidates`
- `_file_candidates(run_id: str, item: DefectiveResult | None) -> list[RootCauseCandidate]` - One `defective-write` candidate for each write behind a file that had to change before the same call passed; none when no passing result is there to compare with. · *Called by:* `developer_tools/attribute_root_cause.py::_result_candidates`
- `_file_candidate(run_id: str, item: DefectiveResult, files: FilesBehindResult, suspect: FileBehindResult, writer: DefectWriter, settled: bool) -> RootCauseCandidate` - The candidate itself: basis `traced` when it is the only file that changed and one write made it, else `ambiguous`. · *Called by:* `developer_tools/attribute_root_cause.py::_file_candidates`
- `_write_candidates(workspace: Path, path: str, check: DefectCheck, strategy: SuffixStrategy | str, not_examined: list[str]) -> list[RootCauseCandidate]` - A `defective-write` candidate from `attribute_defect`, `checked-exact` when the probes prove the boundary and `checked-assumed` when they do not; nothing when the latest version is clean; an unreadable history is appended to `not_examined`. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_runs_of(traced: LineageAttribution) -> list[str]` - Every run the trace passed, reached or named, so each is examined as well.
- `_input_subject(ref: InputRef) -> str` - The call that brought an input in, after the remembered items that fail the check when there are any.
- `_other_candidate(run_id: str, item: LineageOrigin) -> RootCauseCandidate` - A further origin as an `upstream-origin` candidate: `traced`, or `ambiguous` when it may only repeat earlier data or names no source.
- `_lineage_candidates(run_root: Path, workspace: Path, run_id: str, content_check: ContentCheck, result_check: ResultCheck | None, not_examined: list[str]) -> list[RootCauseCandidate]` - An `upstream-origin` candidate from `attribute_lineage`: `traced` for one writer or an external input, `ambiguous` when writes by different runs, or by one run at a trace end, could have produced the version a hop read (writes of a single run that the trace passes through do not stop it), nothing when the run read nothing defective; a trace that found a defective input but no origin is appended to `not_examined` with its reason. Inferred relations are quoted in the evidence and never make the candidate causal. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_unchecked_candidates(run_root: Path, workspace: Path, run_id: str, not_examined: list[str]) -> list[RootCauseCandidate]` - With `trace_unchecked`: runs `attribute_lineage` with a check that rejects every artifact, so the trace follows each read to its single writer; every writer that recorded a run and a call becomes an `upstream-origin` candidate of basis `unchecked`, earliest hop first, whose summary says nothing checked the file. A trace that cannot be made is appended to `not_examined`. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_verdict_candidates(run_root: Path, run_id: str) -> list[RootCauseCandidate]` - The `verification-rejected` candidates of one run (basis `recorded`) for every gate verdict that is not a pass, each with its reason, failure code, verdict and the reference it was checked against, plus any `reference-deviation` candidates the verdict names. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_requirement_candidates(report: RequirementReport) -> list[RootCauseCandidate]` - A `requirement-violation` candidate (basis `checked-exact`) for each failed requirement problem of a report that has a writer: a failed predicate, an atom with no support or no declaration, or support naming nothing in the catalog. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_drift_candidates(verdicts: Mapping[str, list[VerificationRecord]]) -> list[RootCauseCandidate]` - A `reference-drift` candidate (basis `recorded`) for each gate, origin and version label whose verdicts, across the examined runs, name more than one reference digest: the reference changed without its version changing. A changed version is not drift. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_delegations(run_root: Path, orchestration_ids: Sequence[str], not_examined: list[str]) -> dict[str, DelegationRecord]` - The delegation records of the named orchestrations by worker identity; an orchestration with none is listed as not examined. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_delegated(candidates: list[RootCauseCandidate], delegations: Mapping[str, DelegationRecord]) -> list[RootCauseCandidate]` - Ties each candidate written by a delegated worker to its delegation and, when the worker held capabilities or paths beyond its delegator's, adds an evidence line naming them and who authorized them. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_verdict_evidence(record: VerificationRecord) -> list[str]` - The evidence lines of a verdict: its telemetry event, the verdict and the reference origin, version and the first 12 characters of its digest. · *Called by:* `developer_tools/attribute_root_cause.py::_verdict_candidates`
- `_deviation_candidates(record: VerificationRecord, gate: str, run_id: str) -> list[RootCauseCandidate]` - A `reference-deviation` candidate for each input a gate recorded as `changed`, `missing` or `outside-root`; an unreadable input is not one, since nothing is known about it. · *Called by:* `developer_tools/attribute_root_cause.py::_verdict_candidates`
- `_refusal_candidates(run_id: str, records: list[ApprovalRecord]) -> list[RootCauseCandidate]` - An `action-refused` candidate for each denied, rejected, revoked or expired approval that names a tool call, carrying the decision. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_decider(record: ApprovalRecord) -> str` - ` by <authority> <identifier>` for an approval that named who decided it, otherwise empty. · *Called by:* `developer_tools/attribute_root_cause.py::_refusal_candidates`
- `_authorization(record: ApprovalRecord) -> AuthorizationRef` - The `AuthorizationRef` of an approval record. · *Called by:* `developer_tools/attribute_root_cause.py::_authorized`
- `_call_of(item: RootCauseCandidate) -> tuple[str, str] | None` - The run and tool call a candidate names, from its writer or its model-turn link, or None. · *Called by:* `developer_tools/attribute_root_cause.py::_authorized`
- `_authorized(candidates: list[RootCauseCandidate], approvals: Mapping[str, list[ApprovalRecord]]) -> list[RootCauseCandidate]` - Ties each candidate that names a tool call to the approval that governed it: a consuming approval first, otherwise a refusal. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_classified(candidates: list[RootCauseCandidate], compared: set[tuple[str, str]]) -> list[RootCauseCandidate]` - Gives every candidate its `fault_class`, knowing which write calls the record check found altered. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_fault_class(item: RootCauseCandidate, altered: set[tuple[str | None, str | None]], compared: set[tuple[str, str]]) -> FaultClass` - A tool result or record inconsistency is a tool-result fault, a deviation is a reference fault, and a write is an agent decision only when the record check compared its stored content with the call's arguments and found them equal; everything else is unclassified. · *Called by:* `developer_tools/attribute_root_cause.py::_classified`
- `_unscoped(record: ApprovalRecord) -> bool` - True for an authorizing approval of a destructive or process call that was not bound to the call's exact arguments, so it also covered other calls of the capability. · *Called by:* `developer_tools/attribute_root_cause.py::_authorization`
- `_candidate(kind: CauseKind, basis: CauseBasis, subject: str, run_id: str | None, summary: str, *, responsibility: float | None=None, decision: DecisionRef | None=None, writer: DefectWriter | None=None, origin_input: InputRef | None=None, evidence: list[str] | None=None, position: int | None=None, authorization: AuthorizationRef | None=None) -> RootCauseCandidate` - Builds a candidate with rank 1 (ranks are assigned after sorting). · *Called by:* `developer_tools/attribute_root_cause.py::_stop_candidates`, `developer_tools/attribute_root_cause.py::_node_candidate`, `developer_tools/attribute_root_cause.py::_result_candidates`, `developer_tools/attribute_root_cause.py::_write_candidates`, `developer_tools/attribute_root_cause.py::_lineage_candidates`
- `_ranked(candidates: list[RootCauseCandidate]) -> list[RootCauseCandidate]` - Sorts by the evidence key, then write time and subject only to make the order stable, and numbers the ranks from 1. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_evidence_key(item: RootCauseCandidate, candidates: list[RootCauseCandidate]) -> tuple[bool, float, float]` - What the evidence says about a candidate: whether its basis is weaker than recorded, checked-exact or traced, its depth, and its negated responsibility. Two candidates with equal keys are equally supported. · *Called by:* `developer_tools/attribute_root_cause.py::_ranked`, `developer_tools/attribute_root_cause.py::_primary`
- `_origin(item: RootCauseCandidate) -> tuple[str, ...]` - The origin a candidate names: its run and call when known, else its run and subject; findings about one call share an origin. · *Called by:* `developer_tools/attribute_root_cause.py::_primary`
- `_primary(ordered: list[RootCauseCandidate], intact: bool | None) -> tuple[RootCauseCandidate | None, str]` - The first candidate when its basis is `recorded`, `checked-exact` or `traced` and no candidate of another origin (another call, or another subject when no call is known) ties it on basis strength, depth and responsibility; a tie names none and lists the tied subjects, because write time and the subject's spelling are not evidence. Otherwise it is with the sentence that it orders facts and does not prove causation (and a note when the ledgers fail their integrity check); otherwise None with the reason, so an `ambiguous` or `checked-assumed` leader is listed for a person to judge and never named. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `_summary(run_id: str, verdict: str, primary: RootCauseCandidate | None, reason: str, count: int) -> str` - One sentence: the verdict, the kind and basis of the primary candidate and how many candidates there are, or that none was named and why. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`

**Algorithms & invariants.** A record inconsistency is ranked above everything, because it is a recorded fact that a tool did not do what it reported, whichever artifact shows the symptom; it needs no definition of a defect and is not a judgement about a model's reasoning. The ranking is a fixed rule, not a score: candidates the evidence supports firmly (recorded, exactly checked, traced) come before the others, then the more upstream kind comes first, so a traced origin outranks the write that introduced the defect, which outranks the first bad result, which outranks the node or event that merely stopped the run. The rule orders facts. It does not prove that the origin caused the stop, because a check the caller supplies says a file is bad, not that the bad file produced this failure, and the analysis says so in `primary_reason`. Nothing is inferred from text similarity; an exact repeat is an inferred hint in the evidence at most. A run whose ledgers fail their integrity check is still analysed and says so.
- `_co_origins(ordered: list[RootCauseCandidate]) -> list[RootCauseCandidate]` - The candidates that tie the top one on evidence but have a different origin, one per origin, when the top candidate rests on a primary basis; an empty list when there is no tie or the top candidate is not primary. The result is what makes an answer say several origins are equally supported rather than naming one.
- `_earliest(ordered: list[RootCauseCandidate]) -> RootCauseCandidate | None` - Among the candidates on a primary basis that have a recorded writer, the one written first (lowest write sequence, then position); None when none has a writer.
- `_linked(run_root: Path, item: RootCauseCandidate, links: dict[tuple[str, str], DecisionRef]) -> RootCauseCandidate` - Adds the model turn that issued a candidate's write when nothing tied one to it.
- `_with_origin(run_root: Path, item: RootCauseCandidate) -> RootCauseCandidate` - Adds where the values of the candidate's call were first stated, and the turns up to it side by side.
- `_cited(lookup: ReasoningLookup | None, item: RootCauseCandidate) -> RootCauseCandidate` - The candidate with the reasoning recorded for the model turn its decision names, excerpted around the candidate's subject; unchanged when there is no lookup, no decision or run, or the decision already carries it. It runs after the ranking, so the reasoning cannot change it.
- `_own_answer(run_root: Path, run_id: str, check: ResultCheck, not_examined: list[str]) -> list[RootCauseCandidate]` - A candidate for the run's own answer when that fails the check and nothing it received does. Used only when nothing else was named.

---

### `developer_tools/blame_proof.py` - prove or reject a blamed turn by experiment

*266 lines - used by `developer_tools/__init__.py`.*

**Contents**

- **class `ProofVerdict`** - `proven`, `rejected` or `unknown`.
- **class `BlameProof`** - The verdict, how many replays passed with the turn put right and left alone, and how likely chance gives that lead.
- `prove_blame(run_root: Path, run_id: str, turn: int, correction: AgentTurn | None, *, runner: ReplayRunner, live_model: Callable[[], AgentModel], gate: StateGate, fidelity: FidelityReport | None, redone: Sequence[AgentTurn] | None=None, held: Sequence[int]=(), with_it: Mapping[int, AgentTurn | AgentModel] | None=None, paired: bool=False, most_pairs: int=12, allow_effects: bool=False, side_effects: Mapping[str, SideEffectClass] | None=None, source_workspace: Path | None=None, workspace_of: Callable[[Path], Path] | None=None, scratch: Path | None=None) -> BlameProof` - Replays the run from the blamed turn in pairs with chosen later turns held or put right too, until the blame is settled or the most pairs were made. Runs the caller's agent and model.
  - `prove_blame.replay(answer: Answer | None, later: Mapping[int, AgentTurn | AgentModel]) -> tuple[int, int] | str` - One batch of replays with that answer, or why they do not count.
- **class `_SetTurns`** - A live model whose answer at some turns is replaced, when it calls the same tools there.
  - `_SetTurns.__init__(self, live: AgentModel, answers: Mapping[int, AgentTurn | AgentModel]) -> None` - Keeps the model and the answers.
  - `_SetTurns.next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse` - The set answer or the model's own.
- `_kind(turn: AgentTurn) -> list[str]` - The tools a turn calls, or its type.
- `_recorded_turn(item: RecordedTurn) -> AgentTurn` - The turn of a record.
- `chance_of(more: tuple[int, int], fewer: tuple[int, int]) -> float` - How often chance alone gives such a lead (Fisher's exact test).
- `_verdict(right: tuple[int, int], left: tuple[int, int]) -> ProofVerdict | None` - The verdict after some pairs, None while it is open.
- `_proof(run_id: str, turns: list[int], verdict: ProofVerdict, right: tuple[int, int], left: tuple[int, int]) -> BlameProof` - The outcome and its sentence.

---

### `developer_tools/blame_replay.py` - does the failure go away when the blamed turn is put right

*350 lines · depends on: `agent/model.py`, `agent/model_recording.py`, `agent/model_replay.py`, `developer_tools/cause_claim.py`, `developer_tools/replay_repair.py`, `developer_tools/state_repair.py`, `foundations/contracts.py`, `tools/policy.py` · used by: `developer_tools/__init__.py` · re-exported from `developer_tools`*

**Role in the workflow.** Attribution names a turn. This tests the name: the run is replayed with that turn's answer corrected and with it left alone, a live model goes on from there in both, and the host's gate judges what each wrote.

**Algorithms & invariants.** Built on `assess_replay_repair`. A later turn that only passed a mistake on can be put right too, so earlier turns with a correction are tested as well and the earliest that fixes the run is named. Earlier turns without one are listed as untested. When going on after a turn left as it was succeeds, the failure began later. Two mistakes that each suffice hide one another. The verdict is only as good as the corrections.

**Contents**

- **class `BlameVerdict`** - `fixes`, `began-earlier`, `began-later`, `does-not-fix` or `unknown`.
- **class `BlameTrial`** - The replays with one turn put right against those with it left as it was.
- **class `BlameReport`** - The verdict, where the failure began, every trial and the earlier turns that were not tested.
- **class `TurningPoint`** - The turn named, if any, the likeliest one, how likely each turn is and the replays made.
- `locate_failure(run_root: Path, run_id: str, *, runner: ReplayRunner, live_model: Callable[[], AgentModel], gate: StateGate, fidelity: FidelityReport | None, most_replays: int=30, sure: float=0.9, allow_effects: bool=False, side_effects: Mapping[str, SideEffectClass] | None=None, source_workspace: Path | None=None, workspace_of: Callable[[Path], Path] | None=None, scratch: Path | None=None) -> TurningPoint` - Replays one at a time where it tells the most until one turn is sure enough. Needs no correction. Finds a mistake made once, not one the model makes every time.
- `_still_to_show(chances: dict[int, float], passed: dict[int, tuple[int, int]], sure: float) -> int | None` - Which replay the likeliest turn still lacks before it may be named.
- `_turning_point(run_id: str, chances: dict[int, float], passed: dict[int, tuple[int, int]], sure: float, trouble: str | None) -> TurningPoint` - The outcome of the search and its sentence.
- `assess_blame(run_root: Path, run_id: str, turn: int, corrections: Mapping[int, AgentTurn], *, runner: ReplayRunner, live_model: Callable[[], AgentModel], gate: StateGate, fidelity: FidelityReport | None, answer: str | None=None, repeats: int=5, allow_effects: bool=False, side_effects: Mapping[str, SideEffectClass] | None=None, source_workspace: Path | None=None, workspace_of: Callable[[Path], Path] | None=None, scratch: Path | None=None) -> BlameReport` - Runs the test on the blamed turn and, when that fixes the run, on each earlier turn with a correction. Runs the caller's agent and model.
  - `assess_blame.trial(number: int) -> BlameTrial` - Both arms of the replay for one turn.
- `_check_correction(run_id: str, recorded: Mapping[int, RecordedTurn], number: int, correction: AgentTurn, answer: str | None) -> None` - Refuses a correction for a turn that does not exist, one that changes nothing and one that hands over the answer.
- `_judge(run_id: str, turn: int, trials: list[BlameTrial], earlier: list[int]) -> BlameReport` - The verdict and its sentence from the trials.
- `_sound_after(trial: BlameTrial) -> bool` - Whether the replays that left the turn as it was succeeded.
- `_listed(turns: list[int]) -> str` - Turn numbers in a sentence.

---

### `developer_tools/fault_set.py` - name several faults of a run and find which decided it

*403 lines - used by `developer_tools/__init__.py`.*

**Contents**

- **class `FaultRole`** - `started` or `repeated`: whether the mistake was the turn's own.
- **class `NamedFault`** - One mistake a reader named: the turn, what it did wrong, the turn it repeats and the arguments it should have given.
- **class `SettledFault`** - A named fault with its role and, when it was tested, the proof.
- **class `FaultFinding`** - The turns that decided the outcome, the others that would have saved the run, and every proof behind it.
  - `FaultFinding.proven(self) -> bool` - Whether anything was proven.
- `name_faults(run_root: Path, run_id: str, problem: str, ask: Ask, *, most: int=MOST_FAULTS) -> list[NamedFault]` - Asks for at most `most` mistakes of a recorded run whose result was wrong, the most likely first; an unreadable answer is asked for once more.
- `read_faults(answer: str, turns: int, most: int=MOST_FAULTS) -> list[NamedFault]` - The faults in a model's answer; raises `ValueError` for a turn the run does not have or an origin that is not earlier.
- `corrected_turn(item: RecordedTurn, corrected: JsonValue) -> AgentTurn` - A recorded tool call with other arguments; raises `ValueError` for any other turn.
- `do_again(run_root: Path, run_id: str, turn: int, model: AgentModel, times: int=3) -> list[AgentTurn]` - What a model does at one turn when it is given only what that turn was shown.
- `settle_faults(run_root: Path, run_id: str, faults: Sequence[NamedFault], *, runner: ReplayRunner, live_model: Callable[[], AgentModel], gate: StateGate, fidelity: FidelityReport | None, redone: Mapping[int, Sequence[AgentTurn]] | None=None, careful: Callable[[], AgentModel] | None=None, paired: bool=False, most_pairs: int=12, allow_effects: bool=False, side_effects: Mapping[str, SideEffectClass] | None=None, source_workspace: Path | None=None, workspace_of: Callable[[Path], Path] | None=None, scratch: Path | None=None) -> FaultFinding` - Replays the run with each fault put right while the others stand, then with all of them, then leaving each out. Runs the caller's agent and model.
  - `settle_faults.alone(turn: int, others: Sequence[int]) -> bool` - Tests one fault with the later ones held as they were.
  - `settle_faults.save(turns: Sequence[int]) -> bool` - Tests several faults put right together.
- `_sorted_out(recorded: Mapping[int, RecordedTurn], faults: Sequence[NamedFault], redone: Mapping[int, Sequence[AgentTurn]], run_id: str) -> tuple[dict[int, SettledFault], dict[int, AgentTurn | None]]` - The role of each fault and the corrections worth a replay.
- `_agreed(again: list[str], turns: Sequence[AgentTurn], did: str) -> AgentTurn | None` - What most careful answers did in place of the recorded turn.
- `_summary(settled: Mapping[int, SettledFault], enough: Sequence[int], needed: Sequence[int]) -> str` - The finding in one or two sentences.
- `_said(fault: SettledFault) -> str` - The description without its full stop.
- `_told(at: int, recorded: Sequence[RecordedTurn]) -> str` - One turn as the reader sees it: what it did and what came back.
- `_shown(request: Mapping[str, Any]) -> list[Any]` - The episodes and observations of a request.
- `_short(text: str) -> str` - A text cut to `TURN_CHARS`.

---

### `developer_tools/files_behind_result.py` - which files a rejected tool result rests on, who wrote them and which had to change

*179 lines · depends on: `developer_tools/attribute_defect.py`, `foundations/contracts.py`, `memory/context_projection.py`, `tools/artifacts.py` · used by: `developer_tools/attribute_result.py`, `developer_tools/attribute_root_cause.py`, `developer_tools/lineage_walk.py`, `developer_tools/lineage_records.py`, `developer_tools/trace_impact.py` · not re-exported at the package root*

**Role in the workflow.** A simulator or a linter reports on files that somebody wrote earlier. When the tool noted the files it read (`note_files_used`), its rejected result is compared with the nearest recorded call of the same tool with the same arguments that passed, in this run or another one of the run root. The files that differ had to change for the result to pass, so the reason lies in at least one of them and not in the others. This does not say that the old content was wrong: a test can also pass because it was made weaker, and the reason text says so.

- **class `FileBehindResult`** *(pydantic model; bases: StrictModel)* - One file the tool read: path, digest, the recorded writes that left exactly these bytes and whether it had to change (None when nothing passed).
  - `FileBehindResult.writer(self) -> DefectWriter | None` - The write, when only one can have made the file (a property).
- **class `FilesBehindResult`** *(pydantic model; bases: StrictModel)* - All the files, the passing call they were compared with, files only that call read or did not read (`also_differs`) and a sentence with the reason.
  - `FilesBehindResult.suspects(self) -> list[FileBehindResult]` - The files the reason can lie in (a property).
  - `FilesBehindResult.narrowed(self) -> bool` - Whether a passing result told the files apart (a property).
- `used_files(result: object) -> dict[str, str]` - Path and digest of each file a journaled result notes.
- `versions_used(result: object, by_path: dict[str, list[ArtifactVersion]]) -> dict[str, list[ArtifactVersion]]` - The recorded versions that hold the bytes the tool read.
- `files_behind_result(journal: FileToolResultJournal, handle_id: str, is_defective: ResultCheck, store: ArtifactStore | None=None) -> FilesBehindResult | None` - The comparison; None when the tool noted no file. Reads only.
- `_nearest_pass(journal: FileToolResultJournal, handle_id: str, call: dict[str, Any], used: dict[str, str], is_defective: ResultCheck) -> tuple[str, str, set[str]] | None` - The passing call with the fewest differing files, and of those the closest in the journal. · *Called by:* `developer_tools/files_behind_result.py::files_behind_result`
- `_order(handle_id: str) -> int` - The number in a journal handle. · *Called by:* `developer_tools/files_behind_result.py::_nearest_pass`
- `_said(changed: set[str], used: dict[str, str], run_id: str, call_id: str) -> str` - The reason in words. · *Called by:* `developer_tools/files_behind_result.py::files_behind_result`

### `developer_tools/turning_point.py` - belief about the turn that spoilt a run

*105 lines - a small Bayesian search used by `locate_failure`.*

**Contents**

- **class `TurnSearch`** - Holds how likely each turn is, takes in replays and says where the next one tells the most.
  - `TurnSearch.__init__(self, suspicion: Sequence[float]) -> None` - Starts from a weight for each turn.
  - `TurnSearch.saw(self, after: int, passed: bool) -> None` - Takes in one replay.
  - `TurnSearch.chances(self) -> dict[int, float]` - How likely each turn is.
  - `TurnSearch.next_after(self) -> int` - Where the next replay tells the most for its length.
    - `TurnSearch.next_after.worth(after: int) -> float` - What one replay from there would tell.
- `suspicion_of(turns: int, mismatches: Mapping[int, tuple[int, int]]) -> list[float]` - First weights of the turns: those the model seldom repeats weigh more.
- `_updated(belief: Belief, after: int, passed: bool) -> Belief` - The belief after one replay, not scaled.
- `_scaled(belief: Belief) -> Belief` - Makes a belief add up to 1.
- `_doubt(shares: Sequence[float]) -> float` - How undecided a set of shares is (entropy).

---

### `developer_tools/catalog.py` - public API catalogue generation

*88 lines · depends on: `foundations/atomic_io.py`, `foundations/contracts.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** Lists every name in `nailong_agent_sdk.__all__` with its kind, defining module and first documentation line; used to detect accidental API changes.

**Contents**

- **class `PublicApiSymbol`** *(pydantic model; bases: StrictModel)* - One exported name: kind, module and first docstring line. · *Instantiated by:* `developer_tools/catalog.py::_describe_symbol`
  - fields: `name`, `kind`, `module`, `documentation`
- **class `PublicApiCatalog`** *(pydantic model; bases: StrictModel)* - Versioned inventory with the package name and version. · *Instantiated by:* `developer_tools/catalog.py::build_public_api_catalog`
  - fields: `schema_version`, `package_name`, `package_version`, `symbols`
- `build_public_api_catalog() -> PublicApiCatalog` - Imports the package and describes each `__all__` name in sorted order. · *Called by:* `developer_tools/catalog.py::write_public_api_catalog`, `developer_tools/cli.py::_catalog`
- `write_public_api_catalog(path: Path) -> PublicApiCatalog` - Writes the catalogue as indented sorted JSON through a temporary file and returns it. · *Called by:* `developer_tools/cli.py::_catalog`
- `_describe_symbol(name: str, value: object) -> PublicApiSymbol` - Classifies a value as class, function, module or its type name. · *Called by:* `developer_tools/catalog.py::build_public_api_catalog`
- `_package_version() -> str` - Installed version of `nailong-agent-sdk`, or `uninstalled-source-tree`. · *Called by:* `developer_tools/catalog.py::build_public_api_catalog`

---

### `developer_tools/cause_claim.py` - an explanation of a failure, checked against the run it explains

*338 lines · depends on: `agent/model_recording.py`, `agent/model_replay.py`, `foundations/contracts.py` · used by: `developer_tools/__init__.py` · re-exported from `developer_tools`*

**Role in the workflow.** A model or a person says why a run failed. This checks the parts of that explanation the records can settle and says what did not hold.

**Algorithms & invariants.** Read-only, and no model is called by the check. A quote must stand in the turn the claim names. Values the wrong words brought in are followed forward to the result. A supported claim is not contradicted by the records; it is not proof of cause, which needs a replay with the turn changed (`assess_replay_repair`).

**Contents**

- **class `CausePart`** - `written`, `first`, `evidence`, `knowable`, `result` or `reaches`: what a claim is checked for.
- **class `CauseStatus`** - `supported`, `incomplete` (part cannot be told), `handed-over` (an earlier turn wrote the words) or `contradicted`.
- **class `CauseEvidence`** - A quote, the turn it stands in and what it shows.
- **class `CauseClaim`** - The explanation: turn, mistake, wrong words, what should have been done, words of the result, quotes.
- **class `CauseFinding`** - One checked part, whether it holds and why.
- **class `CauseReport`** - The findings, the status, the first turn with the wrong words and the path to the result.
- **class `_Turn`** - The text one turn was shown and the text it wrote.
- `check_cause(run_root: Path, run_id: str, claim: CauseClaim) -> CauseReport` - Checks a claim against the recorded turns. Calls no model.
- `cause_feedback(report: CauseReport) -> str` - What did not hold, one line each.
- `_turns(run_root: Path, run_id: str) -> list[_Turn]` - The recorded turns as text.
- `_strings(value: Any) -> Iterator[str]` - Every text and number in a recorded body.
- `_flat(texts: Iterator[str] | Sequence[str]) -> str` - Texts joined with single spaces.
- `_holds(text: str, quote: str) -> bool` - Whether a quote stands in a text as whole words, ignoring case.
- `_written(turns: list[_Turn], named: _Turn, quote: str) -> tuple[list[CauseFinding], int | None]` - Whether the turn wrote the words and was the first to.
- `_evidence(at: dict[int, _Turn], claim: CauseClaim) -> list[CauseFinding]` - Whether each quote is where the claim says, and whether the turn had been shown any.
- `_result(turns: list[_Turn], claim: CauseClaim) -> tuple[CauseFinding, int | None]` - Whether the wrong result was written at or after the turn, and where last.
- `_path(turns: list[_Turn], claim: CauseClaim, end: int) -> tuple[list[int], CauseFinding]` - Follows new values from the wrong words to the result.
- `_status(findings: list[CauseFinding]) -> CauseStatus` - The status from the findings.
- `_summary(claim: CauseClaim, status: CauseStatus, first_turn: int | None, findings: list[CauseFinding]) -> str` - The status in a sentence.

---

### `developer_tools/cli.py` - the `nailong-agent-sdk-dev` command line

*1135 lines · depends on: `agent/retention.py`, `agent/retention_inventory.py`, `developer_tools/attribute_defect.py`, `developer_tools/attribute_failure.py`, `developer_tools/attribute_result.py`, `developer_tools/catalog.py`, `developer_tools/diagnose.py`, `developer_tools/inspect.py`, `developer_tools/quality.py`, `developer_tools/validate.py`, `foundations/errors.py`, `foundations/suffix_search.py`, `mcp/authority_matrix.py`, `observability/audit_log.py`, `observability/otlp.py`, `observability/run_checkpoints.py`, `observability/telemetry_store.py`, `observability/trace_context.py`, `state/run_state_store.py` · used by: no other module (entry point or re-exported only) · not re-exported at the package root*

**Role in the workflow.** Subcommands `catalog`, `validate`, `inspect-run`, `verify-evidence` and `quality`; each prints its report as JSON. Exit status: 0 success, 1 the artifact was inspected and is invalid, failed or has a broken chain, 2 usage error (argparse), 3 operational error. `prune-runs` is the one command that can change a run root, and only with `--apply`. `diagnose-run` reads a run's evidence and says where it first went wrong; like `inspect-run` it changes nothing. `attribute-failure` ranks the nodes that stopped a run and names the model turn behind a failure, `attribute-defect` finds the write that introduced a defect into an artifact and `attribute-result` the first tool result a text check rejects; all three read only.

**Contents**

- `main(argv: list[str] | None=None) -> int` - Parses arguments and runs the subcommand. An operational error (`OSError`, `ValueError`, `yaml.YAMLError`, `sqlite3.Error` or a missing Ruff) prints `nailong-agent-sdk-dev <command>: <ExceptionType>: <message>` to stderr and returns 3; otherwise it prints the result as JSON and returns 1 if any verdict field is false, else 0. · *Called within this file by:* `developer_tools/cli.py::<module>`
- `_parser() -> argparse.ArgumentParser` - Builds the argument parser (subcommands `catalog`, `validate`, `inspect-run`, `diagnose-run`, `attribute-failure`, `attribute-defect`, `attribute-result`, `verify-evidence`, `prune-runs`, `export-otlp`, `quality`; the epilog documents the exit statuses). Also `inventory`, `anchor-tombstones`, `verify-tombstones`, `vacuum-telemetry`, `authority-matrix` (no arguments), `checkpoint-run` and `verify-checkpoints` (both take `--key-file`); `prune-runs` accepts `--anchor`. · *Called by:* `developer_tools/cli.py::main`
- `_catalog(arguments: argparse.Namespace) -> object` - Handler for `catalog`, writing a file when `--output` is given. · *Called by:* `developer_tools/cli.py::main`
- `_validate(arguments: argparse.Namespace) -> object` - Handler for `validate`. · *Called by:* `developer_tools/cli.py::main`
- `_trace_artifact(arguments: argparse.Namespace) -> object` - Handler for `trace-artifact`. · *Called by:* `developer_tools/cli.py::main`
- `_verify_traceability(arguments: argparse.Namespace) -> object` - Handler for `verify-traceability`. · *Called by:* `developer_tools/cli.py::main`
- `_verify_requirements(arguments: argparse.Namespace) -> object` - Handler for `verify-requirements`: reads the optional approvals file (a JSON object of assumption ids to approvals; anything else raises) and checks the run. · *Called by:* `developer_tools/cli.py::main`
- `_assess_replay_repair(arguments: argparse.Namespace) -> object` - Handler for `assess-replay-repair`: loads the plan, measures the live model's fidelity on the record, then replays with and without the change; prints both reports. · *Called by:* `developer_tools/cli.py::main`
- `_load_plan(spec: str) -> ReplayPlan` - Imports `MODULE:ATTRIBUTE` and returns the `ReplayPlan` it is or returns; anything else raises naming what it got. · *Called by:* `developer_tools/cli.py::_assess_replay_repair`
- `_verify_decisions(arguments: argparse.Namespace) -> object` - Handler for `verify-decisions`: the optional `--required-from` class, else the one in the run's ledger. · *Called by:* `developer_tools/cli.py::main`
- `_assess_repairs(arguments: argparse.Namespace) -> object` - Handler for `assess-repairs`: builds the gate from `--contains`, `--lacks` or `--matches` over the chosen paths (a state passes when none is defective) and derives the restorations from the same check. · *Called by:* `developer_tools/cli.py::main`
- `_assess_repairs.gate(state: Mapping[str, bytes]) -> bool` - The state gate: passes when no chosen path's content is defective.
- `_inspect_run(arguments: argparse.Namespace) -> object` - Handler for `inspect-run`. · *Called by:* `developer_tools/cli.py::main`
- `_diagnose_run(arguments: argparse.Namespace) -> object` - Handler for `diagnose-run <run_root> <run_id>`: the `RunDiagnosis` of a telemetry or graph run id; exit status 1 when `ok` is false, 3 for an unknown id or an unreadable root. · *Called by:* `developer_tools/cli.py::main`
- `_attribute_failure(arguments: argparse.Namespace) -> object` - Handler for `attribute-failure <run_root> <run_id> [--node ID]`: the `FailureAttribution` of a telemetry or graph run id; exit status 1 when `ok` is false, 3 for an unknown id, an unreadable root or a `--node` that is not a dependency-blocked node of the run. · *Called by:* `developer_tools/cli.py::main`
- `_decision_origin(arguments: argparse.Namespace) -> object` - Handler for `decision-origin <run_root> <run_id> <tool_call_id>`; a call no recorded turn issued is an error.
- `_reasoning_layout(arguments: argparse.Namespace) -> object` - Handler for `reasoning-layout <run_root> <run_id> <tool_call_id> [--full]`; a call no recorded turn issued is an error.
- `_attribute_defect(arguments: argparse.Namespace) -> object` - Handler for `attribute-defect <directory> <relative_path> (--contains T | --lacks T | --matches RE | --sha256 H) [--strategy gallop|scan|confirmed]`: builds the check with `content_check` and returns the `DefectAttribution`; exit status 1 when the newest version is defective, 3 for a directory without artifacts, a path never written or an invalid pattern. · *Called by:* `developer_tools/cli.py::main`
- `_attribute_root_cause(arguments: argparse.Namespace) -> object` - Handler for `attribute-root-cause <run_root> <run_id> [--workspace DIR] [--artifact PATH]... [--artifact-contains|-lacks|-matches|-sha256 T] [--result-contains|-lacks|-matches T] [--strategy S] [--max-runs N]`: builds the artifact check and the result check from the text options, refuses `--artifact` without an artifact check (`--artifact names a path to search but no artifact check was given: ...`) and returns the `RootCauseAnalysis`. · *Called by:* `developer_tools/cli.py::main`
- `_attribute_root_cause.state_gate(state: Mapping[str, bytes]) -> bool` - With `--assess-repairs`: passes when the artifact check finds no artifact of the state defective.
- `_attribute_result(arguments: argparse.Namespace) -> object` - Handler for `attribute-result <run_root> <run_id> (--contains T | --lacks T | --matches RE) [--tool NAME]`: builds the check with `result_check` and returns the `ResultAttribution`; exit status 1 when a result is rejected, 3 for a run root without a tool-result journal, a run with no journaled result, a tool the run never called or an invalid pattern. · *Called by:* `developer_tools/cli.py::main`
- `_verify_evidence(arguments: argparse.Namespace) -> object` - Handler for `verify-evidence`. · *Called by:* `developer_tools/cli.py::main`
- `_prune_runs(arguments: argparse.Namespace) -> object` - `prune-runs <run_root> --older-than-seconds N [--keep-most-recent K] [--max-runs M] [--include-unfinished] [--export-reports] [--key-file F [--signer-id I]] [--apply]`: builds a `RetentionPolicy` and calls `prune_run_root`; with `--key-file` each new tombstone is signed with that HMAC key. Without `--apply` it is a dry run that writes nothing; the JSON is the `RetentionReport`, and the exit status is 1 when it lists a problem (a broken chain), 3 for an invalid policy, a missing run root or a failure to prune. `--anchor <file>` checks the tombstone log against that anchor before an applied pass and refreshes it afterwards. · *Called by:* `developer_tools/cli.py::main`
- `_inventory(arguments: argparse.Namespace) -> object` - `inventory <run_root> --older-than-seconds N [--keep-most-recent K] [--max-runs M] [--include-unfinished] [--max-items N]`: reports every persistent resource class and what the policy would do with each; writes nothing. · *Called by:* `developer_tools/cli.py::main`
- `_anchor_tombstones(arguments: argparse.Namespace) -> object` - `anchor-tombstones <run_root> <destination>`: writes the tombstone log's length and head hash to a file outside the run root; refuses a destination inside it or a log the existing anchor no longer matches. · *Called by:* `developer_tools/cli.py::main`
- `_verify_tombstones(arguments: argparse.Namespace) -> object` - `verify-tombstones <run_root> <anchor>`: prints the verdict; exit 1 for `truncated`, `diverged`, `chain-broken` or `unreadable`. · *Called by:* `developer_tools/cli.py::main`
- `_vacuum_telemetry(arguments: argparse.Namespace) -> object` - `vacuum-telemetry <run_root> [--apply]`: reports the telemetry database's free pages and reclaimable bytes; with `--apply` runs `VACUUM` (refused while a prune is fenced or without the free space) and checks integrity afterwards. · *Called by:* `developer_tools/cli.py::main`
- `_export_otlp(arguments: argparse.Namespace) -> object` - `export-otlp <run_root> [--endpoint URL] [--run-id ID]... [--graph-run ID]... [--trace-id ID]... [--signals traces,logs,metrics] [--header NAME=VALUE]... [--timeout-seconds S] [--gzip] [--dry-run]`: opens the ledger read-only, resolves `--graph-run` and `--trace-id` to every run that recorded an event under that trace, and sends each run's spans, log records and metric points to the collector. The endpoint and headers default to `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_EXPORTER_OTLP_HEADERS`; `--dry-run` reports what would be sent. It never writes to the run root. With `--graph-run`, node dependencies from the run record are exported as span links. · *Called by:* `developer_tools/cli.py::main`
- **class `_CountingExporter`** *(class)* - Stands in for the exporter on a dry run: it keeps what it is given and sends nothing. · *Instantiated by:* `developer_tools/cli.py::_export_otlp_evidence`
  - `_CountingExporter.__init__(self) -> None` - Starts with nothing counted.
  - `_CountingExporter.send(self, signal: str, payload: dict[str, Any]) -> None` - Counts the request and the log records in it.
- `_export_otlp_evidence(arguments: argparse.Namespace) -> object` - `export-otlp-evidence`: builds the evidence profile's checkpointer, then sends the audit transcript, the signed checkpoints and the integrity verdict of each `--run-id` to the collector, or counts them on `--dry-run`; a missing run id or endpoint raises `ValueError` naming the flag.
- `_graph_dependencies(run_root: Path, graph_run_ids: list[str]) -> dict[str, dict[str, list[str]]]` - For each `--graph-run` that has a run record, maps every node to its declared dependencies plus the parents of its enabled edges, loading the record through `RunStateStore` (so its integrity is verified); empty when the run root has no run store or the id is unknown, and it never creates one. · *Called by:* `developer_tools/cli.py::_export_otlp`
- `_signals(value: str) -> list[OtlpSignal]` - Parses `--signals` into the subset of traces, logs and metrics in send order; an unknown or empty list raises `ValueError` naming the option and the value. · *Called by:* `developer_tools/cli.py::_export_otlp`
- `_headers(items: list[str]) -> dict[str, str]` - Parses `NAME=VALUE` items (the `--header` option and the `OTEL_EXPORTER_OTLP_HEADERS` variable, whose values are percent-decoded); an item without `=` or a name raises `ValueError` naming it. · *Called by:* `developer_tools/cli.py::_export_otlp`
- `_authority_matrix() -> object` - Prints `authority_matrix()` (imported on use, so the other commands do not load the MCP layer). · *Called by:* `developer_tools/cli.py::main`
- `_checkpoint_signer(arguments: argparse.Namespace) -> HmacSha256Signer` - The `HmacSha256Signer` built from `--key-file` (its stripped text) and `--signer-id`; a key under 32 bytes is refused naming the length, never the key. · *Called by:* `developer_tools/cli.py::_checkpoint_run`, `developer_tools/cli.py::_verify_checkpoints`
- `_checkpoint_verifier(arguments: argparse.Namespace) -> object` - The verifier `verify-checkpoints` trusts: a key ring from `--keyring`, an Ed25519 public key from `--public-key-file`, or the signer built from `--key-file`; none given raises `ValueError` naming the three options. · *Called by:* `developer_tools/cli.py::_verify_checkpoints`
- `_pruned_lookup(arguments: argparse.Namespace, signer: HmacSha256Signer) -> object` - `pruned_heads_lookup` for the run root, given the signer as verifier only when `--require-signed-tombstones` was passed. · *Called by:* `developer_tools/cli.py::_checkpoint_run`, `developer_tools/cli.py::_verify_checkpoints`
- `_checkpoint_run(arguments: argparse.Namespace) -> object` - Opens the run root read-only and appends a signed checkpoint of the run's heads to the destination directory (`export_run_head_checkpoint`), consulting the run root's tombstones (only validly signed ones with `--require-signed-tombstones`) so a run id used again after a prune starts a new series. · *Called by:* `developer_tools/cli.py::main`
- `_verify_checkpoints(arguments: argparse.Namespace) -> object` - Checks a run against its checkpoint file (or the directory that holds it) and the terminal cross-link, consulting the run root's tombstones (a pruned run is `pruned`; with `--require-signed-tombstones` only a tombstone signed by the same key counts, otherwise the run is `truncated`); exit status 1 when the report is not `ok`. `--keyring` and `--public-key-file` verify with public keys only; `--key-file` stays for a shared secret. · *Called by:* `developer_tools/cli.py::main`
- `_verify_run_evidence(arguments: argparse.Namespace) -> object` - `verify-run-evidence <run_root> <run_id> <profile.json>`: opens the stores read-only and returns the `EvidenceReport` of an `EvidenceProfile`; the exit status is 1 when any finding failed. · *Called by:* `developer_tools/cli.py::main`
- `_quality(arguments: argparse.Namespace) -> object` - Handler for `quality`. · *Called by:* `developer_tools/cli.py::main`
- `_exit_status(result: object) -> int` - 1 if any of `valid`, `passed`, `telemetry_chain_valid`, `audit_chain_valid`, `artifact_history_valid`, `verified` is False on the result, else 0. · *Called by:* `developer_tools/cli.py::main`
- `_to_json(value: object) -> object` - Converts a pydantic result to JSON-compatible data. · *Called by:* `developer_tools/cli.py::main`

*Module-level names:* `_VERDICT_FIELDS`
- `_prune_reasoning(arguments: argparse.Namespace) -> object` - Builds a `ReasoningRetentionPolicy` from the `prune-reasoning` options (`--older-than-seconds`, `--keep-first`, `--keep-last`, `--keep-tool`, `--include-failed-runs`, `--excerpt-chars`) and runs `prune_reasoning`, applying only with `--apply`.
- `_calibrate_verifier(arguments: argparse.Namespace) -> object` - Reads the gold items, the verifier's outcomes and the requirements, builds the record (with a panel when `--panel` is given), signs it with `--signing-key-file`, stores it under `--out`, and prints a `CalibrationOutcome`; the exit status is 1 when the record does not meet the requirements.
- `_read_json_list(path: Path) -> list[Any]` - A JSON file that must hold a list; anything else raises `ValueError` naming the file.
- `_approver_report(arguments: argparse.Namespace) -> object` - Reads a run's canary outcomes and prints each approver's attention report, with `--bucket-edge` to set the buckets.
- `_plan_view(arguments: argparse.Namespace) -> object` - Prints a plan's digest, the digest of the text an approver is shown, the call total and that text.
- `_verify_delegation(arguments: argparse.Namespace) -> object` - Reads a list of receipts and a key ring and prints the `ChainVerdict`, checking the time windows at `--at` (default now) with `--revoked` digests excluded; the exit status is 1 when the chain does not hold.
- `_load_callable(spec: str, flag: str) -> Any` - Imports `MODULE:ATTRIBUTE`; a spec without the colon or one that cannot be imported raises `ValueError` naming the flag and the error.
- `_estimate_families(arguments: argparse.Namespace) -> object` - Reads a list of panels from a file and prints the families `estimate_families` finds.
- `_named_families(items: list[str]) -> dict[str, str]` - Reads `NAME=FAMILY` options; one without a name, a family or the `=` raises `ValueError` naming it.
- `_calibrate_matcher(arguments: argparse.Namespace) -> object` - Reads labelled pairs from `--pairs` or makes them from a benchmark's specification and results, chooses the thresholds, writes the record to `--out` when given and prints it; neither source given raises `ValueError`.
- `_audit_assumptions(arguments: argparse.Namespace) -> object` - Builds the panel (the rule extractor and a model extractor for each `--ask`), reads the frozen catalog's requirement ids and audits the run; with `--propose` also prints the open questions it suggests.
- `_cosign_run(arguments: argparse.Namespace) -> object` - Builds a witness for each `--witness ID=KEYFILE`, signs and cosigns the run's ledger heads and raises `ValueError` naming any witness that refused.
- `_verify_cosignatures(arguments: argparse.Namespace) -> object` - Checks each ledger's cosignatures against the witness keyring and raises `ValueError` with the detail of any that fail.
- `_export_prov(arguments: argparse.Namespace) -> object` - Exports the run's provenance, checks it, writes it to `--out` when given and raises `ValueError` naming the dangling references if the check fails.
- `_judge_trail(arguments: argparse.Namespace) -> object` - Loads a trace file or a recorded run, loads the `--ask` function and judges every span against the `--category` values.
- `_score_trail(arguments: argparse.Namespace) -> object` - Reads the annotation files of a directory and the predictions of a file and prints the scores.
- `_sample_decision(arguments: argparse.Namespace) -> object` *(async)* - Loads the model named by `--model` (a model, or a function that returns one) and runs `sample_decision`.
- `_build_assumption_bench(arguments: argparse.Namespace) -> object` - Writes the benchmark's tasks to `--out` and prints how many.
- `_score_assumption_bench(arguments: argparse.Namespace) -> object` - Scores a list of task results against a specification.

---

### `developer_tools/decision_links.py` - which model turn a failing finding traces back to

*355 lines · depends on: `developer_tools/diagnose.py`, `foundations/contracts.py`, `foundations/errors.py`, `foundations/hashing.py`, `observability/audit_log.py` · used by: `developer_tools/__init__.py`, `developer_tools/attribute_failure.py`, `developer_tools/attribute_result.py` · not re-exported at the package root*

**Role in the workflow.** A finding says what failed and at which iteration; the audit transcript keeps the model's turn for that iteration. `link_decisions` pairs them: a tool failure with the turn that issued the call (the one call of a batch when the finding names it), a rejected output with the final turn that produced it and a model's own blocked report with that report. Nothing is inferred beyond the pairing: a failure that comes from a limit, the provider, the context budget, a gate that could not decide or the environment comes back `unlinked` with the reason, because no single decision caused it. `attribute_failure` uses it for agent runs and for the agent behind each graph root.

**Contents**

- **class `DecisionRef`** *(pydantic model; bases: StrictModel)* - The model turn a finding traces back to and how it is tied: `relation` (`issued-the-call`, `issued-the-batch`, `produced-the-output`, `reported-itself-blocked` or `unlinked`), the iteration, the audit entry's sequence, the turn type, the tool and call id with a 400-character preview of the call's arguments, for an output or a report a 400-character preview of what it said, candidate call ids when a batch cannot be narrowed, whether the audit entry was truncated and a note saying why a link is partial or absent. · *Instantiated by:* `developer_tools/decision_links.py::_opaque`, `developer_tools/decision_links.py::_ref`, `developer_tools/decision_links.py::_unlinked`, `developer_tools/decision_links.py::unlinked_note`
  - fields: `relation`, `iteration`, `audit_sequence`, `turn_type`, `tool`, `tool_call_id`, `candidate_call_ids`, `arguments_preview`, `detail`, `entry_truncated`, `note`
- `link_decisions(audit: AuditTranscriptStore | None, run_id: str, findings: list[DiagnosisFinding], run_findings: Iterable[DiagnosisFinding]) -> list[DecisionRef]` - One `DecisionRef` per finding, in order. Reads the audit transcript once, from the start up to the last iteration any finding needs, and keeps the `model-turn` entries wanted. An unreadable ledger (`AgentSdkError`, `ValueError` or `OSError`) becomes the note `The audit ledger could not be read: <Type>: <message>` instead of an exception, and a missing store the note `The run root has no audit ledger.` · *Called by:* `developer_tools/attribute_failure.py::_agent_decisions`, `developer_tools/attribute_failure.py::_root_decision`
- `unlinked_note(note: str) -> DecisionRef` - A reference with relation `unlinked` and the given note. · *Called by:* `developer_tools/attribute_failure.py::_linked`, `developer_tools/attribute_failure.py::_root_decision`
- `link_call(audit: AuditTranscriptStore | None, run_id: str, tool_call_id: str, tool: str | None=None) -> DecisionRef` - Ties one tool call to the model turn that issued it: finds the iteration of the `tool-requested` audit entry for the call id (`_requesting_iteration`), then links a finding for that call through `link_decisions`, so a call inside a batch is named exactly and an entry cut at the payload cap is reported as opaque. A missing ledger, an unreadable one, a request the ledger does not hold or a request without an iteration comes back `unlinked` with the reason. · *Called by:* `developer_tools/attribute_result.py::_found`
- `decision_sentence(decision: DecisionRef) -> str` - One sentence naming the turn, the call and the audit entry, or `No model decision is tied to it: <note>`. · *Called by:* `developer_tools/attribute_failure.py::_finding_sentence`, `developer_tools/attribute_failure.py::_graph_sentence`
- `_relation(finding: DiagnosisFinding) -> DecisionRelation | None` - What a finding is about. Any `agent.tool-batch-completed` finding is a call and any `agent.output-rejected` finding an output; otherwise the failure code decides: the tool codes (`TOOL_NOT_DECLARED`, `TOOL_EXECUTOR_MISSING`, `TOOL_DENIED_BY_POLICY`, `TOOL_DENIED_BY_HOOK`, `TOOL_APPROVAL_REQUIRED`, `TOOL_BATCH_DEPENDENCIES_UNRESOLVED`, `TOOL_LIFECYCLE_UNEXPECTED_ERROR`, `HARNESS_TOOL_UNKNOWN`, `HARNESS_TOOL_EXECUTION_FAILED`, `CORE_TOOL_EXECUTION_FAILED`, `WATCHDOG_TOOL_TIMEOUT`, `EPISODE_RECORDING_FAILED`, `ELASTIC_REQUEST_INVALID`) are a call, `VERIFICATION_GATE_REJECTED` is an output and `MODEL_REPORTED_BLOCKED` is a blocked report; any other code, or none, is None. · *Called by:* `developer_tools/decision_links.py::link_decisions`
- `_requesting_iteration(audit: AuditTranscriptStore | None, run_id: str, tool_call_id: str) -> tuple[int | None, str]` - Streams the run's audit entries up to the first `tool-requested` entry whose call id matches and returns its iteration with an empty note, or None with the reason: no ledger, an unreadable ledger (`AgentSdkError`, `ValueError` or `OSError`), no such request or an entry with no iteration. · *Called by:* `developer_tools/decision_links.py::link_call`
- `_model_turns(audit: AuditTranscriptStore | None, run_id: str, iterations: set[int]) -> tuple[dict[int, AuditLogEntry], str | None]` - Streams the run's audit entries, keeping the `model-turn` entry of each wanted iteration and stopping at the first entry past the last one or when all are found (the stream is closed either way); returns them with a note when the ledger is absent or unreadable. · *Called by:* `developer_tools/decision_links.py::link_decisions`
- `_decision(finding: DiagnosisFinding, relation: DecisionRelation | None, turns: Mapping[int, AuditLogEntry], problem: str | None, outcomes: list[DiagnosisFin...` - Resolves one finding against the turn of its iteration. No relation, no iteration or no entry is `unlinked` with the reason; an entry cut at the payload cap goes to `_opaque`; a blocked report needs a `blocked` turn and an output a `final` turn (otherwise unlinked, naming the turn's type); a call is looked up by the finding's call id, or is the only call of the turn, and a batch whose failing call is not identified comes back as `issued-the-batch` with the candidate ids. · *Called within this file by:* `developer_tools/decision_links.py::link_decisions`
- `_failing_call_ids(finding: DiagnosisFinding, iteration: int, outcomes: list[DiagnosisFinding]) -> list[str]` - The finding's own `tool_call_id`, else the ids of the iteration's failed or blocked tool outcomes that carry the finding's failure code. · *Called by:* `developer_tools/decision_links.py::_decision`
- `_calls(turn: Mapping[str, Any]) -> list[dict[str, Any]]` - The call objects of a `tool-call` or `tool-batch` turn that have a string id. · *Called by:* `developer_tools/decision_links.py::_decision`
- `_ref(relation: DecisionRelation, entry: AuditLogEntry, kind: object, **fields: Any) -> DecisionRef` - A `DecisionRef` carrying the entry's iteration and sequence and the turn type. · *Called by:* `developer_tools/decision_links.py::_decision`
- `_opaque(finding: DiagnosisFinding, relation: DecisionRelation, entry: AuditLogEntry, call_ids: list[str]) -> DecisionRef` - A reference for an entry whose turn cannot be read (cut at the audit payload cap, or without a `turn` object): the relation the finding implies, the call id when exactly one is known, the tool from the finding, `entry_truncated` and a note giving the original length and content hash. · *Called by:* `developer_tools/decision_links.py::_decision`
- `_unlinked(finding: DiagnosisFinding, note: str) -> DecisionRef` - An unlinked reference carrying the finding's iteration and a note. · *Called by:* `developer_tools/decision_links.py::_decision`
- `_wrong_turn(entry: AuditLogEntry, kind: object, expected: str) -> str` - The note for a turn of the wrong type: the iteration, the audit entry, the turn's type and what was expected. · *Called by:* `developer_tools/decision_links.py::_decision`
- `_preview(value: object) -> str` - A string, or the canonical JSON of any other value, cut to 400 characters with a trailing `...`. · *Called by:* `developer_tools/decision_links.py::_decision`

**Algorithms & invariants.** The link is a lookup: the iteration on the finding selects the audit entry and the call id on the finding (or the one call of the turn) selects the call. A terminal tool failure carries its call because the `terminated` event records the failure's bounded details (`tool`, `tool_call_id`); a run recorded before that has only the iteration, so a batch turn comes back `issued-the-batch` with every call id as a candidate. The audit transcript bounds each entry (8,192 characters by default); a longer turn is stored as a preview with its hash, so the arguments are unavailable and the reference says so. The code table is closed on purpose: a new failure code is `unlinked` until someone decides what it is about.
- `attach_reasoning(lookup: ReasoningLookup | None, run_id: str, decision: DecisionRef | None, extra_terms: Sequence[str]=()) -> DecisionRef | None` - The decision with the reasoning recorded for its model turn, excerpted around the tool, the call id, the values in the call's arguments and `extra_terms`. A decision that names no turn, is unlinked, or belongs to a run whose turns were not recorded is returned as it was.
- `_argument_terms(preview: str | None) -> list[str]` - Up to eight string values of 3 to 80 characters from the JSON of an arguments preview; none when it is absent or not JSON.
  - `_argument_terms.walk(item: Any) -> None` - Collects the string leaves of a nested value.

---

### `developer_tools/decision_records.py` - the verdicts and approvals a run recorded

*220 lines · depends on: `foundations/contracts.py`, `observability/telemetry_store.py`, `tools/approvals.py` · used by: `developer_tools/attribute_root_cause.py` · not re-exported at the package root*

**Role in the workflow.** The root-cause analysis can ask what the output gates decided and who approved or refused each tool call. This module reads those records from a run's telemetry, as `agent.verification-completed` and `approval.*` events, and returns them as typed records. It never writes.

**Contents**

- **class `DelegationRecord`** *(pydantic model; bases: StrictModel)* - One `orchestration.delegated` event: the delegator's role, the worker's identity and profile, the capabilities it holds, those expanded beyond the delegator, the expanded paths and who authorized them.
  - fields: `sequence`, `orchestration_id`, `delegator_role`, `agent_identity`, `profile_id`, `capability_ids`, `expanded_capability_ids`, `expanded_paths`, `authorized_by`
- **class `VerificationRecord`** *(pydantic model; bases: StrictModel)* - One verdict of an output gate as recorded: its sequence, run, gate id, verifier id, `verdict` (`pass`, `fail` or `unknown`; an older event without one reads as pass or fail from `passed`), reason, failure code, the `reference` it was checked against and the `problems` its evidence listed.
  - fields: `sequence`, `run_id`, `gate_id`, `verifier_id`, `verdict`, `reason`, `failure_code`, `reference`, `problems`
- **class `ApprovalRecord`** *(pydantic model; bases: StrictModel)* - One approval event that names a tool call: its kind, approval id, capability, tool, call id, who decided it and in what authority class, the reason, and whether it was bound to the call's arguments or single-use.
  - fields: `sequence`, `run_id`, `kind`, `approval_id`, `capability`, `tool`, `tool_call_id`, `decided_by`, `decision_authority`, `reason`, `arguments_bound`, `single_use`
  - `ApprovalRecord.authorizing(self) -> bool` *(property)* - True for a `consumed` approval, the event that lets a call run.
  - `ApprovalRecord.refusing(self) -> bool` *(property)* - True for a denied, rejected, revoked or expired approval.
- `verification_records(run_root: Path, run_id: str) -> list[VerificationRecord]` - The output-gate verdicts of a run in the order they were recorded; empty when the run root has no telemetry database. Reads only. · *Called by:* `developer_tools/attribute_root_cause.py::_verdict_candidates`
- `approval_records(run_root: Path, run_id: str) -> list[ApprovalRecord]` - The approval events of a run that name a capability, in the order they were recorded; empty when the run root has no telemetry database or the run's approvals were not written to it. Reads only. · *Called by:* `developer_tools/attribute_root_cause.py::attribute_root_cause`
- `delegation_records(run_root: Path, orchestration_id: str) -> list[DelegationRecord]` - The delegations an orchestration recorded, in the order they were recorded; an event missing the role, identity or profile is skipped. Reads only. · *Called by:* `developer_tools/attribute_root_cause.py::_delegations`
- `frozen_catalog_events(run_root: Path, run_id: str) -> list[dict[str, Any]]` - The payloads of a run's `requirements.frozen` events in the order they were recorded; empty when the run root has no telemetry database. Reads only. · *Called by:* `developer_tools/requirement_trace.py::_freeze_problems`
- `decision_requirement_events(run_root: Path, run_id: str) -> list[dict[str, Any]]` - The payloads of a run's `decisions.required` events in the order they were recorded. · *Called by:* `developer_tools/decision_trace.py::_tier`
- `_events(run_root: Path, run_id: str, event_types: frozenset[str] | set[str]) -> list[Any]` - The telemetry events of a run of the given types, read through a read-only store that is closed afterwards. · *Called by:* `developer_tools/decision_records.py::approval_records`, `developer_tools/decision_records.py::verification_records`
- `_text(value: object) -> str | None` - The value when it is a non-empty string, otherwise None.
- `_texts(value: object) -> list[str]` - The strings in a list value, or an empty list. · *Called by:* `developer_tools/decision_records.py::delegation_records`
- `_reference(value: object) -> dict[str, str] | None` - The origin, version and digest of a recorded reference when they are strings, otherwise None. · *Called by:* `developer_tools/decision_records.py::verification_records`
- `_problems(value: object) -> list[dict[str, str]]` - The path and state of each problem a gate's evidence listed. · *Called by:* `developer_tools/decision_records.py::verification_records`
- `_calibration(value: object) -> str | None` - The digest of the calibration record a verdict's evidence cites, or None.

---

### `developer_tools/decision_trace.py` - check that what an agent declared before each call agrees with the record

*530 lines · depends on: `agent/verification.py`, `developer_tools/attribute_lineage.py`, `developer_tools/decision_records.py`, `developer_tools/requirement_trace.py`, `foundations/contracts.py`, `memory/context_projection.py`, `tools/decision_declaration.py`, `tools/policy.py`, `tools/registry.py` · used by: `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** Correctness says an output passes a check; consistency says the stated reason, the call that ran and what happened agree. This module tests the second. It does not run a model and does not see the agent's reasoning: a pass means the declaration and the record agree, not why the agent acted.

**Algorithms & invariants.** Entries are visited in journal order. Declarations enter a `DeclarationBook`; each call at or above the required class is paired by the book's rule, and each pairing yields R1 to R5 findings. Statuses combine by the meet fail < unknown < pass. A link needs a host-registered check to be tested; without one it is `unknown`, never `pass`.

**Contents**

- **class `DecisionProblemKind`** *(StrEnum; bases: StrEnum)* - What a decision check can find: no or missing basis, a basis not before the declaration, an undeclared call, a call that differs from the declared one, a declaration never executed, a conclusion with no or a failing support check, an effect with no check or a violated expectation, a check that raised, an unrevised contradiction, an unknown revision and a revision citing nothing newer.
  - members: `NO_BASIS`, `BASIS_MISSING`, `BASIS_NOT_BEFORE`, `UNDECLARED_CALL`, `EXECUTED_DIFFERS`, `UNEXECUTED`, `NO_SUPPORT_CHECK`, `SUPPORT_FAILED`, `NO_EFFECT_CHECK`, `EXPECTATION_VIOLATED`, `CHECK_ERRORED`, `UNREVISED_CONTRADICTION`, `REVISES_UNKNOWN`, `REVISION_NOT_GROUNDED`
- **class `DecisionProblem`** *(pydantic model; bases: StrictModel)* - One finding with its kind, status (`fail` or `unknown`), detail, decision id, call id and journal position.
  - fields: `kind`, `status`, `detail`, `decision_id`, `tool_call_id`, `position`
- **class `DecisionResult`** *(pydantic model; bases: StrictModel)* - One declared decision with the call that fulfilled it and the meet of its findings.
  - fields: `decision_id`, `goal`, `subject`, `tool`, `declared_position`, `tool_call_id`, `status`
- **class `DecisionReport`** *(pydantic model; bases: StrictModel)* - The verdict (`pass`, `fail` or `unknown`) with the class required and where it was read from, counts, the decisions, the findings and what was not examined.
  - fields: `schema_version`, `run_id`, `required_from`, `required_from_source`, `verdict`, `ok`, `declared`, `calls_examined`, `undeclared`, `decisions`, `decisions_omitted`, `problems`, `problems_omitted`, `not_examined`, `summary`
- **class `_Declared`** *(dataclass)* - A declaration with its journal position, call id, the call that fulfilled it and its findings.
  - fields: `declaration`, `position`, `call_id`, `matched`, `problems`
- `verify_decisions(run_root: Path, run_id: str, *, required_from: SideEffectClass | None=None, side_effects: Mapping[str, SideEffectClass] | None=None, support_checks: Mapping[str, Supp...` - Walks a run's journal in order, pairs calls with declarations through the same book the executor uses, and tests R1 to R5: cited observations exist and came first, the executed call is the declared one, the conclusion follows under a host check, the call ended as expected, and a changed conclusion revises the earlier one with newer evidence. Reads only; a link no host check can test is `unknown`. · *Called by:* `developer_tools/cli.py::_verify_decisions`
- **class `_Walk`** *(dataclass)* - The state of one pass over a run's journal.
  - fields: `run_id`, `tier`, `effects`, `handles`, `text`, `support_checks`, `effect_checks`, `book`, `declared`, `problems`, `calls`, `undeclared`, `unknown_tools`
  - `_Walk.visit(self, entry: _Entry) -> None` - Handles one journal entry: a declaration is recorded and its basis and revision checked; a call at or above the required class is paired; a lower call is paired only when an unused declaration it fulfils exists; a tool with no known side-effect class is listed and skipped.
  - `_Walk._declare(self, entry: _Entry) -> None` - Adds a successful, well-formed declaration to the book; a failed or invalid one is ignored, as the tool would have refused it.
  - `_Walk._refused(entry: _Entry) -> bool` - Whether the executor refused the call for want of a declaration, so it did not run.
  - `_Walk._pair(self, entry: _Entry) -> None` - Pairs a required call: matched, or an `undeclared-call` or `executed-differs-from-declared` violation.
  - `_Walk._matched(self, decision_id: str, entry: _Entry) -> None` - Runs the support and effect checks for a declaration and the call that fulfilled it.
  - `_Walk._check_basis(self, item: _Declared) -> None` - R1: no observation is `unknown`; a handle no run recorded, or recorded at or after the declaration in the same run, is a violation.
  - `_Walk._check_support(self, item: _Declared) -> None` - R3: with no basis nothing is checked; a missing or unregistered check is `unknown`; a check that raises is `unknown`; a check that returns false is a violation.
  - `_Walk._check_effect(self, item: _Declared, entry: _Entry) -> None` - R4: a call that ended otherwise than expected is a violation; an effect check that fails is a violation and one that is not registered is `unknown`.
  - `_Walk._check_revision(self, item: _Declared) -> None` - R5: a conclusion that differs from the latest earlier one on the same subject must name it in `revises`; a revision of an unknown decision is a violation.
  - `_Walk._fresh(self, declaration: DecisionDeclaration, target: _Declared) -> bool` - Whether a revision cites an observation recorded after the decision it revises.
  - `_Walk.finish(self) -> None` - Reports each declaration no call fulfilled as `unknown`.
  - `_Walk._add(self, kind: DecisionProblemKind, status: VerificationStatus, detail: str, item: _Declared | None=None, *, decision_id: str | None=None, tool_call_id: str | None=None,...` - Records a finding, on the declaration when there is one.
  - `_Walk.report(self, source: str) -> DecisionReport` - Builds the report; with nothing declared and nothing required the verdict is `unknown`.
  - `_Walk._not_examined(self) -> list[str]` - What the check cannot see: why the agent chose the action, whether a cited observation was in the model's context, and tools skipped for lack of a side-effect class.
  - `_Walk._summary(self, verdict: VerificationStatus, declared: int, examined: int) -> str` - One sentence with the verdict and the counts.
- `_tier(run_root: Path, run_id: str, given: SideEffectClass | None) -> tuple[SideEffectClass | None, str]` - The required class: the argument if given, else the first `decisions.required` ledger event, else none. · *Called by:* `developer_tools/decision_trace.py::verify_decisions`
  - `_Walk._check_links(self, item: _Declared) -> None` - Checks the requirements and assumptions a declaration names against the frozen catalog: a declaration that names none passes; one that names some when no catalog was frozen is reported as `NO_CATALOG` (UNKNOWN); each named requirement or assumption that the catalog lacks is reported.
- `decision_scope_digest(decision_id: str) -> str` - The digest an approval of a decision's assumption is bound to: the canonical hash of the decision it serves.
- `_catalog(workspace: Path | None, run_id: str) -> FrozenCatalog | None` - The catalog frozen for the run, or None when no workspace was given or the frozen catalog cannot be loaded.
- `_with_reasoning(report: DecisionReport, run_root: Path, run_id: str) -> DecisionReport` - The report with the reasoning of the turn that issued each problem's call, and of the turns that declared and carried out each decision, failing items first and at most `MAX_REFS_PER_REPORT` in all; a note says it enters no verdict.

---

### `developer_tools/decision_origin.py` - where the values of one tool call were first stated

*247 lines · depends on: `agent/model_recording.py`, `agent/model_replay.py`, `developer_tools/reasoning_trace.py`, `foundations/contracts.py` · used by: `developer_tools/attribute_root_cause.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** The turn that issued a bad call is often later than the turn that settled its values. `decision_origin` takes the values in the call's arguments (tokens that hold a digit or an underscore) and finds the first recorded turn that holds each, in what the model was shown, reasoned or answered. `attribute_root_cause` attaches it to the primary cause and the co-origins; `nailong-agent-sdk-dev decision-origin <run_root> <run_id> <tool_call_id>` prints it.

**Algorithms & invariants.** It judges no value: a value stated early is a place to look. `not-in-reasoning` says that every turn up to the call has readable reasoning and none mentions the value, so the stated reasoning does not explain it. `unknown` says a turn has no readable reasoning. Reasoning is the provider's report and is not proof of what made the model act; only a replay with a change (`assess-replay-repair`) tests that. A call that is wrong in plain words or by omission has no value to follow.

**Contents**

- **class `ValueBasis`** *(bases: StrEnum)* - `given` (shown to the model first), `stated-earlier`, `stated-at-call`, `not-in-reasoning` or `unknown`.
- **class `ValueOrigin`** *(bases: StrictModel)* - One value with its basis, the first turn that holds it and where in that turn.
  - fields: `value`, `basis`, `turn`, `venue`
- **class `DecisionOrigin`** *(bases: StrictModel)* - The call's turn, the earliest turn that stated a value the model had not been shown, whether every turn's reasoning was readable, the values, and the reasoning excerpt.
  - fields: `run_id`, `tool_call_id`, `call_turn`, `turn`, `settled`, `values`, `values_omitted`, `turns_without_reasoning`, `reasoning`, `summary`
- `decision_origin(run_root: Path, run_id: str, tool_call_id: str) -> DecisionOrigin | None` - The origin of a call's values, or None when no recorded turn issued it.
- `_origin(run_id: str, call_id: str, call_turn: int, wanted: set[str], first: dict[str, tuple[int, TextVenue]], unreasoned: list[int], texts: dict[int, tuple[str, str | None]]) -> DecisionOrigin` - Builds the report once the turn of the call is reached.
- `_basis(turn: int, venue: TextVenue, call_turn: int, gaps: bool) -> ValueBasis` - The basis of a value from where it was first seen.
- `_summary(call_id: str, call_turn: int, values: list[ValueOrigin], own: list[ValueOrigin], unreasoned: list[int]) -> str` - One or two sentences for the report.
- `_note(first: dict[str, tuple[int, TextVenue]], found: Iterable[str], turn: int, venue: TextVenue) -> None` - Keeps the first place of each value.
- `_tokens(value: Any) -> set[str]` - The values in a string or a nested structure.
- `_request(store: ModelTurnStore, envelope: ModelTurnEnvelope) -> Any` - A turn's request, or None when it cannot be read.
- `_response(store: ModelTurnStore, envelope: ModelTurnEnvelope) -> Any` - A turn's answer, or None when it cannot be read.
- `_arguments(turn: Any, call_id: str) -> Any` - The arguments of the named call in a turn, or None.

### `developer_tools/decision_sampling.py` - ask a model the same question again, and see which of its choices were not forced

*184 lines · depends on: `agent/model.py`, `agent/model_recording.py`, `agent/model_replay.py`, `foundations/contracts.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** A model given the same context twice that picks different arguments has shown the context did not determine them: where the answers differ there is a choice, and a choice the request did not settle is an assumption, declared or not. `sample_decision` takes one recorded turn of a run, gives its request to a model the host supplies several times and reports, for each argument of each call, the values that came back and how often, how often each agreed with what was recorded, and how often the calls' tool names agreed. Nothing is executed. `nailong-agent-sdk-dev sample-decision` runs it with `--model MODULE:ATTRIBUTE`. The mean spread is what an `EscalationScorer` can take as its `variance` input.

**Algorithms & invariants.** Each call's arguments are flattened to leaves named `tool#index/key/...`; an argument with one value in every sample is not a finding, though the model may still have assumed it. A sample that raises is counted and its error named (the first three are kept); a sample that answers without a call has no arguments, so its leaves are absent. The spread measures this model at its sampling settings on this request: it does not say which value is right, and a few samples estimate it roughly.

**Contents**

- `SAMPLING_SCHEMA_VERSION` is `agent-sdk-decision-sampling-v1`.
- **class `ArgumentSpread`** *(pydantic model; bases: StrictModel)* - One argument: its path, the values that came back and their counts (the five commonest), how many differ, the variability (one less the commonest value's share), the recorded value and the share of samples that agreed with it. · *Instantiated by:* `developer_tools/decision_sampling.py::sample_decision`
  - fields: `path`, `values`, `distinct`, `variability`, `recorded`, `agrees_with_recorded`
- **class `DecisionSamples`** *(pydantic model; bases: StrictModel)* - The result: samples answered and failed with the errors, the recorded tool names, how often the samples' tool names agreed, the arguments seen, the arguments that varied (most first), the mean variability and what was not examined. · *Instantiated by:* `developer_tools/decision_sampling.py::sample_decision`
  - fields: `schema_version`, `run_id`, `turn`, `samples`, `failed`, `errors`, `recorded_action`, `action_agreement`, `arguments_seen`, `spreads`, `variance`, `not_examined`, `summary`
- `sample_decision(run_root: Any, run_id: str, turn: int, model: AgentModel, *, samples: int=5) -> DecisionSamples` *(async)* - Gives a recorded turn's request to the model `samples` times; a turn that was not recorded or a sample count outside 1 to 100 raises `ValueError`.
- `_turn_of(response: AgentTurn | ModelTurnResponse) -> AgentTurn` - The turn inside a response wrapper.
- `_calls(turn: AgentTurn) -> list[tuple[str, dict[str, Any]]]` - The tool name and arguments of each call in a turn; none for a final answer.
- `_leaves(calls: list[tuple[str, dict[str, Any]]]) -> dict[str, str]` - Every argument leaf of the calls as canonical JSON, by path.
- `_walk(value: Any, path: str, found: dict[str, str]) -> None` - Adds the leaves of one value.
- `_summary(turn: int, answered: int, failed: int, varied: list[ArgumentSpread], seen: int) -> str` - One sentence of the result.

---

### `developer_tools/diagnose.py` - where a run first went wrong, what ended it and what it held up

*734 lines · depends on: `agent/retention.py`, `foundations/contracts.py`, `foundations/errors.py`, `observability/audit_log.py`, `observability/run_checkpoints.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `state/graph.py`, `state/graph_models.py`, `state/run_state_store.py` · used by: `developer_tools/__init__.py`, `developer_tools/attribute_failure.py`, `developer_tools/cli.py`, `developer_tools/decision_links.py` · not re-exported at the package root*

**Role in the workflow.** A failed run leaves its evidence in three places: telemetry events that name what happened, an audit transcript and, for a graph run, a run record whose blocked nodes name only their direct parent. `diagnose_run(run_root, run_id)` reads them without writing and answers: what ended the run (`terminal`), what went wrong first (`first_problem`, `first_error`), whether the evidence can be trusted (`integrity`: both chains and the terminal link) and, for a graph run, which nodes stopped it for their own reason (`graph.roots`) and which nodes each one held up (`blocked_descendants`), with the terminal finding of the agent run behind each root. The id is a telemetry run id or a graph run id (a graph run's controller events are recorded under it). `nailong-agent-sdk-dev diagnose-run` prints the model and exits 1 when `ok` is false. `open_ledgers` and `diagnose_open` expose the opened stores and the unbounded scan so `attribute_failure` can build on one pass.

**Contents**

- **class `DiagnosisFinding`** *(pydantic model; bases: StrictModel)* - One recorded event that says something did not go as intended: the telemetry sequence and event type, the iteration, `error` or `warning`, the typed code when the record carried one, a message of at most 600 characters, the subject (a tool or a gate), the run status for a terminal finding and a few bounded details (tool call id, verifier id, output digest). · *Instantiated by:* `developer_tools/diagnose.py::_checkpoint_failed`, `developer_tools/diagnose.py::_controller_cancelled`, `developer_tools/diagnose.py::_graph_executed`, `developer_tools/diagnose.py::_listener_failed` (+9 more)
  - fields: `sequence`, `event_type`, `iteration`, `severity`, `code`, `message`, `subject`, `status`, `terminal`, `details`
- **class `IntegrityDiagnosis`** *(pydantic model; bases: StrictModel)* - Whether the evidence of the run can be trusted: event and entry counts, the validity and first break of each chain and the state and sentence of the terminal cross-link. · *Instantiated by:* `developer_tools/diagnose.py::_integrity`
  - fields: `telemetry_events`, `audit_entries`, `telemetry_chain_valid`, `audit_chain_valid`, `telemetry_chain_failure`, `audit_chain_failure`, `terminal_link`, `terminal_link_detail`
  - `IntegrityDiagnosis.intact() -> bool` *(property)* - Property: both chains verify and the terminal link is not `broken`; an `absent` link (a run written before runs cross-linked their heads) is not a failure.
- **class `GraphRootFailure`** *(pydantic model; bases: StrictModel)* - A node that stopped a graph run for its own reason: its status, reason, failure code and diagnostics, the graph event that set the status, the agent run behind it, that run's terminal finding and first problem when its telemetry is present, and the nodes it held up, exactly those whose root causes include it (at most 100 listed, the rest counted). · *Instantiated by:* `developer_tools/diagnose.py::_root_failure`
  - fields: `node_id`, `status`, `reason`, `failure_code`, `diagnostics`, `graph_event_sequence`, `agent_run_id`, `agent_terminal`, `agent_first_problem`, `blocked_descendants`, `blocked_descendants_omitted`
- **class `GraphDiagnosis`** *(pydantic model; bases: StrictModel)* - The graph half of a diagnosis: node count, status counts, the roots (at most 50), how many distinct nodes a dependency blocked, the nodes that never finished (at most 50 listed) and the nodes blocked by a dependency that no root explains, which should be none. · *Instantiated by:* `developer_tools/diagnose.py::diagnose_graph`
  - fields: `run_id`, `node_count`, `status_counts`, `roots`, `roots_omitted`, `blocked_downstream`, `unfinished`, `unfinished_omitted`, `blocked_without_root`
- **class `RunDiagnosis`** *(pydantic model; bases: StrictModel)* - The answer: `verdict` (`completed`, `failed`, `blocked`, `cancelled` or `incomplete`), `ok` (completed and the evidence intact), one `summary` sentence, the `terminal` finding that ended the run, the `first_problem` of any severity and the `first_error`, up to 50 `findings` in sequence order, the integrity of the evidence and, for a graph run, the graph diagnosis or the reason its record could not be read. · *Instantiated by:* `developer_tools/diagnose.py::diagnose_open`
  - fields: `schema_version`, `run_id`, `verdict`, `ok`, `summary`, `terminal`, `first_problem`, `first_error`, `findings`, `findings_omitted`, `integrity`, `graph`, `graph_record_error`
- **class `OpenLedgers`** *(dataclass)* - The read-only stores of one run root, opened once for one run id: the resolved root, telemetry and audit (None when the root has no telemetry database) and the run store (None when the id has no graph record). Readers that need more than the diagnosis share it, so a root is not opened or scanned twice. · *Instantiated by:* `developer_tools/diagnose.py::open_ledgers`
  - fields: `run_root`, `telemetry`, `audit`, `runs`
- **class `Diagnosed`** *(dataclass)* - A diagnosis together with the unbounded `RunScan` and the rebuilt `StateGraph` (None without a readable graph record) it was drawn from, for readers that need more than the 50 findings the model keeps. · *Instantiated by:* `developer_tools/diagnose.py::diagnose_open`
  - fields: `diagnosis`, `scan`, `graph`
- `open_ledgers(run_root: Path, run_id: str) -> Iterator[OpenLedgers]` - Context manager: requires a run root that is a directory and a telemetry database or a graph record for the id (a `ValueError` naming the root, the database and the id otherwise), opens telemetry, audit and the run store read-only and closes the first two on exit. · *Called by:* `developer_tools/attribute_failure.py::attribute_failure`, `developer_tools/diagnose.py::diagnose_run`
- `diagnose_run(run_root: Path, run_id: str) -> RunDiagnosis` - Opens the ledgers with `open_ledgers` (so it requires a run root that is a directory and a telemetry database or the run's graph record) and returns the diagnosis of `diagnose_open` for a telemetry run id or a graph run id. · *Called by:* `developer_tools/cli.py::_diagnose_run`
- `diagnose_open(ledgers: OpenLedgers, run_id: str) -> Diagnosed` - Reads the run's events, loads its graph record, scans the events into findings, checks the chains and the terminal link when events exist, builds the graph diagnosis and the verdict and finally the summary sentence. An id with neither events nor a record raises, naming the retention tombstone when one pruned it. Returns the diagnosis with the scan and graph it used. · *Called by:* `developer_tools/attribute_failure.py::attribute_failure`, `developer_tools/diagnose.py::diagnose_run`
- `_unknown_run_message(run_root: Path, run_id: str) -> str` - `Run "<id>" is unknown: ...` naming both places looked in and both id kinds accepted, or, when a tombstone names the run, that it was pruned, when and at which head. · *Called within this file by:* `developer_tools/diagnose.py::diagnose_open`
- `_load_graph(runs: RunStateStore | None, run_id: str) -> tuple[StateGraph | None, str | None]` - Loads the run record and rebuilds its `StateGraph`; a record that cannot be read, fails its integrity check or does not rebuild comes back as `ExceptionType: message` instead of an exception. · *Called by:* `developer_tools/diagnose.py::diagnose_open`
- `_integrity(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, event_count: int) -> IntegrityDiagnosis` - Both chain checks, the audit entry count and the terminal link as an `IntegrityDiagnosis`. · *Called by:* `developer_tools/diagnose.py::diagnose_open`
- **class `RunScan`** *(dataclass)* - What one pass over a run's events found: every finding, the terminal finding and the final run status (None when no terminal event was recorded). · *Instantiated by:* `developer_tools/diagnose.py::scan_events`
  - fields: `findings`, `terminal`, `status`
- `scan_events(events: list[TelemetryEvent]) -> RunScan` - Walks the events once in sequence order, giving each event type to its extractor in `_EXTRACTORS`; a `run.terminated` finding is dropped when `agent.terminated` already says the same. · *Called by:* `developer_tools/attribute_failure.py::_root_decision`, `developer_tools/diagnose.py::_root_failure`, `developer_tools/diagnose.py::diagnose_open`
- `_details(event: TelemetryEvent) -> dict[str, Any]` - The `details` mapping of an agent lifecycle payload, empty when absent. · *Called by:* `developer_tools/diagnose.py::_listener_failed`, `developer_tools/diagnose.py::_model_cancelled`, `developer_tools/diagnose.py::_output_rejected`, `developer_tools/diagnose.py::_retrying` (+4 more)
- `_iteration(event: TelemetryEvent) -> int | None` - The iteration number of a payload, or None. · *Called by:* `developer_tools/diagnose.py::_listener_failed`, `developer_tools/diagnose.py::_model_cancelled`, `developer_tools/diagnose.py::_output_rejected`, `developer_tools/diagnose.py::_retrying` (+3 more)
- `_text(value: object, fallback: str) -> str` - A message cut to 600 characters, or the fallback when the value is not a non-empty string. · *Called within this file by:* `developer_tools/diagnose.py::_checkpoint_failed`, `developer_tools/diagnose.py::_controller_cancelled`, `developer_tools/diagnose.py::_listener_failed`, `developer_tools/diagnose.py::_output_rejected` (+5 more)
- `_code(value: object) -> str | None` - The value when it is a non-empty string, else None. · *Called by:* `developer_tools/diagnose.py::_checkpoint_failed`, `developer_tools/diagnose.py::_listener_failed`, `developer_tools/diagnose.py::_output_rejected`, `developer_tools/diagnose.py::_retrying` (+3 more)
- `_terminated(event: TelemetryEvent) -> list[DiagnosisFinding]` - `agent.terminated`: nothing for `completed`; otherwise the terminal finding with the status, reason and failure code (a cancelled run is a warning) and, when the event's `failure_details` name a tool or a call, the tool as subject and the call id in the details. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_run_terminated(event: TelemetryEvent) -> list[DiagnosisFinding]` - `run.terminated` of the task runner: a terminal finding from its status and reason, used when the agent recorded no terminal event of its own. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_verification(event: TelemetryEvent) -> list[DiagnosisFinding]` - `agent.verification-completed` with `passed` false: an error finding with the gate id, the failure code, the reason and the verifier id, kind and output digest. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_output_rejected(event: TelemetryEvent) -> list[DiagnosisFinding]` - `agent.output-rejected`: a warning with the schema code and the reason. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_tool_outcomes(event: TelemetryEvent) -> list[DiagnosisFinding]` - `agent.tool-batch-completed`: one finding per call that did not succeed, with the outcome's failure code and bounded message, the tool as subject and the call id in the details; a failed call is an error and a blocked one a warning. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_unusable_reply(event: TelemetryEvent) -> list[DiagnosisFinding]` - `agent.model-output-rejected`: a warning naming the error code and the attempt at which the model was asked again.
- `_retrying(event: TelemetryEvent) -> list[DiagnosisFinding]` - `agent.model-turn-retrying`: a warning naming the provider error code, the attempt and the delay. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_model_cancelled(event: TelemetryEvent) -> list[DiagnosisFinding]` - `agent.model-turn-cancelled`: a warning carrying the scalar fields of the cancellation outcome. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_listener_failed(event: TelemetryEvent) -> list[DiagnosisFinding]` - `agent.stream-listener-failed`: a warning with the exception type and message. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_checkpoint_failed(event: TelemetryEvent) -> list[DiagnosisFinding]` - `run.checkpoint-failed`: a warning with the error code or type and the message. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_graph_executed(event: TelemetryEvent) -> list[DiagnosisFinding]` - `graph.executed` that is not `completed`: an error naming the failed and the blocked node ids. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_stage_failure(event: TelemetryEvent) -> list[DiagnosisFinding]` - `controller.stage-failure`: an error carrying the controller's reason. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_controller_cancelled(event: TelemetryEvent) -> list[DiagnosisFinding]` - `controller.cancelled`: a warning with the reason. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_provenance(event: TelemetryEvent) -> list[DiagnosisFinding]` - `provenance.checked` with status `rejected`: an error. · *Called by:* `developer_tools/diagnose.py::<module>`
- `_agent_verdict(status: str | None) -> Verdict` - `incomplete` with no terminal event, `completed`, `blocked` or `cancelled` for those statuses and `failed` for any other. · *Called by:* `developer_tools/diagnose.py::diagnose_open`
- `diagnose_graph(run_id: str, graph: StateGraph, telemetry: TelemetryStore | None=None) -> GraphDiagnosis` - Takes as roots `StateGraph.failure_roots()`, orders them by the last graph event that set their status and caps them at 50, inverts `root_cause_sets()` once into the nodes each root holds up, counts the distinct nodes a dependency blocked (`blocked_downstream`) and lists the unfinished nodes and the dependency-blocked nodes whose root set is empty. It works on an in-memory graph; telemetry is optional and only adds each agent's terminal finding. · *Called by:* `developer_tools/diagnose.py::diagnose_open`
- `_root_failure(node_id: str, graph: StateGraph, status: GraphNodeStatus, last_event: dict[tuple[str, str], int], telemetry: TelemetryStore | None, held: dict[str...` - One root: its result, the nodes it held up (taken from the inverted root sets, capped at 100 with the rest counted) and, through the `agent-run:` diagnostic and that run's telemetry, the agent's terminal finding and first problem. · *Called by:* `developer_tools/diagnose.py::diagnose_graph`
- `_graph_verdict(graph: GraphDiagnosis) -> Verdict` - `failed` when any node failed, else `cancelled`, `blocked`, `incomplete` (nodes still unfinished) or `completed`. · *Called by:* `developer_tools/diagnose.py::diagnose_open`
- `_summary(run_id: str, verdict: Verdict, terminal: DiagnosisFinding | None, first_problem: DiagnosisFinding | None, first_error: DiagnosisFinding | None, gr...` - One bounded sentence: the evidence problem first when it is not intact, then what ended the run or the first root and what it held up, then the first error, or a recoverable problem of a completed run, when it differs. · *Called within this file by:* `developer_tools/diagnose.py::diagnose_open`
- `_code_suffix(finding: DiagnosisFinding) -> str` - ` (CODE)` for a finding that has a code, else nothing. · *Called by:* `developer_tools/diagnose.py::_summary`
- `_graph_sentence(run_id: str, verdict: Verdict, graph: GraphDiagnosis) -> str` - The first root with its status, code and reason, how many other nodes stopped independently and how many distinct nodes were blocked downstream (`blocked_downstream`, not the sum over roots, which would count a node once per root holding it). · *Called within this file by:* `developer_tools/diagnose.py::_summary`

**Algorithms & invariants.** A finding is produced only for the event types in `_EXTRACTORS`; everything else is background. Errors are a failed terminal event, a rejected verification, a failed tool call, a graph execution that failed or blocked, a stage failure and a rejected provenance contract; warnings are a cancelled run, a blocked tool call, a rejected candidate output, a retried or cancelled model turn, a failed stream listener, a failed checkpoint and a cancelled controller. A recovered failure is still a finding: a run can be `completed` and `ok` with a `first_error` from an earlier iteration. The verdict comes from the graph record when there is one (failed, then cancelled, blocked, incomplete, completed) and from the terminal event otherwise; `ok` also needs both chains to verify and a terminal link that is not broken. The reason of a tool call that never ran (bad arguments, a hook denial) is in the ledger only because `tool-batch-completed` carries each failed outcome's code and a message of at most 300 characters; a call that ended the run before the batch completed (an undeclared tool, a missing executor, a timeout) is named by the `terminated` event's `failure_details`; a run recorded before that has the status and code alone. The nodes a root held up are the nodes whose root causes include it (`StateGraph.root_cause_sets`), not the nodes reachable from it, so a failed fan-in parent, which does not block, holds up nothing. Output is bounded: 50 findings, 50 roots, 100 listed descendants per root and 50 unfinished nodes, each with the count left out. Nothing is written: telemetry and audit open read-only, `RunStateStore(read_only=True)` creates no directory, and the only files a read can add are SQLite's own `-wal` and `-shm` side files, as `inspect_run` does. Cost is linear in the events and in the graph's nodes plus edges: about 0.2 s for a graph of 5,000 nodes with 4,700 blocked, where recomputing each blocked node's causes separately took 50 s.

---

### `developer_tools/inspect.py` - read-only run evidence inspection

*226 lines · depends on: `agent/retention.py`, `foundations/contracts.py`, `foundations/errors.py`, `foundations/identifiers.py`, `memory/context_projection.py`, `observability/audit_log.py`, `observability/telemetry_store.py`, `state/project_state_store.py`, `tools/artifacts.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** Verifies the telemetry and audit chains of one run, and the artifact write history of the workspace a task run left behind, and summarises event types, statuses and metric availability from every event; `verify_project_evidence` cross-checks a project's recorded tool-result hashes against the result journal. Both open the stores read-only, so a mistyped path creates nothing.

**Contents**

- **class `RunInspection`** *(pydantic model; bases: StrictModel)* - Chain validity flags with the first failure of each chain, the verdict on the artifact write history (`artifact_history_valid` is None when the run left no workspace, and `artifact_history_failure` names the first broken line), event and metric counts, breakdowns, audit entry count and an evidence report with event hashes. · *Instantiated by:* `developer_tools/inspect.py::inspect_run`
  - fields: `schema_version`, `run_id`, `telemetry_chain_valid`, `audit_chain_valid`, `telemetry_chain_failure`, `audit_chain_failure`, `artifact_history_valid`, `artifact_history_failure`, `event_count`, `metric_count`, `event_types`, `statuses`, `metric_availability`, `audit_entry_count`, `report`
- **class `EvidenceMismatch`** *(pydantic model; bases: StrictModel)* - One recorded tool-result handle that disagrees with the journal: the evidence id, the project-state revision that recorded it, the recorded hash, the hash the journal file produces (None if unreadable) and a reason naming both. · *Instantiated by:* `developer_tools/inspect.py::verify_project_evidence`
  - fields: `evidence_id`, `revision`, `recorded_hash`, `journal_hash`, `reason`
- **class `EvidenceVerification`** *(pydantic model; bases: StrictModel)* - Project id, how many distinct tool-result evidence records were checked, `verified` (true when none mismatched) the mismatches and how many handles were accepted through a retention tombstone (`pruned`). · *Instantiated by:* `developer_tools/inspect.py::verify_project_evidence`
  - fields: `schema_version`, `project_id`, `checked`, `verified`, `mismatches`, `pruned`
- `verify_project_evidence(run_root: Path, project_id: str) -> EvidenceVerification` - Opens the project-state store read-only (an unknown project or run root raises), walks every event's `tool-result-handle` evidence once per distinct (id, hash) and recomputes each handle's hash from `.agent-tool-results/` with `journal_content_hash`; a missing, corrupt or different file becomes an `EvidenceMismatch`. Detects journal files overwritten after the evidence was recorded. A handle whose journal file is gone is accepted when a retention tombstone names it with the hash the project state recorded (counted in `pruned`); it is a mismatch when the hashes differ, when no tombstone names it or when the tombstone chain is broken (the reason says so). · *Called by:* `developer_tools/cli.py::_verify_evidence`
- `inspect_run(run_root: Path, run_id: str) -> RunInspection` - Requires an existing run root with a telemetry database (otherwise a `ValueError` naming the root or database), opens the stores read-only, streams every event of the run (page by page), reads all metrics and counts every audit entry, verifies both chains, checks the artifact write history of `workspaces/<run id>` when that workspace holds an artifact store, and builds the summary; an unknown run raises. A root without audit logs reports zero entries and gets no audit directory. · *Called by:* `developer_tools/cli.py::_inspect_run`
- `_artifact_history(run_root: Path, run_id: str) -> HistoryCheck | None` - The `ArtifactStore.verify_history()` verdict for `workspaces/<run id>` under the run root, opened read-only; None when that workspace has no `.agent-artifacts` directory. · *Called by:* `developer_tools/inspect.py::inspect_run`
- `_unknown_run_message(run_root: Path, run_id: str) -> str` - `Telemetry run "<id>" is unknown.`, or, when a retention tombstone names the run, that it was pruned, when, by which tombstone, and how many events it held and the hash they ended at. · *Called within this file by:* `developer_tools/inspect.py::inspect_run`
- `_counts(values: Iterable[str]) -> dict[str, int]` - Sorted occurrence counts of an iterable of strings. · *Called by:* `developer_tools/inspect.py::inspect_run`
- `_sorted(counts: Counter[str]) -> dict[str, int]` - A counter as a dict sorted by key. · *Called by:* `developer_tools/inspect.py::_counts`, `developer_tools/inspect.py::inspect_run`

---

### `developer_tools/lineage_records.py` - the inputs and artifact reads a run's journal holds, typed

*404 lines · depends on: `developer_tools/attribute_defect.py`, `foundations/contracts.py`, `foundations/hashing.py`, `memory/context_projection.py`, `tools/artifacts.py` · used by: `developer_tools/attribute_lineage.py`, `developer_tools/lineage_walk.py`, `developer_tools/attribute_root_cause.py` · not re-exported at the package root*

**Role in the workflow.** The record layer under the trace: it turns journal records into typed inputs and matches each artifact read with the stored versions that could have served it. Every successful result counts as an input. A file read that no recorded version explains is an `unregistered-file`, because something outside the records wrote it.

**Contents**

- **class `InputKind`** *(enum; bases: StrEnum)* - What brought the data: a stored artifact, a stored result fetched again, a command output, a fetched page, a search, a file read that no recorded version matches, another agent's answer, something a tool gave back from an agent's memory, or the result of any other tool.
  - members: `ARTIFACT`, `STORED_RESULT`, `PROCESS_OUTPUT`, `WEB_FETCH`, `WEB_SEARCH`, `UNREGISTERED_FILE`, `AGENT_ANSWER`, `TOOL_RESULT`
- **class `FlowBasis`** *(enum; bases: StrEnum)* - `observed` or `inferred`.
  - members: `OBSERVED`, `INFERRED`
- **class `FlowRelationKind`** *(enum; bases: StrEnum)* - `precedes` or `verbatim-containment`.
  - members: `PRECEDES`, `VERBATIM_CONTAINMENT`
- **class `OriginKind`** *(enum; bases: StrEnum)* - `artifact-write`, `external-input`, `agent-message` (the defect began in the answer of another agent run) or `none`.
  - members: `ARTIFACT_WRITE`, `EXTERNAL_INPUT`, `AGENT_MESSAGE`, `NONE`
- **class `InputRef`** *(pydantic model; bases: StrictModel)* - One retrieval a run made, as the journal recorded it: kind, basis (always observed), position, handle, tool, call id, the source (a template name, a URL, a query or a handle), the SHA-256 of the canonical output, for a stored result the handle, tool and call it was derived from, for another agent's answer the run that gave it, whether the result check rejected it, and `in_arguments`: the arguments of the same call already fail the check, so the result may only echo them. `memory_refs` names the remembered items in the result that fail the check on their own. · *Instantiated by:* `developer_tools/lineage_records.py::_classify`
  - fields: `kind`, `basis`, `position`, `handle_id`, `tool`, `tool_call_id`, `source`, `content_sha256`, `derived_from_handle`, `derived_from_tool`, `derived_from_call_id`, `derived_from_run_id`, `defective`, `in_arguments`
- **class `FlowRelation`** *(pydantic model; bases: StrictModel)* - How an input and a later write of the same run relate: kind, basis, `causal` (false in every relation the module makes), the input and write call ids, the path and a sentence on the evidence. · *Instantiated by:* `developer_tools/lineage_records.py::_relations`
  - fields: `kind`, `basis`, `causal`, `input_call_id`, `write_call_id`, `write_path`, `detail`
- **class `LineageRead`** *(pydantic model; bases: StrictModel)* - One journaled read of an artifact and every version that could have served it as `DefectWriter` candidates, whether it was defective and why no version matched. · *Instantiated by:* `developer_tools/lineage_records.py::_reads`
  - fields: `position`, `handle_id`, `tool`, `tool_call_id`, `path`, `artifact_id`, `candidates`, `defective`, `unmatched_reason`
  - `LineageRead.unique() -> bool` *(property)* - Property: true when exactly one version could have served the read.
- **class `LineageHop`** *(pydantic model; bases: StrictModel)* - A run on the path, how many reads and retrievals it made, the defective artifact read or defective input that led out of it, and whether that read was ambiguous. · *Instantiated by:* `developer_tools/lineage_walk.py::LineageTracer`
  - fields: `run_id`, `reads`, `defective_read`, `defective_input`, `ambiguous`
- **class `_Index`** *(dataclass)* - The store with its versions indexed by artifact id and by path. · *Instantiated by:* `developer_tools/lineage_records.py::_index`
- **class `_Entry`** *(dataclass)* - One journaled call of a run: position, handle, tool, call id, arguments and result.
  - `_Entry.output() -> dict[str, Any]` *(property)* - Property: the result's `output` when it is an object, else an empty one.
  - `_Entry.succeeded() -> bool` *(property)* - Property: whether the call's status was `succeeded`.
- `_entries(journal: FileToolResultJournal, run_id: str) -> list[_Entry]` - The journal records of a run as entries, skipping any without a call and a result. · *Called by:* `developer_tools/lineage_walk.py::LineageTracer`
- `_inputs(journal: FileToolResultJournal, entries: list[_Entry], check: ResultCheck | None, unmatched_reads: Mapping[int, str | None] | None=None) -> list[InputRef]` - Every successful result that brought data into the run, each checked when a check is given; `unmatched_reads` are the file reads no recorded version explains, which become `unregistered-file` inputs. · *Called by:* `developer_tools/lineage_walk.py::LineageTracer._read_all`
- `_classify(journal: FileToolResultJournal, entry: _Entry) -> InputRef | None` - Names the kind of input a call was. A tool with no kind of its own is a `tool-result`; `None` is returned only for a call that writes or that is covered as an artifact read.
- `_original(journal: FileToolResultJournal, handle: str | None) -> dict[str, Any] | None` - The journal record behind a handle, or `None` when it cannot be read.
- `_checked_subject(journal: FileToolResultJournal, entry: _Entry, ref: InputRef) -> tuple[str, dict[str, Any], dict[str, Any]]` - What the result check is given: the call itself, or for a stored result the original call and result it re-fetched.
- `_text(value: object) -> str | None` - A non-empty string or `None`.
- `_index(store: ArtifactStore) -> _Index` - Indexes every version of every path by artifact id and by path. · *Called by:* `developer_tools/lineage_walk.py::LineageTracer`
- `_reads(entries: list[_Entry], index: _Index, check: ContentCheck) -> list[LineageRead]` - The successful artifact reads in a run's journal with their candidate versions and verdicts. · *Called by:* `developer_tools/lineage_walk.py::LineageTracer`
- `_served(tool: str, arguments: dict[str, Any], output: dict[str, Any], index: _Index) -> list[tuple[str | None, str | None, list[ArtifactVersion], str | None]]` - The (path, artifact id, versions, reason) each read call could have been served from. · *Called by:* `developer_tools/lineage_records.py::_reads`
- `_by_artifact(artifact_id: object, index: _Index) -> tuple[str | None, str | None, list[ArtifactVersion], str | None]` - The versions that wrote one artifact id, or the reason there are none. · *Called by:* `developer_tools/lineage_records.py::_served`
- `_window(store: ArtifactStore, version: ArtifactVersion, offset: int, count: int) -> list[str]` - The lines of a version that a `read_file` window would have returned. · *Called by:* `developer_tools/lineage_records.py::_served`
- `text_fails(check: ResultCheck, tool: str, value: dict[str, Any] | str) -> bool` - Whether arguments, a task text or an answer fail the caller's result check. The same check is run on an empty value first: a check that rejects even that (it demands something be present) says nothing about the text, and the answer is False. · *Called by:* `developer_tools/lineage_walk.py::LineageTracer._given`, `developer_tools/attribute_root_cause.py::_result_candidates`
- `failing_memory(check: ResultCheck, tool: str, output: object) -> list[str]` - The remembered items of a tool result that fail a check on their own. A tool that answers from an agent's memory names each item it returns in `memory_ref`. · *Called by:* `developer_tools/lineage_records.py::_inputs`, `developer_tools/attribute_root_cause.py::_result_candidates`
- `_base(entry: _Entry) -> dict[str, Any]` - The fields every `InputRef` of an entry shares: position, handle, tool, call id and content digest.

---

### `developer_tools/lineage_walk.py` - follow every defective input of a run to the origin its records support

*506 lines · depends on: `developer_tools/agent_handoffs.py`, `developer_tools/attribute_defect.py`, `developer_tools/lineage_records.py`, `foundations/contracts.py`, `foundations/hashing.py`, `memory/context_projection.py` · used by: `developer_tools/attribute_lineage.py` · not re-exported at the package root*

**Role in the workflow.** `LineageTracer.trace` walks from a run to one origin: at each run it takes the first defective input that arrived before the write being explained. `LineageTracer.others` then follows every defective input those paths left aside, at most `MAX_PATHS` (200) of them. An input whose own arguments already fail the check is not taken for a source. An origin that came after other defective data of the same run carries `may_repeat_call`, because it may only pass that data on.

**Contents**

- **class `LineageOrigin`** *(pydantic model; bases: StrictModel)* - Another place a defect entered: kind, run, writer or input, the run and call it was reached from, how many hops away, whether it is ambiguous, the earlier call it may repeat and the reason.
  - fields: `kind`, `run_id`, `writer`, `input`, `reached_from_run`, `reached_from_call`, `hops`, `ambiguous`, `may_repeat_call`, `reason`
- **class `TracedPath`** *(dataclass)* - One path upstream: its hops, where and why it ended, whether everything at its end was checked and whether it returned to a run already on it.
- **class `_Branch`** *(dataclass)* - One defective artifact read or input of a run, with its position.
  - `_Branch.call_id(self) -> str` *(property)* - The call that brought it in.
  - `_Branch.source(self) -> tuple[object, ...]` *(property)* - What it came from, so two reads of the same version are followed once.
- **class `_Received`** *(dataclass)* - What a run received: its entries, the defective branches in order, the echoed inputs, how many inputs were not checked and notes on the task text.
- **class `_Visit`** *(dataclass)* - A run a path passed and the branch it took there, kept so the others can be followed.
- **class `HandoffLinks`** - Which run another agent's answer came from.
  - `HandoffLinks.__init__(self, run_root: Path) -> None` - Loads the recorded handoffs once.
  - `HandoffLinks.received(self, run_id: str) -> AgentHandoff | None` - The handoff that started a run.
  - `HandoffLinks.answering(self, run_id: str, entry: _Entry) -> list[str]` - The runs whose answers a tool result may carry: those started by that call, or named by its `agent_run_id`.
- **class `LineageTracer`** - The walk over one run root, with each run's records read once.
  - `LineageTracer.__init__(self, journal: FileToolResultJournal, index: _Index, is_defective: ContentCheck, is_defective_result: ResultCheck | None, links: HandoffLinks, max_depth: int) -> None` - Keeps the stores, checks and depth limit.
  - `LineageTracer.entries(self, run_id: str) -> list[_Entry]` - A run's journal entries, cached.
  - `LineageTracer.trace(self, run_id: str, *, start: _Branch | None=None, before: int | None=None, path: frozenset[str]=frozenset(), depth: int=0) -> TracedPath` - One path upstream from a run, or from one of its branches.
  - `LineageTracer.others(self, main: TracedPath) -> list[LineageOrigin]` - Every further origin, each once; sets `truncated` at the path limit.
  - `LineageTracer._other(self, visit: _Visit, branch: _Branch, traced: TracedPath) -> LineageOrigin` - A finished path as a `LineageOrigin`.
  - `LineageTracer._may_repeat(self, traced: TracedPath) -> str | None` - The first defective input the origin's run received before it, if any.
  - `LineageTracer._receive(self, run_id: str, before: int | None) -> _Received` - What the run had received before a position.
  - `LineageTracer._read_all(self, run_id: str) -> _Received` - Reads, types and checks everything a run received.
  - `LineageTracer._given(self, run_id: str) -> tuple[list[InputRef], list[str], int]` - The earlier answers a run was started with that fail the check, a note when the task text fails it, and how many answers could not be read.
  - `LineageTracer._answers(self, run_id: str, ref: InputRef) -> list[InputRef]` - Turns a defective result that carries other agents' answers into one input per answer that fails the check.
  - `LineageTracer._end_at_run(self, traced: TracedPath, run_id: str, received: _Received) -> None` - Ends a path at a run with no defective input and says what was not checked.
  - `LineageTracer._follow_read(self, traced: TracedPath, run_id: str, received: _Received, read: LineageRead, path: frozenset[str]) -> tuple[str, int | None] | None` - Moves to the run that wrote the version read, or ends the path.
  - `LineageTracer._follow_input(self, traced: TracedPath, run_id: str, received: _Received, ref: InputRef | None, path: frozenset[str]) -> tuple[str, int | None] | None` - Moves to the answering run or the run that stored the result, or ends at the call.
  - `LineageTracer._files_behind(self, ref: InputRef) -> FilesBehindResult | None` - The files the tool said it read, compared with the nearest passing result; None without a result check or without noted files.
  - `LineageTracer._follow_files(self, traced: TracedPath, ref: InputRef, files: FilesBehindResult, path: frozenset[str]) -> tuple[str, int | None] | None` - Goes on to the write behind the one file that had to change. With several such files the path ends at the tool call, unsettled, and the reason names them.
  - `LineageTracer._position(self, run_id: str, call_id: str | None) -> int | None` - The position of a call in its run.
- `_unchecked(count: int) -> list[str]` - The sentence on inputs nothing checked, or nothing.
- `_origin_key(traced: TracedPath) -> tuple[object, ...]` - Identifies an origin so it is listed once.

---

### `developer_tools/matcher_calibration.py` - fit the audit's word-share thresholds to pairs of texts a person or a specification labelled

*273 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `foundations/proportions.py`, `developer_tools/assumption_bench.py`, `developer_tools/assumption_match.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** The audit's word-share bars were chosen by hand. Here each is chosen from pairs of texts someone labelled the same choice or different ones: a declaration and a finding for the covering bar, two findings for the grouping bars. For every candidate value the record keeps the counts, precision with a Wilson lower bound, recall and F1, and which value was chosen and why. It is sealed with a digest, `audit-assumptions --calibration` refuses one whose content no longer hashes to it, and the audit reports the digest so a result names the thresholds that produced it. `calibrate-matcher` runs it from a pairs file or from the results of an assumption benchmark.

**Algorithms & invariants.** A pair is predicted the same when the overlap of its words reaches the threshold. Without a precision floor the value with the best F1 is chosen (the higher on a tie); with `min_precision`, the value with the best recall among those at or above it, and none if none reaches it. A kind with fewer than 20 same pairs or 20 different pairs is left at its starting value and says so, so a threshold is never fitted to a handful of pairs. A kind with no pairs is not listed. `pairs_from_bench` labels pairs with the benchmark's markers, so it measures the matcher against the specification author's words, which share their vocabulary with the texts: a threshold fitted that way is optimistic, and pairs a person labelled are a better reference. Findings from the benchmark carry no atom, so only the cross-atom grouping bar is fitted from them.

**Contents**

- `MATCHER_CALIBRATION_SCHEMA` is `agent-sdk-matcher-calibration-v1`.
- `DEFAULT_GRID` is the values 0.10 to 1.00 in steps of 0.05, and `MIN_PER_CLASS` is `20`.
- **class `MatchKind`** *(enum; bases: StrEnum)* - Which threshold a pair informs: coverage, slot_aligned, same_atom or cross_atom.
  - members: `COVERAGE`, `SLOT_ALIGNED`, `GROUPING_SAME_ATOM`, `GROUPING_CROSS_ATOM`
- **class `LabelledPair`** *(pydantic model; bases: StrictModel)* - Two texts and whether they are about the same choice. · *Instantiated by:* `developer_tools/matcher_calibration.py::pairs_from_bench`
  - fields: `kind`, `left`, `right`, `same`
- **class `ThresholdPoint`** *(pydantic model; bases: StrictModel)* - The counts and rates if a threshold were set at one value. · *Instantiated by:* `developer_tools/matcher_calibration.py::_point`
  - fields: `threshold`, `true_positives`, `false_positives`, `false_negatives`, `true_negatives`, `precision`, `precision_low`, `recall`, `f1`
- **class `KindCalibration`** *(pydantic model; bases: StrictModel)* - What the pairs of one kind say about its threshold: the counts, whether there were enough, the value chosen and a note. · *Instantiated by:* `developer_tools/matcher_calibration.py::_calibrate_kind`
  - fields: `kind`, `positives`, `negatives`, `sufficient`, `chosen`, `points`, `note`
- **class `MatcherCalibration`** *(pydantic model; bases: StrictModel)* - The thresholds to use and the evidence for each, sealed by a digest. · *Instantiated by:* `developer_tools/matcher_calibration.py::MatcherCalibration.seal`
  - fields: `schema_version`, `source`, `thresholds`, `kinds`, `min_precision`, `digest`
  - `MatcherCalibration.seal(thresholds: MatchThresholds, kinds: list[KindCalibration], *, source: str | None, min_precision: float | None) -> MatcherCalibration` *(staticmethod)* - The record with its digest. · *Called by:* `developer_tools/matcher_calibration.py::calibrate_matcher`
  - `MatcherCalibration.verified(self) -> MatcherCalibration` - This record, or `ValueError` naming both digests if its content no longer hashes to its own. · *Called by:* `developer_tools/cli.py::_audit_assumptions`
- `calibrate_matcher(pairs: Sequence[LabelledPair], *, base: MatchThresholds | None=None, min_precision: float | None=None, grid: Sequence[float]=DEFAULT_GRID, min_per_class: int=MIN_PER_CLASS, source: str | None=None) -> MatcherCalibration` - Chooses each threshold the pairs speak to, leaving the others as in `base`; a floor or grid value out of range raises `ValueError`. · *Called by:* `developer_tools/cli.py::_calibrate_matcher`
- `pairs_from_bench(spec: BenchSpec, results: Sequence[TaskResult]) -> list[LabelledPair]` - Labelled pairs from a benchmark's results, by which facts' markers each text holds. · *Called by:* `developer_tools/cli.py::_calibrate_matcher`
  - `pairs_from_bench.facts(text: str) -> set[str]` - The ids of the facts whose markers are in the text.
- `_compare(first: set[str], second: set[str]) -> bool | None` - Whether two sets of fact ids share one, or None when either is empty.
- `_calibrate_kind(kind: MatchKind, scored: list[tuple[float, bool]], grid: list[float], min_precision: float | None, min_per_class: int) -> KindCalibration` - Chooses one threshold from the overlap and label of each pair. · *Called by:* `developer_tools/matcher_calibration.py::calibrate_matcher`
- `_point(threshold: float, scored: list[tuple[float, bool]]) -> ThresholdPoint` - The counts and rates at one threshold. · *Called by:* `developer_tools/matcher_calibration.py::_calibrate_kind`

### `developer_tools/model_record.py` - check that a run's recorded model turns are intact

*339 lines · depends on: `agent/model_recording.py`, `agent/model_replay.py`, `foundations/contracts.py`, `foundations/hashing.py`, `memory/context_projection.py` · used by: `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** Replay is only as good as the record it serves. This check says whether the record is whole before anyone relies on it, and what it costs to keep.

**Algorithms & invariants.** Each envelope must name the one before it, hash to its own digest and not go back in turn number; each request must reassemble from its stored parts to the digest the envelope carries; each response must exist and hash to its name; each tool result a request showed the model must be in the journal with the hash, size, call id and tool name the request carried. A pass says the record is consistent with itself and the journal, not that a provider received those requests or signed those responses.

**Contents**

- **class `ModelRecordProblemKind`** *(StrEnum; bases: StrEnum)* - What the check can find: a broken chain, an altered envelope, a missing or altered body, a request that does not reassemble to its digest, a turn out of order, a tool result the journal does not hold, that changed or that the request showed as another call, and a failed call whose request is missing or does not hash to its digest.
  - members: `CHAIN_BROKEN`, `ENVELOPE_ALTERED`, `BODY_MISSING`, `BODY_ALTERED`, `REQUEST_MISMATCH`, `TURN_OUT_OF_ORDER`, `RESULT_NOT_IN_JOURNAL`, `RESULT_ALTERED`, `RESULT_MISMATCH`
- **class `ModelRecordProblem`** *(pydantic model; bases: StrictModel)* - One finding with its kind, detail, position in the chain and turn.
  - fields: `kind`, `detail`, `position`, `turn`
- **class `ModelRecordFootprint`** *(pydantic model; bases: StrictModel)* - What keeping the record costs: bytes in the ledger and in the store against the size of every request and response written out whole, the fraction saved and how many turns carry a wire-body digest.
  - fields: `ledger_bytes`, `stored_bytes`, `logical_bytes`, `saved_fraction`, `turns_with_wire_digest`
- **class `ModelRecordReport`** *(pydantic model; bases: StrictModel)* - Whether the record is intact, with counts, the footprint, findings and what was not examined; a run with no recorded turn is not intact.
  - fields: `schema_version`, `run_id`, `ok`, `turns`, `results_checked`, `footprint`, `problems`, `problems_omitted`, `not_examined`, `summary`
- `verify_model_record(run_root: Path, run_id: str) -> ModelRecordReport` - Recomputes each envelope, follows the chain, loads and reassembles each body, and checks the tool results each request showed against the journal by hash, size, call id and tool name. Reads only. · *Called by:* `developer_tools/cli.py::main`
- `_ledger_problems(run_root: Path, run_id: str, recorded: bool) -> list[ModelRecordProblem]` - When turns were recorded, a finding if the telemetry ledger that holds the envelopes fails its own chain, so the envelopes cannot be trusted. · *Called by:* `developer_tools/model_record.py::verify_model_record`
- `_failed_call_problems(store: ModelTurnStore, failure: ModelCallFailure, position: int, problems: list[ModelRecordProblem]) -> None` - Reads the request a failed call was given from the store and adds a problem if it is missing or does not hash to the recorded digest. · *Called by:* `developer_tools/model_record.py::verify_model_record`
- `_envelope_problems(envelope: ModelTurnEnvelope, position: int, previous: str | None, last_turn: int) -> list[ModelRecordProblem]` - The chain, hash and order findings of one envelope. · *Called by:* `developer_tools/model_record.py::verify_model_record`
- `_request(store: ModelTurnStore, envelope: ModelTurnEnvelope, position: int, problems: list[ModelRecordProblem], stored: set[str]) -> dict[str, Any] | None` - Loads and reassembles one request and checks it against the envelope's digest. · *Called by:* `developer_tools/model_record.py::verify_model_record`
- `_response(store: ModelTurnStore, envelope: ModelTurnEnvelope, position: int, problems: list[ModelRecordProblem], stored: set[str]) -> dict[str, Any] | None` - Loads one response body or records why it cannot be loaded. · *Called by:* `developer_tools/model_record.py::verify_model_record`
- `_results(request: dict[str, Any], journal: FileToolResultJournal, position: int, turn: int, problems: list[ModelRecordProblem], *, names: bool=True) -> int` - Checks each tool result a request shows the model against the journal; on a redacted record only the hash and size, since redaction may have rewritten names. · *Called by:* `developer_tools/model_record.py::verify_model_record`
- `_problem(kind: ModelRecordProblemKind, position: int, turn: int, detail: str) -> ModelRecordProblem` - Builds a finding. · *Called by:* `developer_tools/model_record.py::verify_model_record`
- `_chain(expected: str | None, found: str | None) -> str` - The sentence for a broken link. · *Called by:* `developer_tools/model_record.py::_envelope_problems`
- `_summary(run_id: str, envelopes: list[ModelTurnEnvelope], problems: list[ModelRecordProblem], checked: int) -> str` - One sentence with the counts. · *Called by:* `developer_tools/model_record.py::verify_model_record`
- `_reasoning(store: ModelTurnStore, envelope: ModelTurnEnvelope, position: int, problems: list[ModelRecordProblem], stored: set[str]) -> dict[str, Any] | None` - Loads the reasoning body an envelope names, if any: a removed one is `body-missing`, one that no longer hashes to its name is `body-altered`, and one whose kind or length is not what the envelope records is `reasoning-mismatch`; None for an envelope that names none.

---

### `developer_tools/quality.py` - closed Ruff quality check

*92 lines · depends on: `foundations/contracts.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** Runs `ruff check` (F401, F811, E, F, I, UP) and optionally `ruff format --check` over the checkout's `src`, `tests`, `examples` and `scripts` directories.

**Contents**

- **class `RuffUnavailableError`** *(exception; bases: RuntimeError)* - Ruff is not on PATH; the CLI reports it as an operational error. · *Instantiated by:* `developer_tools/quality.py::check_source_quality`
- **class `QualityCheckReport`** *(pydantic model; bases: StrictModel)* - Checked paths, pass flag, return code, diagnostics text and whether the formatter ran. · *Instantiated by:* `developer_tools/quality.py::check_source_quality`
  - fields: `schema_version`, `checkout_root`, `checked_paths`, `passed`, `return_code`, `diagnostics`, `formatter_checked`
- `check_source_quality(checkout_root: Path, *, check_format: bool=True) -> QualityCheckReport` - Requires `ruff` on PATH (`RuffUnavailableError` otherwise) and a checkout containing `src/nailong_agent_sdk`; runs the commands in order and stops at the first failure, decoding Ruff's output as UTF-8 with replacement so a non-ASCII diagnostic is reported faithfully on any locale. · *Called by:* `developer_tools/cli.py::_quality`
- `_checked_paths(root: Path) -> list[str]` - The existing standard directories; raises quoting the root when the package directory is absent. · *Called by:* `developer_tools/quality.py::check_source_quality`

---

### `developer_tools/reasoning_retention.py` - remove the reasoning bodies of a finished run that nothing is likely to need, and say so

*334 lines · depends on: `agent/model_recording.py`, `agent/model_replay.py`, `developer_tools/attribute_lineage.py`, `developer_tools/decision_records.py`, `developer_tools/diagnose.py`, `developer_tools/model_record.py`, `developer_tools/reasoning_trace.py`, `foundations/contracts.py`, `foundations/hashing.py`, `memory/context_projection.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** Reasoning is the largest thing the model-turn record keeps that no check reads. `prune_reasoning(run_root, run_id, policy, apply=False)` decides, once a run is finished, which turns keep their reasoning and removes the bodies of the rest. The rule follows how tracing systems retain data (decide when the whole run is known, keep what debugging would ask for): a run that did not finish cleanly keeps everything; in a run that did, a turn keeps its reasoning when it is among the first or last turns, issued a declaration, issued a call that failed or left no result, or issued a call an approval was recorded for. Nothing is summarised, because no evidence shows that a summary keeps what debugging needs; the excerpt kept in the ledger is the opening of the text. `nailong-agent-sdk-dev prune-reasoning` runs it, as a dry run unless `--apply` is given.

**Algorithms & invariants.** The run is left alone, with the reason in `skipped_because`, when it has no recorded turn, when `verify_model_record` does not pass (a record that already fails is not thinned), when `diagnose_run` says it did not finish cleanly and `keep_failed_runs` is set, or when it has been idle for less than `older_than_seconds`. Each removal is written first, as a `model.reasoning-pruned` event naming the digest, kind and length, and the body is deleted after, so a crash leaves either a body with a record or nothing lost; a body missing without a record is still `body-missing`. A body shared by a pruned and a kept turn is kept. The event is appended to the telemetry ledger, so the chain and its checkpoints (which read as `advanced`) cover it, and `verify-run-evidence` accepts a run pruned this way.

**Contents**

- `DEFAULT_KEEP_TOOLS` is the tuple of tool names whose turns keep their reasoning by default: `declare_decision` and `declare_support`.
- **class `ReasoningRetentionPolicy`** *(pydantic model; bases: StrictModel)* - `older_than_seconds` (idle time below which a run is left alone), `keep_first_turns`, `keep_last_turns` (default 1), `keep_tools`, `keep_failed_runs` (default true) and `excerpt_chars` (default 400). `digest` is the hash of the policy, recorded with each removal. · *Instantiated by:* `developer_tools/cli.py::_prune_reasoning`
  - fields: `older_than_seconds`, `keep_first_turns`, `keep_last_turns`, `keep_tools`, `keep_failed_runs`, `excerpt_chars`
  - `ReasoningRetentionPolicy.digest(self) -> str` *(property)* - The canonical hash of the policy.
- **class `KeptTurn`** *(pydantic model; bases: StrictModel)* - A turn that keeps its reasoning and the reasons. · *Instantiated by:* `developer_tools/reasoning_retention.py::prune_reasoning`
  - fields: `turn`, `reasons`
- **class `PrunedTurn`** *(pydantic model; bases: StrictModel)* - A turn whose reasoning is removed or would be: its digest, kind, length, the bytes freed and the excerpt. · *Instantiated by:* `developer_tools/reasoning_retention.py::_removal`
  - fields: `turn`, `sha256`, `kind`, `chars`, `bytes_freed`, `excerpt`
- **class `ReasoningRetentionReport`** *(pydantic model; bases: StrictModel)* - Whether it was applied, the policy digest, why the run was skipped (if it was), the turns kept with reasons, the turns pruned, the turns pruned before, the bytes freed and a summary. · *Instantiated by:* `developer_tools/reasoning_retention.py::_report`
  - fields: `schema_version`, `run_id`, `applied`, `policy_sha256`, `skipped_because`, `kept`, `pruned`, `already_pruned`, `bytes_freed`, `summary`
- `prune_reasoning(run_root: Path, run_id: str, policy: ReasoningRetentionPolicy | None=None, *, apply: bool=False, now: datetime | None=None) -> ReasoningRetentionReport` - Decides and, with `apply`, removes. `now` is for the idle check.
- `_skip_reason(run_root: Path, run_id: str, policy: ReasoningRetentionPolicy, envelopes: list[ModelTurnEnvelope], now: datetime | None) -> str | None` - The reason the run is left alone, or None.
- `_idle_seconds(run_root: Path, run_id: str, now: datetime | None) -> float | None` - Seconds since the run's last telemetry event; None when it has none.
- `_keep_reasons(run_root: Path, run_id: str, policy: ReasoningRetentionPolicy, envelopes: list[ModelTurnEnvelope], store: ModelTurnStore) -> dict[int, list[str]]` - The reasons each turn keeps its reasoning: position, a kept tool, a call with no recorded result or a failed one, an approval record for a call.
- `_calls(store: ModelTurnStore, envelope: ModelTurnEnvelope) -> list[tuple[str, str]]` - The id and tool name of each call in a turn, from its recorded response.
- `_removal(store: ModelTurnStore, envelope: ModelTurnEnvelope, excerpt_chars: int) -> PrunedTurn` - Loads the body to size it and take its opening as the excerpt.
- `_apply(run_root: Path, run_id: str, store: ModelTurnStore, pruned: list[PrunedTurn], policy_digest: str) -> None` - For each turn, appends the `model.reasoning-pruned` event and then deletes the body.
- `_report(run_id: str, applied: bool, digest: str, skipped: str | None, kept: list[KeptTurn], pruned: list[PrunedTurn], already: list[int]) -> ReasoningRetentionReport` - Assembles the report and its summary.

---

### `developer_tools/prov_export.py` - export a run's provenance as W3C PROV-JSON with its approvals and delegation chain

*299 lines · depends on: `agent/model_recording.py`, `foundations/contracts.py`, `memory/context_projection.py`, `tools/artifacts.py`, `tools/delegation_receipts.py`, `developer_tools/attribute_lineage.py`, `developer_tools/decision_records.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** Other provenance tools read the ledgers in the SDK's own terms. This one writes a run as W3C PROV-JSON so a tool that reads the standard can follow it: each model turn and each tool call is an activity, each artifact version and each model response a generated entity, and the agent, the model, each approver and each organisation in a delegation chain an agent. An approval is an activity that informed the call it let through, associated with the person who decided it. Each receipt of an accepted delegation chain is an `actedOnBehalfOf` from the subject to the organisation that issued it, carrying the receipt's floor, the largest side effect it allows and who signed it, and the run's own agent acts on behalf of the last subject. `nailong-agent-sdk-dev export-prov` writes the document and exits 1 if it is not well formed.

**Algorithms & invariants.** Identifiers are built from the run's own ids and digests, so the same run always exports the same document. Artifact versions are listed only when the caller names the workspace that holds the store; a version points at the tool call its manifest names and at the version of the same path before it. `check_prov` confirms that every relation has the fields its kind needs and that each names something of the right kind the document defines; it does not check the PROV constraints beyond that, and a document that passes is not thereby a statement the run was honest. A tool call is listed only if the journal or an approval or manifest names it.

**Contents**

- **class `ProvProblem`** *(pydantic model; bases: StrictModel)* - One way an exported document is not a well-formed PROV-JSON document. · *Instantiated by:* `developer_tools/prov_export.py::check_prov`
  - fields: `relation`, `identifier`, `field`, `detail`
- **class `ProvCheck`** *(pydantic model; bases: StrictModel)* - Whether every relation of an exported document names things the document defines. · *Instantiated by:* `developer_tools/prov_export.py::check_prov`
  - fields: `ok`, `entities`, `activities`, `agents`, `relations`, `problems`
- `export_prov(run_root: Path, run_id: str, workspace: Path | None=None) -> dict[str, Any]` - The provenance of one run as PROV-JSON: what produced what, who did it, who allowed it. · *Called by:* `developer_tools/cli.py::_export_prov`
- `check_prov(document: Mapping[str, Any]) -> ProvCheck` - Checks that each relation names an identifier of the right kind that the document defines. · *Called by:* `developer_tools/cli.py::_export_prov`
- **class `_Document`** *(class)* - The document being built: the three kinds of node, the relations and a counter that names the relations. · *Instantiated by:* `developer_tools/prov_export.py::export_prov`
  - `_Document.__init__(run_id: str) -> None` - Starts with the namespace prefix and every section empty.
  - `_Document._put(section: str, local: str, attributes: Mapping[str, Any]) -> str` - Adds a node unless one with the identifier exists and returns the identifier; attributes that are None are dropped.
  - `_Document.entity(local: str, attributes: Mapping[str, Any] | None=None) -> str` - Adds an entity.
  - `_Document.activity(local: str, attributes: Mapping[str, Any] | None=None) -> str` - Adds an activity.
  - `_Document.agent(local: str, attributes: Mapping[str, Any] | None=None) -> str` - Adds an agent.
  - `_Document.relate(relation: str, first: str, second: str, **attributes: Any) -> None` - Adds a relation under a generated key, with the two ends in the fields that kind of relation uses.
- `_delegation(document: _Document, run_root: Path, run_id: str) -> None` - Adds an organisation and an agent and an `actedOnBehalfOf` for each receipt of each accepted chain, and the run's agent acting for the last subject. · *Called by:* `developer_tools/prov_export.py::export_prov`
- `_model_turns(document: _Document, run_root: Path, run_id: str) -> None` - Adds each recorded turn as an activity associated with the model and the run, using its request, generating its response and reasoning, and informed by the turn before. · *Called by:* `developer_tools/prov_export.py::export_prov`
- `_framework(document: _Document, run_root: Path, run_id: str) -> None` - Adds each observed LangChain or LangGraph run as an activity (marked unfinished if it never ended), associated with the framework and, for a model call, the model, and informed by its parent run. · *Called by:* `developer_tools/prov_export.py::export_prov`
- `_tool_calls(document: _Document, run_root: Path, run_id: str) -> None` - Adds each journaled call as an activity associated with the run's agent. · *Called by:* `developer_tools/prov_export.py::export_prov`
- `_approvals(document: _Document, run_root: Path, run_id: str) -> None` - Adds each approval as an activity associated with the person who decided it that informed the call it names. · *Called by:* `developer_tools/prov_export.py::export_prov`
- `_artifacts(document: _Document, workspace: Path) -> None` - Adds each artifact version, generated by the call its manifest names and derived from the version before it. · *Called by:* `developer_tools/prov_export.py::export_prov`

### `developer_tools/reasoning_layout.py` - what a model said on the way to one tool call, turn by turn

*383 lines · depends on: `agent/model_recording.py`, `agent/model_replay.py`, `developer_tools/assumption_extractors.py`, `developer_tools/assumption_match.py`, `developer_tools/decision_origin.py`, `developer_tools/reasoning_trace.py`, `foundations/proportions.py`, `tools/decision_declaration.py` · used by: `developer_tools/attribute_root_cause.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** `decision_origin` follows values, so it finds nothing for a choice made in words. `reasoning_layout` puts every turn up to a call side by side: values shown and stated, sentences that assume, choose or change course, declared decisions and actions, and it names the turns to read first. `attribute_root_cause` attaches it to the primary cause and the co-origins; `nailong-agent-sdk-dev reasoning-layout <run_root> <run_id> <tool_call_id> [--full]` prints it.

**Algorithms & invariants.** Sentences are found by English phrases, so a choice worded another way, or in another language, is missed. The order is: a turn that states a value of the call, then sentences that share a word with the call or a declared decision, then other assumptions and changes of mind. It changes no ranking. `suggest_turn` lets a caller's judge point at a turn and accepts it only when its quote is in that turn's recorded reasoning. Stated reasoning is not proof of a cause: `turn_effects` reads repeated runs from each turn, which is what tests it.

**Contents**

- **class `RemarkKind`** *(bases: StrEnum)* - `assumption`, `change-of-mind` or `choice`.
- **class `Remark`** *(bases: StrictModel)* - One such sentence and the words it shares with the call.
  - fields: `kind`, `text`, `shared_words`
- **class `LayoutStep`** *(bases: StrictModel)* - One turn: its reasoning state and excerpt, values shown and stated, remarks, declared decisions and actions.
  - fields: `turn`, `reasoning`, `excerpt`, `text`, `shown`, `stated`, `remarks`, `remarks_omitted`, `declared`, `actions`
- **class `TurnToRead`** *(bases: StrictModel)* - A turn worth reading and why.
  - fields: `turn`, `why`
- **class `ReasoningLayout`** *(bases: StrictModel)* - The turns up to a call, the ones to read first and the ones without readable reasoning.
  - fields: `run_id`, `tool_call_id`, `call_turn`, `steps`, `steps_omitted`, `read_first`, `turns_without_reasoning`, `summary`
- `reasoning_layout(run_root: Path, run_id: str, tool_call_id: str, *, include_text: bool=False) -> ReasoningLayout | None` - The layout for a call, or None when no recorded turn issued it.
- **class `TurnSuggestion`** *(bases: StrictModel)* - A turn a judge named, its quote and reason, and whether the quote is in the record.
  - fields: `turn`, `quote`, `reason`, `verified`, `problem`
- `suggest_turn(run_root: Path, run_id: str, tool_call_id: str, judge: Callable[[ReasoningLayout], Mapping[str, Any]]) -> TurnSuggestion` - Asks a judge for the turn and checks its quote.
- **class `TurnEffect`** *(bases: StrictModel)* - How often the fault came back from one turn, with its 95% interval.
  - fields: `turn`, `returned`, `trials`, `low`, `high`
- **class `TurnEffects`** *(bases: StrictModel)* - The turns tried and the latest one from which the fault usually does not come back.
  - fields: `turns`, `deciding_turn`, `summary`
- `turn_effects(trials: Mapping[int, tuple[int, int]], *, usually: float=0.5) -> TurnEffects` - Reads counts of repeated runs per turn; it runs nothing itself.
- `_values(origin: DecisionOrigin, turn: int, *, given: bool) -> list[str]` - The call's values first seen at a turn, shown or stated.
- `_remarks(text: str, call_words: set[str]) -> list[Remark]` - The remarks in a turn's reasoning.
- `_kind(sentence: str) -> RemarkKind | None` - The kind of a sentence, or None.
- `_words(value: Any) -> set[str]` - The words in a call's arguments.
- `_calls(response: Any) -> list[dict[str, Any]]` - The tool calls of a recorded answer.
- `_actions(response: Any) -> list[str]` - The names and ids of a turn's calls, or the kind of its answer.
- `_declared(response: Any) -> list[str]` - The decisions a turn declared, with their assumptions and alternatives.
- `_read_first(steps: list[LayoutStep]) -> list[TurnToRead]` - The turns that hold a sign of the choice, best first.
- `_kept(steps: list[LayoutStep], first: list[TurnToRead]) -> list[LayoutStep]` - The steps to show when a run is long.
- `_summary(origin: DecisionOrigin, first: list[TurnToRead]) -> str` - The report in two or three sentences.

### `developer_tools/reasoning_trace.py` - read the reasoning a run recorded, and find where a piece of text first entered it

*294 lines · depends on: `agent/model_recording.py`, `agent/model_replay.py`, `foundations/contracts.py`, `foundations/hashing.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** With `record_model_turns`, each turn's envelope names the reasoning the provider reported for it, stored beside the request and the response. `show_reasoning` reads it back per turn, as `reported`, `opaque` (the provider counted reasoning but returned no text), `not-recorded` (the envelope names none), `body-missing` or `body-altered`. `locate_text` answers one question without judging the reasoning: where did this text first occur, in what the model was shown, in what it reasoned or in what it answered. `nailong-agent-sdk-dev show-reasoning` and `locate-text` print them. Both read only. `ReasoningLookup` is what the attribution and requirement reports use to attach a bounded `ReasoningRef` (an excerpt, the digest and the length) to the decision, problem or atom a turn is behind; the reasoning never enters a verdict or a ranking.

**Algorithms & invariants.** `locate_text` searches, turn by turn, the parts of each recorded request (an observation by its call id and tool), the reasoning and the answer for a case-sensitive substring, and orders the hits by turn and then shown, reasoned, answered. If the first hit is a request, the text came from an input and `where` names the part; if it is the model's reasoning or answer, and no request up to then held it, the model introduced it. `complete` is false when a turn before the first hit has no recorded reasoning, because the model may have reasoned the text there. Reasoning is the provider's report of the model's work and is not shown to be the computation behind the answer: nothing here treats a statement in it as true, and a turn without reasoning is reported as such, not as a clean turn.

**Contents**

- **class `ReasoningState`** *(enum; bases: StrEnum)* - What the record holds for a turn: reported, opaque, not recorded, body missing, body altered, or pruned (retention removed it and the ledger records the removal).
  - members: `REPORTED`, `OPAQUE`, `NOT_RECORDED`, `BODY_MISSING`, `BODY_ALTERED`, `PRUNED`
- **class `TurnReasoning`** *(pydantic model; bases: StrictModel)* - One turn: its state, the digest of the stored body, the provider field, the length in characters, the tokens counted, the number of withheld blocks, the text (unless left out) and a note. · *Instantiated by:* `developer_tools/reasoning_trace.py::_turn_reasoning`
  - fields: `turn`, `state`, `sha256`, `provider_field`, `chars`, `tokens`, `withheld_blocks`, `text`, `excerpt`, `note`
- **class `ReasoningReport`** *(pydantic model; bases: StrictModel)* - The turns asked for, how many carry recorded reasoning and a one-line summary. · *Instantiated by:* `developer_tools/reasoning_trace.py::show_reasoning`
  - fields: `schema_version`, `run_id`, `turns`, `recorded_turns`, `summary`
- `show_reasoning(run_root: Path, run_id: str, *, turn: int | None=None, include_text: bool=True) -> ReasoningReport` - The reasoning recorded for a run or for one turn of it; bodies are loaded through the store, which refuses one that no longer hashes to its name.
- `_turn_reasoning(store: ModelTurnStore, envelope: ModelTurnEnvelope, include_text: bool) -> TurnReasoning` - The state and content of one envelope's reasoning. · *Called by:* `developer_tools/reasoning_trace.py::locate_text`, `developer_tools/reasoning_trace.py::show_reasoning`
- `_report_summary(run_id: str, turn: int | None, turns: list[TurnReasoning], held: int) -> str` - `Run "<id>": <n> of <m> turn(s) carry recorded reasoning.`, or says no turn was recorded.
- **class `TextVenue`** *(enum; bases: StrEnum)* - Where a text occurs: in what the model was shown, in its reasoning or in its answer.
  - members: `SHOWN`, `REASONED`, `ANSWERED`
- **class `TextHit`** *(pydantic model; bases: StrictModel)* - One occurrence: the turn, the venue, where in it (a request key, `observations/<call id>(<tool>)`, `reasoning` or `turn`) and an excerpt around it. · *Instantiated by:* `developer_tools/reasoning_trace.py::_text_hits`
  - fields: `turn`, `venue`, `where`, `excerpt`
- **class `TextOriginVerdict`** *(enum; bases: StrEnum)* - `shown-first`, `introduced-by-model` or `not-found`.
  - members: `SHOWN_FIRST`, `INTRODUCED_BY_MODEL`, `NOT_FOUND`
- **class `TextOrigin`** *(pydantic model; bases: StrictModel)* - Where a text first entered the run: the verdict, whether it is `complete`, the first hit, up to 50 hits, the turns with no recorded reasoning and a summary. · *Instantiated by:* `developer_tools/reasoning_trace.py::locate_text`
  - fields: `schema_version`, `run_id`, `needle`, `verdict`, `complete`, `first`, `hits`, `turns_without_reasoning`, `summary`
- `locate_text(run_root: Path, run_id: str, needle: str) -> TextOrigin` - Finds where the text first occurs in what the model was shown, reasoned and answered, turn by turn; an empty text raises `ValueError("locate_text needs a non-empty text to look for.")`.
- `_verdict(first: TextHit | None) -> TextOriginVerdict` - Not found with no hit, shown-first when the first hit is a request, otherwise introduced by the model.
- `_request_hits(store: ModelTurnStore, envelope: ModelTurnEnvelope, needle: str) -> list[TextHit]` - The occurrences in a recorded request, one part at a time, observations by call id; none when the request cannot be loaded.
- `_observation_label(item: Any) -> str` - `<call id>(<tool>)` for an observation, `?` when it has no call id.
- `_answer_hits(store: ModelTurnStore, envelope: ModelTurnEnvelope, needle: str) -> list[TextHit]` - The occurrences in the turn the model returned; none when the response cannot be loaded.
- `_text_hits(turn: int, venue: TextVenue, where: str, value: Any, needle: str) -> list[TextHit]` - The first occurrence of the text in a value (its canonical JSON when it is not a string), with an excerpt of 240 characters around it.
- `_origin_summary(run_id: str, needle: str, verdict: TextOriginVerdict, first: TextHit | None, unreasoned: list[int]) -> str` - One sentence naming the turn and place of the first occurrence, with the turns before it that have no recorded reasoning.
- **class `ReasoningRef`** *(pydantic model; bases: StrictModel)* - A bounded pointer to one turn's reasoning to sit beside a finding: the turn, its state, the digest, length and tokens of the whole, an excerpt of at most 400 characters, why that excerpt was chosen (`mentions` or `opening`), whether anything chosen was left out, and a note. · *Instantiated by:* `developer_tools/reasoning_trace.py::ReasoningLookup.for_turn`
  - fields: `turn`, `state`, `sha256`, `chars`, `tokens`, `excerpt`, `excerpt_basis`, `truncated`, `note`
- `excerpt_of(text: str, terms: Sequence[str], budget: int=400) -> tuple[str, Literal['mentions', 'opening'], bool]` - The sentences of a reasoning that contain any of the terms, in order and joined with ` … ` up to the budget, else its opening; the first sentence is clipped when it alone exceeds the budget. The last value says whether anything chosen was left out. No model is involved.
- **class `ReasoningLookup`** *(class)* - Reads the reasoning of a run root's recorded turns for the reports that cite it. Nothing is read until asked, a run is read once, and a run with no recorded turn yields nothing, so a report built without recording carries no empty references. `cited` counts the references made. · *Instantiated by:* `developer_tools/attribute_failure.py::attribute_failure`, `developer_tools/attribute_root_cause.py::attribute_root_cause`, `developer_tools/decision_trace.py::_with_reasoning`, `developer_tools/requirement_trace.py::_with_reasoning`
  - `ReasoningLookup.__init__(self, run_root: Path) -> None` - Binds the run root; reads nothing.
  - `ReasoningLookup.for_turn(self, run_id: str, turn: int | None, terms: Sequence[str]=(), budget: int=400) -> ReasoningRef | None` - The reference for a turn of a run, or None when the turn is None or was not recorded.
  - `ReasoningLookup.for_call(self, run_id: str, call_id: str | None, terms: Sequence[str]=(), budget: int=400) -> ReasoningRef | None` - The reference for the turn that issued a call, or None when no recorded turn did.
  - `ReasoningLookup.has_record(self, run_id: str) -> bool` - Whether any model turn of the run was recorded.
  - `ReasoningLookup._reader(self) -> ModelTurnStore` - The read-only store, opened once.
  - `ReasoningLookup._pruned(self, run_id: str) -> dict[int, ReasoningPruned]` - The reasoning bodies retention removed from a run, read once; empty when the ledger cannot be read.
  - `ReasoningLookup._envelopes(self, run_id: str) -> dict[int, ModelTurnEnvelope]` - A run's envelopes by turn, read once; empty when the ledger cannot be read.
  - `ReasoningLookup._call_turns(self, run_id: str) -> dict[str, int]` - The turn that issued each call id, built once from the recorded responses; the first turn wins and a response that cannot be loaded is skipped.
- `_call_ids(turn: Any) -> list[str]` - The ids of the calls in a recorded turn: its one call or its batch.

---

### `developer_tools/replay_repair.py` - would one change at one turn have made the final state pass, by running the record again

*593 lines · depends on: `agent/model.py`, `agent/model_recording.py`, `agent/model_replay.py`, `agent/verification.py`, `developer_tools/state_repair.py`, `foundations/contracts.py`, `foundations/proportions.py`, `tools/artifacts.py`, `tools/policy.py`, `tools/registry.py` · used by: `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** State-level restoration answers only when no model wrote after reading the replaced version. When one did, the run has to be run again. This module replays a recorded run to a cut, makes one change there and lets a live model continue, and runs the same replay without the change.

**Algorithms & invariants.** Turns before the cut come from the record and, when the journal allows, so do the tool results, so nothing a tool reads from outside can differ; at the cut the workspace is rebuilt from the original's versions and the change is made. A request that differs from the recorded one ends that replay as diverged. The unchanged arm must reproduce the failure or nothing is concluded. A change is `sufficient` when the Newcombe interval of the difference excludes zero and the changed arm clears the bar. The result says the change flips the outcome in these replays, not that it was the only cause.

**Contents**

- **class `ReplayArm`** *(pydantic model; bases: StrictModel)* - The outcome of one set of replays: runs, passed, failed, undecided and diverged counts, the pass rate and its Wilson interval.
  - fields: `label`, `runs`, `passed`, `failed`, `undecided`, `diverged`, `rate`, `lower`, `upper`
- **class `ReplayRepairReport`** *(pydantic model; bases: StrictModel)* - The status, the reasons and notes, whether tool results were served from the journal, how many request differences the stability rules ignored, both arms and the Newcombe difference of the pass rates.
  - fields: `schema_version`, `run_id`, `cut`, `status`, `reasons`, `notes`, `tools_served`, `ignored_differences`, `control`, `treated`, `difference`, `difference_lower`, `difference_upper`, `summary`
- **class `RestoreArtifact`** *(class)* - A change put in the replay workspace at the cut: `content` written at `path` as a new version.
  - `RestoreArtifact.__init__(self, workspace_of: Callable[[Path], Path], path: str, content: bytes) -> None` - Keeps where the workspace is, the path and the content.
  - `RestoreArtifact.__call__(self, root: Path) -> None` - Writes the content as a version marked as a replay intervention.
- **class `ReplayPlan`** *(dataclass)* - What a caller supplies to replay a run: how to run the task, which model continues it, the gate on the final state, where a replay's workspace is, the change to try and any side-effect classes for custom tools. The `assess-replay-repair` command loads one by name and runs the code it names.
  - fields: `runner`, `live_model`, `gate`, `workspace_of`, `intervene`, `side_effects`
- `restoration_from(workspace: Path, repair: StateRepair, workspace_of: Callable[[Path], Path]) -> RestoreArtifact` - The change that puts back version `with_sequence` of a state repair's path, read from the original workspace.
- `turn_of_call(recorded: list[RecordedTurn], call_id: str) -> int | None` - The turn whose response made a call, so a change can be cut in just before it.
- `materialize_workspace(source: Path, target: Path, run_id: str, call_ids: frozenset[str]) -> int` - Writes into a fresh workspace every version the named calls of a run wrote in the original, in the order they were written and with their original manifests, so it holds what the run had written by the cut. · *Called by:* `developer_tools/replay_repair.py::assess_replay_repair`
- `assess_replay_repair(run_root: Path, run_id: str, *, runner: ReplayRunner, live_model: Callable[[], AgentModel], gate: StateGate, intervene: Intervention, cut: int, fidelity: FidelityRepo...` - Runs the record with and without a change at a cut and compares how often each passes the gate. Tool results before the cut are served from the journal when a source workspace and a workspace location are given, the runner passing `model.wrap_executor` to the task runner. Refused when the fidelity report is missing or failed, when the cut is outside the record, or when turns before the cut called process or destructive tools and `allow_effects` is not set. Status `sufficient` needs the unchanged arm to fail and the changed arm to pass clearly more often, `not-sufficient` that the changed arm's interval stays under the bar, anything else `unknown`. · *Called by:* `developer_tools/cli.py::_assess_replay_repair`
- `continue_from(run_root: Path, run_id: str, *, runner: ReplayRunner, live_model: Callable[[], AgentModel], gate: StateGate, cut: int, fidelity: FidelityReport | None, repeats: int=5, allow_effects: bool=False, side_effects: Mapping[str, SideEffectClass] | None=None, source_workspace: Path | None=None, workspace_of: Callable[[Path], Path] | None=None, scratch: Path | None=None, answer: Answer | None=None, paired: bool=False) -> ReplayArm | str` - Replays up to a cut and lets a live model go on, with nothing changed; how often it passes.
- `_prepare(run_root: Path, run_id: str, runner: ReplayRunner, live_model: Callable[[], AgentModel], gate: StateGate, cut: int, fidelity: FidelityReport | None, repeats: int, allow_effects: bool, side_effects: Mapping[str, SideEffectClass] | None, source_workspace: Path | None, workspace_of: Callable[[Path], Path] | None, stability: StabilityRules, redaction: RedactionRules, notes: list[str], paired: bool=False) -> _Setup | str` - What every replay of one question shares, or why it should not be run.
- **class `_AnswersFirst`** - Gives one fixed answer at the cut, then leaves every later turn to the live model.
  - `_AnswersFirst.__init__(self, answer: Answer, live: AgentModel) -> None` - Keeps both.
  - `_AnswersFirst.next_turn(self, context: ModelContext) -> Answer` - The fixed answer once, then the live model's.
- **class `_Setup`** *(dataclass)* - What every replay of one assessment shares.
  - fields: `recorded`, `cut`, `live_model`, `runner`, `gate`, `calls`, `stability`, `redaction`, `materialize`
- `_calls_to_serve(run_root: Path, run_id: str, recorded: list[RecordedTurn], cut: int, source_workspace: Path | None, workspace_of: Callable[[Path], Path] | None, notes: list[str]) -> ...` - The journaled calls to serve before the cut, or None with a note on why the tools will run again. · *Called by:* `developer_tools/replay_repair.py::assess_replay_repair`
- `_refusal(recorded: list[RecordedTurn], cut: int, fidelity: FidelityReport | None, allow_effects: bool, side_effects: Mapping[str, SideEffectClass] | None, paired: bool) -> str | None` - Why a replay should not be run, or None. · *Called by:* `developer_tools/replay_repair.py::assess_replay_repair`
- `_calls(item: RecordedTurn) -> list[dict[str, object]]` - The calls a recorded turn made. · *Called by:* `developer_tools/replay_repair.py::_refusal`, `developer_tools/replay_repair.py::turn_of_call`, `developer_tools/replay_repair.py::assess_replay_repair`
- `_arm(label: str, base: Path, repeats: int, setup: _Setup, intervene: Intervention | None, answer: Answer | None) -> tuple[ReplayArm, int]` - Runs one arm: for each repeat a fresh directory, a cut-point model with or without the change, the caller's runner, then the gate on the final artifacts; a replay that diverged counts as no success. · *Called by:* `developer_tools/replay_repair.py::assess_replay_repair`
- `_at_cut(root: Path, materialize: Callable[[Path], int] | None, intervene: Intervention | None) -> Callable[[], None]` - What runs when the replay leaves the record: rebuild the workspace, then make the change. · *Called by:* `developer_tools/replay_repair.py::_arm`
  - `_at_cut.act() -> None` - The function the cut point model calls.
- `_final_state(workspace: Path) -> dict[str, bytes]` - The latest bytes of every artifact in a workspace. · *Called by:* `developer_tools/replay_repair.py::_arm`
- `_status(result: VerificationDecision | VerificationStatus | bool) -> VerificationStatus` - A gate's answer as a status. · *Called by:* `developer_tools/replay_repair.py::_arm`
- `_conclude(run_id: str, cut: int, control: ReplayArm, treated: ReplayArm, threshold: float, max_control_success: float, notes: list[str], tools_served: bool, ignored: int) -> Re...` - Turns the two arms into a status: an unchanged arm that passes too often reproduces no failure; otherwise the difference interval and the bar decide. · *Called by:* `developer_tools/replay_repair.py::assess_replay_repair`
- `_report(run_id: str, cut: int, status: RepairStatus, reasons: list[str], notes: list[str], tools_served: bool, ignored: int, control: ReplayArm | None=None, treated: ReplayAr...` - Builds the report and its summary sentence. · *Called by:* `developer_tools/replay_repair.py::_conclude`, `developer_tools/replay_repair.py::assess_replay_repair`

---

### `developer_tools/requirement_trace.py` - check that what a run wrote serves a requirement or a declared assumption

*794 lines · depends on: `agent/verification.py`, `developer_tools/attribute_defect.py`, `developer_tools/attribute_lineage.py`, `developer_tools/decision_records.py`, `foundations/contracts.py`, `foundations/hashing.py`, `memory/context_projection.py`, `tools/artifacts.py`, `tools/requirement_support.py` · used by: `developer_tools/__init__.py`, `developer_tools/attribute_root_cause.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** `verify_requirements(run_root, workspace, run_id, ...)` answers why an output contains what it contains: each atom of what the run wrote is accounted for by a requirement of the frozen catalog or by an assumption the agent declared. It reads the declarations from the tool-result journal, the artifacts from the store and the freeze from the ledger, and it never writes. Each result is `pass`, `fail` or `unknown`: fail when the record contradicts the declaration, unknown when nothing available can test it.

**Algorithms & invariants.** The statuses are ordered `fail` < `unknown` < `pass` and a group takes the worst. An atom is accounted for when it has a declaration, a requirement or assumption that exists, and cited observations that were recorded before the write; whether it satisfies a requirement is tested only by a host predicate, so without one the link is `unknown`. The declarations are the agent's claims and are never treated as validated knowledge of why a choice was made. Approvals of assumptions are bound to the assumption's text and to the atoms that depend on it, so changing either makes the approval stale.

**Contents**

- **class `ApprovedAssumption`** *(pydantic model; bases: StrictModel)* - A person's approval of one assumption, bound to the SHA-256 of its exact text and to `scope_digest` of the atoms that depend on it, with who approved it.
  - fields: `text_sha256`, `scope_sha256`, `approved_by`
- **class `RequirementProblemKind`** *(StrEnum; bases: StrEnum)* - What a check found: `catalog-missing`, `catalog-altered`, `catalog-not-anchored`, `catalog-frozen-late`, `unsegmentable`, `no-declaration`, `undeclared-atom`, `no-support`, `unknown-target`, `observation-missing`, `observation-after-write`, `ungrounded`, `predicate-failed`, `no-predicate`, `uncovered-requirement`, `phantom-assumption`, `unapproved-assumption`, `approval-stale`, `unapproved-item` (a model-proposed catalog item nobody approved) or `no-goal` (support declared without the goal the write served).
  - members: `CATALOG_MISSING`, `CATALOG_ALTERED`, `CATALOG_NOT_ANCHORED`, `CATALOG_FROZEN_LATE`, `UNSEGMENTABLE`, `NO_DECLARATION`, `UNDECLARED_ATOM`, `NO_SUPPORT`, `UNKNOWN_TARGET`, `OBSERVATION_MISSING`, `OBSERVATION_AFTER_WRITE`, `UNGROUNDED`, `PREDICATE_FAILED`, `NO_PREDICATE`, `UNCOVERED_REQUIREMENT`, `PHANTOM_ASSUMPTION`, `UNAPPROVED_ASSUMPTION`, `APPROVAL_STALE`
- **class `RequirementProblem`** *(pydantic model; bases: StrictModel)* - One finding: its kind, its status (`fail` when the record contradicts the declaration, `unknown` when nothing available can test it), a sentence and, where they apply, the path, atom, requirement, assumption, run and call, and the writer of the artifact version.
  - fields: `kind`, `status`, `detail`, `path`, `atom_id`, `requirement_id`, `assumption_id`, `run_id`, `tool_call_id`, `writer`
- **class `AtomResult`** *(pydantic model; bases: StrictModel)* - One atom's id, its text cut to 120 characters, what it was declared to serve and its status.
  - fields: `atom_id`, `text`, `support`, `status`
- **class `ArtifactCheck`** *(pydantic model; bases: StrictModel)* - One artifact's check: path, artifact id, the goal declared for it, atoms and how many were declared, its status, the first 200 atom results and the count left out.
  - fields: `path`, `artifact_id`, `atoms`, `declared`, `status`, `results`, `results_omitted`
- **class `RequirementReport`** *(pydantic model; bases: StrictModel)* - The result of `verify_requirements`: the catalog digest and freeze time, the verdict (`pass`, `fail` or `unknown`) and `ok`, the artifact checks, how many atoms serve each requirement (`coverage`), how many depend on each assumption (`assumption_scope`), the problems (at most 200, the rest counted), what was not examined and a summary sentence.
  - fields: `schema_version`, `run_id`, `catalog_digest`, `frozen_at`, `verdict`, `ok`, `artifacts`, `coverage`, `assumption_scope`, `problems`, `problems_omitted`, `not_examined`, `summary`
- **class `_Merged`** *(dataclass)* - The declarations for one artifact merged across calls: the support of each atom, the assumptions and who declared each atom; a later call replaces an earlier one for the same atom.
  - fields: `entries`, `assumptions`, `declared_by`
- **class `_Context`** *(dataclass)* - Everything one check shares: the frozen catalog, the artifact store, the merged declarations, where each journal handle and call sits, the predicates and the problems, coverage and assumption scopes collected so far.
  - fields: `frozen`, `store`, `declarations`, `handles`, `calls`, `handle_text`, `predicates`, `problems`, `coverage`, `scopes`
- `verify_requirements(run_root: Path, workspace: Path, run_id: str, *, paths: Sequence[str] | None=None, predicates: Mapping[str, Predicate] | None=None, approvals: Mapping[str, ApprovedAs...` - Checks what a run wrote against the catalog frozen for it, reading only. The catalog and its anchoring come first; then each artifact is cut into atoms and each atom checked for a declaration, support that exists, cited observations and the predicate of the requirement it serves; then coverage of every requirement and the approval of every must-ask assumption. A violation outranks an undecided check, which outranks a pass, and only `pass` is `ok`. A workspace without `.agent-artifacts` raises.
- `_has_journal(run_root: Path) -> bool` - Whether the run root has a tool-result journal. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_all_entries(journal: FileToolResultJournal | None) -> dict[str, list[_Entry]]` - The journal entries of every run, by run id; empty without a journal. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_handle_text(journal: FileToolResultJournal | None, handle: str) -> str | None` - The journal record of a handle as JSON text, or None when it does not exist. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_declarations(entries: Mapping[str, list[_Entry]]) -> dict[str, _Merged]` - Merges every successful `declare_support` call that carries entries or assumptions, by artifact id. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_declaration_of(entry: _Entry) -> SupportDeclaration | None` - The declaration in one journal entry, or None for another tool, a failed call, a describe-only call or arguments that do not validate. · *Called by:* `developer_tools/requirement_trace.py::_declarations`
- `_paths(store: ArtifactStore, chosen: Sequence[str] | None) -> list[str]` - The paths asked for, else every path whose latest version a tool call wrote. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_stopped(run_id: str, kind: RequirementProblemKind, detail: str, status: VerificationStatus=VerificationStatus.FAIL) -> RequirementReport` - A report that ends at once: a catalog that is missing (undetermined) or altered (violation). · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_freeze_problems(run_root: Path, run_id: str, frozen: FrozenCatalog, store: ArtifactStore) -> list[RequirementProblem]` - Compares the ledger's `requirements.frozen` event with the stored catalog (missing event is undetermined, a different digest a violation) and reports a catalog frozen after the run's first write. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_item_problems(frozen: FrozenCatalog, run_id: str) -> list[RequirementProblem]` - A violation for each requirement or question of the frozen catalog that a model proposed (source `decomposition`, `brainstorm`, `risk-list` or `discovered`) and no person approved. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_unapproved(items: Sequence[Requirement] | Sequence[OpenQuestion], label: str, run_id: str) -> list[RequirementProblem]` - The `unapproved-item` problems of one list of catalog items, labelled requirement or question. · *Called by:* `developer_tools/requirement_trace.py::_item_problems`
- `_earliest_write(store: ArtifactStore, run_id: str) -> tuple[str, str] | None` - The time and path of the earliest version the run wrote, or None. · *Called by:* `developer_tools/requirement_trace.py::_freeze_problems`
- `_check_artifact(context: _Context, path: str) -> ArtifactCheck` - Checks the latest version of one path: unsegmentable is undetermined, no declaration is a violation naming the number of atoms, otherwise each atom is checked. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_scoped_requirements(context: _Context, path: str) -> list[Requirement]` - The catalog's requirements whose `applies_to` matches the path. · *Called by:* `developer_tools/requirement_trace.py::_unchecked_scopes`, `developer_tools/requirement_trace.py::_AtomChecker.scoped`
- `_unchecked_scopes(context: _Context, version: ArtifactVersion) -> None` - Records a `no-predicate` undetermined problem for each requirement scoped to the artifact whose check is not registered. · *Called by:* `developer_tools/requirement_trace.py::_check_artifact`
- `_goal_status(context: _Context, version: ArtifactVersion, merged: _Merged) -> VerificationStatus` - Pass when a goal was declared for the artifact version; otherwise records a `no-goal` violation naming the path and the writer and returns fail. · *Called by:* `developer_tools/requirement_trace.py::_check_artifact`
- `_check_atom(context: _Context, version: ArtifactVersion, merged: _Merged, atom: Atom, text: str) -> AtomResult` - Checks one atom through `_AtomChecker`. · *Called by:* `developer_tools/requirement_trace.py::_check_artifact`
- `_grounded(atom_text: str, record_text: str) -> bool` - Whether the atom's text, without its JSON quotes, appears in a record's text. · *Called by:* `developer_tools/requirement_trace.py::_AtomChecker._observations`
- `_coverage_problems(context: _Context) -> list[RequirementProblem]` - A violation for each requirement no checked atom serves. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_assumption_problems(context: _Context, approvals: Mapping[str, ApprovedAssumption]) -> list[RequirementProblem]` - A violation for each declared assumption nothing depends on (phantom), that resolves an unknown question, or that settles a must-ask question without a matching approval. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_approval_problems(identifier: str, assumption: AssumptionDeclaration, scope: list[tuple[str, str]], approvals: Mapping[str, ApprovedAssumption]) -> list[RequirementProblem]` - Unapproved when no approval exists, stale when its text digest or scope digest differs from the declared assumption and the atoms that depend on it. · *Called by:* `developer_tools/requirement_trace.py::_assumption_problems`
- `scope_digest(scope: Sequence[tuple[str, str]]) -> str` - The digest an assumption approval is bound to: the hash of the sorted (artifact id, atom id) pairs that depend on it.
- `_problem(kind: RequirementProblemKind, status: VerificationStatus, detail: str, *, path: str | None=None, atom_id: str | None=None, requirement_id: str | None=None, assumption...` - Builds a problem with the ids that apply. · *Called by:* `developer_tools/requirement_trace.py::_AtomChecker._problem`
- `_result(atom: Atom, support: list[str], status: VerificationStatus) -> AtomResult` - One atom's result with its text cut to 120 characters. · *Called by:* `developer_tools/requirement_trace.py::_AtomChecker.run`
- `_meet(statuses: Iterable[VerificationStatus]) -> VerificationStatus` - The worst status of a group: `fail`, else `unknown`, else `pass`. · *Called by:* `developer_tools/requirement_trace.py::_AtomChecker.run`
- `_report(run_id: str, context: _Context, checks: list[ArtifactCheck], no_journal: bool) -> RequirementReport` - Assembles the report from the checks and problems and adds what was not examined. · *Called by:* `developer_tools/requirement_trace.py::verify_requirements`
- `_summary(run_id: str, verdict: VerificationStatus, checks: list[ArtifactCheck], problems: list[RequirementProblem]) -> str` - One sentence: the verdict, how many atoms were accounted for, the violations and the checks that could not decide. · *Called by:* `developer_tools/requirement_trace.py::_report`
- **class `_AtomChecker`** *(class)* - Checks one atom: its declaration, each requirement or assumption it serves and each journal handle it cites; records problems and the coverage and assumption scope it finds in the shared context.
  - `_AtomChecker.__init__(self, context: _Context, version: ArtifactVersion, merged: _Merged, atom: Atom, text: str) -> None` - Keeps the context, the artifact version, its writer, the merged declarations, the atom and the artifact text.
  - `_AtomChecker.run(self) -> AtomResult` - An atom with no declaration is a violation, so is one declared to serve nothing; otherwise the status is the worst of its targets and its observations. In every case the scoped checks are added.
  - `_AtomChecker.scoped(self, declared: Sequence[str]) -> list[VerificationStatus]` - Runs the predicate of every requirement whose `applies_to` matches the artifact's path and that the atom was not declared to serve; a rejection is a `predicate-failed` violation naming the requirement.
  - `_AtomChecker._problem(self, kind: RequirementProblemKind, status: VerificationStatus, detail: str, requirement_id: str | None=None) -> VerificationStatus` - Records a problem naming the path, atom, writer and call, and returns its status.
  - `_AtomChecker._target(self, target: str) -> VerificationStatus` - A requirement is counted as covered and tested with its predicate (fail when it rejects the atom, undetermined when none is registered); a declared assumption adds the atom to its scope; anything else is a violation.
  - `_AtomChecker._observations(self, entry: AtomSupport) -> list[VerificationStatus]` - A cited handle the journal lacks is a violation, so is one recorded at or after the write that produced the atom; one whose record holds the atom's text is a pass and one that does not leaves the atom undetermined.
- `discover_open_questions(report: RequirementReport) -> list[ProposedItem]` - Offers an open question (source `discovered`, gap class `undeclared-choice`) for each atom of a report that was declared to serve nothing or never declared, once per text and at most 50: the output states something the request does not ask for, and a person decides whether it is a requirement, a choice to declare or something to remove.
- `_gate_problems(frozen: FrozenCatalog, records: Sequence[VerificationRecord]) -> list[RequirementProblem]` - For each requirement that names a discharging gate, looks at the last verdict recorded under that gate or verifier: none gives `GATE_NOT_RUN` (FAIL), `unknown` gives `GATE_UNDECIDED` (UNKNOWN), anything but `pass` gives `GATE_FAILED` (FAIL), each with the gate, the reference and the reason; requirements without a gate are skipped.
- `_with_reasoning(report: RequirementReport, context: _Context, run_root: Path) -> RequirementReport` - The report with the reasoning of the turn that issued the writing call of each problem, and of the turn that declared the support of each atom (failing atoms first), at most `MAX_REFS_PER_REPORT` in all; a note says it enters no verdict.

---

### `developer_tools/state_repair.py` - would restoring an earlier version have made the final state pass

*424 lines · depends on: `agent/verification.py`, `developer_tools/attribute_defect.py`, `developer_tools/attribute_lineage.py`, `foundations/contracts.py`, `foundations/hashing.py`, `memory/context_projection.py`, `tools/artifacts.py` · used by: `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** A defect search says which write introduced a defect. This module asks the counterfactual at state level: had that write been an earlier version, would the host's gate pass on the final state? It answers by replaying the journal, with no model and no tool run. `sufficient` means this restoration is enough for the gate on this record, not that the write was the only cause.

**Algorithms & invariants.** The control must fail first. A restoration is replayed along the path: each later write is redone from its journaled call and checked to reproduce the recorded version from the recorded predecessor. Reads of the replaced version followed by writes in the reader's run make the state result untrustworthy, so the answer is `unknown`. Sets are searched singletons first; a pair is tried only for two paths when neither alone is sufficient, so every reported sufficient set is minimal by inclusion.

**Contents**

- **class `RepairStatus`** *(StrEnum; bases: StrEnum)* - The answer for one set of restorations.
  - members: `SUFFICIENT`, `NOT_SUFFICIENT`, `UNKNOWN`
- **class `StateRepair`** *(pydantic model; bases: StrictModel)* - Replace the write behind `replaced_sequence` of `path` with version `with_sequence`.
  - fields: `path`, `replaced_sequence`, `with_sequence`
- **class `DownstreamRead`** *(pydantic model; bases: StrictModel)* - A read of the replaced version followed by writes the replay cannot recompute.
  - fields: `run_id`, `tool_call_id`, `tool`, `later_writes`
- **class `StateRepairOutcome`** *(pydantic model; bases: StrictModel)* - The status of one set of restorations, the gate's answer on the replayed state, the reasons and any downstream reads.
  - fields: `repairs`, `status`, `gate`, `reasons`, `downstream`
- **class `StateRepairReport`** *(pydantic model; bases: StrictModel)* - The control result, the candidates and any skipped, every outcome, the minimal sufficient sets, the number of gate evaluations and a summary; its `scope` says no model ran and no tool executed.
  - fields: `schema_version`, `run_id`, `scope`, `control`, `control_reason`, `candidates`, `skipped`, `outcomes`, `outcomes_omitted`, `minimal_sufficient`, `gate_evaluations`, `summary`
- **class `_Cannot`** *(class; bases: Exception)* - Raised inside replay when a later write cannot be redone; carries the reason.
  - `_Cannot.__init__(self, reason: str) -> None` - Stores the reason.
- `assess_state_repairs(run_root: Path, workspace: Path, run_id: str, gate: StateGate, *, repairs: Sequence[StateRepair] | None=None, is_defective: DefectCheck | None=None, max_size: int=2) ...` - Restores earlier versions in place of the write that introduced a defect, replays the journaled later writes of the same path, and runs the host's gate on the resulting final state. Sets of one are tried first; a pair of distinct paths is tried only when neither member is sufficient alone. `sufficient` and `not-sufficient` are exact only when the replay reproduces every recorded later version and no model-written output followed a read of the replaced version; otherwise the answer is `unknown` and says why. Reads only. · *Called by:* `developer_tools/cli.py::_assess_repairs` Several versions of one path are tried as alternatives, never together; a pair is two different paths.
- **class `_World`** *(class)* - The artifact store and journal with every run's entries and a call index.
  - `_World.__init__(self, store: ArtifactStore, journal: FileToolResultJournal) -> None` - Loads every run's journal entries and indexes calls by run and call id.
  - `_World.final_state(self) -> dict[str, bytes]` - The latest bytes of every path.
- **class `_Evaluator`** *(class)* - Runs the gate on the recorded state and on states with restorations applied, counting evaluations.
  - `_Evaluator.__init__(self, world: _World, gate: StateGate) -> None` - Keeps the world and gate and reads the final state.
  - `_Evaluator.control(self) -> tuple[VerificationStatus, str]` - The gate on the recorded final state: only a failure leaves something to explain.
  - `_Evaluator.outcome(self, repairs: Sequence[StateRepair]) -> StateRepairOutcome` - Applies the restorations, then decides: a replay that cannot be done or a downstream read makes it `unknown`; otherwise a passing gate is `sufficient` and a failing one `not-sufficient`.
  - `_Evaluator._run(self, state: Mapping[str, bytes]) -> VerificationStatus` - One gate evaluation, normalised to a status.
  - `_Evaluator._replay(self, repair: StateRepair) -> bytes | _Cannot` - The restored path's final bytes, memoised, or the reason it cannot be replayed.
  - `_Evaluator._replay_chain(self, repair: StateRepair) -> bytes` - Starts from the replacement's bytes and redoes each later write of the path from its journaled call; before using a call it checks that it reproduces the recorded version from the recorded predecessor, so an unfaithful replay is refused.
  - `_Evaluator._call_of(self, version: ArtifactVersion) -> _Entry` - The journal entry that wrote a version, or a reason there is none.
  - `_Evaluator._downstream(self, repair: StateRepair) -> list[DownstreamRead]` - Reads of the replaced or any later version of the path, by artifact id or by path, that were followed by a write in the reader's run.
  - `_Evaluator._reads(entry: _Entry, path: str, affected: set[str]) -> bool` - Whether a read entry names the path or one of the affected artifact ids.
- `_apply(entry: _Entry, previous: bytes) -> bytes` - Redoes one journaled write on previous content: `write_draft` gives its content, `edit_draft` redoes its replacement and refuses when its text is absent or ambiguous; any other tool cannot be redone. · *Called by:* `developer_tools/state_repair.py::_Evaluator._replay_chain`
- `_search(evaluator: _Evaluator, candidates: Sequence[StateRepair], max_size: int) -> list[StateRepairOutcome]` - Tries each restoration alone, then pairs of distinct paths when neither is sufficient alone. · *Called by:* `developer_tools/state_repair.py::assess_state_repairs`
- `_derive(workspace: Path, store: ArtifactStore, is_defective: DefectCheck, skipped: list[str]) -> list[StateRepair]` - For each path whose latest version fails the check, restores the last clean version in place of the write that introduced the defect; a path defective from its first version is skipped with a reason. · *Called by:* `developer_tools/state_repair.py::assess_state_repairs`
- `_status(result: VerificationDecision | VerificationStatus | bool) -> VerificationStatus` - A gate's answer as a status: a decision's status, a status, or pass for true and fail for false. · *Called by:* `developer_tools/state_repair.py::_Evaluator._run`
- `_summary(run_id: str, control: tuple[VerificationStatus, str], candidates: Sequence[StateRepair], outcomes: Sequence[StateRepairOutcome], minimal: Sequence[Iterable[StateRepai...` - One sentence naming the minimal sufficient sets, or why none was tried. · *Called by:* `developer_tools/state_repair.py::assess_state_repairs`

---

### `developer_tools/trace_artifacts.py` - trace any artifact to its sources and check a run's records for gaps

*638 lines · depends on: `developer_tools/attribute_defect.py`, `developer_tools/attribute_lineage.py`, `foundations/contracts.py`, `foundations/identifiers.py`, `memory/context_projection.py`, `observability/audit_log.py`, `tools/artifacts.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** The lineage and root-cause tools start from a failure. This module needs none. `trace_artifact` takes an artifact and walks backward: the version's manifest names the call and run that wrote it, the run's journal gives every read and retrieval that came before that call, each read is matched to the versions that could have served it, and the walk continues in the writer's run until it reaches a source. `verify_traceability` applies the same joins to a whole run root at once and reports whatever would stop a path.

**Algorithms & invariants.** An arrow from a write to a later read exists when the read's artifact id (the SHA-256 of the content) or its returned line window matches a recorded version. A read with no recorded write is *dangling*; a read that several runs' writes could have served is *ambiguous* (several writes by one run are not); a version whose manifest names a call the journal does not hold is an *orphan*; a version with a call but no run is *unlocatable*. A version written with no tool call (for example by a setup step) and data fetched from outside the records are *sources*. If none of these occurs and the ledgers are intact, every deliverable has a path from a source with a witness for each arrow, because a missing writer would leave one of them behind. An input read before a write is *available* to it and is recorded with `causal=false`: the records do not show which input influenced the write. The telemetry ledger, the terminal link, signed checkpoints and the recorder are not checked here.

**Contents**

- **class `ProblemKind`** *(enum; bases: StrEnum)* - `dangling-read`, `ambiguous-read`, `ambiguous-producer`, `orphan-version`, `unlocatable-writer` or `depth-limit`.
  - members: `DANGLING_READ`, `AMBIGUOUS_READ`, `AMBIGUOUS_PRODUCER`, `ORPHAN_VERSION`, `UNLOCATABLE_WRITER`, `DEPTH_LIMIT`
- **class `TraceProblem`** *(pydantic model; bases: StrictModel)* - One reason a path is not complete: its kind, the run, call and journal position it concerns, the artifact id and path, and a sentence saying what is wrong.
  - fields: `kind`, `run_id`, `tool_call_id`, `position`, `artifact_id`, `path`, `detail`
- **class `TraceInput`** *(pydantic model; bases: StrictModel)* - One thing a writing run had read or retrieved before a write and so could have used: kind, journal position and handle, tool and call, the artifact it named, how many versions could have served it, and the unique producer when there is one. `causal` is always false.
  - fields: `kind`, `position`, `handle_id`, `tool`, `tool_call_id`, `artifact_id`, `path`, `detail`, `candidates`, `producer`, `causal`
- **class `TraceSource`** *(pydantic model; bases: StrictModel)* - Where a branch of a trace ends without a producer: a registered input, a file with no recorded version, or data from outside the records.
  - fields: `kind`, `run_id`, `tool_call_id`, `position`, `artifact_id`, `path`, `detail`
- **class `TraceLevel`** *(pydantic model; bases: StrictModel)* - One write on the path: the artifact version, its writer, the journal position and handle of the write call, and the inputs available to it.
  - fields: `depth`, `artifact_id`, `path`, `writer`, `write_position`, `write_handle_id`, `inputs`
- **class `ArtifactTrace`** *(pydantic model; bases: StrictModel)* - The result of `trace_artifact`: the levels from the target upward, the sources, the problems, whether the path is complete, what was not examined and a summary sentence.
  - fields: `schema_version`, `target`, `artifact_id`, `path`, `ok`, `levels`, `sources`, `problems`, `not_examined`, `summary`
- **class `EvidenceCheck`** *(pydantic model; bases: StrictModel)* - One integrity check that ran, or did not (`ok` is `None`), with the detail that says why.
  - fields: `name`, `ok`, `detail`
- **class `RunTraceSummary`** *(pydantic model; bases: StrictModel)* - The journal calls, artifact reads and file writes of one run.
  - fields: `run_id`, `calls`, `reads`, `writes`
- **class `DeliverableTrace`** *(pydantic model; bases: StrictModel)* - Whether one deliverable has a complete path to its sources, with the number of writes and sources on it and the problems met.
  - fields: `path`, `artifact_id`, `complete`, `writes`, `sources`, `problems`
- **class `TraceabilityReport`** *(pydantic model; bases: StrictModel)* - The result of `verify_traceability`: the verdict, whether the records are intact and closed, the evidence checks, the problems, per-run counts, the deliverables and their paths, what was not examined and a summary sentence.
  - fields: `schema_version`, `ok`, `intact`, `closed`, `evidence`, `problems`, `problems_omitted`, `runs`, `versions`, `registered_sources`, `deliverables`, `not_examined`, `summary`
- **class `_Served`** *(dataclass)* - One read as the store can match it: linked, ambiguous, dangling or an unregistered file, with the versions that could have served it.
  - fields: `state`, `path`, `artifact_id`, `versions`, `detail`
- `trace_artifact(run_root: Path, workspace: Path, artifact: str, *, max_depth: int=DEFAULT_MAX_DEPTH) -> ArtifactTrace` - Follows an artifact, named by id or path, back through the writes that made it and the inputs each write could have used, down to sources. Needs no failure and no check; raises naming the recorded paths when the artifact is unknown.
- `verify_traceability(run_root: Path, workspace: Path, *, run_ids: list[str] | None=None, max_depth: int=DEFAULT_MAX_DEPTH) -> TraceabilityReport` - Checks a run root for dangling reads, ambiguous reads, orphan versions and unlocatable writers, checks the ledgers it can, and walks every deliverable to its sources. `ok` needs all of them.
- **class `_Walker`** *(pydantic model)* - Follows one artifact upward, keeping the levels, sources and problems found so far and the runs already visited.
  - `_Walker.__init__(self, index: _Index, journal: FileToolResultJournal, max_depth: int) -> None` - Starts a walk over an index and a journal with a depth limit.
  - `_Walker.entries(self, run_id: str) -> list[_Entry]` - The journal entries of a run, read once.
  - `_Walker.walk(self, version: ArtifactVersion, depth: int) -> None` - Adds the level for one artifact version and walks into every input that has a unique producer; a version with no tool call is a source, and a writer with no run id, a call the journal does not hold, or the depth limit is a problem.
  - `_Walker._inputs(self, run: str, entries: list[_Entry], write: _Entry, depth: int) -> list[TraceInput]` - The reads and retrievals of a run that came before a write, each recorded as an input and followed or ended as a source or a problem.
  - `_Walker._read_input(self, run: str, entry: _Entry, served: _Served, depth: int) -> TraceInput` - Turns one matched read into an input: follows a linked one upward, ends an unregistered file as a source, and records a dangling or ambiguous one as a problem.
- `_read_of(entry: _Entry, served: _Served, kind: str, *, detail: str | None=None, producer: DefectWriter | None=None) -> TraceInput` - The input record for one matched read: its journal position, handle, tool and call, the artifact it named and how many versions could have served it. · *Called by:* `developer_tools/trace_artifacts.py::_Walker._read_input`
- `_open(run_root: Path, workspace: Path) -> tuple[_Index, FileToolResultJournal]` - Opens the artifact store and the journal read-only, raising a message naming the directory when either is missing.
- `_resolve(index: _Index, artifact: str) -> tuple[ArtifactVersion, list[ArtifactVersion]]` - The version an id or a path names (the latest for a path), with every version sharing its id.
- `_serve(entry: _Entry, index: _Index) -> list[_Served]` - Matches each artifact a read call named to the versions that could have served it and classifies the match.
- `_closure(index: _Index, entries: dict[str, list[_Entry]], versions: list[ArtifactVersion], journal: FileToolResultJournal) -> tuple[list[TraceProblem], dict[str, int], set[str]]` - Scans every read and every version once for dangling reads, ambiguous reads, orphan versions and unlocatable writers, and returns the read counts and the artifact ids that were read.
- `_evidence(run_root: Path, index: _Index, runs: list[str]) -> list[EvidenceCheck]` - Verifies the artifact write history and the audit ledger of each run that has one.
- `_deliverables(index: _Index, journal: FileToolResultJournal, versions: list[ArtifactVersion], read_ids: set[str], max_depth: int) -> list[DeliverableTrace]` - Traces the latest version of every path that nothing read, skipping registered inputs.
- `_all_runs(journal: FileToolResultJournal, versions: list[ArtifactVersion]) -> list[str]` - Every run with a journal index or with a version it wrote.
- `_read_problem(kind: ProblemKind, run: str | None, entry: _Entry, served: _Served) -> TraceProblem` - The problem for a dangling or ambiguous read, naming the call and what is missing.
- `_orphan(version: ArtifactVersion, run: str, call: str) -> TraceProblem` - The problem for a version whose writer call has no journal entry.
- `_unlocatable(version: ArtifactVersion, writer: DefectWriter) -> TraceProblem` - The problem for a version that records a call but no run.
- `_registered(version: ArtifactVersion, run: str | None) -> TraceSource` - The source for a version written outside any tool call.
- `_trace_result(target: str, version: ArtifactVersion, walker: _Walker) -> ArtifactTrace` - Assembles the `ArtifactTrace` with its levels ordered by depth and a summary sentence.
- `_report_summary(ok: bool, intact: bool, problems: list[TraceProblem], deliverables: list[DeliverableTrace], runs: int) -> str` - One sentence stating whether the runs are traceable and, when not, which conditions failed.
  - `_Walker._shown(self, run: str, turn: int | None) -> frozenset[str] | None` - The tool calls whose results the request of a model turn showed, read once per run through `shown_by_turn` and cached; None when the turn is unknown or the run's model turns were not recorded.
- `shown_by_turn(run_root: Path, run_id: str) -> dict[int, frozenset[str]] | None` - For each recorded model turn of a run, the tool calls whose results its request showed; None when the run's model turns were not recorded or a request body is gone.

---

### `developer_tools/memory_effect.py` - what a remembered item did in a run

*398 lines · depends on: `agent/model_recording.py`, `agent/model_replay.py`, `foundations/proportions.py`, `developer_tools/lineage_records.py` · used by: `developer_tools/redo_report.py`, `nailong_cli`*

**Role in the workflow.** After a run that was shown remembered items: says which were shown, whose words came back, and, by asking again without an item, whether it made the difference. An item is a tool result with a `memory_ref` or an instruction line that ends in a tag such as `[discovery:d-0001]`.

**Contents**

- **class `MemoryUse`** - One item a run was shown, the first turn it was shown in and the words of it the model wrote later and had from nowhere else.
  - `MemoryUse.left_a_trace(self) -> bool` - Whether there are such words. A trace is a sign of use, not proof, and an item followed in other words leaves none.
- **class `EffectVerdict`** - `caused`, `prevented`, `no-difference-seen` or `undecided`.
- **class `MemoryEffect`** - How often the task failed with and without the items, the difference with its 95% interval, the verdict and a summary.
- `without_memory(body: Any, refs: Iterable[str]) -> Any` - A recorded request with these items taken out: as objects, as JSON inside a text and as tagged lines.
- **class `WithoutMemory`** - A model that is never shown the items, also when a later search returns them again.
  - `WithoutMemory.__init__(self, model: AgentModel, refs: Iterable[str]) -> None` - Wrap a model.
  - `WithoutMemory.next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse` - Ask with the shortened request and count the turns that held an item.
- **class `_Watched`** - Notes whether an item was shown in a control run.
  - `_Watched.__init__(self, model: AgentModel, refs: Iterable[str]) -> None` - Wrap a model.
  - `_Watched.next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse` - Ask with the request as it is.
- `memory_uses(run_root: Path, run_id: str) -> list[MemoryUse]` - Every item a run was shown, from its recorded model turns.
- `text_finder(wanted: Iterable[str]) -> Callable[[str], bool]` - A test whether a text holds one of these.
  - `text_finder.holds(text: str) -> bool` - The same, whatever the case and spacing.
- `instructed_memory(run_root: Path, run_ids: Iterable[str], wrong_text: Iterable[str]) -> list[str]` - The tagged instruction lines these runs started with that hold a wrong text.
- `memory_effect(refs: Sequence[str], *, rerun: Callable[[AgentModel], Awaitable[bool | None]], live_model: Callable[[], AgentModel], repeats: int=5) -> MemoryEffect` - Run the task as often with the items as without them and compare how often it fails. Calls a model.
- `recorded_turn(run_root: Path, run_id: str, failed: Callable[[AgentTurn], bool | None], turn: int | None=None) -> Callable[[AgentModel], Awaitable[bool | None]]` - A `rerun` that asks one recorded request again, for one model call each time.
  - `recorded_turn.rerun(model: AgentModel) -> bool | None` - Ask it and judge the answer.
- `_effect(refs: list[str], repeats: int, kept: list[bool | None], left_out: list[bool | None], shown: int) -> MemoryEffect` - The verdict from the two groups of runs.
- `_own_words(ref: str, texts: list[str], turns: list[RecordedTurn], since: int) -> list[str]` - The words of an item that came back and stood nowhere else.
- `_marks(text: str) -> set[str]` - The numbers, names and four-word runs of a text.
- `_plain(value: Any) -> str` - All text in a value.
- `_strings(value: Any) -> Iterator[str]` - Each text and number in a value.
- `_refs_in(value: Any) -> Iterator[str]` - The references in a request.
- `_items_in(value: Any) -> Iterator[tuple[str, str]]` - Each item in a request with its text.
- `_embedded(text: str) -> Iterator[tuple[int, int, dict[str, Any]]]` - The items written as JSON inside a text.
- `_without(value: Any, refs: frozenset[str]) -> Any` - A value without the items.
- `_is(value: Any, refs: frozenset[str]) -> bool` - Whether a value is one of them.
- `_text_without(text: str, refs: frozenset[str]) -> str` - A text without them.
- `_cut_unfinished(text: str, refs: frozenset[str]) -> str` - End a shortened text before an item that has no closing bracket.

---

### `developer_tools/stated_reasons.py` - what the action of a turn rested on, against the reason given for it

*368 lines · depends on: `agent/model.py`, `agent/model_recording.py`, `agent/model_replay.py`, `foundations/contracts.py`, `foundations/hashing.py`, `foundations/proportions.py` · used by: `developer_tools/__init__.py` · re-exported from `developer_tools`*

**Role in the workflow.** An agent says why it did something. This asks the recorded turn again with an input of that reason changed and compares how often the same action comes out. Each repeat of each condition is one model call.

**Algorithms & invariants.** Two controls. Inputs the agent did not name are changed too: a named input is confirmed only when it moves the action more than those do, and an effect with no such input to compare with stays undecided. An input known to decide the action is changed as well: when that is missed, no missing effect counts. Newcombe intervals are widened for the number of inputs tested. Only what the turn was shown is changed (observations, episodes, summaries, project state), not the instructions or the task. Two inputs that each suffice hide one another.

**Contents**

- **class `ReasonVerdict`** - `confirmed`, `not-confirmed`, `unstated-driver`, `not-named-no-effect`, `unspecific` (inputs nobody named move the action as much) or `undecided`.
- **class `InputChange`** - One input, what replaces it, and whether the agent named it.
- **class `ReasonResult`** - How often the recorded action came out again with one input changed, the difference with its interval, the verdict and why.
- **class `ReasonReport`** - The results for one turn, how often it repeats itself unchanged, and whether the known driver was seen.
- `named_inputs(run_root: Path, run_id: str, turn: int, reason: str) -> tuple[list[str], ...]` - The numbers and names a turn was shown: those the reason names, and the others.
- `with_change(body: Any, change: InputChange) -> tuple[Any, int]` - A recorded request with the input replaced as a whole word, and in how many places.
  - `with_change.walk(value: Any) -> Any` - The same for one value.
- `check_reasons(run_root: Path, run_id: str, turn: int, changes: Sequence[InputChange], *, live_model: Callable[[], AgentModel], known_driver: InputChange | None=None, same: Callable[[AgentTurn], bool | None] | None=None, repeats: int=10) -> ReasonReport` - Runs the test. Calls a model.
- `_report(run_id: str, turn: int, repeats: int, tested: list[InputChange], places: list[int], counts: list[list[int]], has_driver: bool) -> ReasonReport` - The verdicts and the summary from the counts.
- `_beyond(index: int, others: list[int], arms: list[tuple[int, int]], gaps: list[tuple[float, float, float] | None], z: float) -> bool | None` - Whether an input moved the action more than the unnamed ones did; None when there is none.
- `_verdict(named: bool, places: int, gap: tuple[float, float, float] | None, beyond: bool | None, steady: bool, driver_seen: bool | None) -> tuple[ReasonVerdict, str]` - One verdict and its reason.
- `_gap(first: tuple[int, int], second: tuple[int, int], z: float) -> tuple[float, float, float] | None` - The difference of two rates, or None when one was never judged.
- `_request(run_root: Path, run_id: str, turn: int) -> dict[str, Any]` - What the turn was sent.
- `_recorded(run_root: Path, run_id: str, turn: int) -> Any` - The recorded turn, or an error naming it.
- `_same_calls(run_root: Path, run_id: str, turn: int) -> Callable[[AgentTurn], bool]` - The default comparison: the same tool calls with the same arguments.
- `_calls(turn: Any) -> list[str]` - The calls of a turn in a comparable form.
- `_telling(value: Any) -> set[str]` - The numbers and names in a value.

---

### `developer_tools/redo_report.py` - find where a wrong text came from, for a live team

*67 lines · depends on: `developer_tools/attribute_lineage.py`, `developer_tools/memory_effect.py` · used by: the caller of `run_team` · not re-exported at the package root*

**Role in the workflow.** Step between a rejected result and its redo. The starter package does not import it; the caller passes `runs_behind` in.

**Contents**

- `runs_behind(run_root: Path, workspace: Path) -> Callable[[str, tuple[str, ...]], list[str]]` - Returns a function from a run and the wrong text it gave to the runs that text came through, as the lineage part of the root-cause report traces it: over files, tool results and the answers of other agents. Pass it to `run_team` as `behind`.
  - `runs_behind.behind(run_id: str, wrong_text: tuple[str, ...]) -> list[str]` - The runs behind one run, or none when it received nothing with the text in it.
- `trace_text(run_root: Path, workspace: Path, run_id: str, wrong_text: tuple[str, ...]) -> LineageAttribution | None` - The data trace of a wrong text upstream from a run; None when the records cannot be read. · *Called by:* `runs_behind`
  - `trace_text.wrong_file(path: str, content: bytes) -> bool` - The same for a file version.
  - `trace_text.wrong_result(tool: str, arguments: dict[str, Any], result: dict[str, Any]) -> bool` - The same for a tool result.
- `memory_origins(report: LineageAttribution, run_root: Path | None=None, wrong_text: tuple[str, ...]=()) -> list[str]` - The remembered items a trace ends at, such as `lesson:l-0001`, the main origin first. With the run root and the wrong text it adds the tagged lines of the instructions, such as `discovery:d-0001`, that hold it in the runs the trace passed. · *Calls:* `instructed_memory`

---

### `developer_tools/recorded_coverage.py` - what the recorder of a run could not see

*31 lines · depends on: `observability/telemetry_store.py` · used by: `developer_tools/attribute_root_cause.py`, `integrations/adaptation/coverage.py` · not re-exported at the package root*

**Role in the workflow.** Puts the limits of another SDK's records next to the root cause found in them. It reads an event and imports no adapter.

**Contents**

- `coverage_notes(run_root: Path, run_ids: Iterable[str]) -> list[str]` - One note for each different declaration found in the runs.

---

### `developer_tools/trace_impact.py` - every run that received something a bad run produced

*325 lines · depends on: `developer_tools/agent_handoffs.py`, `developer_tools/attribute_defect.py`, `developer_tools/lineage_records.py`, `foundations/contracts.py`, `memory/context_projection.py`, `tools/artifacts.py` · used by: `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** `attribute_lineage` walks backwards to an origin; `trace_impact` walks forwards from one, so that a problem found late can be contained. It follows reads of the artifact versions a run wrote, the tasks it gave other agents, and the answers it gave back or that were passed on. `nailong-agent-sdk-dev trace-impact <run_root> <workspace> <run_id> [--from-call ID]` prints it.

**Algorithms & invariants.** Breadth first. Each run keeps the position from which it was exposed, and only what it produced from then on counts; a run reached again at an earlier position is walked again. Being reached is exposure, not damage. A caller's check marks which affected versions fail but does not stop the walk. Files read by shell commands, session history and memory are not followed, and the report says so.

**Contents**

- **class `ExposureKind`** *(bases: StrEnum)* - `artifact-read`, `task-text`, `agent-answer` or `given-answer`.
- **class `Exposure`** *(bases: StrictModel)* - One link: its kind, the run it came from, the call, the path and version, and whether the version is certain.
  - fields: `kind`, `from_run_id`, `tool_call_id`, `path`, `sequence`, `certain`
- **class `ExposedRun`** *(bases: StrictModel)* - A run that was reached, how many steps away and from which position.
  - fields: `run_id`, `depth`, `from_position`, `exposures`
- **class `AffectedArtifact`** *(bases: StrictModel)* - A version an affected run wrote after its exposure, whether it is the current one and what the check says.
  - fields: `path`, `sequence`, `writer`, `latest`, `defective`
- **class `ImpactReport`** *(bases: StrictModel)* - The runs reached, the versions written, whether the run limit cut the walk, and what was not examined.
  - fields: `schema_version`, `run_id`, `tool_call_id`, `exposed`, `artifacts`, `truncated`, `not_examined`, `summary`
- `runs_reached(run_root: Path, workspace: Path) -> Callable[[str], list[str]]` - A function from a run id to the runs it has reached so far, for `run_team(reached=...)`.
  - `runs_reached.reached(run_id: str) -> list[str]` - The reached runs; an unknown run has none.
- **class `_Reach`** - The position, depth and links of each run reached.
  - `_Reach.__init__(self) -> None` - Starts empty.
- `trace_impact(run_root: Path, workspace: Path, run_id: str, *, tool_call_id: str | None=None, is_defective: ContentCheck | None=None, max_runs: int=DEFAULT_MAX_RUNS) -> ImpactReport` - The report for a run, or for what it produced from one call on; an unknown run or call raises `ValueError`.
- `_readers(calls: dict[str, list[_Entry]], index: _Index) -> _Readers` - The reads of each artifact version, by its write.
- `_walk(start_run: str, start: int, calls: dict[str, list[_Entry]], index: _Index | None, handoffs: list[AgentHandoff], readers: _Readers, max_runs: int) -> tuple[_Reach, bool]` - The breadth-first walk and whether the limit cut it.
- `_written(run: str, position: int, calls: dict[str, list[_Entry]], index: _Index | None) -> list[ArtifactVersion]` - The versions a run wrote at or after a position.
- `_reads(run: str, position: int, calls: dict[str, list[_Entry]], index: _Index | None, readers: _Readers) -> list[tuple[str, int, Exposure]]` - The runs that read those versions.
- `_handed(run: str, position: int, calls: dict[str, list[_Entry]], handoffs: list[AgentHandoff]) -> list[tuple[str, int, Exposure]]` - The runs a run handed a task or an answer to.
- `_collected(entries: list[_Entry], helper: str, call: str | None) -> int` - The position at which the asking run got a helper's answer.
- `_position(entries: list[_Entry], call_id: str | None) -> int | None` - The position of a call in a run.
- `_affected(reach: _Reach, calls: dict[str, list[_Entry]], index: _Index | None, check: ContentCheck | None) -> list[AffectedArtifact]` - The versions affected runs wrote, checked when a check is given.
- `_summary(run_id: str, exposed: list[ExposedRun], artifacts: list[AffectedArtifact], checked: bool, truncated: bool) -> str` - One sentence for the report.

### `developer_tools/trail.py` - read TRAIL traces, judge spans with a model and score the judgements

*355 lines · depends on: `agent/model_recording.py`, `foundations/contracts.py`, `memory/context_projection.py`, `developer_tools/attribute_lineage.py`, `developer_tools/decision_records.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · re-exported from `developer_tools`*

**Role in the workflow.** TRAIL annotates the errors in agent traces, each at the span where it occurs and under a category. This module reads those traces and annotations, flattening the nested spans, turns a recorded run into the same kind of trace so one judge can read both, asks a model the host supplies about each span in turn, and scores what it found with location accuracy, joint accuracy and category-weighted F1. `nailong-agent-sdk-dev judge-trail` and `score-trail` run it from files.

**Algorithms & invariants.** The categories are not built in: the judge is given the list and the scorer takes them from the annotations, so the module holds whatever taxonomy the data uses. The judge sees each span with the ones before it and must answer with a JSON object of errors; an answer that is not that, or that names a category it was not offered, is a failure of that span, counted and reported, never read loosely. Location accuracy is the share of annotated locations a prediction also names; joint accuracy needs the category to match too; category F1 compares the set of categories predicted with the set annotated per trace and weights each by how many traces annotate it. These are this module's reading of the published metrics, not the benchmark's scorer, so a number from it is not comparable with a published one until the two are run on the same traces. The attribute names a tool span carries are read as given and nothing depends on them. A run's spans are the turns and journaled calls in order, with each span's parent the one before it, which is not the nesting an instrumented run would have.

**Contents**

- `MAX_SPAN_CHARS` is `6000`.
- `JUDGE_SCHEMA` is the JSON shape a judge is asked to answer in.
- **class `TrailSpan`** *(pydantic model; bases: StrictModel)* - One span of a trace, flattened out of the tree it was nested in. · *Instantiated by:* `developer_tools/trail.py::load_trace`
  - fields: `span_id`, `parent_id`, `name`, `attributes`, `start`
- **class `TrailTrace`** *(pydantic model; bases: StrictModel)* - One trace as a list of spans in the order a depth-first walk reached them. · *Instantiated by:* `developer_tools/trail.py::load_trace`
  - fields: `trace_id`, `spans`
- **class `TrailError`** *(pydantic model; bases: StrictModel)* - One annotated error: the span it is in and the category it belongs to. · *Instantiated by:* `developer_tools/trail.py::load_annotation`
  - fields: `location`, `category`, `evidence`
- **class `TrailAnnotation`** *(pydantic model; bases: StrictModel)* - The errors annotators found in one trace. · *Instantiated by:* `developer_tools/trail.py::load_annotation`
  - fields: `trace_id`, `errors`
- **class `JudgeFailure`** *(pydantic model; bases: StrictModel)* - A span whose answer could not be read, named so it is counted rather than guessed. · *Instantiated by:* `developer_tools/trail.py::judge_trace`
  - fields: `span_id`, `detail`
- **class `TrailPrediction`** *(pydantic model; bases: StrictModel)* - What a judge found in one trace, and the spans it could not answer for. · *Instantiated by:* `developer_tools/trail.py::judge_trace`
  - fields: `trace_id`, `errors`, `failures`
- **class `CategoryScore`** *(pydantic model; bases: StrictModel)* - Precision, recall and F1 of one category, over the traces scored. · *Instantiated by:* `developer_tools/trail.py::_category`
  - fields: `category`, `support`, `true_positives`, `false_positives`, `false_negatives`, `f1`
- **class `TrailScore`** *(pydantic model; bases: StrictModel)* - The metrics over a set of traces; a rate is None when its denominator is empty. · *Instantiated by:* `developer_tools/trail.py::score_trail`
  - fields: `traces`, `unannotated_predictions`, `gold_errors`, `predicted_errors`, `location_accuracy`, `joint_accuracy`, `category_f1_weighted`, `by_category`, `judge_failures`
- `load_trace(source: Path | Mapping[str, Any]) -> TrailTrace` - Reads a trace file, or a parsed trace, whose spans may be nested under `child_spans`; a missing id or a repeated one raises `ValueError` naming it. · *Called by:* `developer_tools/cli.py::_judge_trail`
  - `load_trace.walk(node: object, parent: str | None) -> None` - Adds a span and then its children, each with its parent's id.
- `load_annotation(source: Path | Mapping[str, Any]) -> TrailAnnotation` - Reads an annotation file, or a parsed one, naming the errors of one trace. · *Called by:* `developer_tools/cli.py::_score_trail`
- `run_trace(run_root: Path, run_id: str) -> TrailTrace` - A run's model turns and tool calls as spans, so a judge can read them as it reads a trace. · *Called by:* `developer_tools/cli.py::_judge_trail`
- `judge_trace(trace: TrailTrace, ask: Callable[[str], str], categories: Sequence[str]) -> TrailPrediction` - Asks a model about each span in turn, with the spans before it as context, and records an unreadable answer as a failure of that span. · *Called by:* `developer_tools/cli.py::_judge_trail`
- `score_trail(gold: Sequence[TrailAnnotation], predicted: Sequence[TrailPrediction]) -> TrailScore` - Location accuracy, joint accuracy and category-weighted F1 over the annotated traces. · *Called by:* `developer_tools/cli.py::_score_trail`
- `_category(name: str, counts: Mapping[str, int]) -> CategoryScore` - Precision-recall F1 of one category from its counts, 0 when it has none. · *Called by:* `developer_tools/trail.py::score_trail`
- `_prompt(trace: TrailTrace, position: int, categories: Sequence[str]) -> str` - The prompt for one span: the categories, the spans before it and the span to check. · *Called by:* `developer_tools/trail.py::judge_trace`
- `_line(span: TrailSpan) -> str` - One span as a line, its attributes cut at `MAX_SPAN_CHARS`. · *Called by:* `developer_tools/trail.py::_prompt`
- `_parse_answer(span_id: str, answer: str, allowed: set[str]) -> list[TrailError]` - Reads one answer as the JSON object the prompt asks for and raises `ValueError` naming what is wrong with it. · *Called by:* `developer_tools/trail.py::judge_trace`
- `_mapping(source: Path | Mapping[str, Any], what: str) -> Mapping[str, Any]` - A parsed object, or the JSON object in a file; anything else raises `ValueError` naming the file. · *Called by:* `developer_tools/trail.py::load_trace`
- `_framework_spans(run_root: Path, run_id: str) -> list[TrailSpan]` - The observed framework runs of a run as spans with their real parents, a parent that was not recorded becoming a root. · *Called by:* `developer_tools/trail.py::run_trace`

### `developer_tools/typed_values.py` - read values as typed, normalised values and say whether a number follows from the given ones

*323 lines · depends on: `foundations/contracts.py` · used by: `developer_tools/assumption_audit.py`, `developer_tools/__init__.py` · re-exported from `developer_tools`*

**Role in the workflow.** The deterministic extractor of the assumption audit asks whether a value in an output was given to the agent. Comparing the text of the two misses a value written another way and flags a total the agent worked out. This module reads values as what they are: an amount of money, a percentage, a plain number, a date, an address, an email address or quoted text, each with a canonical form, the digits as written, the precision of its last digit and the name it sits under. It also builds the set of numbers that follow from the given ones in one step, so a number can be asked whether it was computed.

**Algorithms & invariants.** Two spellings have one `key` (`kind:canonical`) when they are the same value: `$1,200`, `1200 USD` and `1.2k USD` are `money:USD 1200`; `12%` and `12 percent` are `percent:12`; `March 3, 2026`, `3rd March 2026` and `2026-03-03` are `date:2026-03-03`; an address is compared with its scheme and host in lower case and without trailing punctuation or slash. A date with a slash is not read, because day-first and month-first differ, and an impossible date is not a date. A number inside a date, address or email address is not read again as a number, and a quoted copy of an address is not a second value. A scale letter counts only when attached (`3k`, `3M`, `3bn`), because `3m` may be metres or minutes. `ValueClosure` holds, for the pool of given numbers (a percentage also gives its fraction), each number as it is and as a percentage or fraction, and every sum, difference, product, ratio, ratio as a percentage and percentage of two, the sum and mean of three or four (up to 12 numbers), the sum and mean of all, and the counts of items it was told. A number is explained when one of them is within half a unit of its last written digit. Pairs use up to 40 numbers, and `truncated` says when the pool was longer than 12. A value that is explained by chance (more given numbers means more values some combination lands on) is not an assumption, but it is not proved to be a computation either, so an explanation is a reason to look less closely.

**Contents**

- `MAX_PAIR_POOL` is `40`, `MAX_SUBSET_POOL` is `12` and `MAX_SUBSET_SIZE` is `4`.
- **class `ValueKind`** *(enum; bases: StrEnum)* - What a value is, which decides how two spellings of it are compared: number, money, percent, date, url, email or text.
  - members: `NUMBER`, `MONEY`, `PERCENT`, `DATE`, `URL`, `EMAIL`, `TEXT`
- **class `TypedValue`** *(pydantic model; bases: StrictModel)* - One value as written and as normalised. · *Instantiated by:* `developer_tools/typed_values.py::extract_values`
  - fields: `kind`, `raw`, `canonical`, `slot`, `amount`, `quantum`
  - `TypedValue.key(self) -> str` *(property)* - `kind:canonical`, the same for two spellings of one value.
- `extract_values(text: str, *, slot: str | None=None, numbers: bool=True) -> list[TypedValue]` - The typed values in a text, each once; numbers only with `numbers`. · *Called by:* `developer_tools/assumption_audit.py::RuleExtractor.extract`
- `slot_of(atom_id: str) -> str | None` - The last key of a JSON pointer atom id, else nothing. · *Called by:* `developer_tools/assumption_audit.py::RuleExtractor.extract`
- `normalise_url(raw: str) -> str` - The address with scheme and host in lower case and no trailing punctuation or slash. · *Called by:* `developer_tools/typed_values.py::_text_value`
- **class `Derivation`** *(pydantic model; bases: StrictModel)* - How a number follows from the given ones: the result, the operation and the operands. · *Instantiated by:* `developer_tools/typed_values.py::ValueClosure.explain`
  - fields: `result`, `operation`, `operands`
  - `Derivation.__str__(self) -> str` - `result = operation of operands`.
- **class `ValueClosure`** *(class)* - The numbers that follow from a set of given numbers in one step. · *Instantiated by:* `developer_tools/typed_values.py::closure_of`
  - `ValueClosure.__init__(self, given: Iterable[Decimal], counts: Iterable[int]=()) -> None` - Builds the table of derived values from the pool, sorted so a value can be looked up within a tolerance.
  - `ValueClosure.explain(self, value: Decimal, quantum: Decimal) -> Derivation | None` - A derivation of the value within half a quantum, or None. · *Called by:* `developer_tools/assumption_audit.py::RuleExtractor._unexplained.explained`
  - `ValueClosure._add(self, value: Decimal, operation: str, picks: tuple[int, ...]) -> None` - Adds one derived value.
  - `ValueClosure._build(self) -> None` - Adds the values of every operation over the pool.
- `closure_of(given: Sequence[TypedValue], counts: Iterable[int]=()) -> ValueClosure` - The closure over the numbers among `given`. · *Called by:* `developer_tools/assumption_audit.py::RuleExtractor._unexplained`
- `_plain(value: Decimal) -> str` - A decimal without an exponent or trailing zeros. · *Called by:* `developer_tools/typed_values.py::ValueClosure.explain`
- `_divide(a: Decimal, b: Decimal) -> Decimal | None` - The quotient, or None when it is undefined. · *Called by:* `developer_tools/typed_values.py::ValueClosure._build`
- `_blank(text: str, start: int, end: int) -> str` - The text with a span replaced by spaces, so later matches keep their positions. · *Called by:* `developer_tools/typed_values.py::extract_values`
- `_label(text: str, start: int, slot: str | None) -> str | None` - The name a value sits under: the given slot, else the words before a `label:` or `label=`. · *Called by:* `developer_tools/typed_values.py::extract_values`
- `_text_value(kind: ValueKind, raw: str, slot: str | None) -> TypedValue` - An address, email address or quoted text with its canonical form. · *Called by:* `developer_tools/typed_values.py::extract_values`
- `_dates(text: str) -> list[tuple[date, int, int]]` - The ISO, month-first and day-first dates of a text with their spans. · *Called by:* `developer_tools/typed_values.py::extract_values`
- `_month(name: str) -> str` - The month number of a full or three-letter name. · *Called by:* `developer_tools/typed_values.py::_dates`
- `_calendar(year: str, month: str, day: str) -> date | None` - The date, or None when there is no such day. · *Called by:* `developer_tools/typed_values.py::_dates`
- `_number(match: re.Match[str], slot: str | None) -> TypedValue | None` - A number, amount of money or percentage with its scale applied and the precision of its last written digit. · *Called by:* `developer_tools/typed_values.py::extract_values`

### `developer_tools/validate.py` - contract-file validation

*97 lines · depends on: `foundations/contracts.py`, `specifications/documents.py`, `state/planning.py` · used by: `developer_tools/__init__.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** `validate` checks local JSON or YAML files against the SDK's pydantic contracts, without running anything.

**Contents**

- **class `ValidationIssue`** *(pydantic model; bases: StrictModel)* - One failing field path, message and error type. · *Instantiated by:* `developer_tools/validate.py::validate_contract_file`
  - fields: `path`, `message`, `error_type`
- **class `ValidationReport`** *(pydantic model; bases: StrictModel)* - Artifact type, path, validity and the issues. · *Instantiated by:* `developer_tools/validate.py::validate_contract_file`
  - fields: `schema_version`, `artifact_type`, `path`, `valid`, `issues`
- `supported_contract_types() -> tuple[str, ...]` - Sorted names: `agent-definition`, `plan`, `scoped-task`, `specification-manifest`. · *Called by:* `developer_tools/cli.py::_parser`, `developer_tools/validate.py::validate_contract_file`
- `validate_contract_file(path: Path, artifact_type: str) -> ValidationReport` - Loads the file and validates it against the chosen contract, returning field-level issues; an unsupported type, a missing file, a wrong suffix or content that is not valid JSON/YAML raises a message naming the file. · *Called by:* `developer_tools/cli.py::_validate`
- `_load_structured_file(path: Path) -> Any` - Reads `.json`, `.yaml` or `.yml` (a UTF-8 byte-order mark is accepted); a missing file, another suffix or a parse error raises, quoting the path and the parser's message. · *Called by:* `developer_tools/validate.py::validate_contract_file`

*Module-level names:* `_CONTRACTS`
