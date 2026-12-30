# Copyright (c) 2026 David Michael Indraputra

"""Newline-only line splitting and UTF-8 well-formedness helpers for durable text.
This is similar to str.splitlines() but stricter, i.e.,
- We don't consider other Unicode line separators (U+2028, U+2029) as line breaks.
- If the text ends with a newline, we pop the trailing empty string;
  str.splitlines() would keep the empty string in the result.
Examples:
- text = "a\\r\\nb\\nc\\r"
  text.splitlines() -> ["a", "b", "c", ""]
  split_lines(text) -> ["a", "b", "c"]
- text = "a\\u\\u2028b"
  text.splitlines() -> ["a", "b"]
  split_lines(text) -> ["a\\u2028b"]
"""

from __future__ import annotations

import codecs
import re

_NEWLINE = re.compile(r"\r\n|\r|\n")  # matches Windows \r\n, Mac \r, and Unix \n
_LINE_WITH_TERMINATOR = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+\Z")
_SURROGATE = re.compile("[\ud800-\udfff]")  # UTF-16, not for UTF-8


def split_lines(text: str, *, keepends: bool = False) -> list[str]:
    if keepends:
        return _LINE_WITH_TERMINATOR.findall(text)
    lines = _NEWLINE.split(text)
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def same_line_ends(text: str, old: str, new: str) -> tuple[str, str]:
    """The two texts of an edit with ``old`` and ``new`` using the line ends of ``text``.

    A model writes line ends as ``\\n``, so its text would never match a file with Windows line
    ends, and its replacement would leave the file with both. A file that already has both is
    matched exactly first, and with Windows line ends when that finds nothing."""

    plain_old, plain_new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    windows_old, windows_new = plain_old.replace("\n", "\r\n"), plain_new.replace("\n", "\r\n")
    ends, windows = text.count("\n"), text.count("\r\n")
    if ends == 0:
        return old, new
    if windows == 0:
        return plain_old, plain_new
    if windows == ends or (old not in text and windows_old in text):
        return windows_old, windows_new
    return old, new


def join_ends(head: bytes, tail: bytes, omitted: int) -> str:
    """The start and the end of an output as text, with a line saying what was left out between."""

    if omitted <= 0:
        return (head + tail).decode("utf-8", errors="replace")
    start = codecs.getincrementaldecoder("utf-8")(errors="replace").decode(head)
    first = next((i for i, byte in enumerate(tail[:4]) if byte & 0xC0 != 0x80), 0)
    end = tail[first:].decode("utf-8", errors="replace")
    return f"{start}\n[... {omitted} bytes left out here ...]\n{end}"


def scrub_surrogates(text: str) -> str:
    if text.isascii():
        return text
    # Replace unpaired code with U+FFFD replacement character
    return _SURROGATE.sub("\N{REPLACEMENT CHARACTER}", text)


# A way to validate that a string is well-formed UTF-8
def assert_well_formed_text(value: str, field: str) -> str:
    match = _SURROGATE.search(value)
    if match is not None:
        raise ValueError(
            f"{field} contains the unpaired surrogate code point U+{ord(match.group()):04X} at "
            f"index {match.start()}, which cannot be encoded as UTF-8."
        )
    return value
