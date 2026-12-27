import json

from tests.conftest import call, final, in_order, instructions_text, run_cli, write_user_config
from tests.test_workflow import BASE

YAP = "I went through the options one after the other. " * 90
TALK = [final(f"Answer {n}. {YAP}") for n in range(4)]


def notes(*items):
    return {"type": "final", "output": {"notes": list(items)}}


FIRST = {
    "turn": 1,
    "concluded": "Use the ZEBRA bus.",
    "because": "Its latency is lower.",
    "ruled_out": ["The LION bus: it needs a licence."],
    "user_said": ["Never use a paid tool."],
}
ASKS = "Which bus? Never use a paid tool.\nHello there\nAnd then?\n"


def talk(project, home, *turns, lines, extra="", argv=()):
    write_user_config(home, BASE + extra)
    build = in_order(*turns)
    code, out, err, setup = run_cli(
        project, home, list(argv), build=build, lines=lines + "/exit\n", interactive=True
    )
    assert code == 0, err
    return out + err, setup.model.calls


def history(model_call):
    return model_call.task.input["session_history"]["turns"]


def test_old_turns_become_notes_once_there_is_enough_to_save(project, home):
    out, calls = talk(
        project,
        home,
        *TALK[:4],
        notes(FIRST, {"turn": 2}),
        final("done"),
        lines=ASKS + "Four\nGo on\n/memory turns\n",
    )
    assert "noted 2 earlier turn(s)" in out and "Ruled out: The LION bus" in out
    writer, main = calls[4], calls[5]
    assert [turn["turn"] for turn in writer.task.input["turns"]] == [1, 2]
    assert not writer.task.input.get("session_history") and "short notes" in instructions_text(
        writer
    )
    first, second, third, fourth = history(main)
    assert first["note"]["concluded"] == "Use the ZEBRA bus."
    assert first["note"]["user_said"] == ["Never use a paid tool."]
    assert second["note"] == "Nothing in this turn was worth keeping."
    assert YAP.strip() in third["answer"] and YAP.strip() in fourth["answer"]
    assert len(json.dumps(history(main))) < 0.6 * 4 * len(YAP)


def test_a_note_with_a_made_up_figure_is_refused_and_not_asked_for_again(project, home):
    out, calls = talk(
        project,
        home,
        *TALK[:4],
        notes({**FIRST, "because": "It takes 77 ns."}),
        final("done"),
        final("more"),
        lines=ASKS + "Four\nGo on\nAnd on\n",
    )
    assert "turn 1 stays as it is" in out and "77" in out
    assert "turn 2 stays as it is: the model wrote no note" in out
    assert "note" not in history(calls[5])[0]
    assert calls[6].task.input.get("turns") is None or len(calls) == 8


def test_notes_can_be_turned_off_and_short_talks_never_need_them(project, home):
    _, calls = talk(
        project,
        home,
        *TALK[:4],
        final("done"),
        lines=ASKS + "Four\nGo on\n",
        extra="turn_notes = false\n",
    )
    assert all("note" not in turn for turn in history(calls[4]))
    _, calls = talk(project, home, *[final("ok")] * 5, lines=ASKS + "Four\nGo on\n")
    assert len(calls) == 5


def test_a_writer_that_fails_leaves_the_conversation_as_it_was(project, home):
    blocked = {"type": "blocked", "reason": "no"}
    out, calls = talk(
        project, home, *TALK[:4], blocked, final("done"), lines=ASKS + "Four\nGo on\n"
    )
    assert "notes on earlier turns were not written" in out
    assert YAP.strip() in history(calls[5])[0]["answer"]


def test_a_later_session_finds_the_note_and_what_was_ruled_out(project, home):
    talk(
        project,
        home,
        *TALK[:4],
        notes(FIRST, {"turn": 2}),
        final("done"),
        lines=ASKS + "Four\nGo on\n",
        argv=["-n", "monday"],
    )
    _, calls = talk(
        project,
        home,
        call("recall_search", query="LION licence"),
        final("It needs a licence."),
        lines="Can we use LION?\n",
    )
    assert "in_short" in str(calls[1].observations)
    assert "it needs a licence" in str(calls[1].observations)
