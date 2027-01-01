import pytest

from tests.support.ci_options import do_not_wait_for_the_disk, keep_part
from tests.support.processes import run_python

do_not_wait_for_the_disk()


def pytest_collection_modifyitems(config, items):
    keep_part(config, items)


@pytest.fixture(autouse=True)
def git_discovery_ceiling(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))


@pytest.fixture(autouse=True)
def anchor_home(monkeypatch, tmp_path_factory):
    monkeypatch.setenv("NAILONG_ANCHOR_HOME", str(tmp_path_factory.mktemp("anchor-home")))


@pytest.fixture
def run_py():
    return run_python
