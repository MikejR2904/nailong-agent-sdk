# `foundations/` - dependency-free primitives every other folder builds on

Layer 0 of the package: nothing here imports from another SDK folder. It holds the serializable contracts (`contracts.py`, 62 modules depend on it), the typed error model and secret redaction (`errors.py`), crash-safe file publication, exclusive claims and cross-process locks (`atomic_io.py`), per-record locks for the stores (`record_locks.py`), identifier validation and injective file names (`identifiers.py`), payload depth bounds (`json_limits.py`), newline-only text helpers (`text.py`), comparison of Windows path spellings (`paths.py`), canonical JSON, digests and the token estimate (`hashing.py`), graph traversal helpers, opt-in logging, and the PCKP (precedence-constrained knapsack) solvers that the episode compactor and the evidence packer use to decide what to keep under a token budget.

| File | Lines | Role |
|---|---:|---|
| [`foundations/__init__.py`](#foundations__init__py---package-marker-for-the-dependency-free-layer) | 4 | package marker for the dependency-free layer |
| [`foundations/agreement.py`](#foundationsagreementpy---agreement-between-raters-what-each-rater-gets-right-and-calibration-of-scores) | 386 | agreement between raters, what each rater gets right, and calibration of scores |
| [`foundations/atomic_io.py`](#foundationsatomic_iopy---crash-safe-file-publication-exclusive-claims-and-cross-process-locks) | 174 | crash-safe file publication, exclusive claims and cross-process locks |
| [`foundations/benchmarks.py`](#foundationsbenchmarkspy---reproducible-exact-vs-greedy-pckp-benchmark-harness) | 88 | reproducible exact-vs-greedy PCKP benchmark harness |
| [`foundations/contracts.py`](#foundationscontractspy---the-serializable-baseagent-contract-definitions-tasks-turns-results-context-types) | 534 | the serializable BaseAgent contract: definitions, tasks, turns, results, context types |
| [`foundations/dependency_graph.py`](#foundationsdependency_graphpy---deterministic-cycle-and-blast-radius-traversal-over-dependent-prerequisite-edges) | 104 | deterministic cycle and blast-radius traversal over (dependent, prerequisite) edges |
| [`foundations/detached.py`](#foundationsdetachedpy---run-a-blocking-call-on-a-daemon-thread-that-the-awaiting-task-may-abandon) | 42 | run a blocking call on a daemon thread that the awaiting task may abandon |
| [`foundations/errors.py`](#foundationserrorspy---typed-sdk-errors-and-secretreasoning-redaction-for-durable-records) | 285 | typed SDK errors and secret/reasoning redaction for durable records |
| [`foundations/hashing.py`](#foundationshashingpy---canonical-json-encodings-sha-256-digests-and-the-token-estimate) | 56 | canonical JSON encodings, SHA-256 digests and the token estimate |
| [`foundations/identifiers.py`](#foundationsidentifierspy---identifier-validation-injective-file-names-and-collision-free-sequential-ids) | 90 | identifier validation, injective file names and collision-free sequential ids |
| [`foundations/jcs.py`](#foundationsjcspy---rfc-8785-json-canonicalization-for-evidence-hashes-and-signatures) | 127 | RFC 8785 JSON canonicalization for evidence hashes and signatures |
| [`foundations/json_limits.py`](#foundationsjson_limitspy---depth-bound-for-untrusted-json-like-payloads) | 28 | depth bound for untrusted JSON-like payloads |
| [`foundations/logging.py`](#foundationsloggingpy---opt-in-stdlib-logging-namespace-for-the-few-paths-outside-structured-telemetry) | 25 | opt-in stdlib logging namespace for the few paths outside structured telemetry |
| [`foundations/optimization/__init__.py`](#foundationsoptimization__init__py---re-exports-the-pckp-models-and-solvers) | 17 | re-exports the PCKP models and solvers |
| [`foundations/optimization/models.py`](#foundationsoptimizationmodelspy---pckp-problem-item-and-solution-contracts) | 90 | PCKP problem, item and solution contracts |
| [`foundations/optimization/solvers.py`](#foundationsoptimizationsolverspy---exact-tree-dp--branch-and-bound-and-greedy-pckp-solvers) | 601 | exact (tree DP / branch-and-bound) and greedy PCKP solvers |
| [`foundations/paths.py`](#foundationspathspy---comparison-of-windows-extended-length-path-spellings-as-one-location) | 40 | comparison of Windows extended-length path spellings as one location |
| [`foundations/record_locks.py`](#foundationsrecord_lockspy---per-record-cross-process-locks-re-entrant-for-the-holding-thread) | 62 | per-record cross-process locks, re-entrant for the holding thread |
| [`foundations/run_fence.py`](#foundationsrun_fencepy---per-run-write-fence-that-retention-raises-before-it-deletes-a-runs-records) | 139 | per-run write fence that retention raises before it deletes a run's records |
| [`foundations/suffix_search.py`](#foundationssuffix_searchpy---where-a-defect-began-in-an-ordered-history-in-olog-d-probes) | 105 | where a defect began in an ordered history, in O(log d) probes |
| [`foundations/text.py`](#foundationstextpy---newline-only-line-splitting-and-utf-8-well-formedness-for-durable-text) | 50 | newline-only line splitting and UTF-8 well-formedness for durable text |
| [`foundations/version.py`](#foundationsversionpy---the-installed-package-name-and-version-and-the-identity-strings-derived-from-them) | 23 | the installed package name and version, and the identity strings derived from them |
| [`foundations/word_rank.py`](#foundationsword_rankpy---ranking-texts-by-the-words-of-a-question) | 67 | ranking texts by the words of a question |

---

### `foundations/__init__.py` - package marker for the dependency-free layer

*4 lines · depends on: nothing in the package · used by: no other module (entry point or re-exported only) · not re-exported at the package root*

**Role in the workflow.** Docstring only; it re-exports nothing. Importers always use the deep module paths.

---

### `foundations/agreement.py` - agreement between raters, what each rater gets right, and calibration of scores

*386 lines · depends on: `foundations/proportions.py` · used by: `agent/verifier_calibration.py` · not re-exported at the package root*

**Role in the workflow.** A verdict is only as good as its rater. This module holds the statistics that say how much to trust one: how far several raters agree (Krippendorff's alpha with a bootstrap interval, Cohen's kappa, Gwet's AC1), what each rater gets right when the truth is not known (Dawid-Skene), whether two raters err together, and whether a score means what it says (Brier score, expected calibration error, reliability bins, and the lowest score that keeps false accepts bounded). Every function is deterministic: a resampling takes its seed.

**Algorithms & invariants.** Alpha is computed from the coincidence matrix of the ratings, any number of raters and missing ratings allowed; units with fewer than two ratings are ignored and it is None when nothing varies. Kappa is distorted when one label is far commoner than the rest, so the commonest label's share (`modal_share`) is reported next to it and AC1 is offered as the steadier statistic. Dawid-Skene fits by expectation-maximisation with smoothed counts; items with a gold label are anchored to it, which is the only way a panel mostly wrong can be resolved, and the model assumes raters err independently given the truth, so raters built on the same model break it. A threshold chosen by `accept_threshold` is chosen on the data given and should be checked on items held out from it.

**Contents**

- `krippendorff_alpha(units: Sequence[Sequence[Label | None]]) -> float | None` - Krippendorff's alpha for nominal labels; each unit lists the ratings it received.
- `alpha_interval(units: Sequence[Sequence[Label | None]], *, resamples: int=1000, seed: int=0, confidence: float=0.95) -> tuple[float, float] | None` - A percentile bootstrap interval for alpha, resampling units; None when alpha is undefined; `resamples` below 1 or a confidence outside (0, 1) raises `ValueError`.
- `cohen_kappa(first: Sequence[Label], second: Sequence[Label]) -> float | None` - Cohen's kappa for two raters over the same items; unequal lengths raise `ValueError`; None when chance agreement is 1.
- `gwet_ac1(first: Sequence[Label], second: Sequence[Label]) -> float | None` - Gwet's AC1 for two raters; None with fewer than two distinct labels or no items.
- `modal_share(labels: Sequence[Label]) -> float | None` - The share of the commonest label.
- `mean_pairwise(ratings: Mapping[str, Sequence[Label | None]], statistic: str) -> float | None` - The mean of `kappa` or `ac1` over every pair of raters, on the items both rated; any other statistic raises `ValueError`.
- **class `DawidSkene`** *(frozen dataclass)* - A fit: the classes, the class priors, each rater's confusion matrix (`confusion[rater][true][said]` as probabilities), the posterior over each item's true class, the iterations used, whether it converged and which items were anchored. · *Instantiated by:* `foundations/agreement.py::dawid_skene`
  - fields: `classes`, `priors`, `confusion`, `posteriors`, `iterations`, `converged`, `anchored`
- `dawid_skene(votes: Mapping[str, Mapping[str, Label]], classes: Sequence[Label], *, anchors: Mapping[str, Label] | None=None, iterations: int=100, tolerance: float=1e-06, smoothing: float=0.5) -> DawidSkene` - Estimates each rater's confusion matrix and each item's true class by EM; fewer than two classes, an anchor outside the classes, or fewer than one iteration raises `ValueError`.
- `_initial(ballots: Mapping[str, Label], classes: Sequence[Label], anchor: Label | None) -> dict[Label, float]` - The starting posterior of an item: its anchor, else the share of votes for each class.
- `_maximise(votes: Mapping[str, Mapping[str, Label]], posteriors: Mapping[str, Mapping[Label, float]], classes: Sequence[Label], raters: Sequence[str], smoothing: float) -> tuple[dict[Label, float], dict[str, dict[Label, dict[Label, float]]]]` - The M-step: priors and smoothed confusion matrices from the current posteriors.
- `_expect(ballots: Mapping[str, Label], classes: Sequence[Label], priors: Mapping[Label, float], confusion: Mapping[str, Mapping[Label, Mapping[Label, float]]], anchor: Label | None) -> dict[Label, float]` - The E-step for one item, in log space; an anchored item stays on its label.
- `error_correlation(first: Sequence[bool], second: Sequence[bool]) -> float | None` - The phi coefficient between two raters' error indicators; high values mean they are not independent evidence; None when either never or always errs.
- `brier_score(scores: Sequence[float], outcomes: Sequence[bool]) -> float | None` - The mean squared gap between a probability and what happened; a score outside [0, 1] raises `ValueError`.
- **class `ReliabilityBin`** *(frozen dataclass)* - One bin of a reliability diagram: its bounds, count, mean score and observed rate. · *Instantiated by:* `foundations/agreement.py::reliability_bins`
  - fields: `low`, `high`, `count`, `mean_score`, `rate`
- `reliability_bins(scores: Sequence[float], outcomes: Sequence[bool], bins: int=10) -> list[ReliabilityBin]` - Per bin of score, how often the outcome held; empty bins are left out.
- `expected_calibration_error(scores: Sequence[float], outcomes: Sequence[bool], bins: int=10) -> float | None` - The count-weighted mean gap between a bin's mean score and its observed rate.
- `accept_threshold(scores: Sequence[float], truth_passes: Sequence[bool], *, max_false_accept: float, min_accepted: int=1) -> float | None` - The lowest score at which accepting keeps the Wilson upper bound on the false-accept share at or under the limit; None when none qualifies.
- `_same_length(first: Sequence[object], second: Sequence[object]) -> None` - Raises `ValueError` naming both lengths when they differ.
- `_in_unit_interval(scores: Sequence[float]) -> None` - Raises `ValueError` naming the first score outside [0, 1].

---

### `foundations/atomic_io.py` - crash-safe file publication, exclusive claims and cross-process locks

*174 lines · depends on: `foundations/errors.py` · used by: `agent/orchestrator/state_store.py`, `agent/retention.py`, `agent/retention_anchor.py`, `developer_tools/catalog.py`, `foundations/benchmarks.py`, `foundations/identifiers.py`, `foundations/record_locks.py`, `memory/context_projection.py` (+12 more) · not re-exported at the package root*

**Role in the workflow.** Every durable store in the SDK (project state, run records, telemetry reports, audit transcripts, tool-result journal, orchestration records) writes a uniquely named temporary file (`unique_temporary_path`) first and then calls `replace_atomic`, so a reader never sees a half-written file and two writers never share a temporary name. `claim_exclusive` is the primitive behind collision-free id reservation, `exclusive_file_lock` serializes a critical section across processes, `read_text_retrying` reads through the brief sharing violations a Windows reader sees while a writer replaces the file, and `file_fingerprint` is the version stamp a store compares to notice that another writer replaced a record (`record_locks.py` builds the per-record locks on `exclusive_file_lock`).

**Contents**

- `file_fingerprint(path: Path) -> Fingerprint | None` - Cheap identity of a file: `(inode, modification time in ns, size)`, or None when it does not exist. A store keeps the value it saw when it last read or wrote a record and compares it before saving, which is how a change made by another writer is noticed; replacing a file (`replace_atomic`) always changes the inode or the time. · *Called by:* `orchestrator/state_store.py::OrchestrationStateStore.fingerprint`, `orchestrator/state_store.py::OrchestrationStateStore.load`, `state/orchestration.py::ControllerStateStore.fingerprint`, `state/orchestration.py::ControllerStateStore.load` (+5 more)
- `replace_atomic(temporary: Path, target: Path, *, attempts: int=5) -> None` - `os.replace`s the temporary file over the target. Only `PermissionError` is retried (up to `attempts`, sleeping 10 ms x attempt number) because on Windows a destination handle held briefly by another reader or by antivirus makes the rename fail transiently; any other error, and the final failed attempt, propagates. Rejects `attempts < 1`. The caller must have written and flushed the temp file. · *Called by:* `orchestrator/state_store.py::OrchestrationStateStore.save`, `orchestrator/state_store.py::OrchestrationStateStore.save_policy`, `agent/retention_anchor.py::write_anchor`, `developer_tools/catalog.py::write_public_api_catalog` (+14 more)
- `read_text_retrying(path: Path, *, attempts: int=10) -> str` - Reads a UTF-8 text file, retrying only `PermissionError` (up to `attempts` times, sleeping 5 ms x attempt number) because on Windows a reader can be refused while a writer is replacing the file; the last attempt's error propagates. Rejects `attempts < 1`.
- `fsync_directory(directory: Path) -> None` - Flushes a directory's entries so a rename or creation inside it survives a crash; a no-op on Windows and where the directory cannot be opened. · *Called by:* `agent/retention_anchor.py::write_anchor`, `memory/episode_archive.py::FileEpisodeArchive._publish`, `memory/episode_store.py::FileEpisodeStore.persist`, `observability/sinks.py::FileCheckpointSink.append`
- `unique_temporary_path(target: Path) -> Path` - Returns a hidden sibling of the target named `.<name>.<pid>.<12 hex>.tmp`, so concurrent writers in one or many processes never collide on a temporary file. · *Called by:* `orchestrator/state_store.py::OrchestrationStateStore.save`, `orchestrator/state_store.py::OrchestrationStateStore.save_policy`, `agent/retention_anchor.py::write_anchor`, `developer_tools/catalog.py::write_public_api_catalog` (+15 more)
- `claim_exclusive(path: Path) -> bool` - Creates the file with `O_CREAT | O_EXCL` (making its parent directory first) and returns True, or False if it already exists: an atomic claim that two racing callers can never both win.
- `exclusive_file_lock(path: Path, *, timeout_seconds: float=30.0, timeout_code: str='FILE_LOCK_TIMEOUT') -> Iterator[None]` *(contextmanager)* - Context manager that holds an operating-system lock on a dedicated lock file (`flock` on POSIX, byte-range locking on Windows). Both platforms poll a non-blocking attempt every 5 ms and raise `AgentSdkError` with the caller's `timeout_code` after `timeout_seconds` (default 30 s), naming the lock file and the likely causes. · *Called by:* `agent/retention.py::RunRetention.prune`, `foundations/record_locks.py::RecordLocks.hold`, `memory/context_projection.py::FileToolResultJournal._run_lock`, `observability/audit_log.py::AuditTranscriptStore._append_transaction` (+4 more)
- `_lock_timeout(path: Path, timeout_seconds: float, timeout_code: str) -> AgentSdkError` - The `AgentSdkError(timeout_code)` both platforms raise when a lock stays held: it names the lock file and the wait, lists the likely causes (a writer hung mid-operation or software scanning the file) and carries the lock path and timeout in its details. · *Called by:* `foundations/atomic_io.py::_acquire_posix_lock`, `foundations/atomic_io.py::_acquire_windows_lock`
- `_acquire_posix_lock(descriptor: int, path: Path, timeout_seconds: float, timeout_code: str) -> None` - Polls a non-blocking `flock` on the descriptor until `timeout_seconds` elapse, then raises the `_lock_timeout` error; a writer that hangs while holding the lock no longer blocks every other process for ever. · *Called by:* `foundations/atomic_io.py::exclusive_file_lock`
- `_release_posix_lock(descriptor: int) -> None` - Unlocks the descriptor locked by `_acquire_posix_lock`. · *Called by:* `foundations/atomic_io.py::exclusive_file_lock`
- `_acquire_windows_lock(descriptor: int, path: Path, timeout_seconds: float, timeout_code: str) -> None` - Polls a non-blocking lock on byte 0 until `timeout_seconds` elapse, then raises the `_lock_timeout` error.
- `_release_windows_lock(descriptor: int) -> None` - Unlocks the byte locked by `_acquire_windows_lock`.

**Algorithms & invariants.** Atomic replace gives all-or-nothing *visibility* of the new content; it does not fsync the temp file or the directory, so it is not a power-loss durability guarantee.

---

### `foundations/benchmarks.py` - reproducible exact-vs-greedy PCKP benchmark harness

*88 lines · depends on: `foundations/atomic_io.py`, `foundations/contracts.py`, `foundations/optimization/__init__.py` · used by: no other module (entry point or re-exported only) · re-exported at the package root: 6 name(s)*

**Role in the workflow.** Used only by tooling (`scripts/run_pckp_benchmark.py` and the root exports). It runs both PCKP solvers on identical frozen inputs so the quality gap between the exact compactor and the greedy baseline can be measured and compared across code changes.

**Contents**

- **class `PckpBenchmarkCase`** *(pydantic model; bases: StrictModel)* - One frozen benchmark input: an id, a full `PckpProblem`, and a human description.
  - fields: `case_id`, `problem`, `description`
- **class `PckpBenchmarkResult`** *(pydantic model; bases: StrictModel)* - Both solver certificates for one case plus wall-clock nanoseconds for each and `retained_utility_gap` (exact utility minus greedy utility). · *Instantiated by:* `foundations/benchmarks.py::run_pckp_benchmark`
  - fields: `case_id`, `problem_hash`, `exact`, `greedy`, `exact_elapsed_ns`, `greedy_elapsed_ns`, `retained_utility_gap`
- **class `PckpBenchmarkReport`** *(pydantic model; bases: StrictModel)* - Versioned container (`pckp-benchmark-v1`) of all case results; the JSON that gets written to disk. · *Instantiated by:* `foundations/benchmarks.py::run_pckp_benchmark`
  - fields: `schema_version`, `results`
- `load_pckp_cases(path: Path) -> list[PckpBenchmarkCase]` - Reads a JSON file that must contain a list and validates every element as a `PckpBenchmarkCase`. · *No in-package callers (public API, entry point, or protocol hook).*
- `run_pckp_benchmark(cases: list[PckpBenchmarkCase]) -> PckpBenchmarkReport` - Runs `ExactPckpSolver` and `GreedyPckpBaseline` on each case (sorted by case id for a stable order), timing each with `perf_counter_ns`, and records the utility gap. · *No in-package callers (public API, entry point, or protocol hook).*
- `write_pckp_benchmark_report(report: PckpBenchmarkReport, path: Path) -> None` - Writes the report as sorted-key indented JSON through a unique temporary file and `replace_atomic`. · *No in-package callers (public API, entry point, or protocol hook).*

---

### `foundations/contracts.py` - the serializable BaseAgent contract: definitions, tasks, turns, results, context types

*534 lines · depends on: `foundations/dependency_graph.py`, `foundations/errors.py`, `foundations/identifiers.py`, `foundations/json_limits.py` · used by: `agent/base_agent/agent.py`, `agent/base_agent/types.py`, `agent/graph_agent_executor.py`, `agent/model.py`, `agent/openai_compatible/chat.py`, `agent/orchestrator/models.py`, `agent/orchestrator/orchestrator.py`, `agent/retention.py` (+62 more) · re-exported at the package root: 17 name(s)*

**Role in the workflow.** The shared vocabulary of the whole SDK. A host builds an `AgentDefinition` (data only) and a `ScopedAgentTask`; `BaseAgent` validates them, asks the model for `AgentTurn`s (tool call, tool batch, final, blocked), executes tools producing `ToolExecutionResult`s, records `ModelObservation`s/`EpisodeSummary`s, and returns an `AgentResult` carrying lifecycle events and projection metadata. Every model adapter, store, MCP tool and integration exchanges these types, which is why it is the most depended-on module.

**Contents**

- **class `StrictModel`** *(pydantic model; bases: BaseModel)* - Pydantic base class with `extra='forbid'`: unknown fields in any public contract are rejected instead of silently dropped.
  - fields: `model_config`
- **class `MemoryScope`** *(enum; bases: StrEnum)* - How long an agent's memory lives: none, task-scoped (default), or cross-session (requires an injected persistent store and a rationale).
  - members: `NONE`, `TASK_SCOPED`, `CROSS_SESSION`
- **class `EscalationTarget`** *(enum; bases: StrEnum)* - Where a non-completed run escalates: none, the controller, or a human.
  - members: `NONE`, `CONTROLLER`, `HUMAN`
- **class `EpisodeKind`** *(enum; bases: StrEnum)* - Exploratory (read-only observation) versus action (state-changing) episodes; drives the episode-graph rules.
  - members: `EXPLORATORY`, `ACTION`
- **class `ToolConcurrency`** *(enum; bases: StrEnum)* - Whether a tool may run in parallel with other ready calls in one model batch (`parallel-safe`) or must run alone (`serial`, the default).
  - members: `SERIAL`, `PARALLEL_SAFE`
- **class `AgentRunStatus`** *(enum; bases: StrEnum)* - Terminal states of a run: completed, blocked, failed, cancelled.
  - members: `COMPLETED`, `BLOCKED`, `FAILED`, `CANCELLED`
- **class `VersionedInstructions`** *(pydantic model; bases: StrictModel)* - Agent instruction text plus a version string (the version is part of node provenance and binding hashes).
  - fields: `version`, `text`
- **class `FallbackModelBinding`** *(pydantic model; bases: StrictModel)* - A provider/model pair plus provider parameters; one entry in a failover chain.
  - fields: `provider`, `model`, `parameters`
- **class `ModelBinding`** *(class; bases: FallbackModelBinding)* - The primary model binding plus ordered fallbacks; the adapter checks it against the client it was given. · *Instantiated by:* `agent/model.py::FailoverAgentModel._context_for`
  - fields: `fallbacks`
  - `ModelBinding.fallback_bindings_are_distinct() -> ModelBinding` *(validator)* - Validator: no fallback may duplicate the primary (or another fallback) provider/model pair.
- **class `TerminationPolicy`** *(pydantic model; bases: StrictModel)* - Hard iteration cap, the output field that carries the status, and the escalation target for non-completed runs.
  - fields: `max_iterations`, `status_field`, `escalation`
- **class `ToolDefinition`** *(pydantic model; bases: StrictModel)* - A tool the agent may call: name, description, JSON input schema, episode kind, and concurrency. · *Instantiated by:* `agent/task_runner.py::_mcp_tool_definition`, `core/definitions.py::core_tool_definitions.definition`
  - fields: `name`, `description`, `input_schema`, `episode_kind`, `concurrency`
  - `ToolDefinition.validate_input_schema(schema: dict[str, Any]) -> dict[str, Any]` *(validator, classmethod)* - Validator: the tool's input schema must itself be a valid Draft 2020-12 JSON Schema.
- **class `AgentDefinition`** *(pydantic model; bases: StrictModel)* - The data-only agent description: identity, instructions, input/output schemas, tools, model binding, memory scope, termination policy and optional verification gate id. Runtime dependencies (model, executor, stores) are injected separately.
  - fields: `identity`, `instructions`, `input_schema`, `tools`, `model_binding`, `output_schema`, `memory_scope`, `memory_rationale`, `termination_policy`, `verification_gate_id`
  - `AgentDefinition.identity_is_one_line(identity: str) -> str` *(validator, classmethod)* - Validator: identity must be a single line (it is used in telemetry and prompts).
  - `AgentDefinition.validate_contract_schema(schema: dict[str, Any]) -> dict[str, Any]` *(validator, classmethod)* - Validator: input and output schemas must be valid Draft 2020-12 JSON Schemas.
  - `AgentDefinition.validate_definition_invariants() -> AgentDefinition` *(validator)* - Validator: tool names are unique, and cross-session memory requires a written `memory_rationale`.
- **class `TaskScope`** *(pydantic model; bases: StrictModel)* - A human label for the task plus free-form `boundaries` (BaseAgent reads `project_id` and `stage` from here).
  - fields: `label`, `boundaries`
- **class `SkillContext`** *(pydantic model; bases: StrictModel)* - A versioned skill snippet matched to the task and placed in the prompt's skills section.
  - fields: `id`, `version`, `content`
- **class `ScopedAgentTask`** *(pydantic model; bases: StrictModel)* - One unit of work: id, validated input payload, scope, locked interface, instructions, acceptance criteria and skills. Never a project transcript.
  - fields: `id`, `input`, `scope`, `locked_interface`, `instructions`, `acceptance_criteria`, `skills`
  - `ScopedAgentTask.criteria_are_nonempty(criteria: list[str]) -> list[str]` *(validator, classmethod)* - Validator: no acceptance criterion may be blank.
- **class `ToolCall`** *(pydantic model; bases: StrictModel)* - One requested tool invocation: id, tool name, arguments, the exploratory episodes it consumed, and in-batch dependencies.
  - fields: `id`, `name`, `arguments`, `consumed_episode_ids`, `depends_on_call_ids`
  - `ToolCall.arguments_are_bounded(arguments: dict[str, Any]) -> dict[str, Any]` *(validator, classmethod)* - Validator: call arguments nest at most 64 levels (`assert_json_depth`), so a hostile payload cannot make pydantic serialization fail later.
  - `ToolCall.dependencies_are_unique_and_external() -> ToolCall` *(validator)* - Validator: dependency ids are unique and a call cannot depend on itself.
- **class `AgentFailure`** *(pydantic model; bases: StrictModel)* - Bounded, redacted failure record (stable `code`, human `message`, sanitized `details`) attached to results and tool results. · *Instantiated by:* `base_agent/agent.py::BaseAgent._accept_final_turn`, `base_agent/agent.py::BaseAgent._execute_tool_batch`, `base_agent/agent.py::BaseAgent._execute_tool_call`, `base_agent/agent.py::BaseAgent._run` (+5 more)
- **class `UsedFile`** *(pydantic model; bases: StrictModel)* - A file a tool read to make its result: the path and the SHA-256 of the bytes it read. Held in `ToolExecutionResult.files_used`, which goes to the records and not to the model.
  - fields: `code`, `message`, `details`
  - `AgentFailure.details_are_safe(details: dict[str, Any] | None) -> dict[str, Any]` *(validator, classmethod)* - Validator run before validation: pushes `details` through `sanitize_failure_details` (redact secrets, cap size).
  - `AgentFailure.from_sdk_error(error: AgentSdkError) -> AgentFailure` *(classmethod)* - Builds an `AgentFailure` from an `AgentSdkError`; the standard conversion used at every termination site. · *Called by:* `base_agent/agent.py::BaseAgent._accept_final_turn`, `base_agent/agent.py::BaseAgent._execute_tool_call`, `base_agent/agent.py::BaseAgent.run`, `base_agent/agent.py::_state_update_failure`
- **class `ToolExecutionResult`** *(pydantic model; bases: StrictModel)* - What a tool executor returns: status (succeeded/failed/blocked), optional output, error text and an optional structured `AgentFailure`. · *Instantiated by:* `base_agent/agent.py::BaseAgent._execute_tool_batch`, `base_agent/agent.py::BaseAgent._execute_tool_call`, `core/services.py::CoreToolDispatcher.execute`, `tools/registry.py::HarnessToolExecutor._execute_registered` (+3 more)
  - `ToolExecutionResult._without_empty_files(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]` - Leaves `files_used` out of the serialized result when the tool noted no file, so other results are written as before.
  - fields: `status`, `output`, `error`, `failure`
  - `ToolExecutionResult.output_is_bounded(output: Any) -> Any` *(validator, classmethod)* - Validator: the result output nests at most 64 levels.
- **class `ToolCallTurn`** *(pydantic model; bases: StrictModel)* - Model turn requesting exactly one tool call.
  - fields: `type`, `call`
  - `ToolCallTurn.call_declares_no_batch_dependencies(call: ToolCall) -> ToolCall` *(validator, classmethod)* - Validator: the single call must not list `depends_on_call_ids`, because dependencies only make sense inside a tool-batch turn; the error names the call id and the ids it listed.
- **class `ToolBatchTurn`** *(pydantic model; bases: StrictModel)* - Model turn requesting a batch of correlated tool calls with declared dependencies. · *Instantiated by:* `base_agent/agent.py::BaseAgent.run`
  - fields: `type`, `calls`
  - `ToolBatchTurn.batch_dependencies_are_declared_and_acyclic() -> ToolBatchTurn` *(validator)* - Validator: unique call ids, every dependency refers to a call in the batch, and the dependency graph has no cycle (the shared iterative `deterministic_cycles`, so a long chain cannot overflow the stack).
- **class `FinalTurn`** *(pydantic model; bases: StrictModel)* - Model turn proposing the final output (validated later against the output schema and the verification gate).
  - fields: `type`, `output`
  - `FinalTurn.output_is_bounded(output: Any) -> Any` *(validator, classmethod)* - Validator: the final output nests at most 64 levels; a deeper one is rejected naming `final output` and the limit.
- **class `BlockedTurn`** *(pydantic model; bases: StrictModel)* - Model turn declaring it cannot proceed, with a non-empty reason; ends the run as BLOCKED.
  - fields: `type`, `reason`
- **class `RuntimeOptions`** *(pydantic model; bases: StrictModel)* - Per-run limits and budgets (watchdog timeouts, context, episode, preview and state budgets) plus the scripted turns of a run that has no model endpoint; `mode` may only say `deterministic`. `TaskRunOptions` extends it with everything else a run takes from the caller.
  - fields: `mode`, `scripted_turns`, `run_deadline_seconds`, `model_turn_timeout_seconds`, `tool_call_timeout_seconds`, `verification_timeout_seconds`, `context_token_budget`, `episode_token_budget`, `tool_result_preview_chars`, `project_state_token_budget`
- **class `PromptSection`** *(pydantic model; bases: StrictModel)* - One labeled section (identity, instructions, task, skills, tools) of the initial prompt. · *Instantiated by:* `memory/context.py::assemble_initial_context`
  - fields: `kind`, `value`
- **class `AgentPrompt`** *(pydantic model; bases: StrictModel)* - The ordered list of prompt sections built once per run by `assemble_initial_context`. · *Instantiated by:* `memory/context.py::assemble_initial_context`
  - fields: `sections`
- **class `EpisodeSummary`** *(pydantic model; bases: StrictModel)* - One-line summary of an episode (id, kind, summary text, creation time, dependencies) exposed to the model while the episode is live. · *Instantiated by:* `memory/episodes.py::InMemoryEpisodeGraph._add`
  - fields: `id`, `kind`, `summary`, `created_at`, `dependency_ids`
- **class `CompactedEpisodeStub`** *(pydantic model; bases: StrictModel)* - Residue of a compacted episode that stays visible to the model: id, kind, one-line summary, tool name, status, iteration and the result handle id used to fetch the dropped result later. · *Instantiated by:* `memory/context_projection.py::_compacted_stubs`
  - fields: `episode_id`, `kind`, `summary`, `tool_name`, `status`, `iteration`, `handle_id`
- **class `ModelObservation`** *(pydantic model; bases: StrictModel)* - What the model is told happened: a projected tool result or an agent-error message (rejected answer, retried model failure), tagged with its iteration. · *Instantiated by:* `base_agent/agent.py::BaseAgent._accept_final_turn`, `base_agent/agent.py::BaseAgent._record_executed_result`, `base_agent/agent.py::BaseAgent._record_unexecuted_result`, `base_agent/agent.py::BaseAgent.run`
  - fields: `kind`, `iteration`, `message`, `tool_call_id`, `tool_name`, `episode_id`, `result`
- **class `ToolResultHandle`** *(pydantic model; bases: StrictModel)* - Opaque pointer (id, content hash, byte count, truncated flag) to a full tool result stored outside the context. · *Instantiated by:* `memory/context_projection.py::FileToolResultJournal.record`, `memory/context_projection.py::InMemoryToolResultJournal._store`
  - fields: `handle_id`, `content_hash`, `byte_count`, `truncated`
- **class `ProjectedToolResult`** *(pydantic model; bases: StrictModel)* - Bounded form of a tool result safe for the model: status, handle, size-limited preview and truncated error. · *Instantiated by:* `memory/context_projection.py::ContextProjector.project_tool_result`
  - fields: `status`, `handle`, `preview`, `error`
- **class `ContextProjectionMetadata`** *(pydantic model; bases: StrictModel)* - Bookkeeping for one projection: estimated tokens, budgets, episodes compacted this turn, and counts of omitted observations and omitted compacted stubs. `semantic_summary_ids` lists the summaries that went into the projection and `omitted_summary_count` the ones the summary budget left out. · *Instantiated by:* `memory/context_projection.py::ContextProjector.project`
  - fields: `estimated_tokens`, `context_token_budget`, `episode_token_budget`, `compacted_episode_ids`, `omitted_observation_count`, `omitted_compacted_count`, `semantic_summary_ids`, `omitted_summary_count`
- **class `AgentLifecycleEvent`** *(pydantic model; bases: StrictModel)* - One typed lifecycle event (run-started, context-projected, tool-requested, terminated, ...) with iteration, timestamp and free-form details. `semantic-compaction` reports a semantic pass and `episodes-rehydrated` the episodes restored for an action. `model-turn-cancelled` reports how a cancelled model request ended (transport and provider level, request id, `late_response: discarded`). · *Instantiated by:* `base_agent/agent.py::BaseAgent._run.emit`
  - fields: `type`, `task_id`, `iteration`, `at`, `details`
- **class `AgentEscalation`** *(pydantic model; bases: StrictModel)* - Escalation record (controller or human) with the reason, attached to non-completed results. · *Instantiated by:* `base_agent/agent.py::BaseAgent._terminate`
  - fields: `target`, `reason`
- **class `AgentResult`** *(pydantic model; bases: StrictModel)* - Everything a run returns: status, iteration count, output, reason, structured failure, escalation, the prompt used, final project state view, episode summaries, projection history, lifecycle events and the profiler report. `episodes` is the complete history unless the agent was built with `episode_history_limit`; then it is the newest summaries, `episodes_total` is how many were recorded and `episodes_omitted` how many were dropped from the list. · *Instantiated by:* `base_agent/agent.py::BaseAgent._terminate`
  - fields: `status`, `task_id`, `iterations`, `output`, `reason`, `failure`, `escalation`, `context`, `project_state`, `episodes`, `episodes_total`, `episodes_omitted`, `projection_history`, `events`, `profile`
- `validate_task_input(definition: AgentDefinition, task: ScopedAgentTask) -> None` - Validates a task's input payload against the definition's input schema; raises `SCHEMA_VALIDATION_FAILED`. · *Called by:* `base_agent/agent.py::BaseAgent.run`
- `validate_tool_arguments(tool: ToolDefinition, arguments: dict[str, Any]) -> None` - Validates a tool call's arguments against that tool's input schema before execution. · *Called by:* `base_agent/agent.py::BaseAgent._execute_tool_call`
- `validate_candidate_output(definition: AgentDefinition, output: Any) -> None` - Validates a proposed final output against the definition's output schema; the failure message names the failing JSON path and is fed back to the model. · *Called by:* `base_agent/agent.py::BaseAgent._accept_final_turn`
- `_validate_json_schema(schema: dict[str, Any], label: str) -> None` - Checks that a schema is valid Draft 2020-12 (cached when JSON round-trippable), converting `SchemaError` into a `ValueError` with the label. · *Called by:* `foundations/contracts.py::AgentDefinition.validate_contract_schema`, `foundations/contracts.py::ToolDefinition.validate_input_schema`
- `_check_schema_cached(canonical_schema: str) -> None` - LRU-cached (512) `check_schema` keyed by the canonical JSON text of the schema. · *Called by:* `foundations/contracts.py::_validate_json_schema`
- `_refuse_retrieval(uri: str) -> Never` - Retriever of the schema registry: raises `NoSuchResource` for every URI, so no document is ever fetched from a URL or a file. · *Called by:* `foundations/contracts.py::<module>`
- `_new_validator(schema: dict[str, Any]) -> Draft202012Validator` - Builds a Draft 2020-12 validator over a registry that knows only the JSON Schema metaschemas and the schema itself. · *Called by:* `foundations/contracts.py::_validate_instance`, `foundations/contracts.py::_validator_for`
- `_validator_for(canonical_schema: str) -> Draft202012Validator` - LRU-cached (512) validator keyed by canonical schema text, avoiding rebuilding validators on every turn; built through `_new_validator`, so it can only resolve references inside the schema. · *Called by:* `foundations/contracts.py::_validate_instance`
- `_validate_instance(schema: dict[str, Any], instance: Any, label: str) -> None` - Runs the validator and converts the first jsonschema error into an `AgentSdkError` whose message includes the JSON path and reason, with `json_path`, `schema_rule`, sanitized `failed_value` and the full error text in `details`; a `$ref` that points outside the schema raises `SCHEMA_REFERENCE_UNRESOLVABLE` naming the reference. · *Called by:* `foundations/contracts.py::validate_candidate_output`, `foundations/contracts.py::validate_task_input`, `foundations/contracts.py::validate_tool_arguments`
- `_canonical_json_schema(schema: dict[str, Any]) -> str | None` - Returns a cache key (sorted-key compact JSON) only when the schema survives JSON round-tripping; otherwise None so non-JSON schemas (for example Decimal constants) bypass the cache. · *Called by:* `foundations/contracts.py::_validate_instance`, `foundations/contracts.py::_validate_json_schema`

**Algorithms & invariants.** `AgentTurn` is a pydantic discriminated union on `type`, so a malformed turn fails with the offending variant and field path. Schema validation errors are deliberately field-specific because they are replayed to the model as correction hints. Tool-call arguments, tool-result outputs and final outputs are bounded to 64 nesting levels at validation time (`foundations/json_limits.py`). A schema's `$ref` resolves only inside the schema (a `#/$defs/...` pointer or its own `$id`) or to a JSON Schema metaschema; any other reference, a URL or a file, is refused with `SCHEMA_REFERENCE_UNRESOLVABLE` and nothing is fetched or read.

*Module-level names:* `AgentTurn`, `_LOCAL_REFERENCES_ONLY`

---

### `foundations/dependency_graph.py` - deterministic cycle and blast-radius traversal over (dependent, prerequisite) edges

*104 lines · depends on: nothing in the package · used by: `foundations/contracts.py`, `foundations/optimization/models.py`, `state/graph.py`, `state/planning.py` · not re-exported at the package root*

**Role in the workflow.** Used by plan/traceability validation: cycles make a plan invalid, and the reverse reachable set from a missing prerequisite is the list of dependents it breaks.

**Contents**

- `deterministic_cycles(nodes: Iterable[str], edges: Iterable[DependencyPair]) -> list[list[str]]` - Iterative depth-first search with an explicit stack (so a chain of any length is safe) over known nodes only: unknown endpoints are ignored so they can be reported separately as missing references. Nodes and neighbours are visited in sorted order and each detected cycle is returned as a closed path `[a, b, ..., a]`. Its output was checked identical to the earlier recursive version on 6,000 random graphs. · *Called by:* `foundations/contracts.py::ToolBatchTurn.batch_dependencies_are_declared_and_acyclic`, `optimization/models.py::_assert_acyclic`, `state/graph.py::StateGraph._assert_acyclic`, `state/planning.py::PlanValidator._validate_cycles`
- `reverse_reachable_nodes(nodes: Iterable[str], edges: Iterable[DependencyPair], root_id: str) -> list[str]` - Breadth-first search from `root_id` along reversed edges: returns the sorted known dependents transitively affected by `root_id`. The root may be absent from `nodes`. · *Called by:* `foundations/dependency_graph.py::reverse_reachable_count`
- `reverse_reachable_count(nodes: Iterable[str], edges: Iterable[DependencyPair], root_id: str) -> int` - Length of `reverse_reachable_nodes`; the blast-radius size. · *No in-package callers (public API, entry point, or protocol hook).*

*Module-level names:* `DependencyPair`

---

### `foundations/detached.py` - run a blocking call on a daemon thread that the awaiting task may abandon

*42 lines · depends on: nothing in the package · used by: `agent/base_agent/agent.py`, `agent/openai_compatible/chat.py`, `tools/core/services.py` · not re-exported at the package root*

**Role in the workflow.** `asyncio.to_thread` uses the event loop's default executor, which `asyncio.run` joins when the loop shuts down, so a cancelled await on a slow request still holds the process until the request ends. A call run here is not joined: the awaiting task can be cancelled and the run can finish at once. The model call and the network tools use it.

**Contents**

- `run_detached(function: Callable[..., T], /, *args: Any, **kwargs: Any) -> T` *(async)* - Runs `function(*args, **kwargs)` on a new daemon thread under a copy of the caller's context and awaits its result or exception. If the awaiting task is cancelled the thread keeps running; its outcome is dropped, and the hand-back to a loop that has closed meanwhile is skipped without an error. · *Called by:* `base_agent/agent.py::BaseAgent._project_context`, `openai_compatible/chat.py::OpenAICompatibleAgentModel.next_turn`, `core/services.py::CoreToolDispatcher._render_pdf_page`, `core/services.py::CoreToolDispatcher._web_fetch` (+1 more)
  - `run_detached.deliver(complete: Callable[[Any], None], value: Any) -> None` - Completes the future from the loop thread unless it is already done (cancelled). · *Called by:* `foundations/detached.py::run_detached.work`
  - `run_detached.work() -> None` - The thread body: calls the function, captures its result or exception and schedules `deliver` on the loop; a closed loop is ignored. · *Called within this file by:* `foundations/detached.py::run_detached`

- `run_detached_tracked(call: AbandonedCall, on_late_end: Callable[[], None] | None, function: Callable[..., T], /, *args: Any, **kwargs: Any) -> T` *(async)* - Like `run_detached`, but remembers the call while its thread runs and calls `on_late_end` when an abandoned one ends; if the awaiting task is cancelled (a watchdog timeout, Esc) and the thread is still running, the call is listed by `abandoned_calls` until it ends.
  - `run_detached_tracked.finish_after_call(*call_args: Any, **call_kwargs: Any) -> T` - Calls the function and, whatever the outcome, removes the call from the running and abandoned sets.
- `abandoned_calls(scope: str | None=None) -> list[AbandonedCall]` - The tracked calls, of one scope or all, whose caller gave up but whose function is still running; a thread cannot be stopped, so these may still change things.
- **class `AbandonedCall`** *(dataclass)* - One tracked call: its label, the scope (agent) it belongs to and whether it may change things.

**Algorithms & invariants.** The thread is a daemon, so an abandoned call never keeps the interpreter alive, and it ends when the call returns or its own timeout fires.

---

### `foundations/errors.py` - typed SDK errors and secret/reasoning redaction for durable records

*285 lines · depends on: `foundations/hashing.py`, `foundations/text.py` · used by: `agent/base_agent/agent.py`, `agent/model.py`, `agent/openai_compatible/chat.py`, `agent/openai_compatible/embeddings.py`, `agent/openai_compatible/transport.py`, `agent/openai_compatible/vision.py`, `agent/orchestrator/state_store.py`, `agent/retention.py` (+28 more) · not re-exported at the package root*

**Role in the workflow.** `AgentSdkError` (code, message, details) is the one structured exception the runtime converts into `AgentFailure`s; `TransientProviderError` marks retryable provider failures so `BaseAgent` and `FailoverAgentModel` retry instead of failing. The redaction functions run at every durable boundary (failure details, audit log, telemetry) so credentials and hidden model reasoning never reach disk.

**Contents**

- **class `AgentSdkError`** *(dataclass, exception; bases: Exception)* - Dataclass exception with a stable `code`, a human `message` (also its `str`), optional `details` and `usage`, what a model call that ended in this error was billed for. · *Instantiated by:* `base_agent/agent.py::BaseAgent.__init__`, `base_agent/agent.py::BaseAgent._normalize_model_response`, `agent/model.py::FailoverAgentModel._call_with_failover`, `agent/model.py::ScriptedModel.next_turn` (+70 more)
  - fields: `code`, `message`, `details`
  - `AgentSdkError.__str__() -> str` - Returns the message so logs and tracebacks show the human text.
- **class `InvalidModelOutputError`** *(dataclass, exception; bases: AgentSdkError)* - A model reply the adapter could not use (not a valid turn, empty, or tool-call arguments that are not a JSON object); the agent loop shows the message to the model and asks again up to `invalid_output_retries` times in a row.
- **class `TransientProviderError`** *(dataclass, exception; bases: AgentSdkError)* - An `AgentSdkError` for failures likely to succeed on retry (429, 5xx, connection drop), carrying an optional server `retry_after_seconds`. · *Instantiated by:* `openai_compatible/transport.py::HttpxStreamingJsonTransport.stream_json`, `openai_compatible/transport.py::UrlLibJsonTransport.post_json`, `openai_compatible/transport.py::_http_status_error`, `openai_compatible/transport.py::_httpx_failure`
  - fields: `retry_after_seconds`
- `sanitize_failure_details(details: dict[str, Any] | None) -> dict[str, Any]` - Redacts and bounds a details dict: secrets and hidden-reasoning keys are masked (inside lists, tuples, sets and bytes too), and if the JSON exceeds 2,048 chars it is replaced by a truncation record with a content hash and preview. · *Called by:* `foundations/contracts.py::AgentFailure.details_are_safe`, `foundations/contracts.py::_validate_instance`
- `redact_secrets(value: Any) -> Any` - Shared redactor for audit log and telemetry: masks values under credential-shaped keys and credential-shaped spans inside strings (provider keys, `ya29.` OAuth access tokens, `sk_`/`rk_` payment keys, JWTs, bearer tokens, URL credentials and private-key blocks, finished or cut off), leaving surrounding text intact, walks lists, tuples, sets and bytes, and replaces lone surrogates so the result is always valid UTF-8. · *Called by:* `openai_compatible/transport.py::_scrub`, `mcp/client.py::_failure_detail`, `mcp/client.py::_liveness_detail`, `observability/audit_log.py::_bound_and_redact` (+3 more)
- `mask_known_keys(value: Any) -> Any` - Masks only text in the fixed format of a known credential (provider keys, tokens, private keys, a password in a URL). Nothing is judged by its name, so it is safe for what is stored in full: tool results, model turns, call digests and the project state.
- `_redact_value(value: Any, *, hide_reasoning_keys: bool) -> Any` - Recursive helper behind `redact_secrets` and `sanitize_failure_details`: masks dict values under secret keys (and, with `hide_reasoning_keys`, reasoning keys), recurses into lists, tuples, sets and frozensets keeping their type, decodes bytes (invalid sequences replaced) and scans strings for credential patterns. · *Called by:* `foundations/errors.py::redact_secrets`, `foundations/errors.py::sanitize_failure_details`
- `contains_secret_text(text: str) -> bool` - True when the free-text redactor would change the string (a credential-shaped span or `NAME=value` assignment), after scrubbing lone surrogates; used to refuse such text instead of masking it.
- `_redact_content(text: str) -> str` - Free-text pass: scrubs lone surrogates, skips the work entirely unless a cheap substring hint is present, then masks PEM private-key blocks, applies the credential regexes, masks the password of a `scheme://user:password@host` URL and runs the assignment scanner. · *Called by:* `foundations/errors.py::_redact_value`, `foundations/errors.py::contains_secret_text`
- `_redact_pem_blocks(text: str) -> str` - Linear scan that replaces each `-----BEGIN ... PRIVATE KEY-----` to `-----END ... PRIVATE KEY-----` block (found with a binary search over the end markers) with `[REDACTED]`; a block with no end marker (the end was cut off by an output cap) is replaced from its begin marker to the end of the text.
- `_redact_assignments(text: str) -> str` - Linear-time detector for `NAME_SECRET=value`, `"api_key": "value"` and quoted values that contain spaces: finds a keyword, widens to the whole identifier, and masks it plus the assignment tail; for an `Authorization` header whose value starts with a scheme word the credential after the scheme is masked too. · *Called by:* `foundations/errors.py::_redact_content`
- `redact_hidden_reasoning(value: Any) -> Any` - Returns a copy of a payload in which every reserved reasoning key (`chain_of_thought`, `hidden_reasoning`, `reasoning_trace`, `scratchpad`) is renamed `<key>_redacted` with the value `[REDACTED]`, recursing through dicts, lists, tuples and sets (a set becomes a list ordered by `repr`); used where a payload must be stored rather than rejected.
- `assert_no_hidden_reasoning(value: Any, path: str='$') -> None` - Raises `ValueError` naming the key and its JSON path (`$.a[0].b`) if any dict key is reserved for private model reasoning, looking inside lists, tuples and sets; durable telemetry and audit records refuse such payloads outright. · *Called by:* `observability/audit_log.py::AuditLogEntry.safe_payload`, `observability/telemetry_models.py::TelemetryEvent.reject_hidden_reasoning`

**Algorithms & invariants.** Detection is best-effort: a key-name regex (authorization, api key, password, passwd, passphrase, secret, access and signing keys, token excluding budget/cost/plural counters, cookie, credential, private key) plus patterns for PEM private keys, `sk-` and `sk_live_`/`sk_test_` keys, AWS `AKIA`/`ASIA` ids, GitHub (`gh*_`, `github_pat_`), GitLab (`glpat-`), Hugging Face (`hf_`), Google (`AIza`), npm, Fireworks (`fw_`) and Slack tokens, JSON web tokens, the password of a `scheme://user:password@host` URL and Bearer tokens. An `Authorization` value that begins with a scheme word (`Basic`, `Digest`, `Token`, ...) is masked through its credential. Token patterns start only at a run boundary and use possessive quantifiers, and every pattern is anchored on a literal prefix, so none can backtrack super-linearly.

*Module-level names:* `_SECRET_KEY`, `_HIDDEN_REASONING_KEYS`, `_MAX_FAILURE_DETAIL_CHARS`, `_SECRET_CONTENT_PATTERNS`, `_ASSIGNMENT_TAIL`, `_IDENTIFIER_RUN`, `_CONTENT_HINT_SUBSTRINGS`, `_RUN_START`, `_URL_CREDENTIAL`, `_AUTHORIZATION_SCHEMES`, `_AUTHORIZATION_CREDENTIAL`

---

### `foundations/hashing.py` - canonical JSON encodings, SHA-256 digests and the token estimate

*56 lines · depends on: nothing in the package · used by: `agent/base_agent/agent.py`, `agent/graph_agent_executor.py`, `agent/retention.py`, `agent/retention_anchor.py`, `agent/retention_inventory.py`, `developer_tools/decision_links.py`, `foundations/errors.py`, `foundations/optimization/solvers.py` (+29 more) · not re-exported at the package root*

**Role in the workflow.** Every durable record that carries an integrity hash builds it from one of these encodings: the audit transcript, the telemetry ledger, the tool-result journal, project-state events, the run record and its history, provenance records, episode checkpoints, evidence-graph and retrieval digests and integration receipts. They are defined once so a record written by an earlier version keeps verifying. `estimate_tokens` is the one place a value becomes a token count.

**Contents**

- `canonical_json(value: Any) -> str` - Sorted keys, compact separators, ASCII escapes, and an object JSON cannot encode written as its `str()`. The encoding behind the integrity hashes of the audit transcript, the telemetry ledger, the tool-result journal, provenance records and the integration digests. · *Called by:* `base_agent/agent.py::BaseAgent._bounded_json_text`, `base_agent/agent.py::BaseAgent._provider_tool_result`, `developer_tools/decision_links.py::_preview`, `foundations/errors.py::sanitize_failure_details` (+15 more)
- `strict_canonical_json(value: Any) -> str` - The same encoding without the `str()` fallback: a value JSON cannot hold raises `TypeError`. Used where an unexpected type must fail loudly: the run-record hash, the run history entries, episode checkpoints, evidence-graph and PCKP problem hashes and binding hashes. · *Called by:* `agent/graph_agent_executor.py::GraphAgentBinding.binding_hash`, `agent/verification.py::VerificationDecision.__post_init__`, `optimization/solvers.py::_problem_hash`, `memory/episode_store.py::InMemoryEpisodeStore.checkpoint` (+3 more)
- `model_canonical_json(value: Any) -> str` - The same encoding except that an object with `model_dump` is written as its JSON-mode dump instead of its `str()`. Used by the project-state hashes and files. · *Called by:* `state/project_state_engine.py::ProjectStateProjector.project`, `state/project_state_engine.py::_bounded_value`, `state/project_state_models.py::StateAction.summary_is_bounded`, `state/project_state_models.py::_event_hash` (+2 more)
- `sha256_hex(data: str | bytes) -> str` - SHA-256 hex digest of text (encoded as UTF-8) or bytes. · *Called by:* `agent/graph_agent_executor.py::GraphAgentBinding.binding_hash`, `agent/retention_anchor.py::run_root_label`, `agent/retention_inventory.py::_project_state_items`, `foundations/errors.py::sanitize_failure_details` (+32 more)
- `canonical_hash(value: Any) -> str` - `sha256_hex(canonical_json(value))`: the SDK's general-purpose content hash for state records. · *Called by:* `base_agent/agent.py::BaseAgent._accept_final_turn`, `base_agent/agent.py::project_state_hash_from_result`, `agent/graph_agent_executor.py::GraphAgentExecutor.execute`, `agent/retention.py::tombstone_hash` (+27 more)
- `estimate_tokens(value: Any, serialize: Callable[[Any], str]=canonical_json) -> int` - Heuristic token count: the length of the value's encoding divided by 4, at least 1. `serialize` picks the encoding (default `canonical_json`).
- `_model_or_text(item: Any) -> Any` - JSON fallback for `model_canonical_json`: a model's JSON-mode dump, otherwise `str()`. · *Called by:* `foundations/hashing.py::model_canonical_json`

**Algorithms & invariants.** The three encodings are not interchangeable. For a value that is already JSON they agree byte for byte; they differ for anything JSON cannot hold: `canonical_json` writes an unknown object as its `str()` (a pydantic model becomes `a=1 b='x'`), `model_canonical_json` writes a model as its fields, and `strict_canonical_json` refuses with `TypeError`. A hash written with one cannot be verified with another when such a value is present, so every call site keeps the encoding it always used and `tests/foundations/test_hashing.py` freezes the output of all three. The token estimate counts compact JSON; the episode store used to count a form with spaces after the separators, so its estimates are now about a tenth lower.

---

### `foundations/identifiers.py` - identifier validation, injective file names and collision-free sequential ids

*90 lines · depends on: `foundations/atomic_io.py` · used by: `agent/orchestrator/models.py`, `agent/orchestrator/state_store.py`, `agent/retention_inventory.py`, `agent/task_runner.py`, `foundations/contracts.py`, `foundations/optimization/models.py`, `foundations/record_locks.py`, `foundations/run_fence.py` (+21 more) · not re-exported at the package root*

**Role in the workflow.** Every store that turns a caller-supplied id into a path validates it with `validate_identifier` or maps it with `file_safe_name`, so `../../x` can never leave the run root; the stores that number their own ids (`run-1`, `controller-2`, `orchestration-3`) reserve them through `reserve_sequential_identifier`.

**Contents**

- `is_valid_identifier(value: object) -> bool` - True for a string of 1 to 128 characters of letters, digits, `.`, `_` and `-` that starts with a letter or digit and does not end with a dot. · *Called by:* `orchestrator/state_store.py::OrchestrationStateStore.exists`, `foundations/identifiers.py::validate_identifier`, `state/orchestration.py::ControllerStateStore.exists`, `state/run_state_store.py::RunStateStore.exists`
- `validate_identifier(value: object, kind: str) -> str` - Returns the value or raises `ValueError` naming the kind, the offending value and the allowed shape; non-strings are rejected the same way. · *Called by:* `orchestrator/state_store.py::OrchestrationStateStore._record_path`, `orchestrator/state_store.py::OrchestrationStateStore.locked`, `state/elastic.py::ElasticSpawnRequest.request_id_is_an_identifier`, `state/orchestration.py::ControllerStateStore._events_path` (+6 more)
- `repeated_values(values: Iterable[Hashable]) -> list[Hashable]` - The values that occur more than once, each listed once in the order it first repeats. · *Called by:* `foundations/identifiers.py::require_unique`
- `require_unique(values: Iterable[Hashable], label: str) -> None` - Raises `ValueError` `<label> must be unique; repeated: "a", "b".` naming up to ten repeats (then `and N more`); the one place every plan, graph, tool, policy and specification validator reports a repeated id. · *Called by:* `orchestrator/models.py::AgentExecutionProfile.profile_authority_is_consistent`, `orchestrator/models.py::OrchestrationPolicy.configuration_ids_are_consistent`, `orchestrator/models.py::OrchestrationRequest.selected_skill_ids_are_unique`, `agent/task_runner.py::AgentTaskRunner._prepare_tools` (+28 more)
- `file_safe_name(value: str) -> str` - Returns the value unchanged when it is already a safe file name (at most 128 characters of letters, digits, `.`, `_`, `-`; not `.`, `..` or ending with a dot); otherwise a readable sanitized stem (at most 80 characters) plus `~` and the first 12 hex characters of the SHA-256 of the original, so two different inputs never share a file. · *Called by:* `orchestrator/state_store.py::OrchestrationStateStore._policy_path`, `agent/retention_inventory.py::_audit_items`, `agent/retention_inventory.py::_journal_items`, `agent/retention_inventory.py::_workspace_items` (+13 more)
- `reserve_sequential_identifier(claims: Path, prefix: str, is_taken: Callable[[str], bool], *, start: int=1) -> tuple[str, int]` - Walks `<prefix>-<n>` from `start`, skips ids that `is_taken` reports, and returns the first one whose claim file under `claims` it creates exclusively (`claim_exclusive`) together with the next number to try; two processes can never receive the same id. · *Called by:* `orchestrator/state_store.py::OrchestrationStateStore.reserve_orchestration_id`, `state/orchestration.py::ControllerStateStore.reserve_controller_id`, `state/run_state_store.py::RunStateStore.reserve_run_id`

**Algorithms & invariants.** A safe file name never contains `~`, so a mapped name cannot equal a passthrough name; two different unsafe inputs share a file only if their 12-hex digests collide. Reservation relies on exclusive file creation rather than on checking whether a record exists, which is what makes it safe across processes.

---

### `foundations/jcs.py` - RFC 8785 JSON canonicalization for evidence hashes and signatures

*127 lines · depends on: `foundations/hashing.py` · used by: `observability/audit_log.py`, `observability/run_checkpoints.py`, `observability/telemetry_store.py`, `observability/transparency.py`, `agent/retention.py`, `agent/definition_digest.py` · not re-exported at the package root*

**Role in the workflow.** The older `canonical_json` is Python's `json.dumps` with sorted keys; its bytes depend on Python's number and Unicode rules, so a verifier in another language cannot reproduce a hash or signature made over it. This module writes the bytes RFC 8785 defines, so any JCS implementation can. A record whose `schema_version` ends in `-v2` is hashed and signed this way; older records keep the legacy form and still verify.

**Contents**

- `jcs_json(value: Any) -> str` - The canonical text: no whitespace, keys sorted by UTF-16 code units, strings with only the escapes JSON requires, numbers as ECMAScript writes them. A value with no JSON form (a set, a datetime, a non-string key, NaN, Infinity, a lone surrogate) raises `TypeError` or `ValueError` naming its path, instead of being turned into text by `str()`. · *Called by:* `foundations/jcs.py::jcs_bytes`, `foundations/jcs.py::schema_message`
- `_is_plain(value: Any) -> bool` - Whether a value is made only of null, booleans, integers, strings, lists, tuples and objects with string keys inside the Basic Multilingual Plane, for which the C JSON encoder writes the same bytes. · *Called by:* `foundations/jcs.py::jcs_json`
- `jcs_bytes(value: Any) -> bytes` - The canonical text as UTF-8. · *Called by:* `agent/retention.py::tombstone_signed_message`, `foundations/jcs.py::jcs_hash`
- `jcs_hash(value: Any) -> str` - SHA-256 of `jcs_bytes`, as hex. · *Called by:* `agent/definition_digest.py::definition_digests`, `foundations/jcs.py::schema_hash`
- `digest_of_value(value: Any) -> str` - `jcs_hash`, or `legacy:` and the legacy canonical hash for a value with no JSON form (NaN, a set), so recording a digest never fails a run. · *Called by:* `agent/base_agent/agent.py::BaseAgent._call_tool`
- `uses_jcs(schema_version: str) -> bool` - True when the schema version ends in `-v2`. · *Called by:* `foundations/jcs.py::schema_hash`, `foundations/jcs.py::schema_message`
- `schema_hash(schema_version: str, value: Any) -> str` - The hash a record of that schema version carries: `jcs_hash` for `-v2`, the legacy `canonical_hash` otherwise. · *Called by:* `observability/audit_log.py::audit_entry_hash`, `observability/telemetry_store.py::event_hash`, `agent/retention.py::tombstone_hash`
- `schema_message(schema_version: str, value: Any) -> bytes` - The bytes a record of that schema version is signed over, chosen the same way. · *Called by:* `observability/run_checkpoints.py::RunHeadCheckpoint.signed_message`, `observability/transparency.py::MerkleTreeHead.signed_message`
- `_emit(value: Any, path: str) -> Any` - A generator of the output pieces; it carries the path (`$.a[0]`) so an error says where the bad value is.
- `_sorted_keys(value: dict[Any, Any], path: str) -> list[str]` - The keys sorted by their UTF-16 big-endian bytes, which orders them by code unit as RFC 8785 requires (a character beyond U+FFFF sorts by its surrogate pair); a non-string key raises `TypeError`.
- `_string(text: str, path: str) -> str` - `json.dumps` with `ensure_ascii=False`, after refusing a string that has no UTF-8 form (a lone surrogate).
- `number_text(value: float, path: str='$') -> str` - The ECMAScript `Number::toString` form of a float built from Python's shortest round-trip digits: positional notation from `1e-6` up to below `1e21`, exponent form beyond, `-0` and `0` both `0`, NaN and the infinities refused.

**Algorithms & invariants.** Integers are written exactly. RFC 8785 assumes IEEE-754 doubles, so an integer beyond ±(2^53−1) matches another implementation's output only if that implementation also parses it as an exact integer; the monotonic-clock field of a telemetry event can exceed that after about 104 days of uptime. The schema version, not a flag, picks the algorithm, so a ledger can hold v1 and v2 records in one chain.

---

### `foundations/json_limits.py` - depth bound for untrusted JSON-like payloads

*28 lines · depends on: nothing in the package · used by: `foundations/contracts.py`, `specifications/preprocessing.py`, `state/graph_models.py`, `state/project_state_models.py`, `state/shared_state.py` · not re-exported at the package root*

**Role in the workflow.** Validators on tool-call arguments, tool results, final outputs, graph node outputs and metadata, shared-state payloads, project-state transitions and parsed specification documents call `assert_json_depth` so a hostile or runaway payload is refused with a message naming the field, instead of failing later when pydantic serializes it.

**Contents**

- `assert_json_depth(value: Any, label: str, limit: int=MAX_JSON_DEPTH) -> Any` - Walks dicts, lists and tuples with an explicit stack (no recursion limit) and returns the value, or raises `ValueError` `<label> nests more than <limit> levels deep; the limit is <limit>.` when any branch exceeds `limit` (default `MAX_JSON_DEPTH`, 64). · *Called by:* `foundations/contracts.py::FinalTurn.output_is_bounded`, `foundations/contracts.py::ToolCall.arguments_are_bounded`, `foundations/contracts.py::ToolExecutionResult.output_is_bounded`, `specifications/preprocessing.py::SpecificationPreprocessor._parse` (+8 more)

**Algorithms & invariants.** The limit exists because pydantic's JSON-mode dump fails for payloads nested about 100 levels deep; 64 keeps every accepted payload serializable with a wide margin.

---

### `foundations/logging.py` - opt-in stdlib logging namespace for the few paths outside structured telemetry

*25 lines · depends on: nothing in the package · used by: `agent/model.py`, `agent/runtime.py`, `mcp/client.py`, `observability/audit_log.py`, `tools/tasks.py` · not re-exported at the package root*

**Role in the workflow.** The primary record is the hash-chained telemetry/audit store; logging only covers cases such as a host callback raising. A NullHandler keeps the SDK silent unless the host attaches its own handler to the `nailong_agent_sdk` logger.

**Contents**

- `get_logger(name: str) -> logging.Logger` - Returns a logger named `nailong_agent_sdk.<name>`. · *Called by:* `agent/model.py::<module>`, `agent/runtime.py::<module>`, `mcp/client.py::<module>`, `observability/audit_log.py::<module>` (+1 more)

*Module-level names:* `_ROOT_LOGGER_NAME`

---

### `foundations/optimization/__init__.py` - re-exports the PCKP models and solvers

*17 lines · depends on: `foundations/optimization/models.py`, `foundations/optimization/solvers.py` · used by: `foundations/benchmarks.py`, `memory/episode_store.py`, `specifications/evidence_graph.py` · not re-exported at the package root*

**Role in the workflow.** Convenience import surface for `ExactPckpSolver`, `GreedyPckpBaseline` and the problem/solution contracts.

---

### `foundations/optimization/models.py` - PCKP problem, item and solution contracts

*90 lines · depends on: `foundations/contracts.py`, `foundations/dependency_graph.py`, `foundations/identifiers.py` · used by: `foundations/optimization/__init__.py`, `foundations/optimization/solvers.py` · re-exported at the package root: 4 name(s)*

**Role in the workflow.** The compactor and the evidence packer translate their domain (episodes, source spans) into a `PckpProblem`, call a solver, and read back a `PckpSolution` certificate that is recorded in the decision dossier.

**Contents**

- **class `PckpStatus`** *(enum; bases: StrEnum)* - Whether the answer is proven optimal, only the best found within a limit, or infeasible because the mandatory closure alone exceeds the budget.
  - members: `OPTIMAL`, `BEST_EFFORT`, `INFEASIBLE_MANDATORY`
- **class `PckpItem`** *(pydantic model; bases: StrictModel)* - One item: id, integer token cost, integer utility, direct prerequisites and a `mandatory` flag. · *Instantiated by:* `memory/episode_store.py::InMemoryEpisodeStore._compact_exact_pckp`, `specifications/evidence_graph.py::StructuralContextSelector.select`
  - fields: `item_id`, `token_cost`, `utility`, `prerequisites`, `mandatory`
  - `PckpItem.prerequisites_are_unique_and_external() -> PckpItem` *(validator)* - Validator: prerequisites are unique and an item cannot require itself.
- **class `PckpProblem`** *(pydantic model; bases: StrictModel)* - A budget plus the item set; selecting an item forces selecting all its prerequisites. · *Instantiated by:* `memory/episode_store.py::InMemoryEpisodeStore._compact_exact_pckp`, `specifications/evidence_graph.py::StructuralContextSelector.select`
  - fields: `token_budget`, `items`
  - `PckpProblem.validate_problem_graph() -> PckpProblem` *(validator)* - Validator: unique ids, every prerequisite exists, and the prerequisite graph is acyclic.
- **class `PckpSolution`** *(pydantic model; bases: StrictModel)* - Solver certificate: status, selected and mandatory ids, cost, utility, upper bound, optimality gap, branch-node count, solver name, problem hash and diagnostics. · *Instantiated by:* `optimization/solvers.py::ExactPckpSolver._solve_branch_and_bound`, `optimization/solvers.py::ExactPckpSolver.solve`, `optimization/solvers.py::GreedyPckpBaseline.solve`, `optimization/solvers.py::_solve_rooted_forest`
  - fields: `status`, `selected_item_ids`, `mandatory_item_ids`, `token_cost`, `utility`, `upper_bound`, `optimality_gap`, `branch_nodes`, `solver`, `problem_hash`, `diagnostics`
- `_assert_acyclic(dependencies: dict[str, set[str]]) -> None` - Cycle check over the prerequisite map using the shared iterative `deterministic_cycles`; raises `ValueError` naming the first item of the first cycle (`PCKP dependencies contain a cycle at "<id>"`). · *Called within this file by:* `optimization/models.py::PckpProblem.validate_problem_graph`

---

### `foundations/optimization/solvers.py` - exact (tree DP / branch-and-bound) and greedy PCKP solvers

*601 lines · depends on: `foundations/hashing.py`, `foundations/optimization/models.py` · used by: `foundations/optimization/__init__.py` · re-exported at the package root: 2 name(s)*

**Role in the workflow.** `ExactPckpSolver` is what `InMemoryEpisodeStore` uses by default to choose which episodes survive compaction (retain the dependency-closed set with maximum utility under the token budget); `GreedyPckpBaseline` exists for comparison and benchmarks.

**Contents**

- **class `ExactPckpSolver`** *(class)* - Exact solver with an optional node limit (`max_branch_nodes`), a switch for the tree DP, and a tree-DP budget ceiling (default 50,000 tokens). · *Instantiated by:* `foundations/benchmarks.py::run_pckp_benchmark`, `memory/episode_store.py::InMemoryEpisodeStore._compact_exact_pckp`, `specifications/evidence_graph.py::StructuralContextSelector.select`
  - `ExactPckpSolver.__init__(*, max_branch_nodes: int | None=None, enable_tree_dynamic_program: bool=True, max_tree_token_budget: int=50000) -> None` - Validates the limits (node limit at least 1 when set, non-negative tree budget) and stores them.
  - `ExactPckpSolver.solve(problem: PckpProblem) -> PckpSolution` - Builds the item map, computes the mandatory closure, returns an INFEASIBLE_MANDATORY certificate if it exceeds the budget, otherwise uses the Pareto-frontier tree DP when every item has at most one prerequisite and `_frontier_bound` is within `max_tree_token_budget`, else branch-and-bound.
  - `ExactPckpSolver._solve_branch_and_bound(problem: PckpProblem, mandatory: set[str], dependents: dict[str, set[str]], problem_hash: str) -> PckpSolution` - The incumbent starts as a feasible selection rather than the mandatory set alone: the adaptive greedy baseline up to `GREEDY_SEED_MAX_ITEMS` (400) items, and beyond that `_seed_fill` (the near-linear `_adaptive_fill`, which selects what the adaptive greedy would; one pass of `_density_fill` when the closures are too large to hold), so a run stopped by the node limit returns at least that selection. Depth-first search over items in sorted-id order (exclusion branch first). Each node propagates constraints, prunes on cost over budget, on a fractional (LP-relaxation) upper bound below the incumbent, or on an equal bound with a higher cost, and equal-utility leaves resolve to the cheaper selection, then the smaller `tie_key`. If the node limit stops the search the result is BEST_EFFORT with the gap measured against the root bound. · *Called by:* `optimization/solvers.py::ExactPckpSolver.solve`
- **class `GreedyPckpBaseline`** *(class)* - Deterministic density-first baseline for the same objective; makes no optimality claim. · *Instantiated by:* `foundations/benchmarks.py::run_pckp_benchmark`
  - `GreedyPckpBaseline.solve(problem: PckpProblem) -> PckpSolution` - Repeatedly adds the best utility-per-cost dependency closure that still fits the budget (ties broken by utility, then cost, then id) until nothing fits.
- `tie_key(selected: Iterable[str]) -> tuple[tuple[int, str], ...]` - Total order for equal-utility, equal-cost selections: the sorted ids, each tagged 0, plus an end sentinel tagged 1, so the selection that includes the earliest differing id wins. Common items cancel, so the order is the same when applied to whole selections or to the parts a dynamic program merges.
- **class `_Selection`** *(class)* - Persistent rope of item ids: leaves hold ids and joins are O(1), so merging two partial selections never copies them; `ids` flattens iteratively and `key` caches `tie_key`.
  - `_Selection.__init__(ids: tuple[str, ...]=(), left: _Selection | None=None, right: _Selection | None=None) -> None` - Stores the leaf ids and optional left and right children.
  - `_Selection.join(left: _Selection, right: _Selection) -> _Selection` *(classmethod)* - Joins two ropes, returning the other one unchanged when either is empty. · *Called by:* `base_agent/agent.py::BaseAgent._execute_tool_call`, `base_agent/agent.py::BaseAgent._normalize_model_response`, `base_agent/agent.py::BaseAgent._pask_relevance_query`, `agent/elastic_context.py::_child_entry` (+83 more)
  - `_Selection.ids() -> tuple[str, ...]` *(property)* - Flattens the rope to a tuple with an explicit stack (no recursion limit). · *Called by:* `optimization/solvers.py::_Selection.__init__`, `optimization/solvers.py::_Selection.key`, `optimization/solvers.py::_solve_rooted_forest`, `memory/episode_store.py::InMemoryEpisodeStore._background_pass` (+5 more)
  - `_Selection.key() -> tuple[tuple[int, str], ...]` *(property)* - Cached `tie_key` of the flattened ids. · *Called by:* `openai_compatible/chat.py::_safe_parameters`, `agent/retention.py::_TombstoneAppender.record`, `agent/retention_inventory.py::_assemble`, `agent/task_runner.py::AgentTaskRunner.run` (+61 more)
- `_solve_rooted_forest(problem: PckpProblem, mandatory: set[str], problem_hash: str) -> PckpSolution` - Exact Pareto-frontier DP for a forest where each item has at most one prerequisite: each subtree keeps only the states no cheaper state matches in utility (so the table is bounded by the number of distinct utilities, not by the budget), child tables merge into their parent and root tables merge into the answer. Ties go to the lower cost, then `tie_key`. Always OPTIMAL. · *Called by:* `optimization/solvers.py::ExactPckpSolver.solve`
  - `_solve_rooted_forest.subtree_states(root_id: str) -> _States` - Builds the state table of one tree bottom-up over its preorder (no recursion), merging each child's table into its parent's; a mandatory child can never be left out.
- `_offer(states: _States, cost: int, utility: int, selection: _Selection) -> None` - Records a (cost, utility, selection) candidate if its cost slot is empty or it has higher utility or, at equal utility, a smaller `tie_key`.
- `_merge_states(left: _States, right: _States, budget: int, *, keep_left: bool) -> _States` - Combines two state tables under the budget: optionally keeps each left state alone (when the right subtree is optional), adds every affordable left+right pair and returns the dominance-pruned result.
- `_prune_dominated(states: _States) -> _States` - Keeps only states whose utility strictly exceeds that of every cheaper state. · *Called by:* `optimization/solvers.py::_solve_rooted_forest`
- `_frontier_bound(problem: PckpProblem) -> int` - `min(budget, total cost, total utility + 1)`: an upper bound on the number of states a frontier table can hold, used to decide whether the DP applies.
- `_dependents(items: Iterable[PckpItem]) -> dict[str, set[str]]` - Inverts the prerequisite relation into item -> set of dependents. · *Called by:* `optimization/solvers.py::ExactPckpSolver.solve`
- `_closure(seeds: set[str], items: dict[str, PckpItem]) -> set[str]` - All prerequisites reachable from the seeds, including the seeds (iterative, deterministic order). · *Called by:* `optimization/solvers.py::ExactPckpSolver.solve`, `optimization/solvers.py::GreedyPckpBaseline.solve`
- `_propagate(selected: set[str], excluded: set[str], items: dict[str, PckpItem], dependents: dict[str, set[str]]) -> tuple[set[str], set[str]] | None` - Fixpoint constraint propagation: selecting an item selects its prerequisites; excluding an item excludes its dependents; returns None on contradiction. · *Called by:* `optimization/solvers.py::ExactPckpSolver._solve_branch_and_bound`
- `_fractional_upper_bound(selected: set[str], excluded: set[str], items: dict[str, PckpItem], density_order: list[PckpItem], budget: int) -> Fraction` - Optimistic utility bound: selected utility plus a greedy fractional fill of the remaining budget by utility density (free items always taken); -1 when the selection already exceeds the budget. · *Called by:* `optimization/solvers.py::ExactPckpSolver._solve_branch_and_bound`
- `_density_fill(mandatory: set[str], items: dict[str, PckpItem], density_order: list[PckpItem], budget: int) -> set[str]` - One pass over the items in their fixed utility-per-cost order, adding each positive-utility item together with the prerequisites it still needs when the whole addition fits the budget; the incumbent of a large branch-and-bound search. · *Called by:* `optimization/solvers.py::ExactPckpSolver._solve_branch_and_bound`
- `_cost(selected: Iterable[str], items: dict[str, PckpItem]) -> int` - Sum of token costs of a selection. · *Called by:* `optimization/solvers.py::ExactPckpSolver._solve_branch_and_bound`, `optimization/solvers.py::ExactPckpSolver.solve`, `optimization/solvers.py::GreedyPckpBaseline.solve` (+2 more)
- `_utility(selected: Iterable[str], items: dict[str, PckpItem]) -> int` - Sum of utilities of a selection. · *Called within this file by:* `optimization/solvers.py::ExactPckpSolver._solve_branch_and_bound`, `optimization/solvers.py::ExactPckpSolver.solve`, `optimization/solvers.py::GreedyPckpBaseline.solve` (+1 more)
- `_is_rooted_forest(items: Iterable[PckpItem]) -> bool` - True when every item has at most one prerequisite (the tree-DP precondition). · *Called by:* `optimization/solvers.py::ExactPckpSolver.solve`
- `_problem_hash(problem: PckpProblem) -> str` - SHA-256 of the canonical problem JSON; ties a certificate to its exact input. · *Called by:* `optimization/solvers.py::ExactPckpSolver.solve`, `optimization/solvers.py::GreedyPckpBaseline.solve`
- `_fraction_text(value: Fraction) -> str` - Renders a `Fraction` as an integer or `n/d` string for exact bounds in certificates. · *Called by:* `optimization/solvers.py::ExactPckpSolver._solve_branch_and_bound`
- `_descending_id_key(value: str) -> tuple[int, ...]` - Negated code points so `max` picks the lexicographically first id. · *Called by:* `optimization/solvers.py::GreedyPckpBaseline.solve`

**Algorithms & invariants.** All arithmetic is exact (integers and `Fraction`), ordering is fixed (sorted ids), and no randomness or model call is involved, so a certificate is reproducible from its problem hash. `OPTIMAL` is only ever reported after a full proof; a bounded search is BEST_EFFORT. The tree DP and the branch-and-bound search break ties identically (higher utility, then lower cost, then `tie_key`), which is why both return the same selection.
- `_seed_fill(mandatory: set[str], items: dict[str, PckpItem], density_order: list[PckpItem], budget: int) -> set[str]` - The incumbent of a large search: `_adaptive_fill`, or `_density_fill` when the closures are too large to hold. · *Called by:* `optimization/solvers.py::ExactPckpSolver._solve_branch_and_bound`
- `_adaptive_fill(mandatory: set[str], items: dict[str, PckpItem], budget: int) -> set[str] | None` - The adaptive greedy selection in near-linear time: each item's remaining closure cost and utility are kept, a heap orders them by density, and choosing an item updates only the items whose closure contains what was added. It returns the selection `GreedyPckpBaseline` would (13,631 utility on a 2,000-item DAG in 0.06 s, against 39 s) and `None` when the closures together exceed `ADAPTIVE_FILL_MAX_CLOSURE_ENTRIES`. · *Called by:* `optimization/solvers.py::_seed_fill`
  - `_adaptive_fill.push(item_id: str) -> None` - Puts an item on the heap with its current remaining density and version, unless it is selected or adds no utility.

---

### `foundations/paths.py` - comparison of Windows extended-length path spellings as one location

*40 lines · depends on: nothing in the package · used by: `agent/openai_compatible/vision.py`, `agent/task_files.py`, `agent/task_runner.py`, `specifications/preprocessing.py`, `tools/artifacts.py`, `tools/core/services.py`, `tools/policy.py` · not re-exported at the package root*

**Role in the workflow.** Every check that a caller-supplied relative path stays inside a root resolves the path and compares it with the root: artifact writes, the core file tools, capability path scopes, specification and image loading, and a task's workspace. They call `relative_to_base` instead of `Path.relative_to`. `Path.resolve()` on Windows can return the same location as `\\?\C:\...`: CPython drops that marker only after resolving the shortened path again, and when that second lookup fails (it did, once, while other processes were replacing the file) the marker stays, so a file inside the root looked like it escaped it.

**Contents**

- `strip_extended_prefix(path: P) -> P` - Returns a Windows path without its extended-length marker: `\\?\C:\x` becomes `C:\x` and `\\?\UNC\server\share` becomes `\\server\share`. Any other path (including `\\?\Volume{...}` and `\\?\GLOBALROOT`, which name a different location without the marker) and every non-Windows path is returned unchanged. · *Called by:* `foundations/paths.py::relative_to_base`
- `relative_to_base(path: P, base: PurePath) -> P` - `path.relative_to(base)` after removing the extended-length marker from both sides, so the answer depends on the location and not on how Windows spelled it; raises the same `ValueError` as `PurePath.relative_to` when `path` is outside `base`. · *Called by:* `openai_compatible/vision.py::SourceVerifiedImageLoader.__call__`, `agent/task_files.py::_display`, `agent/task_files.py::_entry`, `agent/task_files.py::_target` (+8 more)

**Algorithms & invariants.** Only the comparison is normalised. Callers keep using the path `resolve()` returned for reading and writing, so a path too long for the legacy limit, which needs the marker, still opens. Only the drive and UNC forms are unwrapped, because those are the forms for which the marker adds nothing; a `PurePosixPath` is never rewritten, so a POSIX file name that happens to start with a backslash-question-backslash sequence is left alone. Matching is case-insensitive exactly where `PureWindowsPath` is.

---

### `foundations/proportions.py` - confidence intervals for a proportion and for a difference

*41 lines · depends on: nothing in the package · used by: `agent/model_replay.py`, `developer_tools/replay_repair.py` · not re-exported at the package root*

**Role in the workflow.** Replays are few and stochastic, so a pass rate needs an interval that behaves at small counts and at 0 and 1.

**Algorithms & invariants.** Wilson's score interval does not collapse at the extremes; Newcombe's difference interval combines the two Wilson intervals without a normal approximation to either proportion.

**Contents**

- `wilson_interval(successes: int, trials: int, z: float=Z_95) -> tuple[float, float]` - The 95% Wilson score interval for successes out of trials; (0, 1) when nothing was tried.
- `newcombe_difference(first: tuple[int, int], second: tuple[int, int], z: float=Z_95) -> tuple[float, float, float]` - The difference of two proportions with the Newcombe interval built from their Wilson intervals.

---

### `foundations/record_locks.py` - per-record cross-process locks, re-entrant for the holding thread

*62 lines · depends on: `foundations/atomic_io.py`, `foundations/identifiers.py` · used by: `agent/orchestrator/state_store.py`, `state/orchestration.py`, `state/project_state_store.py`, `state/run_state_store.py` · not re-exported at the package root*

**Role in the workflow.** A store that reads a record, changes it and writes it back holds the record's lock for that whole sequence, so two processes (or threads) changing the same run, controller, orchestration or project state take turns instead of overwriting one another. Each store keeps its locks under `<store>/.locks/`, one file per record, so unrelated records never wait for each other.

**Contents**

- **class `RecordLocks`** *(class)* - The lock set of one store directory: one lock file per record id. · *Instantiated by:* `orchestrator/state_store.py::OrchestrationStateStore.__init__`, `state/orchestration.py::ControllerStateStore.__init__`, `state/project_state_store.py::FileProjectStateStore.__init__`, `state/run_state_store.py::RunStateStore.__init__`
  - `RecordLocks.__init__(directory: Path, *, timeout_code: str, timeout_seconds: float=30.0) -> None` - Remembers the lock directory, the error code raised when the lock stays held and the wait in seconds (default 30); a timeout that is not positive raises `ValueError`.
  - `RecordLocks.hold(record_id: str) -> Iterator[None]` *(contextmanager)* - Holds the exclusive lock of `<directory>/<file_safe_name(record_id)>.lock` (`exclusive_file_lock`) for the body of the `with` block; after the timeout it raises `AgentSdkError` with the configured code, naming the lock file. The thread that holds the lock may take it again (a per-thread depth count keyed by the absolute lock path), so a command can call a method that locks the same record; any other thread, in this process or another, waits. · *Called by:* `orchestrator/state_store.py::OrchestrationStateStore.locked`, `orchestrator/state_store.py::OrchestrationStateStore.save_policy`, `state/orchestration.py::ControllerStateStore.locked`, `state/project_state_store.py::FileProjectStateStore.locked` (+1 more)
- `_depths() -> dict[str, int]` - The calling thread's table of the lock files it holds and how many times each; thread-local, created on first use. · *Called by:* `foundations/record_locks.py::RecordLocks.hold`

**Algorithms & invariants.** The lock is advisory: it covers the code that takes it, and every writer in the SDK does; readers do not, because a record is replaced atomically and a snapshot names the sidecar prefix it owns. The operating system releases the lock when its holder exits or is killed, so a crashed writer never leaves a stale lock; a run root on a network filesystem that does not implement file locking gets no cross-process exclusion from it. Re-entrance is per thread, not per task: no SDK code awaits while it holds a record lock, so two coroutines of one thread never interleave inside one. A command that spans stores takes the locks in a fixed order, orchestration, controller, run, project state, so two commands cannot wait for each other. `tests/state/test_concurrent_writers.py` drives several processes at one record and fails (with lost updates and a corrupt run history) when the locks are removed.

---

### `foundations/run_fence.py` - per-run write fence that retention raises before it deletes a run's records

*139 lines · depends on: `foundations/errors.py`, `foundations/identifiers.py` · used by: `memory/context_projection.py`, `observability/audit_log.py`, `observability/telemetry_store.py` · not re-exported at the package root*

**Role in the workflow.** Retention used to decide that a run was unchanged, delete its records and trust that nothing was written in between. The fence is the one authority writers and the pruner both obey: a file per run id under `.agent-retention/fences/`. A telemetry, audit or tool-result writer waits for it to clear before it takes its own lock and checks it again inside its critical section; the pruner creates it, enters each writer's critical section once (so every write already accepted is in the final footprint and none is accepted afterwards) and releases it when the run's records are gone.

**Contents**

- **class `FenceRecord`** *(dataclass)* - Frozen: who raised a fence, its process id and when. · *Instantiated by:* `foundations/run_fence.py::RunFence.begin`, `foundations/run_fence.py::RunFence.fenced_runs`, `foundations/run_fence.py::RunFence.holder_of`
  - fields: `run_id`, `holder`, `pid`, `started_at_utc`
- **class `RunFence`** *(class)* - The fence files of one run root. `wait_seconds` (default 10) is how long a writer waits for a fence to clear before it is refused. · *Instantiated by:* `memory/context_projection.py::FileToolResultJournal.__init__`, `observability/audit_log.py::AuditTranscriptStore.__init__`, `observability/telemetry_store.py::TelemetryStore.__init__`
  - `RunFence.__init__(run_root: Path, *, wait_seconds: float=DEFAULT_FENCE_WAIT_SECONDS) -> None` - Rejects a negative wait; nothing is created until a fence begins.
  - `RunFence.directory() -> Path` *(property)* - Property: the fence directory, `.agent-retention/fences/`.
  - `RunFence.path_for(run_id: str) -> Path` - The fence file of a run, named with the injective file-safe form of its id. · *Called by:* `foundations/run_fence.py::RunFence.begin`, `foundations/run_fence.py::RunFence.end`, `foundations/run_fence.py::RunFence.holder_of`, `foundations/run_fence.py::RunFence.is_fenced`
  - `RunFence.holder_of(run_id: str) -> FenceRecord | None` - The record of the fence on a run, None when there is none; an unreadable file is reported as holder `unreadable` (still a fence). · *Called by:* `agent/retention.py::RunRetention._interrupted`, `foundations/run_fence.py::RunFence.begin`, `foundations/run_fence.py::RunFence.raise_if_fenced`
  - `RunFence.fenced_runs() -> list[FenceRecord]` - Every readable fence, for recovery after an interrupted prune. · *Called by:* `agent/retention.py::RunRetention._recover`, `observability/telemetry_store.py::TelemetryStore.vacuum`
  - `RunFence.is_fenced(run_id: str) -> bool` - Whether a fence file exists for the run. · *Called by:* `agent/retention.py::RunRetention._pass`, `foundations/run_fence.py::RunFence.raise_if_fenced`, `foundations/run_fence.py::RunFence.wait_until_open`
  - `RunFence.raise_if_fenced(run_id: str, operation: str) -> None` - Raises `RUN_PRUNING` naming the run, the operation refused and the holder, with the three ways out (wait, finish the prune by running the same policy again, or use a new run id). · *Called by:* `foundations/run_fence.py::RunFence.wait_until_open`, `memory/context_projection.py::FileToolResultJournal.record_for_run`, `observability/audit_log.py::AuditTranscriptStore.append`, `observability/telemetry_store.py::TelemetryStore.append` (+1 more)
  - `RunFence.wait_until_open(run_id: str, operation: str) -> None` - Polls every 20 ms until the fence clears, then returns; at the deadline it raises through `raise_if_fenced`. · *Called by:* `memory/context_projection.py::FileToolResultJournal.record_for_run`, `observability/audit_log.py::AuditTranscriptStore.append`, `observability/telemetry_store.py::TelemetryStore.append`, `observability/telemetry_store.py::TelemetryStore.record_metric`
  - `RunFence.begin(run_id: str, *, holder: str) -> FenceRecord` - Creates the fence exclusively (`O_EXCL`), writes and fsyncs its record and returns it; an existing fence returns its holder's record instead of failing, so a retried prune resumes. · *Called by:* `agent/retention.py::RunRetention._prune_one`, `foundations/errors.py::_redact_pem_blocks`
  - `RunFence.end(run_id: str) -> None` - Removes the fence; absent is fine. · *Called by:* `base_agent/agent.py::BaseAgent._sleep_before_retry`, `agent/retention.py::RunRetention._prune_one`, `agent/retention.py::RunRetention._recover`, `agent/task_files.py::_decode_utf8` (+13 more)

**Algorithms & invariants.** A run id may be reused after its prune: the fence ends, a later writer starts a new incarnation and the earlier one stays in its tombstone. The fence is advisory for code that does not use the stores, and it binds only writers that share the run root's filesystem; the `TELEMETRY_RUN_CHANGED` check at the final deletion remains as the last guard.

---

### `foundations/suffix_search.py` - where a defect began in an ordered history, in O(log d) probes

*105 lines · depends on: nothing in the package · used by: `developer_tools/attribute_defect.py`, `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** Finds where the bad suffix of an ordered history starts without evaluating all of it. `find_suffix_start(count, is_bad)` probes the newest element, steps back 1, 2, 4, ... elements until it finds a good one and bisects the last gap; `SuffixStrategy.SCAN` walks back one element at a time instead; `SuffixStrategy.CONFIRMED` gallops and then probes every element still unprobed between the boundary and the newest, so it is exact for any history. `SuffixSearch.exact` says whether the probes made prove the boundary. `developer_tools/attribute_defect.py` runs it over the versions of an artifact, where `is_bad` is the caller's check on the content of a version.

**Contents**

- **class `SuffixStrategy`** *(enum; bases: StrEnum)* - `gallop` (the default: probe the newest element, then step back 1, 2, 4, ... elements and bisect) `scan` (walk back one element at a time) or `confirmed` (gallop, then probe the rest of the bad run, newest first, so the boundary moves above any good element still in it). · *Instantiated by:* `developer_tools/attribute_defect.py::_strategy`
- **class `SuffixSearch`** *(dataclass)* - The result: `start`, the first index of the bad suffix (None when the newest element is good); `last_good`, the index of the good element just before it (None when every element is bad); `probes`, each `(index, is_bad)` pair in the order it was evaluated; and the `strategy` used. Its `exact` property is derived from the probes alone. · *Instantiated by:* `foundations/suffix_search.py::find_suffix_start`
  - fields: `start`, `last_good`, `probes`, `strategy`
  - `SuffixSearch.exact() -> bool` *(property)* - Property: whether the probes prove `start` is the first element of the newest run of bad ones (every element from `start` to the newest probed bad, and the one before it probed good). Always true for `scan` and `confirmed`; `gallop` may leave it false on a history that is not bad through to the newest. · *Called by:* `developer_tools/attribute_defect.py::attribute_defect`
  - `SuffixSearch.evaluations() -> int` *(property)* - Property: the number of distinct elements evaluated. · *Called by:* `developer_tools/attribute_defect.py::_summary`
- `find_suffix_start(count: int, is_bad: Callable[[int], bool], *, strategy: SuffixStrategy=SuffixStrategy.GALLOP) -> SuffixSearch` - Requires `count` of at least 1 (a `ValueError` naming it otherwise). Evaluates the newest element first and returns after that one probe when it is good. `gallop` then steps back from the newest bad element by 1, 2, 4, ... (never past the first element) until a good one turns up and bisects the gap; `scan` walks back one element at a time; `confirmed` follows the gallop with a downward probe of every unprobed index between the boundary and the newest element and moves the boundary above the first good element it meets, so it is exact on any history at the price of up to d + 1 probes. Each index is evaluated at most once. · *Called by:* `developer_tools/attribute_defect.py::attribute_defect`
  - `find_suffix_start.probe(index: int) -> bool` - Evaluates `is_bad` once per index and records the pair in `probes`; a repeated index returns its first verdict. · *Called by:* `foundations/suffix_search.py::find_suffix_start`

**Algorithms & invariants.** `gallop` is exact when the history is good and then bad up to the newest element, and then costs at most `2*ceil(log2(d+1))+2` probes for a bad suffix of `d` elements however long the history is (scanning costs `d+1`). It always returns an adjacent good-to-bad pair, but if a defect was introduced, fixed and introduced again it can return the older pair; `scan` stops at the first good element walking back from the newest, so it returns the start of the newest unbroken bad run whatever precedes it. Probes are memoised by index, so no element is evaluated twice, and `probes` lists them in the order made.

---

### `foundations/text.py` - newline-only line splitting and UTF-8 well-formedness for durable text

*50 lines · depends on: nothing in the package · used by: `foundations/errors.py`, `observability/audit_log.py`, `observability/otlp.py`, `observability/telemetry_models.py`, `specifications/preprocessing.py`, `tools/artifacts.py`, `tools/core/helpers.py`, `tools/core/services.py` · not re-exported at the package root*

**Role in the workflow.** Durable stores and parsers split text with `split_lines`, which breaks only on `\r\n`, `\r` and `\n`, so characters such as U+2028 or a form feed inside a JSON string can no longer cut a record in two; ids and payloads that reach disk are checked or scrubbed for unpaired surrogates, which UTF-8 cannot encode.

**Contents**

- `split_lines(text: str, *, keepends: bool=False) -> list[str]` - Splits on `\r\n`, `\r` or `\n` only (unlike `str.splitlines`), dropping the empty final element a trailing newline would produce; `keepends=True` keeps the terminators. · *Called by:* `specifications/preprocessing.py::SpecificationPreprocessor._line_nodes`, `tools/artifacts.py::ArtifactStore.diff`, `core/helpers.py::_bounded_regex_search`, `core/helpers.py::_read_lines` (+2 more)
- `same_line_ends(text: str, old: str, new: str) -> tuple[str, str]` - `old` and `new` with Windows line ends when the file has them and `old` is not found as it was written, so an edit matches and keeps the file's line ends.
- `join_ends(head: bytes, tail: bytes, omitted: int) -> str` - The kept start and end of an output as text, with a line saying how many bytes were left out between them; a character cut at either edge is dropped, not shown broken. · *Called by:* `tools/supervisor.py::_OutputCapture.text`
- `scrub_surrogates(text: str) -> str` - Replaces every unpaired surrogate code point with U+FFFD; ASCII text is returned untouched. · *Called by:* `foundations/errors.py::_redact_content`, `foundations/errors.py::_redact_value`, `foundations/errors.py::contains_secret_text`, `observability/otlp.py::_any_value` (+1 more)
- `assert_well_formed_text(value: str, field: str) -> str` - Returns the string or raises `ValueError` naming the field, the surrogate code point (`U+D800`) and its index. · *Called by:* `observability/audit_log.py::AuditLogEntry.identifiers_are_well_formed`, `observability/telemetry_models.py::DecisionSource.identifier_is_well_formed`, `observability/telemetry_models.py::TelemetryContext.identifiers_are_well_formed`
---

### `foundations/version.py` - the installed package name and version, and the identity strings derived from them

*23 lines · depends on: nothing in the package · used by: `mcp/server.py`, `observability/otlp.py`, `observability/trace_context.py`, `tools/core/helpers.py`, `tools/core/services.py` · not re-exported at the package root*

**Role in the workflow.** What the package calls itself, in one place: the MCP server reports `PACKAGE_NAME` and `package_version()`, and the web tools identify themselves with `http_user_agent`. The version is read from the installed distribution's metadata, so `pyproject.toml` is the only place it is written.

**Contents**

- `package_version() -> str` - The installed distribution's version, read once and cached; `0+unknown` when the distribution is not installed (a source tree that was never `pip install`ed). · *Called by:* `foundations/version.py::http_user_agent`, `mcp/server.py::<module>`, `observability/otlp.py::_scope`, `observability/trace_context.py::_process_resource`
- `http_user_agent(role: str) -> str` - `nailong-agent-sdk/<version> <role>`, the User-Agent of the web fetch and web search clients. · *Called by:* `core/helpers.py::_http_get_public`, `core/services.py::DuckDuckGoHtmlClient._search`

**Algorithms & invariants.** `PACKAGE_NAME` is the distribution name `nailong-agent-sdk`; the import name is `nailong_agent_sdk`.

*Module-level names:* `PACKAGE_NAME`

---

### `foundations/word_rank.py` - ranking texts by the words of a question

*67 lines · depends on: nothing in the package · used by: `state/project_state_engine.py` · not re-exported at the package root*

**Role in the workflow.** BM25 over plain words: rare words count more, and a long text gains nothing from being long. The project-state view uses it to choose what fits the task; the CLI uses it for the wiki, lessons and earlier conversations. It matches words and not meaning.

**Contents**

- `words(text: str) -> list[str]` - The words in lower case without a plural s; `run_id` also counts as its parts, and one-character words are left out.
- `rank(query: str, texts: Mapping[str, str]) -> list[tuple[str, float]]` - The keys of the texts that share a word with the query, best first, with their score.
- `best_passage(query: str, text: str, size: int) -> str` - The part of a text that answers the query best, as it is written.
