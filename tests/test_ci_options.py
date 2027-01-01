import pytest

from tests.support.ci_options import part_of


def test_the_parts_together_are_all_files_and_none_twice():
    files = [f"tests/test_{number}.py" for number in range(11)] * 2
    parts = [part_of(files, f"{number}/3") for number in (1, 2, 3)]
    assert sum(len(part) for part in parts) == 11 and set().union(*parts) == set(files)


def test_a_part_that_does_not_exist_is_refused():
    with pytest.raises(ValueError, match="must be 1 to 3"):
        part_of([], "4/3")
