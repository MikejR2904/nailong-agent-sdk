import json
from datetime import UTC, datetime, timedelta

import pytest

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskOptionError, TaskRunOptions
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.keyring import KeyRing
from nailong_agent_sdk.tools.authorization_policy import DeciderClass, Requirement
from nailong_agent_sdk.tools.delegation_receipts import (
    DelegationGuard,
    DelegationReceipt,
    DelegationScope,
    _within,
    issue_receipt,
    verify_chain,
)
from tests.agent.test_task_preapprovals import BUILTIN, ENDPOINT
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat
from tests.support.developer_tool_runs import cli

NOW = datetime.now(UTC).replace(microsecond=0)
LATER = (NOW + timedelta(days=30)).isoformat()
ROOT_KEY = Ed25519Signer.generate("org-a-root")
AGENT_KEY = Ed25519Signer.generate("audit-agent")
SUB_KEY = Ed25519Signer.generate("sub-agent")
RING = KeyRing.of(ROOT_KEY, AGENT_KEY, SUB_KEY)


def scope(**fields):
    base = {
        "capabilities": ["draft.write", "draft.read"],
        "tools": ["write_draft", "read_draft"],
        "paths": ["out/*"],
        "max_side_effect": "mutating",
        "max_calls": 10,
    }
    return DelegationScope(**{**base, **fields})


def root(**fields):
    base = {
        "issuer_org": "org-a",
        "subject": "audit-agent",
        "subject_org": "org-b",
        "scope": scope(),
        "floor": "D",
        "remaining_depth": 2,
        "expires_at_utc": LATER,
        "now": NOW,
        "nonce": "00000001",
    }
    return issue_receipt(ROOT_KEY, **{**base, **fields})


def child(parent, signer=AGENT_KEY, **fields):
    base = {
        "issuer_org": "org-b",
        "subject": "sub-agent",
        "subject_org": "org-c",
        "scope": scope(paths=["out/sub/*"], max_calls=3),
        "parent": parent,
        "floor": "D",
        "remaining_depth": 1,
        "expires_at_utc": LATER,
        "now": NOW,
        "nonce": "00000002",
    }
    return issue_receipt(signer, **{**base, **fields})


def forged(parent, signer=AGENT_KEY, **fields):
    receipt = child(parent)
    return receipt.model_copy(update={**fields, "signature": None}).signed_by(signer)


def problems_of(chain, keys=RING, at=NOW):
    return verify_chain(chain, keys, at=at).problems


def test_a_chain_across_two_organisations_verifies_and_the_last_receipt_is_what_it_allows():
    first = root()
    second = child(first)
    verdict = verify_chain([first, second], RING, at=NOW)
    assert verdict.ok, verdict.problems
    assert verdict.length == 2 and verdict.leaf_subject == "sub-agent"
    assert verdict.cross_org_hops == 2 and verdict.leaf_sha256 == second.digest
    assert verdict.scope.paths == ["out/sub/*"] and verdict.scope.max_calls == 3
    assert second.parent_sha256 == first.digest
    assert DelegationReceipt.model_validate_json(second.model_dump_json()) == second


def test_a_receipt_that_does_not_narrow_its_parent_is_refused_at_issue_with_each_reason():
    first = root()
    cases = {
        "capabilities": (
            scope(capabilities=["draft.write", "net.fetch"]),
            "are not in the parent's",
        ),
        "tools": (scope(tools=None), "tools is unrestricted"),
        "paths": (scope(paths=["src/*"]), "not within the parent's patterns"),
        "max_side_effect": (scope(max_side_effect="destructive"), "stronger than the parent's"),
        "max_calls": (scope(max_calls=11), "exceeds the parent's 10"),
    }
    for name, (widened, reason) in cases.items():
        with pytest.raises(ValueError, match="does not narrow its parent") as caught:
            child(first, scope=widened)
        assert reason in str(caught.value), name
    with pytest.raises(ValueError, match="floor D is below the parent's H"):
        child(root(floor="H"), floor="D")
    with pytest.raises(ValueError, match="after the parent's"):
        child(first, expires_at_utc=(NOW + timedelta(days=60)).isoformat())
    with pytest.raises(ValueError, match="expires never"):
        child(first, expires_at_utc=None)
    with pytest.raises(ValueError, match="remaining_depth 2 exceeds"):
        child(first, remaining_depth=2)
    with pytest.raises(ValueError, match="allows no further delegation"):
        child(root(remaining_depth=0))


def test_the_verifier_catches_what_a_dishonest_issuer_signed_anyway():
    first = root()
    wide = forged(first, scope=scope(paths=["*"]))
    assert any("not within the parent's patterns" in p for p in problems_of([first, wide]))
    imposter = forged(first, signer=SUB_KEY, signer_id="sub-agent")
    assert any(
        'is signed by "sub-agent", but the parent was granted' in p
        for p in problems_of([first, imposter])
    )
    detached = child(first).model_copy(update={"parent_sha256": "0" * 64, "signature": None})
    resigned = detached.signed_by(AGENT_KEY)
    assert any("names parent 000000000000" in p for p in problems_of([first, resigned]))
    elsewhere = forged(first, issuer_org="org-z")
    assert any("issuer organisation" in p for p in problems_of([first, elsewhere]))


