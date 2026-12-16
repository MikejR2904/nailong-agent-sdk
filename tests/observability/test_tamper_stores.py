import sys

import pytest

pytest.importorskip("cryptography")

from tests.support.paths import REPO_ROOT

BENCHMARK = str(REPO_ROOT / "benchmarks" / "trust")
if BENCHMARK not in sys.path:
    sys.path.insert(0, BENCHMARK)

import tamper_stores as battery  # noqa: E402


@pytest.fixture(scope="module")
def rows():
    return {(cell[0], cell[1]): battery.run_cell(*cell) for cell in battery.CELLS}


def test_an_untouched_run_raises_no_alarm(rows):
    row = rows[("none", "untouched")]
    assert not row["store_alone_detected"] and not row["profile_detected"]


def test_the_profile_catches_every_mutation_of_every_store(rows):
    missed = [key for key, row in rows.items() if key[0] != "none" and not row["profile_detected"]]
    assert missed == []


def test_a_competent_edit_passes_the_store_alone_and_not_the_profile(rows):
    for key in (
        ("metrics", "reseal-chain"),
        ("metrics", "delete-tail"),
        ("metrics", "delete-all"),
        ("artifact-log", "truncate-tail"),
        ("tool-results", "edit-result"),
    ):
        assert not rows[key]["store_alone_detected"] and rows[key]["profile_detected"], key
