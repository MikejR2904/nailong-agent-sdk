import hashlib
import random
from collections import Counter

import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.foundations.errors import AgentSdkError  # noqa: E402
from nailong_agent_sdk.observability.timestamp import (  # noqa: E402
    _integer,
    _oid,
    _tlv,
    parse_token,
)
from tests.support.fake_tsa import FakeTsa  # noqa: E402

DIGEST = hashlib.sha256(b"payload").digest()


@pytest.fixture(scope="module")
def tsa():
    return FakeTsa(kind="ec")


def refused(data, roots=None):
    with pytest.raises(AgentSdkError) as caught:
        parse_token(data, DIGEST, roots)
    return caught.value


def sequence(*parts):
    return _tlv(0x30, b"".join(parts))


@pytest.mark.parametrize(
    ("data", "code", "words"),
    [
        (b"", "TIMESTAMP_DER_INVALID", "tag and length"),
        (bytes([0x30, 0x80]), "TIMESTAMP_DER_INVALID", "unusable length"),
        (bytes([0x30, 0x05, 0x01]), "TIMESTAMP_DER_INVALID", "claims 5 bytes"),
        (sequence(), "TIMESTAMP_DER_INVALID", "starts with a status"),
        (sequence(sequence(_integer(2))), "TIMESTAMP_REFUSED", "PKIStatus 2"),
        (sequence(sequence(_integer(0))), "TIMESTAMP_DER_INVALID", "carries no token"),
        (
            sequence(sequence(_integer(0)), sequence(_oid("1.2.3.4"), _tlv(0xA0, b""))),
            "TIMESTAMP_DER_INVALID",
            "not CMS SignedData",
        ),
        (sequence(sequence(_integer(0)), sequence()), "TIMESTAMP_DER_INVALID", "not a well-formed"),
    ],
    ids=[
        "empty",
        "indefinite length",
        "length beyond the data",
        "no status",
        "refused",
        "granted without a token",
        "not CMS",
        "token with no content",
    ],
)
def test_a_reply_that_is_not_a_time_stamp_is_refused_with_the_reason(data, code, words):
    error = refused(data)
    assert error.code == code and words in error.message


def mutations(valid, seed, count):
    rng = random.Random(seed)
    cases = [valid[:size] for size in range(0, len(valid), 31)]
    for _ in range(count):
        damaged = bytearray(valid)
        for _ in range(rng.randint(1, 4)):
            damaged[rng.randrange(len(damaged))] = rng.randrange(256)
        cases.append(bytes(damaged))
    return cases


@pytest.mark.parametrize("verified", [False, True], ids=["imprint only", "with trusted roots"])
def test_a_damaged_reply_fails_with_the_sdks_error_and_never_another_exception(tsa, verified):
    valid = tsa.stamp(DIGEST)
    roots = [tsa.root] if verified else None
    seen, escaped = Counter(), Counter()
    for data in mutations(valid, 20261128, 500):
        try:
            parse_token(data, DIGEST, roots)
            seen["parsed"] += 1
        except AgentSdkError as error:
            seen[error.code] += 1
        except Exception as error:
            escaped[type(error).__name__] += 1
    assert not escaped, dict(escaped)
    assert seen["TIMESTAMP_DER_INVALID"] > 0
    assert seen["parsed"] < sum(seen.values())


def test_the_undamaged_reply_still_verifies(tsa):
    assert parse_token(tsa.stamp(DIGEST), DIGEST, [tsa.root]).signer_subject == "CN=Test TSA"
