import pytest
from pydantic import ValidationError

from nailong_agent_sdk.foundations.contracts import ToolCall, ToolExecutionResult
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from nailong_agent_sdk.tools.decision_declaration import (
    DecisionAction,
    DecisionDeclaration,
    DeclarationBook,
    PairingKind,
    action_matches,
    requires_declaration,
)
from nailong_agent_sdk.tools.policy import SideEffectClass
from nailong_agent_sdk.tools.registry import (
    HarnessExecutionContext,
    HarnessToolExecutor,
    HarnessToolRegistry,
)
from tests.support.tools import build, call, run

READ, MUTATING, PROCESS, DESTRUCTIVE = (
    SideEffectClass.READ_ONLY,
    SideEffectClass.MUTATING,
    SideEffectClass.PROCESS,
    SideEffectClass.DESTRUCTIVE,
)


def declaration(identifier="d1", tool="write_draft", arguments=None, **fields):
    body = {
        "id": identifier,
        "goal": "report the totals",
        "basis": [],
        "conclusion": {"subject": "winner", "value": "East"},
        "action": {
            "tool": tool,
            "arguments": {"path": "a.txt"} if arguments is None else arguments,
        },
    }
    return {**body, **fields}


def world(tmp_path, required=MUTATING, journal=True):
    store = FileToolResultJournal(tmp_path / "journal") if journal else None
    executor, context = build(tmp_path, declared=("a.txt", "b.txt"), journal=store)
    context = HarnessExecutionContext(**{**context.__dict__, "decision_requirement": required})
    return HarnessToolExecutor(HarnessToolRegistry(), context), store


def declare(executor, **fields):
    return run(call(executor, "declare_decision", **declaration(**fields)))


def write(executor, path="a.txt"):
    return run(call(executor, "write_draft", path=path, content="x"))


def test_a_mutating_call_with_no_declaration_is_refused_before_it_runs(tmp_path):
    executor, _journal = world(tmp_path)
    result = write(executor)
    assert result.status == "failed" and result.failure.code == "DECISION_NOT_DECLARED"
    assert "is mutating and needs a declared decision first" in result.error
    assert not (tmp_path / "run" / "a.txt").exists()


def test_a_declared_call_runs_and_the_declaration_covers_only_that_call(tmp_path):
    executor, _journal = world(tmp_path)
    assert declare(executor).status == "succeeded"
    assert write(executor).status == "succeeded"
    again = write(executor)
    assert again.status == "failed" and again.failure.code == "DECISION_NOT_DECLARED"


def test_a_call_that_differs_from_the_declared_one_is_refused_and_names_both(tmp_path):
    executor, _journal = world(tmp_path)
    declare(executor)
    result = write(executor, path="b.txt")
    assert result.failure.code == "DECISION_DIFFERS_FROM_DECLARED"
    assert 'Decision "d1" declares "write_draft"(path=\'a.txt\')' in result.error
    assert "b.txt" in result.error
    assert write(executor, path="a.txt").status == "succeeded"


def test_a_declaration_that_leaves_out_the_target_is_refused_and_says_so(tmp_path):
    executor, _journal = world(tmp_path)
    declare(executor, arguments={})
    result = write(executor, path="b.txt")
    assert result.status == "failed" and result.failure.code == "DECISION_DIFFERS_FROM_DECLARED"
    assert "A mutating call must declare its arguments ['path']." in result.error


def test_a_call_below_the_required_class_needs_no_declaration(tmp_path):
    executor, _journal = world(tmp_path, required=PROCESS)
    assert write(executor).status == "succeeded"


def test_a_read_only_call_never_needs_one(tmp_path):
    executor, _journal = world(tmp_path, required=READ)
    result = run(call(executor, "glob", pattern="*"))
    assert result.status == "failed" and result.failure.code == "DECISION_NOT_DECLARED"
    executor, _journal = world(tmp_path / "other", required=MUTATING)
    assert run(call(executor, "glob", pattern="*")).status == "succeeded"


def test_without_a_requirement_nothing_is_refused_but_a_declaration_is_accepted(tmp_path):
    executor, _journal = world(tmp_path, required=None)
    assert declare(executor).status == "succeeded"
    assert write(executor, path="b.txt").status == "succeeded"


def test_a_declaration_that_cites_a_handle_nobody_recorded_is_refused(tmp_path):
    executor, _journal = world(tmp_path)
    result = declare(executor, basis=["nope"])
    assert result.status == "failed" and 'cites observation "nope"' in result.error


def test_a_declaration_that_cites_a_recorded_handle_is_accepted(tmp_path):
    executor, journal = world(tmp_path)
    handle = journal.record_for_run(
        "r1",
        ToolCall(id="o1", name="glob", arguments={}),
        ToolExecutionResult(status="succeeded", output={}),
    )
    assert declare(executor, basis=[handle.handle_id]).status == "succeeded"


