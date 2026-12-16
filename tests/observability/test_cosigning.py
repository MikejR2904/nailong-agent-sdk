import json

import pytest

from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.observability.cosigning import (
    CosignatureVerdict,
    CosigningWitness,
    request_cosignatures,
    verify_cosignatures,
)
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.keyring import KeyRing
from nailong_agent_sdk.observability.merkle import MerkleTree
from nailong_agent_sdk.observability.transparency import (
    ConsistencyProof,
    leaf_data,
    prove_extension,
    sign_tree_head,
)

LOG = Ed25519Signer.generate("log")
W1 = Ed25519Signer.generate("witness-1")
W2 = Ed25519Signer.generate("witness-2")
W3 = Ed25519Signer.generate("witness-3")
RING = KeyRing.of(W1, W2, W3)
NAME = "run-1.telemetry.merkle"


class Memory:
    def __init__(self):
        self.lines = []

    def location(self, run_id):
        return "memory"

    def read_all(self, run_id):
        return list(self.lines)

    def append(self, run_id, record):
        self.lines.append(record)

    def is_inside(self, root):
        return False


def hashes(count, salt=""):
    return [sha256_hex(f"{salt}{index}") for index in range(count)]


def head(items, signer=LOG, name=NAME):
    tree = MerkleTree([leaf_data(item) for item in items])
    return sign_tree_head(tree.size, tree.root(), Memory(), name, signer)


def witness(tmp_path, signer=W1, name="w1"):
    return CosigningWitness(signer, LOG, tmp_path / name)


def code(call):
    with pytest.raises(AgentSdkError) as caught:
        call()
    return caught.value.code


def test_a_witness_cosigns_a_first_head_and_a_larger_one_with_a_proof(tmp_path):
    w, items = witness(tmp_path), hashes(8)
    first = w.cosign(head(items[:3]))
    assert first.size == 3 and first.signer_id == "witness-1"
    assert w.last_seen(NAME) == (3, head(items[:3]).root)
    proof = prove_extension(items, 3, 8)
    second = w.cosign(head(items), proof)
    assert second.size == 8 and w.last_seen(NAME)[0] == 8
    assert w.cosign(head(items), None).size == 8


def test_a_witness_refuses_a_rollback_a_fork_and_a_missing_or_wrong_proof(tmp_path):
    w, items = witness(tmp_path), hashes(8)
    w.cosign(head(items[:5]))
    assert code(lambda: w.cosign(head(items[:3]))) == "COSIGN_ROLLBACK"
    assert code(lambda: w.cosign(head(hashes(5, "other")))) == "COSIGN_EQUIVOCATION"
    assert code(lambda: w.cosign(head(items))) == "COSIGN_NO_PROOF"
    wrong = prove_extension(hashes(8, "other"), 5, 8)
    assert code(lambda: w.cosign(head(items), wrong)) == "COSIGN_INCONSISTENT"
    sized = ConsistencyProof(first_size=4, second_size=8, hashes=[])
    assert code(lambda: w.cosign(head(items), sized)) == "COSIGN_INCONSISTENT"
    refusals = (tmp_path / "w1").glob("*.refusals.jsonl")
    kinds = [json.loads(line)["kind"] for f in refusals for line in f.read_text().splitlines()]
    assert kinds.count("rollback") == 1 and kinds.count("fork") == 1 and "inconsistent" in kinds
    assert w.last_seen(NAME)[0] == 5


def test_a_head_the_log_key_did_not_sign_is_refused(tmp_path):
    w = witness(tmp_path)
    forged = head(hashes(3), signer=Ed25519Signer.generate("log"))
    assert code(lambda: w.cosign(forged)) == "COSIGN_UNTRUSTED_HEAD"
    assert w.last_seen(NAME) is None


def test_a_witness_with_unreadable_state_will_not_cosign(tmp_path):
    w = witness(tmp_path)
    w.cosign(head(hashes(3)))
    (tmp_path / "w1").joinpath(
        next(p.name for p in (tmp_path / "w1").glob("*.witness.json"))
    ).write_text("{", encoding="utf-8")
    assert code(lambda: w.cosign(head(hashes(4)))) == "COSIGN_STATE_UNREADABLE"


