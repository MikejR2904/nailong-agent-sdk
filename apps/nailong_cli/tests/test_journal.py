"""What was learned survives a crash, and a change by another program is noticed."""

import json

import pytest

from nailong_cli.health import collect
from nailong_cli.journal import Journal, JournalChanged
from nailong_cli.state_ops import backup, restore
from nailong_cli.storage import append_durably
from tests.conftest import call, final, in_order, run_cli
from tests.test_lessons import draft, kept  # noqa: F401

EVENTS = [{"event": "added", "id": f"x-{n}", "text": f"café {n}"} for n in range(3)]


@pytest.fixture
def journal(tmp_path):
    made = Journal(tmp_path / "store" / "journal.jsonl", "lessons")
    for event in EVENTS:
        made.append(event)
    return made


def test_things_begun_in_two_copies_keep_apart_when_they_come_together(tmp_path):
    def made(name, *ids):
        found = Journal(tmp_path / name / "journal.jsonl", "lessons")
        for ident, text in ids:
            found.append({"event": "added", "id": ident, "text": text})
        return found

    here = made("here", ("l-0001", "old"), ("l-0002", "mine"))
    copy = made("copy", ("l-0001", "old"), ("l-0002", "theirs"), ("l-0003", "more"))
    copy.append({"event": "accepted", "id": "l-0002", "of": ["lesson:l-0002", "see l-0002"]})
    names = here.new_names(copy)
    assert names == {"l-0002": "l-0004"}
    here.take_over(copy, names)
    found = here.require()
    assert [(e["id"], e.get("text")) for e in found[:5]] == [
        ("l-0001", "old"),
        ("l-0002", "mine"),
        ("l-0004", "theirs"),
        ("l-0003", "more"),
        ("l-0004", None),
    ]
    assert found[4]["of"] == ["lesson:l-0004", "see l-0002"]


def lines(journal):
    return journal.path.read_text(encoding="utf-8").splitlines(keepends=True)


def put(journal, rows):
    journal.path.write_text("".join(rows), encoding="utf-8", newline="\n")


def test_events_come_back_as_they_were_added(journal):
    assert journal.read() == EVENTS == journal.require() and journal.problem() is None


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda rows: [rows[0], rows[1].replace("caf", "tea"), rows[2]], "seal of line 2 is wrong"),
        (lambda rows: [rows[0], rows[2]], "seal of line 2 is wrong"),
        (lambda rows: [rows[1], rows[0], rows[2]], "seal of line 1 is wrong"),
        (lambda rows: rows[:2], "there were 3 lines and 2 are left"),
        (lambda rows: [], "there were 3 lines and 0 are left"),
        (lambda rows: [*rows, '{"event":"added","id":"x-9"}\n'], "line 4 has no seal"),
        (lambda rows: [*rows, rows[0]], "seal of line 4 is wrong"),
        (lambda rows: [rows[0], "{oops\n", *rows[1:]], "line 2 is not JSON"),
    ],
)
def test_a_change_by_something_else_is_noticed_and_nothing_is_used(journal, change, why):
    put(journal, change(lines(journal)))
    assert journal.read() == [] and why in journal.problem()
    with pytest.raises(JournalChanged, match="/memory trust"):
        journal.append(EVENTS[0])


def test_a_file_without_seals_or_from_another_computer_waits_for_a_person(
    journal, monkeypatch, tmp_path
):
    monkeypatch.setenv("NAILONG_ANCHOR_HOME", str(tmp_path / "other"))
    assert "from another computer" in journal.problem()
    put(journal, [json.dumps(event) + "\n" for event in EVENTS])
    assert "none of the 3 lines has a seal" in journal.problem()
    name = journal.trust()
    assert journal.read() == EVENTS and (journal.path.parent / name).is_file()
    journal.append(EVENTS[0])
    assert len(journal.read()) == 4 and journal.trust() is None


def test_lines_of_another_kind_of_journal_do_not_count(journal):
    assert "seal of line 1" in Journal(journal.path, "discoveries").problem()


