# Changelog

All notable changes are listed here. The project has not published a release yet; everything is
under "Unreleased" until the first tag.

## Unreleased

### CLI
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
- `BaseAgent` and the starter `Agent` can return an unknown-tool call to the model as an error
  (`recover_from_unknown_tools`).
- Refusals can carry a reason to the model (`Refusal`).

### Project
- CI runs lint, types, SDK and CLI tests on Linux and Windows, a bubblewrap sandbox job, a Docker
  sandbox job and a wheel build.
- Added `SECURITY.md`, `CONTRIBUTING.md` and this file.
