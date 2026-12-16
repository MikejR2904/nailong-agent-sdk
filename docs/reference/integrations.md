# `integrations/` - optional, authority-preserving bridges to external frameworks and evaluators

Nothing in this package is imported by the core runtime. Each adapter loads its optional dependency lazily (`require_optional_module`) and keeps one rule: the SDK owns authority, evidence and durable state, and only a bounded, sanitised projection plus digests cross the boundary. `contracts.py` and `_utils.py` define that boundary (an `InteropRunEnvelope`, `InteropReceipt`, the sanitiser for key names and credential-shaped values, and the digest helper); `jev/` wraps the TypeSafe Jev evaluator as read-only advice (verification, exploration ordering, single-to-multi routing lift) that local policy may accept, reject or escalate; `langchain.py` and `langgraph.py` run SDK agents inside those frameworks or run a framework graph inside an SDK graph node.

| File | Lines | Role |
|---|---:|---|
| [`integrations/__init__.py`](#integrations__init__py---public-surface-of-the-integrations-package) | 109 | public surface of the integrations package |
| [`integrations/_utils.py`](#integrations_utilspy---private-sanitiser-digest-and-optional-import-helpers) | 152 | private sanitiser, digest and optional-import helpers |
| [`integrations/contracts.py`](#integrationscontractspy---framework-neutral-interop-contracts) | 98 | framework-neutral interop contracts |
| [`integrations/jev/__init__.py`](#integrationsjev__init__py---public-surface-of-the-jev-package) | 61 | public surface of the Jev package |
| [`integrations/jev/advisory.py`](#integrationsjevadvisorypy---verification-gate-that-adds-a-non-authoritative-jev-signal) | 143 | verification gate that adds a non-authoritative Jev signal |
| [`integrations/jev/architecture.py`](#integrationsjevarchitecturepy---monotonic-single-to-multi-routing-advice) | 164 | monotonic single-to-multi routing advice |
| [`integrations/jev/decision.py`](#integrationsjevdecisionpy---optional-typesafe-jev-evaluator) | 297 | optional TypeSafe Jev evaluator |
| [`integrations/jev/exploration.py`](#integrationsjevexplorationpy---optional-prioritisation-of-an-already-approved-candidate-set) | 149 | optional prioritisation of an already-approved candidate set |
| [`integrations/jev/models.py`](#integrationsjevmodelspy---jev-question-answer-request-result-and-receipt-contracts) | 171 | Jev question, answer, request, result and receipt contracts |
| [`integrations/jev/receipts.py`](#integrationsjevreceiptspy---receipt-sinks-for-jev-evaluations) | 57 | receipt sinks for Jev evaluations |
| [`integrations/langchain.py`](#integrationslangchainpy---optional-langchain-adapters) | 266 | optional LangChain adapters |
| [`integrations/langgraph.py`](#integrationslanggraphpy---optional-langgraph-adapters) | 317 | optional LangGraph adapters |
| [`integrations/observer.py`](#integrationsobserverpy---record-a-langchain-or-langgraph-run-in-the-ledger-and-as-opentelemetry-spans) | 601 | record a LangChain or LangGraph run in the ledger and as OpenTelemetry spans |
| [`integrations/receipts.py`](#integrationsreceiptspy---receipt-sinks-for-external-operations) | 65 | receipt sinks for external operations |

---

### `integrations/__init__.py` - public surface of the integrations package

*109 lines · depends on: `integrations/contracts.py`, `integrations/jev/__init__.py`, `integrations/langchain.py`, `integrations/langgraph.py`, `integrations/receipts.py` · used by: no other module (entry point or re-exported only) · not re-exported at the package root*

**Role in the workflow.** Re-exports the contracts, the Jev advisory classes, the LangChain and LangGraph adapters and the receipt sinks; importing it never imports LangChain, LangGraph or TypeSafe.

---

### `integrations/_utils.py` - private sanitiser, digest and optional-import helpers

*152 lines · depends on: `foundations/errors.py`, `foundations/hashing.py` · used by: `integrations/contracts.py`, `integrations/jev/decision.py`, `integrations/jev/models.py`, `integrations/langchain.py`, `integrations/langgraph.py` · not re-exported at the package root*

**Role in the workflow.** Every contract validator and every receipt digest in this package calls these.

**Contents**

- `_canonical_key(value: Any) -> str` - Normalises a key (camelCase, kebab, spaces, case) to lowercase snake form so variants of a forbidden name cannot slip through. · *Called by:* `integrations/_utils.py::assert_sanitized_interop_value`
- `assert_sanitized_interop_value(value: Any, *, _depth: int=0, _path: str='$') -> None` - Rejects values unsafe for a framework boundary: non-JSON types (tuples, sets, bytes and non-dict mappings raise `TypeError` naming the type and JSON path), nesting deeper than 16, lists over 256 items, objects over 128 entries, keys over 256 characters, strings over 16,384 characters, any dictionary key that is a credential or transcript name (token, secret, password, message, messages, approval, audit, capability and similar, including collapsed variants) and any string value that looks like a credential (`Bearer ...`, `sk-...`, `password=...`, private-key blocks, the shapes `redact_secrets` masks). Every message names the offending JSON path (`$.a[1].b`). · *Called by:* `integrations/_utils.py::canonical_digest`, `integrations/contracts.py::ExternalDecisionRequest.state_is_safe`, `integrations/contracts.py::ExternalDecisionResult.answers_are_safe`, `integrations/contracts.py::InteropRunEnvelope.projection_is_safe` (+5 more)
- `checked_interop_value(value: Any) -> Any` - Runs the sanitiser and re-raises its `TypeError` as `ValueError`, so a pydantic validator reports a `ValidationError` instead of leaking a raw `TypeError`; returns the value. · *Called by:* `integrations/contracts.py::InteropRunEnvelope.projection_is_safe`, `jev/models.py::JevDecisionRequest.state_is_redacted_json`
- **class `OptionalDependencyError`** *(exception; bases: RuntimeError)* - `RuntimeError` subclass raised when an optional dependency is missing; its message names the module and the exact `nailong-agent-sdk[<extra>]` install hint, and Jev reports it verbatim. · *Instantiated by:* `integrations/_utils.py::require_optional_module`
- `canonical_digest(value: Any) -> str` - Sanitises, then hashes with `canonical_hash`. Use it only for values that really cross the boundary; hashing a value whose keys include a forbidden name raises. · *Called by:* `integrations/contracts.py::InteropRunEnvelope.projection_digest_matches_projection`, `jev/models.py::JevDecisionRequest.state_digest`, `integrations/langgraph.py::LangGraphSdkNodeBinding.binding_digest`
- `require_optional_module(module_name: str, extra_name: str) -> Any` - Imports an optional dependency or raises `OptionalDependencyError` naming the module and the install hint `nailong-agent-sdk[<extra>]`. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._request_once`, `integrations/langchain.py::LangChainSdkRunnable.as_runnable`, `integrations/langchain.py::LangChainSdkToolFacade.as_tool`, `integrations/langgraph.py::build_langgraph_state_graph`

*Module-level names:* `_FORBIDDEN_KEYS`, `_FORBIDDEN_COLLAPSED_KEYS`, `_MAX_INTEROP_DEPTH`, `_MAX_INTEROP_LIST_ITEMS`, `_MAX_INTEROP_MAPPING_ENTRIES`, `_MAX_INTEROP_STRING_CHARS`

---

### `integrations/contracts.py` - framework-neutral interop contracts

*98 lines · depends on: `foundations/contracts.py`, `integrations/_utils.py` · used by: `integrations/__init__.py`, `integrations/jev/advisory.py`, `integrations/jev/architecture.py`, `integrations/jev/decision.py`, `integrations/jev/exploration.py`, `integrations/jev/models.py`, `integrations/jev/receipts.py`, `integrations/langchain.py` (+2 more) · re-exported at the package root: 4 name(s)*

**Role in the workflow.** `InteropRunEnvelope` carries sanitised state into a framework node, and `InteropReceipt` records what an external operation did; the Jev classes consume `JevDecisionProvider`, a read-only evaluator protocol over Jev's own request and result.

**Contents**

- **class `InteropFailureMode`** *(enum; bases: StrEnum)* - What a host wants when an optional external call is unavailable: escalate, reject or fall back to the deterministic result.
  - members: `ESCALATE`, `REJECT`, `FALLBACK_DETERMINISTIC`
- **class `InteropOperationStatus`** *(enum; bases: StrEnum)* - succeeded, rejected, escalated, unavailable or failed.
  - members: `SUCCEEDED`, `REJECTED`, `ESCALATED`, `UNAVAILABLE`, `FAILED`
- **class `InteropRunEnvelope`** *(pydantic model; bases: StrictModel)* - Sanitised state crossing a boundary: run, task and graph node ids, external thread id, remaining turn budget, state reference, projection and its digest.
  - fields: `schema_version`, `run_id`, `task_id`, `graph_node_id`, `external_thread_id`, `remaining_turn_budget`, `state_reference`, `projection`, `projection_digest`, `ledger_event_hash`
  - `InteropRunEnvelope.projection_is_safe(projection: dict[str, Any]) -> dict[str, Any]` *(validator, classmethod)* - Validator: the projection passes the sanitiser, and an unsupported type is reported as a `ValidationError`.
  - `InteropRunEnvelope.projection_digest_matches_projection() -> InteropRunEnvelope` *(validator)* - Validator: fills the digest when absent and rejects a wrong caller-supplied digest.
- **class `InteropReceipt`** *(pydantic model; bases: StrictModel)* - Digest-only evidence record of an external operation: provider, operation, status, run id, projection and result digests, model, request and checkpoint ids, duration, retries and a detail code. · *Instantiated by:* `integrations/langgraph.py::LangGraphSdkNode._emit_receipt`
  - fields: `schema_version`, `provider`, `operation`, `status`, `run_id`, `projection_digest`, `result_digest`, `provider_model`, `provider_request_id`, `external_checkpoint_id`, `external_parent_checkpoint_id`, `duration_ms`, `retry_count`, `detail_code`

**Algorithms & invariants.** `SanitizedStateProjector` and `AsyncSanitizedStateProjector` are callable type aliases defined here.

*Module-level names:* `SanitizedStateProjector`, `AsyncSanitizedStateProjector`

---

### `integrations/jev/__init__.py` - public surface of the Jev package

*61 lines · depends on: `integrations/jev/advisory.py`, `integrations/jev/architecture.py`, `integrations/jev/decision.py`, `integrations/jev/exploration.py`, `integrations/jev/models.py`, `integrations/jev/receipts.py` · used by: `integrations/__init__.py` · not re-exported at the package root*

**Role in the workflow.** Re-exports the Jev models, evaluator, advisory gate, architecture router, exploration advisor and receipt sinks. Jev is a typed evaluator, never an executor or an authority.

---

### `integrations/jev/advisory.py` - verification gate that adds a non-authoritative Jev signal

*144 lines · depends on: `agent/verification.py`, `foundations/contracts.py`, `integrations/contracts.py`, `integrations/jev/models.py`, `observability/telemetry_models.py` · used by: `integrations/jev/__init__.py` · re-exported at the package root: 2 name(s)*

**Role in the workflow.** Registered as a verification gate: the deterministic gate runs first and a failure is final; only after it passes is Jev asked, and Jev's answer can lower confidence but never accept a locally failed output.

**Contents**

- **class `JevAdvisoryPolicy`** *(pydantic model; bases: StrictModel)* - Fixed policy: the noul question id, the minimum probability, the unavailable mode and a version.
  - fields: `question_id`, `minimum_noul`, `on_unavailable`, `policy_version`
- **class `JevAdvisoryVerificationGate`** *(class)* - Composes a deterministic gate with Jev.
  - `JevAdvisoryVerificationGate.__init__(deterministic_gate: VerificationGate, evaluator: JevDecisionProvider, request_factory: JevRequestFactory, policy: JevAdvisoryPolicy) -> None` - Stores the gate, evaluator, request factory and policy.
  - `JevAdvisoryVerificationGate.verify(context: VerificationContext) -> VerificationReturn` *(async)* - Runs the deterministic gate, returns its failure, otherwise builds a request, evaluates it and applies the policy.
  - `JevAdvisoryVerificationGate._apply_policy(result: JevDecisionResult, local: VerificationDecision) -> VerificationDecision` - Unavailable results follow the failure mode; the named question must be a noul answer; passes when the probability meets the minimum. A decision names `jev-advisory` as its verifier, the model-mediated class and evidence (question id, probability, minimum, policy version and the local verifier's id); text in the evidence is cut to 512 characters so a long provider message cannot break the decision. · *Called by:* `jev/advisory.py::JevAdvisoryVerificationGate.verify`
- `_unavailable_decision(mode: InteropFailureMode, reason: str | None) -> VerificationDecision` - Fallback accepts, escalate rejects with `Escalation required`, reject rejects, each naming the reason. · *Called by:* `jev/advisory.py::JevAdvisoryVerificationGate._apply_policy`
- `_fallback(passed: bool, reason: str, evidence: dict[str, str]) -> VerificationDecision` - The decision of an unavailable evaluation: `verifier_id` `jev-advisory`, the deterministic class and the failure mode in its evidence. · *Called by:* `jev/advisory.py::_unavailable_decision`, `memory/semantic_compaction.py::SemanticCompactor.__init__`, `memory/semantic_compaction.py::SemanticCompactor._produce`, `memory/semantic_compaction.py::SemanticCompactor.with_archive`

*Module-level names:* `JevRequestFactory`, `JEV_ADVISORY_VERIFIER_ID`, `_EVIDENCE_TEXT_CHARS`

---

### `integrations/jev/architecture.py` - monotonic single-to-multi routing advice

*164 lines · depends on: `foundations/contracts.py`, `integrations/contracts.py`, `integrations/jev/models.py` · used by: `agent/orchestrator/models.py`, `agent/orchestrator/orchestrator.py`, `integrations/jev/__init__.py` · re-exported at the package root: 3 name(s)*

**Role in the workflow.** `Orchestrator.prepare` calls `advise` after the deterministic route; Jev may lift single-agent to multi-agent when its choice confidence meets the minimum and can never lower a multi-agent route.

**Contents**

- **class `JevArchitectureRoutingPolicy`** *(pydantic model; bases: StrictModel)* - Model, minimum confidence (default 0.8), unavailable mode (fallback-deterministic or reject; escalate is refused) and version.
  - fields: `model`, `minimum_confidence`, `on_unavailable`, `policy_version`
  - `JevArchitectureRoutingPolicy.on_unavailable_has_a_routing_meaning(mode: InteropFailureMode) -> InteropFailureMode` *(validator, classmethod)* - Validator: refuses `escalate`, because the router returns advice and has no escalation channel, naming the two supported modes.
- **class `JevArchitectureAdvice`** *(pydantic model; bases: StrictModel)* - Receipt-backed advice: deterministic and chosen architecture, whether the deterministic fallback was used, a reason and the Jev result. · *Instantiated by:* `jev/architecture.py::JevArchitectureRouter._unavailable_advice`, `jev/architecture.py::JevArchitectureRouter.advise`
  - fields: `deterministic_architecture`, `architecture`, `used_deterministic_fallback`, `reason`, `result`
- **class `JevArchitectureRouter`** *(class)* - Maps a typed Jev answer to a route under the local policy.
  - `JevArchitectureRouter.__init__(evaluator: JevDecisionProvider, policy: JevArchitectureRoutingPolicy) -> None` - Stores the evaluator and policy.
  - `JevArchitectureRouter.advise(*, run_id: str, deterministic_architecture: Literal['single-agent', 'multi-agent'], state: dict[str, Any], deadline_seconds: float=20) -> JevArchi...` *(async)* - Returns a no-op advice (no Jev call) for a deterministic multi-agent route; otherwise asks a fixed single-versus-multi choice question and lifts only on a high-confidence multi-agent answer. · *Called by:* `orchestrator/orchestrator.py::Orchestrator.prepare`
  - `JevArchitectureRouter._unavailable_advice(result: JevDecisionResult, detail: str | None=None) -> JevArchitectureAdvice` - Raises `RuntimeError` in reject mode; in fallback mode keeps the single-agent route with the reason. · *Called by:* `jev/architecture.py::JevArchitectureRouter.advise`

---

### `integrations/jev/decision.py` - optional TypeSafe Jev evaluator

*297 lines · depends on: `foundations/hashing.py`, `integrations/_utils.py`, `integrations/contracts.py`, `integrations/jev/models.py`, `integrations/jev/receipts.py` · used by: `integrations/jev/__init__.py` · re-exported at the package root: 1 name(s)*

**Role in the workflow.** `evaluate` runs up to `max_attempts` bounded calls to `typesafe_sdk`, normalises the response into typed answers checked against the question spec, records a digest-only receipt and returns the result; any failure becomes an UNAVAILABLE result whose reason is only `provider-<exception type>`.

**Contents**

- **class `JevResponseError`** *(exception; bases: ValueError)* - `ValueError` subclass for problems the SDK itself detects in a provider response; its message is safe to record. · *Instantiated by:* `jev/decision.py::_to_mapping`, `jev/decision.py::_validate_answers_match_spec`
- **class `TypeSafeJevDecisionEvaluator`** *(class)* - Concrete provider using `typesafe-sdk` only when selected; construction performs no call and infers no credentials.
  - `TypeSafeJevDecisionEvaluator.__init__(*, receipt_sink: JevReceiptSink, policy_version: str='jev-advisory-v1', client_factory: Callable[[], Any] | None=None) -> None` - Stores the receipt sink, policy version and optional client factory.
  - `TypeSafeJevDecisionEvaluator.evaluate(request: JevDecisionRequest) -> JevDecisionResult` *(async)* - Times the evaluation, converts any exception into an UNAVAILABLE result with a bounded reason, records a receipt and returns the result.
  - `TypeSafeJevDecisionEvaluator._evaluate_with_bounded_attempts(request: JevDecisionRequest) -> JevDecisionResult` *(async)* - Retries immediately up to `max_attempts`, each attempt under the request deadline, and re-raises the last error. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator.evaluate`
  - `TypeSafeJevDecisionEvaluator._request_once(request: JevDecisionRequest) -> Any` *(async)* - Lazily imports `typesafe_sdk`, builds the client (async-context-managed if supported) and calls `system_one` with the state, questions and model. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._evaluate_with_bounded_attempts`
  - `TypeSafeJevDecisionEvaluator._record_receipt(request: JevDecisionRequest, result: JevDecisionResult, *, policy_outcome: str) -> None` *(async)* - Builds the receipt and passes it to the sink (awaiting it if needed). · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator.evaluate`
- `_make_typesafe_questions(sdk: Any, spec: JevQuestionSpec) -> dict[str, Any]` - Converts the question spec into the SDK's Noul, Choice and Score objects. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._request_once`
- `_normalize_jev_response(response: Any, request: JevDecisionRequest, *, duration_ms: float, retry_count: int) -> JevDecisionResult` - Reads answers from `answers` or the grouped `nouls`, `choices`, `scores` collections, validates them, checks them against the spec and computes the response digest and token counts. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._evaluate_with_bounded_attempts`
- `_to_mapping(value: Any) -> Mapping[str, Any]` - Accepts a mapping, a pydantic-style object or any object with attributes; anything else raises `JevResponseError` naming the response type. · *Called by:* `jev/decision.py::_grouped_answers`, `jev/decision.py::_normalize_jev_response`
- `_grouped_answers(payload: Mapping[str, Any]) -> dict[str, Any]` - Flattens the grouped answer collections, filling in each answer's type. · *Called by:* `jev/decision.py::_normalize_jev_response`
- `_validate_answers_match_spec(answers: Mapping[str, JevAnswer], spec: JevQuestionSpec) -> None` - Requires the same question ids, matching answer types and, for choices, a valid choice and probabilities for exactly the declared options; each failure raises `JevResponseError` naming the spec, question and options. · *Called by:* `jev/decision.py::_normalize_jev_response`
- `_safe_provider_error(error: Exception) -> str` - Returns `provider-<exception class>`; the text after a colon is added only for errors whose messages are safe by construction: the SDK's own `JevResponseError` and `OptionalDependencyError`, a timeout (names the deadline), and pydantic validation errors (field paths and error codes, never the offending values). Any other exception contributes only its class name. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator.evaluate`
- `_duration_ms(started: float) -> float` - Elapsed milliseconds. · *Called within this file by:* `jev/decision.py::TypeSafeJevDecisionEvaluator.evaluate`
- `_string_or_none(value: Any) -> str | None` - A non-empty string or None. · *Called by:* `jev/decision.py::_normalize_jev_response`
- `_nonnegative_int_or_none(value: Any) -> int | None` - A non-negative integer or None. · *Called by:* `jev/decision.py::_normalize_jev_response`

---

### `integrations/jev/exploration.py` - optional prioritisation of an already-approved candidate set

*149 lines · depends on: `foundations/contracts.py`, `foundations/identifiers.py`, `integrations/contracts.py`, `integrations/jev/models.py` · used by: `integrations/jev/__init__.py` · re-exported at the package root: 2 name(s)*

**Role in the workflow.** A host passes candidates it already authorised; Jev picks one; the result cannot create nodes or change state, and failure falls back to the best deterministic rank.

**Contents**

- **class `ExplorationCandidate`** *(pydantic model; bases: StrictModel)* - A redacted candidate: id, summary, deterministic rank and provenance reference.
  - fields: `candidate_id`, `summary`, `deterministic_rank`, `provenance_ref`
- **class `JevExplorationAdvice`** *(pydantic model; bases: StrictModel)* - The selected candidate id (or None), whether the deterministic fallback was used and the Jev result. · *Instantiated by:* `jev/exploration.py::JevExplorationAdvisor.prioritize`
  - fields: `selected_candidate_id`, `used_deterministic_fallback`, `result`
- **class `JevExplorationAdvisor`** *(class)* - Prioritises a bounded candidate set with a Jev choice question.
  - `JevExplorationAdvisor.__init__(evaluator: JevDecisionProvider, *, model: str, max_candidates: int=64, on_unavailable: InteropFailureMode=InteropFailureMode.FALLBACK_DETERMINISTI...` - Rejects a `max_candidates` outside 2 to 255 (the options a Jev choice question can carry) with a `ValueError` naming the value; stores the evaluator, model, candidate limit and unavailable mode.
  - `JevExplorationAdvisor.prioritize(run_id: str, candidates: Sequence[ExplorationCandidate], *, instructions: str, deadline_seconds: float=20) -> JevExplorationAdvice` *(async)* - Rejects fewer than two candidates, more than the bound (messages give the counts) and repeated candidate ids, orders candidates by rank then id, asks a choice question over their ids, and returns Jev's pick if it names a known candidate; otherwise rejects or falls back to the first candidate. · *No in-package callers (public API, entry point, or protocol hook).*

---

### `integrations/jev/models.py` - Jev question, answer, request, result and receipt contracts

*171 lines · depends on: `foundations/contracts.py`, `foundations/hashing.py`, `integrations/_utils.py`, `integrations/contracts.py` · used by: `integrations/jev/__init__.py`, `integrations/jev/advisory.py`, `integrations/jev/architecture.py`, `integrations/jev/decision.py`, `integrations/jev/exploration.py`, `integrations/jev/receipts.py` · re-exported at the package root: 5 name(s)*

**Role in the workflow.** A host fixes a `JevQuestionSpec` per purpose; the Jev classes hand a `JevDecisionRequest` to a `JevDecisionProvider` (the shipped one is `TypeSafeJevDecisionEvaluator`), which validates the response into typed answers; a `JevDecisionReceipt` records the outcome.

**Contents**

- **class `JevQuestionKind`** *(enum; bases: StrEnum)* - noul, choice or score.
  - members: `NOUL`, `CHOICE`, `SCORE`
- **class `JevNoulQuestion`** *(pydantic model; bases: StrictModel)* - A yes/no probability question with optional true and false criteria.
  - fields: `type`, `instructions`, `criteria`
- **class `JevChoiceQuestion`** *(pydantic model; bases: StrictModel)* - A choice among 2-255 labelled options (`MAX_CHOICE_CRITERIA`). · *Instantiated by:* `jev/architecture.py::JevArchitectureRouter.advise`, `jev/exploration.py::JevExplorationAdvisor.prioritize`
  - fields: `type`, `instructions`, `criteria`
- **class `JevScoreQuestion`** *(pydantic model; bases: StrictModel)* - A score with 2-10 criteria.
  - fields: `type`, `instructions`, `criteria`
- **class `JevQuestionSpec`** *(pydantic model; bases: StrictModel)* - Host-owned, versioned set of up to 64 questions for one purpose. · *Instantiated by:* `jev/architecture.py::JevArchitectureRouter.advise`, `jev/exploration.py::JevExplorationAdvisor.prioritize`
  - fields: `spec_id`, `version`, `questions`
  - `JevQuestionSpec.question_ids_are_nonempty(questions: dict[str, JevQuestion]) -> dict[str, JevQuestion]` *(validator, classmethod)* - Validator: question ids are non-blank.
  - `JevQuestionSpec.digest() -> str` *(property)* - Property: content digest of the spec (option labels are not sanitised). · *Called by:* `agent/retention_anchor.py::_short`, `foundations/identifiers.py::file_safe_name`, `jev/decision.py::_normalize_jev_response`, `jev/models.py::JevDecisionResult.unavailable` (+26 more)
- **class `JevDecisionRequest`** *(pydantic model; bases: StrictModel)* - One bounded, redacted evaluation request: purpose, run id, sanitised state, question spec, model, deadline and up to three attempts. · *Instantiated by:* `jev/architecture.py::JevArchitectureRouter.advise`, `jev/exploration.py::JevExplorationAdvisor.prioritize`
  - fields: `schema_version`, `purpose`, `run_id`, `state`, `question_spec`, `model`, `deadline_seconds`, `max_attempts`
  - `JevDecisionRequest.state_is_redacted_json(state: dict[str, Any]) -> dict[str, Any]` *(validator, classmethod)* - Validator: the state passes the sanitiser, and an unsupported type is reported as a `ValidationError`.
  - `JevDecisionRequest.state_digest() -> str` *(property)* - Property: digest of the state. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._record_receipt`, `jev/decision.py::_normalize_jev_response`, `jev/models.py::JevDecisionResult.unavailable`
- **class `JevNoulAnswer`** *(pydantic model; bases: StrictModel)* - A probability in [0, 1].
  - fields: `type`, `noul`
- **class `JevChoiceAnswer`** *(pydantic model; bases: StrictModel)* - A chosen option, option probabilities and a confidence.
  - fields: `type`, `choice`, `probabilities`, `confidence`
- **class `JevScoreAnswer`** *(pydantic model; bases: StrictModel)* - A score with legend, probabilities and a confidence.
  - fields: `type`, `score`, `legend`, `probabilities`, `confidence`
- **class `JevDecisionResult`** *(pydantic model; bases: StrictModel)* - Typed result without the submitted state or question text: status, answers, digests, token counts, duration, retries and unavailable reason. · *Instantiated by:* `jev/decision.py::_normalize_jev_response`
  - fields: `schema_version`, `status`, `model`, `provider_request_id`, `answers`, `state_digest`, `question_spec_digest`, `response_digest`, `input_tokens`, `output_tokens`, `duration_ms`, `retry_count`, `unavailable_reason`
  - `JevDecisionResult.unavailable(request: JevDecisionRequest, reason: str, *, duration_ms: float) -> JevDecisionResult` *(classmethod)* - Builds an UNAVAILABLE result carrying the request's digests and a reason. · *Called by:* `jev/decision.py::TypeSafeJevDecisionEvaluator.evaluate`
- **class `JevDecisionProvider`** *(Protocol; bases: Protocol)* - Read-only Jev evaluator protocol; implementations never receive authority objects. `JevAdvisoryVerificationGate`, `JevArchitectureRouter` and `JevExplorationAdvisor` take one, and `TypeSafeJevDecisionEvaluator` is the shipped implementation.
  - `JevDecisionProvider.evaluate(request: JevDecisionRequest) -> JevDecisionResult` *(async)* - Evaluate one Jev request and return the typed result.
- **class `JevDecisionReceipt`** *(class; bases: InteropReceipt)* - Interop receipt extended with the question spec identity, policy version and outcome and token counts. · *Instantiated by:* `jev/decision.py::TypeSafeJevDecisionEvaluator._record_receipt`
  - fields: `schema_version`, `question_spec_id`, `question_spec_version`, `question_spec_digest`, `policy_version`, `policy_outcome`, `input_tokens`, `output_tokens`

**Algorithms & invariants.** The Jev gate, router and advisor are typed against `JevDecisionProvider`, whose `evaluate` receives the Jev request and returns the Jev result.

*Module-level names:* `JevQuestion`, `JevAnswer`, `_JEV_ANSWER_ADAPTER`

---

### `integrations/jev/receipts.py` - receipt sinks for Jev evaluations

*57 lines · depends on: `integrations/contracts.py`, `integrations/jev/models.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py` · used by: `integrations/jev/__init__.py`, `integrations/jev/decision.py` · re-exported at the package root: 2 name(s)*

**Role in the workflow.** `TypeSafeJevDecisionEvaluator` calls the sink once per evaluation; the telemetry sink records `interop.jev.decision` without the submitted state or questions.

**Contents**

- **class `InMemoryJevReceiptStore`** *(dataclass)* - Test and development sink.
  - fields: `receipts`
  - `InMemoryJevReceiptStore.__call__(receipt: JevDecisionReceipt) -> None` - Appends a receipt.
- **class `TelemetryJevReceiptSink`** *(class)* - Emits receipt metadata only.
  - `TelemetryJevReceiptSink.__init__(telemetry: TelemetryStore, context_factory: Callable[[JevDecisionReceipt], TelemetryContext]) -> None` - Stores the telemetry store and a context factory.
  - `TelemetryJevReceiptSink.__call__(receipt: JevDecisionReceipt) -> None` - Emits an evaluator-actor, tool-authority event (INFO when succeeded, WARNING otherwise).

*Module-level names:* `JevReceiptSink`

---

### `integrations/langchain.py` - optional LangChain adapters

*266 lines · depends on: `agent/base_agent/__init__.py`, `agent/model.py`, `foundations/contracts.py`, `foundations/errors.py`, `integrations/_utils.py`, `integrations/contracts.py`, `tools/tools.py` · used by: `integrations/__init__.py` · re-exported at the package root: 4 name(s)*

**Role in the workflow.** A LangChain Runnable can serve as the SDK model, an SDK run can be exposed as a Runnable, and an SDK tool can be exposed as a LangChain tool that re-enters the host's governed `ToolExecutor`. LangChain is never the security monitor.

**Contents**

- **class `AsyncLangChainRunnable`** *(Protocol; bases: Protocol)* - Structural protocol for a Runnable or chat model.
  - `AsyncLangChainRunnable.ainvoke(input: Any, config: Mapping[str, Any] | None=None) -> Any` *(async)* - Invoke asynchronously with input and optional config.
- **class `LangChainAgentModelAdapter`** *(class)* - Uses an injected Runnable as an SDK model adapter, with a host prompt projector and typed turn parser; never infers a tool call from prose.
  - `LangChainAgentModelAdapter.__init__(runnable: AsyncLangChainRunnable, prompt_projector: LangChainPromptProjector, turn_parser: LangChainTurnParser, *, config_factory: Callable[[Model...` - Stores the runnable, projector, parser and optional config factory.
  - `LangChainAgentModelAdapter.next_turn(context: ModelContext) -> AgentTurn | ModelTurnResponse` *(async)* - Projects the prompt, checks it with the chat-pair sanitiser, sanitises the config, invokes the runnable, parses and validates the turn.
- **class `LangChainSdkRunnable`** *(class)* - Exposes a host-built SDK agent as an async Runnable; by default it returns the run's outcome only, and `include_trace=True` adds the prompt context, episode summaries, events and profile.
  - `LangChainSdkRunnable.__init__(agent_factory: LangChainAgentFactory, *, include_trace: bool=False) -> None` - Stores the agent factory and whether the result keeps its trace.
  - `LangChainSdkRunnable.ainvoke(input: ScopedAgentTask | Mapping[str, Any], config: Mapping[str, Any] | None=None) -> dict[str, Any]` *(async)* - Builds or validates the task, runs the agent and returns the result projection: the outcome fields (status, task id, iterations, output, reason, failure, escalation), or the whole `AgentResult` dump when the runnable was built with `include_trace=True`; ignores framework config. · *Called within this file by:* `integrations/langchain.py::LangChainSdkRunnable.as_runnable`
  - `LangChainSdkRunnable.as_runnable() -> Any` - Wraps `ainvoke` in a real `RunnableLambda` (needs `langchain_core`). · *No in-package callers (public API, entry point, or protocol hook).*
- **class `LangChainSdkToolFacade`** *(class)* - A schema-only LangChain tool whose calls go through the SDK executor after a local preflight.
  - `LangChainSdkToolFacade.__init__(tool: ToolDefinition, executor: ToolExecutor, invocation_factory: LangChainToolInvocationFactory, *, preflight: LangChainToolPreflight | None=None...` - Stores the tool, executor, invocation factory and optional preflight.
  - `LangChainSdkToolFacade.ainvoke(arguments: Mapping[str, Any]) -> dict[str, Any]` *(async)* - Builds the invocation, checks it matches the declared tool and payload, validates the arguments against the tool's input schema (a mismatch returns a failed result naming the tool and the schema path, and the executor is never called), runs the optional preflight (a returned value short-circuits) and otherwise executes through the executor, dropping the `failure` field. · *Called within this file by:* `integrations/langchain.py::LangChainSdkToolFacade.as_tool.call`
  - `LangChainSdkToolFacade.as_tool() -> Any` - Builds a `StructuredTool` with the SDK JSON schema unchanged. · *No in-package callers (public API, entry point, or protocol hook).*
    - `LangChainSdkToolFacade.as_tool.call(**kwargs: Any) -> dict[str, Any]` *(async)* - The tool coroutine; dispatches only through `ainvoke`. · *Called by:* `base_agent/agent.py::BaseAgent._apply_tool_outcome_to_project_state`, `base_agent/agent.py::BaseAgent._effective_call`, `base_agent/agent.py::BaseAgent._episode_summary_text`, `base_agent/agent.py::BaseAgent._execute_profiled_tool_call` (+19 more)
  - `LangChainSdkToolFacade._validate_invocation(invocation: ToolInvocationContext, payload: dict[str, Any]) -> None` - Requires the invocation's tool name and arguments to equal the declared tool and dispatched payload. · *Called by:* `integrations/langchain.py::LangChainSdkToolFacade.ainvoke`
- `parse_structured_sdk_turn(response: Any, _: ModelContext) -> AgentTurn` - Accepts a mapping or pydantic-style response and validates it as an `AgentTurn`; anything else raises `TypeError`. · *No in-package callers (public API, entry point, or protocol hook).*
- `_assert_safe_langchain_prompt(prompt: Any) -> None` - Allows at most one system and one user message with only role and content, each a non-empty string of at most 16,384 characters (errors name the message index and what was found); everything else must pass the generic sanitiser. · *Called by:* `integrations/langchain.py::LangChainAgentModelAdapter.next_turn`
- `_agent_result_projection(result: AgentResult, *, include_trace: bool=False) -> dict[str, Any]` - The outcome fields of an `AgentResult` (`_RESULT_OUTCOME_FIELDS`), or its full JSON dump with `include_trace`. · *Called by:* `integrations/langchain.py::LangChainSdkRunnable.ainvoke`
- `_result_mapping(result: Any) -> dict[str, Any]` - Converts a preflight result (model or mapping) to a dictionary. · *Called by:* `integrations/langchain.py::LangChainSdkToolFacade.ainvoke`

*Module-level names:* `_AGENT_TURN_ADAPTER`, `_RESULT_OUTCOME_FIELDS`, `LangChainPromptProjector`, `LangChainTurnParser`, `LangChainAgentFactory`, `LangChainToolPreflight`, `LangChainToolInvocationFactory`

---

### `integrations/langgraph.py` - optional LangGraph adapters

*317 lines · depends on: `agent/base_agent/__init__.py`, `agent/model.py`, `agent/runtime.py`, `agent/verification.py`, `foundations/contracts.py`, `foundations/hashing.py`, `integrations/_utils.py`, `integrations/contracts.py`, `integrations/receipts.py`, `observability/telemetry_models.py`, `observability/trace_context.py`, `state/graph_models.py`, `tools/tools.py` · used by: `integrations/__init__.py` · re-exported at the package root: 6 name(s)*

**Role in the workflow.** `LangGraphSdkNode` runs a bounded SDK agent as a LangGraph node and returns a compact digest-bearing transition; `LangGraphNodeExecutor` does the reverse, running a compiled LangGraph inside an SDK graph node through a projector and a typed reducer.

**Contents**

- **class `LangGraphSdkNodeBinding`** *(dataclass)* - Host-owned binding for one LangGraph node: definition, task adapter, model factory, optional tool factory, gates, hooks and version.
  - fields: `node_name`, `definition`, `task_adapter`, `model_factory`, `tool_executor_factory`, `verification_gates`, `pre_tool_hooks`, `post_tool_hooks`, `binding_version`
  - `LangGraphSdkNodeBinding.binding_digest() -> str` *(property)* - Property: digest of node name, identity, instruction version and binding version. · *Called by:* `integrations/langgraph.py::LangGraphSdkNode.__call__`
- **class `LangGraphSdkNode`** *(class)* - A callable node that invokes a host-owned SDK agent from a sanitised envelope.
  - `LangGraphSdkNode.__init__(services: AgentRuntimeServices, binding: LangGraphSdkNodeBinding, envelope_factory: Callable[[Mapping[str, Any]], InteropRunEnvelope], *, receipt_...` - Stores the services, binding, envelope factory and receipt sink.
  - `LangGraphSdkNode.__call__(state: Mapping[str, Any]) -> dict[str, Any]` *(async)* - Builds and validates the envelope, runs the agent, emits a receipt and returns `{agent_sdk_transition: ...}` with the status, remaining budget and digests; on any exception emits a FAILED receipt (`sdk-node-<type>`) and re-raises. Result digests use `canonical_hash`, which does not apply the key sanitiser, so the agent's output keys never cause a spurious failure. The agent runs under the trace derived from the envelope's run id and names the envelope's `graph_node_id` (else the node name) as its node.
  - `LangGraphSdkNode._validate_envelope(envelope: InteropRunEnvelope) -> None` - Requires a positive remaining turn budget and a sanitised projection (outside the receipt-emitting try block). · *Called by:* `integrations/langgraph.py::LangGraphSdkNode.__call__`
  - `LangGraphSdkNode._emit_receipt(envelope: InteropRunEnvelope, status: InteropOperationStatus, *, result_digest: str, duration_ms: float, detail_code: str | None=None) -> None` *(async)* - Builds an interop receipt (with checkpoint ids from the projection) and passes it to the sink. · *Called by:* `integrations/langgraph.py::LangGraphSdkNode.__call__`
- **class `LangGraphApprovalChallenge`** *(pydantic model; bases: StrictModel)* - Display-safe, resumable approval payload; not a decision.
  - fields: `challenge_id`, `action_digest`, `policy_version`, `expires_at_utc`, `display_summary`, `idempotency_key`
- `langgraph_interrupt_payload(challenge: LangGraphApprovalChallenge) -> dict[str, Any]` - The only payload safe to pass to a LangGraph interrupt. · *No in-package callers (public API, entry point, or protocol hook).*
- **class `AsyncLangGraphRunnable`** *(Protocol; bases: Protocol)* - Structural protocol for a compiled LangGraph.
  - `AsyncLangGraphRunnable.ainvoke(input: Mapping[str, Any], config: Mapping[str, Any] | None=None) -> Any` *(async)* - Invoke asynchronously.
- **class `LangGraphNodeExecutor`** *(class)* - Adapts a compiled LangGraph to the SDK `NodeExecutor` protocol.
  - `LangGraphNodeExecutor.__init__(runnable: AsyncLangGraphRunnable, input_projector: LangGraphInputProjector, output_reducer: LangGraphOutputReducer, *, config_factory: Callable[[G...` - Stores the runnable, input projector, output reducer and optional config factory.
  - `LangGraphNodeExecutor.execute(node: GraphNode, context: GraphNodeExecutionContext) -> GraphNodeResult` *(async)* - Projects and sanitises input and config, invokes the runnable and requires the reducer to return a `GraphNodeResult`. · *Called within this file by:* `integrations/langgraph.py::LangGraphNodeExecutor.as_node_executor`
  - `LangGraphNodeExecutor.as_node_executor() -> NodeExecutor` - Returns `execute` as a `NodeExecutor`. · *No in-package callers (public API, entry point, or protocol hook).*
- `build_langgraph_state_graph(state_schema: type[Any], node_name: str, sdk_node: LangGraphSdkNode) -> Any` - Lazily imports LangGraph and builds a START to node to END graph around one SDK node. · *No in-package callers (public API, entry point, or protocol hook).*
- `_interop_status(status: AgentRunStatus) -> InteropOperationStatus` - Maps agent statuses to interop statuses (blocked maps to escalated, cancelled to rejected). · *Called by:* `integrations/langgraph.py::LangGraphSdkNode.__call__`
- `_duration_ms(started: float) -> float` - Elapsed milliseconds. · *Called within this file by:* `integrations/langgraph.py::LangGraphSdkNode.__call__`
- `_optional_string(value: Any) -> str | None` - A non-empty string or None. · *Called by:* `integrations/langgraph.py::LangGraphSdkNode._emit_receipt`

*Module-level names:* `LangGraphTaskAdapter`, `LangGraphModelFactory`, `LangGraphToolExecutorFactory`, `LangGraphInputProjector`, `LangGraphOutputReducer`

---

### `integrations/observer.py` - record a LangChain or LangGraph run in the ledger and as OpenTelemetry spans

*451 lines · depends on: `foundations/hashing.py`, `integrations/_utils.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `observability/trace_context.py` · used by: `integrations/__init__.py`, `developer_tools/prov_export.py`, `developer_tools/trail.py` · re-exported from `integrations`*

**Role in the workflow.** The other adapters here let the SDK drive a framework and keep authority. This one is the other direction: the application is a LangChain or LangGraph program the SDK does not run, and the SDK only watches. A callback handler passed as `config={"callbacks": [handler]}` (LangGraph uses LangChain's callbacks) writes each model call, tool call and graph node to the hash-chained telemetry ledger as a started event and a completed or failed one, with its parent, duration, the model and token counts the provider reported, and the digest and size of what went in and out. With a tracer, or `FrameworkObserver.with_opentelemetry`, it opens an OpenTelemetry span for each with the GenAI attributes and takes the ledger event's trace and span ids from the active span, so the ledger and the exported trace name the same things. A run observed this way can be verified for chain integrity, exported as PROV-JSON (`export-prov`) and read as a trace by a judge (`judge-trail`); the existing OTLP export of the SDK's own runs is separate.

**Algorithms & invariants.** This is observation, not control: the framework decides what runs and the ledger shows what it said it did, with the authority label of what produced the content (model-mediated for a model call, tool for a tool, deterministic for a node). Prompts and outputs are not stored, only digests and character counts, unless `excerpt_chars` is set. A node of a LangGraph graph is recorded as a chain with its `langgraph_node` and step; other chains only when `record_chains` is set or they are the root. Token counts, the response model and the stop reason are what the provider reported and are left out, not estimated, when it did not. A start with no end is a run that died or is running, listed by `unfinished()`; a failure to record or to open a span is counted in `failures` and never raised into the application. The handler's `raise_error` is False for the same reason.

**Contents**

- `FRAMEWORK_STARTED_EVENT` is `framework.started`, `FRAMEWORK_COMPLETED_EVENT` is `framework.completed` and `FRAMEWORK_FAILED_EVENT` is `framework.failed`; `KINDS` is `llm`, `tool` and `chain`; `MAX_NAME_CHARS` is `200`.
- **class `SpanLike`** *(Protocol; bases: Protocol)* - What the observer needs of a span: `set_attribute`, `end` and `get_span_context`.
  - `SpanLike.set_attribute(self, key: str, value: Any) -> None` - Sets one attribute.
  - `SpanLike.end(self) -> None` - Ends the span.
  - `SpanLike.get_span_context(self) -> Any` - The span's context, with `is_valid`, `trace_id` and `span_id`.
- **class `TracerLike`** *(Protocol; bases: Protocol)* - What the observer needs of a tracer: `start_span`.
  - `TracerLike.start_span(self, name: str, context: Any=None, attributes: Mapping[str, Any] | None=None) -> SpanLike` - Opens a span, with a parent context when one is given.
- **class `_Open`** *(dataclass)* - A run that has started and not ended: its kind, name, parent, start, ids, span and the digest of its input. · *Instantiated by:* `integrations/observer.py::FrameworkObserver.started`
- **class `FrameworkObserver`** *(class)* - Turns the lifecycle of a framework's model, tool and chain runs into ledger events and spans. · *Instantiated by:* `integrations/observer.py::FrameworkObserver.with_opentelemetry`
  - `FrameworkObserver.__init__(self, telemetry: TelemetryStore, run_id: str, *, framework: str='langchain', tracer: TracerLike | None=None, context_for: Callable[[SpanLike], Any] | None=None, excerpt_chars: int=0, record_chains: bool=False, trace_id: str | None=None, background: bool=False, queue_size: int=DEFAULT_QUEUE_SIZE, max_batch: int=DEFAULT_BATCH) -> None` - A negative `excerpt_chars` raises `ValueError`; without a tracer no span is opened. With `background` events go to a `BackgroundAppender`: a callback returns without waiting for the disk, and an event handed over and not yet stored is lost if the process dies, so call `flush` or `close` (or use `with`).
  - `FrameworkObserver.with_opentelemetry(cls, telemetry: TelemetryStore, run_id: str, **fields: Any) -> FrameworkObserver` *(classmethod)* - An observer that opens spans on the global OpenTelemetry tracer provider; without `opentelemetry-api` it raises `OptionalDependencyError` naming the `otel` extra.
  - `FrameworkObserver.callback_handler(self) -> Any` - A LangChain callback handler that reports to this observer.
  - `FrameworkObserver.started(self, kind: str, key: str, *, name: str, parent: str | None=None, attributes: Mapping[str, Any] | None=None, node: str | None=None, step: int | None=None, inputs: Any=None) -> None` - Records that a run began; a kind outside `KINDS` raises `ValueError`.
  - `FrameworkObserver.finished(self, key: str, *, outputs: Any=None, attributes: Mapping[str, Any] | None=None) -> None` - Records that a run ended well, with what the provider or tool reported.
  - `FrameworkObserver.failed(self, key: str, error: BaseException | str) -> None` - Records that a run ended with an error and marks its span.
  - `FrameworkObserver.unfinished(self) -> list[str]` - The framework ids of runs that started and have not ended.
  - `FrameworkObserver.written(self) -> int` *(property)* - How many events are in the ledger; with `background` fewer than `recorded` until `flush`.
  - `FrameworkObserver.flush(self, timeout: float | None=None) -> bool` - Waits until every event recorded so far is in the ledger; True at once when not in the background.
  - `FrameworkObserver.close(self, timeout: float | None=None) -> None` - Writes what is queued and stops the writer.
  - `FrameworkObserver.__enter__(self) -> FrameworkObserver` - Returns itself.
  - `FrameworkObserver.__exit__(self, *details: object) -> None` - Closes it.
  - `FrameworkObserver._wanted_chain(self, parent: str | None, node: str | None) -> bool` - Whether a chain is recorded: a graph node, a root, or any when `record_chains` is set.
  - `FrameworkObserver._open_span(self, kind: str, name: str, attributes: Mapping[str, Any] | None, enclosing: _Open | None) -> SpanLike | None` - Opens a span under its parent's, or None without a tracer or when opening fails.
  - `FrameworkObserver._ids(self, key: str, span: SpanLike | None) -> tuple[str, str]` - The trace and span ids of the active span, or ones derived from the run and the key.
  - `FrameworkObserver._close_span(self, opened: _Open, details: Mapping[str, Any], error: str | None) -> None` - Sets the final attributes and ends the span.
  - `FrameworkObserver._excerpt_of(self, label: str, text: str) -> dict[str, str]` - The excerpt entry for a payload, empty when excerpts are off.
  - `FrameworkObserver._record(self, event_type: str, status: str, key: str, opened: _Open, payload: Mapping[str, Any], *, severity: TelemetrySeverity=TelemetrySeverity.INFO) -> None` - Writes one event to the ledger, counting a failure instead of raising.
- `_span_name(kind: str, name: str, attributes: Mapping[str, Any] | None) -> str` - `chat gpt-x`, `execute_tool add` or `invoke_agent node`. · *Called by:* `integrations/observer.py::FrameworkObserver._open_span`
- `_text(value: Any) -> str` - A value as text for hashing and sizing. · *Called by:* `integrations/observer.py::FrameworkObserver.started`
- `_describe(value: Any) -> Any` - A JSON-able form of a framework object. · *Called by:* `integrations/observer.py::_text`
- `_plain_attributes(values: Mapping[str, Any]) -> dict[str, Any]` - Attribute values reduced to what OpenTelemetry accepts, without the ones that are None. · *Called by:* `integrations/observer.py::FrameworkObserver.finished`
- `llm_attributes(serialized: Mapping[str, Any] | None, metadata: Mapping[str, Any] | None, invocation: Mapping[str, Any] | None) -> dict[str, Any]` - The GenAI request attributes of a model call, from what LangChain passes at its start. · *Called by:* `integrations/observer.py::_handler_class`
- `llm_result_attributes(response: Any) -> dict[str, Any]` - The GenAI response attributes of a finished call from an `LLMResult`: model, id, stop reason, token counts; one the provider left out is None. · *Called by:* `integrations/observer.py::_handler_class`
- `_first_generation(response: Any) -> tuple[Any, dict[str, Any]]` - The first generation's message and its generation info. · *Called by:* `integrations/observer.py::llm_result_attributes`
- `_identifier(serialized: Mapping[str, Any] | None) -> str | None` - The last part of a serialized object's id. · *Called by:* `integrations/observer.py::llm_attributes`
- `_handler_class() -> type` - The callback handler class, built once the first time it is needed so importing this module never imports LangChain. · *Called by:* `integrations/observer.py::FrameworkObserver.callback_handler`
  - **class `_handler_class.NailongCallbackHandler`** *(class; bases: BaseCallbackHandler)* - A LangChain callback handler that reports to a `FrameworkObserver`.
  - `_handler_class.NailongCallbackHandler.__init__(self, observer: FrameworkObserver) -> None` - Binds the observer.
  - `_handler_class.NailongCallbackHandler.on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: Any, parent_run_id: Any=None, tags: Any=None, metadata: Any=None, **kwargs: Any) -> None` - Records a chat model call starting.
  - `_handler_class.NailongCallbackHandler.on_llm_start(self, serialized: Any, prompts: Any, *, run_id: Any, parent_run_id: Any=None, tags: Any=None, metadata: Any=None, **kwargs: Any) -> None` - Records a completion model call starting.
  - `_handler_class.NailongCallbackHandler._llm_start(self, serialized: Any, inputs: Any, run_id: Any, parent_run_id: Any, metadata: Any, extra: Mapping[str, Any]) -> None` - Starts a model run with its GenAI request attributes.
  - `_handler_class.NailongCallbackHandler.on_llm_end(self, response: Any, *, run_id: Any, **kwargs: Any) -> None` - Records a model call ending with what the provider reported.
  - `_handler_class.NailongCallbackHandler.on_llm_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None` - Records a model call failing.
  - `_handler_class.NailongCallbackHandler.on_tool_start(self, serialized: Any, input_str: str, *, run_id: Any, parent_run_id: Any=None, tags: Any=None, metadata: Any=None, inputs: Any=None, **kwargs: Any) -> None` - Records a tool call starting with the GenAI tool attributes.
  - `_handler_class.NailongCallbackHandler.on_tool_end(self, output: Any, *, run_id: Any, **kwargs: Any) -> None` - Records a tool call ending.
  - `_handler_class.NailongCallbackHandler.on_tool_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None` - Records a tool call failing.
  - `_handler_class.NailongCallbackHandler.on_chain_start(self, serialized: Any, inputs: Any, *, run_id: Any, parent_run_id: Any=None, tags: Any=None, metadata: Any=None, **kwargs: Any) -> None` - Records a chain or graph node starting, when it is one that is recorded.
  - `_handler_class.NailongCallbackHandler.on_chain_end(self, outputs: Any, *, run_id: Any, **kwargs: Any) -> None` - Records a chain ending.
  - `_handler_class.NailongCallbackHandler.on_chain_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None` - Records a chain failing.
- `_node(metadata: Any) -> str | None` - The LangGraph node name in a run's metadata. · *Called by:* `integrations/observer.py::_handler_class`
- `_step(metadata: Any) -> int | None` - The LangGraph step in a run's metadata. · *Called by:* `integrations/observer.py::_handler_class`
- `_generations(response: Any) -> Any` - The texts of a result's generations, for hashing and sizing. · *Called by:* `integrations/observer.py::_handler_class`

### `integrations/receipts.py` - receipt sinks for external operations

*65 lines · depends on: `integrations/contracts.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py` · used by: `integrations/__init__.py`, `integrations/langgraph.py` · re-exported at the package root: 3 name(s)*

**Role in the workflow.** Adapters call a sink with each `InteropReceipt`; the telemetry sink persists it as an `interop.external_operation` event.

**Contents**

- **class `InMemoryInteropReceiptStore`** *(dataclass)* - Test and development sink that keeps receipts in a list.
  - fields: `receipts`
  - `InMemoryInteropReceiptStore.__call__(receipt: InteropReceipt) -> None` - Appends a receipt.
- **class `TelemetryInteropReceiptSink`** *(class)* - Persists digest-only receipts in the telemetry ledger.
  - `TelemetryInteropReceiptSink.__init__(telemetry: TelemetryStore, context_factory: Callable[[InteropReceipt], TelemetryContext]) -> None` - Stores the telemetry store and a context factory.
  - `TelemetryInteropReceiptSink.__call__(receipt: InteropReceipt) -> None` - Emits the receipt with INFO severity when it succeeded and WARNING otherwise.

*Module-level names:* `InteropReceiptSink`
