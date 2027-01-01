import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.support.paths import REPO_ROOT

ONLINE = "https://github.com/MikejR2904/nailong-agent-sdk/blob/master/"
SHOWN_ON_PYPI = ("README.md", "apps/nailong_cli/README.md")
OTHER_PROJECTS = ("apps/sg_job_agent/", "benchmarks/", "example_runs/", "tests/")


def pages():
    if shutil.which("git") is None or not (REPO_ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    listed = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-co", "--exclude-standard", "-z", "*.md"],
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return [
        name
        for name in listed.split("\0")
        if name
        and not name.startswith(OTHER_PROJECTS)
        and "builtin_" not in name
        and (REPO_ROOT / name).is_file()
    ]


def prose(path):
    return re.sub(r"```.*?```", "", path.read_text("utf-8"), flags=re.DOTALL)


def anchors(path):
    titles = re.findall(r"^#+ (.+)$", prose(path), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", title.lower()).strip().replace(" ", "-") for title in titles}


def broken_links(page: Path) -> list[str]:
    broken = []
    for link in re.findall(r"\]\(([^)\s]+)\)", prose(page)):
        if link.startswith(ONLINE):
            target, _, anchor = link.removeprefix(ONLINE).partition("#")
            found = REPO_ROOT / target
        elif link.startswith(("http:", "https:", "mailto:")):
            continue
        else:
            target, _, anchor = link.partition("#")
            found = page.parent / target if target else page
        if not found.exists():
            broken.append(link)
        elif anchor and found.suffix == ".md" and anchor not in anchors(found):
            broken.append(link)
    return broken


def test_every_link_in_the_documentation_leads_somewhere():
    wrong = {name: broken_links(REPO_ROOT / name) for name in pages()}
    assert {name: links for name, links in wrong.items() if links} == {}


@pytest.mark.parametrize("name", SHOWN_ON_PYPI)
def test_a_package_page_has_no_link_that_works_only_in_the_repository(name):
    links = re.findall(r"\]\(([^)\s]+)\)", prose(REPO_ROOT / name))
    assert [link for link in links if not link.startswith(("https:", "#"))] == []


def test_the_index_names_every_guide():
    index = (REPO_ROOT / "docs" / "README.md").read_text("utf-8")
    guides = {path.name for path in (REPO_ROOT / "docs").glob("*.md")} - {"README.md"}
    assert sorted(name for name in guides if f"({name})" not in index) == []


@pytest.mark.parametrize("folder", ["history", "research"])
def test_the_index_of_a_folder_names_every_page(folder):
    index = (REPO_ROOT / "docs" / folder / "README.md").read_text("utf-8")
    listed = {path.name for path in (REPO_ROOT / "docs" / folder).glob("*.md")} - {"README.md"}
    assert sorted(name for name in listed if f"({name})" not in index) == []
