# Copyright (c) 2026 David Michael Indraputra

"""Signed delegation receipts: authority passed on, narrowed at each hop, checked offline.

An organisation lets an agent act for it by signing a receipt: who the agent is, which tools,
capabilities and paths it may use, how strong an action it may take, how many calls it may make,
how long the receipt lasts, how many further hops are allowed and the lowest class of decider
that must approve what it does. The agent may pass part of that on by signing a receipt of its
own that names the one it received as its parent. Each receipt must be inside its parent in every
field: a hop can only narrow. A verifier holding the keys of the organisations it trusts checks a
chain without contacting anyone: every signature, every link, every narrowing, the time windows,
the depth and a list of revoked receipts. The agent's calls are then held to the last receipt, and
the class it requires raises what the authorization policy asks for, never lowers it.

The receipts are JSON signed over RFC 8785 with Ed25519, the SDK's own form. They are not a wire
format of any other system, and the field names follow the shape of the IETF drafts on delegation
chains only loosely; mapping them is a separate step.
"""

from __future__ import annotations

import posixpath
import secrets
import threading
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash
from ..foundations.jcs import jcs_bytes
from ..observability.keyring import KeyRing
from ..observability.signed_records import check_signature
from ..observability.signers import CheckpointSigner
from .authorization_policy import DeciderClass, Requirement
from .policy import side_effect_key

DELEGATION_SCHEMA_VERSION = "agent-sdk-delegation-receipt-v1"
DELEGATION_ACCEPTED_EVENT = "delegation.chain-accepted"
MAX_CHAIN_LENGTH = 16
_SHA256 = r"^[0-9a-f]{64}$"
_RANK = {"read_only": 0, "mutating": 1, "process": 2, "destructive": 3}

type SideEffect = Literal["read_only", "mutating", "process", "destructive"]
type Floor = Literal["D", "M", "H"]


class DelegationScope(StrictModel):
    """What a receipt lets its subject do; None means no limit of that kind."""

    capabilities: list[str] | None = None
    tools: list[str] | None = None
    paths: list[str] | None = None
    max_side_effect: SideEffect
    max_calls: int | None = Field(default=None, ge=1)


class DelegationReceipt(StrictModel):
    """One signed statement: the issuer, whose key signs it, lets the subject act within a scope."""

    schema_version: str = DELEGATION_SCHEMA_VERSION
    issuer_org: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=128)
    subject_org: str = Field(min_length=1, max_length=128)
    parent_sha256: str | None = Field(default=None, pattern=_SHA256)
    scope: DelegationScope
    floor: Floor
    remaining_depth: int = Field(ge=0, le=MAX_CHAIN_LENGTH)
    not_before_utc: str | None = None
    expires_at_utc: str | None = None
    issued_at_utc: str
    nonce: str = Field(min_length=8, max_length=64)
    signer_id: str | None = None
    signature: str | None = None

    @model_validator(mode="after")
    def times_are_times(self) -> DelegationReceipt:
        for name in ("not_before_utc", "expires_at_utc", "issued_at_utc"):
            value = getattr(self, name)
            if value is not None and _moment(value) is None:
                raise ValueError(f'{name} "{value}" is not a timestamp with a UTC offset.')
        return self

    @property
    def issuer(self) -> str | None:
        return self.signer_id

    @property
    def digest(self) -> str:
        return canonical_hash(self.model_dump(mode="json", exclude={"signature"}))

    def signed_message(self) -> bytes:
        return jcs_bytes(self.model_dump(mode="json", exclude={"signature"}))

    def signed_by(self, signer: CheckpointSigner) -> DelegationReceipt:
        named = self.model_copy(update={"signer_id": signer.signer_id, "signature": None})
        return named.model_copy(update={"signature": signer.sign(named.signed_message())})


