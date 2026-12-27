from __future__ import annotations

import re

import pytest

from nailong_cli import mascot
from nailong_cli.console import Console
from tests.conftest import final, make_console
from tests.test_terminal_ui import run_fancy

ESCAPES = re.compile(r"\x1b\[[0-9;]*m")


def coloured():
    console, out, _ = make_console(interactive=True)
    return Console(console.stdin, out, console.stderr, color=True, interactive=True), out


def add_setting(project, line):
    settings = project / ".nailong" / "config.toml"
    settings.write_text(f"{line}\n" + settings.read_text(encoding="utf-8"), encoding="utf-8")


def test_every_pixel_has_a_colour_and_every_row_the_same_width():
    assert len(mascot.PIXELS) % 2 == 0
    assert {len(row) for row in mascot.PIXELS} == {mascot.WIDTH}
    assert set("".join(mascot.PIXELS)) - {"."} == set(mascot.COLOURS)
    assert set(mascot.NEAREST) == set(mascot.COLOURS)


@pytest.mark.parametrize("full, mark", [(True, "38;2;"), (False, "38;5;")])
def test_the_picture_uses_the_colours_the_terminal_has(full, mark):
    lines = mascot.picture(full=full)
    assert len(lines) == len(mascot.PIXELS) // 2
    assert all(len(ESCAPES.sub("", line)) == mascot.WIDTH for line in lines)
    assert mark in lines[0] and ("38;5;" if full else "38;2;") not in "".join(lines)


def test_the_text_stands_beside_the_picture():
    console, out = coloured()
    assert mascot.show_beside(console, ["one", "two"], {"COLORTERM": "truecolor"}, columns=80)
    shown = [ESCAPES.sub("", line) for line in out.getvalue().splitlines()]
    start = 1 + mascot.WIDTH + mascot.GAP
    assert [line[start:] for line in shown if line[start:]] == ["one", "two"]


def test_more_text_than_picture_is_all_shown():
    console, out = coloured()
    text = [f"line {number}" for number in range(20)]
    assert mascot.show_beside(console, text, {}, columns=80)
    assert all(line in out.getvalue() for line in text)


def test_nothing_is_drawn_without_colour_or_room():
    plain, out, _ = make_console(interactive=True)
    assert not mascot.show_beside(plain, ["x"], {}, columns=80)
    narrow, narrow_out = coloured()
    assert not mascot.show_beside(narrow, ["x" * 60], {}, columns=80)
    assert out.getvalue() == narrow_out.getvalue() == ""


@pytest.mark.parametrize("wanted", [True, False])
def test_the_start_screen_shows_nailong_unless_it_is_switched_off(
    project, home, monkeypatch, wanted
):
    monkeypatch.setattr(Console, "color", property(lambda self: True))
    monkeypatch.setenv("COLUMNS", "300")
    add_setting(project, f"startup_art = {str(wanted).lower()}")
    code, out, _ = run_fancy(project, home, final(), lines="")
    assert code == 0 and "nailong" in out
    assert ("▀" in out, "╭" in out) == (wanted, not wanted)


def test_the_boxed_start_screen_still_warns_about_ignored_settings(project, home):
    add_setting(project, "offline = true")
    _, out, _ = run_fancy(project, home, final(), lines="")
    assert "ignored ['offline'] in project settings" in out
