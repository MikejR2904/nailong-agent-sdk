"""Checks that both packages, the changelog and the tag name the same version.

Run it without an argument at any time, or with the tag (``v0.1.0``) before publishing."""

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def problems(root: Path = ROOT, tag: str | None = None) -> list[str]:
    sdk = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    app = root / "apps" / "nailong_cli"
    source = (app / "nailong_cli" / "__init__.py").read_text("utf-8")
    cli = re.search(r'^__version__ = "([^"]+)"$', source, re.MULTILINE)
    found = []
    if cli is None or cli.group(1) != sdk:
        found.append(f"the CLI is {cli and cli.group(1)}, the SDK is {sdk}")
    needs = tomllib.loads((app / "pyproject.toml").read_text("utf-8"))["project"]["dependencies"]
    if not any(item.startswith(f"nailong-agent-sdk>={sdk},") for item in needs):
        found.append(f"the CLI does not need nailong-agent-sdk>={sdk}: {needs[0]}")
    log = (root / "CHANGELOG.md").read_text("utf-8")
    dated = re.search(rf"^## {re.escape(sdk)} - (.+)$", log, re.MULTILINE)
    if dated is None:
        found.append(f"CHANGELOG.md has no section '## {sdk} - DATE'")
    if tag is not None:
        if tag != f"v{sdk}":
            found.append(f"the tag is {tag}, the version is {sdk}")
        if dated and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", dated.group(1)):
            found.append(f"CHANGELOG.md: {sdk} has no date yet, it says {dated.group(1)!r}")
    return found


if __name__ == "__main__":
    wrong = problems(tag=sys.argv[1] if len(sys.argv) > 1 else None)
    print("\n".join(wrong) or "the versions agree")
    sys.exit(bool(wrong))
