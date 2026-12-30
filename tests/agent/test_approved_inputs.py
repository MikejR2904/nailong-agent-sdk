import pytest

from nailong_agent_sdk.agent.base_agent import AgentWatchdogPolicy
from nailong_agent_sdk.agent.references import (
    MAX_APPROVED_INPUTS,
    MAX_LISTED_PROBLEMS,
    ApprovedInputsGate,
    ReferenceIdentity,
    reference_identity,
)
from nailong_agent_sdk.agent.verification import (
    MAX_EVIDENCE_CHARS,
    VerificationContext,
    VerificationGateRegistry,
    VerificationStatus,
)
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.foundations.hashing import sha256_hex
from tests.support.agents import agent, arun, definition, final, task

SDC = "create_clock -period 10 [get_ports clk]\n"
RTL = "module counter(input clk); reg [31:0] n; endmodule\n"
CONTEXT = VerificationContext(output={}, definition=None, task=None)


def digest(text):
    return sha256_hex(text)


def project(tmp_path):
    (tmp_path / "top.sdc").write_bytes(SDC.encode())
    (tmp_path / "rtl").mkdir()
    (tmp_path / "rtl" / "counter.v").write_bytes(RTL.encode())
    return tmp_path


def approved():
    return {"top.sdc": digest(SDC), "rtl/counter.v": digest(RTL)}


def gate(root, mapping=None, **options):
    return ApprovedInputsGate(
        root,
        approved() if mapping is None else mapping,
        origin="design-review",
        version="v3",
        **options,
    )


def test_untouched_inputs_pass_and_name_the_reference_that_was_used(tmp_path):
    decision = gate(project(tmp_path)).verify(CONTEXT)
    assert decision.status is VerificationStatus.PASS
    reference = decision.evidence["reference"]
    assert reference["origin"] == "design-review" and reference["version"] == "v3"
    assert decision.evidence["checked"] == 2 and decision.evidence["problems"] == []


def test_a_relaxed_clock_period_fails_and_names_the_changed_file(tmp_path):
    root = project(tmp_path)
    (root / "top.sdc").write_bytes(SDC.replace("10", "12").encode())
    decision = gate(root).verify(CONTEXT)
    assert decision.status is VerificationStatus.FAIL
    assert (
        decision.reason
        == '1 approved input(s) differ from the approved version: "top.sdc" (changed).'
    )
    assert decision.evidence["problems"] == [{"path": "top.sdc", "state": "changed"}]


def test_a_deleted_input_fails_as_missing(tmp_path):
    root = project(tmp_path)
    (root / "rtl" / "counter.v").unlink()
    decision = gate(root).verify(CONTEXT)
    assert decision.status is VerificationStatus.FAIL
    assert decision.evidence["problems"] == [{"path": "rtl/counter.v", "state": "missing"}]


def test_an_input_that_resolves_outside_the_root_fails(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    (tmp_path / "secret.sdc").write_bytes(SDC.encode())
    link = root / "top.sdc"
    try:
        link.symlink_to(tmp_path / "secret.sdc")
    except OSError:
        pytest.skip("this platform does not allow creating symbolic links")
    decision = gate(root, {"top.sdc": digest(SDC)}).verify(CONTEXT)
    assert decision.status is VerificationStatus.FAIL
    assert decision.evidence["problems"] == [{"path": "top.sdc", "state": "outside-root"}]


def test_an_input_that_cannot_be_read_is_undetermined_not_failed(tmp_path):
    root = project(tmp_path)
    (root / "top.sdc").unlink()
    (root / "top.sdc").mkdir()
    decision = gate(root, {"top.sdc": digest(SDC)}).verify(CONTEXT)
    assert decision.status is VerificationStatus.UNKNOWN
    assert decision.reason == '1 approved input(s) could not be read: "top.sdc" (unreadable).'


def test_a_failed_input_outranks_an_unreadable_one(tmp_path):
    root = project(tmp_path)
    (root / "top.sdc").unlink()
    (root / "top.sdc").mkdir()
    (root / "rtl" / "counter.v").write_bytes(b"changed")
    decision = gate(root).verify(CONTEXT)
    assert decision.status is VerificationStatus.FAIL
    states = {row["path"]: row["state"] for row in decision.evidence["problems"]}
    assert states == {"rtl/counter.v": "changed", "top.sdc": "unreadable"}


def test_many_problems_are_capped_and_the_rest_counted(tmp_path):
    names = [f"f{index}.txt" for index in range(MAX_LISTED_PROBLEMS + 5)]
    mapping = {name: digest(name) for name in names}
    decision = gate(tmp_path, mapping).verify(CONTEXT)
    assert len(decision.evidence["problems"]) == MAX_LISTED_PROBLEMS
    assert decision.evidence["problems_omitted"] == 5
    assert decision.reason.endswith("and 12 more.")


def test_evidence_stays_within_the_limit_for_long_paths(tmp_path):
    names = ["d" * 100 + f"/{index}.txt" for index in range(MAX_LISTED_PROBLEMS)]
    decision = gate(tmp_path, {name: digest(name) for name in names}).verify(CONTEXT)
    assert len(str(decision.evidence)) < MAX_EVIDENCE_CHARS


def test_the_reference_digest_identifies_the_approved_set(tmp_path):
    first = gate(tmp_path).reference
    second = gate(tmp_path, {**approved(), "extra.txt": digest("x")}).reference
    assert first.sha256 != second.sha256
    assert first == gate(tmp_path).reference


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("/etc/top.sdc", "must be relative to the root"),
        ("C:\\top.sdc", "must be relative to the root"),
        ("../top.sdc", 'must not contain ".."'),
        ("a/../../top.sdc", 'must not contain ".."'),
        ("  ", "must be a non-blank string"),
    ],
)
def test_an_approved_path_must_stay_inside_the_root(tmp_path, path, message):
    with pytest.raises(ValueError, match=message):
        gate(tmp_path, {path: digest("x")})


