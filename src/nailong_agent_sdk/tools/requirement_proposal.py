# Copyright (c) 2026 David Michael Indraputra

"""Propose the requirements and open questions of a request, for a person to approve.

A model can split a request into requirements and list what the request leaves open, but its
answer is a proposal: it can miss a requirement or invent one. Nothing here freezes anything.
A proposal becomes a ``RequirementCatalog`` only when a named person approves each item, and
the approver is kept on the item so the check can tell an owner's requirement from a model's.
The model is a host-supplied function from a prompt to text; this module owns the prompts, the
strict parsing of the answer and the approval step.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Literal

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.hashing import sha256_hex
from .requirement_support import (
    MAX_APPROVER_CHARS,
    MAX_TEXT_CHARS,
    OpenQuestion,
    QuestionPolicy,
    Requirement,
    RequirementCatalog,
    SourceKind,
)

type Ask = Callable[[str], str]

MAX_PROPOSED_REQUIREMENTS = 40
MAX_PROPOSED_QUESTIONS_PER_CLASS = 10
_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")

GAP_CLASSES: Mapping[str, str] = {
    "goals": "what the output is supposed to achieve",
    "premises": "facts or constraints the request relies on but does not state",
    "terminology": "terms that could be read in more than one way",
}

DECOMPOSE_PROMPT = (
    "Split the request into the smallest separate requirements it states. Add nothing the "
    "request does not say. Answer with a JSON array of strings and nothing else.\n\n"
    "REQUEST:\n{request}"
)
GAP_PROMPT = (
    "List what the request leaves open about {description}: choices an implementer would have "
    "to make that the request does not make. Answer with a JSON array of strings and nothing "
    "else; answer [] if nothing is open.\n\nREQUEST:\n{request}"
)


class ProposedItem(StrictModel):
    """One proposed requirement or open question, not yet accepted by anyone."""

    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
    kind: Literal["requirement", "question"]
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    source: SourceKind
    gap_class: str | None = None


class CatalogProposal(StrictModel):
    """Proposed items for one request; ``approve`` turns the accepted ones into a catalog."""

    catalog_id: str = Field(min_length=1, max_length=128)
    request_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    items: list[ProposedItem] = Field(default_factory=list)

    def approve(
        self,
        *,
        requirement_ids: Sequence[str],
        question_ids: Sequence[str],
        approved_by: str,
        policies: Mapping[str, QuestionPolicy] | None = None,
    ) -> RequirementCatalog:
        """Accept the named items; a question must be asked unless a policy says otherwise."""

        if not approved_by.strip() or len(approved_by) > MAX_APPROVER_CHARS:
            raise ValueError(
                f"approved_by must be 1 to {MAX_APPROVER_CHARS} non-blank characters, "
                f"got {approved_by!r}."
            )
        by_id = {item.id: item for item in self.items}
        self._require_kind(by_id, requirement_ids, "requirement")
        self._require_kind(by_id, question_ids, "question")
        chosen = policies or {}
        stray = sorted(set(chosen) - set(question_ids))
        if stray:
            raise ValueError(f"Policies are given for questions that were not approved: {stray}.")
        return RequirementCatalog(
            catalog_id=self.catalog_id,
            request_sha256=self.request_sha256,
            requirements=[
                Requirement(
                    id=by_id[name].id,
                    text=by_id[name].text,
                    source=by_id[name].source,
                    approved_by=approved_by,
                )
                for name in requirement_ids
            ],
            questions=[
                OpenQuestion(
                    id=by_id[name].id,
                    text=by_id[name].text,
                    policy=chosen.get(name, QuestionPolicy.MUST_ASK),
                    source=by_id[name].source,
                    approved_by=approved_by,
                )
                for name in question_ids
            ],
        )

    @staticmethod
    def _require_kind(
        by_id: Mapping[str, ProposedItem], identifiers: Sequence[str], kind: str
    ) -> None:
        unknown = [name for name in identifiers if name not in by_id]
        if unknown:
            raise ValueError(
                f"No proposed item has the id(s) {unknown}; the ids are {sorted(by_id)}."
            )
        wrong = [name for name in identifiers if by_id[name].kind != kind]
        if wrong:
            raise ValueError(f"Item(s) {wrong} were proposed as something other than a {kind}.")


def propose_catalog(
    request: str,
    ask: Ask,
    *,
    catalog_id: str,
    gap_classes: Mapping[str, str] = GAP_CLASSES,
) -> CatalogProposal:
    """Ask a model for the requirements the request states and what it leaves open.

    One call splits the request into requirements; one call per gap class lists the open
    choices. Each answer must be a JSON array of strings or the call raises, naming the answer.
    """

    if not request.strip():
        raise ValueError("The request is empty, so there is nothing to propose a catalog for.")
    items: list[ProposedItem] = []
    seen: set[str] = set()
    stated = _strings(
        ask(DECOMPOSE_PROMPT.format(request=request)),
        "the decomposition",
        MAX_PROPOSED_REQUIREMENTS,
    )
    for text in stated:
        if _fresh(text, seen):
            items.append(
                ProposedItem(
                    id=f"q{len(items) + 1}",
                    kind="requirement",
                    text=text,
                    source=SourceKind.DECOMPOSITION,
                )
            )
    questions = 0
    for name, description in gap_classes.items():
        listed = _strings(
            ask(GAP_PROMPT.format(description=description, request=request)),
            f'the "{name}" gap class',
            MAX_PROPOSED_QUESTIONS_PER_CLASS,
        )
        for text in listed:
            if _fresh(text, seen):
                questions += 1
                items.append(
                    ProposedItem(
                        id=f"u{questions}",
                        kind="question",
                        text=text,
                        source=SourceKind.RISK_LIST,
                        gap_class=name,
                    )
                )
    return CatalogProposal(catalog_id=catalog_id, request_sha256=sha256_hex(request), items=items)


def catalog_from_criteria(
    request: str,
    criteria: Sequence[str],
    *,
    catalog_id: str,
    approved_by: str,
    questions: Sequence[tuple[str, QuestionPolicy]] = (),
) -> RequirementCatalog:
    """Build a catalog from acceptance criteria the owner wrote; no model is involved."""

    if not criteria:
        raise ValueError("Acceptance criteria are empty, so the catalog would have no requirement.")
    return RequirementCatalog(
        catalog_id=catalog_id,
        request_sha256=sha256_hex(request),
        requirements=[
            Requirement(
                id=f"q{index}",
                text=text,
                source=SourceKind.ACCEPTANCE_CRITERIA,
                approved_by=approved_by,
            )
            for index, text in enumerate(criteria, start=1)
        ],
        questions=[
            OpenQuestion(
                id=f"u{index}",
                text=text,
                policy=policy,
                source=SourceKind.ACCEPTANCE_CRITERIA,
                approved_by=approved_by,
            )
            for index, (text, policy) in enumerate(questions, start=1)
        ],
    )


def _strings(answer: str, label: str, limit: int) -> list[str]:
    stripped = _FENCE.sub("", answer.strip()).strip()
    try:
        value = json.loads(stripped)
    except ValueError as error:
        raise ValueError(
            f"The model's answer for {label} is not JSON ({error}); it began {answer[:80]!r}."
        ) from error
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(
            f"The model's answer for {label} must be a JSON array of strings; it began "
            f"{answer[:80]!r}."
        )
    cleaned = [" ".join(item.split()) for item in value if item.strip()]
    if len(cleaned) > limit:
        raise ValueError(
            f"The model's answer for {label} lists {len(cleaned)} items; at most {limit} are "
            "accepted, so split the request or tighten the prompt."
        )
    too_long = [item[:40] for item in cleaned if len(item) > MAX_TEXT_CHARS]
    if too_long:
        raise ValueError(
            f"The model's answer for {label} has an item over {MAX_TEXT_CHARS} characters, "
            f"beginning {too_long[0]!r}."
        )
    return cleaned


def _fresh(text: str, seen: set[str]) -> bool:
    key = " ".join(text.casefold().split())
    if key in seen:
        return False
    seen.add(key)
    return True
