import json
from types import SimpleNamespace

import pytest
from pydantic import TypeAdapter

from nailong_agent_sdk.agent.model_replay import RecordedTurn
from nailong_agent_sdk.developer_tools import (
    BlameProof,
    FaultRole,
    NamedFault,
    ProofVerdict,
    corrected_turn,
    fault_set,
    name_faults,
    read_faults,
    settle_faults,
)
from nailong_agent_sdk.developer_tools.blame_proof import _SetTurns
from nailong_agent_sdk.foundations.contracts import AgentTurn
from tests.support.agents import arun

TURN = TypeAdapter(AgentTurn)


def tool(path, name="read_file"):
    call = {"id": "c", "name": name, "arguments": {"path": path}}
    return {"type": "tool-call", "call": call}


def final(answer="done"):
    return {"type": "final", "output": {"answer": answer}}


def recorded(*turns):
    return [
        RecordedTurn(
            envelope=SimpleNamespace(turn=number),
            request={"task": {"instructions": "Add them"}, "observations": [number]},
            response={"turn": turn},
        )
        for number, turn in enumerate(turns, 1)
    ]


RUN = [tool("a"), tool("b"), tool("c"), tool("d"), final()]


@pytest.fixture
def replays(monkeypatch):
    """Replays in which the run passes when no turn of ``bad`` is left as it was."""

    asked = []

    def of(bad, any_of=()):
        async def prove(root, run_id, turn, correction, *, held=(), with_it=None, **_):
            fixed = {turn, *(with_it or {})}
            asked.append((sorted(fixed), sorted(held)))
            redone = set(range(turn, 9)) - set(held)
            passed = set(bad) <= (fixed | redone) or bool(set(any_of) & fixed)
            return BlameProof(
                run_id=run_id,
                turn=turn,
                verdict=ProofVerdict.PROVEN if passed else ProofVerdict.REJECTED,
                put_right=(4 * passed, 4),
                left_alone=(0, 4),
                by_chance=0.01,
                summary="",
            )

        monkeypatch.setattr(fault_set, "load_recorded_run", lambda *_: recorded(*RUN))
        monkeypatch.setattr(fault_set, "prove_blame", prove)
        return asked

    return of


def settle(*faults, **more):
    return arun(
        settle_faults(
            None, "r", faults, runner=None, live_model=None, gate=None, fidelity=None, **more
        )
    )


def fault(turn, repeats=None):
    right = {"path": "right"} if turn < 5 else None
    return NamedFault(turn=turn, what=f"Step {turn} is off.", repeats=repeats, corrected=right)


def test_two_mistakes_that_each_spoil_the_run_are_proven_together(replays):
    asked = replays([1, 3])
    found = settle(fault(3), fault(1))
    assert found.decided_by == [1, 3] and found.proven
    assert asked == [([1], [3]), ([3], []), ([1, 3], [])]
    assert "together; putting one right was not enough" in found.summary


def test_a_third_fault_that_is_not_needed_is_left_out(replays):
    asked = replays([1, 3])
    assert settle(fault(1), fault(2), fault(3)).decided_by == [1, 3]
    assert ([1, 3], [2]) in asked


def test_the_other_faults_stand_while_one_is_put_right(replays):
    replays([1])
    found = settle(fault(1), fault(3))
    assert found.decided_by == [1] and found.also_enough == []
    assert "Putting right turn(s) 3 alone changed nothing" in found.summary


def test_a_repetition_is_tested_only_when_nothing_else_explains_the_failure(replays):
    asked = replays([1])
    found = settle(fault(1), fault(2, repeats=1))
    assert [item.role for item in found.faults] == [FaultRole.STARTED, FaultRole.REPEATED]
    assert asked == [([1], [])] and found.faults[1].proof is None
    asked.clear()
    replays([9], any_of=[2])
    found = settle(fault(1), fault(2, repeats=1))
    assert found.decided_by == [2] and "passed a mistake on" in found.summary


def test_doing_a_turn_again_corrects_the_reader_about_who_started_it(replays):
    replays([1])
    did, other = TURN.validate_python(tool("b")), TURN.validate_python(tool("x"))
    found = settle(fault(1), fault(2), redone={2: [did, did, other]})
    assert found.faults[1].role is FaultRole.REPEATED
    assert "passed a mistake on" in found.faults[1].note
    found = settle(fault(1), fault(2, repeats=1), redone={2: [other, other, did]})
    assert found.faults[1].role is FaultRole.STARTED and found.faults[1].repeats is None
    found = settle(fault(1), fault(2, repeats=1), redone={2: [did, other]})
    assert found.faults[1].role is FaultRole.REPEATED


def test_a_fault_without_a_usable_correction_is_named_and_not_tested(replays):
    asked = replays([1])
    found = settle(NamedFault(turn=2, what="It is off."))
    assert not asked and not found.proven
    assert "needs its arguments as an object" in found.faults[0].note
    assert "None of the named faults could be tested" in found.summary


def test_a_correction_changes_only_the_arguments_of_a_tool_call():
    first, last = recorded(tool("a"), final())
    assert corrected_turn(first, {"path": "z"}).call.arguments == {"path": "z"}
    with pytest.raises(ValueError, match="turn 2 is a final turn"):
        corrected_turn(last, {"path": "z"})


def answer(*faults):
    return f"Here: {json.dumps({'faults': list(faults)})}"


def test_faults_are_read_once_per_turn_and_at_most_three():
    named = [{"turn": turn, "what": "off"} for turn in (4, 2, 4, 1, 3)]
    assert [item.turn for item in read_faults(answer(*named), 5)] == [4, 2, 1]


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("no idea", 'no JSON object with a list "faults"'),
        (answer({"turn": 9, "what": "off"}), "turn 9 was named, and the run has 5"),
        (answer({"turn": 2, "what": "off", "repeats": 2}), "turn 2 cannot repeat turn 2"),
        (answer({"turn": 0, "what": "off"}), "greater than or equal to 1"),
    ],
)
def test_an_unusable_answer_says_what_is_wrong(text, why):
    with pytest.raises(ValueError, match=why):
        read_faults(text, 5)


def test_the_reader_is_asked_twice_and_shown_what_came_back(monkeypatch, tmp_path):
    monkeypatch.setattr(fault_set, "load_recorded_run", lambda *_: recorded(*RUN))
    questions = []

    async def ask(question):
        questions.append(question)
        return "no" if len(questions) == 1 else answer({"turn": 1, "what": "off"})

    (found,) = arun(name_faults(tmp_path, "r", "the sum is off", ask))
    assert found.turn == 1 and len(questions) == 2
    assert "the sum is off" in questions[0] and "CAME BACK: 2" in questions[0]


def test_a_held_answer_is_given_only_where_the_same_tool_is_called():
    class Live:
        async def next_turn(self, context):
            return TURN.validate_python(tool("live"))

    held = TURN.validate_python(tool("held"))
    other = TURN.validate_python(tool("held", name="grep"))
    model = _SetTurns(Live(), {2: held, 3: other})
    paths = [
        arun(model.next_turn(SimpleNamespace(iteration=turn))).call.arguments["path"]
        for turn in (1, 2, 3)
    ]
    assert paths == ["live", "held", "live"]