def test_a_line_cut_off_by_a_crash_does_not_take_the_next_one_with_it(journal):
    with journal.path.open("a", encoding="utf-8") as handle:
        handle.write('{"event":"added","id":"x-')
    assert journal.read() == EVENTS
    journal.append({"event": "added", "id": "x-3"})
    journal.append({"event": "added", "id": "x-4"})
    assert [item["id"] for item in journal.read()] == ["x-0", "x-1", "x-2", "x-3", "x-4"]
    aside = journal.path.with_name("journal.jsonl.cut-off")
    assert aside.read_text(encoding="utf-8") == '{"event":"added","id":"x-\n'


def test_a_whole_line_without_its_end_is_kept(tmp_path):
    path = tmp_path / "a.jsonl"
    path.write_text('{"a":1}', encoding="utf-8")
    append_durably(path, '{"a":2}')
    assert path.read_text(encoding="utf-8") == '{"a":1}\n{"a":2}\n'
    log = tmp_path / "log.md"
    log.write_text("- half", encoding="utf-8")
    append_durably(log, "- next")
    assert log.read_text(encoding="utf-8") == "- half\n- next\n"


def test_an_event_that_an_older_version_glued_to_a_cut_one_is_found_again(journal):
    rows = lines(journal)
    put(journal, [rows[0], '{"event":"added","id":"x-' + rows[1], rows[2]])
    assert "line 2 is not JSON" in journal.problem()
    journal.trust()
    assert journal.read() == EVENTS


def test_a_lesson_accepted_by_hand_is_not_shown_to_the_agent(kept):  # noqa: F811
    lessons, recall, _ = kept
    lessons.propose(draft())
    with lessons.journal.path.open("a", encoding="utf-8") as handle:
        handle.write('{"event":"accepted","id":"l-0001","at":"x"}\n')
    found = recall.search("closed timing")
    assert "lessons" not in found
    assert "line 2 has no seal" in found["not_usable_until_a_person_looks"][0]
    with pytest.raises(ValueError, match="line 2 has no seal"):
        lessons.get("l-0001")
    with pytest.raises(ValueError, match="line 2 has no seal"):
        lessons.propose(draft(cause="Another cause."))


def test_the_user_is_told_and_can_accept_the_file_as_it_is(project, home):
    path = project / ".nailong" / "discoveries" / "journal.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"event": "x", "id": "d-1"}) + "\n", encoding="utf-8")
    assert any("none of the 1 lines" in item for item in collect(project).problems)
    code, out, _, _ = run_cli(
        project,
        home,
        [],
        build=in_order(final("ok"), call("x")),
        lines="/memory check\n/memory trust\n/memory check\n/exit\n",
        interactive=True,
    )
    assert code == 0 and out.count("none of the 1 lines has a seal") == 2
    assert "discoveries: 1 line(s) accepted as they are now" in out
    assert "Nothing was changed outside this program." in out
    assert not any("lines" in item for item in collect(project).problems)


def test_a_backup_holds_the_lessons_and_restoring_it_is_no_change_by_others(tmp_path):
    root = tmp_path / "p" / ".nailong"
    journal = Journal(root / "lessons" / "journal.jsonl", "lessons")
    journal.append(EVENTS[0])
    backup(root, tmp_path / "b.zip")
    journal.append(EVENTS[1])
    restore(root, tmp_path / "b.zip")
    assert journal.problem() is None and journal.read() == EVENTS[:1]


def test_an_accepted_file_that_lost_a_first_event_still_opens(tmp_path):
    from nailong_cli.inquiry import Inquiries
    from nailong_cli.lessons import Lessons
    from nailong_cli.past_errors import PastErrors

    stores = {
        "lessons": Lessons(tmp_path / "lessons", None),
        "errors": PastErrors(tmp_path / "errors"),
        "inquiries": Inquiries(tmp_path / "inquiries"),
    }
    for name, store in stores.items():
        path = tmp_path / name / "journal.jsonl"
        path.parent.mkdir(exist_ok=True)
        path.write_text('{"event":"accepted","id":"x-0001"}\n', encoding="utf-8")
        assert store.journal.trust() and store.listing() == []
