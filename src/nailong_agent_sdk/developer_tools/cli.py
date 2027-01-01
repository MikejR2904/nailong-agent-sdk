# Copyright (c) 2026 David Michael Indraputra

"""Command-line interface for Agent SDK developer workflows; only ``prune-runs --apply`` writes."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import os
import sqlite3
import sys
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import yaml

from ..agent.evidence_profile import EvidenceProfile, EvidenceSettings, triage
from ..agent.model_replay import load_recorded_run, measure_fidelity
from ..agent.retention import (
    RetentionPolicy,
    export_tombstone_anchor,
    prune_run_root,
    pruned_heads_lookup,
    verify_tombstone_anchor,
)
from ..agent.retention_inventory import DEFAULT_MAX_ITEMS, inventory_run_root
from ..agent.verifier_calibration import (
    CalibrationOutcome,
    CalibrationRegistry,
    CalibrationRequirements,
    GoldItem,
    VerifierOutcome,
    calibrate_verifier,
    calibration_problems,
    fit_panel,
)
from ..foundations.errors import AgentSdkError
from ..foundations.suffix_search import SuffixStrategy
from ..observability.audit_log import AuditTranscriptStore
from ..observability.cosigning import CosigningWitness, cosign_run, verify_cosignatures
from ..observability.ed25519 import Ed25519Signer
from ..observability.keyring import KeyRing
from ..observability.otlp import (
    SIGNALS,
    OtlpExportLedger,
    OtlpHttpExporter,
    OtlpSignal,
    export_runs,
    preview_export,
)
from ..observability.otlp_evidence import export_evidence
from ..observability.run_checkpoints import (
    HmacSha256Signer,
    check_run_heads,
    checkpoint_path,
    export_run_head_checkpoint,
)
from ..observability.sinks import FileCheckpointSink
from ..observability.telemetry_store import TelemetryStore
from ..observability.trace_context import graph_run_trace_id
from ..observability.transparency import STORES, run_hashes, tree_head_name
from ..state.run_state_store import RunStateStore
from ..tools.approval_canary import (
    DEFAULT_BUCKET_EDGES,
    attention_report,
    canary_outcomes,
)
from ..tools.approval_plan import ApprovalPlan, render_plan, rendered_sha256
from ..tools.artifacts import ArtifactStore
from ..tools.delegation_receipts import DelegationReceipt, verify_chain
from ..tools.policy import SideEffectClass
from ..tools.requirement_support import load_frozen_catalog
from .assumption_audit import (
    ModelExtractor,
    PanelCandidate,
    RuleExtractor,
    audit_run,
    estimate_families,
    proposals_from_audit,
    rework_plan,
)
from .assumption_bench import BenchSpec, TaskResult, build_tasks, score_bench
from .assumption_extractors import ReasoningCueExtractor, StructuralExtractor
from .attribute_defect import attribute_defect, content_check
from .attribute_failure import attribute_failure
from .attribute_result import attribute_result_defect, result_check
from .attribute_root_cause import attribute_root_cause, text_checks
from .catalog import build_public_api_catalog, write_public_api_catalog
from .decision_origin import decision_origin
from .decision_sampling import sample_decision
from .decision_trace import verify_decisions
from .diagnose import diagnose_run
from .inspect import inspect_run, verify_project_evidence
from .matcher_calibration import (
    LabelledPair,
    MatcherCalibration,
    calibrate_matcher,
    pairs_from_bench,
)
from .model_record import verify_model_record
from .prov_export import check_prov, export_prov
from .quality import RuffUnavailableError, check_source_quality
from .reasoning_layout import reasoning_layout
from .reasoning_retention import ReasoningRetentionPolicy, prune_reasoning
from .reasoning_trace import locate_text, show_reasoning
from .replay_repair import ReplayPlan, assess_replay_repair, turn_of_call
from .requirement_trace import ApprovedAssumption, verify_requirements
from .state_repair import StateGate, assess_state_repairs
from .trace_artifacts import DEFAULT_MAX_DEPTH as DEFAULT_TRACE_DEPTH
from .trace_artifacts import trace_artifact, verify_traceability
from .trace_impact import DEFAULT_MAX_RUNS, trace_impact
from .trail import TrailPrediction, judge_trace, load_annotation, load_trace, run_trace, score_trail
from .validate import supported_contract_types, validate_contract_file

EXIT_OK = 0
EXIT_NEGATIVE_VERDICT = 1
EXIT_USAGE = 2
EXIT_OPERATIONAL_ERROR = 3
_OPERATIONAL_ERRORS = (
    OSError,
    ValueError,
    yaml.YAMLError,
    sqlite3.Error,
    RuffUnavailableError,
    AgentSdkError,
)


def main(argv: list[str] | None = None) -> int:
    """Run one deterministic developer command and return a process status."""

    parser = _parser()
    arguments = parser.parse_args(argv)
    commands: dict[str, Callable[[], object]] = {
        "catalog": lambda: _catalog(arguments),
        "validate": lambda: _validate(arguments),
        "inspect-run": lambda: _inspect_run(arguments),
        "diagnose-run": lambda: _diagnose_run(arguments),
        "attribute-failure": lambda: _attribute_failure(arguments),
        "attribute-defect": lambda: _attribute_defect(arguments),
        "attribute-result": lambda: _attribute_result(arguments),
        "attribute-root-cause": lambda: _attribute_root_cause(arguments),
        "trace-artifact": lambda: _trace_artifact(arguments),
        "verify-traceability": lambda: _verify_traceability(arguments),
        "verify-requirements": lambda: _verify_requirements(arguments),
        "verify-decisions": lambda: _verify_decisions(arguments),
        "assess-repairs": lambda: _assess_repairs(arguments),
        "assess-replay-repair": lambda: asyncio.run(_assess_replay_repair(arguments)),
        "verify-model-record": lambda: verify_model_record(arguments.run_root, arguments.run_id),
        "show-reasoning": lambda: show_reasoning(
            arguments.run_root,
            arguments.run_id,
            turn=arguments.turn,
            include_text=not arguments.no_text,
        ),
        "prune-reasoning": lambda: _prune_reasoning(arguments),
        "calibrate-verifier": lambda: _calibrate_verifier(arguments),
        "approver-report": lambda: _approver_report(arguments),
        "audit-assumptions": lambda: _audit_assumptions(arguments),
        "rework-plan": lambda: rework_plan(
            arguments.run_root, arguments.workspace, arguments.run_id, arguments.assumption_id
        ),
        "sample-decision": lambda: asyncio.run(_sample_decision(arguments)),
        "export-prov": lambda: _export_prov(arguments),
        "cosign-run": lambda: _cosign_run(arguments),
        "verify-cosignatures": lambda: _verify_cosignatures(arguments),
        "estimate-extractor-families": lambda: _estimate_families(arguments),
        "calibrate-matcher": lambda: _calibrate_matcher(arguments),
        "judge-trail": lambda: _judge_trail(arguments),
        "score-trail": lambda: _score_trail(arguments),
        "build-assumption-bench": lambda: _build_assumption_bench(arguments),
        "score-assumption-bench": lambda: _score_assumption_bench(arguments),
        "verify-delegation": lambda: _verify_delegation(arguments),
        "plan-view": lambda: _plan_view(arguments),
        "locate-text": lambda: locate_text(arguments.run_root, arguments.run_id, arguments.needle),
        "decision-origin": lambda: _decision_origin(arguments),
        "reasoning-layout": lambda: _reasoning_layout(arguments),
        "trace-impact": lambda: trace_impact(
            arguments.run_root,
            arguments.workspace,
            arguments.run_id,
            tool_call_id=arguments.from_call,
            max_runs=arguments.max_runs,
        ),
        "verify-evidence": lambda: _verify_evidence(arguments),
        "quality": lambda: _quality(arguments),
        "prune-runs": lambda: _prune_runs(arguments),
        "inventory": lambda: _inventory(arguments),
        "anchor-tombstones": lambda: _anchor_tombstones(arguments),
        "verify-tombstones": lambda: _verify_tombstones(arguments),
        "vacuum-telemetry": lambda: _vacuum_telemetry(arguments),
        "export-otlp": lambda: _export_otlp(arguments),
        "export-otlp-evidence": lambda: _export_otlp_evidence(arguments),
        "authority-matrix": lambda: _authority_matrix(),
        "checkpoint-run": lambda: _checkpoint_run(arguments),
        "verify-checkpoints": lambda: _verify_checkpoints(arguments),
        "verify-run-evidence": lambda: _verify_run_evidence(arguments),
    }
    try:
        result = commands[arguments.command]()
    except _OPERATIONAL_ERRORS as error:
        print(
            f"nailong-agent-sdk-dev {arguments.command}: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return EXIT_OPERATIONAL_ERROR
    print(json.dumps(_to_json(result), indent=2, sort_keys=True))
    return _exit_status(result)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nailong-agent-sdk-dev",
        description=(
            "Catalog, contract validation, run-inspection and run-retention utilities; only "
            "prune-runs --apply changes a run root."
        ),
        epilog=(
            f"Exit status: {EXIT_OK} success; {EXIT_NEGATIVE_VERDICT} the artifact was inspected "
            f"and is invalid, failed or has a broken chain; {EXIT_USAGE} command-line usage "
            f"error; {EXIT_OPERATIONAL_ERROR} the input could not be read or the check could "
            "not run."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    catalog = subparsers.add_parser("catalog", help="Generate the explicit public API catalogue.")
    catalog.add_argument("--output", type=Path, help="Optional JSON output path.")

    validate = subparsers.add_parser("validate", help="Validate a JSON/YAML SDK contract.")
    validate.add_argument("artifact_type", choices=supported_contract_types())
    validate.add_argument("path", type=Path)

    trace = subparsers.add_parser(
        "trace-artifact",
        help="Trace an artifact, by id or path, back through its writes to its sources.",
    )
    trace.add_argument("run_root", type=Path)
    trace.add_argument("workspace", type=Path)
    trace.add_argument("artifact")
    trace.add_argument("--max-depth", type=int, default=DEFAULT_TRACE_DEPTH)

    traceability = subparsers.add_parser(
        "verify-traceability",
        help="Check that a run root's records leave no dangling read, ambiguity or orphan.",
    )
    traceability.add_argument("run_root", type=Path)
    traceability.add_argument("workspace", type=Path)
    traceability.add_argument("--run", action="append", dest="runs", metavar="RUN_ID")
    traceability.add_argument("--max-depth", type=int, default=DEFAULT_TRACE_DEPTH)

    requirements = subparsers.add_parser(
        "verify-requirements",
        help="Check that every atom a run wrote serves a requirement of the catalog frozen for it "
        "or a declared assumption; requirement predicates are code, so without them each "
        "requirement link is reported as untestable; reads only.",
    )
    requirements.add_argument("run_root", type=Path)
    requirements.add_argument("workspace", type=Path)
    requirements.add_argument("run_id")
    requirements.add_argument(
        "--path",
        action="append",
        dest="paths",
        metavar="PATH",
        help="An artifact path to check; repeatable. Default: every artifact a tool call wrote.",
    )
    requirements.add_argument(
        "--approvals",
        type=Path,
        help="A JSON file mapping an assumption id to its approval: text_sha256, scope_sha256 and "
        "approved_by.",
    )

    decisions = subparsers.add_parser(
        "verify-decisions",
        help="Check that each consequential call was declared first, that the call that ran is "
        "the declared one, that the observations cited were recorded before the declaration, "
        "that the call ended as expected and that a changed conclusion revised the earlier one; "
        "conclusion and effect checks are code, so without them those links are reported as "
        "untestable; reads only.",
    )
    decisions.add_argument("run_root", type=Path)
    decisions.add_argument("run_id")
    decisions.add_argument(
        "--required-from",
        choices=[item.value for item in SideEffectClass],
        help="The lowest side-effect class whose calls needed a declaration. Default: the class "
        "recorded in the run's ledger.",
    )

    model_record = subparsers.add_parser(
        "verify-model-record",
        help="Check that a run's recorded model turns are chained, that every stored body hashes "
        "to its name and that each tool result a request showed the model is the one the journal "
        "holds; reads only.",
    )
    model_record.add_argument("run_root", type=Path)
    model_record.add_argument("run_id")

    reasoning = subparsers.add_parser(
        "show-reasoning",
        help="Print the reasoning the provider reported for each recorded turn of a run (or "
        "one turn), with its state: reported, opaque, not recorded, or its body removed or "
        "changed; reads only.",
    )
    reasoning.add_argument("run_root", type=Path)
    reasoning.add_argument("run_id")
    reasoning.add_argument("--turn", type=int, default=None)
    reasoning.add_argument("--no-text", action="store_true", help="List the turns without text.")

    attention = subparsers.add_parser(
        "approver-report",
        help="Each approver's catch rate on the decoy requests shown to them, overall and by how "
        "many prompts they had already answered, with intervals, and whether it declines; reads "
        "only.",
    )
    attention.add_argument("run_root", type=Path)
    attention.add_argument("run_id")
    attention.add_argument(
        "--bucket-edge",
        action="append",
        dest="bucket_edges",
        type=int,
        help="The last prompt position of a bucket (repeatable). Default 10, 25 and 50.",
    )

    cosign = subparsers.add_parser(
        "cosign-run",
        help="Sign the current head of a run's telemetry and audit ledgers with the log key and "
        "have each witness cosign it, keeping the cosignatures in --store. A witness cosigns only "
        "a head that is the same as, or extends with a proof, the last it cosigned; a refusal "
        "is printed and the command exits 1.",
    )
    cosign.add_argument("run_root", type=Path)
    cosign.add_argument("run_id")
    cosign.add_argument("--log-key-file", type=Path, required=True)
    cosign.add_argument("--log-signer-id", default="log")
    cosign.add_argument(
        "--witness",
        action="append",
        default=[],
        required=True,
        metavar="ID=KEYFILE",
        help="A witness: its id and the file holding its Ed25519 private key (repeatable).",
    )
    cosign.add_argument(
        "--witness-state",
        type=Path,
        required=True,
        help="Where witnesses remember what they cosigned; one folder per witness id.",
    )
    cosign.add_argument("--store", type=Path, required=True, help="Where cosignatures are kept.")

    cosigned = subparsers.add_parser(
        "verify-cosignatures",
        help="Check that --required distinct witnesses cosigned a prefix of each of a run's "
        "ledgers and that the prefix is still the ledger's. Exits 1 if not.",
    )
    cosigned.add_argument("run_root", type=Path)
    cosigned.add_argument("run_id")
    cosigned.add_argument("--store", type=Path, required=True)
    cosigned.add_argument("--keyring", type=Path, required=True, help="The witnesses' keys.")
    cosigned.add_argument("--required", type=int, default=2)

    prov = subparsers.add_parser(
        "export-prov",
        help="Write a run's provenance as W3C PROV-JSON: model turns, tool calls, artifact "
        "versions, approvals with who decided them, and the delegation chain as actedOnBehalfOf. "
        "Exits 1 if the document names something it does not define.",
    )
    prov.add_argument("run_root", type=Path)
    prov.add_argument("run_id")
    prov.add_argument(
        "--workspace", type=Path, help="Where the run kept its artifacts; omit to leave them out."
    )
    prov.add_argument("--out", type=Path, help="Write the document here instead of printing it.")

    judge = subparsers.add_parser(
        "judge-trail",
        help="Ask a model about each span of a TRAIL trace (or of a recorded run, with --run-root "
        "and a run id as TRACE) and write what it found. --ask is MODULE:ATTRIBUTE, a function "
        "from a prompt to text, so this calls whatever model that code uses.",
    )
    judge.add_argument("trace", help="A trace file, or a run id with --run-root.")
    judge.add_argument("--run-root", type=Path)
    judge.add_argument("--ask", required=True, metavar="MODULE:ATTRIBUTE")
    judge.add_argument("--category", action="append", required=True, dest="categories")

    scored = subparsers.add_parser(
        "score-trail",
        help="Score predictions against TRAIL annotations: location accuracy, joint accuracy and "
        "category-weighted F1. GOLD is a directory of annotation files; PREDICTIONS is a JSON list "
        "of what judge-trail wrote.",
    )
    scored.add_argument("gold", type=Path)
    scored.add_argument("predictions", type=Path)

    families = subparsers.add_parser(
        "estimate-extractor-families",
        help="Group extractors whose findings coincide too often to count as independent. "
        "PANELS is a JSON list of panels, each a list of what run_panel returned on a task that "
        "states everything, so every finding is a false alarm. Prints name to family.",
    )
    families.add_argument("panels", type=Path)
    families.add_argument("--agreement", type=float, default=0.5)
    families.add_argument("--min-findings", type=int, default=5)

    calibrate = subparsers.add_parser(
        "calibrate-matcher",
        help="Choose the audit's word-share thresholds from labelled pairs of texts, either a "
        "--pairs file or the results of an assumption benchmark (--spec and --results).",
    )
    calibrate.add_argument("--pairs", type=Path, help="A JSON list of labelled pairs.")
    calibrate.add_argument("--spec", type=Path)
    calibrate.add_argument("--results", type=Path)
    calibrate.add_argument("--min-precision", type=float)
    calibrate.add_argument("--min-per-class", type=int, default=20)
    calibrate.add_argument("--out", type=Path, help="Write the record here as well.")

    audit = subparsers.add_parser(
        "audit-assumptions",
        help="List the choices a run's output makes that nothing it was given states, found by a "
        "deterministic extractor and any model extractors you name, and compare them with the "
        "assumptions the agent declared. Each --ask is MODULE:ATTRIBUTE, a function from a "
        "prompt to text, so this command calls whatever model that code uses.",
    )
    audit.add_argument("run_root", type=Path)
    audit.add_argument("workspace", type=Path)
    audit.add_argument("run_id")
    audit.add_argument("--request", type=Path, required=True, help="The text of the request.")
    audit.add_argument("--given", type=Path, action="append", default=[], help="An input file.")
    audit.add_argument("--ask", action="append", default=[], metavar="MODULE:ATTRIBUTE")
    audit.add_argument("--include-numbers", action="store_true")
    audit.add_argument(
        "--family",
        action="append",
        default=[],
        metavar="NAME=FAMILY",
        help="Put an extractor in a family; extractors of one family count once toward the "
        "consensus. An extractor named only by --ask is its own family.",
    )
    audit.add_argument(
        "--structure",
        action="store_true",
        help="Add an extractor for fields and columns that nothing the agent was given mentions.",
    )
    audit.add_argument(
        "--reasoning",
        action="store_true",
        help="Add an extractor over the sentences of the run's recorded reasoning that say the "
        "agent is assuming, defaulting or guessing.",
    )
    audit.add_argument(
        "--calibration",
        type=Path,
        help="A record made by calibrate-matcher; its thresholds are used and its digest reported.",
    )
    audit.add_argument(
        "--without-catalog",
        action="store_true",
        help="Do not count the frozen catalog's stated requirements as given.",
    )
    audit.add_argument("--consensus", type=int, default=2)
    audit.add_argument("--threshold", type=float, default=0.5)
    audit.add_argument(
        "--propose", action="store_true", help="Also print the open questions it suggests."
    )

    rework = subparsers.add_parser(
        "rework-plan",
        help="For a declared assumption, list the atoms and artifacts that depend on it and the "
        "call to cut before when running the task again with it changed. Reads only.",
    )
    rework.add_argument("run_root", type=Path)
    rework.add_argument("workspace", type=Path)
    rework.add_argument("run_id")
    rework.add_argument("assumption_id")

    sampling = subparsers.add_parser(
        "sample-decision",
        help="Give one recorded turn's request to a model several times and report which "
        "arguments of its calls varied. --model is MODULE:ATTRIBUTE, a model or a function that "
        "returns one, so this command calls whatever model that code uses.",
    )
    sampling.add_argument("run_root", type=Path)
    sampling.add_argument("run_id")
    sampling.add_argument("--turn", type=int, required=True)
    sampling.add_argument("--model", required=True, metavar="MODULE:ATTRIBUTE")
    sampling.add_argument("-k", "--samples", type=int, default=5)

    bench_build = subparsers.add_parser(
        "build-assumption-bench",
        help="Make the tasks of an assumption benchmark from a specification of separate facts: "
        "one with each fact left out and one with none. Writes JSON.",
    )
    bench_build.add_argument("spec", type=Path)
    bench_build.add_argument("--out", type=Path, required=True)
    bench_build.add_argument("--no-control", action="store_true")

    bench_score = subparsers.add_parser(
        "score-assumption-bench",
        help="Score runs of those tasks: how often the agent declared and the panel found the "
        "left-out fact, and how often the panel raised an alarm on the fully specified task.",
    )
    bench_score.add_argument("spec", type=Path)
    bench_score.add_argument("results", type=Path, help="JSON list of task results.")

    delegation = subparsers.add_parser(
        "verify-delegation",
        help="Check a delegation chain offline against the keys of the organisations you trust: "
        "every signature, link and narrowing, the time windows and a revocation list. Exits 1 "
        "when it does not hold.",
    )
    delegation.add_argument("chain", type=Path, help="JSON list of receipts, root first.")
    delegation.add_argument("keyring", type=Path, help="JSON key ring of trusted keys.")
    delegation.add_argument("--at", help="ISO 8601 time to check the windows at. Default: now.")
    delegation.add_argument(
        "--revoked", action="append", default=[], metavar="DIGEST", help="A revoked receipt."
    )

    plan_view = subparsers.add_parser(
        "plan-view",
        help="Print the text an approver is shown for a plan and the digests they approve and "
        "sign: the plan's and the text's. Reads only.",
    )
    plan_view.add_argument("plan", type=Path, help="JSON ApprovalPlan.")

    calibrating = subparsers.add_parser(
        "calibrate-verifier",
        help="Build the calibration record of a verifier from labelled items and what the "
        "verifier said about them: the raters' agreement, false accepts and rejects with "
        "intervals, test-retest agreement and score calibration. Exits 1 when the record does not "
        "meet the requirements file. Stores and signs the record when asked.",
    )
    calibrating.add_argument("gold", type=Path, help="JSON list of GoldItem.")
    calibrating.add_argument("outcomes", type=Path, help="JSON list of VerifierOutcome.")
    calibrating.add_argument("requirements", type=Path, help="JSON CalibrationRequirements.")
    calibrating.add_argument("--verifier-id", required=True)
    calibrating.add_argument("--subject-sha256", required=True)
    calibrating.add_argument("--panel", type=Path, help="JSON map of verifier id to outcomes.")
    calibrating.add_argument("--max-false-accept", type=float, default=None)
    calibrating.add_argument("--resamples", type=int, default=1000)
    calibrating.add_argument("--seed", type=int, default=0)
    calibrating.add_argument("--out", type=Path, help="Directory to store the record in.")
    calibrating.add_argument("--signing-key-file", type=Path)
    calibrating.add_argument("--signer-id", default="calibrator")

    pruning = subparsers.add_parser(
        "prune-reasoning",
        help="Remove the reasoning bodies of a finished run that nothing is likely to need, "
        "recording each removal in the ledger; a dry run unless --apply is given. A run that did "
        "not finish cleanly, or whose model record does not verify, is left alone.",
    )
    pruning.add_argument("run_root", type=Path)
    pruning.add_argument("run_id")
    pruning.add_argument("--apply", action="store_true", help="Remove the bodies.")
    pruning.add_argument("--older-than-seconds", type=float, default=0.0)
    pruning.add_argument("--keep-first", type=int, default=0, help="Turns kept at the start.")
    pruning.add_argument("--keep-last", type=int, default=1, help="Turns kept at the end.")
    pruning.add_argument(
        "--keep-tool",
        action="append",
        dest="keep_tools",
        metavar="TOOL",
        help="Keep the turns that call this tool (repeatable; replaces the declaration tools).",
    )
    pruning.add_argument(
        "--include-failed-runs",
        action="store_true",
        help="Also prune a run that did not finish cleanly.",
    )
    pruning.add_argument("--excerpt-chars", type=int, default=400)

    locate = subparsers.add_parser(
        "locate-text",
        help="Find where a text first occurs in what the model was shown, what it reasoned and "
        "what it answered, to tell an input from something the model introduced; reads only.",
    )
    locate.add_argument("run_root", type=Path)
    locate.add_argument("run_id")
    locate.add_argument("needle")

    origin = subparsers.add_parser(
        "decision-origin",
        help="Find the turn in which the values of one tool call were first stated: shown to the "
        "model, in its reasoning, or only in the call; reads only.",
    )
    origin.add_argument("run_root", type=Path)
    origin.add_argument("run_id")
    origin.add_argument("tool_call_id")

    layout = subparsers.add_parser(
        "reasoning-layout",
        help="Put every turn up to one tool call side by side: values shown and stated, sentences "
        "that assume, choose or change course, declared decisions and actions; reads only.",
    )
    layout.add_argument("run_root", type=Path)
    layout.add_argument("run_id")
    layout.add_argument("tool_call_id")
    layout.add_argument("--full", action="store_true", help="Include all recorded reasoning.")

    impact = subparsers.add_parser(
        "trace-impact",
        help="List every run that received a file or an answer from a bad run, directly or through "
        "other runs, and the files those runs wrote; reads only.",
    )
    impact.add_argument("run_root", type=Path)
    impact.add_argument("workspace", type=Path)
    impact.add_argument("run_id")
    impact.add_argument("--from-call", help="Follow only what the run produced from this call on.")
    impact.add_argument("--max-runs", type=int, default=DEFAULT_MAX_RUNS)

    replay = subparsers.add_parser(
        "assess-replay-repair",
        help="Run a recorded run again to a cut with and without a change and compare how often "
        "each passes a gate. The plan names Python code (module:attribute, a ReplayPlan or a "
        "function that returns one) that runs the task, supplies the live model, the gate and "
        "the change, so this command runs the code you point it at, and calls whatever model "
        "that code uses.",
    )
    replay.add_argument("run_root", type=Path)
    replay.add_argument("run_id")
    replay.add_argument("--plan", required=True, metavar="MODULE:ATTRIBUTE")
    where = replay.add_mutually_exclusive_group(required=True)
    where.add_argument(
        "--cut", type=int, help="The model turn from which the live model takes over."
    )
    where.add_argument(
        "--cut-before-call",
        metavar="CALL_ID",
        help="Cut at the turn whose response made this tool call.",
    )
    replay.add_argument(
        "--source-workspace",
        type=Path,
        help="The workspace the recorded run wrote, so tool results before the cut are served "
        "from the journal and the workspace is rebuilt at the cut.",
    )
    replay.add_argument("--repeats", type=int, default=5)
    replay.add_argument("--fidelity-repeats", type=int, default=3)
    replay.add_argument("--fidelity-threshold", type=float, default=0.8)
    replay.add_argument("--allow-effects", action="store_true")

    repairs = subparsers.add_parser(
        "assess-repairs",
        help="Ask which restorations of an earlier artifact version would have made a text check "
        "pass on the final state, by replaying the journaled later writes of the path; no model "
        "runs; reads only.",
    )
    repairs.add_argument("run_root", type=Path)
    repairs.add_argument("workspace", type=Path)
    repairs.add_argument("run_id")
    repairs.add_argument(
        "--path",
        action="append",
        dest="paths",
        metavar="PATH",
        help="An artifact path the check applies to; repeatable. Default: every artifact.",
    )
    flawed = repairs.add_mutually_exclusive_group(required=True)
    flawed.add_argument("--contains", help="An artifact is defective when it contains this text.")
    flawed.add_argument("--lacks", help="An artifact is defective when it lacks this text.")
    flawed.add_argument("--matches", help="An artifact is defective when this regex matches.")
    repairs.add_argument("--max-size", type=int, choices=[1, 2], default=2)

    inspect = subparsers.add_parser("inspect-run", help="Verify and summarize a durable run.")
    inspect.add_argument("run_root", type=Path)
    inspect.add_argument("run_id")

    diagnose = subparsers.add_parser(
        "diagnose-run",
        help="Report where a run first went wrong, what ended it and what it blocked; reads only.",
    )
    diagnose.add_argument("run_root", type=Path)
    diagnose.add_argument("run_id")

    failure = subparsers.add_parser(
        "attribute-failure",
        help="Rank the nodes that stopped a run by responsibility, show what repairing each would "
        "release and name the model turn behind it; reads only.",
    )
    failure.add_argument("run_root", type=Path)
    failure.add_argument("run_id")
    failure.add_argument(
        "--node",
        help="Explain why this dependency-blocked node is blocked instead of listing the first "
        "blocked nodes.",
    )

    defect = subparsers.add_parser(
        "attribute-defect",
        help="Find which write of an artifact introduced a defect and which agent made it; "
        "reads only.",
    )
    defect.add_argument("run_root", type=Path)
    defect.add_argument("relative_path")
    test = defect.add_mutually_exclusive_group(required=True)
    test.add_argument("--contains", help="The artifact is defective when it contains this text.")
    test.add_argument("--lacks", help="The artifact is defective when it lacks this text.")
    test.add_argument("--matches", help="The artifact is defective when this regex matches.")
    test.add_argument("--sha256", help="The artifact is defective when it has this SHA-256.")
    defect.add_argument(
        "--strategy",
        choices=[item.value for item in SuffixStrategy],
        default=SuffixStrategy.GALLOP.value,
        help="gallop probes O(log d) versions and assumes the defect persists to the newest "
        "version, and the result reports whether its probes prove the boundary; confirmed gallops "
        "and then probes the rest of the bad run, exact for any history; scan probes every "
        "version back to the first clean one.",
    )

    outcome = subparsers.add_parser(
        "attribute-result",
        help="Find the first tool result of an agent run that a text check rejects and the model "
        "turn that asked for it; reads only.",
    )
    outcome.add_argument("run_root", type=Path)
    outcome.add_argument("run_id")
    rejected = outcome.add_mutually_exclusive_group(required=True)
    rejected.add_argument("--contains", help="A result is defective when its JSON has this text.")
    rejected.add_argument("--lacks", help="A result is defective when its JSON lacks this text.")
    rejected.add_argument("--matches", help="A result is defective when this regex matches it.")
    outcome.add_argument("--tool", help="Check only the results of this tool.")
    outcome.add_argument(
        "--workspace",
        type=Path,
        help="The directory that holds .agent-artifacts; ties the files the tool read to the "
        "calls that wrote them.",
    )

    cause = subparsers.add_parser(
        "attribute-root-cause",
        help="Rank where a failed run began: what stopped it, the model turn behind it and, when "
        "you give checks, the first bad result, the write that introduced a bad artifact and the "
        "earliest origin of bad data; reads only.",
    )
    cause.add_argument("run_root", type=Path)
    cause.add_argument("run_id")
    cause.add_argument(
        "--workspace",
        type=Path,
        help="The directory that holds .agent-artifacts; needed for the artifact checks.",
    )
    cause.add_argument(
        "--artifact",
        action="append",
        default=[],
        metavar="PATH",
        help="An artifact path whose write history to search; repeatable.",
    )
    for name in ("contains", "lacks", "matches", "sha256"):
        cause.add_argument(
            f"--artifact-{name}",
            help="The artifact check: an artifact is defective when this holds for its content "
            "(one of the four; it also drives the data trace).",
        )
    for name in ("contains", "lacks", "matches"):
        cause.add_argument(
            f"--result-{name}",
            help="The result check: a tool result is defective when this holds for its JSON "
            "(one of the three).",
        )
    cause.add_argument(
        "--strategy",
        choices=[item.value for item in SuffixStrategy],
        default=SuffixStrategy.CONFIRMED.value,
    )
    cause.add_argument("--max-runs", type=int, default=5)
    cause.add_argument(
        "--assume-fault",
        action="store_true",
        help="Analyse a run that completed but whose result your own check rejected.",
    )
    cause.add_argument(
        "--verify-records",
        action="store_true",
        help="Compare each journaled read and write with the artifact store and name a tool "
        "that returned or stored something other than what the store holds; needs --workspace.",
    )
    cause.add_argument(
        "--trace-unchecked",
        action="store_true",
        help="When no content check is given, list the runs that wrote the artifacts the failing "
        "run read as unchecked candidates, earliest first; needs --workspace.",
    )
    cause.add_argument(
        "--include-verdicts",
        action="store_true",
        help="Add the verdicts of the run's output gates: a gate that rejected or could not "
        "decide, and any input it recorded as differing from its approved version.",
    )
    cause.add_argument(
        "--include-approvals",
        action="store_true",
        help="Tie each candidate that names a tool call to the approval that governed it and "
        "list refused approvals as candidates.",
    )
    cause.add_argument(
        "--assess-repairs",
        action="store_true",
        help="For each artifact the artifact check finds defective, replay the journaled later "
        "writes with its last clean version restored and say whether the artifact check then "
        "passes on every artifact of the final state; needs an artifact check and --artifact. No "
        "model runs.",
    )
    cause.add_argument(
        "--orchestration",
        action="append",
        default=[],
        metavar="ORCHESTRATION_ID",
        help="An orchestration whose delegation events to read, so a candidate written by one of "
        "its workers shows who delegated to it and what was granted beyond the delegator; "
        "repeatable.",
    )
    cause.add_argument(
        "--related-run",
        action="append",
        default=[],
        metavar="RUN_ID",
        help="Another run of the same pipeline to scan for bad results and record "
        "inconsistencies; repeatable.",
    )

    evidence = subparsers.add_parser(
        "verify-evidence",
        help="Check a project's recorded tool-result hashes against the result journal.",
    )
    evidence.add_argument("run_root", type=Path)
    evidence.add_argument("project_id")

    prune = subparsers.add_parser(
        "prune-runs",
        help="Report, or with --apply delete, finished runs idle for longer than a threshold.",
    )
    prune.add_argument("run_root", type=Path)
    prune.add_argument("--older-than-seconds", type=float, required=True)
    prune.add_argument("--keep-most-recent", type=int, default=0)
    prune.add_argument("--max-runs", type=int)
    prune.add_argument("--include-unfinished", action="store_true")
    prune.add_argument("--export-reports", action="store_true")
    prune.add_argument(
        "--anchor",
        type=Path,
        help="Check the tombstone log against this anchor file before pruning and "
        "refresh it afterwards; keep it outside the run root.",
    )
    prune.add_argument(
        "--key-file",
        type=Path,
        help="Sign each new tombstone with the HMAC key in this file (at least 32 bytes), so "
        "a verifier holding the key can tell a real prune from a forged tombstone.",
    )
    prune.add_argument("--signer-id")
    prune.add_argument(
        "--algorithm",
        choices=("hmac-sha256", "ed25519"),
        default="hmac-sha256",
        help="hmac-sha256: the key file holds a shared secret (at least 32 bytes). ed25519: it "
        "holds the 32-byte private key as hex; a verifier then needs only a public key.",
    )
    prune.add_argument(
        "--apply",
        action="store_true",
        help="Delete the runs; without it the command only reports what it would delete.",
    )

    inventory = subparsers.add_parser(
        "inventory",
        help="Report every persistent resource class under a run root and what a policy "
        "would do with it; reads only.",
    )
    inventory.add_argument("run_root", type=Path)
    inventory.add_argument("--older-than-seconds", type=float, required=True)
    inventory.add_argument("--keep-most-recent", type=int, default=0)
    inventory.add_argument("--max-runs", type=int)
    inventory.add_argument("--include-unfinished", action="store_true")
    inventory.add_argument("--max-items", type=int, default=DEFAULT_MAX_ITEMS)

    anchor = subparsers.add_parser(
        "anchor-tombstones",
        help="Write the tombstone log's length and head hash to a file kept outside the run root.",
    )
    anchor.add_argument("run_root", type=Path)
    anchor.add_argument("destination", type=Path)

    verify = subparsers.add_parser(
        "verify-tombstones",
        help="Check the tombstone log against an anchor and report truncation or rewriting.",
    )
    verify.add_argument("run_root", type=Path)
    verify.add_argument("anchor", type=Path)

    vacuum = subparsers.add_parser(
        "vacuum-telemetry",
        help="Report the telemetry database's reclaimable space, or with --apply run VACUUM.",
    )
    vacuum.add_argument("run_root", type=Path)
    vacuum.add_argument(
        "--apply",
        action="store_true",
        help="Run VACUUM, which rewrites the database; without it the command only reports.",
    )

    export = subparsers.add_parser(
        "export-otlp",
        help="Send recorded runs to an OTLP/HTTP collector as JSON; reads the run root only.",
    )
    export.add_argument("run_root", type=Path)
    export.add_argument(
        "--endpoint",
        help="Collector base URL (default: the OTEL_EXPORTER_OTLP_ENDPOINT variable).",
    )
    export.add_argument("--run-id", action="append", default=[], dest="run_ids")
    export.add_argument(
        "--graph-run",
        action="append",
        default=[],
        dest="graph_runs",
        help="Export every run recorded under this graph run's trace, including its nodes.",
    )
    export.add_argument("--trace-id", action="append", default=[], dest="trace_ids")
    export.add_argument(
        "--signals",
        default=",".join(SIGNALS),
        help="Comma-separated subset of traces, logs and metrics.",
    )
    export.add_argument(
        "--header",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="Request header; also read from OTEL_EXPORTER_OTLP_HEADERS (NAME=VALUE,...).",
    )
    export.add_argument("--timeout-seconds", type=float, default=10.0)
    export.add_argument("--gzip", action="store_true")
    export.add_argument(
        "--ledger",
        type=Path,
        help="File that remembers what each endpoint was sent; default "
        "<run-root>/.otlp-export-ledger.json, so exporting a run again sends only what is new.",
    )
    export.add_argument(
        "--no-ledger",
        action="store_true",
        help="Send everything again; a collector counts delta metrics and logs twice.",
    )
    export.add_argument(
        "--dry-run",
        action="store_true",
        help="Build the requests and report what would be sent without contacting the collector.",
    )

    evidence_export = subparsers.add_parser(
        "export-otlp-evidence",
        help="Send what proves a run (its audit transcript, its signed checkpoints and the "
        "integrity verdict the evidence profile reaches) to an OTLP/HTTP collector as log "
        "records, so a monitoring system can alert on a run that fails its evidence. Reads the "
        "run root and the profile only.",
    )
    evidence_export.add_argument("run_root", type=Path)
    evidence_export.add_argument(
        "profile", type=Path, help="The evidence profile JSON the run was recorded under."
    )
    evidence_export.add_argument("--run-id", action="append", default=[], dest="run_ids")
    evidence_export.add_argument("--endpoint")
    evidence_export.add_argument("--header", action="append", default=[], metavar="NAME=VALUE")
    evidence_export.add_argument("--timeout-seconds", type=float, default=10.0)
    evidence_export.add_argument("--gzip", action="store_true")
    evidence_export.add_argument(
        "--ledger",
        type=Path,
        help="File that remembers what was sent; default <run-root>/.otlp-evidence-ledger.json.",
    )
    evidence_export.add_argument("--no-ledger", action="store_true")
    evidence_export.add_argument(
        "--no-audit-entries",
        action="store_true",
        help="Send only the checkpoints and the verdict, not the audit transcript.",
    )
    evidence_export.add_argument(
        "--dry-run",
        action="store_true",
        help="Build the requests and report how many records would be sent, sending nothing.",
    )

    subparsers.add_parser(
        "authority-matrix",
        help="Print who may perform each project-state transition and MCP operation, read "
        "from the code that enforces it.",
    )

    run_checkpoint = subparsers.add_parser(
        "checkpoint-run",
        help="Sign the head hashes of a run's telemetry and audit chains and append them to a "
        "file kept outside the run root; reads the run root only.",
    )
    run_checkpoint.add_argument("run_root", type=Path)
    run_checkpoint.add_argument("run_id")
    run_checkpoint.add_argument(
        "destination",
        type=Path,
        help="Directory outside the run root that holds the run's checkpoint file.",
    )
    run_checkpoint.add_argument(
        "--key-file",
        type=Path,
        required=True,
        help="File whose text is the HMAC key (at least 32 bytes); it is never printed.",
    )
    run_checkpoint.add_argument("--signer-id")
    run_checkpoint.add_argument(
        "--algorithm",
        choices=("hmac-sha256", "ed25519"),
        default="hmac-sha256",
        help="hmac-sha256: the key file holds a shared secret (at least 32 bytes). ed25519: it "
        "holds the 32-byte private key as hex; a verifier then needs only a public key.",
    )
    run_checkpoint.add_argument(
        "--require-signed-tombstones",
        action="store_true",
        help="Accept a retention tombstone as proof of a prune only when it carries a valid "
        "signature from the same key; without it an unsigned tombstone is accepted and the "
        "verdict says so.",
    )

    verify_heads = subparsers.add_parser(
        "verify-checkpoints",
        help="Check a run against its signed checkpoints and report truncation or rewriting; "
        "also checks the cross-link between the run's terminal telemetry event and audit entry.",
    )
    verify_heads.add_argument("run_root", type=Path)
    verify_heads.add_argument("run_id")
    verify_heads.add_argument(
        "checkpoint_file",
        type=Path,
        help="The run's checkpoint file, or the directory that holds it.",
    )
    verify_heads.add_argument("--key-file", type=Path)
    verify_heads.add_argument(
        "--public-key-file",
        type=Path,
        help="File holding an Ed25519 public key as hex; replaces --key-file for a verifier "
        "that must hold no secret.",
    )
    verify_heads.add_argument(
        "--keyring",
        type=Path,
        help="A key ring file of public keys with validity windows and revocations; the key "
        "a record names, and the time it claims, decide which key verifies it.",
    )
    verify_heads.add_argument("--signer-id")
    verify_heads.add_argument(
        "--algorithm",
        choices=("hmac-sha256", "ed25519"),
        default="hmac-sha256",
        help="hmac-sha256: the key file holds a shared secret (at least 32 bytes). ed25519: it "
        "holds the 32-byte private key as hex; a verifier then needs only a public key.",
    )
    verify_heads.add_argument(
        "--require-signed-tombstones",
        action="store_true",
        help="Accept a retention tombstone as proof of a prune only when it carries a valid "
        "signature from the same key; without it an unsigned tombstone is accepted and the "
        "verdict says so.",
    )

    evidence = subparsers.add_parser(
        "verify-run-evidence",
        help="Check a run against everything an evidence profile keeps outside it: signed "
        "checkpoints, tree heads, trusted timestamps, signed tombstones and the recorder's copy.",
    )
    evidence.add_argument("run_root", type=Path)
    evidence.add_argument("run_id")
    evidence.add_argument(
        "--triage",
        action="store_true",
        help="Print the findings grouped into incidents in the order to act on them, each with "
        "the standing of every pass (verified, not applicable, unconfigured, tolerated, "
        "unsupported). The exit status is the same as without it.",
    )
    evidence.add_argument(
        "profile",
        type=Path,
        help="Evidence profile JSON; tokens are read from the environment variables it names.",
    )

    quality = subparsers.add_parser(
        "quality", help="Run the closed Ruff unused-import, lint, and formatting checks."
    )
    quality.add_argument("checkout_root", type=Path)
    quality.add_argument(
        "--no-format-check",
        action="store_true",
        help="Skip the Ruff formatting check while retaining import and lint checks.",
    )
    return parser


def _catalog(arguments: argparse.Namespace) -> object:
    if arguments.output is None:
        return build_public_api_catalog()
    return write_public_api_catalog(arguments.output)


def _validate(arguments: argparse.Namespace) -> object:
    return validate_contract_file(arguments.path, arguments.artifact_type)


def _trace_artifact(arguments: argparse.Namespace) -> object:
    return trace_artifact(
        arguments.run_root, arguments.workspace, arguments.artifact, max_depth=arguments.max_depth
    )


def _verify_traceability(arguments: argparse.Namespace) -> object:
    return verify_traceability(
        arguments.run_root,
        arguments.workspace,
        run_ids=arguments.runs,
        max_depth=arguments.max_depth,
    )


def _verify_requirements(arguments: argparse.Namespace) -> object:
    approvals = None
    if arguments.approvals is not None:
        loaded = json.loads(arguments.approvals.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError(
                f'"{arguments.approvals}" must hold a JSON object mapping assumption ids to '
                "approvals."
            )
        approvals = {name: ApprovedAssumption.model_validate(item) for name, item in loaded.items()}
    return verify_requirements(
        arguments.run_root,
        arguments.workspace,
        arguments.run_id,
        paths=arguments.paths,
        approvals=approvals,
    )


def _verify_decisions(arguments: argparse.Namespace) -> object:
    required = (
        SideEffectClass(arguments.required_from) if arguments.required_from is not None else None
    )
    return verify_decisions(arguments.run_root, arguments.run_id, required_from=required)


async def _assess_replay_repair(arguments: argparse.Namespace) -> object:
    plan = _load_plan(arguments.plan)
    recorded = load_recorded_run(arguments.run_root, arguments.run_id)
    if not recorded:
        raise ValueError(f'No model turn was recorded for run "{arguments.run_id}".')
    cut = arguments.cut
    if arguments.cut_before_call is not None:
        cut = turn_of_call(recorded, arguments.cut_before_call)
        if cut is None:
            raise ValueError(f'No recorded turn made call "{arguments.cut_before_call}".')
    fidelity = await measure_fidelity(
        arguments.run_id,
        recorded,
        plan.live_model(),
        repeats=arguments.fidelity_repeats,
        threshold=arguments.fidelity_threshold,
    )
    report = await assess_replay_repair(
        arguments.run_root,
        arguments.run_id,
        runner=plan.runner,
        live_model=plan.live_model,
        gate=plan.gate,
        intervene=plan.intervene,
        cut=cut,
        fidelity=fidelity,
        repeats=arguments.repeats,
        allow_effects=arguments.allow_effects,
        side_effects=plan.side_effects,
        source_workspace=arguments.source_workspace,
        workspace_of=plan.workspace_of,
    )
    return {"fidelity": fidelity.model_dump(mode="json"), "replay": report.model_dump(mode="json")}


def _load_plan(spec: str) -> ReplayPlan:
    module_name, separator, attribute = spec.partition(":")
    if not separator or not module_name or not attribute:
        raise ValueError(f'--plan must be MODULE:ATTRIBUTE, got "{spec}".')
    try:
        found = getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError) as error:
        raise ValueError(
            f'--plan "{spec}" cannot be loaded: {type(error).__name__}: {error}'
        ) from error
    plan = found() if callable(found) and not isinstance(found, ReplayPlan) else found
    if not isinstance(plan, ReplayPlan):
        raise ValueError(f'--plan "{spec}" gave {type(plan).__name__}, not a ReplayPlan.')
    return plan


def _assess_repairs(arguments: argparse.Namespace) -> object:
    is_defective, _description = content_check(
        contains=arguments.contains, lacks=arguments.lacks, matches=arguments.matches
    )
    store = ArtifactStore(arguments.workspace, read_only=True)
    chosen = set(arguments.paths) if arguments.paths else set(store.paths())
    latest = {path: store.history(path)[-1] for path in store.paths()}

    def gate(state: Mapping[str, bytes]) -> bool:
        return not any(
            is_defective(content, latest[path]) for path, content in state.items() if path in chosen
        )

    return assess_state_repairs(
        arguments.run_root,
        arguments.workspace,
        arguments.run_id,
        gate,
        is_defective=is_defective,
        max_size=arguments.max_size,
    )


def _inspect_run(arguments: argparse.Namespace) -> object:
    return inspect_run(arguments.run_root, arguments.run_id)


def _diagnose_run(arguments: argparse.Namespace) -> object:
    return diagnose_run(arguments.run_root, arguments.run_id)


def _attribute_failure(arguments: argparse.Namespace) -> object:
    return attribute_failure(arguments.run_root, arguments.run_id, node_id=arguments.node)


def _decision_origin(arguments: argparse.Namespace) -> object:
    found = decision_origin(arguments.run_root, arguments.run_id, arguments.tool_call_id)
    if found is None:
        raise ValueError(
            f'Run "{arguments.run_id}" has no recorded model turn that issued call '
            f'"{arguments.tool_call_id}".'
        )
    return found


def _reasoning_layout(arguments: argparse.Namespace) -> object:
    found = reasoning_layout(
        arguments.run_root, arguments.run_id, arguments.tool_call_id, include_text=arguments.full
    )
    if found is None:
        raise ValueError(
            f'Run "{arguments.run_id}" has no recorded model turn that issued call '
            f'"{arguments.tool_call_id}".'
        )
    return found


def _attribute_defect(arguments: argparse.Namespace) -> object:
    is_defective, description = content_check(
        contains=arguments.contains,
        lacks=arguments.lacks,
        matches=arguments.matches,
        sha256=arguments.sha256,
    )
    return attribute_defect(
        arguments.run_root,
        arguments.relative_path,
        is_defective,
        strategy=arguments.strategy,
        check=description,
    )


def _attribute_result(arguments: argparse.Namespace) -> object:
    is_defective, description = result_check(
        contains=arguments.contains, lacks=arguments.lacks, matches=arguments.matches
    )
    return attribute_result_defect(
        arguments.run_root,
        arguments.run_id,
        is_defective,
        tool=arguments.tool,
        check=description,
        workspace=arguments.workspace,
    )


def _attribute_root_cause(arguments: argparse.Namespace) -> object:
    artifact_given = {
        name: getattr(arguments, f"artifact_{name}")
        for name in ("contains", "lacks", "matches", "sha256")
        if getattr(arguments, f"artifact_{name}") is not None
    }
    result_given = {
        name: getattr(arguments, f"result_{name}")
        for name in ("contains", "lacks", "matches")
        if getattr(arguments, f"result_{name}") is not None
    }
    artifact_check = content_check_for_lineage = None
    if artifact_given:
        artifact_check, content_check_for_lineage, _ = text_checks(**artifact_given)
    elif arguments.artifact:
        raise ValueError(
            "--artifact names a path to search but no artifact check was given: pass one of "
            "--artifact-contains, --artifact-lacks, --artifact-matches or --artifact-sha256."
        )
    result_check_function = result_check(**result_given)[0] if result_given else None
    state_gate: StateGate | None = None
    if arguments.assess_repairs:
        if content_check_for_lineage is None:
            raise ValueError("--assess-repairs needs an artifact check to decide what passes.")
        lineage_check = content_check_for_lineage

        def state_gate(state: Mapping[str, bytes]) -> bool:
            return not any(lineage_check(path, content) for path, content in state.items())

    return attribute_root_cause(
        arguments.run_root,
        arguments.run_id,
        workspace=arguments.workspace,
        artifact_checks=(
            dict.fromkeys(arguments.artifact, artifact_check) if artifact_check else None
        ),
        content_check=content_check_for_lineage,
        result_check=result_check_function,
        strategy=arguments.strategy,
        max_runs=arguments.max_runs,
        assume_fault=arguments.assume_fault,
        verify_records=arguments.verify_records,
        related_runs=arguments.related_run,
        trace_unchecked=arguments.trace_unchecked,
        include_verdicts=arguments.include_verdicts,
        include_approvals=arguments.include_approvals,
        orchestration_ids=arguments.orchestration,
        state_gate=state_gate,
    )


def _verify_evidence(arguments: argparse.Namespace) -> object:
    return verify_project_evidence(arguments.run_root, arguments.project_id)


def _prune_runs(arguments: argparse.Namespace) -> object:
    policy = RetentionPolicy(
        older_than_seconds=arguments.older_than_seconds,
        keep_most_recent=arguments.keep_most_recent,
        max_runs=arguments.max_runs,
        include_unfinished=arguments.include_unfinished,
        export_reports=arguments.export_reports,
    )
    return prune_run_root(
        arguments.run_root,
        policy,
        dry_run=not arguments.apply,
        anchor_path=arguments.anchor,
        signer=_checkpoint_signer(arguments) if arguments.key_file is not None else None,
    )


def _inventory(arguments: argparse.Namespace) -> object:
    policy = RetentionPolicy(
        older_than_seconds=arguments.older_than_seconds,
        keep_most_recent=arguments.keep_most_recent,
        max_runs=arguments.max_runs,
        include_unfinished=arguments.include_unfinished,
    )
    return inventory_run_root(arguments.run_root, policy, max_items=arguments.max_items)


def _anchor_tombstones(arguments: argparse.Namespace) -> object:
    return export_tombstone_anchor(arguments.run_root, arguments.destination)


def _verify_tombstones(arguments: argparse.Namespace) -> object:
    return verify_tombstone_anchor(arguments.run_root, arguments.anchor)


def _vacuum_telemetry(arguments: argparse.Namespace) -> object:
    database = arguments.run_root.resolve() / ".agent-telemetry" / "telemetry.sqlite3"
    if not database.is_file():
        raise ValueError(
            f'Run root "{arguments.run_root}" has no telemetry database at "{database}".'
        )
    store = TelemetryStore(arguments.run_root, read_only=not arguments.apply)
    try:
        return store.vacuum() if arguments.apply else store.maintenance_report()
    finally:
        store.close()


def _export_otlp(arguments: argparse.Namespace) -> object:
    signals = _signals(arguments.signals)
    headers = _headers(os.environ.get("OTEL_EXPORTER_OTLP_HEADERS", "").split(","))
    headers.update(_headers(arguments.header))
    store = TelemetryStore(arguments.run_root, read_only=True)
    try:
        run_ids = list(arguments.run_ids)
        trace_ids = [
            *arguments.trace_ids,
            *(graph_run_trace_id(run) for run in arguments.graph_runs),
        ]
        for trace_id in trace_ids:
            found = store.run_ids_for_trace(trace_id)
            if not found:
                raise ValueError(
                    f"No run in {arguments.run_root} recorded an event under {trace_id}."
                )
            run_ids.extend(run for run in found if run not in run_ids)
        if not run_ids:
            raise ValueError("Name what to export with --run-id, --graph-run or --trace-id.")
        dependencies = _graph_dependencies(arguments.run_root, arguments.graph_runs)
        if arguments.dry_run:
            return preview_export(store, run_ids, signals=signals, graph_dependencies=dependencies)
        endpoint = arguments.endpoint or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
        if not endpoint:
            raise ValueError("Give --endpoint or set OTEL_EXPORTER_OTLP_ENDPOINT.")
        exporter = OtlpHttpExporter(
            endpoint,
            headers=headers,
            timeout_seconds=arguments.timeout_seconds,
            compress=arguments.gzip,
        )
        ledger = (
            None
            if arguments.no_ledger
            else OtlpExportLedger(
                arguments.ledger or arguments.run_root / ".otlp-export-ledger.json"
            )
        )
        return export_runs(
            store,
            run_ids,
            exporter,
            signals=signals,
            graph_dependencies=dependencies,
            ledger=ledger,
        )
    finally:
        store.close()


class _CountingExporter:
    """Stands in for the exporter on a dry run: it keeps what it is given and sends nothing."""

    base_url = "dry-run://collector"

    def __init__(self) -> None:
        self.requests = 0
        self.records = 0

    def send(self, signal: str, payload: dict[str, Any]) -> None:
        self.requests += 1
        for resource in payload.get("resourceLogs", []):
            for block in resource.get("scopeLogs", []):
                self.records += len(block.get("logRecords", []))


def _export_otlp_evidence(arguments: argparse.Namespace) -> object:
    if not arguments.run_ids:
        raise ValueError("Name what to export with --run-id.")
    profile = EvidenceProfile(EvidenceSettings.load(arguments.profile))
    checkpointer = profile.checkpointer()
    telemetry = TelemetryStore(arguments.run_root, read_only=True)
    audit = AuditTranscriptStore(arguments.run_root, read_only=True)
    try:
        if arguments.dry_run:
            counting = _CountingExporter()
            report = export_evidence(
                telemetry,
                audit,
                arguments.run_ids,
                cast(Any, counting),
                checkpointer,
                arguments.run_root,
                audit_entries=not arguments.no_audit_entries,
            )
            return {
                "dry_run": True,
                "requests": counting.requests,
                "records": counting.records,
                "report": asdict(report),
            }
        endpoint = arguments.endpoint or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
        if not endpoint:
            raise ValueError("Give --endpoint or set OTEL_EXPORTER_OTLP_ENDPOINT.")
        headers = _headers(os.environ.get("OTEL_EXPORTER_OTLP_HEADERS", "").split(","))
        headers.update(_headers(arguments.header))
        exporter = OtlpHttpExporter(
            endpoint,
            headers=headers,
            timeout_seconds=arguments.timeout_seconds,
            compress=arguments.gzip,
        )
        ledger = (
            None
            if arguments.no_ledger
            else OtlpExportLedger(
                arguments.ledger or arguments.run_root / ".otlp-evidence-ledger.json"
            )
        )
        return asdict(
            export_evidence(
                telemetry,
                audit,
                arguments.run_ids,
                exporter,
                checkpointer,
                arguments.run_root,
                ledger=ledger,
                audit_entries=not arguments.no_audit_entries,
            )
        )
    finally:
        audit.close()
        telemetry.close()


def _graph_dependencies(
    run_root: Path, graph_run_ids: list[str]
) -> dict[str, dict[str, list[str]]]:
    if not graph_run_ids or not (run_root.resolve() / ".agent-runs").is_dir():
        return {}
    store = RunStateStore(run_root)
    dependencies: dict[str, dict[str, list[str]]] = {}
    for run_id in graph_run_ids:
        if not store.exists(run_id):
            continue
        graph = store.load(run_id).graph
        required: dict[str, list[str]] = {
            node["node_id"]: list(node.get("dependencies", [])) for node in graph.get("nodes", [])
        }
        for edge in graph.get("edges", []):
            if edge.get("enabled", True) and edge["child_node_id"] in required:
                if edge["parent_node_id"] not in required[edge["child_node_id"]]:
                    required[edge["child_node_id"]].append(edge["parent_node_id"])
        dependencies[run_id] = required
    return dependencies


def _signals(value: str) -> list[OtlpSignal]:
    chosen = [item.strip() for item in value.split(",") if item.strip()]
    unknown = [item for item in chosen if item not in SIGNALS]
    if unknown or not chosen:
        raise ValueError(f"--signals takes a subset of {', '.join(SIGNALS)}; got {value!r}.")
    return [signal for signal in SIGNALS if signal in chosen]


def _headers(items: list[str]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for item in items:
        if not item.strip():
            continue
        name, separator, value = item.partition("=")
        if not separator or not name.strip():
            raise ValueError(f"Header {item!r} must look like NAME=VALUE.")
        headers[name.strip()] = urllib.parse.unquote(value.strip())
    return headers


def _authority_matrix() -> object:
    from ..mcp.authority_matrix import authority_matrix

    return authority_matrix()


def _checkpoint_signer(arguments: argparse.Namespace) -> HmacSha256Signer | Ed25519Signer:
    key = arguments.key_file.read_text(encoding="utf-8").strip()
    if arguments.algorithm == "ed25519":
        return Ed25519Signer(key, signer_id=arguments.signer_id)
    return HmacSha256Signer(key, signer_id=arguments.signer_id or "hmac-sha256")


def _checkpoint_verifier(arguments: argparse.Namespace) -> object:
    if arguments.keyring is not None:
        return KeyRing.from_file(arguments.keyring).verifier()
    if arguments.public_key_file is not None:
        public = arguments.public_key_file.read_text(encoding="utf-8").strip()
        return Ed25519Signer(public_key=public, signer_id=arguments.signer_id)
    if arguments.key_file is None:
        raise ValueError(
            "verify-checkpoints needs one of --key-file, --public-key-file or --keyring to "
            "know which key to trust; none was given."
        )
    return _checkpoint_signer(arguments)


def _pruned_lookup(arguments: argparse.Namespace, signer: object) -> object:
    verifier = signer if arguments.require_signed_tombstones else None
    return pruned_heads_lookup(arguments.run_root, verifier)


def _checkpoint_run(arguments: argparse.Namespace) -> object:
    signer = _checkpoint_signer(arguments)
    telemetry = TelemetryStore(arguments.run_root, read_only=True)
    audit = AuditTranscriptStore(arguments.run_root, read_only=True)
    try:
        return export_run_head_checkpoint(
            telemetry,
            audit,
            arguments.run_id,
            signer,
            arguments.destination,
            pruned_lookup=_pruned_lookup(arguments, signer),
        )
    finally:
        telemetry.close()
        audit.close()


def _verify_checkpoints(arguments: argparse.Namespace) -> object:
    signer = _checkpoint_verifier(arguments)
    source = arguments.checkpoint_file
    if source.is_dir():
        source = checkpoint_path(source, arguments.run_id)
    telemetry = TelemetryStore(arguments.run_root, read_only=True)
    audit = AuditTranscriptStore(arguments.run_root, read_only=True)
    try:
        return check_run_heads(
            telemetry,
            audit,
            arguments.run_id,
            source,
            signer,
            pruned_lookup=_pruned_lookup(arguments, signer),
        )
    finally:
        telemetry.close()
        audit.close()


def _verify_run_evidence(arguments: argparse.Namespace) -> object:
    profile = EvidenceProfile(EvidenceSettings.load(arguments.profile))
    telemetry = TelemetryStore(arguments.run_root, read_only=True)
    audit = AuditTranscriptStore(arguments.run_root, read_only=True)
    try:
        report = profile.verify_stores(arguments.run_root, telemetry, audit, arguments.run_id)
        return triage(report) if arguments.triage else report
    finally:
        telemetry.close()
        audit.close()


def _quality(arguments: argparse.Namespace) -> object:
    return check_source_quality(
        arguments.checkout_root,
        check_format=not arguments.no_format_check,
    )


_VERDICT_FIELDS = (
    "ok",
    "valid",
    "passed",
    "telemetry_chain_valid",
    "audit_chain_valid",
    "artifact_history_valid",
    "verified",
    "clean",
)


def _prune_reasoning(arguments: argparse.Namespace) -> object:
    policy = ReasoningRetentionPolicy(
        older_than_seconds=arguments.older_than_seconds,
        keep_first_turns=arguments.keep_first,
        keep_last_turns=arguments.keep_last,
        **({"keep_tools": arguments.keep_tools} if arguments.keep_tools else {}),
        keep_failed_runs=not arguments.include_failed_runs,
        excerpt_chars=arguments.excerpt_chars,
    )
    return prune_reasoning(arguments.run_root, arguments.run_id, policy, apply=arguments.apply)


def _calibrate_verifier(arguments: argparse.Namespace) -> object:
    gold = [GoldItem.model_validate(item) for item in _read_json_list(arguments.gold)]
    outcomes = [
        VerifierOutcome.model_validate(item) for item in _read_json_list(arguments.outcomes)
    ]
    requirements = CalibrationRequirements.model_validate_json(
        arguments.requirements.read_text(encoding="utf-8")
    )
    panel = None
    if arguments.panel is not None:
        raw = json.loads(arguments.panel.read_text(encoding="utf-8"))
        panel = fit_panel(
            gold,
            {
                name: [VerifierOutcome.model_validate(item) for item in items]
                for name, items in raw.items()
            },
        )
    record = calibrate_verifier(
        arguments.verifier_id,
        arguments.subject_sha256,
        gold,
        outcomes,
        resamples=arguments.resamples,
        seed=arguments.seed,
        max_false_accept=arguments.max_false_accept,
        panel=panel,
    )
    if arguments.signing_key_file is not None:
        key = arguments.signing_key_file.read_text(encoding="utf-8").strip()
        record = record.signed_by(Ed25519Signer(key, signer_id=arguments.signer_id))
    problems = calibration_problems(
        record,
        requirements,
        verifier_id=arguments.verifier_id,
        subject_sha256=arguments.subject_sha256,
    )
    stored = None
    if arguments.out is not None:
        CalibrationRegistry(arguments.out).put(record)
        stored = str(arguments.out)
    return CalibrationOutcome(
        ok=not problems, problems=problems, digest=record.digest, stored_in=stored, record=record
    )


def _approver_report(arguments: argparse.Namespace) -> object:
    edges = tuple(arguments.bucket_edges) if arguments.bucket_edges else DEFAULT_BUCKET_EDGES
    return attention_report(
        canary_outcomes(arguments.run_root, arguments.run_id),
        bucket_edges=edges,
        run_id=arguments.run_id,
    )


def _load_callable(spec: str, flag: str) -> Any:
    module_name, separator, attribute = spec.partition(":")
    if not separator or not module_name or not attribute:
        raise ValueError(f'{flag} must be MODULE:ATTRIBUTE, got "{spec}".')
    try:
        return getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError) as error:
        raise ValueError(
            f'{flag} "{spec}" cannot be loaded: {type(error).__name__}: {error}'
        ) from error


def _cosign_run(arguments: argparse.Namespace) -> object:
    log = Ed25519Signer(
        arguments.log_key_file.read_text(encoding="utf-8").strip(),
        signer_id=arguments.log_signer_id,
    )
    witnesses = []
    for item in arguments.witness:
        name, separator, path = item.partition("=")
        if not separator or not name.strip() or not path.strip():
            raise ValueError(f'--witness "{item}" is not ID=KEYFILE.')
        key = Path(path).read_text(encoding="utf-8").strip()
        witnesses.append(
            CosigningWitness(
                Ed25519Signer(key, signer_id=name.strip()),
                log.verifier(),
                arguments.witness_state / name.strip(),
            )
        )
    telemetry = TelemetryStore(arguments.run_root, read_only=True)
    audit = AuditTranscriptStore(arguments.run_root, read_only=True)
    try:
        results = cosign_run(telemetry, audit, arguments.run_id, log, witnesses, arguments.store)
    finally:
        audit.close()
        telemetry.close()
    refused = [
        f"{item.witness_id} refused {kind}: {item.refusal}"
        for kind, outcomes in results.items()
        for item in outcomes
        if item.cosignature is None
    ]
    if refused:
        raise ValueError("; ".join(refused))
    return {
        kind: [item.cosignature.model_dump(mode="json") for item in outcomes if item.cosignature]
        for kind, outcomes in results.items()
    }


def _verify_cosignatures(arguments: argparse.Namespace) -> object:
    ring = KeyRing.from_file(arguments.keyring)
    sink = FileCheckpointSink(arguments.store)
    telemetry = TelemetryStore(arguments.run_root, read_only=True)
    audit = AuditTranscriptStore(arguments.run_root, read_only=True)
    try:
        hashes = run_hashes(telemetry, audit, arguments.run_id)
    finally:
        audit.close()
        telemetry.close()
    verdicts = {}
    for kind in STORES:
        name = tree_head_name(arguments.run_id, kind)
        verdicts[kind] = verify_cosignatures(
            name, sink.read_all(name), ring, hashes[kind], arguments.required
        )
    failed = [f"{kind}: {item.detail}" for kind, item in verdicts.items() if not item.ok]
    if failed:
        raise ValueError("; ".join(failed))
    return {kind: item.model_dump(mode="json") for kind, item in verdicts.items()}


def _export_prov(arguments: argparse.Namespace) -> object:
    document = export_prov(arguments.run_root, arguments.run_id, arguments.workspace)
    check = check_prov(document)
    if arguments.out is not None:
        arguments.out.write_text(json.dumps(document, indent=2, sort_keys=True), encoding="utf-8")
    if not check.ok:
        raise ValueError(
            f"The PROV document has {len(check.problems)} dangling reference(s): "
            + "; ".join(item.detail for item in check.problems[:5])
        )
    return check if arguments.out is not None else document


def _judge_trail(arguments: argparse.Namespace) -> object:
    ask = _load_callable(arguments.ask, "--ask")
    if not callable(ask):
        raise ValueError(f'--ask "{arguments.ask}" is not a function from a prompt to text.')
    trace = (
        run_trace(arguments.run_root, arguments.trace)
        if arguments.run_root is not None
        else load_trace(Path(arguments.trace))
    )
    return judge_trace(trace, ask, arguments.categories)


def _score_trail(arguments: argparse.Namespace) -> object:
    gold = [load_annotation(item) for item in sorted(arguments.gold.glob("*.json"))]
    if not gold:
        raise ValueError(f"No annotation file (*.json) is in {arguments.gold}.")
    loaded = json.loads(arguments.predictions.read_text(encoding="utf-8"))
    items = loaded if isinstance(loaded, list) else [loaded]
    return score_trail(gold, [TrailPrediction.model_validate(item) for item in items])


def _calibrate_matcher(arguments: argparse.Namespace) -> object:
    if arguments.pairs is not None:
        loaded = json.loads(arguments.pairs.read_text(encoding="utf-8"))
        if not isinstance(loaded, list):
            raise ValueError(f"{arguments.pairs} must hold a list of labelled pairs.")
        pairs = [LabelledPair.model_validate(item) for item in loaded]
        source = f"pairs:{arguments.pairs.name}"
    elif arguments.spec is not None and arguments.results is not None:
        spec = BenchSpec.model_validate_json(arguments.spec.read_text(encoding="utf-8"))
        results = [TaskResult.model_validate(item) for item in _read_json_list(arguments.results)]
        pairs = pairs_from_bench(spec, results)
        source = f"bench:{spec.spec_id}"
    else:
        raise ValueError("Give --pairs, or both --spec and --results.")
    record = calibrate_matcher(
        pairs,
        min_precision=arguments.min_precision,
        min_per_class=arguments.min_per_class,
        source=source,
    )
    if arguments.out is not None:
        arguments.out.write_text(record.model_dump_json(indent=2), encoding="utf-8")
    return record


def _estimate_families(arguments: argparse.Namespace) -> object:
    loaded = json.loads(arguments.panels.read_text(encoding="utf-8"))
    if not isinstance(loaded, list) or not all(isinstance(item, list) for item in loaded):
        raise ValueError(f"{arguments.panels} must hold a list of panels, each a list of groups.")
    panels = [[PanelCandidate.model_validate(group) for group in panel] for panel in loaded]
    return estimate_families(
        panels, agreement=arguments.agreement, min_findings=arguments.min_findings
    )


def _audit_assumptions(arguments: argparse.Namespace) -> object:
    extractors: list[Any] = [RuleExtractor(include_numbers=arguments.include_numbers)]
    for spec in arguments.ask:
        function = _load_callable(spec, "--ask")
        if not callable(function):
            raise ValueError(f'--ask "{spec}" is not a function from a prompt to text.')
        extractors.append(ModelExtractor(spec.partition(":")[2], function))
    families = _named_families(arguments.family)
    if arguments.structure:
        extractors.append(StructuralExtractor())
    if arguments.reasoning:
        extractors.append(ReasoningCueExtractor.from_run(arguments.run_root, arguments.run_id))
    calibration = (
        MatcherCalibration.model_validate_json(
            arguments.calibration.read_text(encoding="utf-8")
        ).verified()
        if arguments.calibration is not None
        else None
    )
    frozen = load_frozen_catalog(arguments.workspace, arguments.run_id)
    audit = audit_run(
        arguments.run_root,
        arguments.workspace,
        arguments.run_id,
        extractors,
        request_text=arguments.request.read_text(encoding="utf-8"),
        given=[item.read_text(encoding="utf-8") for item in arguments.given],
        requirement_ids=[] if frozen is None else [item.id for item in frozen.catalog.requirements],
        consensus=arguments.consensus,
        threshold=arguments.threshold,
        with_catalog=not arguments.without_catalog,
        families=families,
        thresholds=None if calibration is None else calibration.thresholds,
        calibration_sha256=None if calibration is None else calibration.digest,
    )
    if not arguments.propose:
        return audit
    return {
        "audit": audit.model_dump(mode="json"),
        "proposals": [item.model_dump(mode="json") for item in proposals_from_audit(audit)],
    }


def _named_families(items: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for item in items:
        name, separator, family = item.partition("=")
        if not separator or not name.strip() or not family.strip():
            raise ValueError(f'--family "{item}" is not NAME=FAMILY.')
        found[name.strip()] = family.strip()
    return found


async def _sample_decision(arguments: argparse.Namespace) -> object:
    found = _load_callable(arguments.model, "--model")
    model = found() if callable(found) and not hasattr(found, "next_turn") else found
    if not hasattr(model, "next_turn"):
        raise ValueError(f'--model "{arguments.model}" gave {type(model).__name__}, not a model.')
    return await sample_decision(
        arguments.run_root,
        arguments.run_id,
        arguments.turn,
        model,
        samples=arguments.samples,
    )


def _build_assumption_bench(arguments: argparse.Namespace) -> object:
    spec = BenchSpec.model_validate_json(arguments.spec.read_text(encoding="utf-8"))
    tasks = build_tasks(spec, control=not arguments.no_control)
    arguments.out.write_text(
        json.dumps([item.model_dump(mode="json") for item in tasks], indent=2), encoding="utf-8"
    )
    return {"spec_id": spec.spec_id, "tasks": len(tasks), "written_to": str(arguments.out)}


def _score_assumption_bench(arguments: argparse.Namespace) -> object:
    spec = BenchSpec.model_validate_json(arguments.spec.read_text(encoding="utf-8"))
    results = [TaskResult.model_validate(item) for item in _read_json_list(arguments.results)]
    return score_bench(spec, results)


def _verify_delegation(arguments: argparse.Namespace) -> object:
    chain = [DelegationReceipt.model_validate(item) for item in _read_json_list(arguments.chain)]
    at = None if arguments.at is None else datetime.fromisoformat(arguments.at)
    if at is not None and at.tzinfo is None:
        raise ValueError(f'--at "{arguments.at}" needs a UTC offset.')
    return verify_chain(
        chain, KeyRing.from_file(arguments.keyring), at=at, revoked=arguments.revoked
    )


def _plan_view(arguments: argparse.Namespace) -> object:
    plan = ApprovalPlan.model_validate_json(arguments.plan.read_text(encoding="utf-8"))
    return {
        "plan_id": plan.plan_id,
        "plan_sha256": plan.digest,
        "rendered_sha256": rendered_sha256(plan),
        "total_calls": plan.total_calls,
        "text": render_plan(plan),
    }


def _read_json_list(path: Path) -> list[Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, list):
        raise ValueError(f'"{path}" must hold a JSON list, got {type(value).__name__}.')
    return value


def _exit_status(result: object) -> int:
    negative = any(getattr(result, name, True) is False for name in _VERDICT_FIELDS)
    return EXIT_NEGATIVE_VERDICT if negative else EXIT_OK


def _to_json(value: object) -> object:
    model_dump = getattr(value, "model_dump", None)
    return model_dump(mode="json") if callable(model_dump) else value


if __name__ == "__main__":
    raise SystemExit(main())
