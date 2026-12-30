import pytest

from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.starter.chain_log import ChainedLog


def log_with_torn_tail(tmp_path):
    path = tmp_path / "log.jsonl"
    log = ChainedLog(path, "Log")
    log.append({"a": 1}, new=True)
    log.append({"a": 2})
    with path.open("ab") as handle:
        handle.write(b'{"a":3,"prev')
    return path, log


def values(records):
    return [record["a"] for record in records]


def test_a_line_cut_by_a_crash_is_left_out_when_reading(tmp_path):
    _path, log = log_with_torn_tail(tmp_path)
    assert values(log.read()) == [1, 2]


def test_the_next_append_sets_the_cut_line_aside_and_goes_on(tmp_path):
    path, log = log_with_torn_tail(tmp_path)
    log.append({"a": 4})
    assert values(ChainedLog(path, "Log").read()) == [1, 2, 4]
    assert (tmp_path / "log.jsonl.torn").read_bytes().startswith(b'{"a":3,"prev')


def test_a_damaged_line_that_is_not_the_last_is_still_an_error(tmp_path):
    path, log = log_with_torn_tail(tmp_path)
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(lines[0].replace(b"1", b"9", 1) + lines[1])
    with pytest.raises(AgentSdkError, match="fails verification at line 1"):
        log.read()
