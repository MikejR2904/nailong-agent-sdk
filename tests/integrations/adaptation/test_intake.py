import pytest

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.verification import VerificationStatus
from nailong_agent_sdk.developer_tools import attribute_failure, attribute_root_cause
from nailong_agent_sdk.developer_tools.agent_handoffs import agent_handoffs
from nailong_agent_sdk.integrations.adaptation import (
    Basis,
    Coverage,
    Given,
    RunIntake,
    SentBy,
    Sight,
    SupportLevel,
    declared_coverage,
    file_rule,
)
from nailong_agent_sdk.integrations.adaptation.kit import (
    CALL_ID,
    FINDER,
    ITEM,
    TOOL,
    WRITER,
    run_kit,
)
from nailong_agent_sdk.tools.artifacts import ArtifactStore

FULL = Coverage(
    framework="by-hand",
    level=SupportLevel.TRACEABLE,
    sees=[Sight.AGENTS, Sight.MODEL_CALLS, Sight.TOOL_RESULTS, Sight.HANDOFFS],
)


def opened(tmp_path, **options):
    services = AgentRuntimeServices.open(tmp_path / "runs")
    return services, RunIntake(services, options.pop("coverage", FULL), **options)


def by_hand(task, *, ends=True, names_source=True, altered=False):
    intake = task.intake
    finder = intake.started(FINDER, task="find it")
    intake.turn(finder, calls=[(CALL_ID, TOOL, {"item": ITEM})])
    reason = intake.ask(finder, CALL_ID, TOOL, {"item": ITEM})
    value = reason or task.look_up(ITEM)
    intake.result(finder, CALL_ID, TOOL, {"item": ITEM}, output="other" if altered else value)
    intake.turn(finder, text=value)
    intake.finished(finder, value)
    given = [Given(finder)] if names_source else []
    writer = intake.started(WRITER, task=f"write: {value}", given=given)
    intake.turn(writer, text=value)
    if ends:
        intake.finished(writer, value)


def test_records_written_by_hand_pass_the_kit(tmp_path):
    report = run_kit(FULL, by_hand, tmp_path, gated=True)
    assert report.problems == [] and report.coverage.level is SupportLevel.CONTROLLED


@pytest.mark.parametrize(
    "fault, problem",
    [
        ({"ends": False}, "never ended"),
        ({"names_source": False}, "0 recorded handoff"),
        ({"altered": True}, "not what came back"),
    ],
)
def test_the_kit_names_what_an_adapter_got_wrong(tmp_path, fault, problem):
    report = run_kit(FULL, lambda task: by_hand(task, **fault), tmp_path)
    assert any(problem in item for item in report.problems)


def test_the_kit_catches_an_adapter_that_does_not_ask_the_gate(tmp_path):
    def deaf(task):
        task.intake.ask = lambda *call: None
        by_hand(task)

    report = run_kit(FULL, deaf, tmp_path, gated=True)
    assert "The refused tool ran all the same." in report.problems


def test_a_level_needs_the_sights_it_promises():
    with pytest.raises(ValueError, match="full tool results, handoffs between agents"):
        Coverage(framework="x", level=SupportLevel.TRACEABLE, sees=[Sight.AGENTS])


def test_every_run_says_which_adapter_wrote_it_and_what_that_cannot_see(tmp_path):
    gaps = ["shell commands are not seen"]
    services, intake = opened(tmp_path, coverage=FULL.model_copy(update={"gaps": gaps}))
    run = intake.started("solo")
    assert declared_coverage(services.run_root, run).gaps == gaps
    assert declared_coverage(services.run_root, "someone") is None


def test_a_failed_call_and_a_failed_run_are_found_by_the_diagnosis(tmp_path):
    services, intake = opened(tmp_path)
    run = intake.started("solo")
    intake.turn(run, calls=[("c1", "fetch", '{"url": "x"}')])
    intake.result(run, "c1", "fetch", {"url": "x"}, error="ConnectionError: no route")
    intake.finished(run, status="failed", error="the program stopped")
    found = attribute_failure(services.run_root, run)
    assert (found.verdict, found.terminal.message) == ("failed", "the program stopped")
    assert "no route" in found.first_error.message
    assert found.first_error_decision.tool_call_id == "c1"


def test_both_sides_of_a_call_that_starts_an_agent_are_compared(tmp_path):
    services, intake = opened(tmp_path)
    lead = intake.started("lead")
    intake.turn(lead, calls=[("s1", "Agent", {"prompt": "find it"})])
    helper = intake.started("helper", task="find it", sent_by=SentBy(lead, "s1", "Agent", "prompt"))
    intake.finished(helper, "found it")
    intake.result(lead, "s1", "Agent", {"prompt": "find it"}, output="found it")
    intake.finished(lead, "done")
    (handoff,) = agent_handoffs(services.run_root)
    assert handoff.message_check is handoff.answer_check is VerificationStatus.PASS