def issue_receipt(
    signer: CheckpointSigner,
    *,
    issuer_org: str,
    subject: str,
    subject_org: str,
    scope: DelegationScope,
    parent: DelegationReceipt | None = None,
    floor: Floor = "D",
    remaining_depth: int = 0,
    not_before_utc: str | None = None,
    expires_at_utc: str | None = None,
    now: datetime | None = None,
    nonce: str | None = None,
) -> DelegationReceipt:
    """Sign a receipt; one that names a parent must narrow it, or ``ValueError`` lists how not."""

    receipt = DelegationReceipt(
        issuer_org=issuer_org,
        subject=subject,
        subject_org=subject_org,
        parent_sha256=None if parent is None else parent.digest,
        scope=scope,
        floor=floor,
        remaining_depth=remaining_depth,
        not_before_utc=not_before_utc,
        expires_at_utc=expires_at_utc,
        issued_at_utc=(now or datetime.now(UTC)).isoformat(),
        nonce=nonce or secrets.token_hex(8),
    ).signed_by(signer)
    if parent is not None:
        found = attenuation_problems(parent, receipt)
        if found:
            raise ValueError("The receipt does not narrow its parent: " + "; ".join(found) + ".")
    return receipt


def attenuation_problems(parent: DelegationReceipt, child: DelegationReceipt) -> list[str]:
    """Every way a receipt fails to sit inside the one it names as its parent, each specific."""

    found: list[str] = []
    if child.parent_sha256 != parent.digest:
        found.append(f"it names parent {_short(child.parent_sha256)}, not {parent.digest[:12]}")
    if child.signer_id != parent.subject:
        found.append(
            f'it is signed by "{child.signer_id}", but the parent was granted to "{parent.subject}"'
        )
    if child.issuer_org != parent.subject_org:
        found.append(
            f'its issuer organisation is "{child.issuer_org}", the parent was granted within '
            f'"{parent.subject_org}"'
        )
    if parent.remaining_depth < 1:
        found.append("the parent allows no further delegation (remaining_depth is 0)")
    elif child.remaining_depth > parent.remaining_depth - 1:
        found.append(
            f"remaining_depth {child.remaining_depth} exceeds the parent's "
            f"{parent.remaining_depth} less one"
        )
    found.extend(_scope_problems(parent.scope, child.scope))
    if DeciderClass(child.floor).rank < DeciderClass(parent.floor).rank:
        found.append(f"floor {child.floor} is below the parent's {parent.floor}")
    found.extend(_window_problems(parent, child))
    return found


def _scope_problems(parent: DelegationScope, child: DelegationScope) -> list[str]:
    found: list[str] = []
    for name in ("capabilities", "tools"):
        wide, narrow = getattr(parent, name), getattr(child, name)
        if wide is None:
            continue
        if narrow is None:
            found.append(f"{name} is unrestricted but the parent lists {sorted(wide)}")
        elif extra := sorted(set(narrow) - set(wide)):
            found.append(f"{name} {extra} are not in the parent's")
    if parent.paths is not None:
        if child.paths is None:
            found.append("paths are unrestricted but the parent limits them")
        else:
            outside = [item for item in child.paths if not _within(item, parent.paths)]
            if outside:
                found.append(f"paths {outside} are not within the parent's patterns")
    if _RANK[child.max_side_effect] > _RANK[parent.max_side_effect]:
        found.append(
            f"max_side_effect {child.max_side_effect} is stronger than the parent's "
            f"{parent.max_side_effect}"
        )
    if parent.max_calls is not None and (
        child.max_calls is None or child.max_calls > parent.max_calls
    ):
        shown = "unlimited" if child.max_calls is None else str(child.max_calls)
        found.append(f"max_calls {shown} exceeds the parent's {parent.max_calls}")
    return found


def _window_problems(parent: DelegationReceipt, child: DelegationReceipt) -> list[str]:
    found: list[str] = []
    ended, parent_ended = _moment(child.expires_at_utc), _moment(parent.expires_at_utc)
    if parent_ended is not None and (ended is None or ended > parent_ended):
        found.append(
            f"it expires {child.expires_at_utc or 'never'}, after the parent's "
            f"{parent.expires_at_utc}"
        )
    began, parent_began = _moment(child.not_before_utc), _moment(parent.not_before_utc)
    if parent_began is not None and (began is None or began < parent_began):
        found.append(
            f"it starts {child.not_before_utc or 'at once'}, before the parent's "
            f"{parent.not_before_utc}"
        )
    return found


