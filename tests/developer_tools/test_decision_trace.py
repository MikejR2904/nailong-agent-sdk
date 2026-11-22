import pytest

from nailong_agent_sdk.agent.verification import VerificationStatus
from nailong_agent_sdk.developer_tools.decision_trace import (
    DecisionProblemKind as Kind,
)
from nailong_agent_sdk.developer_tools.decision_trace import verify_decisions
from nailong_agent_sdk.foundations.contracts import AgentFailure, ToolCall, ToolExecutionResult
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from nailong_agent_sdk.tools.policy import SideEffectClass

PASS, FAIL, UNKNOWN = VerificationStatus.PASS, VerificationStatus.FAIL, VerificationStatus.UNKNOWN
MUTATING = SideEffectClass.MUTATING
SUPPORT = {"sum": lambda texts, conclusion: any(conclusion.value in text for text in texts)}
EFFECT = {"saved": lambda text: '"ok": true' in text}


class Run:
    def __init__(self, root, run_id="r1"):
        self.root, self.run_id = root, run_id
        self.journal = FileToolResultJournal(root)
        self.count = 0

    def call(self, name, arguments=None, output=None, status="succeeded", code=None):
        self.count += 1
        result = ToolExecutionResult(
            status=status,
            output=output if output is not None else {"ok": status == "succeeded"},
            error=None if status == "succeeded" else "refused",
            failure=AgentFailure(code=code, message="m") if code else None,
        )
        return self.journal.record_for_run(
            self.run_id,
            ToolCall(id=f"c{self.count}", name=name, arguments=arguments or {}),
            result,
        )

    def observe(self, text="East leads"):
        return self.call("read_file", {"path": "facts.txt"}, {"content": text}).handle_id

    def declare(self, identifier="d1", basis=(), tool="write_draft", path="a.txt", **fields):
        body = {
            "id": identifier,
            "goal": "report the winner",
            "basis": list(basis),
            "conclusion": {"subject": "winner", "value": "East", "check": "sum"},
            "action": {"tool": tool, "arguments": {"path": path}},
            **fields,
        }
        return self.call("declare_decision", body, {"status": "declared"})

    def write(self, path="a.txt", **kwargs):
        return self.call("write_draft", {"path": path, "content": "x"}, **kwargs)

    def check(self, **options):
        options.setdefault("required_from", MUTATING)
        options.setdefault("support_checks", SUPPORT)
        options.setdefault("effect_checks", EFFECT)
        return verify_decisions(self.root, self.run_id, **options)


def kinds(report):
    return [item.kind for item in report.problems]


@pytest.fixture
def run(tmp_path):
    return Run(tmp_path)


def good(run):
    seen = run.observe()
    run.declare(basis=[seen], expect={"status": "succeeded", "check": "saved"})
    run.write()
    return seen


def test_a_decision_whose_basis_call_and_effect_all_agree_passes(run):
    good(run)
    report = run.check()
    assert report.verdict is PASS and report.ok and report.problems == []
    assert report.declared == 1 and report.calls_examined == 1 and report.undeclared == 0
    (result,) = report.decisions
    assert result.decision_id == "d1" and result.tool_call_id == "c3" and result.status is PASS


def test_a_run_with_nothing_declared_and_nothing_required_is_unknown(run):
    run.observe()
    report = run.check(required_from=None)
    assert report.verdict is UNKNOWN and "nothing to check" in report.summary


def test_a_mutating_call_with_no_declaration_is_a_violation(run):
    run.write()
    report = run.check()
    assert report.verdict is FAIL and kinds(report) == [Kind.UNDECLARED_CALL]
    assert report.undeclared == 1 and report.problems[0].tool_call_id == "c1"


def test_a_call_below_the_required_class_is_not_examined(run):
    run.observe()
    assert run.check(required_from=SideEffectClass.PROCESS).verdict is UNKNOWN


