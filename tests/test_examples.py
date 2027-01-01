import importlib.util
import subprocess
import sys

import pytest

from tests.support.paths import REPO_ROOT

EXAMPLES = REPO_ROOT / "examples"
NEEDS = {"framework_interoperability": ("langchain_core", "langgraph", "opentelemetry")}


@pytest.mark.parametrize("name", sorted(path.stem for path in EXAMPLES.glob("*.py")))
def test_an_example_runs_without_a_key(name, tmp_path):
    missing = [part for part in NEEDS.get(name, ()) if importlib.util.find_spec(part) is None]
    if missing:
        pytest.skip(f"{name} needs {', '.join(missing)}")
    done = subprocess.run(
        [sys.executable, str(EXAMPLES / f"{name}.py")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=180,
    )
    assert done.returncode == 0, done.stderr[-2000:]


def test_the_list_of_examples_is_complete():
    listed = (EXAMPLES / "README.md").read_text("utf-8")
    scripts = [path.name for path in EXAMPLES.glob("*.py")]
    assert [name for name in scripts if f"({name})" not in listed] == []
