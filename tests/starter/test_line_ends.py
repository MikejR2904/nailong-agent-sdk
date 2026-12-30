import asyncio

import pytest

from nailong_agent_sdk.foundations.text import same_line_ends
from nailong_agent_sdk.starter import dev_tools
from nailong_agent_sdk.starter.tools import FunctionTool
from tests.support.tools import build, call, run

WINDOWS = b"module a;\r\n  wire x;\r\nendmodule\r\n"


def edit(root, old, new):
    tools = {item.name: item for item in dev_tools(root) if isinstance(item, FunctionTool)}
    arguments = {"path": "w.v", "old_text": old, "new_text": new}
    return asyncio.run(tools["edit_file"].run(arguments))


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("module a;\n  wire x;", "module a;\n  wire y;", WINDOWS.replace(b"x", b"y")),
        (
            "  wire x;",
            "  wire x;\n  wire z;",
            WINDOWS.replace(b"wire x;", b"wire x;\r\n  wire z;"),
        ),
    ],
)
def test_an_edit_matches_and_keeps_windows_line_ends(tmp_path, old, new, expected):
    (tmp_path / "w.v").write_bytes(WINDOWS)
    result = edit(tmp_path, old, new)
    assert result.status == "succeeded", result.error
    assert (tmp_path / "w.v").read_bytes() == expected


def test_a_draft_edit_keeps_windows_line_ends(tmp_path):
    executor, context = build(tmp_path, declared=("draft.txt",))
    path = context.run_root / "draft.txt"
    path.write_bytes(b"a\r\nb\r\nc\r\n")
    result = run(call(executor, "edit_draft", path="draft.txt", old_text="b\nc", new_text="B\nc"))
    assert result.status == "succeeded", result.error
    assert path.read_bytes() == b"a\r\nB\r\nc\r\n"


def test_unix_files_and_exact_matches_are_left_alone():
    assert same_line_ends("a\nb\n", "a\nb", "c\nd") == ("a\nb", "c\nd")
    assert same_line_ends("a\r\nb\r\n", "a\nb", "c\nd") == ("a\r\nb", "c\r\nd")
