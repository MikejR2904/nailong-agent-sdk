# `observability/` - tamper-evident records of what a run did

Three independent records of a run, all written outside the model's context: the **telemetry ledger** (SQLite, one hash chain per run, plus metric observations), the **audit transcript** (append-only JSONL per run, hash chained, fsynced per entry, with a readable markdown rendering) and the **profiler** (timed spans for harness phases). `BaseAgent` writes all three; the MCP tools and `developer_tools/inspect.py` read and verify them. Every durable payload is passed through the secret redactor and rejects hidden-reasoning keys before it is hashed. Runs carry W3C trace and span ids (`trace_context.py`), and `otlp.py` exports a run's spans, log records and metrics to an OTLP/HTTP collector by reading the ledger, never on the write path. The writers all honour the per-run fence that retention raises before it deletes a run (`foundations/run_fence.py`), and the telemetry file can be compacted with an explicit `vacuum`.

| File | Lines | Role |
|---|---:|---|
| [`observability/__init__.py`](#observability__init__py---package-marker-for-the-observability-layer) | 3 | package marker for the observability layer |
| [`observability/attestation.py`](#observabilityattestationpy---run-heads-signed-by-the-recorder-so-no-key-on-the-host-is-trusted) | 244 | run heads signed by the recorder, so no key on the host is trusted |
| [`observability/audit_log.py`](#observabilityaudit_logpy---append-only-hash-chained-per-run-jsonl-audit-transcript) | 576 | append-only, hash-chained, per-run JSONL audit transcript |
| [`observability/background_appender.py`](#observabilitybackground_appenderpy---write-telemetry-events-on-a-thread-of-their-own-many-to-a-commit) | 179 | write telemetry events on a thread of their own, many to a commit |
| [`observability/clock_check.py`](#observabilityclock_checkpy---detecting-a-ledger-whose-recorded-times-run-backwards) | 69 | detecting a ledger whose recorded times run backwards |
| [`observability/keyring.py`](#observabilitykeyringpy---public-verification-keys-with-validity-windows-rotation-and-revocation) | 216 | public verification keys with validity windows, rotation and revocation |
| [`observability/ledger_scan.py`](#observabilityledger_scanpy---one-verified-pass-over-a-runs-two-ledgers-read-by-every-check) | 223 | one verified pass over a run's two ledgers, read by every check |
| [`observability/ledger_state.py`](#observabilityledger_statepy---what-a-runs-two-ledgers-hold-now) | 68 | what a run's two ledgers hold now |
| [`observability/metric_definitions.py`](#observabilitymetric_definitionspy---the-sdks-standard-metric-catalogue) | 450 | the SDK's standard metric catalogue |
| [`observability/metrics.py`](#observabilitymetricspy---record-metric-values-against-the-standard-catalogue) | 131 | record metric values against the standard catalogue |
| [`observability/model_gateway/__init__.py`](#observabilitymodel_gateway__init__py---package-entry-for-the-model-gateway-re-exports-its-public-names) | 19 | package entry for the model gateway: re-exports its public names |
| [`observability/model_gateway/__main__.py`](#observabilitymodel_gateway__main__py---entry-point-for-python--m-nailong_agent_sdkobservabilitymodel_gateway) | 10 | entry point for `python -m nailong_agent_sdk.observability.model_gateway` |
| [`observability/model_gateway/cli.py`](#observabilitymodel_gatewayclipy---the-gateways-command-line) | 110 | the gateway's command line |
| [`observability/model_gateway/client.py`](#observabilitymodel_gatewayclientpy---the-verifiers-read-only-handle-on-a-gateway) | 108 | the verifier's read-only handle on a gateway |
| [`observability/model_gateway/ledger.py`](#observabilitymodel_gatewayledgerpy---the-gateways-signed-chained-record-of-model-calls) | 252 | the gateway's signed, chained record of model calls |
| [`observability/model_gateway/protocol.py`](#observabilitymodel_gatewayprotocolpy---labels-paths-limits-and-errors-the-gateway-and-its-clients-share) | 52 | labels, paths, limits and errors the gateway and its clients share |
| [`observability/model_gateway/server.py`](#observabilitymodel_gatewayserverpy---the-gateways-network-face) | 337 | the gateway's network face |
| [`observability/otlp.py`](#observabilityotlppy---otlphttp-json-export-of-recorded-runs-spans-log-records-and-metric-points) | 1000 | OTLP/HTTP JSON export of recorded runs: spans, log records and metric points |
| [`observability/payload_bounds.py`](#observabilitypayload_boundspy---size-bounds-on-one-ledger-record-that-keep-the-fields-saying-who-and-what) | 45 | size bounds on one ledger record that keep the fields saying who and what |
| [`observability/profiler.py`](#observabilityprofilerpy---privacy-conscious-timing-profile-for-one-agent-run) | 330 | privacy-conscious timing profile for one agent run |
| [`observability/recorder/__init__.py`](#observabilityrecorder__init__py---package-entry-for-the-recorder-re-exports-its-public-names) | 139 | package entry for the recorder: re-exports its public names |
| [`observability/recorder/__main__.py`](#observabilityrecorder__main__py---entry-point-for-python--m-nailong_agent_sdkobservabilityrecorder) | 10 | entry point for `python -m nailong_agent_sdk.observability.recorder` |
| [`observability/recorder/cli.py`](#observabilityrecorderclipy---the-recorders-command-line) | 109 | the recorder's command line |
| [`observability/recorder/client.py`](#observabilityrecorderclientpy---the-agent-side-handle-on-a-recorder-connection-pool-and-calls) | 301 | the agent-side handle on a recorder: connection pool and calls |
| [`observability/recorder/compare.py`](#observabilityrecordercomparepy---comparing-a-runs-local-ledgers-with-the-recorders-copy) | 105 | comparing a run's local ledgers with the recorder's copy |
| [`observability/recorder/core.py`](#observabilityrecordercorepy---the-recorders-storage-rules-sequencing-chain-record-checks-attestation) | 541 | the recorder's storage rules: sequencing, chain, record checks, attestation |
| [`observability/recorder/mirror.py`](#observabilityrecordermirrorpy---feeding-each-persisted-record-to-a-recorder-and-what-happens-when-it-cannot) | 342 | feeding each persisted record to a recorder, and what happens when it cannot |
| [`observability/recorder/models.py`](#observabilityrecordermodelspy---what-the-recorder-holds-and-what-a-comparison-with-it-concludes) | 65 | what the recorder holds and what a comparison with it concludes |
| [`observability/recorder/process.py`](#observabilityrecorderprocesspy---starting-a-recorder-as-a-separate-process) | 116 | starting a recorder as a separate process |
| [`observability/recorder/protocol.py`](#observabilityrecorderprotocolpy---the-recorders-wire-protocol-version-limits-and-shared-names) | 43 | the recorder's wire protocol: version, limits and shared names |
| [`observability/recorder/server.py`](#observabilityrecorderserverpy---the-recorders-network-face-connections-tokens-operations) | 190 | the recorder's network face: connections, tokens, operations |
| [`observability/recorder/tls.py`](#observabilityrecordertlspy---tls-contexts-for-the-recorders-server-and-its-clients) | 36 | TLS contexts for the recorder's server and its clients |
| [`observability/run_checkpoints.py`](#observabilityrun_checkpointspy---signed-checkpoints-of-a-runs-chain-heads-kept-outside-the-run-root) | 697 | signed checkpoints of a run's chain heads, kept outside the run root |
| [`observability/signed_records.py`](#observabilitysigned_recordspy---the-one-check-every-signed-record-goes-through) | 106 | the one check every signed record goes through |
| [`observability/signers.py`](#observabilitysignerspy---what-signs-and-verifies-a-record-and-the-shared-secret-signer) | 53 | what signs and verifies a record, and the shared-secret signer |
| [`observability/sinks.py`](#observabilitysinkspy---where-signed-records-are-kept-outside-the-run-root) | 117 | where signed records are kept outside the run root |
| [`observability/telemetry_helpers.py`](#observabilitytelemetry_helperspy---tiny-constructors-for-timestamps-and-metric-observations-and-the-shared-hash-chain-checker) | 99 | tiny constructors for timestamps and metric observations, and the shared hash-chain checker |
| [`observability/telemetry_models.py`](#observabilitytelemetry_modelspy---telemetry-event-context-actor-and-metric-contracts) | 275 | telemetry event, context, actor and metric contracts |
| [`observability/telemetry_store.py`](#observabilitytelemetry_storepy---durable-telemetry-ledger-sqlite-events-with-a-per-run-hash-chain-plus-metrics) | 1253 | durable telemetry ledger: SQLite events with a per-run hash chain, plus metrics |
| [`observability/terminal_link.py`](#observabilityterminal_linkpy---the-cross-link-between-a-runs-last-telemetry-event-and-last-audit-entry) | 124 | the cross-link between a run's last telemetry event and last audit entry |
| [`observability/timestamp.py`](#observabilitytimestamppy---rfc-3161-trusted-timestamps-for-checkpoints-and-tree-heads) | 629 | RFC 3161 trusted timestamps for checkpoints and tree heads |
| [`observability/trace_context.py`](#observabilitytrace_contextpy---w3c-trace-context-ids-the-traceparent-header-and-the-process-resource) | 181 | W3C Trace Context ids, the traceparent header and the process resource |
| [`observability/item_status.py`](#observabilityitem_statuspy---the-status-of-a-result-read-back-from-the-signed-record) | 197 | the status of a result, read back from the signed record |

---

### `observability/item_status.py` - the status of a result, read back from the signed record

*197 lines · depends on: `foundations/contracts.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py` · used by: `starter/status_record.py`, `starter/team_ledger.py`, `starter/agent.py`, `agent/evidence_profile/checks_continuity.py` · not re-exported at the package root*

**Role in the workflow.** `StatusRecord` writes these entries and `StatusBoard` answers from them. A result is accepted, unknown or withdrawn; what rests on a withdrawn one is unknown until it is checked again.

**Contents**

- **class `ItemState`** *(bases: StrEnum)* - `accepted`, `unknown` or `withdrawn`.
- **class `StatusAction`** *(bases: StrEnum)* - What happened: `checked`, `unchecked`, `failed`, `conflict`, `released`, `carried`, `rejected`, `withdrawn` or `reached`.
- **class `StatusEntry`** *(bases: StrictModel)* - One decision about one result: who made it, why, the runs whose results it was given (`rests_on`) and the digests of what the decider was shown (`seen`).
  - fields: `item`, `run_id`, `state`, `action`, `reason`, `decided_by`, `rests_on`, `seen`, `checks`
- **class `ItemStatus`** *(bases: StrictModel)* - The newest entry about one run and the event that holds it.
  - fields: `entry`, `event_id`, `recorded_in`, `sequence`, `at`
  - `ItemStatus.tainted(self) -> bool` *(property)* - Whether the run was withdrawn or rejected, or rests on something that was and has not been checked again since.
  - `ItemStatus.label(self) -> str` *(property)* - `withdrawn` or `unverified` for a tainted run, otherwise its state.
- `status_entry(event: TelemetryEvent) -> StatusEntry` - Reads the entry out of a `status.recorded` event.
- **class `StatusBoard`** - The current status of any run, read from every status record in one telemetry store. It reads only what is new since the last question.
  - `StatusBoard.__init__(self, telemetry: TelemetryStore) -> None` - Keeps the store to read.
  - `StatusBoard.of_run(self, run_id: str) -> ItemStatus | None` - The newest status of a run, or None when no record mentions it.
  - `StatusBoard.tainted(self, record: str) -> dict[str, ItemStatus]` - The runs one status record left withdrawn or unverified.
  - `StatusBoard.withdrawn(self, run_id: str) -> str | None` - Why what a run produced must not be used now, or None when nothing says so.
  - `StatusBoard._refresh(self) -> None` - Reads the entries added since the last call.
  - `StatusBoard._keep(self, record: str, event: TelemetryEvent) -> None` - Makes an entry the newest one about its run.
- `status_problems(events: list[TelemetryEvent]) -> list[str]` - What does not fit in one status record: an unreadable entry, a release of something that was not undecided, or a count or final state that differs from what the closing entry says.

---

### `observability/__init__.py` - package marker for the observability layer

*3 lines · depends on: nothing in the package · used by: no other module (entry point or re-exported only) · not re-exported at the package root*

**Role in the workflow.** Docstring only; callers import the deep modules.

---

### `observability/append_listeners.py` - callbacks a ledger runs after it persists a record

*46 lines · depends on: `foundations/logging.py` · used by: `observability/audit_log.py`, `observability/telemetry_store.py` · not re-exported at the package root*

**Role in the workflow.** The seam that lets something outside a ledger see each record the moment it is stored. `observability/recorder/mirror.py` uses it to copy records to another process; nothing else in the SDK registers a listener.

**Contents**

- **class `AppendListeners`** *(class)* - The callbacks one ledger runs after it has persisted a record, in the order they were added. A listener sees the persisted record (a `TelemetryEvent` or an `AuditLogEntry`).
  - `AppendListeners.__init__(self, store: str) -> None` - Names the ledger (`telemetry` or `audit`) for log messages.
  - `AppendListeners.add(self, listener: AppendListener, *, required: bool=False) -> None` - Registers a listener. A `required` one that raises propagates to the caller of the append, after the record is already stored; any other is logged and contained.
  - `AppendListeners.remove(self, listener: AppendListener) -> None` - Unregisters a listener by identity.
  - `AppendListeners.notify(self, record: Any) -> None` - Calls each listener with the record; a non-required failure is logged with the ledger name and exception, a required one is raised.

**Algorithms & invariants.** A listener runs after the record is committed and fsynced and inside the ledger's lock, so listeners see records in the order the ledger holds them. A required listener that fails raises into the caller after the record is stored; it cannot undo it.

---

### `observability/attestation.py` - run heads signed by the recorder, so no key on the host is trusted

*244 lines · depends on: `foundations/jcs.py`, `observability/run_checkpoints.py`, `observability/telemetry_store.py` · used by: `observability/recorder/client.py`, `observability/recorder/core.py`, `agent/evidence_profile/checks.py` · not re-exported at the package root*

**Role in the workflow.** A run-head checkpoint is signed by a key on the host that ran the agent, so a host that is compromised can sign whatever it likes. The recorder holds its own copy of both ledgers and signs what it holds with a key that never leaves it. A `RunAttestation` is that signature; checking a run against the recorder's attestations needs only the recorder's public key. `final` marks the host's closing seal.

**Contents**

- `attestation_name(run_id: str) -> str` - `<run_id>.attestation`, the name extra sinks store attestations under. · *Called by:* `observability/recorder/core.py::RecorderCore.attest`
- **class `RunAttestation`** *(pydantic model; bases: StrictModel)* - The run id, the telemetry and audit sequence and head the recorder holds, the time it attested, whether the host sealed the run as final, the signer id and the signature.
  - `RunAttestation.signed_message(self) -> bytes` - The RFC 8785 bytes of the record without its signature.
- `sign_attestation(run_id, telemetry, audit, signer, *, final, now=None) -> RunAttestation` - Builds and signs one from the (sequence, head) of each ledger. · *Called by:* `observability/recorder/core.py::RecorderCore.attest`
- **class `AttestationVerdict`** *(enum; bases: StrEnum)* - `matches`, `advanced` (the ledgers hold more than was attested), `truncated`, `diverged`, `chain-broken`, `signature-invalid`, `not-final` (a closing seal was required and never arrived), `no-attestation` and `unreadable`.
- **class `AttestationVerification`** *(pydantic model; bases: StrictModel)* - The verdict, the count of attestations, whether the newest is final, the attested and current sequences of each ledger and a sentence.
  - `AttestationVerification.ok(self) -> bool` *(property)* - True for `matches` and `advanced`.
- `parse_attestations(lines: Sequence[str], run_id: str) -> list[RunAttestation]` - Reads the records; a record that does not parse, has an unknown schema or belongs to another run raises `ValueError` naming its number. · *Called by:* `observability/attestation.py::verify_attestations`
- `verify_attestations(telemetry, audit, run_id, lines, verifier, *, require_final=False) -> AttestationVerification` - Checks each signature (a key ring resolves the key the record names, at the time it claims), that the recorder's sequences never went backwards, and the newest against the local ledgers: fewer records is `truncated`, a different record at the attested sequence is `diverged`. With `require_final` a run the recorder never saw closed is `not-final`. · *Called by:* `agent/evidence_profile/checks.py::check_recorder`

**Algorithms & invariants.** An attestation covers the prefix the recorder received, so it is evidence about what the host sent, not about what the host did afterwards. Records the host wrote after sending its final seal are `advanced`.

- `_why(item: RunAttestation, check: SignatureCheck) -> str` - The reason an attestation is refused, for the sentence `verify_attestations` returns. · *Called by:* `observability/attestation.py::verify_attestations`
---

### `observability/audit_log.py` - append-only, hash-chained, per-run JSONL audit transcript

*685 lines · depends on: `foundations/atomic_io.py`, `foundations/contracts.py`, `foundations/errors.py`, `foundations/hashing.py`, `foundations/identifiers.py`, `foundations/logging.py`, `foundations/run_fence.py`, `foundations/text.py`, `observability/telemetry_helpers.py`, `observability/telemetry_models.py` · used by: `agent/base_agent/agent.py`, `agent/retention.py`, `agent/retention_inventory.py`, `agent/run_checkpointer.py`, `agent/runtime.py`, `developer_tools/attribute_failure.py`, `developer_tools/cli.py`, `developer_tools/decision_links.py` (+5 more) · re-exported at the package root: 2 name(s)*

**Role in the workflow.** `BaseAgent` appends an entry for every lifecycle event, the received task, each model turn, each tool result and the final profile. Reviewers read it through the MCP `get_audit_log` / `render_audit_transcript` tools or `developer_tools/inspect.py`, which also verify the chain. It never feeds back into the model's context.

**Contents**

- **class `AuditLogEntry`** *(pydantic model; bases: StrictModel)* - One transcript line: schema version, 1-based sequence, event type, UTC time, run/task ids, iteration, bounded payload, previous hash and its own integrity hash. `schema_version` is `agent-audit-log-v2` for new entries (hash over RFC 8785 JCS bytes); v1 entries still verify, and an unknown version is refused by name. · *Instantiated by:* `observability/audit_log.py::AuditTranscriptStore.append`
  - `AuditLogEntry.schema_is_known(cls, value: str) -> str` - Refuses a `schema_version` that is not `agent-audit-log-v1` or `-v2`, because its hash could not be recomputed.
  - fields: `schema_version`, `sequence`, `event_type`, `occurred_at_utc`, `run_id`, `task_id`, `iteration`, `payload`, `previous_hash`, `integrity_hash`
  - `AuditLogEntry.identifiers_are_well_formed(value: str | None, info: ValidationInfo) -> str | None` *(validator, classmethod)* - Validator: `event_type`, `run_id` and `task_id` contain no unpaired surrogate (which UTF-8 cannot encode), naming the field and code point.
  - `AuditLogEntry.safe_payload(payload: dict[str, Any]) -> dict[str, Any]` *(validator, classmethod)* - Validator: refuses a payload containing a hidden-reasoning key.
- **class `AuditFootprint`** *(pydantic model; bases: StrictModel)* - What a run holds in the audit store: entry count (the tail's sequence), bytes of the transcript and its rendered Markdown, the chain's head hash and the time of the last entry. · *Instantiated by:* `observability/audit_log.py::AuditTranscriptStore.footprint`
  - fields: `run_id`, `entries`, `bytes`, `head_hash`, `last_at_utc`
- **class `AuditTranscriptStore`** *(class)* - Owns `<root>/.agent-audit-logs/<run>.jsonl` files: bounded redacted appends, paging, boundary snapshots, chain verification and markdown rendering. · *Instantiated by:* `agent/retention.py::prune_run_root`, `agent/retention_inventory.py::_telemetry_items`, `agent/runtime.py::AgentRuntimeServices.open`, `developer_tools/cli.py::_checkpoint_run` (+4 more)
  - fields: `_append_locks`, `_append_locks_guard`
  - `AuditTranscriptStore.__init__(root: Path, *, max_payload_chars: int=8192, max_open_handles: int=32, read_only: bool=False) -> None` - Creates the log directory (not when `read_only`, which creates nothing and makes `append` and `render_markdown` raise); validates `max_payload_chars` (>= 256) and `max_open_handles` (>= 1, default 32); sets up the store lock and the LRU of open file handles.
  - `AuditTranscriptStore.handle_evictions() -> int` *(property)* - Property: how many cached append handles were closed to make room. When the count first reaches `max_open_handles`, one warning on the `nailong_agent_sdk.audit` logger names the count, the budget and `AGENT_RUNTIME_AUDIT_MAX_OPEN_HANDLES`; it is not repeated. · *No in-package callers (public API, entry point, or protocol hook).*
  - `AuditTranscriptStore.fence() -> RunFence` *(property)* - Property: the `RunFence` of the store's root; retention raises it before it deletes a run, and an append for a fenced run is refused.
  - `AuditTranscriptStore._require_writable(operation: str) -> None` - Raises `RuntimeError` naming the store root and the operation when the store was opened `read_only`. · *Called within this file by:* `observability/audit_log.py::AuditTranscriptStore.append`, `observability/audit_log.py::AuditTranscriptStore.prune_run`, `observability/audit_log.py::AuditTranscriptStore.quiesce`, `observability/audit_log.py::AuditTranscriptStore.render_markdown`
  - `AuditTranscriptStore._handle_for(run_id: str) -> IO[bytes]` - Returns a cached append handle for a run, evicting and closing the least recently used one when the cache is full (so more than 32 concurrently active runs reopen files on every append); each eviction is counted. · *Called by:* `observability/audit_log.py::AuditTranscriptStore.append`
  - `AuditTranscriptStore._count_eviction() -> None` - Counts an eviction and, the first time the count reaches the budget, logs the warning. · *Called by:* `observability/audit_log.py::AuditTranscriptStore._handle_for`
  - `AuditTranscriptStore.append(run_id: str, event_type: str, payload: dict[str, Any], *, task_id: str | None=None, iteration: int | None=None) -> AuditLogEntry` - One atomic transaction under a thread lock plus a cross-process `exclusive_file_lock` (`AUDIT_LOCK_TIMEOUT`): read the last entry from the end of the file, require that it belongs to the same run, redact and size-bound the payload, compute the entry hash, write the JSON line, flush and `fsync`. It first waits (up to the fence's wait) for the run's retention fence to lift and checks it again inside the transaction, so an entry is accepted wholly before a prune's fence or refused with `RUN_PRUNING`. Lock order: the run's append transaction, then the handle-cache lock; listeners run inside the transaction and outside the cache lock, so a slow listener delays only that run.
  - `AuditTranscriptStore._write_locked(self, run_id, event_type, payload, task_id, iteration) -> list[AuditLogEntry]` - The write itself, under the handle-cache lock: repairs a torn tail (writing the `audit.tail-repaired` entry first) and appends the entry. Returns what it wrote so `append` can notify listeners after releasing that lock.
  - `AuditTranscriptStore._write_entry(handle: IO[bytes], run_id: str, tail: AuditLogEntry | None, event_type: str, payload: dict[str, Any], task_id: str | None, iteration: int | None) -> AuditLogEntry` - Chains one entry to the tail, writes it with its newline and syncs it; `append` calls it once, or twice when it first has to record a repair.
  - `AuditTranscriptStore.list_entries(run_id: str, *, limit: int=1000, through_sequence: int | None=None) -> list[AuditLogEntry]` - Streams entries through `iter_entries` and stops as soon as `limit` (1 to 10,000) are collected or `through_sequence` is passed, so it never reads past what it returns. · *Called by:* `developer_tools/inspect.py::inspect_run`, `mcp/telemetry_tools.py::register_telemetry_tools.get_audit_log`, `observability/audit_log.py::AuditTranscriptStore.render_markdown`
  - `AuditTranscriptStore.quiesce(run_id: str) -> None` - Enters the run's append transaction once and leaves, so an append that was already inside it has written its entry before retention reads the footprint; raises `RuntimeError` on a read-only store.
  - `AuditTranscriptStore.footprint(run_id: str) -> AuditFootprint` - An `AuditFootprint` of a run, read from the transcript's tail without parsing the file (the sizes of the JSONL and rendered Markdown files); a run with no transcript has zero entries and no head hash. · *Called within this file by:* `observability/audit_log.py::AuditTranscriptStore.prune_run`
  - `AuditTranscriptStore.prune_run(run_id: str, *, dry_run: bool=False) -> AuditFootprint` - Returns the run's footprint; unless `dry_run` it closes the cached handle and deletes the transcript, its rendered Markdown and its lock file inside the run's append transaction, so no append interleaves. A later append starts a new chain at sequence 1. An applied prune on a read-only store raises `RuntimeError` naming the operation.
  - `AuditTranscriptStore.snapshot_sequence(run_id: str) -> int` - Highest persisted sequence for a run (read from the tail); the fixed boundary used for verification and rendering. · *Called by:* `observability/audit_log.py::AuditTranscriptStore.chain_break`, `observability/audit_log.py::AuditTranscriptStore.iter_entries`, `observability/audit_log.py::AuditTranscriptStore.render_markdown`
  - `AuditTranscriptStore.iter_entries(run_id: str, *, through_sequence: int | None=None) -> Iterator[AuditLogEntry]` - Streams entries in order up to a boundary without loading the file at once, checking that each belongs to the requested run; a missing file yields nothing. · *Called by:* `developer_tools/decision_links.py::_model_turns`, `observability/audit_log.py::AuditTranscriptStore.chain_break`, `observability/audit_log.py::AuditTranscriptStore.entry_count`, `observability/audit_log.py::AuditTranscriptStore.list_entries` (+4 more)
  - `AuditTranscriptStore.entry_count(run_id: str, *, through_sequence: int | None=None) -> int` - Counts entries through a boundary. · *Called by:* `developer_tools/diagnose.py::_integrity`, `developer_tools/inspect.py::inspect_run`, `state/run_state_store.py::RunStateStore._counts_for`, `state/run_state_store.py::RunStateStore._save_locked` (+2 more)
  - `AuditTranscriptStore.verify(run_id: str) -> bool` - True if `chain_break` finds nothing from entry 1 to the current boundary.
  - `AuditTranscriptStore.chain_break(run_id: str) -> ChainBreak | None` - Checks the chain from entry 1 to the current boundary and returns a `ChainBreak` naming the first bad sequence and why (content altered, predecessor missing or reordered, or an unreadable line), or None. · *Called within this file by:* `observability/audit_log.py::AuditTranscriptStore.verify`
  - `AuditTranscriptStore.verified_prefix(self, run_id: str) -> tuple[int, str] | None` - The sequence and hash this process last verified for a run, or None.
  - `AuditTranscriptStore.verified_offset(run_id: str) -> tuple[int, str, int] | None` - The sequence, hash and end offset of the longest prefix verified in this process.
  - `AuditTranscriptStore.read_prefix(run_id: str, offset: int, *, keep_marks: bool=False, keep_types: frozenset[str]=frozenset()) -> tuple[str, list[tuple[int, str, str]], list[str], bool]` - The digest of the first `offset` bytes of a transcript read without parsing entries, each entry's sequence, hash and time as its line states them, the lines of the kept event types, and whether the file held that many bytes ending on a line.
  - `AuditTranscriptStore.chain_break_from(run_id: str, authenticated: tuple[int, str, int], observe: Callable[[AuditLogEntry], None] | None=None) -> ChainBreak | None` - Checks the chain after a prefix the caller has already authenticated (sequence, hash and end offset); only later entries are read.
  - `AuditTranscriptStore.hash_at(self, run_id: str, sequence: int) -> str | None` - The stored integrity hash of one entry, found by reading each line's sequence and not validating the entry.
  - `AuditTranscriptStore._walk(self, run_id: str, boundary: int, offset: int, resume: tuple[int, str] | None) -> tuple[ChainBreak | None, tuple[int, str, int] | None]` - Checks the chain from a byte offset and a known predecessor and returns the break and the new verified mark. · *Called by:* `observability/audit_log.py::AuditTranscriptStore.chain_break`
  - `AuditTranscriptStore._entries_from(self, run_id: str, boundary: int, offset: int) -> Iterator[tuple[AuditLogEntry, int]]` - Streams entries from a byte offset through a boundary with the byte position after each. · *Called by:* `observability/audit_log.py::AuditTranscriptStore._walk`
  - `AuditTranscriptStore._prefix_problem(self, run_id: str, resume: tuple[int, str, int], boundary: int) -> ChainBreak | None` - A break when the file is shorter than the verified offset or the verified entry was replaced. · *Called by:* `observability/audit_log.py::AuditTranscriptStore.chain_break`
  - `AuditTranscriptStore._verify_entries(entries: Iterator[AuditLogEntry]) -> bool` *(staticmethod)* - True if `_entries_chain_break` finds no break in a stream of entries. · *No in-package callers (public API, entry point, or protocol hook).*
  - `AuditTranscriptStore.render_markdown(run_id: str) -> Path` - Writes `<run>.transcript.md`: integrity status (with the first integrity failure when there is one), the number of entries verified (those before the first break) and the number rendered, then one section per entry with a pretty-printed payload; the file is replaced atomically through a unique temporary file. Raises on a read-only store. · *Called by:* `mcp/telemetry_tools.py::register_telemetry_tools.render_audit_transcript`
  - `AuditTranscriptStore._tail(path: Path) -> tuple[str | None, int]` - Reads the last entry (`_read_tail_entry`) and returns (last hash, last sequence), or (None, 0) for a missing or empty file. · *Called by:* `observability/audit_log.py::AuditTranscriptStore.snapshot_sequence`
  - `AuditTranscriptStore._jsonl_path(run_id: str) -> Path` - Maps a run id to `<file_safe_name(run_id)>.jsonl`; the mapping is injective, so two run ids never share a transcript. · *Called by:* `observability/audit_log.py::AuditTranscriptStore._append_transaction`, `observability/audit_log.py::AuditTranscriptStore._handle_for`, `observability/audit_log.py::AuditTranscriptStore.append`, `observability/audit_log.py::AuditTranscriptStore.footprint` (+3 more)
  - `AuditTranscriptStore.run_ids(self) -> list[str]` - The runs that have a transcript here, named by the first entry, or by the file when that entry cannot be read.
  - `AuditTranscriptStore.close() -> None` - Closes all cached append handles (needed before deleting the root on Windows). · *Called within this file by:* `observability/audit_log.py::AuditTranscriptStore._handle_for`, `observability/audit_log.py::AuditTranscriptStore.prune_run`
  - `AuditTranscriptStore._append_transaction(run_id: str) -> Iterator[None]` *(contextmanager)* - Context manager that holds the in-process lock and an `exclusive_file_lock` on `<run>.lock` (timeout code `AUDIT_LOCK_TIMEOUT`) around one append. · *Called by:* `observability/audit_log.py::AuditTranscriptStore.append`, `observability/audit_log.py::AuditTranscriptStore.prune_run`, `observability/audit_log.py::AuditTranscriptStore.quiesce`
  - `AuditTranscriptStore._local_append_lock(path: Path) -> Iterator[None]` *(classmethod, contextmanager)* - Class-level registry of one `RLock` per log path so separate store instances in one process serialize on the same file. · *Called by:* `observability/audit_log.py::AuditTranscriptStore._append_transaction`
- `_bound_and_redact(value: Any, max_chars: int) -> dict[str, Any]` - Redacts secrets, then keeps the payload if its JSON fits `max_chars`; otherwise replaces it with a truncation record (hash, original size, preview). · *Called by:* `observability/audit_log.py::AuditTranscriptStore.append` The bounding itself is `bound_payload`.
- `audit_entry_hash(entry: AuditLogEntry) -> str` - The hash an entry's `schema_version` calls for over its content with the hash blanked: `-v2` is the SHA-256 of RFC 8785 bytes, `-v1` the legacy form. · *Called by:* `observability/audit_log.py::AuditTranscriptStore._write_entry`, `observability/audit_log.py::_entries_chain_break`
- `_last_line(handle: IO[bytes], end: int) -> bytes` - Reads backwards from `end` in 64 KiB chunks and returns the last non-blank line of the file, however long it is.
- `_is_torn(line: bytes) -> bool` - True when a line is not a valid audit entry. A final line with no newline that is torn is the half of a write a crash cut off.
- `_complete_end(handle: IO[bytes], end: int) -> tuple[int, int]` - Where the last complete line ends and how many bytes of an interrupted write follow it. Readers ignore those bytes, so a crashed transcript verifies up to its last whole entry instead of failing.
- `_discard_torn_tail(handle: IO[bytes], keep: int) -> bytes` - Truncates the transcript to `keep` bytes, syncs it and returns what was dropped; the next `append` writes an `audit.tail-repaired` entry holding the number of bytes and their SHA-256 before the entry it was asked for.
- `_read_tail_entry(handle: IO[bytes], end: int, label: str) -> AuditLogEntry | None` - Parses the last line as an `AuditLogEntry`, or returns None for an empty file; an invalid last line raises `AUDIT_TRANSCRIPT_CORRUPT` naming the transcript and the validation error, so nothing is appended after damage. · *Called by:* `observability/audit_log.py::AuditTranscriptStore._tail`, `observability/audit_log.py::AuditTranscriptStore.append`, `observability/audit_log.py::AuditTranscriptStore.footprint`
- `_require_transcript_owner(entry: AuditLogEntry | None, run_id: str, label: str) -> None` - Raises `AUDIT_TRANSCRIPT_RUN_MISMATCH` naming both run ids when an entry's run id differs from the requested one. · *Called by:* `observability/audit_log.py::AuditTranscriptStore.append`, `observability/audit_log.py::AuditTranscriptStore.footprint`, `observability/audit_log.py::AuditTranscriptStore.iter_entries`
- `_verified_entry_count(entries: Iterator[AuditLogEntry], failure: ChainBreak | None) -> int` - Number of entries that precede the first integrity failure (all of them when the chain is intact); counting stops at an unreadable line. · *Called by:* `observability/audit_log.py::AuditTranscriptStore.render_markdown`
- `_marking(mark: list[tuple[int, str, int]], stream: Iterator[tuple[AuditLogEntry, int]]) -> Iterator[AuditLogEntry]` - Passes entries through and keeps the last one's sequence, hash and end position. · *Called by:* `observability/audit_log.py::AuditTranscriptStore._walk`
- `_entries_chain_break(entries: Iterator[AuditLogEntry]) -> ChainBreak | None` - Runs the shared chain checker over audit entries (previous-hash field `previous_hash`, hash recomputed with `integrity_hash` blanked). · *Called by:* `observability/audit_log.py::AuditTranscriptStore._verify_entries`, `observability/audit_log.py::AuditTranscriptStore.chain_break`, `observability/audit_log.py::AuditTranscriptStore.render_markdown`
- `_atomic_write(path: Path, content: str) -> None` - Writes text to a unique temporary file, then `replace_atomic`s it into place. · *Called within this file by:* `observability/audit_log.py::AuditTranscriptStore.render_markdown`

**Algorithms & invariants.** Each entry hashes its own canonical JSON with `integrity_hash` blank and stores the previous entry's hash, so editing, deleting or reordering any entry breaks verification of everything after it. Per-entry `fsync` makes entries durable but is synchronous work done on whichever thread calls `append`. A transcript file belongs to exactly one run id (`file_safe_name` is injective); an entry of another run raises `AUDIT_TRANSCRIPT_RUN_MISMATCH`, and an unreadable last line raises `AUDIT_TRANSCRIPT_CORRUPT` instead of being skipped. Reads are streamed and stop at the requested boundary or limit. A run that retention is pruning is fenced: `append` waits for the fence to lift and re-checks it inside its transaction, and `quiesce` lets retention drain an append that was already in flight, so the footprint it records is the last one.

*Module-level names:* `_LOCK_TIMEOUT_SECONDS`, `_LOCK_POLL_SECONDS`
  - `AuditTranscriptStore.add_append_listener(self, listener: AppendListener, *, required: bool=False) -> None` - Registers a callback run, inside the append lock, after each entry is written and fsynced; see `AppendListeners`.
  - `AuditTranscriptStore.remove_append_listener(self, listener: AppendListener) -> None` - Unregisters a callback.

---

### `observability/background_appender.py` - write telemetry events on a thread of their own, many to a commit

*179 lines · depends on: `observability/telemetry_models.py` · used by: `integrations/observer.py` · not re-exported*

**Role in the workflow.** Appending one event is a database transaction made durable on disk, about three milliseconds each. A program that records every model call and tool call, and that runs on an event loop, stalls the loop for that long twice a call. `BackgroundAppender` hands each event to a queue and returns; one writer thread takes what has accumulated and stores it with `TelemetryStore.append_many`, one commit for the batch. `FrameworkObserver(background=True)` uses it.

**Algorithms & invariants.** Events reach the ledger in the order they were handed over, because there is one writer. A batch the store refuses is retried one event at a time, so one bad event (a fenced run, say) costs only itself, and each failure is kept in `failures` and passed to `on_failure`. `flush` waits for everything handed over before it, `close` flushes and stops the thread, and one is registered to run when the interpreter exits normally. The cost is a window: an event handed over and not yet stored is lost if the process dies in it, so a run that needs each event on disk before the next step should not use it. A full queue blocks `submit`, which is the back-pressure. A run held by a retention fence blocks the writer until the fence lifts or its wait runs out, which delays other runs' events behind it.

**Contents**

- `DEFAULT_QUEUE_SIZE` is `10000`, `DEFAULT_BATCH` is `200` and `DEFAULT_LINGER_SECONDS` is `0.02`.
- **class `EventStore`** *(Protocol; bases: Protocol)* - What the appender needs of a store: `append` and `append_many`.
  - `EventStore.append(self, event: TelemetryEvent) -> TelemetryEvent` - Stores one event.
  - `EventStore.append_many(self, events: Sequence[TelemetryEvent]) -> list[TelemetryEvent]` - Stores events in one transaction.
- **class `_Marker`** *(class)* - A flush request in the queue: set once everything before it is stored. · *Instantiated by:* `observability/background_appender.py::BackgroundAppender.flush`
  - `_Marker.__init__(self) -> None` - Starts unset.
- **class `BackgroundAppender`** *(class)* - A queue and a writer thread in front of a telemetry store. · *Instantiated by:* `integrations/observer.py::FrameworkObserver.__init__`
  - `BackgroundAppender.__init__(self, store: EventStore, *, queue_size: int=DEFAULT_QUEUE_SIZE, max_batch: int=DEFAULT_BATCH, linger_seconds: float=DEFAULT_LINGER_SECONDS, on_failure: Callable[[str], None] | None=None) -> None` - Starts the writer; a limit below 1 raises `ValueError`.
  - `BackgroundAppender.submit(self, event: TelemetryEvent) -> None` - Hands an event over; raises `RuntimeError` once closed.
  - `BackgroundAppender.flush(self, timeout: float | None=None) -> bool` - Waits until every event handed over before the call is stored; False on timeout.
  - `BackgroundAppender.close(self, timeout: float | None=None) -> None` - Stores what is queued and stops the thread; repeated calls are safe.
  - `BackgroundAppender.__enter__(self) -> BackgroundAppender` - Returns itself.
  - `BackgroundAppender.__exit__(self, *details: object) -> None` - Closes it.
  - `BackgroundAppender._run(self) -> None` - The writer loop: gathers up to a batch (waiting a short while for more), stores it and releases any flush waiting behind it.
  - `BackgroundAppender._take(item: TelemetryEvent | _Marker | None, batch: list[TelemetryEvent], markers: list[_Marker]) -> bool` *(staticmethod)* - Sorts one queue item into the batch or the markers and says whether it was the stop signal.
  - `BackgroundAppender._store_batch(self, batch: list[TelemetryEvent]) -> None` - Stores a batch in one commit, or one event at a time if the store refuses the batch.
  - `BackgroundAppender._fail(self, message: str) -> None` - Keeps a failure and passes it to the callback.
  - `BackgroundAppender._release_waiters(self) -> None` - Sets every flush marker still in the queue when the writer stops.
- `_close_if_alive(reference: weakref.ReferenceType[BackgroundAppender]) -> None` - Closes an appender at interpreter exit if it still exists. · *Called by:* `observability/background_appender.py::BackgroundAppender.__init__`

### `observability/clock_check.py` - detecting a ledger whose recorded times run backwards

*69 lines · depends on: `foundations/contracts.py` · used by: `agent/evidence_profile/checks.py` · not re-exported at the package root*

**Role in the workflow.** A ledger's times are whatever the writer put there, so a backdated event verifies. This reports where the times run backwards so a reader can decide whether it is a clock step or a forgery. The recorder's own receipt times are checked with it as well, since that clock is not the host's.

**Contents**

- **class `TimeRegression`** *(pydantic model; bases: StrictModel)* - One step back: its sequence, the time before it, its time and how many seconds back it went.
- **class `TimeOrderReport`** *(pydantic model; bases: StrictModel)* - How many records were checked, how many times did not parse, the first few regressions and the total.
  - `TimeOrderReport.ordered(self) -> bool` *(property)* - True when nothing ran backwards and every time parsed.
- `parse_utc(text: str) -> datetime | None` - An ISO 8601 time as UTC (a time with no offset is taken as UTC), or None. · *Called by:* `observability/clock_check.py::find_time_regressions`, `agent/evidence_profile/checks.py::_receipt_finding`
- `find_time_regressions(times: Iterable[tuple[int, str]], *, tolerance_seconds: float=0.0, keep: int=5) -> TimeOrderReport` - Walks (sequence, time) pairs in order; a time earlier than the previous one by more than the tolerance is a regression. A time that does not parse is counted and skipped. · *Called by:* `agent/evidence_profile/checks.py::check_time_order`, `agent/evidence_profile/checks.py::_receipt_finding`

---

### `observability/cosigning.py` - independent witnesses that cosign a tree head only if it extends the last they saw

*451 lines · depends on: `foundations/atomic_io.py`, `foundations/contracts.py`, `foundations/errors.py`, `foundations/identifiers.py`, `foundations/jcs.py`, `observability/audit_log.py`, `observability/keyring.py`, `observability/merkle.py`, `observability/signed_records.py`, `observability/signers.py`, `observability/sinks.py`, `observability/telemetry_store.py`, `observability/transparency.py` · used by: `agent/evidence_profile/checks_continuity.py`, `developer_tools/cli.py` · not re-exported*

**Role in the workflow.** A signed tree head says what the log's operator claims. An operator who holds the key can show one head to one reader and another to a second, or roll the log back, and each head still verifies. A witness keeps the last head it cosigned for each ledger and cosigns a new one only if it is the same head, or a larger one that a consistency proof shows extends it. A reader who requires `k` witnesses knows that `k` parties who share no key saw one history. `cosign_run` signs the current heads of a run's ledgers and asks each witness; `verify_cosignatures` and the `witness-cosignatures-*` evidence checks read the result; the commands are `cosign-run` and `verify-cosignatures`.

**Algorithms & invariants.** The first head a witness sees for a name is accepted on trust. After that: a smaller size is a rollback, the same size with another root is an equivocation, and a larger size needs a consistency proof from the remembered size and root, each refused and recorded in the witness's `refusals.jsonl`. A witness whose state file cannot be read refuses everything, since a witness with no memory would accept a rollback. A head is cosigned only if it verifies under the log's key. Verification counts distinct witnesses whose cosignature verifies under the witness ring and is for the name asked; two valid cosignatures of one size with different roots are an equivocation whatever the count; the largest size with enough witnesses is taken, and the root over the first that many records of the ledger as it is now must equal the cosigned root, so a ledger that was shortened or rewritten after is a mismatch and one that has only grown is not. A witness here is a local object with its own key and state directory: its independence is what the operator makes of it by running it in another account or on another host. There is no network protocol in this module, and a witness that is compromised along with the log signs what it is told.

**Contents**

- `COSIGNATURE_SCHEMA` is `agent-sdk-tree-head-cosignature-v1` and `WITNESS_STATE_SCHEMA` is `agent-sdk-witness-state-v1`.
- **class `Cosignature`** *(pydantic model; bases: StrictModel)* - One witness's signature over the name, size and root of a tree head it accepted. · *Instantiated by:* `observability/cosigning.py::CosigningWitness.cosign`
  - fields: `schema_version`, `name`, `size`, `root`, `cosigned_at_utc`, `signer_id`, `signature`
  - `Cosignature.signed_message(self) -> bytes` - The canonical bytes the witness signs.
- **class `CosigningWitness`** *(class)* - A witness: its signing key, the log's key and where it remembers heads. · *Instantiated by:* `developer_tools/cli.py::_cosign_run`
  - `CosigningWitness.__init__(self, signer: CheckpointSigner, log_verifier: CheckpointSigner, state_directory: Path) -> None` - Binds the keys and the state directory.
  - `CosigningWitness.witness_id(self) -> str` *(property)* - The witness's signer id.
  - `CosigningWitness.last_seen(self, name: str) -> tuple[int, str] | None` - The size and root of the last head cosigned for a name; an unreadable state raises `COSIGN_STATE_UNREADABLE`.
  - `CosigningWitness.cosign(self, head: MerkleTreeHead, proof: ConsistencyProof | None=None, *, now: datetime | None=None) -> Cosignature` - Cosigns a head the log's key signed that follows what was last seen, or raises `COSIGN_UNTRUSTED_HEAD`, `COSIGN_ROLLBACK`, `COSIGN_EQUIVOCATION`, `COSIGN_NO_PROOF` or `COSIGN_INCONSISTENT`.
  - `CosigningWitness._require_extension(self, head: MerkleTreeHead, proof: ConsistencyProof | None) -> None` - Raises unless the head is the same as, or extends with a proof, the last seen.
  - `CosigningWitness._remember(self, head: MerkleTreeHead) -> None` - Writes the head's size and root atomically as the new last seen.
  - `CosigningWitness._record_refusal(self, head: MerkleTreeHead, size: int, root: str, kind: str) -> None` - Appends what was seen and what was shown to the refusals file.
  - `CosigningWitness._state_path(self, name: str) -> Path` - The file holding the last seen head of a name.
- `_proof_problem(size: int, root: str, head: MerkleTreeHead, proof: ConsistencyProof) -> str | None` - Why a proof does not show the head extends what was seen, or None when it does. · *Called by:* `observability/cosigning.py::CosigningWitness._require_extension`
- **class `CosignOutcome`** *(pydantic model; bases: StrictModel)* - What one witness did with one head: its cosignature, or the code and message of its refusal. · *Instantiated by:* `observability/cosigning.py::request_cosignatures`
  - fields: `witness_id`, `name`, `cosignature`, `refusal_code`, `refusal`
- `request_cosignatures(head: MerkleTreeHead, hashes: Sequence[str], witnesses: Sequence[CosigningWitness], store: CheckpointSink | Path, *, now: datetime | None=None) -> list[CosignOutcome]` - Asks each witness to cosign a head, giving each the proof from what it last saw; keeps each cosignature in the store and returns a refusal instead of raising. · *Called by:* `observability/cosigning.py::cosign_run`
- `cosign_run(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, log_signer: CheckpointSigner, witnesses: Sequence[CosigningWitness], store: CheckpointSink | Path, *, now: datetime | None=None) -> dict[str, list[CosignOutcome]]` - Signs the current head of each of a run's ledgers and has every witness cosign it. · *Called by:* `developer_tools/cli.py::_cosign_run`
- **class `_MemorySink`** *(class)* - A sink that keeps records in memory, for heads signed only to be cosigned. · *Instantiated by:* `observability/cosigning.py::cosign_run`
  - `_MemorySink.__init__(self) -> None` - Starts empty.
  - `_MemorySink.location(self, run_id: str) -> str` - A label for messages.
  - `_MemorySink.read_all(self, run_id: str) -> list[str]` - The records kept under a name.
  - `_MemorySink.append(self, run_id: str, record: str) -> None` - Keeps a record.
  - `_MemorySink.is_inside(self, root: Path) -> bool` - Always False; nothing is on disk.
- **class `CosignatureVerdict`** *(enum; bases: StrEnum)* - cosigned, under-cosigned, equivocation, mismatch or none.
  - members: `COSIGNED`, `UNDER_COSIGNED`, `EQUIVOCATION`, `MISMATCH`, `NONE`
- **class `CosignatureCheck`** *(pydantic model; bases: StrictModel)* - Whether enough independent witnesses cosigned a prefix of the ledger as it is now, with the size, the witnesses, how many cosignatures were invalid and a sentence. · *Instantiated by:* `observability/cosigning.py::verify_cosignatures`
  - fields: `verdict`, `required`, `cosigned_size`, `witnesses`, `invalid`, `detail`
  - `CosignatureCheck.ok(self) -> bool` *(property)* - True only for `cosigned`.
- `verify_cosignatures(name: str, cosignatures: Sequence[str | Cosignature], ring: KeyRing, hashes: Sequence[str], required: int) -> CosignatureCheck` - Checks that `required` distinct witnesses cosigned one root over a prefix of the ledger's hashes and that the prefix is still the ledger's; a count below 1 raises `ValueError`. · *Called by:* `agent/evidence_profile/checks_continuity.py::check_cosignatures`, `developer_tools/cli.py::_verify_cosignatures`

### `observability/ed25519.py` - an Ed25519 checkpoint signer with a verify-only form

*162 lines · depends on: `foundations/errors.py` · used by: `observability/witness.py`, tests · not re-exported at the package root*

**Role in the workflow.** An asymmetric signer for checkpoints. The HMAC signer shares one secret between the process that signs and the one that verifies, so whoever can verify can forge. An Ed25519 verifier holds only the public key, which makes it possible to hand verification (or a remote witness) no secret at all. It needs the optional `cryptography` package (`pip install 'nailong-agent-sdk[signatures]'`).

**Contents**

- `_primitives() -> Any` - Imports the `cryptography` pieces on first use; their absence raises `ED25519_UNAVAILABLE` naming the package to install.
- `_key_bytes(value: bytes | str, label: str) -> bytes` - A key as 32 bytes from bytes or hex; any other length raises `ED25519_KEY_INVALID` with the length.
- **class `Ed25519Signer`** *(class)* - A `CheckpointSigner` backed by Ed25519. With a private key it signs and verifies; `verifier()` returns a copy that holds only the public key and can verify but never sign, so a verifier or a remote witness need hold no secret.
  - `Ed25519Signer.__init__(self, private_key: bytes | str | None=None, *, public_key: bytes | str | None=None, signer_id: str | None=None) -> None` - Takes a 32-byte private key, a 32-byte public key (bytes or hex) or both; neither raises `ED25519_KEY_MISSING`, a wrong length `ED25519_KEY_INVALID`, a public key that does not belong to the private key `ED25519_KEY_MISMATCH` and a blank or overlong `signer_id` `ED25519_SIGNER_ID_INVALID`. The default id is `ed25519:` and the first 16 hex characters of the public key's SHA-256.
  - `Ed25519Signer.generate(cls, signer_id: str | None=None) -> Ed25519Signer` - A new random key pair.
  - `Ed25519Signer.signer_id(self) -> str` - The id written into every record this signer signs.
  - `Ed25519Signer.public_key_hex(self) -> str` - The public key in hex, what a verifier is given.
  - `Ed25519Signer.can_sign(self) -> bool` - True when a private key is held.
  - `Ed25519Signer.verifier(self) -> Ed25519Signer` - A verify-only signer with the same id and public key.
  - `Ed25519Signer.sign(self, message: bytes) -> str` - The hex Ed25519 signature of a message. A verify-only signer raises `ED25519_SIGNING_KEY_MISSING` naming its id.
  - `Ed25519Signer.verify(self, message: bytes, signature: str) -> bool` - True only for a well-formed 64-byte signature that this public key made over exactly this message.

**Algorithms & invariants.** The signature is deterministic and covers the canonical JSON of the record with an empty signature field. The verifier never needs the private key; `Ed25519Signer.verifier()` drops it.
  - `Ed25519Signer.private_key_hex(self) -> str` - The private key in hex, for a process that stores its own key; a verify-only signer raises `ED25519_SIGNING_KEY_MISSING`.

---
### `observability/keyring.py` - public verification keys with validity windows, rotation and revocation

*216 lines · depends on: `foundations/contracts.py`, `foundations/errors.py`, `observability/ed25519.py`, `observability/run_checkpoints.py` · used by: `agent/evidence_profile/build.py`, `developer_tools/cli.py`, tests · not re-exported at the package root*

**Role in the workflow.** A verifier that holds only public keys, and can say which key a record named was valid at the time the record claims. It is what makes rotation and revocation possible: the signer id in a checkpoint, tree head or tombstone selects a key, and the key's window decides whether the record is accepted. Pass `KeyRing.verifier()` anywhere a verifier is taken.

**Contents**

- `parse_instant(text: str, label: str) -> datetime` - An ISO 8601 time, taken as UTC when it has no offset; a bad one raises `ValueError` naming the field.
- **class `VerificationKey`** *(pydantic model; bases: StrictModel)* - One public key: `key_id`, the 32-byte `public_key` as hex, and optional `not_before_utc`, `not_after_utc` and `revoked_at_utc`.
  - `VerificationKey.public_key_is_hex(cls, value: str) -> str` - Refuses a key that is not 64 hexadecimal characters, naming the field.
  - `VerificationKey.instants_parse(cls, value: str | None, info: Any) -> str | None` - Refuses a window time that does not parse, naming the field.
- **class `KeyRing`** *(class)* - The keys by id. A repeated id raises `ValueError`.
  - `KeyRing.__init__(self, keys: Sequence[VerificationKey]) -> None` - Indexes the keys.
  - `KeyRing.keys(self) -> list[VerificationKey]` *(property)* - The keys held.
  - `KeyRing.of(cls, *signers: CheckpointSigner | Ed25519Signer) -> KeyRing` - A ring of the public halves of Ed25519 signers; any other signer type raises `TypeError` naming it.
  - `KeyRing.from_file(cls, path: Path) -> KeyRing` - Reads a ring file; any failure is `KEYRING_UNREADABLE` naming the path and cause.
  - `KeyRing.from_json(cls, text: str) -> KeyRing` - Parses the `agent-sdk-keyring-v1` document.
  - `KeyRing.to_json(self) -> str` - The document; it holds public keys only.
  - `KeyRing.write(self, path: Path) -> None` - Writes it to a file.
  - `KeyRing.revoked(self, key_id: str, at_utc: str) -> KeyRing` - A copy in which the key is revoked from that time; records claiming that time or later are refused.
  - `KeyRing.rotated(self, old_key_id: str, new_key: VerificationKey, at_utc: str) -> KeyRing` - A copy in which the old key expires and the new one starts at that time.
  - `KeyRing.verifier(self) -> KeyRingVerifier` - The verifier form.
  - `KeyRing.resolve(self, key_id: str, at_utc: str | None) -> tuple[CheckpointSigner | None, str | None]` - A verify-only Ed25519 signer for the key, or None with a sentence: the ring holds no such key (listing the known ids), the key was not yet valid, had expired, or was revoked at the claimed time.
  - `KeyRing._known(self, key_id: str) -> VerificationKey` - The key, or `ValueError` listing the known ids.
  - `KeyRing._replaced(self, key: VerificationKey) -> KeyRing` - A copy with one key swapped.
  - `KeyRing._window_problem(key: VerificationKey, at_utc: str | None) -> str | None` *(static)* - Why the key cannot be trusted at that time, or None.
- **class `KeyRingVerifier`** *(class)* - A `CheckpointSigner`-shaped verifier over a ring.
  - `KeyRingVerifier.__init__(self, ring: KeyRing) -> None` - Holds the ring.
  - `KeyRingVerifier.signer_id(self) -> str` *(property)* - The constant `keyring`; the id a record names is resolved through `resolve`, not compared with this.
  - `KeyRingVerifier.ring(self) -> KeyRing` *(property)* - The ring.
  - `KeyRingVerifier.sign(self, message: bytes) -> str` - Always raises `KEYRING_CANNOT_SIGN`.
  - `KeyRingVerifier.verify(self, message: bytes, signature: str) -> bool` - Always raises `KEYRING_NEEDS_SIGNER_ID`: trying every key would ignore windows and revocation, so a caller must call `resolve` first.
  - `KeyRingVerifier.resolve(self, signer_id: str, at_utc: str | None) -> tuple[CheckpointSigner | None, str | None]` - `KeyRing.resolve`.

**Algorithms & invariants.** The time a window is checked against is the one the record claims, or, when the record carries a verified RFC 3161 timestamp, the time the authority attested. Without a trusted timestamp, revocation cannot stop a thief who backdates a record, so a deployment that revokes keys should also require timestamps.

---

### `observability/ledger_scan.py` - one verified pass over a run's two ledgers, read by every check

*223 lines · depends on: `observability/audit_log.py`, `observability/ledger_state.py`, `observability/run_checkpoints.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `observability/terminal_link.py` · used by: `agent/evidence_profile/checks.py`, `observability/run_checkpoints.py`, `observability/terminal_link.py`, `observability/transparency.py` · not re-exported*

**Role in the workflow.** Verifying a run asks many questions of the same two ledgers: whether each chain holds, what each head is, what hash sits at the sequence a checkpoint names, every record hash (for a Merkle tree), whether recorded times run backwards, and where the terminal and tool-result audit entries are. Each used to walk the ledgers on its own, so one verification read every record about nine times. The walk that checks a chain already holds every record, so `scan_ledgers` has it note what the other questions need, and `EvidenceContext.scan` gives that to every check. A scan is a snapshot, built fresh for each verification.

**Algorithms & invariants.** A signed checkpoint taken after a *full* verification also carries digests of the stored text it verified (`telemetry_rows_sha256`, `audit_prefix_sha256` and the audit byte offset). Given such a checkpoint, `scan_ledgers` recomputes the digests from the stored text, which needs no parsing and no canonicalisation. If they match and the heads at the checkpoint's sequences are the checkpoint's, the prefix's hashes and times are read off the text and only the records after it are verified, linking to the checkpoint's head. If any byte of the prefix differs, if the ledger is shorter than the checkpoint or if the heads do not fit, the scan verifies everything as if there were no checkpoint, so tampering is found by the same walk as before. The checkpoint must have been verified by the caller (`trusted_prefix_checkpoint` does that for every checkpoint of the run, not only the newest). The saving is the parse-and-hash cost of the prefix; reading the text, building the Merkle tree and the time check are still linear in the ledger. With a broken chain the hashes are a prefix of the ledger and `intact` is False, and the callers that need every hash read the ledger themselves.

**Contents**

- `TOOL_RESULT_AUDIT_EVENT` is `tool-result`.
- **class `LedgerSide`** *(dataclass)* - What one pass over one ledger saw: the chain verdict and, per record, its sequence, hash and time. · *Instantiated by:* `observability/ledger_scan.py::_Collector.__init__`
  - `LedgerSide.sequence(self) -> int` *(property)* - The sequence of the last record seen, 0 if none.
  - `LedgerSide.head(self) -> str | None` *(property)* - The hash of the last record seen.
  - `LedgerSide.state(self, wanted: tuple[int, ...] | list[int]) -> ChainState` - The chain state as `inspect_run` reports it: the hashes at the wanted sequences, or only the failure when the chain broke.
- **class `LedgerScan`** *(dataclass)* - The two ledgers of one run, read once, with the terminal and tool-result audit entries and whether the scan resumed from a checkpoint. · *Instantiated by:* `observability/ledger_scan.py::_Collector.scan`
  - `LedgerScan.intact(self) -> bool` *(property)* - Whether both chains held.
  - `LedgerScan.run_state(self, telemetry_sequences: tuple[int, ...] | list[int], audit_sequences: tuple[int, ...] | list[int]) -> RunState` - The state `inspect_run` would give, from the pass already made. · *Called by:* `observability/run_checkpoints.py::_inspect_for`
  - `LedgerScan.hashes(self) -> dict[str, list[str]]` - Every record hash of each ledger, in order. · *Called by:* `observability/transparency.py::verify_run_tree_heads`
- **class `_Collector`** *(class)* - Gathers what a pass sees into a scan. · *Instantiated by:* `observability/ledger_scan.py::scan_ledgers`
  - `_Collector.__init__(self) -> None` - Starts empty.
  - `_Collector.see_event(self, event: TelemetryEvent) -> None` - Notes a telemetry event's sequence, hash and time.
  - `_Collector.see_entry(self, entry: AuditLogEntry) -> None` - Notes an audit entry's sequence, hash and time and keeps it if it is a kind a check reads.
  - `_Collector.keep(self, entry: AuditLogEntry) -> None` - Keeps a terminal, legacy terminal or tool-result entry.
  - `_Collector.scan(self, run_id: str) -> LedgerScan` - The scan so far.
  - `_Collector.load_prefix(self, telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, checkpoint: RunHeadCheckpoint) -> bool` - Takes the checkpointed prefix off the stored text if its digests and heads match, else returns False having kept nothing.
- `scan_ledgers(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, resume: RunHeadCheckpoint | None=None) -> LedgerScan` - Verifies both chains in one pass over each, or only the records after a checkpointed prefix whose stored text is unchanged. · *Called by:* `agent/evidence_profile/checks.py::EvidenceContext.scan`

### `observability/ledger_state.py` - what a run's two ledgers hold now

*91 lines · depends on: `observability/audit_log.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py` · used by: `observability/attestation.py`, `observability/run_checkpoints.py`, `observability/terminal_link.py` · not re-exported at the package root*

*Used by `observability/run_checkpoints.py` and `observability/attestation.py`.*

**Role in the workflow.** Checkpoints and attestations both ask the same question of the ledgers: how long are they, what is the head hash, and what is the hash at the sequence a record names. This is the one place that answers it, after checking each chain. If a checkpoint or attestation compares the wrong lengths or hashes, start here.

**Contents**

- **class `ChainState`** *(dataclass)* - One ledger: the chain break found (or None), its length, its head hash and the hash at each requested sequence.
- **class `RunState`** *(dataclass)* - The telemetry and audit `ChainState` of a run.
- `inspect_run(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, *, telemetry_sequences: Collection[int]=(), audit_sequences: Collection[int]=()) -> RunState` - Both ledgers, keeping the hash at the requested sequences. · *Called by:* `observability/attestation.py::verify_attestations`, `observability/run_checkpoints.py::_inspect_for`, `observability/run_checkpoints.py::build_run_head_checkpoint`
- `telemetry_state(telemetry: TelemetryStore, run_id: str, wanted: Collection[int]) -> ChainState` - Verifies the telemetry chain; a broken chain returns its break and no lengths, otherwise one pass collects the length, head and wanted hashes. · *Called by:* `observability/ledger_state.py::inspect_run`
- `audit_state(audit: AuditTranscriptStore, run_id: str, wanted: Collection[int]) -> ChainState` - The same for the audit ledger. · *Called by:* `observability/ledger_state.py::inspect_run`
- `short_digest(digest: object) -> str` - The first 12 characters of a digest, or `no entries` when there is none. · *Called by:* `observability/run_checkpoints.py::_verdict`, `observability/run_checkpoints.py::_tombstone_verdict`, `observability/terminal_link.py::verify_terminal_link`
---

### `observability/metric_definitions.py` - the SDK's standard metric catalogue

*450 lines · depends on: `observability/telemetry_models.py` · used by: `observability/metrics.py` · re-exported at the package root: 1 name(s)*

**Role in the workflow.** `register_standard_metric_definitions` loads this table into the telemetry store at the start of every run so each recorded observation has a formula, unit, aggregation rule and missing-data rule that `create_run_report` can apply.

**Contents**

- `_instrument_for(unit: str, aggregation: str) -> str` - The instrument kind a definition implies: a unit of milliseconds is a `histogram`, otherwise a `sum` aggregation is a `counter` and any other aggregation a `gauge`. `_definition` applies it unless the caller passes `instrument` explicitly. · *Called by:* `observability/metric_definitions.py::_definition`
- `_definition(metric_id: str, name: str, unit: str, direction: str, formula: str, **kwargs: Any) -> MetricDefinition` - Small factory that builds a `MetricDefinition` from positional id/name/unit/direction/formula plus keyword fields, and fills `instrument` from `_instrument_for` unless one is given. · *Called by:* `observability/metric_definitions.py::<module>`

**Algorithms & invariants.** `STANDARD_METRIC_DEFINITIONS` is a tuple of definitions grouped by prefix: `agent.*` (model-turn, rejection, tool, verification and escalation counts, wall/CPU duration), `context.*` (estimated input tokens, working budget, deadlocks, PASK and exact-PCKP compaction counts and certificates), `controller.*` (repair attempts, escalations), `model.*` (provider-reported token usage; explicitly unavailable until an adapter reports it, never estimated), `retrieval.*` and `tool.*`. No domain-specific metric is built in: a host registers its own definitions with `register_metric_definition` and records observations against them. Each definition also declares an `instrument` kind derived from its unit and aggregation: 22 counters, 10 gauges and 3 histograms. No standard metric uses `up_down_counter`; the kind is available to a host's own definitions.

*Module-level names:* `STANDARD_METRIC_DEFINITIONS`

---

### `observability/merkle.py` - Merkle tree hashing with inclusion and consistency proofs

*225 lines · depends on: none · used by: `observability/transparency.py` · not re-exported at the package root*

**Role in the workflow.** The hash tree under the signed heads: RFC 6962 and RFC 9162 Merkle hashing with domain-separated leaves and nodes, an append-only accumulator that keeps the root in O(log n) space, and the inclusion and consistency proofs and their verifiers. It knows nothing about ledgers; it hashes bytes. The roots for 1 to 8 leaves match the published Certificate Transparency test vectors.

**Contents**

- `hash_leaf(data: bytes) -> bytes` - `SHA-256(0x00 || data)`: the prefix keeps a leaf from being read as an inner node.
- `hash_children(left: bytes, right: bytes) -> bytes` - `SHA-256(0x01 || left || right)`.
- `empty_root() -> bytes` - The root of a tree with no leaves, `SHA-256('')`.
- `split_point(size: int) -> int` - The largest power of two strictly below `size`, the left subtree's width in RFC 9162. A size below 2 raises.
- **class `MerkleTree`** *(class)* - A tree over a fixed list of leaves that answers its root, an inclusion proof and a consistency proof for any prefix size. Intermediate subtree roots are memoised, so repeated proofs over one log cost O(n) once.
  - `MerkleTree.__init__(self, leaves: Sequence[bytes]) -> None` - Hashes every leaf with the leaf prefix `0x00`.
  - `MerkleTree.from_leaf_hashes(cls, leaf_hashes: Sequence[bytes]) -> MerkleTree` - Builds a tree from leaf hashes that were already computed with `hash_leaf`.
  - `MerkleTree.size(self) -> int` - The number of leaves held.
  - `MerkleTree.root(self, size: int | None=None) -> bytes` - The root of the first `size` leaves (all by default); the SHA-256 of the empty string for none. A size beyond the leaves held raises `Tree size N is outside the M leaves held.`
  - `MerkleTree.inclusion_proof(self, index: int, size: int | None=None) -> list[bytes]` - The audit path of RFC 9162 section 2.1.3 for one leaf: the sibling hashes from the leaf level up. An index outside the tree raises naming the valid range.
  - `MerkleTree.consistency_proof(self, first: int, second: int | None=None) -> list[bytes]` - The consistency proof of RFC 9162 section 2.1.4 between the first `first` leaves and the first `second`: empty when the sizes are equal, otherwise the node hashes that let a holder of both roots check that the older tree is a prefix of the newer. `first` below 1 or above `second` raises naming both.
  - `MerkleTree._require_size(self, count: int) -> None` - Raises when a requested tree size is outside the leaves held.
  - `MerkleTree._range_root(self, low: int, high: int) -> bytes` - The root of leaves `[low, high)` split at the largest power of two below the width, memoised.
  - `MerkleTree._path(self, index: int, low: int, high: int) -> list[bytes]` - The sibling hashes for one leaf, collected from the top of the tree down and returned leaf-first.
  - `MerkleTree._subproof(self, first: int, low: int, high: int, complete: bool) -> list[bytes]` - The recursive `SUBPROOF` of RFC 9162 as a loop: it descends, adds the sibling at each split and, once the older tree is a complete subtree, adds its root unless the proof starts at a complete subtree.
- **class `MerkleAccumulator`** *(class)* - Keeps only the roots of the complete subtrees of an append-only log (at most log2 n of them), so an append is amortised constant and the root is O(log n) whatever the log's length.
  - `MerkleAccumulator.__init__(self) -> None` - Starts empty.
  - `MerkleAccumulator.size(self) -> int` - The number of leaves appended.
  - `MerkleAccumulator.append(self, data: bytes) -> None` - Adds one leaf and merges equal-width subtrees on the right edge.
  - `MerkleAccumulator.root(self) -> bytes` - Folds the stored subtrees from the right into the root; the empty-string hash for no leaves.
- `merkle_root(leaves: Sequence[bytes]) -> bytes` - The root of a sequence of leaves, computed with the accumulator.
- `verify_inclusion(leaf_data: bytes, index: int, size: int, proof: Sequence[bytes], root: bytes) -> bool` - RFC 9162 section 2.1.3.2: recomputes the root from a leaf, its index, the tree size and the audit path and compares it with the root. An index outside the tree, a path that is too long or too short, or a wrong leaf returns False. The size fixes only the tree's shape, so binding a proof to a size is the signed head's job.
- `verify_consistency(first: int, second: int, first_root: bytes, second_root: bytes, proof: Sequence[bytes]) -> bool` - RFC 9162 section 2.1.4.2: from the two roots and sizes and a proof, recomputes both and accepts only if the older tree is a prefix of the newer. Equal sizes need equal roots and no proof; a first size of 0 needs no proof; a first size that is a power of two uses its own root as the first proof element.

**Algorithms & invariants.** The tree of n leaves splits at the largest power of two below n, so the shape is fixed by n alone and an appended leaf never changes the root of an earlier prefix. The root of the first m leaves is therefore a function of those m records, which is what lets a size-m head be checked against a longer log. An inclusion proof has about log2 n hashes and a consistency proof at most 2 log2 n.

---
### `observability/metrics.py` - record metric values against the standard catalogue

*131 lines · depends on: `observability/metric_definitions.py`, `observability/telemetry_helpers.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py` · used by: `agent/base_agent/agent.py`, `mcp/server.py`, `specifications/retrieval.py`, `state/controller_runtime.py` · re-exported at the package root: 3 name(s)*

**Role in the workflow.** Thin recording layer used by `BaseAgent` (per-turn context metrics, provider usage, tool durations, end-of-run counters) and by integrations that want to publish their own values.

**Contents**

- `register_standard_metric_definitions(store: TelemetryStore) -> None` - Upserts every definition from `STANDARD_METRIC_DEFINITIONS` into the telemetry store. · *Called by:* `base_agent/agent.py::BaseAgent.run`, `mcp/server.py::create_mcp_server`, `state/controller_runtime.py::ControllerRuntime.__init__`
- `record_metric_value(store: TelemetryStore, context: TelemetryContext, metric_id: str, value: float, unit: str, *, source_event_id: str | None=None, details: dict[str,...` - Records an available numeric observation for the run in `context`, optionally linked to a source event and annotated with details. · *Called by:* `base_agent/agent.py::BaseAgent._record_provider_usage`, `base_agent/agent.py::BaseAgent._terminate`, `base_agent/agent.py::BaseAgent.run`, `observability/metrics.py::record_terminal_agent_metrics` (+2 more)
- `record_metric_unavailable(store: TelemetryStore, context: TelemetryContext, metric_id: str, unit: str, reason: str, *, source_event_id: str | None=None, details: dict[str, ...` - Records an explicit *unavailable* observation with the reason, so a missing measurement is never silently read as zero. · *Called by:* `base_agent/agent.py::BaseAgent._record_provider_usage`, `base_agent/agent.py::BaseAgent._terminate`, `base_agent/agent.py::BaseAgent.run`, `observability/metrics.py::record_terminal_agent_metrics`
- `record_terminal_agent_metrics(store: TelemetryStore, context: TelemetryContext, events: Iterable[TelemetryEvent], profile: dict[str, Any], *, completed: bool, terminal_reason: ...` - At run end, reduces the run's telemetry events into stable counters (turn attempts, recovery iterations, output rejections, tool attempts/failures/blocks, verification failures, escalations, deadlocks) and records wall and CPU duration from the profile, or an unavailable observation if the profiler did not finish. · *Called by:* `base_agent/agent.py::BaseAgent._terminate`

---

### `observability/model_gateway/__init__.py` - package entry for the model gateway: re-exports its public names

*19 lines · depends on: `observability/model_gateway/client.py`, `observability/model_gateway/ledger.py`, `observability/model_gateway/protocol.py`, `observability/model_gateway/server.py` · used by: `agent/evidence_profile/build.py`, `agent/evidence_profile/checks_outside.py`, `agent/evidence_profile/profile.py`, `agent/model_call_comparison.py` · not re-exported at the package root*

**Role in the workflow.** A second writer for model calls. It holds the provider key and keeps its own signed ledger, so a run's record can be compared with it.

**Contents**


---

### `observability/model_gateway/__main__.py` - entry point for `python -m nailong_agent_sdk.observability.model_gateway`

*10 lines · depends on: `observability/model_gateway/cli.py` · used by: no other module (entry point) · not re-exported at the package root*

**Role in the workflow.** Runs `cli.main`.

**Contents**


---

### `observability/model_gateway/cli.py` - the gateway's command line

*110 lines · depends on: `observability/ed25519.py`, `observability/model_gateway/ledger.py`, `observability/model_gateway/protocol.py`, `observability/model_gateway/server.py`, `observability/recorder/tls.py` · used by: `observability/model_gateway/__main__.py` · not re-exported at the package root*

**Role in the workflow.** Reads the tokens and the provider key from files or variables, starts the server and prints one JSON line with the port and the public key.

**Contents**

- `_load_signer(directory: Path) -> Ed25519Signer` - The gateway's Ed25519 key, made on the first start.
- `_secret(path: Path | None, variable: str) -> str` - A secret from its file, or from the variable when no file is named.
- `_parser() -> argparse.ArgumentParser` - The command-line options.
- `main(argv: Sequence[str] | None=None) -> int` - Starts the gateway; missing tokens or half a TLS pair exit with 2.

---

### `observability/model_gateway/client.py` - the verifier's read-only handle on a gateway

*108 lines · depends on: `foundations/hashing.py`, `observability/model_gateway/ledger.py`, `observability/model_gateway/protocol.py` · used by: `observability/model_gateway/__init__.py` · not re-exported at the package root*

**Role in the workflow.** Lists runs and reads entries and bodies with the read token. It checks that a body hashes to its name.

**Contents**

- **class `ModelGatewayReader`** *(class)* - Reads one gateway's ledger over HTTP.
  - `ModelGatewayReader.__init__(self, url: str, *, read_token: str, tls: ssl.SSLContext | None=None, timeout_seconds: float=10.0) -> None` - Checks the URL and the token; certificates are verified for https.
  - `ModelGatewayReader.runs(self, origin: str | None=None) -> list[GatewayRun]` - The runs with their call counts, of one origin or of all.
  - `ModelGatewayReader.entries(self, origin: str | None, run_id: str | None) -> list[GatewayEntry]` - All entries of one run, page by page.
  - `ModelGatewayReader.body(self, digest: str) -> Any | None` - A kept body, or None; a body that does not hash to its name is `MODEL_GATEWAY_BODY_ALTERED`.
  - `ModelGatewayReader._json(self, what: str, **query: str | None) -> dict[str, Any]` - One JSON answer.
  - `ModelGatewayReader._get(self, what: str, **query: str | None) -> httpx.Response` - One request; a failure is `MODEL_GATEWAY_UNREACHABLE` with the cause.
  - `ModelGatewayReader._require_ok(self, answer: httpx.Response) -> None` - Raises `MODEL_GATEWAY_READ_REFUSED` with the status for anything but 200.

---

### `observability/model_gateway/ledger.py` - the gateway's signed, chained record of model calls

*252 lines · depends on: `foundations/atomic_io.py`, `foundations/contracts.py`, `foundations/errors.py`, `foundations/hashing.py`, `observability/ed25519.py`, `observability/model_gateway/protocol.py`, `observability/signers.py` · used by: `observability/model_gateway/__init__.py`, `observability/model_gateway/cli.py`, `observability/model_gateway/client.py`, `observability/model_gateway/server.py` · not re-exported at the package root*

**Role in the workflow.** One JSON-lines file per run. A request entry is flushed to disk before the request is sent on; each entry names the hash of the one before and is signed. Bodies are kept once, by digest.

**Contents**

- **class `GatewayEntry`** *(pydantic model; bases: StrictModel)* - A request received, or how it ended (answered, refused, unreachable, timed out, cut off, client left).
  - `GatewayEntry.recomputed_hash(self) -> str` - The hash of the entry without its hash and signature.
- **class `GatewayRun`** *(pydantic model; bases: StrictModel)* - A run and its number of calls.
- **class `_Chain`** *(class)* - The entries of one run and their file.
  - `_Chain.__init__(self, path: Path) -> None` - An empty chain for a file.
- `entries_problem(entries: Sequence[GatewayEntry], verifier: CheckpointSigner, origin: str | None, run_id: str | None) -> str | None` - The first broken label, sequence, link, hash or signature, or None.
- **class `GatewayLedger`** *(class)* - The store; one lock orders the writes.
  - `GatewayLedger.__init__(self, directory: Path, signer: Ed25519Signer, *, keep_bodies: bool=True, now: Callable[[], datetime]=lambda: datetime.now(UTC)) -> None` - Loads and verifies every file; one that does not verify stops the start.
  - `GatewayLedger.received(self, origin: str | None, run_id: str | None, path: str, body: Any) -> int` - Writes a request entry and returns its call number.
  - `GatewayLedger.ended(self, origin: str | None, run_id: str | None, call: int, path: str, outcome: Outcome, *, status: int | None=None, body: Any=None) -> None` - Writes how a call ended.
  - `GatewayLedger.runs(self, origin: str | None=None) -> list[GatewayRun]` - The runs held.
  - `GatewayLedger.entries(self, origin: str | None, run_id: str | None, after: int=0, limit: int=MAX_PAGE_ENTRIES) -> list[GatewayEntry]` - One page of a run's entries.
  - `GatewayLedger.body(self, digest: str) -> str | None` - A kept body's text, or None.
  - `GatewayLedger._store(self, body: Any) -> str` - Keeps a body under its digest, unless bodies are off.
  - `GatewayLedger._chain(self, origin: str | None, run_id: str | None) -> _Chain` - The chain of one run, made on first use.
  - `GatewayLedger._append(self, chain: _Chain, origin: str | None, run_id: str | None, kind: Literal['request', 'reply'], call: int, path: str, digest: str | None, status: int | None=None, outcome: Outcome | None=None) -> None` - Signs an entry and flushes it to disk.
  - `GatewayLedger._load(self, path: Path) -> None` - Reads one file, drops a half-written last line and verifies the rest.
- `_storage_error(path: Path, error: OSError) -> AgentSdkError` - `MODEL_GATEWAY_STORAGE_FAILED` with the path and cause.

---

### `observability/model_gateway/protocol.py` - labels, paths, limits and errors the gateway and its clients share

*52 lines · depends on: `foundations/errors.py` · used by: `agent/wire_log.py`, `observability/model_gateway/__init__.py`, `observability/model_gateway/cli.py`, `observability/model_gateway/client.py`, `observability/model_gateway/ledger.py`, `observability/model_gateway/server.py` · not re-exported at the package root*

**Role in the workflow.** Header names, token variables and the paths that are not generation calls.

**Contents**

- `gateway_error(code: str, message: str, **details: Any) -> AgentSdkError` - An `AgentSdkError` with a gateway code.
- `is_generation(path: str) -> bool` - Whether a path asks for a model turn; an unknown path counts as one.
- `stream_events(text: str) -> list[dict[str, Any]]` - The JSON objects of an event stream, read as the SDK's transport reads them.

---

### `observability/model_gateway/server.py` - the gateway's network face

*327 lines · depends on: `foundations/errors.py`, `foundations/logging.py`, `observability/model_gateway/ledger.py`, `observability/model_gateway/protocol.py` · used by: `observability/model_gateway/__init__.py`, `observability/model_gateway/cli.py` · not re-exported at the package root*

**Role in the workflow.** Checks the client token, records the request, sends it on with the real provider key and records the end. A call that cannot be recorded is not sent; a reply that cannot be recorded is withheld, or its stream left unfinished.

**Contents**

- **class `Upstream`** *(dataclass)* - The provider's URL and key; the key is left out of `repr`.
  - `Upstream.__post_init__(self) -> None` - Refuses a base URL that is not http(s).
  - `Upstream.headers(self, given: Mapping[str, str]) -> dict[str, str]` - The client's headers without credentials, cookies and labels, plus the real key.
- **class `ModelGateway`** *(class; bases: ThreadingHTTPServer)* - The threaded HTTP server.
  - `ModelGateway.__init__(self, ledger: GatewayLedger, upstream: Upstream, *, client_token: str, read_token: str, host: str='127.0.0.1', port: int=0, tls: ssl.SSLContext | None=None) -> None` - Needs two different tokens.
  - `ModelGateway.port(self) -> int` *(property)* - The port in use.
  - `ModelGateway.server_close(self) -> None` - Closes the server and its provider connections.
- **class `_Handler`** *(class; bases: BaseHTTPRequestHandler)* - One client connection.
  - `_Handler.setup(self) -> None` - Does the TLS handshake in the connection's own thread.
  - `_Handler.log_message(self, format: str, *args: Any) -> None` - Keeps request lines off standard error.
  - `_Handler.do_GET(self) -> None` - Serves the ledger to the read token and passes the model list on; anything else is 405.
  - `_Handler.do_POST(self) -> None` - Records a request and relays it.
  - `_Handler._allowed(self, token: str) -> bool` - Compares the token in constant time.
  - `_Handler._discard_body(self) -> None` - Reads and drops a refused request's body, so the client gets the 401 and not a reset connection.
  - `_Handler._body(self) -> bytes | None` - The request body, refused without a length or above 64 MiB.
  - `_Handler._label(self, name: str) -> str | None` - A run or origin label, cut to 200 characters.
  - `_Handler._target(self) -> str` - The provider URL for this path.
  - `_Handler._upstream_headers(self) -> dict[str, str]` - The headers to send on.
  - `_Handler._read_ledger(self, what: str) -> None` - Answers `runs`, `entries` and `body`.
  - `_Handler._refuse(self, status: int, message: str) -> None` - An error body in the providers' shape.
  - `_Handler._reply(self, status: int, payload: dict[str, Any]) -> None` - A JSON answer.
  - `_Handler._answer(self, status: int, data: bytes, headers: Mapping[str, str]) -> None` - A complete answer with its length.
  - `_Handler.pass_back(self, headers: Mapping[str, str]) -> None` - Copies the content type, retry and request-id headers.
- **class `_Relay`** *(class)* - One recorded call on its way to the provider and back.
  - `_Relay.__init__(self, handler: _Handler, origin: str | None, run_id: str | None, call: int) -> None` - Keeps the labels and the call number.
  - `_Relay.run(self, raw: bytes) -> None` - Sends the request and records how it ended.
  - `_Relay._relay_stream(self, answer: httpx.Response, read: bytearray) -> None` - Passes a stream on as it arrives and records it before the closing chunk.
  - `_Relay._ended(self, outcome: Outcome, status: int | None, body: Any) -> bool` - Writes the end; False when that failed.
  - `_Relay._fail(self, outcome: Outcome, status: int, message: str, seen: int | None, read: bytearray) -> None` - Records a provider failure and answers 502 or 504 when nothing was sent yet.
- `_decoded(raw: bytes) -> Any` - A body as JSON, or its text.
- `_events(read: bytearray) -> list[dict[str, Any]]` - The events read so far.
- `_is_digest(value: str) -> bool` - Whether a value is a SHA-256 hex digest.

---

### `observability/otlp.py` - OTLP/HTTP JSON export of recorded runs: spans, log records and metric points

*1012 lines · depends on: `foundations/contracts.py`, `foundations/errors.py`, `foundations/text.py`, `foundations/version.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `observability/trace_context.py` · used by: `developer_tools/cli.py` · not re-exported at the package root*

**Role in the workflow.** Turns a run's ledger into OpenTelemetry Protocol requests and sends them to a collector. It reads the ledger after the fact, so a collector that is slow or down cannot delay an agent and an export can be repeated. The developer command `export-otlp` and `export_runs` are the entry points; nothing in `BaseAgent` calls it. A span whose parent is not in the export keeps its parent id and is marked `nailong.parent_span_exported=false`, and a graph-run span says what its window is measured from.

**Contents**

- **class `OtlpExportReport`** *(pydantic model; bases: StrictModel)* - What one export sent: runs, requests, spans (and how many the profile event had not kept), log records, metric points, unavailable metric observations that were skipped, and what the collector rejected by signal with its messages. `span_links` counts the dependency links added to node root spans. `parents_not_exported` counts spans whose parent span is not part of the export. · *Instantiated by:* `observability/otlp.py::export_runs`, `observability/otlp.py::preview_export`
  - fields: `runs`, `requests`, `spans`, `spans_omitted`, `span_links`, `parents_not_exported`, `log_records`, `metric_points`, `unavailable_metrics_skipped`, `rejected`, `rejection_messages`
- **class `RunCursor`** *(pydantic model; bases: StrictModel)* - How much of one run a collector has been sent: the highest telemetry event sequence sent as spans, the highest sent as log records, and the ids of the metric observations sent. · *Instantiated by:* `observability/otlp.py::OtlpExportLedger.advance`, `observability/otlp.py::OtlpExportLedger.cursor`
  - fields: `traces`, `logs`, `metrics`
- **class `_LedgerFile`** *(pydantic model; bases: StrictModel)* - The on-disk form of an export ledger: a schema version and the cursors by collector and run. · *Instantiated by:* `observability/otlp.py::OtlpExportLedger._load`
  - fields: `schema_version`, `exports`
- **class `OtlpExportLedger`** *(class)* - Remembers what each collector was sent, so exporting a run again sends only what is new. OTLP metrics here are delta points and a collector does not de-duplicate log records, so sending a run twice counts it twice. A cursor moves only after a request succeeded, and a point the collector rejected counts as sent because resending around it would duplicate the accepted ones. · *Instantiated by:* callers of `export_runs`
  - `OtlpExportLedger.__init__(path: Path) -> None` - Keeps the ledger file path.
  - `OtlpExportLedger.cursor(endpoint: str, run_id: str) -> RunCursor` - What this collector has already been sent of the run (nothing, if unknown).
  - `OtlpExportLedger.advance(endpoint: str, run_id: str, *, traces: int | None=None, logs: int | None=None, metrics: Sequence[str]=()) -> None` - Raises the cursor and saves the file atomically.
  - `OtlpExportLedger._load() -> _LedgerFile` - Reads the file; an unreadable one raises `OTLP_LEDGER_UNREADABLE` naming the path and saying to delete it to start again.
  - `OtlpExportLedger._save(state: _LedgerFile) -> None` - Writes the file to a temporary name, syncs it and replaces the ledger.
- **class `OtlpSendResult`** *(pydantic model; bases: StrictModel)* - One accepted request: HTTP status, attempts used, the number of items the collector rejected in a partial success and its message. · *Instantiated by:* `observability/otlp.py::_parsed_response`
  - fields: `status`, `attempts`, `rejected`, `error_message`
- **class `OtlpRunPayloads`** *(dataclass)* - The request bodies of one telemetry run (traces, logs, metrics; None for a signal with nothing to send) and the counts they hold. · *Instantiated by:* `observability/otlp.py::build_run_payloads`
  - fields: `run_id`, `traces`, `logs`, `metrics`, `spans`, `spans_omitted`, `span_links`, `parents_not_exported`, `log_records`, `metric_points`, `unavailable_metrics_skipped`
  - `OtlpRunPayloads.by_signal() -> dict[OtlpSignal, dict[str, Any]]` - The bodies that exist, keyed by signal, in send order. · *Called by:* `observability/otlp.py::export_runs`
- **class `_NoRedirectHandler`** *(class; bases: HTTPRedirectHandler)* - Declines every redirect so the request headers stay on the configured host.
  - `_NoRedirectHandler.redirect_request(req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None` - Returns None, which makes urllib raise the 3xx as an `HTTPError`.
- **class `OtlpHttpExporter`** *(class)* - Posts OTLP/HTTP JSON to `<endpoint>/v1/{traces,logs,metrics}` with the retry rules of the OTLP specification: 429, 502, 503 and 504 are retried with exponential backoff (0.5 s doubling, at most 30 s, longer when `Retry-After` asks), every other failure is final, a partial success is reported and never retried, and a redirect is refused. · *Instantiated by:* `developer_tools/cli.py::_export_otlp`
  - `OtlpHttpExporter.__init__(endpoint: str, *, headers: Mapping[str, str] | None=None, timeout_seconds: float=10.0, compress: bool=False, max_attempts: int=4, sleep: Callable[...` - Requires an absolute http(s) endpoint without embedded credentials, a positive timeout and at least one attempt; each refusal names the setting.
  - `OtlpHttpExporter.base_url() -> str` *(property)* - Property: the endpoint without a trailing slash; the key under which an export ledger keeps this collector's cursors.
  - `OtlpHttpExporter.url_for(signal: OtlpSignal) -> str` - The URL of one signal's path under the endpoint. · *Called within this file by:* `observability/otlp.py::OtlpHttpExporter.send`
  - `OtlpHttpExporter.send(signal: OtlpSignal, payload: Mapping[str, Any]) -> OtlpSendResult` - Sends one body (gzip when configured, the caller's headers last) and returns the parsed response. After the last attempt, or at once for a non-retryable status, it raises `AgentSdkError` `OTLP_EXPORT_FAILED` naming the URL, the signal, the attempts and the status or exception, with the collector's reply cut to 300 characters and header values scrubbed. · *Called by:* `mcp/security.py::BearerTokenMiddleware.__call__`, `observability/otlp.py::export_runs`
  - `OtlpHttpExporter._http_failure(error: urllib.error.HTTPError) -> str` - Text for an HTTP failure: a redirect names its target and says it is refused; otherwise the status and the scrubbed start of the body. · *Called by:* `observability/otlp.py::OtlpHttpExporter.send`
  - `OtlpHttpExporter._scrub(text: str) -> str` - Replaces every configured header value, and the part after the scheme of a value such as `Bearer <token>`, with `[REDACTED]`, then applies the SDK's secret redaction and bounds the text. · *Called within this file by:* `observability/otlp.py::OtlpHttpExporter._http_failure`, `observability/otlp.py::OtlpHttpExporter.send`
  - `OtlpHttpExporter._error(url: str, signal: str, failure: str, attempts: int, status: int | None) -> AgentSdkError` - Builds the `OTLP_EXPORT_FAILED` error with url, signal, status and attempts in its details. · *Called by:* `observability/otlp.py::OtlpHttpExporter.send`
- `_retry_after_seconds(value: str | None) -> float | None` - Reads a `Retry-After` header as seconds or an HTTP date; None when absent or unreadable. · *Called by:* `observability/otlp.py::OtlpHttpExporter.send`
- `_parsed_response(status: int, body: bytes, attempts: int) -> OtlpSendResult` - Reads a 200 body for `partialSuccess` and sums the rejected spans, log records and data points with the error message. · *Called by:* `observability/otlp.py::OtlpHttpExporter.send`
- `_unix_nano(timestamp: str) -> int` - ISO-8601 time (naive means UTC) to integer nanoseconds since the epoch, computed without floats so microseconds survive. · *Called by:* `observability/otlp.py::_graph_run_span`, `observability/otlp.py::_log_record`, `observability/otlp.py::_metrics`, `observability/otlp.py::_profile_span` (+1 more)
- `_any_value(value: Any) -> dict[str, Any] | None` - A Python value as an OTLP `AnyValue`: bool, int (a decimal string as OTLP JSON requires), finite float, string, list and mapping; None has no form, a non-finite float is sent as text and a lone surrogate in a string is replaced so the body is valid UTF-8. · *Called by:* `observability/otlp.py::_key_values`
- `_key_values(attributes: Mapping[str, Any]) -> list[dict[str, Any]]` - An attribute mapping as a list of `{key, value}` pairs (keys scrubbed of lone surrogates), leaving out None values. · *Called by:* `observability/otlp.py::_any_value`, `observability/otlp.py::_graph_run_span`, `observability/otlp.py::_log_record`, `observability/otlp.py::_metrics` (+2 more)
- `_scope() -> dict[str, str]` - The instrumentation scope: the package name and version. · *Called by:* `observability/otlp.py::build_run_payloads`
- `_context_attributes(event: TelemetryEvent) -> dict[str, str]` - The correlation ids of an event's context that are set, under the `nailong.` prefix. · *Called by:* `observability/otlp.py::_log_record`, `observability/otlp.py::build_run_payloads`
- `_span_name(span: Mapping[str, Any]) -> str` - Span name by the GenAI convention: `invoke_agent <agent>`, `chat <model>`, `execute_tool <tool>`, `verification <gate>`, otherwise the recorded name. · *Called by:* `observability/otlp.py::_profile_span`
- `_status(outcome: str | None) -> dict[str, Any]` - `completed` is OK; `failed` and `timed-out` are ERROR with the status as message; blocked and cancelled stay UNSET because a policy block or a cancellation is not a fault, and the original status travels as the `nailong.span.status` attribute. · *Called by:* `observability/otlp.py::_graph_run_span`, `observability/otlp.py::_profile_span`, `observability/profiler.py::AgentRunProfiler.__init__`, `observability/profiler.py::AgentRunProfiler.finish_run` (+31 more)
- `_profile_span(span: Mapping[str, Any], trace_id: str, root_attributes: Mapping[str, Any], links: Sequence[dict[str, Any]]=()) -> dict[str, Any]` - One profile span as an OTLP span: ids, name, kind (a model turn is CLIENT, everything else INTERNAL), start and end from the recorded start and duration, attributes, `error.type` for a failure, the run's correlation ids and profile hash on the root, and the caller's parent when it has one. · *Called by:* `observability/otlp.py::build_run_payloads`
- `_graph_run_span(run_id: str, events: Sequence[TelemetryEvent]) -> dict[str, Any] | None` - The `invoke_workflow` span of a graph run, built from the events that carry the run's derived trace and span ids: it starts at the first controller event and ends at the last `graph.executed` event (the last controller event when there is none), labelled with `nailong.window.basis` (`dispatch-to-last-execution-pass` or `controller-event-window`) and the number of execution passes and controller events; status from the last `graph.executed` event. None when the run has no such event. · *Called by:* `observability/otlp.py::build_run_payloads`
- `_log_record(event: TelemetryEvent) -> dict[str, Any]` - One event as a log record: severity number and text, the event type as body and `eventName`, status, sequence, authority, actor and context ids as attributes, the payload as JSON text cut to 8,192 characters (the spans and resource of a profile event are left out) and the event's trace and span ids. · *Called by:* `observability/otlp.py::build_run_payloads`
- `_point_attributes(observation: MetricObservation) -> dict[str, Any]` - Data-point attributes of an observation: its run id and the keys of its context, with `details` flattened. · *Called by:* `observability/otlp.py::_metrics`
- `_histogram_points(ordered: Sequence[MetricObservation], unit: str, run_start: int) -> list[dict[str, Any]]` - Folds the observations of one histogram metric into one delta point per attribute set: count, sum, min, max and per-bucket counts over explicit bounds chosen by unit (milliseconds and seconds have their own, other units a decade scale). · *Called by:* `observability/otlp.py::_metrics`
- `_metrics(observations: Sequence[MetricObservation], definitions: Mapping[str, MetricDefinition], run_start: int) -> tuple[list[dict[str, Any]], int, int]` - Groups available observations by metric id and builds each as the definition's instrument: a counter is a monotonic delta sum, a gauge a gauge, a histogram one delta point per attribute set built by `_histogram_points` (count, sum, min, max and bucket counts over explicit bounds); counter points start where the previous observation ended. Unavailable observations are counted and left out. · *Called by:* `observability/otlp.py::build_run_payloads`
- `node_root_spans(store: TelemetryStore, run_ids: Sequence[str]) -> dict[tuple[str, str], str]` - Maps `(trace id, node id)` to the span id of the node's latest recorded agent run, read from the profile events of the given runs; a node that ran twice (a replay after a crash) maps to the later run. · *Called by:* `observability/otlp.py::_links_for`
- `dependency_links(roots: Mapping[tuple[str, str], str], graph_dependencies: GraphDependencies) -> dict[tuple[str, str], list[dict[str, Any]]]` - Builds, for each node of each graph run, OTLP links to the root spans of the nodes it depends on (attributes `nailong.link.kind` = `dependency`, `nailong.link.basis` = `declared-graph-edge`). A dependency with no recorded run is left out, and links never cross traces. · *Called by:* `observability/otlp.py::_links_for`
- `exported_span_ids(store: TelemetryStore, run_ids: Sequence[str]) -> set[str]` - The span ids an export of these runs carries: the spans each run's profile event kept (a profile event without a trace id contributes none, as in the export) and the workflow span of each graph run. · *Called by:* `observability/otlp.py::export_runs`, `observability/otlp.py::preview_export`
- `_mark_unexported_parents(spans: list[dict[str, Any]], available: Collection[str]) -> int` - Adds `nailong.parent_span_exported=false` to every span whose `parentSpanId` is not among the available ids and returns how many it marked; the parent id itself is kept, because another request may carry it. · *Called by:* `observability/otlp.py::build_run_payloads`
- `build_run_payloads(store: TelemetryStore, run_id: str, *, signals: Sequence[OtlpSignal]=SIGNALS, links: NodeLinks | None=None, exported_spans: Collection[str] | None...` - Reads a run's events (streamed), metrics and definitions and builds the request body of each requested signal. The resource is the recording process's, taken from the run's profile event, else this process's. `links` (from `dependency_links`) are attached to the root span of the node they name. `exported_spans` is the set of span ids the whole export carries (default: this run's own); a span whose parent is outside it keeps its `parentSpanId` and is marked `nailong.parent_span_exported=false`, and `parents_not_exported` counts them. · *Called by:* `observability/otlp.py::export_runs`, `observability/otlp.py::preview_export`
- `_links_for(store: TelemetryStore, run_ids: Sequence[str], graph_dependencies: GraphDependencies | None) -> NodeLinks | None` - Links for an export, or None when no dependencies were given. · *Called by:* `observability/otlp.py::export_runs`, `observability/otlp.py::preview_export`
- `preview_export(store: TelemetryStore, run_ids: Sequence[str], *, signals: Sequence[OtlpSignal]=SIGNALS, graph_dependencies: GraphDependencies | None=None) -> Otl...` - The report `export_runs` would give for these runs with no request made. Takes `graph_dependencies` like `export_runs`, so the preview counts the links. It computes `exported_span_ids` once over all the runs, so a parent exported in another run of the same export is not reported as missing. · *Called by:* `developer_tools/cli.py::_export_otlp`
- `export_runs(store: TelemetryStore, run_ids: Sequence[str], exporter: OtlpHttpExporter, *, signals: Sequence[OtlpSignal]=SIGNALS, graph_dependencies: GraphDepe...` - Sends each run's bodies, one request per run and signal, and totals the counts and the rejections. A failure stops the export and names the run and how many requests had been sent. `graph_dependencies` (`{graph run id: {node id: [dependency node ids]}}`, as `export-otlp --graph-run` reads them from the run record) turns a node's dependencies into span links between the nodes' root spans, the OpenTelemetry form for a fan-in that a single parent cannot express. `exported_span_ids` is computed once over all the runs, so a parent exported in another run of the same export is not marked as missing. · *Called by:* `developer_tools/cli.py::_export_otlp`

**Algorithms & invariants.** Spans come from the `agent.profile-completed` event of each run: the most recent 512 spans it kept, so `spans_omitted` reports what a very long run lost. Ids are the hex strings the profile already holds (OTLP JSON encodes ids as hex, not base64), nanosecond times and 64-bit counts are decimal strings, enums are integers, field names are lowerCamelCase. The bodies were checked by parsing them with the official `opentelemetry-proto` classes. A graph run is exported as one `invoke_workflow` span (from the controller's events) that parents the root span of every node's agent run; dependencies between nodes are in the run record and, when the caller passes them, become span links between the nodes' root spans (`nailong.link.basis` = `declared-graph-edge`), which state what the graph declared and not that one span caused the other. Metrics are sent as delta data points because the catalogue's `sum` aggregation adds observations to a run total. The exporter has no queue and no background thread: it is a function over the ledger, so nothing is lost when the process exits and nothing runs inside an agent.

---

### `observability/otlp_evidence.py` - OTLP/HTTP JSON export of a run's audit entries and integrity records

*322 lines · depends on: `foundations/errors.py`, `foundations/version.py`, `observability/audit_log.py`, `observability/otlp.py`, `observability/run_checkpoints.py`, `observability/sinks.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `observability/terminal_link.py`, `observability/trace_context.py` · used by: no other module (entry point or re-exported only) · not re-exported at the package root*

**Role in the workflow.** `otlp.py` carries what the agent did; this module carries what proves it. Every hash-chained audit entry becomes a log record under the scope `nailong.audit`, with its sequence, `integrity_hash` and `previous_hash` as attributes. Under `nailong.integrity` go each signed run-head checkpoint (heads, sequences, signer, signature) and one verdict record saying whether the checkpoints, the audit chain and the terminal link hold. A collector stores these records and does not verify them, so each carries what a reader needs to verify later. The `OtlpExportLedger` cursor keeps three more fields (the last audit sequence sent, the checkpoint ids sent and the last verdict key) so a record is sent once. A finished run with no checkpoint yet is judged only when the caller says the run is settled, so an export made during the final checkpoint does not report a gap that is about to close.

**Contents**

- **class `EvidenceCheckpointer`** *(Protocol; bases: Protocol)* - What the export needs from a run-head checkpointer: its `sink` and a `check` that verifies a run against the signed heads.
  - `EvidenceCheckpointer.check(self, run_root: Path, telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str) -> RunHeadReport` - Returns the verification of the run's checkpoints and terminal link.
- **class `OtlpEvidencePayload`** *(dataclass)* - The log request body for one run and what it carries: audit, checkpoint and verdict record counts, the audit sequence it reaches, the checkpoint ids and the verdict key to record in the ledger once it is sent.
  - `OtlpEvidencePayload.records(self) -> int` *(property)* - The number of log records in the request.
- **class `OtlpEvidenceReport`** *(dataclass)* - Runs, requests and the audit, checkpoint and verdict records one export sent.
- `checkpoint_id(checkpoint: RunHeadCheckpoint) -> str` - A stable id for a checkpoint: its creation time and the start of its signature; the ledger uses it to send a checkpoint once.
- `_audit_record(entry: AuditLogEntry) -> dict[str, Any]` - One audit entry as an OTLP log record named `audit.<event type>`; the payload is cut to 8,192 characters and marked `payload.truncated` when it was.
- `_checkpoint_record(checkpoint: RunHeadCheckpoint) -> dict[str, Any]` - One signed checkpoint as the log record `integrity.checkpoint`.
- `_verdict_record(run_id: str, report: RunHeadReport, chain_intact: bool, chain_detail: str | None, at: str) -> dict[str, Any]` - The log record `integrity.verdict`: INFO when everything holds and ERROR otherwise, with the checkpoint verdict and detail, the audit chain result and the terminal link state.
- `_scope_logs(name: str, records: list[dict[str, Any]]) -> dict[str, Any]` - Wraps log records in a scope of that name and the package version.
- `build_evidence_payload(audit: AuditTranscriptStore, run_id: str, *, checkpoints: Sequence[RunHeadCheckpoint], report: RunHeadReport | None, since: RunCursor | None=None, verdict_at: str | None=None, resource: list[dict[str, Any]] | None=None, audit_entries: bool=True) -> OtlpEvidencePayload` - Builds the log request for the audit entries after `since.audit`, the checkpoints not yet sent and, when `report` is given and its key changed, one verdict record; `audit_entries=False` leaves the transcript out.
- `export_evidence(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_ids: Sequence[str], exporter: OtlpHttpExporter, checkpointer: EvidenceCheckpointer | None, run_root: Path, *, ledger: OtlpExportLedger | None=None, audit_entries: bool=True, judge_missing_checkpoints: bool=True) -> OtlpEvidenceReport` - Sends each run's new audit entries, checkpoints and verdict; skips a run with nothing new without verifying it, and moves the ledger only after a request succeeded. A failed request raises with the run id and the number of requests already sent.

### `observability/metric_chain.py` - make a run's metric observations tamper-evident

*222 lines · depends on: `foundations/contracts.py`, `foundations/jcs.py` · used by: `observability/telemetry_store.py` · not re-exported at the package root*

**Role in the workflow.** Events are hash-chained in the telemetry ledger, so editing or removing one is detected and the ledger can be checkpointed and mirrored. Metric observations used to sit in a table the chain did not cover: a value could be edited or a row deleted and the run report still read as intact. Each observation now carries a sequence number within its run and the hash of the one before it, and the head of that chain is committed to the ledger as a `metrics.committed` event, so the checkpoints, tree heads and recorder that protect the ledger protect the metrics too.

**Algorithms & invariants.** An observation's hash covers its run, sequence, predecessor and the digest of its metric definition. The check requires sequences 1..n without gaps, matching predecessors and recomputed hashes; a chain that is internally consistent but disagrees with a head the ledger committed is `diverged` (a rewrite) or `truncated` (rows removed). Records after the last commit are `advanced`, not a failure. Observations from before chaining are `legacy`: nothing proves them unchanged. A definition that changed after the observation is listed and does not break the chain.

**Contents**

- **class `MetricChainVerdict`** *(StrEnum; bases: StrEnum)* - What the check of a run's metric chain can find: it matches the ledger's commit, has records after it, has none, was never committed, predates chaining, is broken, was truncated, diverges from the commit, or cannot be verified because the ledger cannot be read.
  - members: `MATCHES`, `ADVANCED`, `NO_METRICS`, `NOT_COMMITTED`, `LEGACY`, `CHAIN_BROKEN`, `TRUNCATED`, `DIVERGED`, `UNVERIFIABLE`
- **class `MetricRow`** *(dataclass)* - One observation as the store keeps it with its place in the chain: sequence, predecessor and own hash, the digest of the metric's definition when it was recorded, the run and the observation JSON.
  - fields: `sequence`, `previous_hash`, `integrity_hash`, `definition_sha256`, `run_id`, `observation_json`
- **class `MetricChainVerification`** *(pydantic model; bases: StrictModel)* - The verdict with a sentence, the observations seen, the count the ledger committed, the observations recorded before chaining and the metrics whose definition changed since they were recorded.
  - fields: `verdict`, `detail`, `observations`, `committed`, `legacy_unchained`, `definitions_changed`
  - `MetricChainVerification.ok(self) -> bool` *(property)* - Whether the verdict is `matches`, `advanced` or `no-metrics`.
- `metric_hash(run_id: str, sequence: int, previous_hash: str | None, definition_sha256: str | None, observation: dict[str, Any]) -> str` - The RFC 8785 hash of one observation with its run, sequence, predecessor's hash and the digest of its definition. · *Called by:* `observability/metric_chain.py::_walk`, `observability/telemetry_store.py::TelemetryStore.record_metric`
- `verify_metric_chain(telemetry: TelemetryStore, run_id: str) -> MetricChainVerification` - Walks a run's chain and compares it with every head the ledger committed; any commit that disagrees with the chain is a truncation or a divergence. · *Called by:* `observability/telemetry_store.py::TelemetryStore.verify_metrics`
- `_walk(run_id: str, rows: list[MetricRow]) -> str | None` - Checks sequence continuity from 1, each predecessor, the run and each recomputed hash; returns a sentence for the first problem. · *Called by:* `observability/metric_chain.py::verify_metric_chain`
- `_result(verdict: MetricChainVerdict, detail: str, observations: int, *, committed: int=0, legacy: int=0, changed: list[str] | None=None) -> MetricChainVerification` - Builds a verification. · *Called by:* `observability/metric_chain.py::verify_metric_chain`

---

### `observability/payload_bounds.py` - size bounds on one ledger record that keep the fields saying who and what

*45 lines · depends on: `foundations/hashing.py` · used by: `observability/audit_log.py`, `observability/telemetry_store.py` · not re-exported at the package root*

**Role in the workflow.** A payload that is too large cannot be stored whole, but cutting it to a preview loses the keys that sort last, such as the tool name. `bound_payload` keeps every short scalar field and, for each field it drops, its length and SHA-256.

**Contents**

- `bound_payload(redacted: Any, max_chars: int) -> dict[str, Any]` - The payload itself when its canonical JSON fits; otherwise `truncated`, `content_hash`, `original_chars`, a `preview` of `max_chars`, the short scalar fields and `omitted_fields`. · *Called by:* `observability/audit_log.py::_bound_and_redact`, `observability/telemetry_store.py::TelemetryStore.append`
- `identity_fields(payload: dict[str, Any], reserved: set[str]) -> dict[str, Any]` - The short scalar fields (at most 256 characters) and, for the others, `omitted_fields` with each one's length and SHA-256. · *Called by:* `observability/payload_bounds.py::bound_payload`

---

### `observability/profiler.py` - privacy-conscious timing profile for one agent run

*330 lines · depends on: `foundations/atomic_io.py`, `foundations/contracts.py`, `foundations/hashing.py`, `observability/trace_context.py` · used by: `agent/base_agent/agent.py`, `agent/runtime.py` · re-exported at the package root: 7 name(s)*

**Role in the workflow.** `BaseAgent` owns the lifecycle: `begin_run`, a span around every context projection, model turn, tool call and verification, then `finish_run`. The result is attached to `AgentResult.profile`, summarized into telemetry, and its hash is audited. It records durations and statuses only, never prompts, reasoning or raw tool payloads. Every run has a W3C trace id (supplied by the caller or generated) and every span a random 16-hex span id, so the spans can be exported to an OpenTelemetry backend without remapping; `begin_run` can continue a caller's trace under a parent span id.

**Contents**

- **class `ProfileSpanKind`** *(enum; bases: StrEnum)* - Phase categories: run, context-projection, model-turn, tool, verification.
  - members: `RUN`, `CONTEXT_PROJECTION`, `MODEL_TURN`, `TOOL`, `VERIFICATION`
- **class `ProfileSpanStatus`** *(enum; bases: StrEnum)* - Span outcomes: completed, failed, blocked, cancelled, timed-out.
  - members: `COMPLETED`, `FAILED`, `BLOCKED`, `CANCELLED`, `TIMED_OUT`
- **class `ProfileSpan`** *(pydantic model; bases: StrictModel)* - One finished span: ids, kind, name, UTC start, wall and CPU nanoseconds, status and bounded attributes. · *Instantiated by:* `observability/profiler.py::AgentRunProfiler.finish_span`
  - fields: `span_id`, `parent_span_id`, `kind`, `name`, `started_at_utc`, `duration_ns`, `cpu_duration_ns`, `status`, `attributes`
  - `ProfileSpan.attributes_are_bounded_and_safe(value: dict[str, Any]) -> dict[str, Any]` *(validator, classmethod)* - Validator: no hidden-reasoning keys and attributes must serialize to at most 4,096 characters.
- **class `ProfilePhaseSummary`** *(pydantic model; bases: StrictModel)* - Per-kind totals: counts by status plus total wall and CPU nanoseconds. · *Instantiated by:* `observability/profiler.py::_summaries`
  - fields: `kind`, `count`, `completed_count`, `failed_count`, `blocked_count`, `cancelled_count`, `timed_out_count`, `duration_ns`, `cpu_duration_ns`
- **class `AgentRunProfile`** *(pydantic model; bases: StrictModel)* - The complete, hash-sealed profile (`agent-run-profile-v1`): run identity, timing, spans and per-kind summaries.
  - fields: `schema_version`, `run_id`, `trace_id`, `task_id`, `agent_identity`, `started_at_utc`, `finished_at_utc`, `status`, `wall_duration_ns`, `process_cpu_duration_ns`, `spans`, `summaries`, `integrity_hash`
- **class `ProfileSpanHandle`** *(dataclass)* - Opaque token returned when a span starts and passed back to finish it. · *Instantiated by:* `observability/profiler.py::AgentRunProfiler.start_span`
  - fields: `span_id`
- **class `_ActiveSpan`** *(dataclass)* - Internal record of a span that has started but not finished (start clocks and attributes). · *Instantiated by:* `observability/profiler.py::AgentRunProfiler.start_span`
  - fields: `handle`, `parent_span_id`, `kind`, `name`, `started_at_utc`, `started_monotonic_ns`, `started_cpu_ns`, `attributes`
- **class `AgentRunProfiler`** *(class)* - Thread-safe profiler for exactly one invocation; a second `begin_run` raises, which is why a `BaseAgent` instance can run only once. · *Instantiated by:* `base_agent/agent.py::BaseAgent.__init__`, `agent/runtime.py::AgentRuntimeServices.create_agent`
  - `AgentRunProfiler.__init__() -> None` - Initializes empty state and the re-entrant lock.
  - `AgentRunProfiler.trace_id() -> str | None` *(property)* - Property: the run's trace id, None until `begin_run`. · *Called by:* `base_agent/agent.py::BaseAgent._run`, `base_agent/agent.py::BaseAgent._terminate`, `base_agent/agent.py::BaseAgent._trace_parent_for`, `agent/task_runner.py::AgentTaskRunner.run` (+13 more)
  - `AgentRunProfiler.begin_run(run_id: str, task_id: str, agent_identity: str, *, trace_id: str | None=None, parent_span_id: str | None=None) -> ProfileSpanHandle` - Records run identity and start clocks, takes the caller's `trace_id` (32 lowercase hex characters) or generates one, and opens the root `agent-run` span, whose parent is `parent_span_id` when given; rejects a second run and a malformed id, naming it. · *Called by:* `base_agent/agent.py::BaseAgent.run`
  - `AgentRunProfiler.start_span(kind: ProfileSpanKind, name: str, *, attributes: dict[str, Any] | None=None, parent_span_id: str | None=None) -> ProfileSpanHandle` - Validates attributes (safe, <= 4,096 chars), allocates a random 16-hex W3C span id and records start wall/CPU clocks. · *Called by:* `base_agent/agent.py::BaseAgent._accept_final_turn`, `base_agent/agent.py::BaseAgent._execute_profiled_tool_call`, `base_agent/agent.py::BaseAgent.run`, `observability/profiler.py::AgentRunProfiler.begin_run`
  - `AgentRunProfiler.finish_span(handle: ProfileSpanHandle, status: ProfileSpanStatus, *, attributes: dict[str, Any] | None=None) -> ProfileSpan` - Closes an active span with a status and merged attributes and appends the finished `ProfileSpan`. · *Called by:* `base_agent/agent.py::BaseAgent._accept_final_turn`, `base_agent/agent.py::BaseAgent._execute_profiled_tool_call`, `base_agent/agent.py::BaseAgent._terminate`, `base_agent/agent.py::BaseAgent.run` (+1 more)
  - `AgentRunProfiler.finish_run(status: ProfileSpanStatus) -> AgentRunProfile` - Force-closes any open span as cancelled, stamps the end time and status, and freezes the final profile (idempotent). · *Called by:* `base_agent/agent.py::BaseAgent._terminate`
  - `AgentRunProfiler.snapshot() -> AgentRunProfile` - Builds the current `AgentRunProfile` (durations only once finished) and seals it with a SHA-256 integrity hash. · *Called within this file by:* `observability/profiler.py::AgentRunProfiler.finish_run`, `observability/profiler.py::AgentRunProfiler.write_json`
  - `AgentRunProfiler.write_json(destination: Path) -> Path` - Atomically writes a finished profile to a path chosen by the host; requires `finish_run` first. · *No in-package callers (public API, entry point, or protocol hook).*
- `_summaries(spans: list[ProfileSpan]) -> list[ProfilePhaseSummary]` - Folds spans into per-kind `ProfilePhaseSummary` rows sorted by kind. · *Called by:* `memory/episode_store.py::InMemoryEpisodeStore.__init__`, `memory/episode_store.py::InMemoryEpisodeStore._commit_summary`, `memory/episode_store.py::InMemoryEpisodeStore._consolidate`, `memory/episode_store.py::InMemoryEpisodeStore.summaries` (+2 more)
- `_assert_profile_safe(value: Any) -> None` - Recursively rejects attribute keys reserved for hidden reasoning. · *Called by:* `observability/profiler.py::AgentRunProfiler.start_span`, `observability/profiler.py::ProfileSpan.attributes_are_bounded_and_safe`
- `_utc_now() -> str` - Current UTC time as an ISO-8601 string. · *Called by:* `observability/profiler.py::AgentRunProfiler.begin_run`, `observability/profiler.py::AgentRunProfiler.finish_run`, `observability/profiler.py::AgentRunProfiler.start_span`

---

### `observability/recorder/__init__.py` - package entry for the recorder: re-exports its public names

*139 lines · depends on: `observability/recorder/cli.py`, `observability/recorder/client.py`, `observability/recorder/compare.py`, `observability/recorder/core.py`, `observability/recorder/mirror.py`, `observability/recorder/models.py`, `observability/recorder/process.py`, `observability/recorder/protocol.py`, `observability/recorder/server.py`, `observability/recorder/tls.py` · used by: `agent/evidence_profile/build.py`, `agent/evidence_profile/checks.py`, `agent/evidence_profile/profile.py`, `agent/runtime.py`, tests · not re-exported at the package root*

*Imports from `observability.recorder` keep working; each name lives in the module that owns it.*

**Role in the workflow.** Re-exports the recorder's public names so `from nailong_agent_sdk.observability.recorder import RecorderClient` still works after the split, and carries the module overview.

**Contents**

---

### `observability/recorder/__main__.py` - entry point for `python -m nailong_agent_sdk.observability.recorder`

*10 lines · depends on: `observability/recorder/cli.py` · used by: nothing · not re-exported at the package root*

*Runs `cli.main`.*

**Role in the workflow.** Lets the recorder be started as a module, which is how `spawn_recorder` starts it.

**Contents**

---

### `observability/recorder/cli.py` - the recorder's command line

*109 lines · depends on: `observability/ed25519.py`, `observability/recorder/core.py`, `observability/recorder/protocol.py`, `observability/recorder/server.py`, `observability/recorder/tls.py` · used by: `observability/recorder/__init__.py`, `observability/recorder/__main__.py` · Part of the `observability/recorder/` package; the names here are re-exported by it.*

**Role in the workflow.** `main` is what `python -m nailong_agent_sdk.observability.recorder` runs: it reads the tokens (from files or the environment), builds the core and the server, and prints where it listens.

**Where to look.** If the recorder will not start or reads the wrong token, start here.

**Contents**

- `_load_signer(directory: Path) -> Ed25519Signer` - The recorder's Ed25519 key from `recorder.key`, created with owner-only permissions on first start. It stays in the recorder's directory and is never sent.
- `_secret(path: Path | None, variable: str) -> str` - A token from a file when one is named, else from the environment; a file keeps it out of the environment child processes inherit. · *Called by:* `observability/recorder/cli.py::main`
- `main(argv: Sequence[str] | None=None) -> int` - The recorder process: needs both tokens in its environment (else exit status 2 naming them), loads or creates its key, listens and prints one JSON line with its address and public key.
---

### `observability/recorder/client.py` - the agent-side handle on a recorder: connection pool and calls

*301 lines · depends on: `foundations/errors.py`, `observability/attestation.py`, `observability/recorder/models.py`, `observability/recorder/protocol.py`, `observability/run_checkpoints.py`, `observability/transparency.py` · used by: `observability/recorder/__init__.py`, `observability/recorder/mirror.py`, `observability/recorder/process.py` · Part of the `observability/recorder/` package; the names here are re-exported by it.*

**Role in the workflow.** `RecorderClient` turns method calls into request lines over a small pool of connections, pages reads, and turns refusals and broken replies into named errors.

**Where to look.** If a call fails or hangs from the agent's side, start here.

**Contents**

- **class `RecorderClient`** *(class)* - The agent-side handle on a recorder. It holds the append token, so it can add records and ask for a seal; reading records or heads needs a read token that only a verifier is given.
  - `RecorderClient.__init__(self, host: str, port: int, *, append_token: str, read_token: str | None=None, timeout_seconds: float=5.0) -> None` - A non-positive timeout raises naming it. `append_token` may be a function of the run id, for per-run tokens; `tls` and `server_hostname` connect over TLS. `connections` sets how many requests may be in flight (default 4).
  - `RecorderClient.append(self, run_id: str, store: str, sequence: int, record_hash: str, previous_hash: str | None, record: str | None=None) -> dict[str, Any]` - Sends one record; the reply carries the new size and whether it was a duplicate.
  - `RecorderClient.seal(self, run_id: str) -> dict[str, MerkleTreeHead]` - Asks the recorder to sign heads for a run now and returns them. With `final` the recorder marks the run closed; the signed attestation it returns is kept as `last_attestation`.
  - `RecorderClient.entries(self, run_id: str, store: str) -> list[RecordedEntry]` - Reads the recorder's records for a run and ledger (needs the read token, else `RECORDER_READ_TOKEN_MISSING`). Reads the stream in pages of at most 1,000 entries and about 4 MiB (the server's budget), so a run of any length comes back; `include_records=False` asks for hashes and times only, which is all a comparison needs.
  - `RecorderClient.head_sink(self) -> CheckpointSink` - A read-only sink over the recorder's heads, for `verify_tree_heads` and `compare_with_recorder`.
  - `RecorderClient.status(self, run_id: str) -> dict[str, Any]` - `RecorderCore.status` over the wire (needs the read token).
  - `RecorderClient.attestation_lines(self, run_id: str) -> list[str]` - The run's attestations (needs the read token).
  - `RecorderClient._append_token_for(self, run_id: str) -> str` - The append token for a run: the given string, or the result of the callable the client was given (a per-run scoped token).
  - `RecorderClient._take(self) -> _Connection` - An idle connection, or a new one (not yet opened).
  - `RecorderClient._give_back(self, connection: _Connection) -> None` - Returns a connection that served a request to the idle list.
  - `RecorderClient.head_lines(self, name: str) -> list[str]` - The signed head lines the recorder holds under a name.
  - `RecorderClient.close(self) -> None` - Closes the connection. Closes the idle connections.
  - `RecorderClient._need_read(self) -> str` - The read token, or `RECORDER_READ_TOKEN_MISSING`.
  - `RecorderClient._call(self, request: dict[str, Any]) -> dict[str, Any]` - One request and reply on a persistent connection, reconnecting once; a failure raises `RECORDER_UNREACHABLE` with the address, and an `ok: false` reply raises its code and detail. At most `connections` (default 4) requests are in flight; each takes its own socket, so runs do not queue behind one another. A broken connection is closed and the request retried once on a new one before `RECORDER_UNREACHABLE`.
  - `RecorderClient.ping(self) -> None` - Asks the recorder for a sign of life; raises when it cannot be reached.
  - `RecorderClient.runs(self, origin: str | None=None) -> list[RecordedRun]` - Every run the recorder holds, of one origin or of all, page by page; needs the read token.
- `parse_reply(line: bytes, address: tuple[str, int]) -> dict[str, Any]` - A reply line as a dict; text that is not JSON is `RECORDER_REPLY_INVALID` naming the address. · *Called by:* `observability/recorder/client.py::RecorderClient._call`, `observability/recorder/client.py::_Connection._open`
- **class `_Connection`** *(class)* - One socket to the recorder, opened on first use. The first thing it does on a new socket is a tokenless `ping`, and a different protocol version closes it and raises `RECORDER_PROTOCOL_MISMATCH`. · *Instantiated by:* `observability/recorder/client.py::RecorderClient._take`
  - `_Connection.__init__(self, address: tuple[str, int], timeout: float, tls: ssl.SSLContext | None, server_hostname: str) -> None` - Stores where and how to connect; nothing is opened yet.
  - `_Connection.exchange(self, data: bytes) -> bytes` - Opens the socket if needed, sends one request line and returns one reply line.
  - `_Connection.close(self) -> None` - Closes the socket and its reader; safe to repeat.
  - `_Connection._open(self) -> None` - Connects, wraps the socket in TLS when configured, and checks the protocol version.
  - `_Connection._roundtrip(self, data: bytes) -> bytes` - Sends and reads one line; a closed connection is `ConnectionError`, a reply over `MAX_LINE_BYTES` (16 MiB) is `RECORDER_REPLY_TOO_LARGE`.
- **class `_HeadSink`** *(class)* - Adapts a client to the sink interface for reading heads.
- `_HeadSink.__init__(self, client: RecorderClient) -> None` - Holds the client.
- `_HeadSink.location(self, run_id: str) -> str` - Where the heads are read from, for messages.
- `_HeadSink.read_all(self, run_id: str) -> list[str]` - The head lines for a name.
- `_HeadSink.append(self, run_id: str, record: str) -> None` - Refused: heads are written by the recorder alone (`RECORDER_HEADS_READ_ONLY`).
- `_HeadSink.is_inside(self, root: Path) -> bool` - Always False.
---

### `observability/recorder/compare.py` - comparing a run's local ledgers with the recorder's copy

*105 lines · depends on: `observability/audit_log.py`, `observability/recorder/models.py`, `observability/run_checkpoints.py`, `observability/telemetry_store.py`, `observability/transparency.py` · used by: `observability/recorder/__init__.py` · Part of the `observability/recorder/` package; the names here are re-exported by it.*

**Role in the workflow.** `compare_with_recorder` checks the recorder's signed heads vouch for its copy, then compares hashes with the local ledger to say matches, advanced, truncated or diverged.

**Where to look.** If a comparison verdict is wrong, start here.

**Contents**

- `compare_with_recorder(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, source: RecorderSource, verifier: CheckpointSigner) -> dict[str, RecorderComparison]` - Compares both local ledgers of a run with the recorder's copy.
- `_compare_store(run_id: str, store: str, local: list[str], source: RecorderSource, verifier: CheckpointSigner) -> RecorderComparison` - First checks that the recorder's own signed heads vouch for its copy (else `recorder-unverified`), then compares hash by hash: a difference is `diverged` with the first sequence, fewer local records is `truncated`, more is `advanced`, equal is `matches`.
---

### `observability/recorder/core.py` - the recorder's storage rules: sequencing, chain, record checks, attestation

*541 lines · depends on: `foundations/errors.py`, `foundations/hashing.py`, `foundations/logging.py`, `observability/attestation.py`, `observability/audit_log.py`, `observability/merkle.py`, `observability/recorder/models.py`, `observability/recorder/protocol.py`, `observability/run_checkpoints.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `observability/transparency.py` · used by: `observability/recorder/__init__.py`, `observability/recorder/cli.py`, `observability/recorder/server.py` · Part of the `observability/recorder/` package; the names here are re-exported by it.*

**Role in the workflow.** `RecorderCore` decides what the recorder accepts and keeps: records must arrive in sequence and chain to the one before, may be checked against their text, are stamped with the recorder's clock, and are persisted before they are acknowledged. It also publishes signed tree heads and attestations. It knows nothing about sockets.

**Where to look.** If the recorder accepted a record it should not have, lost one, or signed the wrong thing, start here.

**Contents**

- **class `_Stream`** *(class)* - One run's one ledger as the recorder holds it: its file, its records and a Merkle accumulator.
- `_Stream.__init__(self, path: Path) -> None` - Starts empty.
- **class `RecorderCore`** *(class)* - The recorder's state and rules: it accepts a record only if it is the next sequence and chains to the one before, keeps it in its own directory with an fsync, and signs a Merkle tree head every `head_every` records and on `seal`, with a key that never leaves the recorder. The server and the tests both drive it. Concurrency: a run's records are serialized by its gate, and the registry lock (taken only after a gate, never before) guards the stream table and the set of final runs.
  - `RecorderCore.__init__(self, directory: Path, signer: CheckpointSigner, *, head_every: int=50, durable: bool=True, extra_sinks: Sequence[CheckpointSink]=()) -> None` - Opens `records/` and `heads/` under the directory, reloads every stream it already holds and rebuilds the accumulators. `head_every` below 1 raises naming the value. `verify_records` makes the recorder parse each record, recompute its hash and refuse text that disagrees with what was announced; without it the text is stored as sent.
  - `RecorderCore.sink(self) -> FileCheckpointSink` - The file sink the heads are written to.
  - `RecorderCore.head_sink(self) -> CheckpointSink` - The same sink, as a `RecorderSource` provides it.
  - `RecorderCore.attestation_sink(self) -> CheckpointSink` - Where the recorder keeps its attestations (a file sink under its directory).
  - `RecorderCore._gate(self, run_id: str) -> threading.RLock` - The run's gate, one of 64 striped locks. Appends, seals and page reads of one run hold it; runs on different gates proceed in parallel.
  - `RecorderCore.is_final(self, run_id: str) -> bool` - Whether the host sealed the run as final; rebuilt from the attestations on restart.
  - `RecorderCore.entries(self, run_id: str, store: str) -> list[RecordedEntry]` - A copy of the records held for a run and ledger; an unknown ledger raises `RECORDER_STORE_UNKNOWN`. It walks the pages, so the whole stream comes back; `include_records=False` leaves the text out.
  - `RecorderCore.page(self, run_id: str, store: str, *, after: int=0, max_entries: int=1000, max_bytes: int | None=None, include_records: bool=True) -> tuple[list[RecordedEntry], int | None]` - One page of a stream, the entries after a sequence. The record text is read from the stream's file by the offset kept for each entry (memory holds hashes and times only). It stops at `max_entries` or when the encoded entries pass `max_bytes` (always returning at least one), and returns the sequence to resume after, or None at the end. A negative `after` or a limit below one is `RECORDER_REQUEST_INVALID`.
  - `RecorderCore._within_budget(entries, max_bytes, more) -> tuple[list[RecordedEntry], int | None]` *(static)* - Cuts a page at the byte budget and works out the resume point.
  - `RecorderCore.run_ids(self) -> list[str]` - The run ids it holds records for.
  - `RecorderCore.append(self, run_id: str, store: str, sequence: int, record_hash: str, previous_hash: str | None, record: str | None) -> dict[str, Any]` - Takes one record. A repeat of a held record is accepted as a duplicate; a different hash for a held sequence is `RECORDER_CONFLICT` (the local ledger was rewritten after sending) and is also written to `conflicts.jsonl`; a sequence beyond the next is `RECORDER_GAP`; a predecessor that is not the held hash is `RECORDER_CHAIN_BROKEN`; a non-hexadecimal hash is `RECORDER_HASH_INVALID`; with `verify_records` the text must be present (`RECORDER_RECORD_REQUIRED`) and agree with the announced run, sequence, predecessor and hash (`RECORDER_RECORD_INVALID` names which). Each accepted record is stamped with the recorder's own clock (`received_at_utc`) and keeps the time the record claims (`claimed_at_utc`); a sequence below 1 is `RECORDER_SEQUENCE_INVALID` naming the store, the run and the value.
  - `RecorderCore.seal(self, run_id: str) -> dict[str, MerkleTreeHead]` - Signs and publishes a tree head for each ledger the run has records in, and returns them.
  - `RecorderCore.attest(self, run_id: str, *, final: bool=False) -> tuple[dict[str, MerkleTreeHead], RunAttestation]` - Publishes signed tree heads for both streams and a signed attestation of what it holds, appends the attestation to its own sink and every extra sink, and with `final` remembers the run as closed.
  - `RecorderCore.attestation_lines(self, run_id: str) -> list[str]` - The run's attestations, oldest first.
  - `RecorderCore.status(self, run_id: str) -> dict[str, Any]` - Whether the run is final and, per ledger, how many records are held and when the first and last arrived.
  - `RecorderCore._check_record(self, run_id, store, sequence, record_hash, previous, record) -> str | None` - Parses the text as an audit entry or telemetry event, recomputes its hash and compares run, sequence, predecessor and hash; returns the time the record claims. Without `verify_records` it only reads the claimed time.
  - `RecorderCore._require_store(self, store: str) -> None` - Raises `RECORDER_STORE_UNKNOWN` for a ledger that is not `telemetry` or `audit`.
  - `RecorderCore._stream(self, run_id: str, store: str) -> _Stream` - The stream of a run and ledger, created on first use under `records/`.
  - `RecorderCore._persist(self, stream: _Stream, entry: RecordedEntry) -> None` - Appends the record's JSON line and, when durable, fsyncs it before the append is acknowledged; an `OSError` becomes `RECORDER_STORAGE_FAILED` naming the file, so a full disk answers the caller instead of dropping the connection.
  - `RecorderCore._note_conflict(self, run_id: str, store: str, sequence: int, held: str, offered: str) -> None` - Writes what was held and what was offered to `conflicts.jsonl` with an fsync.
  - `RecorderCore._publish(self, run_id: str, store: str, stream: _Stream) -> MerkleTreeHead` - Signs the accumulator's size and root with the recorder's key, appends the head to the heads sink and to any extra sink (a failure of an extra sink is logged).
  - `RecorderCore._load(self) -> None` - Rebuilds every stream from its JSONL file with `_read_records`.
  - `RecorderCore.runs(self, *, origin: str | None=None, after: str='', limit: int=MAX_PAGE_ENTRIES) -> tuple[list[RecordedRun], str | None]` - One page of the runs held, by id, and the id to go on after.
  - `RecorderCore._summary(self, run_id: str) -> RecordedRun` - What is held of one run and the origin its first record named.
- `_read_records(path: Path) -> list[RecordedEntry]` - Reads one stream file. An unterminated last line that is not a valid record is the half of a write a crash cut off: it is logged with its length and hash and discarded. A valid record without its newline is kept and the newline restored. A damaged line elsewhere, or a sequence that is not the previous one plus one, raises `RECORDER_RECORDS_CORRUPT` naming the file and line, so the recorder never starts on records it cannot vouch for. · *Called by:* `observability/recorder/core.py::RecorderCore._load`
- `_claimed_time(record: str | None) -> str | None` - The `occurred_at_utc` of a record's JSON, or None. · *Called by:* `observability/recorder/core.py::RecorderCore._check_record`
- `_line(entry: RecordedEntry) -> bytes` - An entry as its stored line; an entry without an origin is written as it was before origins existed.
---

### `observability/recorder/mirror.py` - feeding each persisted record to a recorder, and what happens when it cannot

*342 lines · depends on: `foundations/errors.py`, `foundations/logging.py`, `observability/audit_log.py`, `observability/recorder/client.py`, `observability/recorder/protocol.py`, `observability/telemetry_models.py`, `observability/telemetry_store.py`, `observability/transparency.py` · used by: `observability/recorder/__init__.py` · Part of the `observability/recorder/` package; the names here are re-exported by it.*

**Role in the workflow.** `RecorderMirror` is the listener attached to the audit and telemetry stores. It sends each record as it is persisted, and decides what a failure means: a required mirror raises and keeps refusing until `backfill`, an optional one logs and marks the ledger degraded.

**Where to look.** If records are not reaching the recorder, or a failure was swallowed, start here.

**Contents**

- **class `MirrorStats`** *(dataclass)* - What a mirror did: records sent, records that failed, the last error and the run and ledger pairs it stopped mirroring.
  - fields: `sent`, `failed`, `last_error`, `degraded`
- **class `RecorderMirror`** *(class)* - Copies each record to a recorder as the ledgers persist it, through the ledgers' append listeners. Synchronous by default (the record is acknowledged before the next step); `asynchronous=True` sends from a queue, which opens a window equal to what is queued unless `outbox=` names a local file: each record is then written and flushed there first, acknowledged once the recorder accepted it, and `recover()` resends what a crash or outage left unacknowledged. With `required=True` a synchronous failure raises into the run; otherwise it is logged, counted and the run and ledger stop being mirrored, because a recorder cannot take a record after a gap.
  - `RecorderMirror.__init__(self, client: RecorderClient, *, required: bool=False, include_records: bool=True, asynchronous: bool=False, queue_size: int=10000, outbox: Path | None=None, origin: str | None=None, retry_seconds: float=1.0) -> None` - Starts the sender thread in asynchronous mode; `outbox` makes delivery durable (`recover()`, `unacknowledged()`).
  - `RecorderMirror.attach(self, telemetry: TelemetryStore | None=None, audit: AuditTranscriptStore | None=None) -> None` - Registers the mirror on a telemetry store and an audit store.
  - `RecorderMirror.pending(self) -> int` - How many records are queued or being sent.
  - `RecorderMirror.flush(self, timeout_seconds: float=10.0) -> bool` - Waits until every queued record has been handled, including the one being sent, or the timeout passes, and says whether none is left.
  - `RecorderMirror.health(self) -> dict[str, object]` - One reading of delivery: `state` (ok, behind when records wait, degraded when a ledger is no longer mirrored), the sent, failed and queued counts, the unacknowledged outbox records, the degraded ledgers, the last error and whether delivery is durable.
  - `RecorderMirror.unacknowledged(self) -> int` - How many outbox records the recorder has not acknowledged.
  - `RecorderMirror.recover(self) -> dict[str, int]` - Resends every unacknowledged outbox record; returns `{"sent", "failed"}` and empties the outbox when none failed.
  - `RecorderMirror.backfill(self, telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str) -> dict[str, int]` - Sends every local record of a run to the recorder, in order (a record it already holds is accepted as a duplicate; one it holds differently is `RECORDER_CONFLICT`), then clears the run's degraded mark. For a run that began before the recorder was attached, or after the recorder was unreachable; call it when the run is idle.
  - `RecorderMirror._resend(telemetry: TelemetryStore | None, audit: AuditTranscriptStore | None, run_id: str) -> dict[str, int]` - Sends every record of a run again from the ledgers it was given; a record the recorder already holds counts as delivered.
  - `RecorderMirror._retry_in() -> float | None` - Seconds until the next attempt for the runs that fell behind, or None when none did.
  - `RecorderMirror._catch_up() -> None` - Resends every run that fell behind; a failed attempt doubles the wait, up to a minute, and a refusal by the recorder ends the attempts.
  - `RecorderMirror.finish(self, run_id: str, timeout_seconds: float=10.0) -> dict[str, MerkleTreeHead]` - Flushes and asks the recorder to seal the run's heads. `final=True` is the host's closing seal; a periodic checkpoint passes False.
  - `RecorderMirror.close(self) -> None` - Stops the sender and closes the client.
  - `RecorderMirror._on_event(self, event: TelemetryEvent) -> None` - Listener for a telemetry event.
  - `RecorderMirror._on_entry(self, entry: AuditLogEntry) -> None` - Listener for an audit entry.
  - `RecorderMirror._send(self, run_id: str, store: str, sequence: int, record_hash: str, previous: str | None, record: str | None) -> None` - Queues the record or delivers it at once; a full queue counts as a failure.
  - `RecorderMirror._deliver(self, item: tuple[str, str, int, str, str | None, str | None]) -> None` - Sends one record; a failure is noted, and raised only for a required synchronous mirror.
  - `RecorderMirror._note_failure(self, store: str, run_id: str, error: AgentSdkError) -> None` - Counts the failure, remembers the error and stops mirroring that run and ledger, with a warning that names them.
  - `RecorderMirror._drain(self) -> None` - The sender thread's loop.
  - `RecorderMirror._outbox_entries(self) -> list[tuple[int, tuple | None]]` - Reads the outbox: records and acknowledgements; a cut-off last line is ignored, damage elsewhere raises `RECORDER_OUTBOX_CORRUPT`.
  - `RecorderMirror._unacknowledged(self) -> list[tuple[int, tuple]]` - The outbox records no acknowledgement follows, oldest first.
  - `RecorderMirror._outbox_write(self, data: dict) -> None` - Appends one line to the outbox and syncs it to disk.
  - `RecorderMirror._acknowledge(self, ident: int | None) -> None` - Records that the recorder accepted an outbox record.
  - `RecorderMirror._compact_outbox(self) -> None` - Empties the outbox once nothing is waiting.
  - `RecorderMirror.is_degraded(self, run_id: str) -> bool` - Whether a run's records stopped being mirrored after a failure.
---

### `observability/recorder/models.py` - what the recorder holds and what a comparison with it concludes

*65 lines · depends on: `foundations/contracts.py`, `observability/run_checkpoints.py` · used by: `observability/recorder/__init__.py`, `observability/recorder/client.py`, `observability/recorder/compare.py`, `observability/recorder/core.py` · Part of the `observability/recorder/` package; the names here are re-exported by it.*

**Role in the workflow.** `RecordedEntry` is one record as the recorder keeps it (hash, predecessor, optional text, and the two times). `RecorderComparison` is the verdict of comparing a local ledger with that copy.

**Where to look.** If a stored record has the wrong fields, or a comparison verdict is wrong, start here and then `compare.py`.

**Contents**

- **class `RecordedEntry`** *(pydantic model; bases: StrictModel)* - One record as the recorder holds it: its sequence, its integrity hash, the hash of its predecessor and, when the mirror sends it, the record's full JSON, which is what lets a deleted record be read back.
  - fields: `sequence`, `hash`, `previous`, `record`
- **class `RecorderVerdict`** *(StrEnum)* - How a local ledger compares with the recorder's copy: `matches`, `advanced` (more local records than received), `truncated`, `diverged` (a record differs, was removed from the middle or was resealed), `no-record` and `recorder-unverified` (the recorder's own signed heads do not vouch for its copy).
- **class `RecorderComparison`** *(pydantic model; bases: StrictModel)* - The result for one ledger: the verdict, the counts on both sides, the first differing sequence, how many newest records were removed, how many differ, and a sentence.
  - fields: `store`, `verdict`, `recorded`, `local`, `first_difference`, `removed_tail`, `differing`, `detail`
  - `RecorderComparison.ok(self) -> bool` - True for `matches` and `advanced`.
- **class `RecorderSource`** *(Protocol)* - What `compare_with_recorder` needs of a recorder: its records for a run and ledger and a sink to read its signed heads from. Both `RecorderCore` and `RecorderClient` provide them.
  - `RecorderSource.entries(self, run_id: str, store: str) -> list[RecordedEntry]` - The recorder's records for one run and ledger, in sequence order.
  - `RecorderSource.head_sink(self) -> CheckpointSink` - A sink that reads the recorder's signed tree heads.
- **class `RecordedRun`** *(pydantic model; bases: StrictModel)* - One run a recorder holds: its origin, the count of each ledger's records and whether it was sealed as final.
---

### `observability/recorder/process.py` - starting a recorder as a separate process

*116 lines · depends on: `observability/ed25519.py`, `observability/recorder/client.py`, `observability/recorder/protocol.py` · used by: `observability/recorder/__init__.py` · Part of the `observability/recorder/` package; the names here are re-exported by it.*

**Role in the workflow.** `spawn_recorder` starts the recorder as a child process with fresh random tokens and returns how to reach it.

**Where to look.** If a spawned recorder does not come up, start here, then `cli.py`.

**Contents**

- **class `RecorderProcess`** *(dataclass)* - A recorder started as a separate operating-system process: its address, the two tokens, its public key and the process.
  - fields: `directory`, `host`, `port`, `append_token`, `read_token`, `public_key_hex`, `signer_id`, `process`
  - `RecorderProcess.client(self, *, with_read: bool=False, timeout_seconds: float=5.0) -> RecorderClient` - A client for it; with `with_read` it carries the read token.
  - `RecorderProcess.verifier(self) -> Ed25519Signer` - An Ed25519 verifier holding only the recorder's public key.
  - `RecorderProcess.alive(self) -> bool` - Whether the process is still running.
  - `RecorderProcess.stop(self) -> None` - Terminates the process, killing it if it does not stop in ten seconds.
- `spawn_recorder(directory: Path, *, head_every: int=50, durable: bool=True, startup_timeout_seconds: float=30.0) -> RecorderProcess` - Starts `python -m nailong_agent_sdk.observability.recorder` with fresh tokens passed in its environment, waits for its ready line (address, public key) and returns the handle; a recorder that does not report in time raises `RECORDER_START_FAILED` with the end of its stderr.
---

### `observability/recorder/protocol.py` - the recorder's wire protocol: version, limits and shared names

*43 lines · depends on: `foundations/errors.py` · used by: `observability/recorder/__init__.py`, `observability/recorder/cli.py`, `observability/recorder/client.py`, `observability/recorder/core.py`, `observability/recorder/mirror.py`, `observability/recorder/process.py`, `observability/recorder/server.py` · Part of the `observability/recorder/` package; the names here are re-exported by it.*

**Role in the workflow.** The protocol is versioned (`RECORDER_SCHEMA`); a client checks it on connect. Limits live here too: one request or reply line is at most `MAX_LINE_BYTES` (16 MiB), and a `read` reply is cut at `PAGE_BYTES` (4 MiB) or `MAX_PAGE_ENTRIES` entries.

**Where to look.** If client and server disagree about a name, a limit or a version, start here.

**Contents**

- `recorder_error(code: str, message: str) -> AgentSdkError` - An `AgentSdkError` with a code, a message and details.
- `scoped_append_token(secret: str, run_id: str) -> str` - HMAC-SHA-256 of the run id under the append secret. A server started with `scoped_append` accepts only this token for that run, so a leaked token opens one run and the secret itself opens none. · *Called by:* `observability/recorder/server.py::RecorderServer.dispatch`, `agent/evidence_profile/build.py::build_recorder`
---

### `observability/recorder/server.py` - the recorder's network face: connections, tokens, operations

*190 lines · depends on: `foundations/errors.py`, `foundations/logging.py`, `observability/recorder/core.py`, `observability/recorder/protocol.py` · used by: `observability/recorder/__init__.py`, `observability/recorder/cli.py` · Part of the `observability/recorder/` package; the names here are re-exported by it.*

**Role in the workflow.** `RecorderServer` accepts connections (one thread each), completes the TLS handshake on that thread, reads one JSON line per request, checks the token that applies to the operation and the run, and calls `RecorderCore`.

**Where to look.** If an operation is refused or answered wrongly over the wire, start here; if the rule behind it is wrong, go to `core.py`.

**Contents**

- **class `_Handler`** *(class)* - The per-connection handler: one JSON request per line, one JSON reply per line.
- `_Handler.handle(self) -> None` - Reads lines until the peer closes; a line above 1 MiB is refused and ends the connection.
- `_Handler.setup(self) -> None` - Completes the TLS handshake on the connection's own thread (so a slow client cannot stall accepting others) before the first request; a failed handshake closes the connection.
- `_Handler._send(self, payload: dict[str, Any]) -> None` - Writes one reply line.
- **class `RecorderServer`** *(class)* - A threaded loopback TCP server around a `RecorderCore`. Appending and sealing need the append token; reading records and heads needs a different read token. Nothing deletes or replaces a record.
  - `RecorderServer.__init__(self, core: RecorderCore, *, append_token: str, read_token: str, host: str='127.0.0.1', port: int=0) -> None` - Requires two different non-empty tokens, binds the address (port 0 picks a free one). `scoped_append` makes the append token a secret from which each run's token is derived (`scoped_append_token`), and `tls` wraps every connection in TLS, optionally requiring a client certificate.
  - `RecorderServer.port(self) -> int` - The port it is listening on.
  - `RecorderServer.dispatch(self, line: bytes) -> dict[str, Any]` - Checks the request and the token with a constant-time comparison and runs the operation; every failure is an `ok: false` reply with a code (`RECORDER_REQUEST_INVALID`, `RECORDER_OPERATION_UNKNOWN`, `RECORDER_TOKEN_REFUSED`, or the core's own). The operations are append, seal (with `final`), read, heads, ping, status and attestations; an append or seal in scoped mode needs the token for the run it names.
  - `RecorderServer._run(self, operation: str, request: dict[str, Any]) -> dict[str, Any]` - The operations: `ping`, `append`, `seal`, `read` (records) and `heads` (the signed head lines of a name).
- `_text_or_none(value: Any) -> str | None` - A request field as text, or None when it was not given.
---

### `observability/recorder/tls.py` - TLS contexts for the recorder's server and its clients

*36 lines · depends on: nothing in the package · used by: `observability/recorder/__init__.py`, `observability/recorder/cli.py` · Part of the `observability/recorder/` package; the names here are re-exported by it.*

**Role in the workflow.** Builds the `ssl` contexts: TLS 1.2 or later, the client certificate required when a client CA is given, and the host name verified on the client side.

**Where to look.** If a TLS connection is refused or too permissive, start here.

**Contents**

- `server_ssl_context(certificate_file: Path, key_file: Path, *, client_ca_file: Path | None=None) -> ssl.SSLContext` - TLS 1.2 or later; with a client CA, a client certificate signed by it is required. · *Called by:* `observability/recorder/cli.py::main`
- `client_ssl_context(ca_file: Path, *, certificate_file: Path | None=None, key_file: Path | None=None) -> ssl.SSLContext` - TLS 1.2 or later, the server certificate and its host name verified against the CA, optionally presenting a client certificate. · *Called by:* `agent/evidence_profile/build.py::build_recorder`
---

### `observability/run_checkpoints.py` - signed checkpoints of a run's chain heads, kept outside the run root

*706 lines · depends on: `foundations/contracts.py`, `foundations/errors.py`, `foundations/hashing.py`, `foundations/jcs.py`, `observability/audit_log.py`, `observability/ledger_state.py`, `observability/signed_records.py`, `observability/signers.py`, `observability/sinks.py`, `observability/telemetry_store.py`, `observability/terminal_link.py`, `observability/timestamp.py` · used by: `__init__.py`, `agent/evidence_profile/build.py`, `agent/evidence_profile/checks.py`, `agent/evidence_profile/profile.py`, `agent/retention.py`, `agent/run_checkpointer.py`, `agent/runtime.py`, `developer_tools/cli.py`, `developer_tools/diagnose.py`, `mcp/security.py`, `observability/attestation.py`, `observability/keyring.py`, `observability/recorder/client.py`, `observability/recorder/compare.py`, `observability/recorder/core.py`, `observability/recorder/models.py`, `observability/transparency.py`, `state/run_anchor.py`, `tools/artifact_anchor.py`, tests · re-exported at the package root: 16 name(s)*

**Role in the workflow.** Each run keeps two hash chains, telemetry events and audit entries. Each detects an edit in the middle, but the newest entries can be removed together, or both chains rewritten and resealed, because nothing outside the run root remembers how long they were. `export_run_head_checkpoint` verifies both chains, signs their sequence and head hash with a `CheckpointSigner` and appends the record to a `CheckpointSink` the operator keeps elsewhere; `verify_run_head_checkpoints` later reports a run that was truncated or rewritten. Retention's tombstone holds a pruned run's final heads, so a run that was pruned is `pruned`, not `truncated`, and a run id used again after a prune starts a new series. `nailong-agent-sdk-dev checkpoint-run` and `verify-checkpoints` do the same from the command line, and `AgentRuntimeServices(checkpointer=...)` takes a checkpoint when each task or node-agent run ends. At the end of a run `BaseAgent._terminate` makes its `agent.profile-completed` event record the audit head and appends a `terminal-link` audit entry that records that event's hash, so one checkpoint, or one intact store, vouches for the other.

**Contents**

- **class `CheckpointVerdict`** *(enum; bases: StrEnum)* - The outcome of checking a run against its checkpoints: `matches`, `advanced` (the run grew), `pruned` (retention removed it and its tombstone accounts for the checkpoint), `truncated`, `diverged` (rewritten), `chain-broken`, `signature-invalid`, `no-checkpoint` (none, or none that covers the run that exists now) and `unreadable`.
  - members: `MATCHES`, `ADVANCED`, `PRUNED`, `TRUNCATED`, `DIVERGED`, `CHAIN_BROKEN`, `SIGNATURE_INVALID`, `NO_CHECKPOINT`, `UNREADABLE`
- **class `RunHeadCheckpoint`** *(pydantic model; bases: StrictModel)* - One signed record: the run id, a label of the run root, the sequence and head hash of the telemetry chain, the sequence and head hash of the audit chain, the time, the signer id and the signature over the other fields' canonical JSON. `timestamp` holds the optional RFC 3161 token; it is left out of the signed message when absent, so unstamped records are unchanged. New checkpoints are `agent-sdk-run-head-checkpoint-v2` (JCS); v1 still verifies. · *Instantiated by:* `observability/run_checkpoints.py::_signed_from`
  - fields: `schema_version`, `run_id`, `run_root_label`, `telemetry_sequence`, `telemetry_head`, `audit_sequence`, `audit_head`, `created_at_utc`, `signer_id`, `signature`
  - `RunHeadCheckpoint.signed_message() -> bytes` - The canonical JSON of the record with the signature blanked, as bytes: the exact message signed and verified. · *Called by:* `observability/run_checkpoints.py::_assess`, `observability/run_checkpoints.py::_signed_from`
  - `RunHeadCheckpoint.content(self) -> dict[str, Any]` - The record as a trusted timestamp covers it; unset prefix digests are left out so a checkpoint made before they existed still verifies.
  - `RunHeadCheckpoint._without_empty_prefix(fields: dict[str, Any]) -> dict[str, Any]` *(staticmethod)* - Drops the prefix-digest fields that are None.
  - `RunHeadCheckpoint.has_prefix_digests(self) -> bool` *(property)* - Whether it carries the digests a later scan can resume from.
- **class `PrunedHeads`** *(pydantic model; bases: StrictModel)* - A pruned run's final heads as retention's tombstone recorded them: the run id, the last telemetry sequence and head, the audit entry count and head, the prune time, the tombstone's sequence and `authenticated`, True only when the lookup verified the tombstone's signature. `PrunedLookup` is a function from a run id to its tombstones' heads (`agent/retention.py::pruned_heads_lookup`). · *Instantiated by:* `agent/retention.py::pruned_heads_lookup.lookup`
  - fields: `run_id`, `telemetry_sequence`, `telemetry_head`, `audit_sequence`, `audit_head`, `pruned_at_utc`, `tombstone_sequence`
- **class `CheckpointVerification`** *(pydantic model; bases: StrictModel)* - The verdict, the number of checkpoints read, the checkpointed and current sequence of each chain `tombstone_signed` (for a `pruned` verdict: whether the tombstone's signature was verified; None otherwise) and a sentence naming what differs. · *Instantiated by:* `observability/run_checkpoints.py::_retired_verdict`, `observability/run_checkpoints.py::_tombstone_verdict`, `observability/run_checkpoints.py::_verdict`, `observability/run_checkpoints.py::verify_run_head_checkpoints`
  - fields: `verdict`, `checkpoints`, `checkpointed_telemetry_sequence`, `current_telemetry_sequence`, `checkpointed_audit_sequence`, `current_audit_sequence`, `detail`
  - `CheckpointVerification.ok() -> bool` *(property)* - Property: true for `matches`, `advanced` and `pruned`.
- **class `RunHeadReport`** *(pydantic model; bases: StrictModel)* - A checkpoint verification and a terminal-link verification together; `ok` is false when the checkpoints do not match or the link is broken (an absent link is not). · *Instantiated by:* `observability/run_checkpoints.py::check_run_heads`
  - fields: `verification`, `terminal_link`, `ok`
  - `RunHeadReport.ok() -> bool` *(property)* - Computed field: the checkpoint verdict is `matches`, `advanced` or `pruned` and the link is not broken.
- **class `_Assessment`** *(dataclass)* - What the checkpoints themselves say before the run is looked at: a refusal (ownership, signer, signature, ordering), the live checkpoints, the retired prefix that a tombstone accounts for, the tombstones found and a note when the tombstone log could not be read. · *Instantiated by:* `observability/run_checkpoints.py::_assess`, `observability/run_checkpoints.py::_refused`
  - fields: `refusal`, `live`, `retired`, `pruned`, `lookup_problem`
- `run_root_label_of(telemetry: TelemetryStore) -> str` - A 16-character digest of the run root's path as the telemetry store holds it, so a checkpoint says which root it covers without storing the path. · *Called by:* `observability/run_checkpoints.py::_signed_from`
- `build_run_head_checkpoint(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, signer: CheckpointSigner, *, now: datetime | None=None) -> RunHeadCheckpoint` - Scans both chains once and signs their heads. A broken chain raises `RUN_CHECKPOINT_CHAIN_BROKEN` naming the store and sequence, and a run with no events and no entries raises `RUN_CHECKPOINT_RUN_ABSENT`. · *No in-package callers (public API, entry point, or protocol hook).*
- `checkpoints_from_lines(lines: Sequence[str], label: str) -> list[RunHeadCheckpoint]` - Parses the lines a checkpoint sink returned; a line that is not a checkpoint raises `RUN_CHECKPOINT_UNREADABLE` naming the line and `label`.
- `read_checkpoints(path: Path) -> list[RunHeadCheckpoint]` - Reads a file's checkpoints in order; a line that is not a checkpoint of this schema raises `RUN_CHECKPOINT_UNREADABLE` naming the line. · *Called by:* `observability/run_checkpoints.py::_load`
- `export_run_head_checkpoint(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, signer: CheckpointSigner, destination: Path | CheckpointSink, *, now: datetim...` - Reads the run's existing checkpoints from the sink (a directory is wrapped in a `FileCheckpointSink`), scans both chains once, refuses when they no longer match (`RUN_CHECKPOINT_MISMATCH` naming the verdict: truncated, rewritten, broken, signed by another key or unreadable), and otherwise signs and appends the heads. A sink inside the run root raises `RUN_CHECKPOINT_INSIDE_RUN_ROOT`. `pruned_lookup` lets a run id that retention pruned start a fresh checkpoint series. With a `timestamper` the checkpoint is stamped by an RFC 3161 authority before it is signed, so the signature also covers the stamp. `verifier` verifies the existing checkpoints (a key ring after a rotation) and `trusted_roots` the stamps on them. · *Called by:* `agent/run_checkpointer.py::RunHeadCheckpointer.export`, `developer_tools/cli.py::_checkpoint_run`
- `_prefix_digests(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, state: RunState) -> dict[str, Any] | None` - The digests that bind a full verification to the stored text it verified; None when either ledger is empty or the audit offset is not known. · *Called by:* `observability/run_checkpoints.py::export_run_head_checkpoint`
- `trusted_prefix_checkpoint(run_id: str, source: Path | CheckpointSink | Sequence[RunHeadCheckpoint], signer: CheckpointSigner, *, pruned_lookup: PrunedLookup | None=None, trusted_roots: Sequence[Certificate] | None=None) -> RunHeadCheckpoint | None` - The newest checkpoint carrying prefix digests, or None unless every checkpoint of the run verifies. · *Called by:* `agent/evidence_profile/checks.py::EvidenceContext._resume_point`
- `verify_run_head_checkpoints(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, source: Path | CheckpointSink | Sequence[RunHeadCheckpoint], signer: Checkpoi...` - Checks ownership, signer and signature of every checkpoint, that the counts never shrink within one incarnation of the run, both chains, and the newest live checkpoint against the run: fewer events or entries than checkpointed is `truncated`, a different hash at the checkpointed position is `diverged`, more is `advanced`. A run that is gone is `pruned` when a tombstone no older than the checkpoint accounts for it, `truncated` otherwise (a tombstone log that could not be read is named). A file that cannot be read is a verdict, not an exception. With `trusted_roots` each stamped checkpoint's token and certificate chain are verified and the attested time, not the claimed one, selects the key (`max_skew_seconds`, default 600, bounds how far they may differ); without roots a stamp is counted but not believed. The result reports `stamped_checkpoints` and `verified_timestamps`. · *Called by:* `observability/run_checkpoints.py::check_run_heads`
- `check_run_heads(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, source: Path | CheckpointSink | Sequence[RunHeadCheckpoint], signer: Checkpoi...` - `verify_run_head_checkpoints` and `verify_terminal_link` as one `RunHeadReport`. · *Called by:* `agent/run_checkpointer.py::RunHeadCheckpointer.check`, `developer_tools/cli.py::_verify_checkpoints`
- `_parse(lines: Sequence[str], label: str) -> list[RunHeadCheckpoint]` - Parses record lines into checkpoints; a line of another schema or shape raises `RUN_CHECKPOINT_UNREADABLE` naming the line and its location. · *Called within this file by:* `observability/run_checkpoints.py::_load`, `observability/run_checkpoints.py::export_run_head_checkpoint`, `observability/run_checkpoints.py::read_checkpoints`
- `_load(source: Path | CheckpointSink | Sequence[RunHeadCheckpoint], run_id: str) -> list[RunHeadCheckpoint]` - Checkpoints from a file path, a sink or an already parsed list. · *Called within this file by:* `observability/run_checkpoints.py::verify_run_head_checkpoints`
- `_same_heads(checkpoint: RunHeadCheckpoint, pruned: PrunedHeads) -> bool` - True when a checkpoint's sequences and heads equal a tombstone's. · *Called by:* `observability/run_checkpoints.py::_assess`, `observability/run_checkpoints.py::_retired_verdict`
- `_assess(checkpoints: Sequence[RunHeadCheckpoint], run_id: str, signer: CheckpointSigner, pruned_lookup: PrunedLookup | None) -> _Assessment` - Walks the checkpoints: ownership, signer, signature, then (with a lookup) the newest checkpoint a tombstone equals retires every checkpoint up to it, and the counts must not shrink within the retired prefix or within the live suffix. · *Called by:* `observability/run_checkpoints.py::export_run_head_checkpoint`, `observability/run_checkpoints.py::verify_run_head_checkpoints`
- `_refused(verdict: CheckpointVerdict, detail: str) -> _Assessment` - An assessment that only carries a refusal. · *Called by:* `observability/run_checkpoints.py::_assess`
- `_inspect_for(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, assessment: _Assessment) -> _RunState` - `_inspect` for the sequences of the newest live checkpoint, or an empty state when the checkpoints were already refused. · *Called by:* `observability/run_checkpoints.py::export_run_head_checkpoint`, `observability/run_checkpoints.py::verify_run_head_checkpoints`
- `_signed_from(state: _RunState, telemetry: TelemetryStore, run_id: str, signer: CheckpointSigner, now: datetime | None) -> RunHeadCheckpoint` - Signs the scanned heads; a broken chain or a run with nothing recorded raises the specific error. · *Called by:* `observability/run_checkpoints.py::build_run_head_checkpoint`, `observability/run_checkpoints.py::export_run_head_checkpoint`
- `_verdict(run_id: str, checkpoints: Sequence[RunHeadCheckpoint], assessment: _Assessment, state: _RunState) -> CheckpointVerification` - The `CheckpointVerification` of the checkpoints against the scanned run, in order: refusal, broken chain, retired-only, tombstone for a missing run, shortfall, rewrite, match or advance. · *Called within this file by:* `observability/run_checkpoints.py::export_run_head_checkpoint`, `observability/run_checkpoints.py::verify_run_head_checkpoints`
- `_retired_verdict(run_id: str, assessment: _Assessment, summary: dict[str, Any], absent: bool) -> CheckpointVerification` - `pruned` when the run is gone and a tombstone holds the newest checkpoint's heads (the detail says whether its signature was verified), `no-checkpoint` when a run of that id exists again. · *Called by:* `observability/run_checkpoints.py::_verdict`
- `_tombstone_verdict(run_id: str, newest: RunHeadCheckpoint, stone: PrunedHeads, summary: dict[str, Any]) -> CheckpointVerification` - Compares a missing run's newest live checkpoint with its tombstone: shorter is `truncated`, equal length with another head is `diverged`, otherwise `pruned`, noting how far it grew beyond the checkpoint and whether the tombstone's signature was verified. · *Called by:* `observability/run_checkpoints.py::_verdict`
- `_unsigned_note(stone: PrunedHeads) -> str` - The sentence a `pruned` verdict ends with: that the tombstone's signature was verified, or that it was not checked so only the retention log's own word vouches for the deletion. · *Called within this file by:* `observability/run_checkpoints.py::_retired_verdict`, `observability/run_checkpoints.py::_tombstone_verdict`
- `_pruned_after(pruned: Sequence[PrunedHeads], created_at_utc: str) -> list[PrunedHeads]` - The tombstones whose prune time is not before a checkpoint's creation (an older tombstone cannot account for it). · *Called by:* `observability/run_checkpoints.py::_verdict`

**Algorithms & invariants.** A checkpoint is as independent as the place it is kept: someone who can rewrite the run root and the checkpoint store together, or who holds the key, can produce agreeing records, and one who can delete the newest checkpoints leaves an older, shorter one. The store is therefore kept on another volume or host and the key is not stored in the run root. A run that grew since its newest checkpoint is `advanced`, not a failure. The telemetry head is read from the event JSON, not the denormalized hash column. One export or verification scans each chain twice (its chain check, then one pass for the head and the wanted hash); a re-export used to scan each chain five times. A tombstone retires a checkpoint only when its final heads equal that checkpoint's exactly; a tombstone that is longer than the checkpoint says only that the run was not cut short before it was pruned, and the events between are gone. The `terminal-link` entry is its own audit record so that a small `max_payload_chars` cannot truncate it away.

*Module-level names:* `CHECKPOINT_SCHEMA`, `MIN_HMAC_KEY_BYTES`, `MAX_SIGNER_ID_CHARS`, `TERMINAL_TELEMETRY_EVENT`, `TERMINAL_AUDIT_EVENT`, `LEGACY_TERMINAL_AUDIT_EVENT`, `PrunedLookup`, `_REFUSES_APPEND`

- `_untrusted(index: int, checkpoint: RunHeadCheckpoint, check: SignatureCheck) -> str` - The sentence for a checkpoint that failed `check_signature`: an untrusted stamp or key, a signer other than the verifier, or a bad signature. · *Called by:* `observability/run_checkpoints.py::_assess`
---

### `observability/signed_records.py` - the one check every signed record goes through

*106 lines · depends on: `foundations/jcs.py`, `observability/signers.py`, `observability/timestamp.py` · used by: `agent/retention.py`, `observability/attestation.py`, `observability/run_checkpoints.py`, `observability/sinks.py`, `observability/terminal_link.py`, `observability/transparency.py`, `state/run_anchor.py`, `tools/artifact_anchor.py`, tests · not re-exported at the package root*

*Used by every module that verifies a signed record.*

**Role in the workflow.** A signed record is trusted only if three things hold: its stamp (when it carries one) verifies and supplies the time, the key it names is trusted at that time, and the signature is valid and made by that signer. `check_signature` does all three and says which failed; each caller keeps its own verdict names and sentences. A test fails if any module resolves a key without going through it, so a signed record cannot skip the check.

**Contents**

- `resolve_verifier(verifier: CheckpointSigner, signer_id: str, at_utc: str | None) -> tuple[CheckpointSigner | None, str | None]` - The verifier to use for a record that names a signer: the given one unchanged, or, for a verifier with a `resolve` method (a `KeyRingVerifier`), the key that signer id names if it was valid at that time, else None and a sentence. · *Called by:* `observability/run_checkpoints.py::_assess`, `observability/transparency.py::verify_tree_heads`, `agent/retention.py::tombstone_signature_problem`
- **class `SignedRecord`** *(protocol)* - What a record needs to be checked: `schema_version`, `signer_id`, `signature` and `signed_message()`. A record may also have a `timestamp`.
  - `SignedRecord.signed_message(self) -> bytes` - The bytes the signature covers.
- **class `KeyResolver`** *(protocol, runtime-checkable)* - A verifier that picks the key by the id a record names and the time it claims. `KeyRingVerifier` is the one implementation.
  - `KeyResolver.resolve(self, signer_id: str, at_utc: str | None) -> tuple[CheckpointSigner | None, str | None]` - The verify-only signer for that key, or None and a sentence.
- **class `SignatureFailure`** *(enum; bases: StrEnum)* - Which check failed: `untrusted-stamp`, `untrusted-key`, `wrong-signer` or `bad-signature`.
- **class `SignatureCheck`** *(dataclass)* - The outcome: the failure (None when it holds), a detail (the reason for an untrusted stamp or key, the verifier's signer id otherwise), the verifier that was used, whether the record was stamped and whether the stamp was verified.
  - `SignatureCheck.ok(self) -> bool` *(property)* - True when nothing failed.
- `check_signature(record: SignedRecord, verifier: CheckpointSigner, *, claimed_utc: str, content: dict[str, Any] | None=None, trusted_roots: Sequence[Certificate] | None=None, max_skew_seconds: float=600.0) -> SignatureCheck` - With `content` and a stamp on the record, checks the stamp first (`timestamp_problem`) and uses the time it attests as the signing time when roots are given. Then resolves the key for that time, requires the record's signer id to equal the key's, and verifies the signature. · *Called by:* `observability/run_checkpoints.py::_assess`, `observability/transparency.py::verify_tree_heads`, `observability/transparency.py::verify_extension`, `observability/transparency.py::verify_event_inclusion`, `observability/attestation.py::verify_attestations`, `agent/retention.py::tombstone_signature_problem`, `tools/artifact_anchor.py::verify_artifact_anchor`, `state/run_anchor.py::verify_run_anchor`
---

### `observability/signers.py` - what signs and verifies a record, and the shared-secret signer

*53 lines · depends on: nothing in the package · used by: `observability/run_checkpoints.py`, `observability/signed_records.py`, `observability/sinks.py`, `observability/terminal_link.py` · Re-exported by `observability/run_checkpoints.py`, which is where older imports find these names.*

**Role in the workflow.** `CheckpointSigner` is the interface every signature in the SDK goes through (checkpoints, tree heads, attestations, tombstones, anchors). `HmacSha256Signer` is the standard-library implementation; `Ed25519Signer` and `KeyRingVerifier` are the asymmetric ones. A bug in how a record is signed or verified starts in the signer; a bug in which key is trusted starts in `observability/signed_records.py` or `observability/keyring.py`.

**Contents**

- **class `CheckpointSigner`** *(Protocol; bases: Protocol)* - What a checkpoint needs of a signer: an identifier, `sign(message) -> signature` and `verify(message, signature) -> bool`. A host that wants an asymmetric signature or a time-stamp token implements it with its own key store; the SDK ships only the HMAC signer.
  - `CheckpointSigner.signer_id() -> str` *(property)* - Property: the signer's identifier, written into each checkpoint.
  - `CheckpointSigner.sign(message: bytes) -> str` - Returns the signature of a message as text.
  - `CheckpointSigner.verify(message: bytes, signature: str) -> bool` - True when the signature belongs to the message.
- **class `HmacSha256Signer`** *(class)* - HMAC-SHA256 from the standard library with a shared key of at least 32 bytes; the key is held privately and never appears in a repr. · *Instantiated by:* `developer_tools/cli.py::_checkpoint_signer`, `mcp/security.py::HttpServiceSettings.checkpointer`, `mcp/security.py::_parse_checkpoint`
  - `HmacSha256Signer.__init__(key: bytes | str, *, signer_id: str='hmac-sha256') -> None` - Raises `ValueError` for a key shorter than 32 bytes (naming the length it got) and for a blank or over-long `signer_id` (default `hmac-sha256`, naming the value).
  - `HmacSha256Signer.signer_id() -> str` *(property)* - Property: the identifier. · *Called within this file by:* `observability/signers.py::HmacSha256Signer.__init__`
  - `HmacSha256Signer.sign(message: bytes) -> str` - The hex HMAC of the message. · *Called within this file by:* `observability/signers.py::HmacSha256Signer.verify`
  - `HmacSha256Signer.verify(message: bytes, signature: str) -> bool` - Compares in constant time.
  - `HmacSha256Signer.__repr__() -> str` - Names the signer id only.
---

### `observability/sinks.py` - where signed records are kept outside the run root

*117 lines · depends on: `foundations/atomic_io.py`, `foundations/errors.py`, `foundations/hashing.py`, `foundations/identifiers.py`, `foundations/logging.py`, `foundations/text.py`, `observability/signed_records.py`, `observability/signers.py` · used by: `observability/run_checkpoints.py` · Re-exported by `observability/run_checkpoints.py`.*

**Role in the workflow.** A sink is an append-only place for signed records: a file under a directory the operator keeps elsewhere, a remote witness, or the recorder's own heads. `FileCheckpointSink` repairs a torn final line before it appends.

**Where to look.** If a checkpoint file is read or appended wrongly, start here.

**Contents**

- `checkpoint_path(destination: Path, run_id: str) -> Path` - `<destination>/<run id>.checkpoints.jsonl`, the run's file of checkpoints. · *Called by:* `developer_tools/cli.py::_verify_checkpoints`, `observability/sinks.py::FileCheckpointSink.append`, `observability/sinks.py::FileCheckpointSink.location`, `observability/sinks.py::FileCheckpointSink.read_all`
- **class `CheckpointSink`** *(Protocol; bases: Protocol)* - Where a run's signed records are kept: a location label, the records read back in order, an append and whether the sink stores them inside a given run root. A host that wants object storage or a ledger implements it; the SDK ships the file sink.
  - `CheckpointSink.location(run_id: str) -> str` - A label for where the run's records live (a path, a URL), used in messages.
  - `CheckpointSink.read_all(run_id: str) -> list[str]` - The run's records in the order they were appended, empty when there are none.
  - `CheckpointSink.append(run_id: str, record: str) -> None` - Appends one record durably.
  - `CheckpointSink.is_inside(root: Path) -> bool` - True when the sink writes under `root`; a remote store answers False.
- **class `FileCheckpointSink`** *(class)* - One append-only JSONL file per run under a directory the operator keeps elsewhere (`checkpoint_path`), appended under a lock with an fsync. It declares its `custody` as `local`. · *Instantiated by:* `mcp/security.py::HttpServiceSettings.checkpointer`, `observability/run_checkpoints.py::export_run_head_checkpoint`
  - `FileCheckpointSink.__init__(directory: Path) -> None` - Resolves the directory.
  - `FileCheckpointSink.directory() -> Path` *(property)* - Property: the resolved directory. · *Called within this file by:* `observability/sinks.py::FileCheckpointSink.__init__`
  - `FileCheckpointSink.location(run_id: str) -> str` - The run's file path.
  - `FileCheckpointSink.read_all(run_id: str) -> list[str]` - The lines of the run's file, none when it does not exist (blank lines are skipped when they are parsed); an `OSError` raises `RUN_CHECKPOINT_UNREADABLE` naming the path.
  - `FileCheckpointSink.append(run_id: str, record: str) -> None` - Appends one line under the file's lock (`RUN_CHECKPOINT_LOCK_TIMEOUT` when it cannot be taken) and fsyncs the file and its directory; an `OSError` becomes `RUN_CHECKPOINT_WRITE_FAILED` naming the path.
  - `FileCheckpointSink.is_inside(root: Path) -> bool` - True when the directory is the run root or below it.
  - `FileCheckpointSink.run_ids(self) -> list[str]` - The runs that have a run-head checkpoint file here, read from each file's first record; a tree-head file is skipped and an empty file is ignored.
- `anchored_run_ids(sink: CheckpointSink) -> list[str] | None` - The sink's run ids, or `None` when it is not a file sink and cannot list them.
- `sink_custody(sink: CheckpointSink) -> Custody` - Who holds a sink's records as its `custody` attribute declares: `local`, `remote`, or `unknown` when it says nothing. · *Called by:* `agent/evidence_profile/assurance.py::assurance_of`
- `read_lines(path: Path) -> list[str]` - The lines of a checkpoint file; an `OSError` raises `RUN_CHECKPOINT_UNREADABLE` naming the path. · *Called within this file by:* `observability/sinks.py::FileCheckpointSink.read_all`, `observability/run_checkpoints.py::read_checkpoints`
- `_run_named_by(path: Path) -> str | None` - The run a checkpoint file belongs to; `None` for a tree-head file, `RUN_CHECKPOINT_UNREADABLE` naming the path when the first record is not JSON or names neither a run nor a tree head.
- `_discard_unterminated_tail(path: Path) -> None` - Truncates a checkpoint file that ends in an unterminated record (a crash between the bytes of one append), syncs it and logs the number of bytes and their SHA-256. `FileCheckpointSink.read_all` already reads the file as ending before such a fragment; `append` discards it before writing the next record.
---

### `observability/terminal_link.py` - the cross-link between a run's last telemetry event and last audit entry

*124 lines · depends on: `foundations/contracts.py`, `observability/audit_log.py`, `observability/ledger_state.py`, `observability/signed_records.py`, `observability/signers.py`, `observability/telemetry_store.py` · used by: `observability/run_checkpoints.py` · Re-exported by `observability/run_checkpoints.py`.*

**Role in the workflow.** When a run ends, its final telemetry event records the audit ledger's length and head, and its final audit entry records the telemetry event's sequence and hash. `verify_terminal_link` checks both halves agree, which ties the two ledgers to each other.

**Where to look.** If the terminal link verdict (`linked`, `broken`, `absent`) is wrong, start here.

**Contents**

- **class `TerminalLinkState`** *(enum; bases: StrEnum)* - `linked`, `broken` or `absent` (no terminal pair, or one written before runs cross-linked their heads).
  - members: `LINKED`, `BROKEN`, `ABSENT`
- **class `TerminalLinkVerification`** *(pydantic model; bases: StrictModel)* - Whether a run's terminal telemetry event and its `terminal-link` audit entry commit to each other's heads, with the sentence that says what was compared. · *Instantiated by:* `observability/terminal_link.py::verify_terminal_link`
  - fields: `state`, `detail`
  - `TerminalLinkVerification.linked() -> bool` *(property)* - Property: true when the state is `linked`. · *Called by:* `developer_tools/attribute_failure.py::_linked`, `observability/otlp.py::build_run_payloads`, `observability/telemetry_helpers.py::first_chain_break`
- `verify_terminal_link(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str) -> TerminalLinkVerification` - Compares the run's last `agent.profile-completed` event with its last `terminal-link` audit entry (the older layout kept `telemetry_head` in `profile-completed`): the audit chain's entry at the event's recorded `audit_head.entries` must have the event's `head_hash`, and the entry's `telemetry_head` must be the event's sequence and hash. A pair with neither half is `absent`; only one half present, or a half that does not match, is `broken`. · *Called by:* `developer_tools/diagnose.py::_integrity`, `observability/run_checkpoints.py::check_run_heads`
- `_audit_hash_at(audit: AuditTranscriptStore, run_id: str, sequence: int) -> str | None` - The hash of the audit entry at a sequence, or None. · *Called by:* `observability/terminal_link.py::verify_terminal_link`
---

### `observability/timestamp.py` - RFC 3161 trusted timestamps for checkpoints and tree heads

*629 lines · depends on: `foundations/contracts.py`, `foundations/errors.py` · used by: `observability/run_checkpoints.py`, `observability/transparency.py`, `agent/run_checkpointer.py`, `agent/evidence_profile/build.py`, `agent/evidence_profile/profile.py` · not re-exported at the package root*

**Role in the workflow.** A record's own time is the writer's clock. A timestamp authority signs, under a certificate the verifier trusts, that a digest existed at a time, so a record cannot be backdated past the authority's attestation. A checkpoint or tree head is stamped before it is signed; the stamp covers its content without the signature and the stamp itself, and the signature then covers the stamp. It needs the optional `cryptography` package for verification.

**Contents**

- **class `TimestampToken`** *(pydantic model; bases: StrictModel)* - What a record stores: the authority's name, the SHA-256 digest it stamped, the DER token in base64 and the attested time.
- **class `TimestampAuthority`** *(protocol)* - `name` and `stamp(digest) -> bytes`, a DER `TimeStampResp`.
  - `TimestampAuthority.name(self) -> str` *(property)* - The authority's label in records.
  - `TimestampAuthority.stamp(self, digest: bytes) -> bytes` - Asks for a token over a SHA-256 digest.
- **class `VerifiedTimestamp`** *(dataclass)* - The attested time, serial number and signer subject.
- `digest_of(content, schema_message, schema) -> bytes` - SHA-256 of the record's canonical bytes without `signature` and `timestamp`.
- `stamp_content(content, schema, authority, schema_message) -> TimestampToken` - Stamps a record and checks the reply names the digest it was asked about; a reply that does not raises `TIMESTAMP_RESPONSE_INVALID`.
- `timestamp_problem(token, content, schema, schema_message, trusted_roots, claimed_utc, max_skew_seconds) -> tuple[datetime | None, str | None]` - Whether a stored stamp holds: the digest must still match the content, the token must verify, and with roots given the attested time must lie within `max_skew_seconds` (default 600) of the time the record claims. Returns the attested time (None when no roots were given, so nothing is believed) or a sentence naming the failure.
- **class `Rfc3161Authority`** *(class)* - A TSA over HTTP.
  - `Rfc3161Authority.__init__(self, url: str, *, timeout_seconds: float=10.0, name: str | None=None) -> None` - Refuses a URL that is not http(s) and a non-positive timeout.
  - `Rfc3161Authority.name(self) -> str` *(property)* - The label, the URL by default.
  - `Rfc3161Authority.stamp(self, digest: bytes) -> bytes` - POSTs a `TimeStampReq` with a random nonce (redirects are not followed). `TIMESTAMP_REQUEST_FAILED` names an HTTP status, `TIMESTAMP_UNREACHABLE` a network failure, `TIMESTAMP_NONCE_MISSING` and `TIMESTAMP_NONCE_MISMATCH` a reply that is not for this request.
- **class `_NoRedirect`** *(class; bases: HTTPRedirectHandler)* - Turns a redirect into an ordinary 3xx answer.
  - `_NoRedirect.redirect_request(self, *arguments: Any, **keywords: Any) -> None` - Returns None so the 3xx is raised, not followed.
- `_der(certificate: Any) -> bytes` - A certificate's DER bytes, the form certificates are compared in (a fingerprint needs a hash algorithm, which an Ed25519 certificate does not have).
- `_is_root(certificate: Any, roots: Sequence[Any]) -> bool` - True when the certificate's DER equals a supplied root's.
- `_weak_signature(certificate: Any) -> str | None` - `md5` or `sha1` when the certificate is signed with it, else None.
- `_issuer_problem(issuer: Any, intermediates_below: int, x509: Any) -> str | None` - Why a non-root certificate may not issue the one below it: no basicConstraints, not a CA, a path length limit that the chain exceeds, or a key usage without certificate signing. Without this a holder of any end-entity certificate under a trusted root could mint a timestamp-authority certificate.
- `_walk_chain(certificate, embedded, roots, moment, x509) -> None` - From the signer's certificate up: the time-stamping usage, validity at the attested time, no MD5 or SHA-1 signature, an issuer found among the embedded certificates and roots, `_issuer_problem` for each intermediate, ending at a supplied root within six links.
- `_find_issuer(certificate: Any, pool: Sequence[Any]) -> Any | None` - The first certificate in the pool that signed this one (name and signature).
- `_expect_nonce(reply: bytes, nonce: int, url: str) -> None` - Checks the reply carries the request's nonce.
- `_tlv(tag: int, content: bytes) -> bytes` - One DER element with its length.
- `_integer(value: int) -> bytes` - A DER INTEGER.
- `_oid(dotted: str) -> bytes` - A DER object identifier from its dotted form.
- `build_request(digest: bytes, nonce: int) -> bytes` - A DER `TimeStampReq`: version 1, a SHA-256 message imprint, the nonce and `certReq`.
- **class `_Node`** *(dataclass)* - One DER element: tag, content and raw bytes.
  - `_Node.children(self) -> list[_Node]` - The elements inside a constructed one.
- `read_one(data: bytes, offset: int=0) -> tuple[_Node, int]` - A small strict DER reader; a truncated or oversized length raises `TIMESTAMP_DER_INVALID` naming the byte.
- `read_all(data: bytes) -> list[_Node]` - Every element of a byte string.
- `_decode_oid(node: _Node) -> str` - An object identifier in dotted form.
- `_decode_int(node: _Node) -> int` - A signed INTEGER.
- **class `_TstInfo`** *(dataclass)* - The imprint algorithm and bytes, serial, generation time and nonce of a `TSTInfo`.
- `_tst_info(response: bytes) -> _TstInfo` - The `TSTInfo` of a reply.
- `_signed_data(response: bytes) -> tuple[list[_Node], _TstInfo, bytes]` - Walks `TimeStampResp` > `ContentInfo` > `SignedData` > `TSTInfo`; a status other than granted raises `TIMESTAMP_REFUSED` with the PKIStatus.
- `_read_signed_data(response: bytes) -> tuple[list[_Node], _TstInfo, bytes]` - The walk through a reply that `_signed_data` guards: a structural failure that is not one of its own checks is reported by `_signed_data` as `TIMESTAMP_DER_INVALID`, not as the `IndexError` or `ValueError` it started as.
- `_malformed_token_errors() -> tuple[type[Exception], ...]` - What the certificate and signature libraries raise on bytes that are not what they claim (`ValueError`, `UnsupportedAlgorithm`, `InvalidVersion` and the like); `parse_token` reports them as `TIMESTAMP_CERTIFICATE_INVALID`, so a damaged token fails the stamp instead of crashing verification. · *Called by:* `observability/timestamp.py::parse_token`
- `parse_token(response: bytes, digest: bytes, trusted_roots: Sequence[Any] | None=None) -> VerifiedTimestamp` - Checks the imprint equals the digest (`TIMESTAMP_IMPRINT_MISMATCH`); with roots, also the signature and certificate chain.
- `_check_signature(signed, econtent, info, roots) -> str` - Finds the signer's certificate, checks the `messageDigest` attribute is the hash of the `TSTInfo`, verifies the signature over the signed attributes (RSA PKCS#1 v1.5 or ECDSA) and then the certificate. `TIMESTAMP_SIGNATURE_INVALID` names which step failed.
- `_match_certificate(certificates, signer_id, x509) -> Any | None` - The embedded certificate named by issuer and serial, or by subject key identifier.
- `_check_certificate(certificate, embedded, roots, moment, x509) -> None` - Requires the time-stamping extended key usage, every certificate valid at the attested time, and a chain of at most six links to a supplied root (`TIMESTAMP_CERTIFICATE_INVALID` names the certificate).

**Algorithms & invariants.** There is no default trust store: the caller supplies the roots, so a timestamp from an authority nobody chose proves nothing. Certificate revocation (CRL, OCSP) is not checked. The attested time is the authority's, so it supersedes the writer's claimed time when a key's validity window is checked.

- `_x509() -> ModuleType` - The `cryptography.x509` module, imported on first use so the package works without the optional dependency. · *Called by:* `observability/timestamp.py::_check_signature`, `observability/timestamp.py::_match_certificate`, `observability/timestamp.py::_issuer_problem`, `observability/timestamp.py::_walk_chain`
---

### `observability/transparency.py` - signed Merkle tree heads over a run's ledgers, with inclusion and extension proofs

*506 lines · depends on: `foundations/contracts.py`, `foundations/errors.py`, `foundations/hashing.py`, `observability/audit_log.py`, `observability/merkle.py`, `observability/run_checkpoints.py`, `observability/telemetry_store.py` · used by: `agent/run_checkpointer.py` · not re-exported at the package root*

**Role in the workflow.** Signed Merkle tree heads over a run's telemetry and audit ledgers. A head fixes the size and root of the record hashes. Against it the ledger itself is checked for truncation, rewriting and resealing, and, from the proofs alone, a verifier checks that one record is in the log (`verify_event_inclusion`) or that a newer head extends an older one (`verify_extension`) without reading either log. `RunHeadCheckpointer(tree_heads=True)` publishes the heads with every checkpoint.

**Contents**

- `tree_head_name(run_id: str, store: str) -> str` - The sink name of one ledger's heads, `<run>.<store>.merkle`.
- **class `TreeHeadVerdict`** *(StrEnum)* - The outcome of checking a ledger against its signed Merkle heads: `matches`, `advanced` (records after the newest head, not yet covered), `truncated`, `forked` (two published heads disagree, or a proof that a head extends an earlier one fails), `diverged` (rewritten or resealed), `chain-broken`, `signature-invalid`, `misbound` (validly signed, but for another ledger name or another signer id than the one being checked), `no-head` and `unreadable`.
- **class `MerkleTreeHead`** *(pydantic model; bases: StrictModel)* - A signed statement that a ledger of `size` records had Merkle root `root` at `published_at_utc`, under `signer_id`. `timestamp` holds the optional token as for a checkpoint; new heads are `agent-sdk-merkle-tree-head-v2`.
  - fields: `schema_version`, `name`, `size`, `root`, `published_at_utc`, `signer_id`, `signature`
  - `MerkleTreeHead.content(self) -> dict[str, Any]` - The record as a trusted timestamp covers it, without the extension proof. The proof is not signed: it is checked against the signed roots of this head and of an earlier one, so a changed proof fails to verify.
  - `MerkleTreeHead.signed_message(self) -> bytes` - The canonical JSON of the head with an empty signature, what the signer signs.
- **class `TreeHeadVerification`** *(pydantic model; bases: StrictModel)* - A verdict with the number of heads read, the newest published size, the ledger's current size and a sentence saying what was found.
  - fields: `verdict`, `heads`, `published_size`, `current_size`, `detail`
  - `TreeHeadVerification.ok(self) -> bool` - True for `matches` and `advanced`.
- **class `ConsistencyProof`** *(pydantic model; bases: StrictModel)* - The sizes and the proof hashes (hex) that show a newer head extends an older one.
  - fields: `first_size`, `second_size`, `hashes`
- **class `InclusionProof`** *(pydantic model; bases: StrictModel)* - A record's index, the tree size and the audit path hashes (hex).
  - fields: `index`, `size`, `hashes`
- **class `ProofCheck`** *(pydantic model; bases: StrictModel)* - Whether a proof held and one sentence saying why or why not.
  - fields: `ok`, `detail`
- `leaf_data(record_hash: str) -> bytes` - A record's hex integrity hash as the leaf bytes; a non-hexadecimal hash raises naming it.
- `run_hashes(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str) -> dict[str, list[str]]` - The integrity hashes of a run's telemetry events and audit entries, in order.
- `publish_tree_head(hashes: Sequence[str], sink: CheckpointSink, name: str, signer: CheckpointSigner, *, now: datetime | None=None, timestamper: TimestampAuthority | None=None, trusted_roots: Sequence[Certificate] | None=None) -> MerkleTreeHead` - Accumulates the hashes, signs the size and root and appends the head to the sink. `timestamper` stamps the head before it is signed. Each head after the first carries a proof (`extension`) that it extends the last one published, so the heads alone show the log only grew.
- `_extension_from_last(sink: CheckpointSink, name: str, hashes: Sequence[str], size: int) -> ConsistencyProof | None` - The proof that a head of `size` records extends the last one published for the ledger, or None when there is no earlier head, it is not smaller, or the ledger holds fewer records than `size`. · *Called by:* `observability/transparency.py::publish_tree_head`
- `verify_head_history(sink: CheckpointSink, name: str, verifier: CheckpointSigner, *, trusted_roots: Sequence[Certificate] | None=None) -> ProofCheck` - Checks that the heads published for a ledger are one history that only grew, with no ledger: every head verifies and names this ledger, no two of one size have different roots, and each proof of extension verifies against the signed roots it joins. What remains checkable after retention removes the ledger. A head with no proof is not held against the log.
- `_fork_problem(heads: Sequence[MerkleTreeHead], verifier: CheckpointSigner) -> tuple[str, int] | None` - Why the published heads are not one history, or None. · *Called by:* `observability/transparency.py::verify_tree_heads`, `observability/transparency.py::verify_head_history`
- `_proven_extensions(heads: Sequence[MerkleTreeHead]) -> int` - How many heads carry a proof that joins an earlier published head. · *Called by:* `observability/transparency.py::verify_tree_heads`
- `publish_run_tree_heads(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, sink: CheckpointSink, signer: CheckpointSigner, *, now: datetime | None=None) -> dict[str, MerkleTreeHead]` - Publishes a head for the telemetry ledger and one for the audit ledger of a run; a ledger whose chain is broken is never signed (`TREE_HEAD_CHAIN_BROKEN`).
- `verify_tree_heads(hashes: Sequence[str], sink: CheckpointSink, name: str, verifier: CheckpointSigner) -> TreeHeadVerification` - Reads every head of a name, refuses an invalid signature and a head that names another ledger or signer (`misbound`), then checks each against the ledger: fewer records than a head is `truncated`, a different root for the same prefix is `diverged`. The newest head decides `matches` or `advanced`. `trusted_roots` and `max_skew_seconds` verify stamped heads as for checkpoints; the result reports `stamped_heads` and `verified_timestamps`. A head's signer is resolved through `resolve_verifier`, so a key ring applies.
- `verify_run_tree_heads(telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, sink: CheckpointSink, verifier: CheckpointSigner) -> dict[str, TreeHeadVerification]` - `verify_tree_heads` for both ledgers of a run; an otherwise passing ledger whose chain is broken becomes `chain-broken`.
- `prove_extension(hashes: Sequence[str], first_size: int, second_size: int | None=None) -> ConsistencyProof` - The consistency proof between two prefix sizes of a hash list (the whole list by default).
- `verify_extension(first: MerkleTreeHead, second: MerkleTreeHead, proof: ConsistencyProof, verifier: CheckpointSigner) -> ProofCheck` - Checks two signed heads and a proof without the log: both signatures, that both heads are of the same ledger name, the sizes the proof is for, then the RFC 9162 consistency check. Fails with a sentence naming a rewrite or fork.
- `prove_inclusion(hashes: Sequence[str], index: int, size: int | None=None) -> InclusionProof` - The inclusion proof of one record in a hash list.
- `verify_event_inclusion(record_hash: str, proof: InclusionProof, head: MerkleTreeHead, verifier: CheckpointSigner) -> ProofCheck` - Checks that one record hash is in the log a signed head covers, from the proof alone: the signature, the size and the audit path.
- `_binding_problem(head: MerkleTreeHead, name: str) -> str | None` - A phrase naming the ledger a head names when it differs from the one checked, or None (the signer is checked by `check_signature`). · *Called within this file by:* `observability/transparency.py::verify_tree_heads`
- `_verdict(kind: TreeHeadVerdict, detail: str) -> TreeHeadVerification` - A `TreeHeadVerification` from a verdict, a sentence and the counts.

**Algorithms & invariants.** The leaves are the ledgers' own integrity hashes, so a head adds no per-event storage. An attacker who edits an event and recomputes the chain changes every later hash, so the prefix root no longer equals a head published before the edit (`diverged`); one who cuts the newest records leaves fewer records than the head covers (`truncated`). Records written after the newest head are not covered until the next head is published, and a log cut back exactly to a head is indistinguishable from the log at that moment. A head fixes a size and a root; an inclusion proof is checked against the head's size, because the audit path alone does not bind it.
- `sign_tree_head(size: int, root: bytes, sink: CheckpointSink, name: str, signer: CheckpointSigner, *, now: datetime | None=None) -> MerkleTreeHead` - Signs a size and a root already computed (by an accumulator) and appends the head to the sink; `publish_tree_head` uses it after accumulating.

- `_head_refused(number: int, name: str, head: MerkleTreeHead, check: SignatureCheck, trusted_heads: int) -> TreeHeadVerification` - Maps a failed `check_signature` to the verdict: `signature-invalid` for an untrusted stamp or key or a bad signature, `misbound` for a validly signed head that names another signer. · *Called by:* `observability/transparency.py::verify_tree_heads`
---
### `observability/telemetry_helpers.py` - tiny constructors for timestamps and metric observations, and the shared hash-chain checker

*100 lines · depends on: `observability/telemetry_models.py` · used by: `agent/retention.py`, `observability/audit_log.py`, `observability/metrics.py`, `observability/telemetry_store.py` · re-exported at the package root: 1 name(s)*

**Role in the workflow.** Used by `metrics.py` so every observation is built the same way.

**Contents**

- `utc_now() -> str` - Current UTC time as an ISO-8601 string. · *Called by:* `agent/retention.py::RunRetention._prune_one`, `observability/telemetry_helpers.py::metric_observation`
- `first_chain_break(records: Iterable[Any], *, noun: str, previous_attribute: str, expected_hash: Callable[[Any], str], resume_from: tuple[int, str] | None = None, run_id: str | None = None, run_id_of: Callable[[Any], str] | None = None) -> ChainBreak | None` - Walks records in order and returns a `ChainBreak` for the first problem: an unreadable record, a stored hash that differs from the recomputed one (content altered), a record written for another run than `run_id` when that is given (`wrong-run`), or a previous-hash link that does not equal the preceding record's hash (a record removed, reordered or replaced); None if the chain is intact. Used by both the telemetry and audit stores. · *Called by:* `agent/retention.py::_load`, `observability/audit_log.py::_entries_chain_break`, `observability/telemetry_store.py::_events_chain_break`
- `_short(value: str | None) -> str` - First 12 characters of a hash, or `none`, for readable failure messages. · *Called within this file by:* `observability/telemetry_helpers.py::first_chain_break`
- `metric_observation(metric_id: str, run_id: str, *, unit: str, value: float | None, unavailable_reason: str | None=None, source_event_id: str | None=None, source_arti...` - Builds a `MetricObservation`; availability is AVAILABLE when a value is given and UNAVAILABLE otherwise (then `unavailable_reason` should explain why). · *Called by:* `observability/metrics.py::record_metric_unavailable`, `observability/metrics.py::record_metric_value`

---

### `observability/telemetry_models.py` - telemetry event, context, actor and metric contracts

*278 lines · depends on: `foundations/contracts.py`, `foundations/errors.py`, `foundations/text.py`, `observability/trace_context.py` · used by: `agent/base_agent/agent.py`, `agent/graph_agent_executor.py`, `agent/orchestrator/orchestrator.py`, `agent/retention.py`, `agent/runtime.py`, `agent/task_runner.py`, `agent/verification.py`, `developer_tools/diagnose.py` (+20 more) · re-exported at the package root: 13 name(s)*

**Role in the workflow.** The typed shapes persisted by `TelemetryStore`. They deliberately carry structured outcomes, timings, authority, links and hashes only; hidden reasoning is rejected at validation.

**Contents**

- **class `TelemetryAuthority`** *(enum; bases: StrEnum)* - Who produced the fact: deterministic code, model-mediated, human, tool or system. · *Instantiated by:* `agent/verification.py::AllOfVerificationGate._member_authority`, `agent/verification.py::VerificationDecision.__post_init__`, `agent/verification.py::_declared_problem`
  - members: `DETERMINISTIC`, `MODEL_MEDIATED`, `HUMAN`, `TOOL`, `SYSTEM`
- **class `TelemetrySeverity`** *(enum; bases: StrEnum)* - debug, info, warning or error.
  - members: `DEBUG`, `INFO`, `WARNING`, `ERROR`
- **class `MetricAvailability`** *(enum; bases: StrEnum)* - Whether a metric observation carries a value or is explicitly unavailable.
  - members: `AVAILABLE`, `UNAVAILABLE`
- `_is_stored_record(info: ValidationInfo) -> bool` - True when the validation context marks the record as read back from storage. · *Called by:* `observability/telemetry_models.py::TelemetryContext.span_ids_are_w3c_span_ids`, `observability/telemetry_models.py::TelemetryContext.trace_id_is_a_w3c_trace_id`
- **class `TelemetryActor`** *(pydantic model; bases: StrictModel)* - The emitter: a kind (for example `agent`), an identifier and an optional role. · *Instantiated by:* `base_agent/agent.py::BaseAgent._run.emit`, `base_agent/agent.py::BaseAgent._terminate`, `orchestrator/orchestrator.py::Orchestrator._emit`, `agent/runtime.py::AgentRuntimeServices._record_checkpoint_failure` (+7 more)
  - fields: `kind`, `identifier`, `role`
- **class `DecisionSource`** *(pydantic model; bases: StrictModel)* - Who made a decision and in what class: the authority class, an optional identifier and an optional `rule` naming the rule the decision was made under (each 1 to 128 well-formed characters). Passed to the calls that record an approval or a plan decision; without one the record names no decider. · *Instantiated by:* `agent/task_runner.py::<module>`, `mcp/authority.py::DecisionReceipt.source`
  - fields: `authority`, `identifier`
  - `DecisionSource.identifier_is_well_formed(value: str | None, info: ValidationInfo) -> str | None` *(classmethod)* - Rejects an identifier with control or unpaired-surrogate characters.
  - `DecisionSource.fields() -> dict[str, str]` - The `decision_authority` and, when named, `decided_by` fields recorded on the approval, the controller event and the telemetry payload.
- **class `TelemetryContext`** *(pydantic model; bases: StrictModel)* - Correlation ids for an event (project, experiment, cohort, run, attempt, controller, node, task, agent, trace/span, stage, environment); `run_id` is mandatory. `trace_id`, `span_id` and `parent_span_id` are W3C Trace Context ids when set, so they can go to an OpenTelemetry-compatible tool unchanged; `BaseAgent` fills them for every event of a run. · *Instantiated by:* `base_agent/agent.py::BaseAgent._run`, `base_agent/agent.py::BaseAgent._terminate`, `agent/graph_agent_executor.py::graph_node_telemetry_context`, `orchestrator/orchestrator.py::Orchestrator._emit` (+5 more)
  - fields: `project_id`, `experiment_id`, `cohort_id`, `run_id`, `attempt_id`, `controller_id`, `node_id`, `task_id`, `agent_id`, `trace_id`, `span_id`, `parent_span_id`, `stage`, `environment_id`
  - `TelemetryContext.identifiers_are_well_formed(value: str | None, info: ValidationInfo) -> str | None` *(validator, classmethod)* - Validator: every optional id (project, experiment, cohort, attempt, controller, node, task, agent, trace, span, parent span) and the stage and environment contain no unpaired surrogate, which UTF-8 cannot encode, naming the field, the code point and its index. Without it the value passed construction and failed only when the event was serialized, with an error that did not name the field. `run_id` is already refused by its length constraint. The check runs when a context is constructed or parsed, not per emitted event (about 0.4 microseconds per id set, against about 1.7 ms for an emit that writes to SQLite).
  - `TelemetryContext.trace_id_is_a_w3c_trace_id(value: str | None, info: ValidationInfo) -> str | None` *(validator, classmethod)* - Validator: `trace_id`, when set, is 32 lowercase hex characters and not all zeros; the error names the field and echoes at most 64 characters of the value. A context built with an id such as `trace-1` is refused; a record read back from the ledger (`TelemetryEvent.parse_stored`) is not checked, so a run written with a caller-chosen id before this rule existed stays readable and verifiable.
  - `TelemetryContext.span_ids_are_w3c_span_ids(value: str | None, info: ValidationInfo) -> str | None` *(validator, classmethod)* - Validator: `span_id` and `parent_span_id`, when set, are 16 lowercase hex characters and not all zeros, naming the field; skipped for a record read back from the ledger, as for `trace_id`.
- **class `TelemetryEvent`** *(pydantic model; bases: StrictModel)* - One ledger event: id, per-run sequence, type, UTC and monotonic times, context, actor, authority, status, severity, links, payload and its place in the hash chain. `schema_version` is `telemetry-event-v2` for new events (hash over RFC 8785 JCS bytes); v1 events still verify. · *Instantiated by:* `observability/telemetry_store.py::TelemetryStore.emit`
  - `TelemetryEvent.schema_is_known(cls, value: str) -> str` - Refuses a `schema_version` that is not `telemetry-event-v1` or `-v2`.
  - fields: `schema_version`, `event_id`, `sequence`, `event_type`, `occurred_at_utc`, `occurred_at_monotonic_ns`, `context`, `actor`, `authority`, `status`, `severity`, `links`, `payload`, `previous_event_hash`, `integrity_hash`
  - `TelemetryEvent.reject_hidden_reasoning(value: dict[str, Any]) -> dict[str, Any]` *(validator, classmethod)* - Validator: payload and links must not contain hidden-reasoning keys.
  - `TelemetryEvent.parse_stored(row: str) -> TelemetryEvent` *(classmethod)* - Parses one persisted event row with the validation context that skips the W3C id shape check, so the ledger's readers (`list_events`, `iter_events`, and through them reports, retention and `verify_run_chain`) never reject or flag as tampered an event that was written before ids were checked. Everything else is validated as for a new event. · *Called by:* `observability/telemetry_store.py::TelemetryStore.iter_events`, `observability/telemetry_store.py::TelemetryStore.list_events`
- **class `MetricDefinition`** *(pydantic model; bases: StrictModel)* - Catalogue entry: id, name, unit, direction, formula, optional numerator/denominator, aggregation, missing-data rule and source, and the OpenTelemetry-style instrument kind (`counter`, `up_down_counter`, `histogram` or `gauge`) a metrics exporter would use; None for definitions stored before the field existed. · *Instantiated by:* `observability/metric_definitions.py::_definition`
  - `MetricDefinition.bounds_are_finite_and_strictly_increasing(value: list[float] | None) -> list[float] | None` *(classmethod)* - Validates `histogram_bounds`: one to 64 finite values in strictly increasing order, each failure naming the rule.
  - fields: `metric_id`, `name`, `unit`, `direction`, `formula`, `numerator`, `denominator`, `aggregation`, `missing_data_rule`, `source_description`, `instrument`, `schema_version`
- **class `MetricObservation`** *(pydantic model; bases: StrictModel)* - One measured (or unavailable) value for a run with provenance (source event/artifact, parser version) and context. · *Instantiated by:* `observability/telemetry_helpers.py::metric_observation`
  - fields: `observation_id`, `metric_id`, `run_id`, `value`, `unit`, `availability`, `unavailable_reason`, `source_event_id`, `source_artifact_id`, `parser_version`, `context`, `observed_at_utc`
- **class `TelemetryRunSummary`** *(pydantic model; bases: StrictModel)* - Per-run roll-up for listings: event count, first/last time and counts by status and event type. · *Instantiated by:* `observability/telemetry_store.py::TelemetryStore.list_runs`
  - fields: `run_id`, `event_count`, `started_at`, `last_event_at`, `statuses`, `event_types`
- **class `TelemetryRunActivity`** *(pydantic model; bases: StrictModel)* - A run as retention sees it: event count, first and last event time, last sequence and whether it has an event of one of the terminal types asked for. · *Instantiated by:* `observability/telemetry_store.py::TelemetryStore.run_activity`
  - fields: `run_id`, `event_count`, `first_event_at`, `last_event_at`, `last_sequence`, `terminal`
- **class `TelemetryFootprint`** *(pydantic model; bases: StrictModel)* - What a run holds in the telemetry store: event and metric counts, the bytes of their JSON, the first and last event sequence and the head hash of the chain. · *Instantiated by:* `observability/telemetry_store.py::TelemetryStore._footprint`
  - fields: `run_id`, `event_count`, `metric_count`, `bytes`, `first_sequence`, `last_sequence`, `head_hash`
- **class `TelemetryMaintenance`** *(pydantic model; bases: StrictModel)* - The size of the telemetry database as SQLite reports it: database file bytes, `-wal` file bytes, page size, page count, free pages and the bytes a `VACUUM` could reclaim (free pages times page size). · *Instantiated by:* `observability/telemetry_store.py::TelemetryStore.maintenance_report`
  - fields: `database_bytes`, `wal_bytes`, `page_size`, `page_count`, `free_pages`, `reclaimable_bytes`
- **class `TelemetryVacuum`** *(pydantic model; bases: StrictModel)* - What one `VACUUM` did: the maintenance report before and after, the verdict of `PRAGMA integrity_check` and the bytes the database file shrank by. · *Instantiated by:* `observability/telemetry_store.py::TelemetryStore.vacuum`
  - fields: `before`, `after`, `integrity_check`, `reclaimed_bytes`
  - `TelemetryVacuum.clean() -> bool` *(property)* - Property: the integrity check answered `ok`.
- **class `ChainBreak`** *(pydantic model; bases: StrictModel)* - Where and why an integrity chain fails: the sequence number, a kind (content-hash-mismatch, previous-hash-mismatch, unreadable-entry or wrong-run) and a message naming both hashes. · *Instantiated by:* `observability/telemetry_helpers.py::first_chain_break`
  - fields: `sequence`, `kind`, `message`

*Module-level names:* `MAX_DECIDER_ID_CHARS`

---

### `observability/telemetry_store.py` - durable telemetry ledger: SQLite events with a per-run hash chain, plus metrics

*1026 lines · depends on: `foundations/atomic_io.py`, `foundations/errors.py`, `foundations/hashing.py`, `foundations/identifiers.py`, `foundations/run_fence.py`, `observability/telemetry_helpers.py`, `observability/telemetry_models.py` · used by: `agent/base_agent/agent.py`, `agent/orchestrator/orchestrator.py`, `agent/retention.py`, `agent/retention_inventory.py`, `agent/run_checkpointer.py`, `agent/runtime.py`, `developer_tools/cli.py`, `developer_tools/diagnose.py` (+12 more) · re-exported at the package root: 1 name(s)*

**Role in the workflow.** Every `BaseAgent` lifecycle event becomes an `agent.<type>` telemetry event; metrics are recorded beside them. The MCP telemetry tools and `developer_tools/inspect.py` page the events, verify the chain and build run reports from this store.

**Contents**

- **class `TelemetryStore`** *(class)* - Append-only SQLite store (`.agent-telemetry/telemetry.sqlite3`, WAL mode) holding events, metric observations and metric definitions. · *Instantiated by:* `orchestrator/orchestrator.py::Orchestrator.__init__`, `agent/retention.py::prune_run_root`, `agent/retention_inventory.py::_telemetry_items`, `agent/runtime.py::AgentRuntimeServices.open` (+7 more)
  - `TelemetryStore.__init__(root: Path, *, read_only: bool=False) -> None` - Creates the directory and one shared connection (guarded by an RLock), enables WAL and foreign keys, and creates the schema; the WAL switch and the schema creation retry for up to ten seconds while another process holds the database lock, so processes that open one run root together all start. With `read_only=True` it requires the database to exist (`FileNotFoundError` naming it), opens it with `mode=ro`, and creates no directory and runs no setup. A read-only store raises `RuntimeError` naming the store and the operation for `prune_run`. `max_payload_chars` (default 8 MiB, at least 256) bounds the payload and links of one event; a larger one keeps its short fields, lengths and digests plus a preview.
  - `TelemetryStore.close() -> None` - Closes the connection (needed before deleting the root on Windows).
  - `TelemetryStore.root() -> Path` *(property)* - Property: the `.agent-telemetry` directory. · *Called within this file by:* `observability/telemetry_store.py::TelemetryStore.__init__`
  - `TelemetryStore.fence() -> RunFence` *(property)* - Property: the `RunFence` of the run root; `append` and `record_metric` wait for it to lift and re-check it inside their transaction, and `vacuum` refuses while any run is fenced.
  - `TelemetryStore.database_path() -> Path` *(property)* - Property: the SQLite file path. · *No in-package callers (public API, entry point, or protocol hook).*
  - `TelemetryStore.emit(event_type: str, context: TelemetryContext, *, actor: TelemetryActor, authority: TelemetryAuthority, status: str, severity: TelemetrySeverity=Tele...` - Builds a `TelemetryEvent` with UTC and monotonic timestamps from the given context/actor/authority/payload and appends it.
  - `TelemetryStore.append(event: TelemetryEvent) -> TelemetryEvent` - In one `BEGIN IMMEDIATE` transaction: read the run's last (sequence, hash), assign the next sequence, redact payload and links, hash the event with its predecessor and insert it. It waits (up to the fence's wait) for the run's retention fence to lift and checks it again after taking the write lock, so an event is accepted wholly before a prune's fence or refused with `RUN_PRUNING`. · *Called within this file by:* `observability/telemetry_store.py::TelemetryStore.emit`, `observability/telemetry_store.py::TelemetryStore.list_runs` The database lock covers the insert and commit only; listeners run after it is released, inside the run's gate.
  - `TelemetryStore.build_event(event_type: str, context: TelemetryContext, *, actor: TelemetryActor, authority: TelemetryAuthority, status: str, severity: TelemetrySeverity=TelemetrySeverity.INFO, links: dict[str, Any] | None=None, payload: dict[str, Any] | None=None) -> TelemetryEvent` - An event stamped with the time now and not yet stored; `emit` is this followed by `append`.
  - `TelemetryStore.append_many(events: Sequence[TelemetryEvent]) -> list[TelemetryEvent]` - Appends events in the order given in one transaction, each run's chaining from its last stored event as `append` would, and returns them as stored. One commit covers the batch (all or none); a fenced run refuses all of it; listeners hear each after the commit. About 19 times the throughput of `append` on one machine.
  - `TelemetryStore._seal(self, event: TelemetryEvent, sequence: int, predecessor: str | None) -> TelemetryEvent` - The event with its sequence, predecessor, bounded and redacted payload and integrity hash.
  - `TelemetryStore._events_query(conditions: str, *, indexed: bool) -> str` *(staticmethod)* - The page query; a typed page names the index on the event type in the stored text, which the planner otherwise passes over for the sequence index. Falls back to no index when the database has none.
  - `TelemetryStore._reject_unreadable(connection: sqlite3.Connection, run_id: str) -> None` *(staticmethod)* - Raises as reading a malformed event would if the run holds one. The index on the event type tolerates malformed text so a damaged row cannot stop a ledger being opened or written; a typed query that used it would then skip that row silently, so this first asks a partial index that holds only unreadable rows (empty on a sound ledger).
  - `TelemetryStore.record_metric(observation: MetricObservation) -> MetricObservation` - Validates availability rules (available needs a value, unavailable needs a reason) and inserts the observation. The run's retention fence is honoured exactly as in `append`. · *Called by:* `mcp/telemetry_tools.py::register_telemetry_tools.record_metric_observation`, `observability/metrics.py::record_metric_unavailable`, `observability/metrics.py::record_metric_value`
  - `TelemetryStore.register_metric_definition(definition: MetricDefinition) -> MetricDefinition` - Upserts a metric definition by id.
  - `TelemetryStore._next_metric_link(connection: sqlite3.Connection, observation: MetricObservation) -> tuple[int, str | None, str | None]` - The sequence, predecessor hash and definition digest a new observation takes. · *Called by:* `observability/telemetry_store.py::TelemetryStore.record_metric`
  - `TelemetryStore.metric_chain_rows(self, run_id: str) -> tuple[list[MetricRow], int]` - A run's chained observations in sequence order and how many have no chain fields.
  - `TelemetryStore.metric_commits(self, run_id: str) -> list[tuple[int, str]]` - Every (count, head) the ledger committed for a run, in order.
  - `TelemetryStore.changed_metric_definitions(self, run_id: str) -> list[str]` - Metrics whose definition now differs from the one an observation was recorded under.
  - `TelemetryStore._run_context(self, run_id: str) -> TelemetryContext` - The context of the run's latest event, so a store-written event carries the run's trace ids.
  - `TelemetryStore.verify_metrics(self, run_id: str) -> MetricChainVerification` - The verdict on a run's metric chain.
  - `TelemetryStore.commit_metrics(self, run_id: str) -> TelemetryEvent | None` - Writes the head of a run's metric chain to the ledger as `metrics.committed`, once per head; returns the event or None.
  - `TelemetryStore._migrate_metric_chain(connection: sqlite3.Connection) -> None` - Adds the chain columns to a database made before them and the unique index; two processes doing it at once are tolerated. · *Called by:* `observability/telemetry_store.py::TelemetryStore._initialize`
  - `TelemetryStore.list_metric_definitions() -> list[MetricDefinition]` - All definitions ordered by id. · *Called within this file by:* `observability/telemetry_store.py::TelemetryStore.create_run_report`
  - `TelemetryStore.list_events(run_id: str, *, limit: int=250, after_sequence: int=0, through_sequence: int | None=None, event_types: Collection[str] | None=None) -> list[Teleme...` - One page (1 to 1,000) of a run's events after a sequence and optionally through a boundary; an unreadable row raises when the page is built. `event_types` keeps only those types, read from the stored event JSON rather than the denormalized column, so a forged column cannot hide an event; paging with `after_sequence` still counts sequences, not matches. · *Called by:* `mcp/telemetry_tools.py::register_telemetry_tools.get_telemetry_events`, `observability/terminal_link.py::verify_terminal_link` The payload is stored once, inside the event; the older `payload_json` column holds `{}`.
  - `TelemetryStore._event_rows(run_id: str, *, limit: int, after_sequence: int, through_sequence: int | None, event_types: Collection[str] | None=None) -> list[str]` - The raw `event_json` of one page of a run's events after a sequence and through an optional boundary, in sequence order; validates the page size (1 to 1,000). The one query behind `list_events` and `iter_events`. `event_types` adds `json_extract(event_json, '$.event_type') IN (...)`. · *Called by:* `observability/telemetry_store.py::TelemetryStore.iter_events`, `observability/telemetry_store.py::TelemetryStore.list_events`
    - `TelemetryStore._event_rows.conditions(expression: str) -> tuple[str, tuple[object, ...]]` - The type and prefix conditions of a page query written over an expression for the event type, and their values.
    - `TelemetryStore._event_rows.values(bound: tuple[object, ...]) -> tuple[object, ...]` - The values of a page query: the run, the sequence bounds, the condition values and the limit.
  - `TelemetryStore.run_ids_for_trace(trace_id: str) -> list[str]` - The runs that recorded at least one event under a trace id, ordered by run id. It scans the events table with `json_extract`, so it is meant for exports and inspection, not for the write path. · *Called by:* `developer_tools/cli.py::_export_otlp`
  - `TelemetryStore.run_snapshot_sequence(run_id: str) -> int` - Highest sequence for a run; the boundary for verification and reports. · *Called by:* `observability/telemetry_store.py::TelemetryStore.chain_break`, `observability/telemetry_store.py::TelemetryStore.create_run_report`, `observability/telemetry_store.py::TelemetryStore.iter_events`
  - `TelemetryStore.iter_events(run_id: str, *, page_size: int=1000, through_sequence: int | None=None, after_sequence: int=0, event_types: Collection[str] | None=None) -> Iterat...` - Streams a run's events from `after_sequence` through a fixed boundary: one page of raw rows (default 1,000) at a time, each row parsed only when it is yielded, so an unreadable row raises at its own sequence after the events before it have been delivered. `event_types` filters as in `list_events`. · *Called by:* `base_agent/agent.py::BaseAgent._terminate`, `developer_tools/attribute_failure.py::_root_decision`, `developer_tools/diagnose.py::_root_failure`, `developer_tools/diagnose.py::diagnose_open` (+7 more)
  - `TelemetryStore.list_metrics(run_id: str) -> list[MetricObservation]` - All metric observations for a run ordered by observation time. · *Called by:* `developer_tools/inspect.py::inspect_run`, `mcp/telemetry_tools.py::register_telemetry_tools.get_telemetry_metrics`, `observability/otlp.py::build_run_payloads`, `observability/telemetry_store.py::TelemetryStore.create_run_report`
  - `TelemetryStore.run_activity(*, terminal_event_types: Collection[str]=()) -> list[TelemetryRunActivity]` - Every run's `TelemetryRunActivity`, least recently active first, derived from the hashed event JSON like `list_runs`; `terminal_event_types` names the event types that make a run terminal (retention passes `agent.terminated`; a run keeps the flag when events follow). · *Called by:* `agent/retention.py::RunRetention._pass`, `agent/retention_inventory.py::_telemetry_items`
  - `TelemetryStore.quiesce(run_id: str) -> None` - Takes the write lock with `BEGIN IMMEDIATE` and commits an empty transaction, so a write already inside its transaction has committed or rolled back before retention reads the footprint; raises `RuntimeError` on a read-only store.
  - `TelemetryStore.maintenance_report() -> TelemetryMaintenance` - Reads the page size, page count and free-page count with PRAGMAs and the sizes of the database and its `-wal` file; `reclaimable_bytes` is the free pages times the page size, the space a `VACUUM` could return. Writes nothing. · *Called by:* `developer_tools/cli.py::_vacuum_telemetry`, `observability/telemetry_store.py::TelemetryStore.vacuum`
  - `TelemetryStore.vacuum() -> TelemetryVacuum` - Rewrites the database file to release freed pages. It refuses (`TELEMETRY_VACUUM_REFUSED`) while any run is fenced and when the free disk space beside the database is under the database plus WAL size; otherwise it checkpoints the WAL, runs `VACUUM`, checkpoints again and runs `PRAGMA integrity_check`, returning the reports before and after, the verdict and the bytes reclaimed. A SQLite error raises `TELEMETRY_VACUUM_FAILED`. Retention never calls it; the `vacuum-telemetry` developer command does, with `--apply`. · *Called by:* `developer_tools/cli.py::_parser`, `developer_tools/cli.py::_vacuum_telemetry`
  - `TelemetryStore.footprint(run_id: str) -> TelemetryFootprint` - A `TelemetryFootprint` of one run; a run with no events has zero counts and no head hash. · *Called within this file by:* `observability/telemetry_store.py::TelemetryStore.prune_run`
  - `TelemetryStore.prune_run(run_id: str, *, dry_run: bool=False, expected_last_sequence: int | None=None) -> TelemetryFootprint` - In one `BEGIN IMMEDIATE` transaction measures the run and, unless `dry_run`, deletes its events and metric observations. When `expected_last_sequence` is given and the run is at another sequence now, nothing is deleted and `AgentSdkError` `TELEMETRY_RUN_CHANGED` names the run and both sequences, so a run that received an event after it was examined survives. Raises `RuntimeError` on a read-only store. SQLite keeps the freed pages for later events, so the file does not shrink without a `VACUUM`. `maintenance_report` shows what a vacuum could reclaim and `vacuum` returns it.
  - `TelemetryStore._footprint(connection: sqlite3.Connection, run_id: str) -> TelemetryFootprint` - The footprint queries on an open connection: counts and sizes from `events` and `metric_observations` and the head hash of the highest sequence. · *Called by:* `observability/telemetry_store.py::TelemetryStore.footprint`, `observability/telemetry_store.py::TelemetryStore.prune_run`
  - `TelemetryStore._require_writable(operation: str) -> None` - Raises `RuntimeError` naming the database and the operation when the store was opened read-only. · *Called within this file by:* `observability/telemetry_store.py::TelemetryStore.prune_run`, `observability/telemetry_store.py::TelemetryStore.quiesce`, `observability/telemetry_store.py::TelemetryStore.vacuum`
  - `TelemetryStore.list_runs(*, limit: int=100) -> list[TelemetryRunSummary]` - The most recently active runs with event counts, time span and status/type histograms, all derived from each event's hashed `event_json` (`json_extract`) rather than from the denormalized columns, so a forged column cannot change what is reported. · *Called by:* `mcp/telemetry_tools.py::register_telemetry_tools.list_telemetry_runs`
  - `TelemetryStore.verify_run_chain(run_id: str) -> bool` - True if `chain_break` finds nothing through the run's current boundary. · *No in-package callers (public API, entry point, or protocol hook).*
  - `TelemetryStore.run_ids_for_event(self, event_type: str) -> list[str]` - The runs that recorded at least one event of a type, ordered by id. · *Called by:* `developer_tools/agent_handoffs.py::recorded_handoffs`
  - `TelemetryStore.chain_break(run_id: str) -> ChainBreak | None` - Checks the run's chain through its current boundary and returns a `ChainBreak` naming the first bad sequence and why, or None. · *Called within this file by:* `observability/telemetry_store.py::TelemetryStore.verify_run_chain`
  - `TelemetryStore.verified_prefix(self, run_id: str) -> tuple[int, str] | None` - The sequence and hash this process last verified for a run, or None.
  - `TelemetryStore.read_prefix(run_id: str, through_sequence: int, *, keep_marks: bool=False) -> tuple[str, list[tuple[int, str, str]]]` - The digest of the stored text of events 1 to `through_sequence` without parsing them, and with `keep_marks` each event's sequence, hash and time as the text states them.
  - `TelemetryStore.chain_break_from(run_id: str, authenticated: tuple[int, str], observe: Callable[[TelemetryEvent], None] | None=None) -> ChainBreak | None` - Checks the chain after a prefix the caller has already authenticated; the first later event must link to its hash.
  - `TelemetryStore.hash_at(self, run_id: str, sequence: int) -> str | None` - The stored integrity hash of one event, read without parsing the rest of the run.
  - `TelemetryStore._prefix_problem(self, run_id: str, resume: tuple[int, str], boundary: int) -> ChainBreak | None` - A break when the ledger no longer holds the event verified earlier or holds fewer events than were verified. · *Called by:* `observability/telemetry_store.py::TelemetryStore.chain_break`
  - `TelemetryStore._verify_events(events: Iterable[TelemetryEvent]) -> bool` *(staticmethod)* - True if `_events_chain_break` finds no break in a stream of events. · *No in-package callers (public API, entry point, or protocol hook).*
  - `TelemetryStore.create_run_report(run_id: str, *, include_event_hashes: bool=False) -> dict[str, Any]` - Writes `reports/<file_safe_name(run)>.run-report.json` (schema `run-report-v2`): counts by status and type, watchdog interventions, all metrics, per-metric summaries by registered aggregation, chain validity (with the failure when broken), the number of events verified (those before the first break) and `evidence_head_hash`, the hash of the last verified event, which commits to every earlier one. The events are read once, one at a time, through the chain check and the counters, so memory does not grow with the run; an event that cannot be read is reported as the integrity failure at its sequence. With `include_event_hashes=True` the report also lists every event hash. Covers the whole run, not a page. · *Called by:* `agent/retention.py::RunRetention._prune_one`, `mcp/telemetry_tools.py::register_telemetry_tools.create_telemetry_report`
  - `TelemetryStore._initialize() -> None` - Creates the events, metric_observations and metric_definitions tables and their indexes if absent. · *Called by:* `observability/telemetry_store.py::TelemetryStore.__init__`
  - `TelemetryStore._gate_for(self, run_id: str) -> threading.RLock` - The run's gate, one of 64 striped locks, held from sequence assignment through listener notification so a run's records reach listeners in order.
- `_normalized_event_types(event_types: Collection[str] | None) -> list[str] | None` - The distinct event types as a sorted list, or None for no filter. A bare string, an empty collection, a blank name and more than `MAX_EVENT_TYPE_FILTER` (64) names each raise `ValueError` saying what to pass instead. · *Called by:* `observability/telemetry_store.py::TelemetryStore._event_rows`
- `_retry_when_locked(operation: Callable[[], T]) -> T` - Runs an operation again, with a doubling delay (5 ms up to 100 ms), for up to ten seconds while SQLite reports the database as locked; any other error, or the deadline, raises. · *Called by:* `observability/telemetry_store.py::TelemetryStore.__init__`
- `event_hash(event: TelemetryEvent) -> str` - The hash an event's `schema_version` calls for over its content with the hash blanked. · *Called by:* `observability/telemetry_store.py::TelemetryStore.append`, `observability/telemetry_store.py::_events_chain_break`
- `_remembering(last: list[TelemetryEvent], stream: Iterable[TelemetryEvent]) -> Iterator[TelemetryEvent]` - Passes events through and keeps the last one, so a verification knows where it stopped. · *Called by:* `observability/telemetry_store.py::TelemetryStore.chain_break`
- `_after_prefix(prefix: str) -> str` - The smallest text above every text that starts with the prefix, for a range query. · *Called by:* `observability/telemetry_store.py::TelemetryStore._event_rows`
- `_row_of(event: TelemetryEvent) -> tuple[object, ...]` - The values of an event's database row. · *Called by:* `observability/telemetry_store.py::TelemetryStore.append_many`
- `_observing(observe: Callable[[TelemetryEvent], None], stream: Iterator[TelemetryEvent]) -> Iterator[TelemetryEvent]` - Passes each event through after calling `observe` on it. · *Called by:* `observability/telemetry_store.py::TelemetryStore.chain_break`
- `_events_chain_break(events: Iterable[TelemetryEvent], resume_from: tuple[int, str] | None = None, run_id: str | None = None) -> ChainBreak | None` - Runs the shared chain checker over telemetry events (previous-hash field `previous_event_hash`, hash recomputed with `integrity_hash` blanked), and with `run_id` also checks that each event names that run. · *Called by:* `observability/telemetry_store.py::TelemetryStore._verify_events`, `observability/telemetry_store.py::TelemetryStore.chain_break`, `observability/telemetry_store.py::TelemetryStore.create_run_report`
- **class `_EventTally`** *(dataclass)* - Counters filled while the events stream past the chain check: the number of events, counts by status and event type, watchdog interventions, the last two event hashes and, on request, every hash. · *Instantiated by:* `observability/telemetry_store.py::TelemetryStore.create_run_report`
  - fields: `keep_hashes`, `count`, `statuses`, `event_types`, `watchdog_interventions`, `event_hashes`, `last_hash`, `hash_before_last`
  - `_EventTally.watch(events: Iterable[TelemetryEvent]) -> Iterator[TelemetryEvent]` - Yields each event unchanged after counting it, so the chain check and the counters share one pass. · *Called by:* `observability/telemetry_store.py::TelemetryStore.create_run_report`
  - `_EventTally.verified_prefix(failure: ChainBreak | None) -> tuple[int, str | None]` - Called right after the chain check stops: the number of events before the failure and the hash of the last of them (all of them when there is no failure or the failing entry could not be read; none of the failing one otherwise). · *Called by:* `observability/telemetry_store.py::TelemetryStore.create_run_report`
- `_count(values: Iterable[str]) -> dict[str, int]` - Counts occurrences of each string into a dict. · *Called by:* `observability/telemetry_store.py::TelemetryStore.create_run_report`
- `_summarize_metrics(observations: Iterable[MetricObservation], definitions: Iterable[MetricDefinition]) -> dict[str, dict[str, Any]]` - Groups observations by metric and aggregates available values (sum, mean, min, max, last) according to the registered definition; unregistered metrics and missing data yield None rather than zero. · *Called by:* `observability/telemetry_store.py::TelemetryStore.create_run_report`
- `_atomic_write(target: Path, content: bytes) -> None` - Writes bytes to a unique temporary file and `replace_atomic`s it. · *Called within this file by:* `observability/telemetry_store.py::TelemetryStore.create_run_report`

**Algorithms & invariants.** Integrity hash = SHA-256 of the event's canonical JSON with `integrity_hash` blank, which includes `previous_event_hash`; `UNIQUE(run_id, sequence)` prevents two writers from claiming the same slot. All writes serialize on one connection, and each append commits (one fsync under SQLite's default synchronous mode). A run that retention is pruning is fenced: `append` and `record_metric` wait for the fence to lift and re-check it inside their `BEGIN IMMEDIATE` transaction, and `quiesce` lets retention drain a write already in flight. `vacuum` is the only operation that shrinks the file and it is never part of a retention pass.

*Module-level names:* `MAX_EVENT_TYPE_FILTER`
  - `TelemetryStore.add_append_listener(self, listener: AppendListener, *, required: bool=False) -> None` - Registers a callback run, inside the store lock, after each event is committed; see `AppendListeners`.
  - `TelemetryStore.remove_append_listener(self, listener: AppendListener) -> None` - Unregisters a callback.

---

### `observability/trace_context.py` - W3C Trace Context ids, the traceparent header and the process resource

*181 lines · depends on: `foundations/hashing.py`, `foundations/version.py` · used by: `agent/base_agent/agent.py`, `agent/graph_agent_executor.py`, `agent/openai_compatible/transport.py`, `agent/orchestrator/orchestrator.py`, `agent/task_runner.py`, `developer_tools/cli.py`, `integrations/langgraph.py`, `mcp/agent_tools.py` (+5 more) · not re-exported at the package root*

**Role in the workflow.** Gives the SDK's telemetry and profile records the trace, span and resource vocabulary that OpenTelemetry-compatible tools read, without depending on any of them. A run has one trace id and every profiled phase a span id; the header form lets a caller continue its own trace into a run (`TaskRunOptions.traceparent`) and lets an endpoint that opts in receive the model turn's span (`OpenAICompatibleEndpoint.propagate_trace_context`). A graph run has no span of its own in any agent's profile, so its trace and root span ids are derived from the run id rather than generated.

**Contents**

- **class `TraceParent`** *(dataclass)* - A parsed `traceparent`: the trace id, the id of the span that was current on the sender (the receiver's parent span) and the sampled flag. · *Instantiated by:* `observability/trace_context.py::parse_traceparent`
  - fields: `trace_id`, `parent_span_id`, `sampled`
- `new_trace_id() -> str` - A random 128-bit trace id as 32 lowercase hex characters; the all-zero value, which W3C reserves as invalid, is never returned. · *Called by:* `agent/task_runner.py::AgentTaskRunner.run`, `observability/profiler.py::AgentRunProfiler.begin_run`
- `new_span_id() -> str` - A random 64-bit span id as 16 lowercase hex characters, never all zeros. · *Called by:* `observability/profiler.py::AgentRunProfiler.start_span`
- `derive_trace_id(*parts: str) -> str` - A trace id computed from its parts: 32 hex characters of a SHA-256 digest over the namespace `trace` and the parts, never all zeros. The same parts give the same id in any process, so nothing has to be stored to continue a trace. · *Called by:* `observability/trace_context.py::graph_run_trace_id`
- `derive_span_id(*parts: str) -> str` - A span id computed the same way (namespace `span`, 16 hex characters), so a trace id and a span id derived from the same parts are unrelated values. · *Called by:* `observability/trace_context.py::graph_run_span_id`
- `graph_run_trace_id(run_id: str) -> str` - The trace of a graph run: `derive_trace_id("graph-run", run_id)`. Agent nodes, the controller and the orchestration of one run all use it. · *Called by:* `agent/graph_agent_executor.py::graph_node_telemetry_context`, `orchestrator/orchestrator.py::Orchestrator._emit`, `developer_tools/cli.py::_export_otlp`, `integrations/langgraph.py::LangGraphSdkNode.__call__` (+2 more)
- `graph_run_span_id(run_id: str) -> str` - The id of the graph run's own span (`invoke_workflow`), which parents the agent runs of its nodes and is the span id of the controller's events. · *Called by:* `agent/graph_agent_executor.py::graph_node_telemetry_context`, `observability/otlp.py::_graph_run_span`, `state/controller_runtime.py::ControllerRuntime._emit`
- `_derived_id(kind: str, width: int, parts: tuple[str, ...]) -> str` - Digest of `[kind, *parts]`, cut to the width, with an all-zero result replaced by the smallest valid id. Memoised (4,096 entries), so a graph run's events pay the digest once. · *Called by:* `observability/trace_context.py::derive_span_id`, `observability/trace_context.py::derive_trace_id`
- `is_trace_id(value: object) -> bool` - True for exactly 32 lowercase hex characters that are not all zeros; False for anything else, including a value that is not a string. · *Called by:* `observability/trace_context.py::parse_traceparent`, `observability/trace_context.py::require_trace_id`
- `is_span_id(value: object) -> bool` - True for exactly 16 lowercase hex characters that are not all zeros; False for anything else, including a value that is not a string. · *Called by:* `observability/trace_context.py::parse_traceparent`, `observability/trace_context.py::require_span_id`
- `require_trace_id(value: str, field: str) -> str` - Returns the value, or raises `ValueError` naming the field and echoing at most 64 characters of the offending value. · *Called by:* `observability/profiler.py::AgentRunProfiler.begin_run`, `observability/telemetry_models.py::TelemetryContext.trace_id_is_a_w3c_trace_id`, `observability/trace_context.py::format_traceparent`
- `require_span_id(value: str, field: str) -> str` - Returns the value, or raises `ValueError` naming the field and echoing at most 64 characters of the offending value. · *Called by:* `observability/profiler.py::AgentRunProfiler.begin_run`, `observability/telemetry_models.py::TelemetryContext.span_ids_are_w3c_span_ids`, `observability/trace_context.py::format_traceparent`
- `format_traceparent(trace_id: str, span_id: str, *, sampled: bool=True) -> str` - Builds the `00-<trace id>-<span id>-<flags>` header value, flags `01` when sampled and `00` otherwise; ids that are not well formed raise `ValueError` naming `trace_id` or `span_id`. · *Called by:* `base_agent/agent.py::BaseAgent._trace_parent_for`, `observability/trace_context.py::inject_traceparent`
- `parse_traceparent(value: str) -> TraceParent` - Strict parser for a header value: at least four hyphen-separated fields; the version is two lowercase hex characters and `ff` is refused; version `00` must have exactly four fields, a later version may append fields that are ignored; the trace and parent ids must be well formed and not all zeros; the flags are two hex characters and bit 0 is the sampled flag. Every failure names the part that is wrong and echoes at most 64 characters of it. · *Called by:* `agent/task_runner.py::AgentTaskRunner.run`, `agent/task_runner.py::TaskRunOptions.traceparent_is_a_w3c_header_value`, `observability/trace_context.py::extract_traceparent`
- `inject_traceparent(carrier: MutableMapping[str, str], trace_id: str, span_id: str, *, sampled: bool=True) -> None` - Writes the header value into a mutable carrier (an HTTP header dictionary or a message envelope) under `traceparent`. · *No in-package callers (public API, entry point, or protocol hook).*
- `extract_traceparent(carrier: Mapping[str, str]) -> TraceParent | None` - Reads the header from a carrier, matching the key case-insensitively; returns None when it is missing or malformed, so a bad header that arrives from outside never fails a run. · *Called by:* `mcp/agent_tools.py::_inbound_traceparent`
- `_process_resource() -> tuple[tuple[str, str], ...]` - The process's resource attributes, computed once and cached: `service.name` (the `OTEL_SERVICE_NAME` environment variable, else `nailong-agent-sdk`), `service.instance.id` (a UUID4 generated once per process) and `telemetry.sdk.name`, `.language` and `.version`. · *Called by:* `observability/trace_context.py::resource_attributes`
- `resource_attributes() -> dict[str, str]` - A new dictionary of the cached process resource, safe for the caller to modify. · *Called by:* `base_agent/agent.py::BaseAgent._terminate`, `observability/otlp.py::build_run_payloads`
- `_shown(value: object) -> str` - Representation of a value cut to 64 characters, so an oversized header cannot flood an error message. · *Called by:* `observability/trace_context.py::parse_traceparent`, `observability/trace_context.py::require_span_id`, `observability/trace_context.py::require_trace_id`

**Algorithms & invariants.** Nothing here imports OpenTelemetry: the formats are the W3C Trace Context ones, so the `trace_id`, `span_id` and `parent_span_id` of `TelemetryContext`, `AgentRunProfile` and the `agent.profile-completed` payload can be passed to an OTLP exporter unchanged. A trace id is 32 lowercase hex characters and a span id 16, neither all zeros; `TelemetryContext` refuses anything else, naming the field. Measured on the development machine, `new_span_id` takes about 0.2 microseconds, `format_traceparent` about 0.9 and `parse_traceparent` about 1.8; a run formats one header per model turn and per tool call, and builds the process resource once. The SDK records every run, so the header it sends is always sampled (`01`), whatever flags arrived on the one that started the run; the incoming flag is parsed and reported, not propagated. `tracestate` is neither read nor sent. Derived ids make a run's trace survive a crash, a resume and another process with nothing persisted: executing the same run again continues the same trace. Only the graph-run trace and span are derived; every agent run's own root span id is random, so a node that runs twice after a crash appears as two spans in the trace, never as a duplicate id.

### `observability/witness.py` - an append-only remote witness for checkpoints

*265 lines · depends on: `foundations/errors.py` · used by: tests, `benchmarks/trust/overhead_merkle.py` · not re-exported at the package root*

**Role in the workflow.** A remote place for checkpoints that the writer cannot rewrite. `HttpWitnessSink` is a `CheckpointSink` whose append token can add records but not read, replace or delete them; the verifier reads with a second token. `WitnessServer` is a reference implementation of the protocol used by the tests; a deployment points the sink at its own append-only service.

**Contents**

- **class `_NoRedirect`** *(class; bases: urllib HTTPRedirectHandler)* - Turns every HTTP redirect into an ordinary 3xx answer. · *Instantiated by:* `observability/witness.py` (the module's opener)
  - `_NoRedirect.redirect_request(self, *arguments: Any, **keywords: Any) -> None` - Returns None, so urllib raises the 3xx as an `HTTPError` instead of re-sending the request, which would have turned a POST into a GET that a landing page answers with 200 and forwarded the bearer token to the new address.
- **class `HttpWitnessSink`** *(class)* - A `CheckpointSink` that appends to a remote witness over HTTP with a bearer token that can add records but not read, change or delete them; reading needs a second token held by the verifier.
  - `HttpWitnessSink.__init__(self, base_url: str, *, append_token: str, read_token: str | None=None, timeout_seconds: float=10.0, allow_insecure_http: bool=False) -> None` - Refuses a URL that is not http(s), plain http unless it is a loopback address and `allow_insecure_http` is set, a missing append token and a non-positive timeout, each naming the value.
  - `HttpWitnessSink.location(self, run_id: str) -> str` - The record URL of one run id.
  - `HttpWitnessSink.append(self, run_id: str, record: str) -> None` - POSTs the record; any status but 200 or 201, a redirect included (redirects are never followed), raises `WITNESS_WRITE_FAILED` with the URL, status and the start of the body.
  - `HttpWitnessSink.read_all(self, run_id: str) -> list[str]` - GETs the records with the read token. Without one it raises `WITNESS_READ_TOKEN_MISSING`; 404 is an empty list; another status raises `WITNESS_READ_FAILED`; a body that is not a list of strings raises `WITNESS_RESPONSE_INVALID`.
  - `HttpWitnessSink.is_inside(self, root: Path) -> bool` - Always False: a remote witness is never inside the run root.
  - `HttpWitnessSink._call(self, method: str, url: str, token: str, body: bytes | None) -> tuple[int, str]` - One HTTP call through an opener that follows no redirect; an HTTP error returns its status and body, a network failure raises `WITNESS_UNREACHABLE` with the URL.
- **class `WitnessServer`** *(class)* - A reference witness on the standard library: POST adds a record under the append token, GET lists them under the read token, and PUT, PATCH and DELETE are refused with 405. Records can be persisted to a directory with an fsync per record and are reloaded on start. It is a reference for the protocol and tests, not a hardened service.
  - `WitnessServer.__init__(self, *, append_token: str, read_token: str, directory: Path | None=None, host: str='127.0.0.1', port: int=0) -> None` - Requires two different non-empty tokens, loads any persisted records and binds the port (0 picks a free one).
  - `WitnessServer.url(self) -> str` - The base URL the server listens on.
  - `WitnessServer.start(self) -> None` - Serves on a daemon thread.
  - `WitnessServer.stop(self) -> None` - Stops serving and joins the thread.
  - `WitnessServer.records(self, run_id: str) -> list[str]` - A copy of the records held for a run id.
  - `WitnessServer._store(self, run_id: str, record: str) -> None` - Appends a record in memory and, with a directory, to the run's JSONL file with an fsync.
  - `WitnessServer._handler(self) -> type[BaseHTTPRequestHandler]` - Builds the request handler class bound to this server.
- **class `WitnessServer._handler.Handler`** *(class)* - Routes `/v1/records/<run id>`.
  - `WitnessServer._handler.Handler.log_message(self, format: str, *args) -> None` - Silences the access log.
  - `WitnessServer._handler.Handler._reply(self, status: int, payload: dict[str, Any]) -> None` - Writes a JSON reply with its status.
  - `WitnessServer._handler.Handler._run_id(self) -> str | None` - The run id in the path, or None for any other path.
  - `WitnessServer._handler.Handler._authorised(self, token: str) -> bool` - Constant-time comparison of the bearer token with the one required.
  - `WitnessServer._handler.Handler._body(self) -> bytes | None` - Reads the request body (every method does, so a reply never leaves unread bytes that reset the connection) or returns None for a body above the limit.
  - `WitnessServer._handler.Handler.do_POST(self) -> None` - Appends a `{record}` body under the append token: 413 for an oversize body, 404 for an unknown path, 403 for a wrong token, 400 for a body that is not a non-empty string record, 201 when stored.
  - `WitnessServer._handler.Handler.do_GET(self) -> None` - Lists a run's records under the read token; 404 when there are none.
  - `WitnessServer._handler.Handler._refuse(self) -> None` - Answers PUT, PATCH and DELETE with 405: the witness is append-only.

**Algorithms & invariants.** The protocol is two calls on `/v1/records/<run id>`: POST `{record}` with the append token and GET with the read token; nothing else is accepted. The security of the arrangement is that the process holding the append token cannot change what it already wrote, and that the verifier can read what the writer cannot. The sink refuses plain http except to a loopback address. The reference server is not hardened (no TLS, no rate limits).

---
