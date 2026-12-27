import json

import pytest

from nailong_agent_sdk.developer_tools import (
    RemarkKind,
    reasoning_layout,
    suggest_turn,
    turn_effects,
)
from nailong_agent_sdk.developer_tools.cli import main
from tests.developer_tools.test_decision_origin import BAD, analysed, recorded

WORDED = [
    "Look at the notes first.",
    "The spec does not say how reset works. I'll assume an asynchronous reset.",
    "Carry on with the notes.",
    "Write the file.",
]


def layout_of(tmp_path, reasons, **options):
    services = recorded(tmp_path, reasons, **options)
    return services, reasoning_layout(services.run_root, "t1", "bad")


def test_a_choice_made_only_in_words_is_found_at_the_turn_that_made_it(tmp_path):
    _, layout = layout_of(tmp_path, WORDED, content="an asynchronous clear for the counter")
    assert layout.call_turn == 4 and layout.read_first[0].turn == 2
    assert "asynchronous" in layout.read_first[0].why
    kinds = [item.kind for item in layout.steps[1].remarks]
    assert kinds == [RemarkKind.ASSUMPTION, RemarkKind.ASSUMPTION]
    assert layout.steps[3].actions == ["write_draft (bad)"] and layout.steps[1].text is None


def test_a_change_of_mind_and_a_stated_value_are_both_listed_value_first(tmp_path):
    reasons = [
        "Two registers are enough.",
        "Actually, one register will do.",
        f"I will use {BAD}.",
        "Go.",
    ]
    _, layout = layout_of(tmp_path, reasons)
    assert [item.turn for item in layout.read_first] == [3, 2]
    assert layout.steps[1].remarks[0].kind is RemarkKind.CHANGE_OF_MIND
    assert BAD in layout.steps[2].stated


def test_nothing_said_and_missing_reasoning_are_stated_not_hidden(tmp_path):
    _, layout = layout_of(tmp_path, ["Look.", None, "Go."], content="plain words")
    assert layout.read_first == [] and layout.turns_without_reasoning == [2]
    assert "No recorded turn" in layout.summary and "[2]" in layout.summary
    assert reasoning_layout(tmp_path / "nowhere", "t1", "bad") is None


def test_the_root_cause_report_carries_the_layout(tmp_path):
    services = recorded(tmp_path, WORDED, content=f"asynchronous {BAD}")
    primary = analysed(services).primary
    assert 2 in [item.turn for item in primary.reasoning_layout.read_first]
    assert primary.reasoning_layout.call_turn == primary.decision.iteration == 4


def test_a_judge_is_believed_only_when_its_quote_is_in_that_turn(tmp_path):
    services, _ = layout_of(tmp_path, WORDED, content="an asynchronous clear")
    seen = []

    def judge_with(turn, quote):
        def judge(layout):
            seen.append(layout.steps[1].text)
            return {"turn": turn, "quote": quote, "reason": "it chose there"}

        return suggest_turn(services.run_root, "t1", "bad", judge)

    assert judge_with(2, "assume an  asynchronous reset").verified and seen[0] == WORDED[1]
    assert "it is in turn(s) [2]" in judge_with(3, "asynchronous reset").problem
    assert not judge_with(2, "the user asked for it").verified
    assert "not among the turns" in judge_with(9, "x").problem
    assert judge_with(2, " ").problem == "The judge gave no quote."
    with pytest.raises(ValueError, match="lacks \\['quote', 'reason'\\]"):
        suggest_turn(services.run_root, "t1", "bad", lambda layout: {"turn": 1})
    with pytest.raises(ValueError, match="no recorded turn"):
        suggest_turn(services.run_root, "t1", "ghost", lambda layout: {})


def test_repeated_runs_name_the_latest_turn_that_removes_the_fault():
    effects = turn_effects({1: (0, 8), 2: (1, 10), 3: (9, 10), 4: (10, 10)})
    assert effects.deciding_turn == 2 and "1 of 10" in effects.summary
    same = turn_effects({1: (10, 10), 2: (10, 10)})
    assert same.deciding_turn is None and "what it was shown" in same.summary
    assert turn_effects({1: (0, 2)}).deciding_turn is None
    for bad in ({}, {1: (0, 0)}):
        with pytest.raises(ValueError):
            turn_effects(bad)


def test_the_command_prints_the_layout_and_names_an_unknown_call(tmp_path, capsys):
    services, _ = layout_of(tmp_path, WORDED, content="an asynchronous clear")
    root = str(services.run_root)
    assert main(["reasoning-layout", root, "t1", "bad", "--full"]) == 0
    assert json.loads(capsys.readouterr().out)["steps"][1]["text"] == WORDED[1]
    assert main(["reasoning-layout", root, "t1", "ghost"]) != 0
