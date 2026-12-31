"""Change single settings in a TOML file and leave everything else in it as the person wrote it.

The standard library reads TOML and does not write it. The text is edited here, read back and
compared with what was asked for, so a file that is written in a way this does not understand is
refused and never damaged.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .storage import atomic_write

TablePath = tuple[str, ...]


def toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(value, list | tuple):
        return "[" + ", ".join(toml_value(item) for item in value) + "]"
    raise ValueError(f"A setting cannot hold a value of type {type(value).__name__}.")


def edited(
    text: str,
    values: Mapping[str, Any] | None = None,
    tables: Mapping[TablePath, Mapping[str, Any] | None] | None = None,
    rules: list[dict[str, str]] | None = None,
    hooks: list[dict[str, Any]] | None = None,
) -> str:
    """``text`` with these top-level values and whole tables. None takes one away. ``rules``
    replaces every ``[[rules]]`` entry, and ``hooks`` every ``[[hooks]]`` entry."""

    wanted = tomllib.loads(text)
    parts = _split(text.splitlines())
    for key, value in (values or {}).items():
        parts[0] = (None, _with_key(parts[0][1], key, value))
        wanted.pop(key, None)
        if value is not None:
            wanted[key] = list(value) if isinstance(value, tuple) else value
    for path, table in (tables or {}).items():
        parts = [part for part in parts if part[0] is None or part[0][: len(path)] != path]
        _put(wanted, path, None if table is None else dict(table))
        if table is not None:
            header = ".".join(_key(name) for name in path)
            parts.append((path, _block(f"[{header}]", table)))
    for name, entries in (("rules", rules), ("hooks", hooks)):
        if entries is None:
            continue
        header = f"[[{name}]]"
        parts = [part for part in parts if part[0] != (header,)]
        parts += [((header,), _block(header, entry)) for entry in entries]
        wanted.pop(name, None)
        if entries:
            wanted[name] = [dict(entry) for entry in entries]
    new = "\n".join(line for _, lines in parts for line in lines).strip("\n") + "\n"
    try:
        same = _filled(tomllib.loads(new)) == _filled(wanted)
    except tomllib.TOMLDecodeError:
        same = False
    if not same:
        raise ValueError(
            "The settings file is written in a way that cannot be changed from here; open it and "
            "make this change by hand."
        )
    return new


def change(path: Path, **changes: Any) -> None:
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    atomic_write(path, edited(text, **changes))


def _split(lines: list[str]) -> list[tuple[TablePath | None, list[str]]]:
    parts: list[tuple[TablePath | None, list[str]]] = [(None, [])]
    open_text = ""
    for line in lines:
        if open_text:
            open_text += "\n" + line
            parts[-1][1].append(line)
            if _reads(open_text):
                open_text = ""
            continue
        found = _header(line)
        if found is not None:
            parts.append((found, []))
        elif "=" in line and not line.lstrip().startswith("#") and not _reads(line):
            open_text = line
        parts[-1][1].append(line)
    return parts


def _header(line: str) -> TablePath | None:
    if not line.lstrip().startswith("["):
        return None
    try:
        found = tomllib.loads(line)
    except tomllib.TOMLDecodeError:
        return None
    path: list[str] = []
    while found:
        name, inner = next(iter(found.items()))
        if isinstance(inner, list):
            return (f"[[{'.'.join([*path, name])}]]",)
        path.append(name)
        found = inner
    return tuple(path)


def _with_key(lines: list[str], key: str, value: Any) -> list[str]:
    kept: list[str] = []
    place: int | None = None
    index = 0
    while index < len(lines):
        end = index + 1
        name = _name(lines[index])
        if name is not None:
            while end < len(lines) and not _reads("\n".join(lines[index:end])):
                end += 1
        if name == key:
            place = len(kept) if place is None else place
        else:
            kept += lines[index:end]
        index = end
    if value is None:
        return kept
    line = f"{_key(key)} = {toml_value(value)}"
    if place is not None:
        return [*kept[:place], line, *kept[place:]]
    while kept and not kept[-1].strip():
        kept.pop()
    return [*kept, line, ""]


def _name(line: str) -> str | None:
    before, sign, _ = line.partition("=")
    if not sign or before.lstrip().startswith("#"):
        return None
    try:
        found = tomllib.loads(f"{before} = 0")
    except tomllib.TOMLDecodeError:
        return None
    return next(iter(found), None)


def _reads(text: str) -> bool:
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return False
    return True


def _key(name: str) -> str:
    plain = name.replace("-", "").replace("_", "")
    return name if plain.isascii() and plain.isalnum() else json.dumps(name, ensure_ascii=False)


def _block(header: str, table: Mapping[str, Any]) -> list[str]:
    return ["", header, *(f"{_key(key)} = {toml_value(value)}" for key, value in table.items())]


def _put(data: dict[str, Any], path: TablePath, table: dict[str, Any] | None) -> None:
    for name in path[:-1]:
        data = data.setdefault(name, {})
    data.pop(path[-1], None)
    if table is not None:
        data[path[-1]] = table


def _filled(data: Any) -> Any:
    """Without the empty tables, which a header alone makes and which mean nothing."""

    if isinstance(data, list):
        return [_filled(item) for item in data]
    if not isinstance(data, dict):
        return tuple(data) if isinstance(data, tuple) else data
    filled = {key: _filled(value) for key, value in data.items()}
    return {key: value for key, value in filled.items() if value != {}}