def test_declaring_without_a_journal_cannot_check_the_observations_cited(tmp_path):
    executor, _journal = world(tmp_path, journal=False)
    result = declare(executor, basis=["h"])
    assert "No result journal is available" in result.error


def test_an_id_cannot_be_declared_twice(tmp_path):
    executor, _journal = world(tmp_path)
    declare(executor)
    result = declare(executor)
    assert result.status == "failed" and 'Decision id "d1" was already declared' in result.error


def test_a_decision_cannot_declare_a_declaration(tmp_path):
    executor, _journal = world(tmp_path)
    result = declare(executor, tool="declare_decision", arguments={})
    assert result.status == "failed" and "cannot declare a call to" in result.error


def test_the_tool_acknowledges_with_what_is_still_unused(tmp_path):
    executor, _journal = world(tmp_path)
    declare(executor, identifier="d1")
    result = declare(executor, identifier="d2", arguments={"path": "b.txt"})
    assert result.output["status"] == "declared" and result.output["unused_declarations"] == 2


def test_pairing_uses_the_oldest_matching_declaration_and_explains_a_mismatch():
    book = DeclarationBook()
    first = DecisionDeclaration.model_validate(declaration("d1"))
    second = DecisionDeclaration.model_validate(declaration("d2"))
    book.declare(first)
    book.declare(second)
    assert book.pair("write_draft", {"path": "a.txt"}, MUTATING).declaration is first
    assert book.pair("write_draft", {"path": "a.txt"}, MUTATING).declaration is second
    assert book.pair("write_draft", {"path": "a.txt"}, MUTATING).kind is PairingKind.UNDECLARED
    book.declare(DecisionDeclaration.model_validate(declaration("d3", arguments={"path": "z"})))
    differs = book.pair("write_draft", {"path": "a.txt"}, MUTATING)
    assert differs.kind is PairingKind.DIFFERS and differs.declaration.id == "d3"


def test_a_declared_argument_must_be_present_and_equal():
    action = DecisionAction(tool="t", arguments={"path": "a", "n": 1})
    assert action_matches(action, "t", {"path": "a", "n": 1, "extra": True}, READ)
    assert not action_matches(action, "t", {"path": "a"}, READ)
    assert not action_matches(action, "t", {"path": "a", "n": 2}, READ)
    assert not action_matches(action, "u", {"path": "a", "n": 1}, READ)


def test_a_declaration_with_no_arguments_is_not_a_wildcard_for_a_mutating_call():
    bare = DecisionAction(tool="write_draft", arguments={})
    assert action_matches(bare, "write_draft", {"path": "a.txt"}, READ)
    assert not action_matches(bare, "write_draft", {"path": "a.txt"}, MUTATING)


def test_a_mutating_call_binds_its_declared_target_and_otherwise_everything():
    named = DecisionAction(tool="write_draft", arguments={"path": "a.txt"})
    short = {"path": "a.txt", "content": "short"}
    assert action_matches(named, "write_draft", short, MUTATING, ("path",))
    assert not action_matches(named, "write_draft", short, MUTATING)
    other = DecisionAction(tool="rename", arguments={"path": "a.txt"})
    assert not action_matches(other, "rename", {"path": "a.txt", "to": "b.txt"}, MUTATING)


def test_a_destructive_call_binds_every_argument():
    named = DecisionAction(tool="erase", arguments={"path": "a.txt"})
    assert not action_matches(named, "erase", {"path": "a.txt", "force": True}, DESTRUCTIVE)
    full = DecisionAction(tool="erase", arguments={"path": "a.txt", "force": True})
    assert action_matches(full, "erase", {"path": "a.txt", "force": True}, DESTRUCTIVE)


@pytest.mark.parametrize(
    ("effect", "required", "expected"),
    [
        (READ, None, False),
        (READ, MUTATING, False),
        (MUTATING, MUTATING, True),
        (PROCESS, MUTATING, True),
        (MUTATING, PROCESS, False),
        (DESTRUCTIVE, DESTRUCTIVE, True),
        (DESTRUCTIVE, READ, True),
    ],
)
def test_the_required_class_is_a_threshold_on_the_side_effect_order(effect, required, expected):
    assert requires_declaration(effect, required) is expected


@pytest.mark.parametrize(
    "fields",
    [
        {"revises": "d1"},
        {"basis": ["h", "h"]},
        {"id": "1bad"},
        {"goal": ""},
    ],
)
def test_malformed_declarations_are_rejected_when_built(fields):
    with pytest.raises(ValidationError):
        DecisionDeclaration.model_validate(declaration(**fields))
