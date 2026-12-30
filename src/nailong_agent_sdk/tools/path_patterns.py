# Copyright (c) 2026 David Michael Indraputra

"""Path patterns whose ``*`` stays inside one folder, so a grant covers what its reader expects."""

from __future__ import annotations

from collections.abc import Sequence
from fnmatch import fnmatchcase

ANY_DEPTH = "**"


def path_matches(path: str, pattern: str) -> bool:
    """Whether a ``/``-separated path matches; only a ``**`` part crosses folders.

    ``src/*`` covers the files directly in ``src``. ``src/**`` covers everything below it, and
    ``src/**/x.v`` covers ``x.v`` in ``src`` and in every folder below.
    """

    return _matches(path.split("/"), pattern.split("/"))


def _matches(path: Sequence[str], pattern: Sequence[str]) -> bool:
    reachable = {0}
    for position, part in enumerate(pattern):
        if part == ANY_DEPTH:
            first = min(reachable) + (1 if position == len(pattern) - 1 else 0)
            reachable = set(range(first, len(path) + 1))
        else:
            reachable = {
                index + 1
                for index in reachable
                if index < len(path) and fnmatchcase(path[index], part)
            }
        if not reachable:
            return False
    return len(path) in reachable
