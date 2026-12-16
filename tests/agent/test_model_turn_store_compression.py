import tracemalloc
import zlib

import pytest

from nailong_agent_sdk.agent import model_recording
from nailong_agent_sdk.agent.model_recording import (
    COMPRESS_MIN_BYTES,
    COMPRESSED_SUFFIX,
    MODEL_TURN_DIRECTORY,
    ModelTurnStore,
)
from nailong_agent_sdk.foundations.hashing import canonical_hash, canonical_json


def body_of_size(size):
    filler = size - len(canonical_json({"text": ""}).encode("utf-8"))
    body = {"text": "a" * filler}
    assert len(canonical_json(body).encode("utf-8")) == size
    return body


def forms(tmp_path, digest):
    directory = tmp_path / MODEL_TURN_DIRECTORY
    return (directory / f"{digest}.json").is_file(), (
        directory / f"{digest}{COMPRESSED_SUFFIX}"
    ).is_file()


@pytest.mark.parametrize(
    ("size", "packed"),
    [(COMPRESS_MIN_BYTES - 1, False), (COMPRESS_MIN_BYTES, True), (COMPRESS_MIN_BYTES + 1, True)],
)
def test_a_body_is_deflated_from_exactly_the_minimum_size_and_reads_back(tmp_path, size, packed):
    store = ModelTurnStore(tmp_path)
    body = body_of_size(size)
    digest = store.put(body, compress=True)
    assert forms(tmp_path, digest) == (not packed, packed)
    assert store.get(digest) == body and digest == canonical_hash(body)


def test_a_body_that_deflates_no_smaller_is_kept_plain(tmp_path, monkeypatch):
    monkeypatch.setattr(model_recording.zlib, "compress", lambda data, level: data + b"!")
    store = ModelTurnStore(tmp_path)
    body = body_of_size(COMPRESS_MIN_BYTES * 2)
    digest = store.put(body, compress=True)
    assert forms(tmp_path, digest) == (True, False)
    assert store.get(digest) == body


def test_text_in_other_scripts_with_escapes_and_separators_survives_deflation(tmp_path):
    text = (
        "".join(chr(code) for code in (0x63A8, 0x7406, 0xFF1A, 0x5148, 0x8FC7, 0x6EE4))
        + " "
        + chr(0x1F642)
        + " caf"
        + chr(0xE9)
        + " na"
        + chr(0xEF)
        + "ve "
        + chr(0x2028)
        + " "
        + chr(92)
        + " "
        + chr(34)
        + " "
        + chr(10)
        + chr(9)
    ) * 40
    body = {"kind": "reported", "text": text}
    store = ModelTurnStore(tmp_path)
    digest = store.put(body, compress=True)
    assert forms(tmp_path, digest) == (False, True)
    assert store.get(digest) == body and digest == canonical_hash(body)
    assert store.get(digest)["text"] == text


def inflating(tmp_path, store, size):
    digest = store.put(body_of_size(COMPRESS_MIN_BYTES * 2), compress=True)
    path = tmp_path / MODEL_TURN_DIRECTORY / f"{digest}{COMPRESSED_SUFFIX}"
    path.write_bytes(zlib.compress(b'"' + b"0" * size + b'"', 9))
    return digest, path


def test_a_small_file_that_expands_past_the_limit_is_refused_without_expanding_it(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(model_recording, "MAX_STORED_BODY_BYTES", 1 * 2**20)
    store = ModelTurnStore(tmp_path)
    digest, path = inflating(tmp_path, store, 64 * 2**20)
    assert path.stat().st_size < 128 * 2**10
    tracemalloc.start()
    try:
        with pytest.raises(ValueError, match="expands past the 1048576-byte limit") as raised:
            store.get(digest)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert digest[:12] in str(raised.value) and "no longer hashes to its name" in str(raised.value)
    assert peak < 8 * 2**20


def test_a_body_exactly_at_the_limit_is_read_and_one_byte_over_is_refused(tmp_path, monkeypatch):
    limit = 4096
    monkeypatch.setattr(model_recording, "MAX_STORED_BODY_BYTES", limit)
    store = ModelTurnStore(tmp_path)
    exact = body_of_size(limit)
    digest = store.put(exact, compress=True)
    assert forms(tmp_path, digest) == (False, True) and store.get(digest) == exact
    over = body_of_size(limit + 1)
    digest = store.put(over, compress=True)
    with pytest.raises(ValueError, match="expands past the 4096-byte limit"):
        store.get(digest)


def test_a_stream_cut_short_is_reported_as_unreadable_not_as_a_shorter_body(tmp_path):
    store = ModelTurnStore(tmp_path)
    digest = store.put(body_of_size(COMPRESS_MIN_BYTES * 4), compress=True)
    path = tmp_path / MODEL_TURN_DIRECTORY / f"{digest}{COMPRESSED_SUFFIX}"
    path.write_bytes(path.read_bytes()[:-6])
    with pytest.raises(ValueError, match="cannot be read"):
        store.get(digest)
