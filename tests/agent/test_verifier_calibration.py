import json
import random
from datetime import UTC, datetime, timedelta

import pytest

from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.agent.verification import (
    VerificationContext,
    VerificationDecision,
    VerificationGateRegistry,
    VerificationStatus,
)
from nailong_agent_sdk.agent.verifier_calibration import (
    CalibratedGate,
    CalibrationRegistry,
    CalibrationRequirements,
    GoldItem,
    VerifierOutcome,
    calibrate_verifier,
    calibration_problems,
    fit_panel,
)
from nailong_agent_sdk.developer_tools.decision_records import verification_records
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat
from tests.support.developer_tool_runs import cli

SUBJECT = "a" * 64
NOW = datetime(2026, 11, 1, tzinfo=UTC)
OTHER = "b" * 64
REQUIREMENTS = CalibrationRequirements(
    min_items=60,
    min_raters=2,
    min_fail_items=30,
    min_alpha_lower=0.6,
    max_false_accept_upper=0.1,
    max_false_reject_upper=0.3,
    max_unknown_rate=0.1,
)


def synthetic(
    seed=5,
    items=120,
    rater_error=0.05,
    false_accept=0.0,
    false_reject=0.05,
    unknown=0.0,
    runs=1,
    scored=False,
):
    generator = random.Random(seed)
    gold, outcomes = [], []
    for index in range(items):
        truth = "pass" if index % 2 == 0 else "fail"
        flipped = "fail" if truth == "pass" else "pass"
        labels = {
            rater: flipped if generator.random() < rater_error else truth
            for rater in ("r1", "r2", "r3")
        }
        disagreed = len(set(labels.values())) > 1
        gold.append(
            GoldItem(item_id=f"i{index}", labels=labels, adjudicated=truth if disagreed else None)
        )
        for run in range(runs):
            roll = generator.random()
            if roll < unknown:
                verdict = "unknown"
            elif truth == "fail":
                verdict = "pass" if generator.random() < false_accept else "fail"
            else:
                verdict = "fail" if generator.random() < false_reject else "pass"
            score = None
            if scored:
                score = 0.9 if verdict == "pass" else 0.1
            outcomes.append(
                VerifierOutcome(item_id=f"i{index}", verdict=verdict, run=run, score=score)
            )
    return gold, outcomes


def record(**fields):
    gold, outcomes = synthetic(**fields)
    return calibrate_verifier("judge", SUBJECT, gold, outcomes, resamples=300, now=NOW)


def problems(found, requirements=REQUIREMENTS, **fields):
    return calibration_problems(
        found, requirements, verifier_id="judge", subject_sha256=SUBJECT, **fields
    )


def test_a_sound_verifier_meets_the_standard_and_the_record_says_why():
    found = record()
    assert problems(found) == []
    assert found.items == 120 and found.raters == 3 and found.unresolved_items == 0
    assert found.agreement.alpha_low > 0.6 and found.agreement.adjudicated_fraction < 0.3
    assert found.false_accept.trials == 60 and found.false_accept.count == 0
    assert found.false_accept.high < 0.1 and found.false_reject.trials == 60
    assert found.confusion["fail"]["pass"] == 0 and found.retest_alpha is None
    assert found.digest == record().digest


def test_every_way_of_missing_the_standard_is_reported_with_its_numbers():
    assert "no calibration record exists" in problems(None)[0]
    leaky = problems(record(false_accept=0.15))
    assert any("false accepts" in item and "at most 0.1" in item for item in leaky)
    noisy = problems(record(rater_error=0.4))
    assert any("agreement (alpha)" in item for item in noisy)
    unsure = problems(record(unknown=0.3))
    assert any("declined to decide" in item for item in unsure)
    assert any("false rejects" in item for item in problems(record(false_reject=0.5)))
    small_gold, small_outcomes = synthetic(items=20)
    small = calibrate_verifier("judge", SUBJECT, small_gold, small_outcomes, resamples=100)
    assert any("20 labelled items" in item for item in problems(small))
    assert any("items judged failures" in item for item in problems(small))


def test_a_changed_verifier_or_another_one_does_not_inherit_the_record():
    found = record()
    changed = calibration_problems(found, REQUIREMENTS, verifier_id="judge", subject_sha256=OTHER)
    assert any("the verifier changed since it was calibrated" in item for item in changed)
    renamed = calibration_problems(found, REQUIREMENTS, verifier_id="other", subject_sha256=SUBJECT)
    assert any('is for verifier "judge"' in item for item in renamed)


