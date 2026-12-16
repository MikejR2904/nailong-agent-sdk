# Copyright (c) 2026 David Michael Indraputra

"""Export a run's provenance as W3C PROV-JSON, with the delegation chain and the approvals in it."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import Field

from ..agent.model_recording import MODEL_TURN_EVENT
from ..foundations.contracts import StrictModel
from ..integrations.observer import (
    FRAMEWORK_COMPLETED_EVENT,
    FRAMEWORK_FAILED_EVENT,
    FRAMEWORK_STARTED_EVENT,
)
from ..memory.context_projection import FileToolResultJournal
from ..tools.artifacts import ArtifactStore
from ..tools.delegation_receipts import DELEGATION_ACCEPTED_EVENT
from .attribute_lineage import _entries
from .decision_records import _events, approval_records

PROV_NAMESPACE = "https://nailong-agent-sdk.invalid/prov#"
_SECTIONS = ("entity", "activity", "agent")
_RELATIONS: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "wasGeneratedBy": (("prov:entity", "entity"), ("prov:activity", "activity")),
    "used": (("prov:activity", "activity"), ("prov:entity", "entity")),
    "wasAssociatedWith": (("prov:activity", "activity"), ("prov:agent", "agent")),
    "wasAttributedTo": (("prov:entity", "entity"), ("prov:agent", "agent")),
    "wasDerivedFrom": (("prov:generatedEntity", "entity"), ("prov:usedEntity", "entity")),
    "wasInformedBy": (("prov:informed", "activity"), ("prov:informant", "activity")),
    "actedOnBehalfOf": (("prov:delegate", "agent"), ("prov:responsible", "agent")),
}


class ProvProblem(StrictModel):
    """One way an exported document is not a well-formed PROV-JSON document."""

    relation: str
    identifier: str
    field: str
    detail: str


class ProvCheck(StrictModel):
    """Whether every relation of an exported document names things the document defines."""

    ok: bool
    entities: int = Field(ge=0)
    activities: int = Field(ge=0)
    agents: int = Field(ge=0)
    relations: int = Field(ge=0)
    problems: list[ProvProblem] = Field(default_factory=list)


def export_prov(run_root: Path, run_id: str, workspace: Path | None = None) -> dict[str, Any]:
    """The provenance of one run as PROV-JSON: what produced what, who did it, who allowed it.

    ``workspace`` is where the run kept its artifact store; without it no artifact versions are
    listed."""

    document = _Document(run_id)
    run_root = Path(run_root)
    document.agent(f"run/{run_id}", {"prov:type": "prov:SoftwareAgent", "nailong:role": "agent"})
    _delegation(document, run_root, run_id)
    _model_turns(document, run_root, run_id)
    _tool_calls(document, run_root, run_id)
    _framework(document, run_root, run_id)
    _approvals(document, run_root, run_id)
    if workspace is not None:
        _artifacts(document, Path(workspace))
    return document.body


def check_prov(document: Mapping[str, Any]) -> ProvCheck:
    """Check that each relation names an identifier of the right kind that the document defines."""

    problems: list[ProvProblem] = []
    defined = {name: set(document.get(name, {})) for name in _SECTIONS}
    count = 0
    for relation, (left, right) in _RELATIONS.items():
        for identifier, record in dict(document.get(relation, {})).items():
            count += 1
            for field, section in (left, right):
                target = record.get(field) if isinstance(record, Mapping) else None
                if not isinstance(target, str):
                    problems.append(
                        ProvProblem(
                            relation=relation,
                            identifier=identifier,
                            field=field,
                            detail=f'{relation} "{identifier}" has no "{field}".',
                        )
                    )
                elif target not in defined[section]:
                    problems.append(
                        ProvProblem(
                            relation=relation,
                            identifier=identifier,
                            field=field,
                            detail=f'{relation} "{identifier}" names {section} "{target}" '
                            "that the document does not define.",
                        )
                    )
    return ProvCheck(
        ok=not problems,
        entities=len(defined["entity"]),
        activities=len(defined["activity"]),
        agents=len(defined["agent"]),
        relations=count,
        problems=problems,
    )


class _Document:
    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self.body: dict[str, Any] = {
            "prefix": {"nailong": PROV_NAMESPACE},
            **{name: {} for name in _SECTIONS},
            **{name: {} for name in _RELATIONS},
        }
        self._count = 0

    def _put(self, section: str, local: str, attributes: Mapping[str, Any]) -> str:
        identifier = f"nailong:{local}"
        if identifier not in self.body[section]:
            self.body[section][identifier] = {k: v for k, v in attributes.items() if v is not None}
        return identifier

    def entity(self, local: str, attributes: Mapping[str, Any] | None = None) -> str:
        return self._put("entity", local, attributes or {})

    def activity(self, local: str, attributes: Mapping[str, Any] | None = None) -> str:
        return self._put("activity", local, attributes or {})

    def agent(self, local: str, attributes: Mapping[str, Any] | None = None) -> str:
        return self._put("agent", local, attributes or {})

    def relate(self, relation: str, first: str, second: str, **attributes: Any) -> None:
        (left, _), (right, _) = _RELATIONS[relation]
        self._count += 1
        key = f"_:{relation}{self._count}"
        record = {left: first, right: second}
        record.update({k: v for k, v in attributes.items() if v is not None})
        self.body[relation][key] = record


def _delegation(document: _Document, run_root: Path, run_id: str) -> None:
    run_agent = f"nailong:run/{run_id}"
    for event in _events(run_root, run_id, {DELEGATION_ACCEPTED_EVENT}):
        chain = event.payload.get("chain")
        if not isinstance(chain, list):
            continue
        for receipt in chain:
            if not isinstance(receipt, Mapping):
                continue
            issuer_org, subject = receipt.get("issuer_org"), receipt.get("subject")
            subject_org = receipt.get("subject_org")
            if not isinstance(issuer_org, str) or not isinstance(subject, str):
                continue
            responsible = document.agent(
                f"org/{issuer_org}", {"prov:type": "prov:Organization", "nailong:org": issuer_org}
            )
            delegate = document.agent(
                f"agent/{subject}",
                {"prov:type": "prov:SoftwareAgent", "nailong:org": subject_org},
            )
            scope = receipt.get("scope")
            document.relate(
                "actedOnBehalfOf",
                delegate,
                responsible,
                **{
                    "prov:type": "nailong:delegation-receipt",
                    "nailong:floor": receipt.get("floor"),
                    "nailong:max_side_effect": (
                        scope.get("max_side_effect") if isinstance(scope, Mapping) else None
                    ),
                    "nailong:signer_id": receipt.get("signer_id"),
                    "nailong:parent_sha256": receipt.get("parent_sha256"),
                },
            )
        leaf = chain[-1] if chain and isinstance(chain[-1], Mapping) else None
        if leaf is not None and isinstance(leaf.get("subject"), str):
            document.relate(
                "actedOnBehalfOf",
                run_agent,
                f"nailong:agent/{leaf['subject']}",
                **{"prov:type": "nailong:run-leaf"},
            )


def _model_turns(document: _Document, run_root: Path, run_id: str) -> None:
    run_agent = f"nailong:run/{run_id}"
    previous: str | None = None
    for event in _events(run_root, run_id, {MODEL_TURN_EVENT}):
        payload = event.payload
        turn = payload.get("turn")
        if not isinstance(turn, int):
            continue
        activity = document.activity(
            f"turn/{turn}",
            {
                "prov:type": "nailong:model-turn",
                "nailong:model": payload.get("model"),
                "nailong:provider": payload.get("provider"),
                "nailong:envelope_sha256": payload.get("envelope_sha256"),
            },
        )
        model = document.agent(
            f"model/{payload.get('provider') or 'unknown'}/{payload.get('model') or 'unknown'}",
            {"prov:type": "prov:SoftwareAgent", "nailong:role": "model"},
        )
        document.relate("wasAssociatedWith", activity, model)
        document.relate("wasAssociatedWith", activity, run_agent)
        request = payload.get("request_sha256")
        if isinstance(request, str):
            document.relate("used", activity, document.entity(f"request/{request}"))
        response = payload.get("response_sha256")
        if isinstance(response, str):
            body = document.entity(f"response/{response}", {"prov:type": "nailong:model-response"})
            document.relate("wasGeneratedBy", body, activity)
            document.relate("wasAttributedTo", body, model)
        reasoning = payload.get("reasoning_sha256")
        if isinstance(reasoning, str):
            body = document.entity(
                f"reasoning/{reasoning}",
                {
                    "prov:type": "nailong:model-reasoning",
                    "nailong:kind": payload.get("reasoning_kind"),
                },
            )
            document.relate("wasGeneratedBy", body, activity)
        if previous is not None:
            document.relate("wasInformedBy", activity, previous)
        previous = activity


def _framework(document: _Document, run_root: Path, run_id: str) -> None:
    ended: dict[str, Any] = {}
    started: dict[str, Any] = {}
    for event in _events(
        run_root,
        run_id,
        {FRAMEWORK_STARTED_EVENT, FRAMEWORK_COMPLETED_EVENT, FRAMEWORK_FAILED_EVENT},
    ):
        key = event.payload.get("framework_run_id")
        if isinstance(key, str):
            (started if event.event_type == FRAMEWORK_STARTED_EVENT else ended)[key] = event
    for key, event in {**started, **ended}.items():
        payload = event.payload
        done = key in ended
        activity = document.activity(
            f"framework/{key}",
            {
                "prov:type": f"nailong:framework-{payload.get('kind', 'run')}",
                "nailong:name": payload.get("name"),
                "nailong:langgraph_node": payload.get("langgraph_node"),
                "nailong:duration_ms": payload.get("duration_ms"),
                "nailong:failed": event.event_type == FRAMEWORK_FAILED_EVENT or None,
                "nailong:unfinished": None if done else True,
                "nailong:input_sha256": payload.get("input_sha256"),
                "nailong:output_sha256": payload.get("output_sha256"),
                "nailong:input_tokens": payload.get("gen_ai.usage.input_tokens"),
                "nailong:output_tokens": payload.get("gen_ai.usage.output_tokens"),
            },
        )
        framework = document.agent(
            f"framework/{payload.get('framework', 'framework')}",
            {"prov:type": "prov:SoftwareAgent", "nailong:role": "framework"},
        )
        document.relate("wasAssociatedWith", activity, framework)
        model = payload.get("gen_ai.response.model") or payload.get("name")
        if payload.get("kind") == "llm" and model:
            document.relate(
                "wasAssociatedWith",
                activity,
                document.agent(
                    f"model/{payload.get('gen_ai.provider.name') or 'unknown'}/{model}",
                    {"prov:type": "prov:SoftwareAgent", "nailong:role": "model"},
                ),
            )
        parent = payload.get("parent_run_id")
        if isinstance(parent, str) and parent in {**started, **ended}:
            document.relate("wasInformedBy", activity, document.activity(f"framework/{parent}"))


def _tool_calls(document: _Document, run_root: Path, run_id: str) -> None:
    if not (run_root / ".agent-tool-results").is_dir():
        return
    run_agent = f"nailong:run/{run_id}"
    journal = FileToolResultJournal(run_root, read_only=True)
    for entry in _entries(journal, run_id):
        call = document.activity(
            f"call/{entry.call_id}",
            {"prov:type": "nailong:tool-call", "nailong:tool": entry.tool},
        )
        document.relate("wasAssociatedWith", call, run_agent)


def _approvals(document: _Document, run_root: Path, run_id: str) -> None:
    for record in approval_records(run_root, run_id):
        activity = document.activity(
            f"approval/{record.sequence}",
            {
                "prov:type": "nailong:approval",
                "nailong:kind": record.kind,
                "nailong:capability": record.capability,
                "nailong:approval_id": record.approval_id,
                "nailong:decision_authority": record.decision_authority,
                "nailong:rule_id": record.rule_id,
            },
        )
        if record.decided_by is not None:
            human = document.agent(
                f"approver/{record.decided_by}",
                {"prov:type": "prov:Person", "nailong:approver": record.decided_by},
            )
            document.relate("wasAssociatedWith", activity, human)
        if record.tool_call_id is not None:
            call = document.activity(
                f"call/{record.tool_call_id}",
                {"prov:type": "nailong:tool-call", "nailong:tool": record.tool},
            )
            document.relate("wasInformedBy", call, activity)


def _artifacts(document: _Document, workspace: Path) -> None:
    if not (workspace / ".agent-artifacts").is_dir():
        return
    store = ArtifactStore(workspace, read_only=True)
    for path in store.paths():
        previous: str | None = None
        for version in store.history(path):
            entity = document.entity(
                f"version/{version.artifact_id}/{version.sequence}",
                {
                    "prov:type": "nailong:artifact-version",
                    "nailong:path": version.relative_path,
                    "nailong:sha256": version.sha256,
                    "nailong:write_sequence": version.write_sequence,
                },
            )
            call_id = version.manifest.get("tool_call_id")
            if isinstance(call_id, str):
                call = document.activity(f"call/{call_id}", {"prov:type": "nailong:tool-call"})
                document.relate("wasGeneratedBy", entity, call)
            if previous is not None:
                document.relate("wasDerivedFrom", entity, previous)
            previous = entity
