import pytest

from nailong_agent_sdk.tools.path_patterns import path_matches


@pytest.mark.parametrize(
    ("path", "pattern", "expected"),
    [
        ("src/a.v", "src/*", True),
        ("src/deep/secret/a.v", "src/*", False),
        ("src/deep/secret/a.v", "src/**", True),
        ("src", "src/**", False),
        ("a.v", "**", True),
        ("src/a.v", "src/**/a.v", True),
        ("src/x/y/a.v", "src/**/a.v", True),
        ("src/x/y/b.v", "src/**/a.v", False),
        ("src/x/a.v", "**/x/**", True),
        ("src/x", "**/x/**", False),
        ("a.v", "?.v", True),
        ("x/a.v", "*.v", False),
        ("src/a.v", "src", False),
        ("src", "src/*", False),
    ],
)
def test_only_a_double_star_crosses_folders(path, pattern, expected):
    assert path_matches(path, pattern) is expected
