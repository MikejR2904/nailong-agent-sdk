import importlib.util
import shutil

import pytest

from tests.support.paths import REPO_ROOT

PARTS = (
    "pyproject.toml",
    "CHANGELOG.md",
    "apps/nailong_cli/pyproject.toml",
    "apps/nailong_cli/nailong_cli/__init__.py",
)


@pytest.fixture
def check():
    path = REPO_ROOT / ".github" / "scripts" / "check_release.py"
    spec = importlib.util.spec_from_file_location("check_release", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def copy(tmp_path):
    for part in PARTS:
        target = tmp_path / part
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / part, target)
    return tmp_path


def change(root, part, old, new):
    text = (root / part).read_text("utf-8")
    assert old in text
    (root / part).write_text(text.replace(old, new, 1), "utf-8")


def heading(root):
    lines = (root / "CHANGELOG.md").read_text("utf-8").splitlines()
    return next(line for line in lines if line.startswith("## "))


def sdk_version(root):
    return heading(root).split()[1]


def test_the_repository_names_one_version(check):
    assert check.problems() == []


def test_a_dated_version_with_its_tag_passes(check, copy):
    version = sdk_version(copy)
    change(copy, "CHANGELOG.md", heading(copy), f"## {version} - 2027-01-31")
    assert check.problems(copy, f"v{version}") == []


def test_another_tag_is_refused(check, copy):
    version = sdk_version(copy)
    change(copy, "CHANGELOG.md", heading(copy), f"## {version} - 2027-01-31")
    assert check.problems(copy, "v9.9.9") == [f"the tag is v9.9.9, the version is {version}"]


def test_a_tag_without_a_date_in_the_changelog_is_refused(check, copy):
    version = sdk_version(copy)
    change(copy, "CHANGELOG.md", heading(copy), f"## {version} - not released")
    found = check.problems(copy, f"v{version}")
    assert found == [f"CHANGELOG.md: {version} has no date yet, it says 'not released'"]


def test_an_app_with_another_version_is_named(check, copy):
    version = sdk_version(copy)
    source = "apps/nailong_cli/nailong_cli/__init__.py"
    change(copy, source, f'__version__ = "{version}"', '__version__ = "8.0.0"')
    assert check.problems(copy) == [f"the CLI is 8.0.0, the SDK is {version}"]


def test_an_app_that_asks_for_another_sdk_is_named(check, copy):
    part = "apps/nailong_cli/pyproject.toml"
    change(copy, part, f"nailong-agent-sdk>={sdk_version(copy)},", "nailong-agent-sdk>=7.0.0,")
    (found,) = check.problems(copy)
    assert "nailong-agent-sdk>=7.0.0" in found


def test_a_changelog_without_the_version_is_named(check, copy):
    version = sdk_version(copy)
    change(copy, "CHANGELOG.md", heading(copy), "## Unreleased")
    assert check.problems(copy) == [f"CHANGELOG.md has no section '## {version} - DATE'"]
