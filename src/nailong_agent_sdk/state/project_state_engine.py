# Copyright (c) 2026 David Michael Indraputra

"""Deterministic projection and reduction over ``ProjectState``.

``ProjectStateProjector`` selects a token-bounded current-state view.
``ProjectStateReducer`` is a mechanical reducer: tool outcomes and controller
events, never model claims.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..foundations.contracts import ToolCall, ToolExecutionResult, ToolResultHandle
from ..foundations.errors import AgentSdkError, mask_known_keys
from ..foundations.hashing import canonical_hash, estimate_tokens, model_canonical_json
from ..foundations.word_rank import rank
from .project_state_models import (
    MAX_ARTIFACTS,
    MAX_BLOCKERS,
    MAX_DECISIONS,
    MAX_OPEN_QUESTIONS,
    MAX_WORK_ITEMS,
    ArtifactStatus,
    DecisionStatus,
    OpenQuestion,
    ProjectArtifactState,
    ProjectBlocker,
    ProjectDecision,
    ProjectState,
    ProjectStateProjectionPolicy,
    ProjectStateView,
    ProjectWorkItem,
    QuestionOwner,
    StageStateField,
    StageStateSchema,
    StateAction,
    StateAuthority,
    StateEvidence,
    StateTransition,
    StateTransitionKind,
    WorkItemStatus,
    make_project_state,
)

TRANSITION_AUTHORITY: dict[StateTransitionKind, frozenset[StateAuthority]] = {
    StateTransitionKind.TOOL_OUTCOME: frozenset({StateAuthority.HARNESS}),
    StateTransitionKind.AGENT_RESULT: frozenset({StateAuthority.HARNESS}),
    StateTransitionKind.HUMAN_DECISION: frozenset({StateAuthority.HUMAN}),
    StateTransitionKind.BLOCKER_CLEARED: frozenset(
        {StateAuthority.CONTROLLER, StateAuthority.HUMAN}
    ),
    StateTransitionKind.WORK_ITEM_UPDATED: frozenset(
        {StateAuthority.CONTROLLER, StateAuthority.HARNESS}
    ),
    StateTransitionKind.STAGE_CHANGED: frozenset({StateAuthority.CONTROLLER, StateAuthority.HUMAN}),
    StateTransitionKind.ARTIFACT_STATUS_UPDATED: frozenset(
        {StateAuthority.CONTROLLER, StateAuthority.HUMAN}
    ),
}
QUESTION_RESOLUTION_AUTHORITY: dict[QuestionOwner, frozenset[StateAuthority]] = {
    QuestionOwner.HUMAN: frozenset({StateAuthority.HUMAN}),
    QuestionOwner.CONTROLLER: frozenset({StateAuthority.CONTROLLER, StateAuthority.HUMAN}),
}
_TRANSITION_VERBS: dict[StateTransitionKind, str] = {
    StateTransitionKind.TOOL_OUTCOME: "record a tool outcome",
    StateTransitionKind.AGENT_RESULT: "record an agent result",
    StateTransitionKind.HUMAN_DECISION: "record a human decision",
    StateTransitionKind.BLOCKER_CLEARED: "clear a blocker",
    StateTransitionKind.WORK_ITEM_UPDATED: "update a work item",
    StateTransitionKind.STAGE_CHANGED: "change project stage",
    StateTransitionKind.ARTIFACT_STATUS_UPDATED: "change the status of an artifact",
}


def _require_authority(transition: StateTransition) -> None:
    allowed = TRANSITION_AUTHORITY[transition.kind]
    if transition.actor in allowed:
        return
    names = sorted(item.value for item in allowed)
    label = "a human" if names == ["human"] else " or ".join(names)
    raise ValueError(f"Only {label} authority may {_TRANSITION_VERBS[transition.kind]}.")


class ProjectStateProjector:
    """Deterministically select current-state entries without transcript replay."""

    def __init__(self, policy: ProjectStateProjectionPolicy | None = None) -> None:
        self._policy = policy or ProjectStateProjectionPolicy()

    @property
    def policy(self) -> ProjectStateProjectionPolicy:
        return self._policy

    def project(self, state: ProjectState, about: str = "") -> ProjectStateView:
        """The state within the token budget. When blockers, decisions and questions do not all fit,
        those that share words with ``about`` come first, then the newest; the others are shortened
        or left out, and the view names both. Only fixed fields larger than the budget are over it.
        """

        budget = self._policy.token_budget
        core = {
            "project_id": state.project_id,
            "revision": state.revision,
            "stage_schema": state.stage_schema,
            "stage_fields": state.stage_fields,
            "decisions": state.decisions,
            "open_questions": state.open_questions,
            "blocked": state.blocked,
            "last_action": state.last_action,
            "step_count": state.step_count,
            "state_hash": state.state_hash,
        }
        used = estimate_tokens(core, model_canonical_json)
        chosen: dict[str, Any] = {}
        if used > budget:
            used, chosen = _fitted(core, budget, about)
        artifacts: list[ProjectArtifactState] = []
        work_items: list[ProjectWorkItem] = []
        if used <= budget:
            for artifact in reversed(state.artifacts):
                cost = estimate_tokens(artifact, model_canonical_json)
                if used + cost > budget:
                    continue
                artifacts.append(artifact)
                used += cost
            for work_item in _worth_showing(state.work_items):
                cost = estimate_tokens(work_item, model_canonical_json)
                if used + cost > budget:
                    continue
                work_items.append(work_item)
                used += cost
        artifacts.reverse()
        shown = {item.work_item_id for item in work_items}
        return ProjectStateView(
            **{**core, **chosen},
            artifacts=artifacts,
            work_items=[item for item in state.work_items if item.work_item_id in shown],
            estimated_tokens=used,
            token_budget=budget,
            omitted_artifact_count=len(state.artifacts) - len(artifacts),
            omitted_work_item_count=len(state.work_items) - len(work_items),
            over_budget=used > budget,
        )


SHORT_CHARS = 120
CLOSED_WORK_SHOWN = 3
FITS_SHOWN = 3
NAMES_SHOWN = 20
_NAMES_ROOM = 2 * NAMES_SHOWN * 10


def _worth_showing(items: list[ProjectWorkItem]) -> list[ProjectWorkItem]:
    """Work that is not closed, then the last few closed ones; the newest first in both."""

    newest = list(reversed(items))
    closed = [item for item in newest if _is_closed_work(item)][:CLOSED_WORK_SHOWN]
    return [*(item for item in newest if not _is_closed_work(item)), *closed]


def _fitted(core: dict[str, Any], budget: int, about: str) -> tuple[int, dict[str, Any]]:
    """What is shown of a core that is too large, and the tokens it takes."""

    last = core["last_action"]
    fixed = {
        **core,
        "decisions": [],
        "open_questions": [],
        "blocked": [],
        "last_action": last.model_copy(update={"summary": {}}) if last is not None else None,
    }
    used = estimate_tokens(fixed, model_canonical_json)
    fields = {
        "blocked": ("blocker_id", "reason"),
        "decisions": ("decision_id", "content"),
        "open_questions": ("question_id", "content"),
    }
    texts = {
        (field, getattr(item, key)): (item, getattr(item, text), text)
        for field, (key, text) in fields.items()
        for item in core[field]
        if not (isinstance(item, ProjectDecision) and _is_superseded(item))
    }
    scores = dict(rank(about, {f"{field}:{name}": row[1] for (field, name), row in texts.items()}))
    newest = {place: number for number, place in enumerate(reversed(texts))}
    order = sorted(
        texts, key=lambda place: (-scores.get(f"{place[0]}:{place[1]}", 0.0), newest[place])
    )
    room = min(_NAMES_ROOM, max(0, budget - used) // 3)
    shown: dict[tuple[str, str], Any] = {}
    whole: set[tuple[str, str]] = set()
    for place in [place for place in order if scores.get(f"{place[0]}:{place[1]}")][:FITS_SHOWN]:
        cost = estimate_tokens(texts[place][0], model_canonical_json)
        if used + cost <= (budget - room + used) // 2:
            shown[place] = texts[place][0]
            whole.add(place)
            used += cost
    for place in _in_turns(order):
        if place in shown:
            continue
        item, text, name = texts[place]
        short = item.model_copy(
            update={name: _bounded_text(text, SHORT_CHARS), "evidence": item.evidence[:1]}
        )
        cost = estimate_tokens(short, model_canonical_json)
        if used + cost <= budget - room:
            shown[place] = short
            used += cost
    for place in order:
        if place not in shown or place in whole:
            continue
        item = texts[place][0]
        more = estimate_tokens(item, model_canonical_json) - estimate_tokens(
            shown[place], model_canonical_json
        )
        if used + more <= budget - room:
            shown[place] = item
            whole.add(place)
            used += more
    left_out = [place[1] for place in order if place not in shown]
    shortened = [place[1] for place in order if place in shown and place not in whole]
    names = {"shortened_ids": shortened[:NAMES_SHOWN], "omitted_ids": left_out[:NAMES_SHOWN]}
    while estimate_tokens(names, model_canonical_json) > room and any(names.values()):
        longest = max(names, key=lambda key: len(names[key]))
        names[longest] = names[longest][:-1]
    used += estimate_tokens(names, model_canonical_json) if any(names.values()) else 0
    return used, {
        "last_action": fixed["last_action"],
        **{
            field: [
                shown[(field, getattr(item, key))]
                for item in core[field]
                if (field, getattr(item, key)) in shown
            ]
            for field, (key, _) in fields.items()
        },
        **names,
        "omitted_core_count": len(texts) - len(shown),
    }


def _in_turns(order: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The best of each field, then the second best of each, so that no field crowds out another."""

    count: dict[str, int] = {}
    rounds = {}
    for number, place in enumerate(order):
        count[place[0]] = count.get(place[0], 0) + 1
        rounds[place] = (count[place[0]], number)
    return sorted(order, key=lambda place: rounds[place])