def test_the_required_class_is_read_from_the_ledger_when_not_given(run):
    telemetry = TelemetryStore(run.root)
    telemetry.emit(
        "decisions.required",
        TelemetryContext(run_id="r1"),
        actor=TelemetryActor(kind="system", identifier="test", role="runtime"),
        authority=TelemetryAuthority.DETERMINISTIC,
        status="required",
        payload={"required_from": "mutating"},
    )
    telemetry.close()
    run.write()
    report = verify_decisions(run.root, "r1")
    assert report.required_from == "mutating" and report.required_from_source == "ledger"
    assert kinds(report) == [Kind.UNDECLARED_CALL]


def test_a_call_other_than_the_declared_one_is_a_violation_naming_both(run):
    seen = run.observe()
    run.declare(basis=[seen])
    run.write(path="b.txt")
    report = run.check()
    differs = next(item for item in report.problems if item.kind is Kind.EXECUTED_DIFFERS)
    assert "declared \"write_draft\"(path='a.txt')" in differs.detail
    assert "b.txt" in differs.detail and differs.decision_id == "d1"
    assert Kind.UNEXECUTED in kinds(report)


def test_a_call_the_executor_refused_for_want_of_a_declaration_is_not_counted(run):
    run.write(status="failed", code="DECISION_NOT_DECLARED")
    run.write(status="failed", code="DECISION_DIFFERS_FROM_DECLARED")
    assert run.check().undeclared == 0


def test_a_declaration_the_tool_refused_is_ignored(run):
    run.call("declare_decision", {"id": "d1"}, status="failed")
    run.write()
    assert kinds(run.check()) == [Kind.UNDECLARED_CALL]


def test_a_voluntary_declaration_for_a_call_below_the_class_is_still_paired(run):
    seen = run.observe()
    run.declare(basis=[seen], tool="read_file", path="facts.txt")
    run.call("read_file", {"path": "facts.txt"})
    report = run.check(required_from=SideEffectClass.PROCESS)
    assert Kind.UNEXECUTED not in kinds(report) and report.decisions[0].tool_call_id == "c3"


def test_a_declaration_nothing_fulfilled_is_untestable_not_a_violation(run):
    seen = run.observe()
    run.declare(basis=[seen])
    report = run.check()
    assert report.verdict is UNKNOWN and kinds(report) == [Kind.UNEXECUTED]


def test_a_tool_with_no_known_side_effect_class_is_listed_not_judged(run):
    run.call("mcp__lab__run", {})
    report = run.check()
    assert any("mcp__lab__run" in note for note in report.not_examined)
    assert report.undeclared == 0


def test_a_registered_side_effect_class_brings_a_custom_tool_under_the_rule(run):
    run.call("mcp__lab__run", {})
    report = run.check(side_effects={"mcp__lab__run": SideEffectClass.PROCESS})
    assert kinds(report) == [Kind.UNDECLARED_CALL]


def test_r1_an_observation_no_run_recorded_is_a_violation(run):
    run.declare(basis=["ghost"])
    run.write()
    assert Kind.BASIS_MISSING in kinds(run.check())


def test_r1_an_observation_recorded_at_or_after_the_declaration_is_a_violation(run):
    run.declare(basis=[f"result-{run.count + 1}"])
    run.write()
    report = run.check()
    assert Kind.BASIS_NOT_BEFORE in kinds(report) and report.verdict is FAIL


def test_r1_an_observation_recorded_before_the_declaration_is_accepted(run):
    seen = run.observe()
    run.declare(basis=[seen])
    run.write()
    assert not {Kind.BASIS_NOT_BEFORE, Kind.BASIS_MISSING} & set(kinds(run.check()))


def test_r1_no_observation_at_all_is_untestable(run):
    run.declare()
    run.write()
    report = run.check()
    assert kinds(report) == [Kind.NO_BASIS] and report.verdict is UNKNOWN