class ChainVerdict(StrictModel):
    """What a verifier found: whether the chain holds, why not, and what the last receipt allows."""

    ok: bool
    problems: list[str] = Field(default_factory=list)
    length: int = Field(ge=0)
    leaf_subject: str | None = None
    leaf_sha256: str | None = None
    cross_org_hops: int = Field(default=0, ge=0)
    floor: Floor | None = None
    scope: DelegationScope | None = None


def verify_chain(
    chain: Sequence[DelegationReceipt],
    keys: KeyRing,
    *,
    at: datetime | None = None,
    revoked: Collection[str] = (),
) -> ChainVerdict:
    """Check a chain from the root receipt to the one the agent holds, offline.

    Every signature must verify under a key the ring trusts at the time the receipt claims;
    each receipt must name the one before it and sit inside it; every receipt must be in force at
    ``at`` (now by default) and none may be revoked. The first problem in each receipt is
    reported by name, so a broken chain says where.
    """

    if not chain:
        return ChainVerdict(ok=False, problems=["the chain holds no receipt"], length=0)
    if len(chain) > MAX_CHAIN_LENGTH:
        return ChainVerdict(
            ok=False,
            problems=[f"the chain has {len(chain)} receipts, at most {MAX_CHAIN_LENGTH}"],
            length=len(chain),
        )
    moment = at or datetime.now(UTC)
    problems: list[str] = []
    verifier = keys.verifier()
    hops = 0
    for index, receipt in enumerate(chain):
        label = f"receipt {index} ({receipt.subject})"
        if receipt.signature is None or receipt.signer_id is None:
            problems.append(f"{label} is not signed")
        else:
            check = check_signature(cast(Any, receipt), verifier, claimed_utc=receipt.issued_at_utc)
            if not check.ok:
                problems.append(
                    f"{label}: {check.failure.value if check.failure else ''} ({check.detail})"
                )
        if receipt.digest in set(revoked):
            problems.append(f"{label} is revoked")
        problems.extend(f"{label}: {item}" for item in _in_force(receipt, moment))
        if index == 0:
            if receipt.parent_sha256 is not None:
                problems.append(f"{label} is the root but names a parent")
            continue
        problems.extend(
            f"{label}: {item}" for item in attenuation_problems(chain[index - 1], receipt)
        )
        hops += receipt.issuer_org != receipt.subject_org
    hops += chain[0].issuer_org != chain[0].subject_org
    leaf = chain[-1]
    return ChainVerdict(
        ok=not problems,
        problems=problems,
        length=len(chain),
        leaf_subject=leaf.subject,
        leaf_sha256=leaf.digest,
        cross_org_hops=hops,
        floor=leaf.floor,
        scope=leaf.scope,
    )


def _in_force(receipt: DelegationReceipt, moment: datetime) -> list[str]:
    found: list[str] = []
    began, ended = _moment(receipt.not_before_utc), _moment(receipt.expires_at_utc)
    if began is not None and moment < began:
        found.append(f"not in force until {receipt.not_before_utc}")
    if ended is not None and moment >= ended:
        found.append(f"expired at {receipt.expires_at_utc}")
    return found


