import pytest

from nailong_agent_sdk.foundations.errors import mask_known_keys

BODY = "a1B2c3D4e5F6" * 4


@pytest.mark.parametrize(
    "text",
    [
        f"key is sk-ant-api03-{BODY}",
        f"export TOKEN=ghp_{BODY[:36]}",
        f"-----BEGIN PRIVATE KEY-----\n{BODY}\n-----END PRIVATE KEY-----",
        f"postgres://admin:{BODY}@db/main",
    ],
)
def test_a_known_credential_is_masked_wherever_it_stands(text):
    masked = mask_known_keys({"a": [text], "b": (text,)})
    assert BODY[:30] not in str(masked) and "[REDACTED]" in masked["a"][0]
    assert isinstance(masked["b"], tuple)


def test_ordinary_values_are_kept_whatever_their_name():
    value = {"token": "ID_EX", "password_field": "reset", "secret": 4, "url": "https://a.b/c@d"}
    assert mask_known_keys(value) == value


def test_masking_twice_changes_nothing_more():
    once = mask_known_keys(f"sk-ant-api03-{BODY}")
    assert mask_known_keys(once) == once