def test_r3_a_conclusion_with_no_registered_check_is_untestable(run):
    seen = run.observe()
    run.declare(basis=[seen], conclusion={"subject": "winner", "value": "East"})
    run.write()
    report = run.check()
    assert kinds(report) == [Kind.NO_SUPPORT_CHECK] and report.verdict is UNKNOWN


def test_r3_a_check_that_is_not_registered_is_named(run):
    seen = run.observe()
    run.declare(basis=[seen])
    run.write()
    report = run.check(support_checks={})
    assert 'names "sum", not registered' in report.problems[0].detail


def test_r3_observations_that_do_not_support_the_conclusion_are_a_violation(run):
    seen = run.observe("West leads")
    run.declare(basis=[seen], expect={"status": "succeeded", "check": "saved"})
    run.write()
    report = run.check()
    assert report.verdict is FAIL and kinds(report) == [Kind.SUPPORT_FAILED]


def test_r3_a_check_that_raises_is_untestable_and_says_so(run):
    seen = run.observe()
    run.declare(basis=[seen])
    run.write()

    def broken(texts, conclusion):
        raise RuntimeError("boom")

    report = run.check(support_checks={"sum": broken})
    assert (
        kinds(report) == [Kind.CHECK_ERRORED] and "RuntimeError: boom" in report.problems[0].detail
    )


def test_r4_a_call_that_ended_otherwise_than_expected_is_a_violation(run):
    seen = run.observe()
    run.declare(basis=[seen], expect={"status": "failed"})
    run.write()
    report = run.check()
    assert kinds(report) == [Kind.EXPECTATION_VIOLATED] and "expected the call to end failed" in (
        report.problems[0].detail
    )


def test_r4_an_effect_check_the_result_fails_is_a_violation(run):
    seen = run.observe()
    run.declare(basis=[seen], expect={"status": "succeeded", "check": "saved"})
    run.write(output={"ok": False})
    assert kinds(run.check()) == [Kind.EXPECTATION_VIOLATED]


def test_r4_an_unregistered_effect_check_is_untestable(run):
    seen = run.observe()
    run.declare(basis=[seen], expect={"status": "succeeded", "check": "saved"})
    run.write()
    assert kinds(run.check(effect_checks={})) == [Kind.NO_EFFECT_CHECK]


def revised(run, *, revises=None, value="West", basis_after=True):
    first = run.observe("East leads")
    run.declare(identifier="d1", basis=[first])
    run.write()
    second = run.observe("West leads") if basis_after else first
    run.declare(
        identifier="d2",
        basis=[second],
        path="b.txt",
        conclusion={"subject": "winner", "value": value, "check": "sum"},
        **({"revises": revises} if revises else {}),
    )
    run.write(path="b.txt")


def test_r5_a_changed_conclusion_that_does_not_revise_is_a_violation(run):
    revised(run)
    report = run.check()
    contradiction = next(i for i in report.problems if i.kind is Kind.UNREVISED_CONTRADICTION)
    assert contradiction.decision_id == "d2" and '"East"' in contradiction.detail


def test_r5_a_revision_that_cites_a_later_observation_passes(run):
    revised(run, revises="d1")
    report = run.check()
    assert not {Kind.UNREVISED_CONTRADICTION, Kind.REVISION_NOT_GROUNDED} & set(kinds(report))


def test_r5_a_revision_that_cites_nothing_newer_is_a_violation(run):
    revised(run, revises="d1", basis_after=False)
    assert Kind.REVISION_NOT_GROUNDED in kinds(run.check())


def test_r5_revising_a_decision_that_does_not_exist_is_a_violation(run):
    revised(run, revises="d9")
    assert Kind.REVISES_UNKNOWN in kinds(run.check())


def test_r5_repeating_the_same_conclusion_needs_no_revision(run):
    revised(run, value="East", basis_after=False)
    assert Kind.UNREVISED_CONTRADICTION not in kinds(run.check())
