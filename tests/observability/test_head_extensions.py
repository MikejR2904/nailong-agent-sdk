import json

from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.merkle import MerkleTree
from nailong_agent_sdk.observability.sinks import FileCheckpointSink, checkpoint_path
from nailong_agent_sdk.observability.transparency import (
    MerkleTreeHead,
    TreeHeadVerdict,
    leaf_data,
    publish_tree_head,
    sign_tree_head,
    verify_head_history,
    verify_tree_heads,
)

SIGNER = Ed25519Signer.generate("log")
NAME = "r1.telemetry.merkle"


def hashes(count, salt=""):
    return [sha256_hex(f"{salt}{index}") for index in range(count)]


def published(tmp_path, sizes, salt=""):
    sink = FileCheckpointSink(tmp_path)
    ledger = hashes(max(sizes), salt)
    for size in sizes:
        publish_tree_head(ledger[:size], sink, NAME, SIGNER)
    return sink, ledger


def stored(sink):
    return [json.loads(line) for line in sink.read_all(NAME)]


def rewrite(sink, heads):
    path = checkpoint_path(sink.directory, NAME)
    path.write_text("".join(json.dumps(head) + "\n" for head in heads), encoding="utf-8")


def test_each_head_after_the_first_carries_a_proof_it_extends_the_last(tmp_path):
    sink, ledger = published(tmp_path, [3, 7, 12])
    heads = stored(sink)
    assert heads[0]["extension"] is None
    assert [(h["extension"]["first_size"], h["extension"]["second_size"]) for h in heads[1:]] == [
        (3, 7),
        (7, 12),
    ]
    outcome = verify_tree_heads(ledger, sink, NAME, SIGNER)
    assert outcome.ok and outcome.verdict is TreeHeadVerdict.MATCHES and outcome.extensions == 2


def test_the_history_can_be_checked_with_no_ledger_at_all(tmp_path):
    sink, _ledger = published(tmp_path, [2, 5, 9])
    done = verify_head_history(sink, NAME, SIGNER)
    assert done.ok and "2 proof(s) of extension verified" in done.detail
    assert not verify_head_history(sink, "other.merkle", SIGNER).ok


def test_two_heads_of_one_size_with_different_roots_are_two_histories(tmp_path):
    sink = FileCheckpointSink(tmp_path)
    for salt in ("", "fork"):
        tree = MerkleTree([leaf_data(item) for item in hashes(6, salt)])
        sign_tree_head(tree.size, tree.root(), sink, NAME, SIGNER)
    outcome = verify_tree_heads(hashes(6), sink, NAME, SIGNER)
    assert (
        outcome.verdict is TreeHeadVerdict.FORKED and "two different roots at 6" in outcome.detail
    )
    assert not verify_head_history(sink, NAME, SIGNER).ok


def test_a_proof_that_does_not_verify_is_a_fork_even_though_it_is_unsigned(tmp_path):
    sink, ledger = published(tmp_path, [3, 8])
    heads = stored(sink)
    heads[1]["extension"]["hashes"][0] = sha256_hex("not the sibling")
    rewrite(sink, heads)
    outcome = verify_tree_heads(ledger, sink, NAME, SIGNER)
    assert outcome.verdict is TreeHeadVerdict.FORKED
    assert "carries a proof that it extends the head of 3 records" in outcome.detail
    assert not verify_head_history(sink, NAME, SIGNER).ok


def test_a_proof_for_a_head_that_was_removed_is_not_held_against_the_log(tmp_path):
    sink, ledger = published(tmp_path, [3, 6, 9])
    heads = stored(sink)
    rewrite(sink, [heads[0], heads[2]])
    assert verify_head_history(sink, NAME, SIGNER).ok
    assert verify_tree_heads(ledger, sink, NAME, SIGNER).ok


def test_heads_published_before_proofs_existed_still_verify(tmp_path):
    sink = FileCheckpointSink(tmp_path)
    ledger = hashes(10)
    for size in (4, 10):
        tree = MerkleTree([leaf_data(item) for item in ledger[:size]])
        sign_tree_head(tree.size, tree.root(), sink, NAME, SIGNER)
    legacy = [{k: v for k, v in head.items() if k != "extension"} for head in stored(sink)]
    rewrite(sink, legacy)
    assert verify_tree_heads(ledger, sink, NAME, SIGNER).ok
    assert MerkleTreeHead.model_validate(legacy[0]).extension is None
    assert verify_head_history(sink, NAME, SIGNER).detail.startswith("2 head(s)")


def test_the_proof_is_not_part_of_what_is_signed_and_a_stamp_ignores_it(tmp_path):
    sink, _ledger = published(tmp_path, [3, 8])
    head = MerkleTreeHead.model_validate(stored(sink)[1])
    bare = head.model_copy(update={"extension": None})
    assert head.signed_message() == bare.signed_message()
    assert "extension" not in head.content()
    assert SIGNER.verify(bare.signed_message(), head.signature)


def test_a_ledger_that_shrank_gets_no_proof_and_an_equal_size_gets_none(tmp_path):
    sink = FileCheckpointSink(tmp_path)
    ledger = hashes(8)
    for size in (5, 5, 3):
        publish_tree_head(ledger[:size], sink, NAME, SIGNER)
    assert all(head["extension"] is None for head in stored(sink))


def test_a_head_signed_by_another_key_is_refused_by_the_history_check(tmp_path):
    sink, _ledger = published(tmp_path, [3, 6])
    stranger = Ed25519Signer.generate("log")
    assert not verify_head_history(sink, NAME, stranger).ok
