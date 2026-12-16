import random
import string
from enum import IntEnum, StrEnum

import pytest

from nailong_agent_sdk.foundations import jcs
from nailong_agent_sdk.foundations.jcs import jcs_bytes, jcs_hash, jcs_json

ALPHABET = string.printable + "".join(
    map(
        chr,
        [0, 1, 0x1F, 0x7F, 0xE9, 0xDF, 0x6F22, 0x2028, 0x2029, 0xD7FF, 0xE000, 0xFFFD, 0xFFFF]
        + [0x1F600, 0x10000, 0x10FFFF],
    )
)


def reference(value):
    return "".join(jcs._emit(value, "$"))


def outcome(function, value):
    try:
        return ("ok", function(value))
    except (TypeError, ValueError) as error:
        return (type(error).__name__, str(error))


def text(rng):
    return "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 8)))


def structure(rng, depth=0):
    roll = rng.random()
    if depth > 3 or roll < 0.35:
        return rng.choice(
            [None, True, False, 0, -7, 2**63, -(10**30), text(rng), 1.5, 100.0, 1e21, -0.0, 1e-7]
        )
    if roll < 0.65:
        return [structure(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    if roll < 0.72:
        return tuple(structure(rng, depth + 1) for _ in range(rng.randint(0, 3)))
    return {text(rng): structure(rng, depth + 1) for _ in range(rng.randint(0, 5))}


def test_the_fast_path_writes_what_the_rule_by_rule_path_writes():
    rng = random.Random(20261126)
    for _ in range(6000):
        value = structure(rng)
        assert outcome(jcs_json, value) == outcome(reference, value), repr(value)


def test_a_plain_value_is_written_without_the_slow_path(monkeypatch):
    def refuse(*args, **fields):
        raise AssertionError("the slow path ran")

    monkeypatch.setattr(jcs, "_emit", refuse)
    value = {"b": [1, "x", None, True], "a": {"é": 2, "z": ""}, "n": -5, "big": 2**70}
    assert (
        jcs_json(value)
        == '{"a":{"z":"","é":2},"b":[1,"x",null,true],"big":1180591620717411303424,"n":-5}'
    )


def test_a_float_takes_the_slow_path_and_is_written_as_the_rfc_says():
    assert jcs_json({"x": 100.0, "y": 1e-7, "z": 1e21, "w": 1.5}) == (
        '{"w":1.5,"x":100,"y":1e-7,"z":1e+21}'
    )


def test_keys_are_ordered_by_utf16_code_unit_not_code_point():
    top, emoji = chr(0xFFFF), chr(0x1F600)
    value = {top: 1, emoji: 2, "a": 3}
    assert jcs_json(value) == '{"a":3,"' + emoji + '":2,"' + top + '":1}'
    assert jcs_json(value) == reference(value)


def test_a_subclass_of_a_plain_type_is_not_assumed_plain():
    class Count(IntEnum):
        THREE = 3

    class Word(StrEnum):
        HELLO = "hello"

    value = {"n": Count.THREE, "w": Word.HELLO}
    assert jcs_json(value) == '{"n":3,"w":"hello"}' == reference(value)


@pytest.mark.parametrize(
    "value",
    [
        {1: "a"},
        {"a": float("nan")},
        {"a": float("inf")},
        ["\ud800"],
        {"\udfff": 1},
        {"a": {1, 2}},
        {"a": b"bytes"},
    ],
    ids=["int key", "nan", "infinity", "lone surrogate", "surrogate key", "set", "bytes"],
)
def test_a_value_with_no_canonical_form_fails_the_same_way_on_both_paths(value):
    left, right = outcome(jcs_json, value), outcome(reference, value)
    assert left == right and left[0] != "ok"


def test_the_bytes_and_the_hash_follow_the_text():
    value = {"k": ["é", 1]}
    assert jcs_bytes(value) == jcs_json(value).encode("utf-8")
    assert jcs_hash(value) == jcs.sha256_hex(jcs_bytes(value))