def test_the_record_expires_and_a_future_record_is_refused():
    found = record()
    limited = REQUIREMENTS.model_copy(update={"max_age_days": 30})
    later = NOW + timedelta(days=60)
    assert any("days ago" in item for item in problems(found, limited, at=later))
    assert any(
        "dated after" in item for item in problems(found, limited, at=NOW - timedelta(days=2))
    )
    assert problems(found, limited, at=NOW + timedelta(days=10)) == []


def test_test_retest_agreement_is_measured_from_repeated_runs_and_can_be_required():
    stable = record(runs=3, false_reject=0.02)
    assert stable.retest_alpha > 0.8
    demanding = REQUIREMENTS.model_copy(update={"min_retest_alpha": 0.95})
    assert any(
        "test-retest" in item for item in problems(record(false_reject=0.2, runs=3), demanding)
    )
    assert any("not measured" in item for item in problems(record(), demanding))


def test_scores_give_calibration_and_the_lowest_safe_threshold():
    gold, outcomes = synthetic(scored=True, false_accept=0.0)
    found = calibrate_verifier(
        "judge", SUBJECT, gold, outcomes, resamples=100, max_false_accept=0.1
    )
    assert found.brier is not None and found.ece is not None
    assert found.accept_threshold == 0.9


def test_items_without_a_truth_or_an_outcome_are_counted_not_guessed():
    gold = [
        GoldItem(item_id="a", labels={"x": "pass", "y": "fail"}),
        GoldItem(item_id="b", labels={"x": "unknown", "y": "unknown"}),
        GoldItem(item_id="c", labels={"x": "fail", "y": "fail"}),
        GoldItem(item_id="d", labels={"x": "pass", "y": "pass"}),
    ]
    outcomes = [
        VerifierOutcome(item_id="b", verdict="pass"),
        VerifierOutcome(item_id="d", verdict="pass"),
    ]
    found = calibrate_verifier("judge", SUBJECT, gold, outcomes, resamples=50)
    assert found.unresolved_items == 1 and found.excluded_unknown_truth == 1
    assert found.missing_outcomes == 1 and found.resolved_items == 1


def test_duplicate_gold_items_and_outcomes_for_unknown_items_are_refused():
    item = GoldItem(item_id="a", labels={"x": "pass", "y": "pass"})
    with pytest.raises(ValueError, match='"a" appears more than once'):
        calibrate_verifier("judge", SUBJECT, [item, item], [])
    with pytest.raises(ValueError, match='"ghost", which is not a gold item'):
        calibrate_verifier(
            "judge", SUBJECT, [item], [VerifierOutcome(item_id="ghost", verdict="pass")]
        )


def test_a_panel_is_fitted_on_the_gold_and_a_correlated_pair_is_named():
    gold, base = synthetic(false_accept=0.1, false_reject=0.1)
    _gold, other = synthetic(seed=9, false_accept=0.1, false_reject=0.1)
    _gold, third = synthetic(seed=11, false_accept=0.3, false_reject=0.3)
    report = fit_panel(
        gold, {"judge-a": base, "judge-a-copy": base, "judge-b": other, "judge-c": third}
    )
    assert not report.weakly_identified and set(report.verifiers) == {
        "judge-a",
        "judge-a-copy",
        "judge-b",
        "judge-c",
    }
    assert "judge-a|judge-a-copy" in report.correlated_pairs
    assert report.verifiers["judge-c"].false_accept > report.verifiers["judge-b"].false_accept
    assert fit_panel(gold, {"x": base, "y": other}).weakly_identified
    with pytest.raises(ValueError, match="at least one verifier"):
        fit_panel(gold, {})


def test_the_registry_stores_by_digest_and_refuses_a_changed_or_missing_record(tmp_path):
    registry = CalibrationRegistry(tmp_path / "calibrations")
    found = record()
    digest = registry.put(found)
    assert registry.put(found) == digest and registry.get(digest) == found
    path = tmp_path / "calibrations" / f"{digest}.json"
    path.write_text(path.read_text().replace('"items":120', '"items":999'), encoding="utf-8")
    with pytest.raises(ValueError, match="no longer hashes to its name"):
        registry.get(digest)
    with pytest.raises(ValueError, match="No calibration record"):
        registry.get("f" * 64)
    assert registry.latest("judge", SUBJECT) is None