def test_signatures_keys_revocation_and_time_are_each_checked():
    first = root()
    second = child(first)
    unsigned = second.model_copy(update={"signature": None})
    assert any("is not signed" in p for p in problems_of([first, unsigned]))
    edited = second.model_copy(update={"floor": "H"})
    assert any("bad-signature" in p for p in problems_of([first, edited]))
    assert any("untrusted-key" in p for p in problems_of([first, second], KeyRing.of(ROOT_KEY)))
    revoked = RING.revoked("audit-agent", (NOW - timedelta(days=1)).isoformat())
    assert not verify_chain([first, second], revoked, at=NOW).ok
    named = verify_chain([first, second], RING, at=NOW, revoked=[second.digest])
    assert any("is revoked" in p for p in named.problems)
    late = NOW + timedelta(days=31)
    assert any("expired at" in p for p in problems_of([first, second], RING, late))
    future = root(not_before_utc=(NOW + timedelta(days=1)).isoformat())
    assert any("not in force until" in p for p in problems_of([future]))


def test_an_empty_chain_a_root_with_a_parent_and_an_overlong_chain_are_refused():
    assert verify_chain([], RING).problems == ["the chain holds no receipt"]
    first = root()
    second = child(first)
    assert any("is the root but names a parent" in p for p in problems_of([second]))
    assert any("at most 16" in p for p in verify_chain([first] * 17, RING).problems)


def test_a_child_pattern_is_inside_a_parent_only_when_everything_it_matches_is():
    assert _within("src/a/*", ["src/*"]) and _within("src/*", ["src/*"])
    assert _within("src/a.txt", ["src/?.txt"]) and _within("x", ["*"])
    assert not _within("src/*", ["src/?"]) and not _within("src/*", ["src/a/*"])
    assert not _within("src/../etc/*", ["src/*"]) and not _within("*.txt", ["src/*.txt"])


def call(
    guard,
    tool="write_draft",
    capability="draft.write",
    side="mutating",
    paths=("out/sub/a.txt",),
    **extra,
):
    return guard.admit(
        tool=tool,
        capability=capability,
        side_effect=side,
        paths=list(paths),
        paths_known=extra.pop("paths_known", True),
        **extra,
    )


def guard_of(*receipts):
    chain = list(receipts)
    return DelegationGuard(chain, verify_chain(chain, RING, at=NOW))


def test_the_guard_holds_each_call_to_the_last_receipt_and_counts_them():
    first = root()
    guard = guard_of(first, child(first))
    assert call(guard) is None
    assert 'tool "run_command"' in call(guard, tool="run_command")
    assert 'capability "net.fetch"' in call(guard, capability="net.fetch")
    assert "destructive call exceeds the mutating" in call(guard, side="destructive")
    assert 'path "out/other/a.txt" is outside' in call(guard, paths=("out/other/a.txt",))
    assert "outside" in call(guard, paths=("../secret.txt",))
    assert "names no target path" in call(guard, paths=(), paths_known=False)
    reading = {"tool": "read_draft", "capability": "draft.read", "side": "read_only", "paths": ()}
    assert call(guard, **reading) is None
    assert call(guard) is None and guard.calls == 3
    assert "3 call(s) are used up" in call(guard)


def test_a_receipt_that_lapses_during_a_run_stops_the_calls():
    first = root()
    guard = guard_of(first, child(first))
    assert call(guard, now=NOW) is None
    assert "receipt 0 expired at" in call(guard, now=NOW + timedelta(days=31))


def test_a_guard_needs_a_chain_that_verified():
    first = root()
    with pytest.raises(ValueError, match="verified"):
        DelegationGuard([first], verify_chain([first], RING, at=NOW + timedelta(days=99)))


def test_the_floor_raises_what_the_policy_requires_and_never_lowers_it():
    guard = guard_of(root(floor="H"))
    plain = Requirement(cls=DeciderClass.D, rule_id="r", policy_id="p")
    raised = guard.raised(plain, "mutating")
    assert raised.cls is DeciderClass.H and raised.advised
    assert raised.rule_id.startswith("r+delegated:")
    assert guard.raised(None, "mutating").cls is DeciderClass.H
    assert guard.raised(None, "read_only") is None
    strict = Requirement(cls=DeciderClass.H, rule_id="s", policy_id="p")
    assert guard.raised(strict, "mutating") is strict
    assert guard_of(root()).raised(None, "mutating") is None


AGENT = definition(tools=[BUILTIN["write_draft"]], max_iterations=10)


def options(chain=None, **extra):
    fields = {
        "model_endpoint": ENDPOINT,
        "permissions": {
            "capabilities": ["draft.write"],
            "approved_capabilities": ["draft.write"],
        },
        "declared_output_paths": ["out/a.txt", "out/b.txt", "elsewhere.txt"],
        **extra,
    }
    if chain is not None:
        fields["delegation"] = [item.model_dump(mode="json") for item in chain]
    return TaskRunOptions.model_validate(fields)


