# Copyright (c) 2026 David Michael Indraputra

"""Which artifact stores a run wrote to, and which folder each one tracks."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path

from pydantic import Field

from ..foundations.contracts import StrictModel
from .artifacts import ArtifactStore, WrittenStore

STORES_DECLARED_EVENT = "artifacts.stores-declared"


class ArtifactStoreLocation(StrictModel):
    store: str = Field(min_length=1)
    files_root: str = Field(min_length=1)
    writes: int = Field(ge=1)
    head: str | None = None
    own_writes: list[tuple[int, int]] | None = None

    def own_sequences(self) -> set[int] | None:
        """The run's own writes, or None for a declaration that did not say which they were."""

        if self.own_writes is None:
            return None
        return {
            number
            for first, last in self.own_writes
            for number in range(first, min(last, self.writes) + 1)
        }


def written_store_locations(
    run_root: Path, written: Mapping[Path, WrittenStore]
) -> list[ArtifactStoreLocation]:
    root = run_root.resolve()
    found = []
    for directory, entry in sorted(written.items(), key=lambda item: item[0]):
        hashes = ArtifactStore(directory, read_only=True).log_hashes()
        if not hashes:
            continue
        found.append(
            ArtifactStoreLocation(
                store=directory.relative_to(root).as_posix()
                if directory.is_relative_to(root)
                else str(directory),
                files_root=str(entry.files_root),
                writes=len(hashes),
                head=hashes[-1],
                own_writes=_ranges(entry.sequences),
            )
        )
    return found


def _ranges(numbers: Iterable[int]) -> list[tuple[int, int]]:
    found: list[tuple[int, int]] = []
    for number in sorted(set(numbers)):
        if found and number == found[-1][1] + 1:
            found[-1] = (found[-1][0], number)
        else:
            found.append((number, number))
    return found
