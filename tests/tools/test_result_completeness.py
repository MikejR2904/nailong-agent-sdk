import sys

import pytest

from nailong_agent_sdk.foundations.text import join_ends
from nailong_agent_sdk.starter import dev_tools
from nailong_agent_sdk.tools.core.services import CoreToolDispatcher, CoreToolServices
from tests.support.tools import build, call, run


def dispatcher(root, **limits):
    return CoreToolDispatcher(
        CoreToolServices(root=root, artifacts=None, declared_output_paths=(), **limits)
    )


def search(root, pattern, **limits):
    result = run(dispatcher(root, **limits).execute("grep", {"pattern": pattern}))
    assert result.status == "succeeded", result.error
    return result.output


def test_grep_finds_a_match_past_the_first_500_files_and_in_a_large_file(tmp_path):
    executor, ctx = build(tmp_path)
    for index in range(520):
        (ctx.run_root / f"a{index:04}.txt").write_text("nothing", "utf-8")
    (ctx.run_root / "z.log").write_text("x\n" * 300_000 + "NEEDLE\n", "utf-8")
    found = run(call(executor, "grep", pattern="NEEDLE")).output
    assert [item["line"] for item in found["matches"]] == [300_001]
    assert found["scan_truncated"] is False and found["files_searched"] == 521
    assert "note" not in found


def test_grep_names_a_file_that_was_too_large_and_searches_the_others(tmp_path):
    (tmp_path / "a_big.log").write_text("NEEDLE\n" * 100, "utf-8")
    (tmp_path / "small.txt").write_text("NEEDLE\n", "utf-8")
    (tmp_path / "tool.bin").write_bytes(b"\0\1NEEDLE")
    found = search(tmp_path, "NEEDLE", max_grep_total_bytes=50)
    assert [item["path"] for item in found["matches"]] == ["small.txt"]
    assert found["scan_truncated"] is True and "may be missing" in found["note"]
    assert found["files_too_large"] == ["a_big.log"] and found["files_too_large_count"] == 1
    assert found["files_not_text"] == 1 and found["files_searched"] == 1


def test_grep_says_so_when_it_stops_at_the_file_limit(tmp_path):
    for index in range(4):
        (tmp_path / f"f{index}.txt").write_text("plain", "utf-8")
    assert search(tmp_path, "NEEDLE", max_grep_files=4)["scan_truncated"] is False
    stopped = search(tmp_path, "NEEDLE", max_grep_files=3)
    assert stopped["matches"] == [] and stopped["scan_truncated"] is True
    assert stopped["files_searched"] == 3


def test_glob_says_whether_there_are_more_matches(tmp_path):
    executor, ctx = build(tmp_path)
    for index in range(3):
        (ctx.run_root / f"f{index}.txt").write_text("x", "utf-8")
    cut = run(call(executor, "glob", pattern="*.txt", limit=2)).output
    assert len(cut["matches"]) == 2 and cut["truncated"] is True
    whole = run(call(executor, "glob", pattern="*.txt", limit=3)).output
    assert len(whole["matches"]) == 3 and whole["truncated"] is False


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_lines_of_a_large_file_are_read_without_the_rest(tmp_path, ending):
    text = ending.join(f"line {number} \u00e9" for number in range(1, 101))
    (tmp_path / "big.log").write_bytes(text.encode("utf-8"))
    reader = dispatcher(tmp_path, max_read_bytes=200)

    def read(offset, limit):
        return run(
            reader.execute("read_file", {"path": "big.log", "offset": offset, "limit": limit})
        ).output

    middle = read(49, 2)
    assert middle["lines"] == [
        {"line": 50, "text": "line 50 \u00e9"},
        {"line": 51, "text": "line 51 \u00e9"},
    ]
    assert middle["truncated"] is True
    end = read(98, 10)
    assert [row["line"] for row in end["lines"]] == [99, 100] and end["truncated"] is False
    capped = read(0, 100)
    assert 0 < len(capped["lines"]) < 100 and capped["truncated"] is True
    assert read(500, 5)["lines"] == []


def test_a_long_command_output_keeps_its_end(tmp_path):
    (tmp_path / "build.py").write_text(
        "for i in range(9000): print('info line', i)\n"
        "print('FATAL: the real error')\nraise SystemExit(1)\n",
        "utf-8",
    )
    tools = {getattr(item, "name", ""): item for item in dev_tools(tmp_path)}
    done = run(tools["run_command"].run({"command": f'"{sys.executable}" build.py'})).output
    assert done["exit_code"] == 1 and done["output"].startswith("info line 0")
    assert "FATAL: the real error" in done["output"]
    assert f"[... {done['output_truncated_bytes']} bytes left out here ...]" in done["output"]


def test_the_ends_are_joined_without_broken_characters():
    data = "\u00e9" * 10
    raw = data.encode("utf-8")
    assert join_ends(raw[:4], raw[4:], 0) == data
    joined = join_ends(raw[:5], raw[-5:], 10)
    assert "\ufffd" not in joined and joined.count("\u00e9") == 4