def write(call_id, path):
    return tool_chat(call_id, "write_draft", {"path": path, "content": "x"})


def run(tmp_path, bodies, run_options, keys=RING):
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(
        services, transport=ScriptedChatTransport(bodies), delegation_keys=keys
    )
    return arun(runner.run(AGENT, task(), run_options)), services


def agent_chain(**fields):
    return [root(scope=scope(paths=["out/*"], max_calls=2), **fields)]


def test_a_run_acts_within_its_delegation_and_is_stopped_at_the_first_call_outside_it(tmp_path):
    bodies = [
        write("c1", "out/a.txt"),
        write("c2", "out/b.txt"),
        write("c3", "elsewhere.txt"),
        final_chat(),
    ]
    result, services = run(tmp_path, bodies, options(agent_chain()))
    workspace = services.run_root / "workspaces" / "t1"
    assert (workspace / "out" / "a.txt").exists() and (workspace / "out" / "b.txt").exists()
    assert not (workspace / "elsewhere.txt").exists()
    assert result.status.value == "blocked"
    assert "does not allow this call" in result.reason and "elsewhere.txt" in result.reason
    kinds = [item.event_type for item in services.telemetry.iter_events("t1")]
    assert "delegation.chain-accepted" in kinds


@pytest.mark.parametrize("most", ["read_only", "mutating"])
def test_a_delegated_agent_can_read_through_the_real_tools(tmp_path, most):
    held = scope(capabilities=None, tools=None, paths=None, max_side_effect=most, max_calls=5)
    services = AgentRuntimeServices.open(tmp_path / "service")
    bodies = [tool_chat("c1", "glob", {"pattern": "*"}), final_chat()]
    runner = AgentTaskRunner(
        services, transport=ScriptedChatTransport(bodies), delegation_keys=RING
    )
    reader = definition(tools=[BUILTIN["glob"]], max_iterations=4)
    allowed = options([root(scope=held)], permissions={"capabilities": ["filesystem.read"]})
    assert arun(runner.run(reader, task(), allowed)).status.value == "completed"


def test_the_budget_of_the_last_receipt_ends_the_runs_calls(tmp_path):
    chain = [root(scope=scope(paths=["out/*"], max_calls=1))]
    bodies = [write("c1", "out/a.txt"), write("c2", "out/b.txt"), final_chat()]
    result, services = run(tmp_path, bodies, options(chain))
    workspace = services.run_root / "workspaces" / "t1"
    assert (workspace / "out" / "a.txt").exists() and not (workspace / "out" / "b.txt").exists()
    assert "1 call(s) are used up" in result.reason


def test_a_floor_of_a_person_blocks_a_call_only_a_standing_approval_covered(tmp_path):
    _result, services = run(
        tmp_path, [write("c1", "out/a.txt"), final_chat()], options(agent_chain(floor="D"))
    )
    assert (services.run_root / "workspaces" / "t1" / "out" / "a.txt").exists()
    result, other = run(
        tmp_path / "strict",
        [write("c1", "out/a.txt"), final_chat()],
        options(agent_chain(floor="H")),
    )
    assert not (other.run_root / "workspaces" / "t1" / "out" / "a.txt").exists()
    events = json.dumps([item.model_dump(mode="json") for item in result.events])
    assert "TOOL_APPROVAL_REQUIRED" in events


def test_a_chain_that_fails_or_is_for_another_agent_is_refused_before_the_run(tmp_path):
    with pytest.raises(TaskOptionError, match="needs the runner's delegation_keys"):
        run(tmp_path, [final_chat()], options(agent_chain()), keys=None)
    with pytest.raises(TaskOptionError, match="does not verify"):
        run(tmp_path / "b", [final_chat()], options(agent_chain()), keys=KeyRing.of(AGENT_KEY))
    stranger = [root(subject="someone-else")]
    with pytest.raises(TaskOptionError, match='granted to "someone-else", but this agent is'):
        run(tmp_path / "c", [final_chat()], options(stranger))
    expired = [root(expires_at_utc=(datetime.now(UTC) - timedelta(days=1)).isoformat())]
    with pytest.raises(TaskOptionError, match="expired at"):
        run(tmp_path / "d", [final_chat()], options(expired))


def test_the_command_line_verifies_a_chain_against_a_key_ring(tmp_path):
    first = root()
    second = child(first)
    chain = [first.model_dump(mode="json"), second.model_dump(mode="json")]
    (tmp_path / "chain.json").write_text(json.dumps(chain), encoding="utf-8")
    RING.write(tmp_path / "ring.json")
    files = (tmp_path / "chain.json", tmp_path / "ring.json")
    done = cli("verify-delegation", *files, "--at", NOW.isoformat())
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["ok"] is True
    late = cli("verify-delegation", *files, "--at", (NOW + timedelta(days=40)).isoformat())
    assert late.returncode == 1 and "expired at" in late.stdout
    revoked = cli("verify-delegation", *files, "--at", NOW.isoformat(), "--revoked", second.digest)
    assert revoked.returncode == 1 and "is revoked" in revoked.stdout