class ProjectStateReducer:
    """Mechanical reducer: tool outcomes and controller events, never model claims."""

    @staticmethod
    def tool_transition(
        call: ToolCall,
        result: ToolExecutionResult,
        handle: ToolResultHandle,
        *,
        output_summary_max_chars: int = 256,
    ) -> StateTransition:
        artifact = _artifact_from_result(call, result)
        payload: dict[str, Any] = {
            "tool_call_id": call.id,
            "tool_name": call.name,
            "status": result.status,
            "error": _bounded_text(mask_known_keys(result.error), 1_024),
            "output_summary": _bounded_value(
                mask_known_keys(result.output), output_summary_max_chars
            ),
            "arguments_sha256": canonical_hash({"tool": call.name, "arguments": call.arguments}),
        }
        if artifact is not None:
            payload["artifact"] = artifact
        return StateTransition(
            kind=StateTransitionKind.TOOL_OUTCOME,
            actor=StateAuthority.HARNESS,
            action_id=call.id,
            payload=payload,
            evidence=[
                StateEvidence(
                    evidence_id=handle.handle_id,
                    kind="tool-result-handle",
                    content_hash=handle.content_hash,
                )
            ],
        )

    @staticmethod
    def agent_result_transition(
        task_id: str,
        status: str,
        result_hash: str,
    ) -> StateTransition:
        return StateTransition(
            kind=StateTransitionKind.AGENT_RESULT,
            actor=StateAuthority.HARNESS,
            action_id=f"agent-result:{task_id}",
            payload={"task_id": task_id, "status": status},
            evidence=[
                StateEvidence(
                    evidence_id=f"agent-result:{task_id}",
                    kind="agent-result",
                    content_hash=result_hash,
                )
            ],
        )

    @staticmethod
    def apply(
        current: ProjectState,
        transition: StateTransition,
        *,
        summary_max_chars: int = 2_048,
    ) -> ProjectState:
        artifacts = list(current.artifacts)
        blocked = list(current.blocked)
        work_items = list(current.work_items)
        decisions = list(current.decisions)
        questions = list(current.open_questions)
        stage_schema = current.stage_schema
        stage_fields = list(current.stage_fields)
        payload = transition.payload
        action_status = str(payload.get("status", "recorded"))

        def required(key: str) -> Any:
            if key not in payload:
                raise ValueError(
                    f'State transition "{transition.kind.value}" (action '
                    f'"{transition.action_id}") is missing the required payload field "{key}".'
                )
            return payload[key]

        if transition.kind is StateTransitionKind.TOOL_OUTCOME:
            _require_authority(transition)
            artifact = payload.get("artifact")
            if isinstance(artifact, dict):
                recorded = ProjectArtifactState.model_validate(
                    {**artifact, "evidence": transition.evidence}
                )
                if recorded.status is ArtifactStatus.COMPLETE:
                    raise ValueError(
                        f'Artifact "{recorded.relative_path}" cannot be recorded as complete by a '
                        f'tool outcome (action "{transition.action_id}"); completion needs an '
                        f'"{StateTransitionKind.ARTIFACT_STATUS_UPDATED.value}" transition from '
                        "the controller or a human."
                    )
                artifacts = _upsert(artifacts, "relative_path", recorded)
            same_call = _call_evidence(payload.get("arguments_sha256"))
            if same_call and action_status in {"blocked", "succeeded"}:
                blocked = [item for item in blocked if not _blocks_call(item, same_call[0])]
            if action_status == "blocked":
                blocked = _upsert(
                    blocked,
                    "blocker_id",
                    ProjectBlocker(
                        blocker_id=f"tool:{transition.action_id}",
                        subject_id=str(payload.get("tool_name", transition.action_id)),
                        reason=str(payload.get("error") or "Tool reported a blocked requirement."),
                        evidence=[*transition.evidence, *same_call],
                    ),
                )

        elif transition.kind is StateTransitionKind.AGENT_RESULT:
            _require_authority(transition)
            status = str(required("status"))
            work_items = _upsert(
                work_items,
                "work_item_id",
                ProjectWorkItem(
                    work_item_id=str(required("task_id")),
                    status=WorkItemStatus.COMPLETED
                    if status == "completed"
                    else WorkItemStatus.BLOCKED
                    if status == "blocked"
                    else WorkItemStatus.CANCELLED
                    if status == "cancelled"
                    else WorkItemStatus.FAILED,
                    owner="base-agent",
                    evidence=transition.evidence,
                ),
            )

        elif transition.kind is StateTransitionKind.HUMAN_DECISION:
            _require_authority(transition)
            decisions = _upsert(
                decisions,
                "decision_id",
                ProjectDecision(
                    decision_id=str(required("decision_id")),
                    content=str(required("content")),
                    status=DecisionStatus(required("status")),
                    authority=StateAuthority.HUMAN,
                    evidence=transition.evidence,
                ),
            )

        elif transition.kind is StateTransitionKind.QUESTION_OPENED:
            questions = _upsert(
                questions,
                "question_id",
                OpenQuestion(
                    question_id=str(required("question_id")),
                    content=str(required("content")),
                    owner=QuestionOwner(required("owner")),
                    evidence=transition.evidence,
                ),
            )

        elif transition.kind is StateTransitionKind.QUESTION_RESOLVED:
            question_id = str(required("question_id"))
            question = next((item for item in questions if item.question_id == question_id), None)
            if question is None:
                raise ValueError(
                    f'Open question "{question_id}" does not exist in project state '
                    f'"{current.project_id}" (action "{transition.action_id}"); it may already '
                    "be resolved."
                )
            allowed = QUESTION_RESOLUTION_AUTHORITY[question.owner]
            if transition.actor not in allowed:
                raise ValueError(
                    f'Question "{question_id}" is owned by the {question.owner.value}; only '
                    f"{' or '.join(sorted(item.value for item in allowed))} authority may "
                    f'resolve it, not {transition.actor.value} (action "{transition.action_id}").'
                )
            if not str(required("resolution")).strip():
                raise ValueError(
                    f'Question "{question_id}" resolution must not be blank '
                    f'(action "{transition.action_id}").'
                )
            questions = [item for item in questions if item.question_id != question_id]

        elif transition.kind is StateTransitionKind.BLOCKER_CLEARED:
            _require_authority(transition)
            blocker_id = str(required("blocker_id"))
            if not any(item.blocker_id == blocker_id for item in blocked):
                raise ValueError(
                    f'Blocker "{blocker_id}" does not exist in project state '
                    f'"{current.project_id}" (action "{transition.action_id}"); it may already '
                    "be cleared."
                )
            if not str(required("reason")).strip():
                raise ValueError(
                    f'Blocker "{blocker_id}" reason must not be blank '
                    f'(action "{transition.action_id}").'
                )
            blocked = [item for item in blocked if item.blocker_id != blocker_id]

        elif transition.kind is StateTransitionKind.WORK_ITEM_UPDATED:
            _require_authority(transition)
            work_items = _upsert(
                work_items,
                "work_item_id",
                ProjectWorkItem(
                    work_item_id=str(required("work_item_id")),
                    status=WorkItemStatus(required("status")),
                    owner=str(required("owner")),
                    evidence=transition.evidence,
                ),
            )

        elif transition.kind is StateTransitionKind.STAGE_CHANGED:
            _require_authority(transition)
            stage_schema = StageStateSchema.model_validate(required("stage_schema"))
            stage_fields = [
                StageStateField.model_validate(item) for item in payload.get("stage_fields", [])
            ]

        elif transition.kind is StateTransitionKind.ARTIFACT_STATUS_UPDATED:
            _require_authority(transition)
            artifacts = _with_artifact_status(
                artifacts,
                str(required("relative_path")),
                str(required("artifact_id")),
                ArtifactStatus(required("status")),
                transition.evidence,
            )

        else:
            raise ValueError(f"Unsupported state transition {transition.kind.value}.")

        project_id = current.project_id
        artifacts = _within_capacity(
            project_id, "artifacts", artifacts, MAX_ARTIFACTS, "relative_path", _always_closed
        )
        blocked = _within_capacity(
            project_id, "blocked", blocked, MAX_BLOCKERS, "blocker_id", _is_tool_blocker
        )
        work_items = _within_capacity(
            project_id, "work_items", work_items, MAX_WORK_ITEMS, "work_item_id", _is_closed_work
        )
        decisions = _within_capacity(
            project_id, "decisions", decisions, MAX_DECISIONS, "decision_id", _is_superseded
        )
        questions = _within_capacity(
            project_id,
            "open_questions",
            questions,
            MAX_OPEN_QUESTIONS,
            "question_id",
            _never_closed,
        )

        return make_project_state(
            project_id=current.project_id,
            revision=current.revision + 1,
            stage_schema=stage_schema,
            stage_fields=stage_fields,
            artifacts=artifacts,
            decisions=decisions,
            open_questions=questions,
            blocked=blocked,
            work_items=work_items,
            last_action=StateAction(
                action_id=transition.action_id,
                kind=transition.kind.value,
                status=action_status,
                evidence=transition.evidence,
                summary=_bounded_value(payload, summary_max_chars),
            ),
            step_count=current.step_count + 1,
        )