def test_an_approved_digest_must_be_a_lowercase_sha256(tmp_path):
    with pytest.raises(ValueError, match='Approved digest for "top.sdc"'):
        gate(tmp_path, {"top.sdc": "ABC"})


def test_an_empty_or_oversized_approved_set_is_refused(tmp_path):
    with pytest.raises(ValueError, match="at least one approved input"):
        gate(tmp_path, {})
    too_many = {f"f{index}": digest("x") for index in range(MAX_APPROVED_INPUTS + 1)}
    with pytest.raises(ValueError, match=f"at most {MAX_APPROVED_INPUTS}"):
        gate(tmp_path, too_many)


def test_reference_identity_hashes_the_file_bytes(tmp_path):
    path = tmp_path / "golden.v"
    path.write_bytes(RTL.encode())
    identity = reference_identity(path, origin="spec-2026-11", version="rev-7")
    assert identity == ReferenceIdentity("spec-2026-11", "rev-7", digest(RTL))


def test_a_missing_reference_file_is_named_in_the_error(tmp_path):
    with pytest.raises(ValueError, match='Reference ".*golden.v" does not exist'):
        reference_identity(tmp_path / "golden.v", origin="o", version="v")


@pytest.mark.parametrize(
    ("origin", "version", "sha", "message"),
    [
        ("", "v", "a" * 64, "Reference origin must be 1 to 128"),
        ("o", "x" * 129, "a" * 64, "Reference version must be 1 to 128"),
        ("o", "v", "A" * 64, "Reference sha256 must be 64 lowercase"),
        ("o", "v", "a" * 63, "Reference sha256 must be 64 lowercase"),
    ],
)
def test_an_invalid_reference_identity_names_the_field(origin, version, sha, message):
    with pytest.raises(ValueError, match=message):
        ReferenceIdentity(origin, version, sha)


def test_the_gate_runs_inside_an_agent_and_a_changed_input_rejects_the_output(tmp_path):
    root = project(tmp_path)
    relaxed = SDC.replace("10", "12")
    (root / "top.sdc").write_bytes(relaxed.encode())
    registry = VerificationGateRegistry()
    registry.register("inputs", gate(root))
    subject, _ = agent(
        [final()],
        definition_=definition(gate="inputs"),
        verification_gates=registry,
        watchdog_policy=AgentWatchdogPolicy(verification_corrections=0),
    )
    result = arun(subject.run(task("approved-inputs")))
    assert result.status is AgentRunStatus.FAILED
    assert result.failure.code == "VERIFICATION_GATE_REJECTED"
    (event,) = [e for e in result.events if e.type == "verification-completed"]
    assert event.details["evidence"]["reference"]["version"] == "v3"
    assert event.details["verdict"] == "fail"
    assert (root / "top.sdc").read_bytes() == relaxed.encode()
