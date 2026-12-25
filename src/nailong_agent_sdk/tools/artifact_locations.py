# Copyright (c) 2026 David Michael Indraputra

"""Which artifact stores a run wrote to, and which folder each one tracks."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from pydantic import Field

from ..foundations.contracts import StrictModel
from .artifacts import ArtifactStore

STORES_DECLARED_EVENT = "artifacts.stores-declared"


class ArtifactStoreLocation(StrictModel):
    store: str = Field(min_length=1)
    files_root: str = Field(min_length=1)
    writes: int = Field(ge=1)
    head: str | None = None


def written_store_locations(
    run_root: Path, written: Mapping[Path, Path]
) -> list[ArtifactStoreLocation]:
    root = run_root.resolve()
    found = []
    for directory, files_root in sorted(written.items()):
        hashes = ArtifactStore(directory, read_only=True).log_hashes()
        if not hashes:
            continue
        found.append(
            ArtifactStoreLocation(
                store=directory.relative_to(root).as_posix()
                if directory.is_relative_to(root)
                else str(directory),
                files_root=str(files_root),
                writes=len(hashes),
                head=hashes[-1],
            )
        )
    return found
