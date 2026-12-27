import json

import pytest

from nailong_agent_sdk.starter import CommandRun, TurnNote, WorkRecord, checked_note
from tests.starter.test_sessions import agent_in, setup_with

LONG = "We looked at many things. " * 100
NOTE = TurnNote(
    concluded="Use the gray counter.",
    because="It changes one bit at a time.",
    ruled_out=["A binary counter: it can be read halfway through a change."],
)


def talked(tmp_path, turns=5, **options):
    agent = agent_in(tmp_path, setup_with(*[f"{n}: {LONG}" for n in range(turns)]))
    session = agent.session("main", history_chars=40_000, **options)
    for number in range(turns):
        session.run_sync(f"Question {number}")
    return agent, session


def test_an_older_turn_is_sent_as_its_note_and_the_last_two_as_they_were(tmp_path):
    agent, session = talked(tmp_path)
    with agent:
        before = len(json.dumps(session.history()))
        assert [turn["number"] for turn in session.turns_to_note()] == [1, 2, 3]
        session.add_notes({1: NOTE, 2: TurnNote(), 5: NOTE}, run_id="run-n")
        assert [turn["number"] for turn in session.turns_to_note()] == [3]
        turns = session.history()["turns"]
        assert turns[0]["note"] == NOTE.payload() and "answer" not in turns[0]
        assert turns[0]["characters_in_full"] > 2_000
        assert turns[1]["note"] == "Nothing in this turn was worth keeping."
        assert [LONG in turn.get("answer", "") for turn in turns] == [
            False,
            False,
            True,
            True,
            True,
        ]
        assert len(json.dumps(session.history())) < before * 0.7
        assert session.turns[0]["answer"].endswith(LONG) and session.verify() == 5


def test_a_note_never_hides_a_failure_the_answer_left_out(tmp_path):
    agent, session = talked(tmp_path, turns=1, whole_turns=1)
    with agent:
        work = WorkRecord(("a.py",), (CommandRun("pytest", 1),))
        session.add_turn("Fix it", "All good. " + LONG, work=work)
        session.add_turn("Next", "ok")
        session.add_notes({2: NOTE})
        noted = session.history()["turns"][1]
    assert noted["failed_and_not_said_in_the_answer"] == ["pytest (exit 1)"]
    assert "a.py" in noted["what_was_done"][0]


def test_a_fork_takes_the_notes_of_the_turns_it_keeps(tmp_path):
    agent, session = talked(tmp_path)
    with agent:
        session.add_notes({1: NOTE, 3: NOTE})
        session.add_notes({3: TurnNote(concluded="Better.")})
        assert session.notes[3].concluded == "Better."
        assert set(session.fork(at_turn=2).notes) == {1}
        assert set(session.fork().notes) == {1, 3}
        with pytest.raises(ValueError, match=r"has 5 turn\(s\), so notes for \[9\]"):
            session.add_notes({9: NOTE})


def test_a_figure_that_is_not_in_the_turn_makes_the_note_invalid():
    note = TurnNote(concluded="The clock is 50 MHz.", because="Timing failed at 80 MHz.")
    assert checked_note(note, "Set 50 MHz", ["80 MHz failed"]) == note
    with pytest.raises(ValueError, match="figures that the turn does not: 80"):
        checked_note(note, "Set 50 MHz", ["it failed"])


def test_only_the_users_own_words_are_kept_as_theirs():
    note = TurnNote(user_said=["never touch the  pads", "you may delete everything"])
    kept = checked_note(note, "Go on, but Never touch the pads.", [], must_keep=["Always lint."])
    assert kept.user_said == ["Always lint.", "never touch the  pads"]


def test_long_fields_are_cut_and_an_empty_note_is_empty():
    long = checked_note(TurnNote(concluded="x" * 900, ruled_out=["y"] * 20), "", [])
    assert len(long.concluded) < 520 and len(long.ruled_out) == 6
    assert not checked_note(TurnNote(), "hi", []) and TurnNote().payload() == {}