_WRITE_RECORD_FIELDS = ("artifact_id", "relative_path", "sha256", "occurrence_id")


def _write_record(output: Any) -> dict[str, Any] | None:
    for candidate in (output, output.get("artifact") if isinstance(output, dict) else None):
        if isinstance(candidate, dict) and all(
            isinstance(candidate.get(name), str) for name in _WRITE_RECORD_FIELDS
        ):
            return candidate
    return None


def _artifact_from_result(
    call: ToolCall,
    result: ToolExecutionResult,
) -> dict[str, Any] | None:
    if result.status != "succeeded":
        return None
    record = _write_record(result.output)
    if record is None:
        return None
    artifact_id = record.get("artifact_id")
    relative_path = record.get("relative_path")
    if not isinstance(artifact_id, str) or not isinstance(relative_path, str):
        return None
    return {
        "relative_path": relative_path,
        "artifact_id": artifact_id,
        "status": ArtifactStatus.IN_PROGRESS.value,
    }


def _with_artifact_status(
    artifacts: list[ProjectArtifactState],
    relative_path: str,
    artifact_id: str,
    status: ArtifactStatus,
    evidence: list[StateEvidence],
) -> list[ProjectArtifactState]:
    current = next((item for item in artifacts if item.relative_path == relative_path), None)
    if current is None:
        raise ValueError(
            f'Artifact "{relative_path}" is not recorded in the project state, so its status '
            "cannot be updated."
        )
    if current.artifact_id != artifact_id:
        raise ValueError(
            f'Artifact "{relative_path}" is recorded as {current.artifact_id}, but the status '
            f"update names {artifact_id}; the artifact changed after the decision was prepared."
        )
    return _upsert(
        artifacts,
        "relative_path",
        current.model_copy(update={"status": status, "evidence": evidence}),
    )


