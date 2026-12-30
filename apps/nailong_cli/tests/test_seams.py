"""A program that shows a session itself: it changes the parts and takes the place of the prompt."""

from __future__ import annotations

from nailong_agent_sdk.starter import ToolEvent, tool

from nailong_cli.checkpoints import CheckpointStore
from nailong_cli.cli import main
from nailong_cli.turns import run_turn
from tests.conftest import call, final, in_order, make_console


def start(project, home, *turns, extend=None, drive, console=None):
    return main(
        [],
        environ={"TEST_KEY": "k"},
        console=console or make_console()[0],
        model_factory=in_order(*turns),
        home=home,
        cwd=project,
        extend=extend,
        drive=drive,
    )


def test_a_hook_added_by_extend_holds_for_every_prompt_of_drive(project, home):
    asked, answers = [], []

    def drive(state):
        answers.extend(run_turn(state, text).text for text in ("one", "two"))

    turns = (call("read_file", path="a.txt"), final("first"), final("second"))
    code = start(
        project,
        home,
        *turns,
        extend=lambda parts: parts.hooks_before.append(lambda event: asked.append(event.tool)),
        drive=drive,
    )
    assert code == 0
    assert answers == ["first", "second"]
    assert asked == ["read_file"]


def test_extend_can_add_a_tool(project, home):
    @tool(read_only=True)
    def gates() -> str:
        """Which gates are open."""
        return "G1"

    names = []
    start(
        project,
        home,
        extend=lambda parts: parts.custom_tools.tools.append(gates),
        drive=lambda state: names.extend(item.name for item in state.agent.definition.tools),
    )
    assert "gates" in names


def test_a_question_goes_to_the_program_that_shows_the_session(project, home):
    console = make_console()[0]
    asked = []
    console.remote_question = lambda question: asked.append(question) or "blue"
    turns = (call("ask_human_question", question="Which colour?"), final("ok"))
    start(project, home, *turns, drive=lambda state: run_turn(state, "go"), console=console)
    assert asked == ["Which colour?"]


def test_the_originals_are_what_the_files_held_before_the_turn(tmp_path):
    project = tmp_path / "work"
    project.mkdir()
    (project / "a.txt").write_text("one")
    store = CheckpointStore(project, tmp_path / "kept")
    store.begin_turn()
    for path, text in (("a.txt", "two"), ("new.txt", "made")):
        store.before_tool(ToolEvent("write_file", {"path": path}, 1))
        (project / path).write_text(text)
    store.begin_turn()
    store.before_tool(ToolEvent("run_command", {"command": "x"}, 1))
    (project / "a.txt").write_text("three")
    (project / "by-command.txt").write_text("made")
    assert store.originals(1) == {"a.txt": b"one", "by-command.txt": None, "new.txt": None}
    assert store.originals(2) == {"a.txt": b"two", "by-command.txt": None}