class DelegationGuard:
    """Holds an agent to the last receipt of a verified chain, and counts the calls it makes."""

    def __init__(self, chain: Sequence[DelegationReceipt], verdict: ChainVerdict) -> None:
        if not verdict.ok or not chain:
            raise ValueError("A guard needs a chain that verified.")
        self._chain = list(chain)
        self._leaf = chain[-1]
        self._verdict = verdict
        self._lock = threading.Lock()
        self._calls = 0

    @property
    def leaf(self) -> DelegationReceipt:
        return self._leaf

    @property
    def verdict(self) -> ChainVerdict:
        return self._verdict

    @property
    def chain(self) -> list[DelegationReceipt]:
        return list(self._chain)

    @property
    def calls(self) -> int:
        with self._lock:
            return self._calls

    def admit(
        self,
        *,
        tool: str,
        capability: str,
        side_effect: str,
        paths: Sequence[str],
        paths_known: bool,
        now: datetime | None = None,
    ) -> str | None:
        """None when the call is within the last receipt, and counted; else why it is not."""

        scope = self._leaf.scope
        who = f'"{self._leaf.subject}" ({self._leaf.digest[:12]})'
        moment = now or datetime.now(UTC)
        lapsed = [
            f"receipt {index} {item}"
            for index, receipt in enumerate(self._chain)
            for item in _in_force(receipt, moment)
        ]
        reason = (
            lapsed[0]
            if lapsed
            else scope_problem(scope, tool, capability, side_effect, paths, paths_known)
        )
        if reason is not None:
            return f"The delegation to {who} does not allow this call: {reason}."
        with self._lock:
            if scope.max_calls is not None and self._calls >= scope.max_calls:
                return (
                    f"The delegation to {who} does not allow this call: its {scope.max_calls} "
                    "call(s) are used up."
                )
            self._calls += 1
        return None

    def raised(self, required: Requirement | None, side_effect: str) -> Requirement | None:
        """The requirement with the receipt's floor applied; never lower than it was."""

        if side_effect_key(side_effect) == "read_only":
            return required
        floor = DeciderClass(self._leaf.floor)
        if required is not None and required.cls.rank >= floor.rank:
            return required
        tag = f"delegated:{self._leaf.digest[:8]}"
        if required is None:
            if floor is DeciderClass.D:
                return None
            return Requirement(cls=floor, rule_id=tag, policy_id="delegation", advised=True)
        return Requirement(
            cls=floor,
            rule_id=f"{required.rule_id}+{tag}",
            policy_id=required.policy_id,
            advised=True,
            unresolved=required.unresolved,
            checks=required.checks,
            approvers=required.approvers,
            bind_content=required.bind_content,
        )


def scope_problem(
    scope: DelegationScope,
    tool: str,
    capability: str,
    side_effect: str,
    paths: Sequence[str],
    paths_known: bool,
) -> str | None:
    """Why a call is outside a scope, or None; the rule the guard and the offline check share."""

    side_effect = side_effect_key(side_effect)
    if scope.tools is not None and tool not in scope.tools:
        return f'tool "{tool}" is not one of {sorted(scope.tools)}'
    if scope.capabilities is not None and capability not in scope.capabilities:
        return f'capability "{capability}" is not one of {sorted(scope.capabilities)}'
    if _RANK.get(side_effect, 3) > _RANK[scope.max_side_effect]:
        return f"a {side_effect} call exceeds the {scope.max_side_effect} it may make"
    if scope.paths is not None:
        if side_effect != "read_only" and (not paths_known or not paths):
            return "it names no target path, and the delegation limits where it may act"
        for path in paths:
            normal = _normal(path)
            if normal is None or not any(
                fnmatchcase(normal, _normal(pattern) or pattern) for pattern in scope.paths
            ):
                return f'path "{path}" is outside {sorted(scope.paths)}'
    return None


def _within(child: str, parents: Sequence[str]) -> bool:
    """Whether every path the child pattern can match is matched by some parent pattern.

    A parent that ends in one star and has no other wildcard covers anything with its prefix. A
    parent with other wildcards covers only a child that has none and matches it, or the same
    pattern.
    """

    for parent in parents:
        if child == parent:
            return True
        if parent.endswith("*") and not any(mark in parent[:-1] for mark in "*?["):
            if child.startswith(parent[:-1]) and ".." not in child.split("/"):
                return True
        elif not any(mark in child for mark in "*?[") and fnmatchcase(child, parent):
            return True
    return False


def _normal(path: str) -> str | None:
    text = path.replace("\\", "/")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        return None
    cleaned = posixpath.normpath(text)
    if cleaned == ".." or cleaned.startswith("../"):
        return None
    return cleaned


def _moment(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        found = datetime.fromisoformat(value)
    except ValueError:
        return None
    return found if found.tzinfo is not None else None


def _short(value: str | None) -> str:
    return "none" if value is None else value[:12]


@dataclass(frozen=True)
class AcceptedChain:
    """A chain the runner accepted for a run, as it was written to the ledger."""

    receipts: list[DelegationReceipt]
    leaf_sha256: str
    cross_org_hops: int

    def payload(self) -> dict[str, Any]:
        return {
            "chain": [item.model_dump(mode="json") for item in self.receipts],
            "leaf_sha256": self.leaf_sha256,
            "cross_org_hops": self.cross_org_hops,
        }
