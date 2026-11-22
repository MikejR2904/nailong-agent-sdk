from nailong_agent_sdk.developer_tools.requirement_trace import (
    RequirementProblemKind as ProblemKind,
)
from nailong_agent_sdk.developer_tools.requirement_trace import verify_requirements
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from nailong_agent_sdk.tools.requirement_support import (
    Requirement,
    RequirementCatalog,
    SourceKind,
)
from tests.developer_tools.test_requirement_trace import (
    FAIL,
    UNKNOWN,
    declare,
    freeze,
    support,
    write,
)

CATALOG = RequirementCatalog(
    catalog_id="timing",
    request_sha256="a" * 64,
    requirements=[
        Requirement(
            id="q1",
            text="the design meets 100 MHz",
            source=SourceKind.ACCEPTANCE_CRITERIA,
            gate_id="sta-signoff",
        )
    ],
)


def verdict(root, gate_id, value, reason=None):
    telemetry = TelemetryStore(root)
    try:
        telemetry.emit(
            "agent.verification-completed",
            TelemetryContext(run_id="r1"),
            actor=TelemetryActor(kind="system", identifier="test", role="runtime"),
            authority=TelemetryAuthority.DETERMINISTIC,
            status="completed",
            payload={
                "details": {
                    "gate_id": gate_id,
                    "verdict": value,
                    "reason": reason,
                    "evidence": {
                        "reference": {"origin": "sdc", "version": "v1", "sha256": "0" * 64}
                    },
                }
            },
        )
    finally:
        telemetry.close()


def run(root, *verdicts):
    freeze(root, CATALOG)
    report = write(root, "report.txt", "slack is positive", "w1")
    declare(root, report, [support("p1.1", "q1")])
    for gate_id, value, reason in verdicts:
        verdict(root, gate_id, value, reason)
    return verify_requirements(root, root, "r1")


def gate_problems(report):
    return [
        item
        for item in report.problems
        if item.kind
        in {ProblemKind.GATE_NOT_RUN, ProblemKind.GATE_FAILED, ProblemKind.GATE_UNDECIDED}
    ]


def test_a_requirement_whose_gate_passed_is_discharged(tmp_path):
    report = run(tmp_path, ("sta-signoff", "pass", None))
    assert gate_problems(report) == []


def test_a_gate_that_never_ran_fails_the_requirement(tmp_path):
    report = run(tmp_path, ("lint", "pass", None))
    [problem] = gate_problems(report)
    assert problem.kind is ProblemKind.GATE_NOT_RUN and problem.status is FAIL
    assert problem.requirement_id == "q1" and report.verdict is FAIL


def test_the_last_verdict_counts_and_its_reason_is_kept(tmp_path):
    report = run(
        tmp_path,
        ("sta-signoff", "pass", None),
        ("sta-signoff", "fail", "slack -1.2 ns under the approved 10 ns period"),
    )
    [problem] = gate_problems(report)
    assert problem.kind is ProblemKind.GATE_FAILED
    assert "slack -1.2 ns under the approved 10 ns period" in problem.detail


def test_a_gate_that_could_not_decide_leaves_the_requirement_undetermined(tmp_path):
    report = run(tmp_path, ("sta-signoff", "unknown", "no timing report"))
    [problem] = gate_problems(report)
    assert problem.kind is ProblemKind.GATE_UNDECIDED and problem.status is UNKNOWN


def test_requirements_without_a_gate_are_untouched(tmp_path):
    plain = CATALOG.model_copy(
        update={"requirements": [CATALOG.requirements[0].model_copy(update={"gate_id": None})]}
    )
    freeze(tmp_path, plain)
    report = write(tmp_path, "report.txt", "slack is positive", "w1")
    declare(tmp_path, report, [support("p1.1", "q1")])
    assert gate_problems(verify_requirements(tmp_path, tmp_path, "r1")) == []
