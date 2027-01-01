"""Two settings for slow machines, read from the environment. Without them nothing changes.

``NAILONG_TESTS_PART=2/3`` runs only the second of three parts; the parts together are all tests.
``NAILONG_TESTS_NO_FSYNC=1`` does not wait for the disk. That protects against a power cut only,
which no test can cause."""

import os
import sqlite3


def part_of(files, part):
    number, parts = (int(piece) for piece in part.split("/"))
    if not 1 <= number <= parts:
        raise ValueError(f"NAILONG_TESTS_PART={part}: the first number must be 1 to {parts}")
    return set(sorted(set(files))[number - 1 :: parts])


def keep_part(config, items):
    part = os.environ.get("NAILONG_TESTS_PART")
    if not part:
        return
    kept = part_of([item.path for item in items], part)
    config.hook.pytest_deselected(items=[item for item in items if item.path not in kept])
    items[:] = [item for item in items if item.path in kept]


def do_not_wait_for_the_disk():
    if not os.environ.get("NAILONG_TESTS_NO_FSYNC"):
        return
    connect = sqlite3.connect

    def quick(*arguments, **keywords):
        connection = connect(*arguments, **keywords)
        connection.execute("PRAGMA synchronous=OFF")
        return connection

    os.fsync = lambda descriptor: None
    sqlite3.connect = quick
