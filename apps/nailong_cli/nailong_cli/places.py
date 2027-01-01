"""The folder with what applies to every project of a person: settings, skills, tools and so on."""

from __future__ import annotations

import json
from pathlib import Path

TOOLS_DECIDED_ON = "trusted-tools.json"


def earlier_user_directory(home: Path) -> Path:
    return home / ".config" / "nailong"


def user_directory(home: Path) -> Path:
    """``~/.nailong``, or the earlier place for as long as that folder is there. Only one of the two
    is ever read, so a setting that protects cannot be lost between them."""

    earlier = earlier_user_directory(home)
    return earlier if earlier.is_dir() else home / ".nailong"


def move_user_directory(home: Path) -> Path | None:
    """Move the earlier folder to ``~/.nailong``. None when there is nothing to move."""

    earlier, new = earlier_user_directory(home), home / ".nailong"
    if not earlier.is_dir():
        return None
    names = sorted(path.name for path in earlier.iterdir())
    if taken := [name for name in names if (new / name).exists()]:
        raise ValueError(
            f"Nothing was moved: {new} already has {', '.join(taken)}. Keep one of each and move "
            "again."
        )
    if not new.exists():
        new.parent.mkdir(parents=True, exist_ok=True)
        was = str(earlier.resolve())
        earlier.rename(new)
        _follow(new, was)
        return new
    was, done = str(earlier.resolve()), []
    try:
        for name in names:
            (earlier / name).rename(new / name)
            done.append(name)
    except OSError:
        for name in done:
            (new / name).rename(earlier / name)
        raise
    earlier.rmdir()
    _follow(new, was)
    return new


def _follow(new: Path, was: str) -> None:
    """Decisions on tool files are kept by path: a tool that was switched off has to stay off."""

    path = new / TOOLS_DECIDED_ON
    if not path.is_file():
        return
    known = json.loads(path.read_text(encoding="utf-8"))
    now = str(new.resolve())
    moved = {now + key[len(was) :] if key.startswith(was) else key: known[key] for key in known}
    path.write_text(json.dumps(moved, indent=2), encoding="utf-8")
