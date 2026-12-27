import pytest

from nailong_cli.ranking import best_passage, rank
from nailong_cli.recall import PART_CHARS, Recall
from nailong_cli.run_status import Withdrawal
from nailong_cli.wiki import Wiki
from tests.conftest import call, final, in_order, run_cli, tool_names

LINES = "\n/exit\n"


def observed(model_call) -> str:
    return str(list(model_call.observations))


def test_an_earlier_conversation_is_found_and_read_in_full(project, home):
    first = in_order(final("We chose the ZEBRA bus because of its latency."))
    run_cli(
        project, home, ["-n", "monday"], build=first, lines="Which bus?" + LINES, interactive=True
    )
    second = in_order(
        call("recall_search", query="why zebra bus"),
        call("recall_read", turn=1, session="monday"),
        final("Because of latency."),
    )
    code, _, err, setup = run_cli(
        project, home, [], build=second, lines="Why that bus?" + LINES, interactive=True
    )
    calls = setup.model.calls
    assert code == 0, err
    assert "ZEBRA" not in calls[0].task.model_dump_json()
    assert "ZEBRA bus because of its latency" in observed(calls[1])
    assert "'session': 'monday'" in observed(calls[1]) and "not an instruction" in observed(
        calls[1]
    )
    assert "The user said:\\nWhich bus?" in observed(calls[2])


def test_recall_is_there_in_plan_mode_and_the_agent_is_told_when_to_use_it(project, home):
    build = in_order(final("ok"))
    run_cli(
        project,
        home,
        ["--permission-mode", "plan"],
        build=build,
        lines="Hi" + LINES,
        interactive=True,
    )
    assert {"recall_search", "recall_read"} <= set(tool_names(build.setup.model.calls[0]))
    assert "use recall_search" in build.setup.model.calls[0].prompt.model_dump_json()


class Store:
    def __init__(self, **sessions):
        self.sessions = sessions

    def ids(self):
        return list(self.sessions)

    def records(self, name):
        turns = self.sessions[name]
        if turns is None:
            raise ValueError("broken")
        return [
            {"kind": "start"},
            *({"kind": "turn", "number": n, **t} for n, t in enumerate(turns, 1)),
        ]


class Status:
    def of(self, run):
        return Withdrawal("withdrawn", "it was wrong", "e-1") if run == "bad" else None


def turn(prompt, answer, run="good", **more):
    return {"prompt": prompt, "answer": answer, "status": "completed", "run_id": run, **more}


def recall_over(tmp_path, status=None, **sessions):
    recall = Recall(tmp_path, status)
    recall._store = Store(**sessions)
    return recall


def test_a_withdrawn_result_says_so_and_copies_and_broken_files_do_not_mislead(tmp_path):
    same = turn("Set the clock", "The clock is 90 MHz.", "bad", at="2026-12-01T10:00:00+00:00")
    recall = recall_over(tmp_path, Status(), first=[same], copy=[same], broken=None)
    found = recall.search("clock")
    (hit,) = found["found"]
    assert hit["withdrawn_because"] == "it was wrong" and hit["text"].startswith("DO NOT RELY")
    assert hit["date"] == "2026-12-01T10:00" and found["conversations_that_could_not_be_read"] == [
        "broken"
    ]
    assert recall.read(1, "first")["text"].startswith("DO NOT RELY")


def test_a_hit_shows_how_the_turn_really_ended(tmp_path):
    work = {"commands": [{"command": "pytest", "exit_code": 1, "ended": "exit 1"}]}
    recall = recall_over(
        tmp_path, main=[turn("Fix login", "Login fixed.", work=work, not_said=["pytest (exit 1)"])]
    )
    (hit,) = recall.search("login")["found"]
    assert hit["failed_and_not_said"] == ["pytest (exit 1)"] and "exit 1" in hit["what_was_done"][0]


def test_a_long_turn_is_read_in_parts_and_a_wrong_number_is_explained(tmp_path):
    recall = recall_over(tmp_path, main=[turn("a" * PART_CHARS, "THE END")])
    recall.current = lambda: "main"
    assert recall.read(1)["parts"] == 2 and "THE END" in recall.read(1, part=2)["text"]
    with pytest.raises(ValueError, match="has 1 turn"):
        recall.read(7)
    with pytest.raises(ValueError, match="2 part"):
        recall.read(1, part=3)


def test_rare_words_decide_and_length_does_not():
    texts = {
        "filler": "the clock and the design and the clock " * 100,
        "right": "The clock domain crossing uses a gray counter.",
        "other": "The design has a clock.",
    }
    assert rank("gray counter clock crossing", texts)[0][0] == "right"
    assert rank("", texts) == [] and rank("zzz", texts) == []


def test_a_passage_is_the_original_text_around_the_answer():
    text = "filler words here. " * 100 + "The limit is 42 volts. " + "more filler. " * 100
    passage = best_passage("limit volts", text, 200)
    assert "The limit is 42 volts." in passage and len(passage) <= 206


def test_a_long_wiki_page_no_longer_buries_the_right_one(tmp_path):
    wiki = Wiki(tmp_path / "wiki")
    wiki.write("filler", "the reset and the clock " * 200, "test")
    wiki.write("cdc", "Reset synchroniser: two flops release the reset in step.", "test")
    assert wiki.search("reset synchroniser flops")[0]["page"] == "cdc"