def test_the_latest_record_for_the_same_verifier_and_digest_is_chosen(tmp_path):
    registry = CalibrationRegistry(tmp_path)
    gold, outcomes = synthetic()
    early = calibrate_verifier(
        "judge", SUBJECT, gold, outcomes, now=datetime(2026, 1, 1, tzinfo=UTC), resamples=50
    )
    late = calibrate_verifier(
        "judge", SUBJECT, gold, outcomes, now=datetime(2026, 6, 1, tzinfo=UTC), resamples=50
    )
    elsewhere = calibrate_verifier("judge", OTHER, gold, outcomes, resamples=50)
    for item in (early, late, elsewhere):
        registry.put(item)
    assert registry.latest("judge", SUBJECT) == late
    assert registry.latest("judge", "c" * 64) is None


def test_a_signed_record_verifies_and_a_changed_one_does_not():
    signer = Ed25519Signer.generate("cal")
    signed = record().signed_by(signer)
    assert signed.signer_id == "cal" and signed.signature
    assert signer.verify(signed.signed_message(), signed.signature)
    edited = signed.model_copy(update={"items": 5})
    assert not signer.verify(edited.signed_message(), signed.signature)


def verification_context():
    return VerificationContext(output={"status": "complete"}, definition=definition(), task=task())


def decide(gate):
    return arun(gate.verify(verification_context()))


class Always:
    def __init__(self, result):
        self.result = result

    def verify(self, context):
        return self.result


def test_a_gate_without_a_qualifying_record_answers_unknown_and_never_runs_the_verifier(tmp_path):
    ran = []

    class Probe:
        def verify(self, context):
            ran.append(1)
            return True

    gate = CalibratedGate(
        Probe(),
        CalibrationRegistry(tmp_path),
        REQUIREMENTS,
        verifier_id="judge",
        subject_sha256=SUBJECT,
    )
    decision = decide(gate)
    assert decision.status is VerificationStatus.UNKNOWN and not decision.passed
    assert "not calibrated to the standard" in decision.reason and ran == []
    assert decision.evidence["calibration"]["problems"]


def test_a_calibrated_gate_decides_and_names_the_record_it_relied_on(tmp_path):
    registry = CalibrationRegistry(tmp_path)
    digest = registry.put(record())
    gate = CalibratedGate(
        Always(True), registry, REQUIREMENTS, verifier_id="judge", subject_sha256=SUBJECT
    )
    decision = decide(gate)
    assert decision.passed and decision.verifier_id == "judge"
    assert decision.evidence["calibration"]["sha256"] == digest
    failing = CalibratedGate(
        Always(VerificationDecision(False, "wrong", evidence={"k": 1})),
        registry,
        REQUIREMENTS,
        verifier_id="judge",
        subject_sha256=SUBJECT,
    )
    refused = decide(failing)
    assert refused.status is VerificationStatus.FAIL and refused.evidence["k"] == 1
    assert refused.evidence["calibration"]["sha256"] == digest


def test_a_changed_verifier_stops_being_trusted(tmp_path):
    registry = CalibrationRegistry(tmp_path)
    registry.put(record())
    gate = CalibratedGate(
        Always(True), registry, REQUIREMENTS, verifier_id="judge", subject_sha256=OTHER
    )
    assert decide(gate).status is VerificationStatus.UNKNOWN


def test_the_command_line_builds_stores_and_signs_the_record_and_exits_nonzero_when_unmet(tmp_path):
    gold, outcomes = synthetic()
    files = {
        "gold.json": [item.model_dump(mode="json") for item in gold],
        "outcomes.json": [item.model_dump(mode="json") for item in outcomes],
        "requirements.json": REQUIREMENTS.model_dump(mode="json"),
    }
    for name, body in files.items():
        (tmp_path / name).write_text(json.dumps(body), encoding="utf-8")
    key = tmp_path / "cal.key"
    key.write_text(Ed25519Signer.generate("cal").private_key_hex(), encoding="utf-8")
    arguments = [
        "calibrate-verifier",
        tmp_path / "gold.json",
        tmp_path / "outcomes.json",
        tmp_path / "requirements.json",
        "--verifier-id",
        "judge",
        "--subject-sha256",
        SUBJECT,
        "--resamples",
        "100",
        "--out",
        tmp_path / "store",
        "--signing-key-file",
        key,
        "--signer-id",
        "cal",
    ]
    done = cli(*arguments)
    assert done.returncode == 0, done.stderr
    body = json.loads(done.stdout)
    assert body["ok"] is True and body["record"]["signer_id"] == "cal"
    assert (tmp_path / "store" / f"{body['digest']}.json").is_file()
    strict = REQUIREMENTS.model_copy(update={"max_false_accept_upper": 0.001})
    (tmp_path / "requirements.json").write_text(strict.model_dump_json(), encoding="utf-8")
    unmet = cli(*arguments)
    assert unmet.returncode == 1 and json.loads(unmet.stdout)["problems"]