def _upsert[T](items: list[T], key: str, value: T) -> list[T]:
    value_key = getattr(value, key)
    replacement = [item for item in items if getattr(item, key) != value_key]
    return [*replacement, value]


_CLOSED_WORK_STATUSES = frozenset(
    {WorkItemStatus.COMPLETED, WorkItemStatus.FAILED, WorkItemStatus.CANCELLED}
)


_CALL_EVIDENCE_KIND = "tool-call"


def _call_evidence(digest: Any) -> list[StateEvidence]:
    if not isinstance(digest, str) or not digest:
        return []
    return [
        StateEvidence(
            evidence_id=f"call:{digest[:16]}", kind=_CALL_EVIDENCE_KIND, content_hash=digest
        )
    ]


def _blocks_call(blocker: ProjectBlocker, call: StateEvidence) -> bool:
    return any(
        item.kind == _CALL_EVIDENCE_KIND and item.content_hash == call.content_hash
        for item in blocker.evidence
    )


def _is_tool_blocker(blocker: ProjectBlocker) -> bool:
    return blocker.blocker_id.startswith("tool:")


def _always_closed(_item: object) -> bool:
    return True


def _never_closed(_item: object) -> bool:
    return False


def _is_closed_work(item: ProjectWorkItem) -> bool:
    return item.status in _CLOSED_WORK_STATUSES


