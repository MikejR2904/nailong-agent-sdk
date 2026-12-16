"""Wiki page sets that ship with the CLI, and the install of one into a project wiki."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from .wiki import Wiki

BUILTIN_WIKIS = Path(__file__).parent / "builtin_wiki"


def pack_names() -> list[str]:
    if not BUILTIN_WIKIS.is_dir():
        return []
    return sorted(item.name for item in BUILTIN_WIKIS.iterdir() if item.is_dir())


def pack_pages(pack: str) -> dict[str, str]:
    root = BUILTIN_WIKIS / pack
    if pack not in pack_names():
        raise ValueError(f'There is no built-in wiki pack "{pack}"; packs: {pack_names()}.')
    return {
        path.relative_to(root).with_suffix("").as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*.md"))
    }


def pack_version(pages: dict[str, str]) -> str:
    digest = hashlib.sha256()
    for name in sorted(pages):
        digest.update(name.encode("utf-8"))
        digest.update(pages[name].strip().encode("utf-8"))
    return digest.hexdigest()[:12]


def install_pack(wiki: Wiki, pack: str) -> dict[str, Any]:
    pages = pack_pages(pack)
    version = pack_version(pages)
    result: dict[str, Any] = wiki.install(pages, pack, version=version)
    result["pack"] = pack
    result["version"] = version
    result["pages"] = len(pages)
    return result