def test_a_source_is_marked_inferred_unless_the_other_sdk_said_so(tmp_path):
    services, intake = opened(tmp_path)
    first, second = intake.started("a"), intake.started("b")
    intake.finished(first, "one answer")
    intake.finished(second, "two answers")
    given = [Given(first), Given(second, basis=Basis.REPORTED)]
    intake.finished(intake.started("c", given=given), "end")
    (handoff,) = agent_handoffs(services.run_root)
    assert [item.inferred for item in handoff.sources] == [True, False]
    assert all(item.answer_check is VerificationStatus.PASS for item in handoff.sources)


def test_answers_are_recognised_in_a_text_only_when_long_enough_to_mean_something(tmp_path):
    _, intake = opened(tmp_path)
    short, long = intake.started("a"), intake.started("b")
    intake.finished(short, "42")
    intake.finished(long, "the pump\nruns at 42 rpm")
    assert [g.run_id for g in intake.answers_in("note: the pump runs at 42 rpm, 42")] == [long]


def test_files_are_followed_by_the_callers_rule_and_only_inside_the_workspace(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (tmp_path / "outside.txt").write_text("x", encoding="utf-8")
    rule = file_rule(reads={"open": "name"}, writes={"save": "name"})
    services, intake = opened(tmp_path, workspace=project, file_rule=rule)
    assert Sight.FILES in intake.coverage.sees
    run = intake.started("solo")
    (project / "a.txt").write_text("one\ntwo\n", encoding="utf-8")
    intake.result(run, "w", "save", {"name": "a.txt"}, output="ok")
    intake.result(run, "r", "open", {"name": str(project / "a.txt")}, output="one\ntwo\n")
    intake.result(run, "o", "save", {"name": "../outside.txt"}, output="ok")
    store = ArtifactStore(services.run_root, read_only=True)
    assert [item.manifest["tool_call_id"] for item in store.history("a.txt")] == ["w"]
    journal = services.result_journal
    records = [journal.read(handle) for handle in journal.handles_of(run)]
    assert [item["call"]["name"] for item in records] == ["write_file", "read_file", "save"]
    assert records[1]["call"]["arguments"]["called_as"] == "open"
    assert [line["text"] for line in records[1]["result"]["output"]["lines"]] == ["one", "two"]
    assert not (project / ".agent-artifacts").exists()


def test_a_rule_that_fails_or_answers_nonsense_refuses(tmp_path):
    answers = iter([RuntimeError("no database"), True, ""])

    def gate(call):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    _, intake = opened(tmp_path, gate=gate)
    run = intake.started("solo")
    assert "RuntimeError: no database" in intake.ask(run, "1", "t", {})
    assert "returned bool" in intake.ask(run, "2", "t", {})
    assert intake.ask(run, "3", "t", {}) == "The rule gave no reason."


def test_a_call_is_judged_once_unless_its_arguments_change(tmp_path):
    asked = []
    _, intake = opened(tmp_path, gate=lambda call: asked.append(call.arguments))
    run = intake.started("solo")
    for value in (1, 1, 2):
        assert intake.ask(run, "c", "t", {"v": value}) is None
    assert asked == [{"v": 1}, {"v": 2}]


@pytest.mark.parametrize("wrong_source", [False, True])
def test_a_run_that_was_given_nothing_wrong_is_itself_the_origin(tmp_path, wrong_source):
    services, intake = opened(tmp_path)
    first = intake.started("a")
    intake.finished(first, "the price is 999" if wrong_source else "the price is 5")
    last = intake.started("b", given=[Given(first)])
    intake.finished(last, "the price is 999")
    found = attribute_root_cause(
        services.run_root,
        last,
        workspace=services.run_root,
        assume_fault=True,
        content_check=lambda path, content: False,
        result_check=lambda tool, arguments, result: "999" in str(result.get("output")),
    )
    assert found.primary.run_id == (first if wrong_source else last)
    assert any('by-hand are at support level "traceable"' in item for item in found.not_examined)


def test_a_program_that_stopped_leaves_no_run_open(tmp_path):
    services, intake = opened(tmp_path)
    run = intake.started("solo")
    assert intake.abandon("the process was closed") == [run] and intake.open_runs == []
    assert attribute_failure(services.run_root, run).verdict == "cancelled"
    with pytest.raises(ValueError, match="has already ended"):
        intake.result(run, "c", "t", {}, output=1)
