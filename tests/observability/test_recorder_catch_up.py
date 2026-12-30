import time

import pytest

from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.observability.audit_log import AuditTranscriptStore
from nailong_agent_sdk.observability.recorder.mirror import RecorderMirror


class Recorder:
    def __init__(self, code=None):
        self.code = code
        self.calls = 0
        self.kept = {}

    def append(self, run_id, store, sequence, record_hash, previous, record=None):
        self.calls += 1
        if self.code is not None:
            raise AgentSdkError(self.code, "not now")
        self.kept[(run_id, store, sequence)] = record_hash

    def close(self):
        return None


def ledger(tmp_path, mirror):
    audit = AuditTranscriptStore(tmp_path)
    mirror.attach(None, audit)
    return audit


def wait_for(condition, seconds=10.0):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        time.sleep(0.01)
    return condition()


def test_records_missed_during_an_outage_arrive_when_the_recorder_is_back(tmp_path):
    recorder = Recorder("RECORDER_UNREACHABLE")
    mirror = RecorderMirror(recorder, asynchronous=True, retry_seconds=0.05)
    audit = ledger(tmp_path, mirror)
    for number in range(3):
        audit.append("r1", "note", {"n": number})
    assert wait_for(lambda: recorder.calls >= 2) and not recorder.kept
    recorder.code = None
    assert wait_for(lambda: len(recorder.kept) == 3)
    audit.append("r1", "note", {"n": 3})
    assert wait_for(lambda: len(recorder.kept) == 4)
    audit.close()
    mirror.close()


def test_a_recorder_that_refused_a_record_is_not_asked_again(tmp_path):
    recorder = Recorder("RECORDER_REJECTED")
    mirror = RecorderMirror(recorder, asynchronous=True, retry_seconds=0.02)
    audit = ledger(tmp_path, mirror)
    audit.append("r1", "note", {"n": 1})
    assert wait_for(lambda: recorder.calls == 1)
    time.sleep(0.2)
    assert recorder.calls == 1
    audit.close()
    mirror.close()


@pytest.mark.parametrize("seconds", [0, -1.0])
def test_a_wait_that_is_not_positive_is_refused(seconds):
    with pytest.raises(ValueError, match="retry_seconds must be above 0"):
        RecorderMirror(Recorder(), retry_seconds=seconds)