ENDPOINT = {
    "base_url": "http://127.0.0.1:9/v1",
    "api_key": "sk-live-0123456789abcdef",
    "allow_insecure_http": True,
}


def governed_run(tmp_path, *, calibrated, settings=None, sign=True):
    tmp_path.mkdir(parents=True, exist_ok=True)
    key = tmp_path / "writer.key"
    key.write_text(Ed25519Signer.generate("ops").private_key_hex(), encoding="utf-8")
    store = tmp_path / "calibrations"
    registry = CalibrationRegistry(store)
    if calibrated:
        found = record()
        if sign:
            found = found.signed_by(Ed25519Signer(key.read_text().strip(), signer_id="ops"))
        registry.put(found)
    evidence = EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="ops",
            checkpoint_directory=tmp_path / "anchors",
            require_recorder=False,
            calibration_directory=store,
            calibration_requirements=REQUIREMENTS,
            **(settings or {}),
        )
    )
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=evidence)
    gates = VerificationGateRegistry()
    gates.register(
        "judge",
        CalibratedGate(
            Always(True), registry, REQUIREMENTS, verifier_id="judge", subject_sha256=SUBJECT
        ),
    )
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport([final_chat()]))
    options = TaskRunOptions.model_validate({"model_endpoint": ENDPOINT})
    arun(runner.run(definition(gate="judge"), task(), options, verification_gates=gates))
    services.audit_logs.close()
    return evidence, services


def verify(evidence, services):
    reopened = AgentRuntimeServices.open(services.run_root, evidence=evidence)
    try:
        report = evidence.verify(reopened, "t1")
    finally:
        reopened.telemetry.close()
        reopened.audit_logs.close()
    return {item.check: item for item in report.findings}


def test_the_evidence_profile_accepts_a_verdict_that_cites_a_qualifying_signed_record(tmp_path):
    evidence, services = governed_run(
        tmp_path,
        calibrated=True,
        settings={"require_calibrated_verifiers": True, "require_signed_calibrations": True},
    )
    (item,) = verification_records(services.run_root, "t1")
    assert item.calibration_sha256 is not None and item.verdict == "pass"
    finding = verify(evidence, services)["verifier-calibration"]
    assert finding.ok, finding.detail


def test_a_verdict_with_no_calibration_fails_when_calibration_is_required(tmp_path):
    evidence, services = governed_run(
        tmp_path, calibrated=False, settings={"require_calibrated_verifiers": True}
    )
    (item,) = verification_records(services.run_root, "t1")
    assert item.calibration_sha256 is None and item.verdict == "unknown"
    finding = verify(evidence, services)["verifier-calibration"]
    assert not finding.ok and "cites no calibration record" in finding.detail


def test_the_profile_finds_a_record_changed_after_the_verdict(tmp_path):
    evidence, services = governed_run(
        tmp_path, calibrated=True, settings={"require_calibrated_verifiers": True}
    )
    (path,) = (tmp_path / "calibrations").glob("*.json")
    path.write_text(path.read_text().replace('"items":120', '"items":121'), encoding="utf-8")
    finding = verify(evidence, services)["verifier-calibration"]
    assert not finding.ok and "no longer hashes to its name" in finding.detail


def test_an_unsigned_record_fails_only_when_signatures_are_required(tmp_path):
    evidence, services = governed_run(tmp_path, calibrated=True, sign=False)
    assert verify(evidence, services)["verifier-calibration"].ok
    strict_evidence, strict_services = governed_run(
        tmp_path / "again",
        calibrated=True,
        sign=False,
        settings={"require_signed_calibrations": True},
    )
    finding = verify(strict_evidence, strict_services)["verifier-calibration"]
    assert not finding.ok and "is not signed" in finding.detail


def test_a_run_with_no_verdicts_has_no_calibration_finding(tmp_path):
    key = tmp_path / "writer.key"
    key.write_text(Ed25519Signer.generate("ops").private_key_hex(), encoding="utf-8")
    evidence = EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="ops",
            checkpoint_directory=tmp_path / "anchors",
            require_recorder=False,
            require_calibrated_verifiers=True,
        )
    )
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=evidence)
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport([final_chat()]))
    options = TaskRunOptions.model_validate({"model_endpoint": ENDPOINT})
    arun(runner.run(definition(), task(), options))
    services.audit_logs.close()
    assert "verifier-calibration" not in verify(evidence, services)