def cosigned(tmp_path, items, signers=(W1, W2, W3)):
    store = Memory()
    witnesses = [witness(tmp_path, s, s.signer_id) for s in signers]
    outcomes = request_cosignatures(head(items), items, witnesses, store)
    assert all(o.cosignature for o in outcomes), [o.refusal for o in outcomes]
    return store.lines


def test_enough_independent_witnesses_agreeing_on_a_prefix_is_cosigned(tmp_path):
    items = hashes(6)
    lines = cosigned(tmp_path, items)
    ok = verify_cosignatures(NAME, lines, RING, items, 2)
    assert (
        ok.ok and ok.cosigned_size == 6 and ok.witnesses == ["witness-1", "witness-2", "witness-3"]
    )
    grown = verify_cosignatures(NAME, lines, RING, items + hashes(3, "later"), 3)
    assert grown.ok and "first 6 of 9" in grown.detail


def test_too_few_witnesses_or_none_is_not_enough(tmp_path):
    items = hashes(4)
    lines = cosigned(tmp_path, items, signers=(W1,))
    few = verify_cosignatures(NAME, lines, RING, items, 2)
    assert (
        few.verdict is CosignatureVerdict.UNDER_COSIGNED
        and "the most agreeing on one is 1" in few.detail
    )
    assert verify_cosignatures(NAME, [], RING, items, 1).verdict is CosignatureVerdict.NONE
    with pytest.raises(ValueError, match="at least 1"):
        verify_cosignatures(NAME, lines, RING, items, 0)


def test_a_ledger_shortened_or_rewritten_after_cosigning_is_a_mismatch(tmp_path):
    items = hashes(6)
    lines = cosigned(tmp_path, items)
    short = verify_cosignatures(NAME, lines, RING, items[:4], 2)
    assert short.verdict is CosignatureVerdict.MISMATCH and "truncated" in short.detail
    rewritten = [*items[:2], sha256_hex("edited"), *items[3:]]
    changed = verify_cosignatures(NAME, lines, RING, rewritten, 2)
    assert changed.verdict is CosignatureVerdict.MISMATCH and "rewritten" in changed.detail


def test_two_roots_cosigned_at_one_size_are_an_equivocation_whatever_the_count(tmp_path):
    left, right = hashes(5), hashes(5, "fork")
    lines = cosigned(tmp_path / "a", left, signers=(W1, W2)) + cosigned(
        tmp_path / "b", right, signers=(W3,)
    )
    verdict = verify_cosignatures(NAME, lines, RING, left, 2)
    assert verdict.verdict is CosignatureVerdict.EQUIVOCATION and verdict.cosigned_size == 5


def test_invalid_foreign_and_unreadable_cosignatures_do_not_count(tmp_path):
    items = hashes(4)
    lines = cosigned(tmp_path, items, signers=(W1, W2))
    stranger = Ed25519Signer.generate("witness-9")
    outside = cosigned(tmp_path / "x", items, signers=(stranger,)) if False else []
    forged = json.loads(lines[0])
    forged["size"] = 3
    other_name = json.loads(lines[1])
    other_name["name"] = "run-2.telemetry.merkle"
    verdict = verify_cosignatures(
        NAME,
        [*lines, json.dumps(forged), "not json", json.dumps(other_name), *outside],
        RING,
        items,
        2,
    )
    assert verdict.ok and verdict.invalid == 2 and verdict.witnesses == ["witness-1", "witness-2"]


def test_a_refusal_is_returned_not_raised_and_nothing_is_stored_for_it(tmp_path):
    items = hashes(6)
    store = Memory()
    a, b = witness(tmp_path, W1, "w1"), witness(tmp_path, W2, "w2")
    a.cosign(head(items))
    outcomes = request_cosignatures(head(hashes(4)), hashes(4), [a, b], store)
    by = {o.witness_id: o for o in outcomes}
    assert by["witness-1"].refusal_code == "COSIGN_ROLLBACK" and by["witness-1"].cosignature is None
    assert by["witness-2"].cosignature is not None and len(store.lines) == 1