def _is_superseded(decision: ProjectDecision) -> bool:
    return decision.status is DecisionStatus.SUPERSEDED


def _within_capacity[T](
    project_id: str,
    collection: str,
    items: list[T],
    limit: int,
    key: str,
    is_closed: Callable[[T], bool],
) -> list[T]:
    overflow = len(items) - limit
    if overflow <= 0:
        return items
    evictable = [index for index, item in enumerate(items[:-1]) if is_closed(item)]
    if len(evictable) < overflow:
        raise AgentSdkError(
            "PROJECT_STATE_CAPACITY_EXCEEDED",
            f'Project state "{project_id}" cannot record {collection} entry '
            f'"{getattr(items[-1], key)}": it already holds {limit} {collection} entries and '
            f"only {len(evictable)} of them are closed and eligible for eviction. Close, "
            "supersede, or cancel existing entries, or record unrelated work under a new "
            "project_id.",
            {
                "project_id": project_id,
                "collection": collection,
                "limit": limit,
                "evictable_entries": len(evictable),
            },
        )
    dropped = set(evictable[:overflow])
    return [item for index, item in enumerate(items) if index not in dropped]


def _bounded_value(value: Any, max_chars: int) -> Any:
    encoded = model_canonical_json(value)
    if len(encoded) <= max_chars:
        return value
    return {
        "kind": "truncated-state-summary",
        "preview": encoded[:max_chars],
        "truncated": True,
    }


def _bounded_text(value: str | None, max_chars: int) -> str | None:
    if value is None or len(value) <= max_chars:
        return value
    return f"{value[:max_chars]}… [truncated]"
