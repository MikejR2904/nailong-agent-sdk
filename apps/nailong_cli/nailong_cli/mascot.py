"""Nailong as pixels for the start screen, two rows of the picture in each line of text."""

from __future__ import annotations

import shutil
from collections.abc import Mapping

from .console import Console

PIXELS = """\
......abbbbc......
.....bddbbbbb.....
....bdddbbbbbb....
...cddddbbbbbbb...
...deeeddddeebd...
...fegheeeegheeb..
..afeigeeeeigeea..
..afeggeeeeggeed..
..ajeekkkkkkeeea..
...jeeekllkdeeea..
...mmjjfffffjjj...
...mmmmjjjjjmjj...
...jmmmmmmmmmfd...
..fjjjjacccddddd..
.ajmffnooooobdjdb.
afjmfnooooooodjjda
afmjdoooooooobfmdd
jjmfcoooooooondmfd
mmpfnoooooooondmmj
..mjcoooooooonfm..
...jfoooooooodfa..
...jmanooooocfffa.
...jmmjccccamjfjj.
...mjmmmmmmmjfjm..
...affjm..mmfdd...
...pppp....pmpp...
""".splitlines()
COLOURS = {
    "a": (236, 193, 88),
    "b": (244, 211, 103),
    "c": (239, 203, 108),
    "d": (244, 203, 84),
    "e": (247, 208, 78),
    "f": (243, 194, 77),
    "g": (38, 34, 30),
    "h": (255, 255, 255),
    "i": (46, 140, 72),
    "j": (237, 185, 75),
    "k": (96, 40, 30),
    "l": (226, 110, 100),
    "m": (229, 173, 68),
    "n": (246, 217, 113),
    "o": (249, 230, 176),
    "p": (157, 118, 51),
}
NEAREST = {
    **dict.fromkeys("bcdef", 221),
    **dict.fromkeys("ajm", 179),
    "g": 234,
    "h": 231,
    "i": 29,
    "k": 52,
    "l": 167,
    "n": 222,
    "o": 230,
    "p": 94,
}
WIDTH = len(PIXELS[0])
GAP = 3
_EMPTY = "."


def full_colour(environ: Mapping[str, str]) -> bool:
    return environ.get("COLORTERM", "").lower() in {"truecolor", "24bit"} or "WT_SESSION" in environ


def picture(*, full: bool) -> list[str]:
    """The picture as lines of ``WIDTH`` columns, in 24-bit colour or in the 256-colour set."""

    lines = []
    for top, bottom in zip(PIXELS[::2], PIXELS[1::2], strict=True):
        cells = []
        for upper, lower in zip(top, bottom, strict=True):
            if upper == _EMPTY and lower == _EMPTY:
                cells.append(" ")
            elif upper == _EMPTY:
                cells.append(f"\x1b[{_code(38, lower, full)}m▄\x1b[0m")
            elif lower == _EMPTY:
                cells.append(f"\x1b[{_code(38, upper, full)}m▀\x1b[0m")
            else:
                cells.append(f"\x1b[{_code(38, upper, full)};{_code(48, lower, full)}m▀\x1b[0m")
        lines.append("".join(cells))
    return lines


def show_beside(
    console: Console,
    text: list[str],
    environ: Mapping[str, str],
    *,
    columns: int | None = None,
) -> bool:
    """Print the picture with ``text`` to its right. False, with nothing printed, when the terminal
    has no colour or is too narrow for both."""

    width = columns if columns is not None else shutil.get_terminal_size().columns
    needed = 1 + WIDTH + GAP + max(map(len, text), default=0)
    if not console.color or needed >= width:
        return False
    lines = picture(full=full_colour(environ))
    above = max((len(lines) - len(text)) // 2, 0)
    beside = [""] * above + text
    for index in range(max(len(lines), len(beside))):
        left = lines[index] if index < len(lines) else " " * WIDTH
        right = beside[index] if index < len(beside) else ""
        console.line(f" {left}{' ' * GAP}{right}".rstrip())
    return True


def _code(kind: int, pixel: str, full: bool) -> str:
    if full:
        red, green, blue = COLOURS[pixel]
        return f"{kind};2;{red};{green};{blue}"
    return f"{kind};5;{NEAREST[pixel]}"
