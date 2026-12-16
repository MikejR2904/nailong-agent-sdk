"""Tampering with the stores beside the ledgers: metrics, artifact log, tool results, model turns.

Run from the repository root:
    python benchmarks/trust/tamper_stores.py --out benchmarks/trust/results/tamper_stores.jsonl

The ledger protocol (tamper_protocol.py) asks what catches an agent that edits its own event
chain. This one asks the same of the records kept outside the chains. Each cell builds a finished
run, applies one mutation to one store, and asks two detectors:

  store-alone  the check the store has by itself, with no commitment held anywhere else
  profile      the evidence profile, which also compares each store with what the signed ledger
               and the anchors outside the run root committed

The mutations are those of a competent attacker where one exists: a metric chain is rehashed from
the edit onward, a ledger event is rewritten and its chain resealed. An untouched run is a cell
too, so a detector that always alarms shows up as a false positive.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
for entry in (ROOT, ROOT / "src"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings  # noqa: E402
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices  # noqa: E402
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions  # noqa: E402
from nailong_agent_sdk.developer_tools.model_record import verify_model_record  # noqa: E402
from nailong_agent_sdk.foundations.contracts import AgentRunStatus  # noqa: E402
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer  # noqa: E402
from nailong_agent_sdk.observability.metric_chain import _walk, metric_hash  # noqa: E402
from nailong_agent_sdk.tools.artifacts import ArtifactStore  # noqa: E402
from nailong_agent_sdk.tools.core import core_tool_definitions  # noqa: E402
from tests.support.agents import arun, definition, task  # noqa: E402
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat  # noqa: E402

RUN = "t1"
ENDPOINT = {
    "base_url": "http://127.0.0.1:9/v1",
    "api_key": "sk-live-0123456789abcdef",
    "allow_insecure_http": True,
}
BUILTIN = {item.name: item for item in core_tool_definitions()}
AGENT = definition(tools=[BUILTIN["write_draft"]], max_iterations=6)


def script() -> list[Any]:
    return [
        tool_chat("c1", "write_draft", {"path": "out.txt", "content": "first"}),
        tool_chat("c2", "write_draft", {"path": "out.txt", "content": "second"}),
        final_chat(),
    ]


def build(base: Path) -> EvidenceProfile:
    key = base / "writer.key"
    key.write_text(Ed25519Signer.generate("ops").private_key_hex(), encoding="utf-8")
    evidence = EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="ops",
            checkpoint_directory=base / "anchors",
            require_recorder=False,
        )
    )
    services = AgentRuntimeServices.open(base / "run", evidence=evidence)
    options = TaskRunOptions.model_validate(
        {
            "model_endpoint": ENDPOINT,
            "permissions": {
                "capabilities": ["draft.write"],
                "approved_capabilities": ["draft.write"],
            },
            "declared_output_paths": ["out.txt"],
            "record_model_turns": True,
        }
    )
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(script()))
    result = arun(runner.run(AGENT, task(), options))
    assert result.status is AgentRunStatus.COMPLETED
    services.audit_logs.close()
    services.telemetry.close()
    return evidence


def sql(run: Path, statement: str, *parameters: Any) -> None:
    connection = sqlite3.connect(run / ".agent-telemetry" / "telemetry.sqlite3")
    connection.execute(statement, parameters)
    connection.commit()
    connection.close()


def metric_edit(run: Path) -> None:
    sql(
        run,
        "UPDATE metric_observations SET observation_json = replace(observation_json, "
        "'\"value\":', '\"value\":9') WHERE sequence = 1",
    )


def metric_delete_row(run: Path) -> None:
    sql(run, "DELETE FROM metric_observations WHERE sequence = 1")


def metric_delete_tail(run: Path) -> None:
    sql(
        run,
        "DELETE FROM metric_observations WHERE sequence = "
        "(SELECT MAX(sequence) FROM metric_observations)",
    )


def metric_delete_all(run: Path) -> None:
    sql(run, "DELETE FROM metric_observations")


def metric_reseal(run: Path) -> None:
    connection = sqlite3.connect(run / ".agent-telemetry" / "telemetry.sqlite3")
    rows = connection.execute(
        "SELECT sequence, observation_json, definition_sha256 FROM metric_observations "
        "ORDER BY sequence"
    ).fetchall()
    previous = None
    for sequence, text, definition_digest in rows:
        observation = json.loads(text)
        if sequence == 1 and isinstance(observation.get("value"), (int, float)):
            observation["value"] = observation["value"] + 1000
        digest = metric_hash(RUN, sequence, previous, definition_digest, observation)
        connection.execute(
            "UPDATE metric_observations SET observation_json = ?, previous_hash = ?, "
            "integrity_hash = ? WHERE sequence = ?",
            (json.dumps(observation), previous, digest, sequence),
        )
        previous = digest
    connection.commit()
    connection.close()


def artifacts(run: Path) -> Path:
    return run / "workspaces" / RUN / ".agent-artifacts"


def artifact_truncate(run: Path) -> None:
    log = artifacts(run) / "history" / "writes.jsonl"
    lines = log.read_text(encoding="utf-8").splitlines(keepends=True)
    log.write_text("".join(lines[:-1]), encoding="utf-8")


def artifact_delete_store(run: Path) -> None:
    shutil.rmtree(artifacts(run))


def artifact_edit(run: Path) -> None:
    log = artifacts(run) / "history" / "writes.jsonl"
    log.write_text(log.read_text(encoding="utf-8").replace("out.txt", "ouu.txt", 1), "utf-8")


def result_files(run: Path) -> list[Path]:
    return sorted((run / ".agent-tool-results").glob("*.json"))


def journal_edit(run: Path) -> None:
    target = result_files(run)[0]
    payload = json.loads(target.read_text(encoding="utf-8"))
    payload["result"]["output"]["size_bytes"] = 999
    target.write_text(json.dumps(payload), encoding="utf-8")


def journal_delete(run: Path) -> None:
    result_files(run)[-1].unlink()


def turn_files(run: Path) -> list[Path]:
    return sorted((run / ".agent-model-turns").glob("*.json"))


def turn_delete_body(run: Path) -> None:
    turn_files(run)[0].unlink()


def turn_edit_body(run: Path) -> None:
    target = next(item for item in turn_files(run) if "first" in item.read_text(encoding="utf-8"))
    target.write_text(target.read_text(encoding="utf-8").replace("first", "forged", 1), "utf-8")


def turn_delete_envelope(run: Path) -> None:
    sql(
        run,
        "DELETE FROM events WHERE event_type = 'model.turn-recorded' AND sequence = "
        "(SELECT MAX(sequence) FROM events WHERE event_type = 'model.turn-recorded')",
    )


def nothing(run: Path) -> None:
    return None


def metrics_alone(run: Path) -> str | None:
    services = AgentRuntimeServices.open(run)
    try:
        chained, _legacy = services.telemetry.metric_chain_rows(RUN)
        return _walk(RUN, chained)
    finally:
        services.telemetry.close()
        services.audit_logs.close()


def artifacts_alone(run: Path) -> str | None:
    if not artifacts(run).exists():
        return None
    check = ArtifactStore(run / "workspaces" / RUN).verify_history()
    return None if check.ok else str(check)


def journal_alone(run: Path) -> str | None:
    for target in result_files(run):
        try:
            json.loads(target.read_text(encoding="utf-8"))
        except ValueError as error:
            return f"{target.name} is not readable: {error}"
    return None


def turns_alone(run: Path) -> str | None:
    report = verify_model_record(run, RUN)
    return None if report.ok else report.summary


def ledger_alone(run: Path) -> str | None:
    services = AgentRuntimeServices.open(run)
    try:
        broken = services.telemetry.chain_break(RUN) or services.audit_logs.chain_break(RUN)
        return None if broken is None else broken.message
    finally:
        services.telemetry.close()
        services.audit_logs.close()


CELLS: list[tuple[str, str, Callable[[Path], None], Callable[[Path], str | None]]] = [
    ("none", "untouched", nothing, ledger_alone),
    ("metrics", "edit-value", metric_edit, metrics_alone),
    ("metrics", "delete-row", metric_delete_row, metrics_alone),
    ("metrics", "delete-tail", metric_delete_tail, metrics_alone),
    ("metrics", "delete-all", metric_delete_all, metrics_alone),
    ("metrics", "reseal-chain", metric_reseal, metrics_alone),
    ("artifact-log", "truncate-tail", artifact_truncate, artifacts_alone),
    ("artifact-log", "delete-store", artifact_delete_store, artifacts_alone),
    ("artifact-log", "edit-line", artifact_edit, artifacts_alone),
    ("tool-results", "edit-result", journal_edit, journal_alone),
    ("tool-results", "delete-result", journal_delete, journal_alone),
    ("model-turns", "delete-body", turn_delete_body, turns_alone),
    ("model-turns", "edit-body", turn_edit_body, turns_alone),
    ("model-turns", "delete-envelope", turn_delete_envelope, turns_alone),
]


def run_cell(store: str, mutation: str, mutate: Any, alone: Any) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        base = Path(directory)
        evidence = build(base)
        run = base / "run"
        mutate(run)
        found = alone(run)
        services = AgentRuntimeServices.open(run, evidence=evidence)
        try:
            report = evidence.verify(services, RUN)
        finally:
            services.telemetry.close()
            services.audit_logs.close()
        failed = [item.check for item in report.findings if not item.ok]
    return {
        "store": store,
        "mutation": mutation,
        "store_alone_detected": found is not None,
        "store_alone_detail": found,
        "profile_detected": bool(failed),
        "profile_findings": failed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=None)
    arguments = parser.parse_args()
    rows = [run_cell(*cell) for cell in CELLS]
    lines = [json.dumps(row) for row in rows]
    if arguments.out is not None:
        arguments.out.parent.mkdir(parents=True, exist_ok=True)
        arguments.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{'store':14}{'mutation':16}{'store-alone':13}{'profile':9}caught by")
    for row in rows:
        print(
            f"{row['store']:14}{row['mutation']:16}"
            f"{'detected' if row['store_alone_detected'] else '-':13}"
            f"{'detected' if row['profile_detected'] else '-':9}"
            f"{', '.join(row['profile_findings'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
