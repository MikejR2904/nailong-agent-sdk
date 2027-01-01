import re
from pathlib import Path

import pytest

from nailong_cli.cli import parser
from nailong_cli.commands import COMMANDS
from nailong_cli.config import DEFAULTS, USER_ONLY

GUIDE = Path(__file__).resolve().parents[3] / "docs" / "cli-guide.md"


@pytest.fixture(scope="module")
def guide():
    return GUIDE.read_text("utf-8")


def test_every_command_is_in_the_guide(guide):
    missing = [name for name in COMMANDS if not re.search(rf"`/{re.escape(name)}\b", guide)]
    assert missing == []


def test_every_option_is_in_the_guide(guide):
    options = {
        option
        for action in parser()._actions
        for option in action.option_strings
        if option.startswith("--") and option != "--help"
    }
    assert sorted(option for option in options if option not in guide) == []


def test_every_setting_is_in_the_guide(guide):
    names = {*DEFAULTS, *USER_ONLY}
    assert sorted(name for name in names if not re.search(rf"\b{name}\b", guide)) == []
