from __future__ import annotations

import json
import tomllib

import pytest

from nailong_cli.config import KNOWN, TABLES, load_config, project_config_path, user_config_path
from nailong_cli.custom_tools import OFF, state_of, switch_off
from nailong_cli.places import move_user_directory, user_directory
from nailong_cli.settings import SETTINGS, value_of
from nailong_cli.setup import run_setup
from tests.conftest import make_console, run_cli, write_user_config

BASE = '# mine\nprovider = "anthropic"\nmodel = "m"\napi_key_env = "TEST_KEY"\n'
WRITTEN_IN_THE_FILE = {"rules", "formatters", "diagnostics", "lsp"}


@pytest.fixture
def mine(project, home):
    write_user_config(home, BASE)
    project_config_path(project).write_text("", encoding="utf-8")
    return user_config_path(home)


def read(path):
    return tomllib.loads(path.read_text(encoding="utf-8"))


def shell(project, home, *words):
    code, out, err, _ = run_cli(project, home, ["config", *words])
    return code, out, err


def test_every_setting_can_be_changed_or_is_a_table_of_the_file():
    assert set(SETTINGS) == set(KNOWN) - set(TABLES) - WRITTEN_IN_THE_FILE


def test_a_setting_is_saved_and_the_rest_of_the_file_stays(project, home, mine):
    code, out, _ = shell(project, home, "set", "max_steps", "40")
    assert code == 0 and "max_steps = 40" in out
    assert mine.read_text(encoding="utf-8").startswith("# mine\n")
    assert read(mine) == {**tomllib.loads(BASE), "max_steps": 40}


def test_a_setting_can_be_saved_for_the_project_only(project, home, mine):
    shell(project, home, "set", "--project", "web", "on")
    assert read(project_config_path(project)) == {"web": True} and "web" not in read(mine)
    _, out, _ = shell(project, home, "get", "web")
    assert "on" in out and "project" in out


def test_unset_takes_a_setting_out_again(project, home, mine):
    shell(project, home, "set", "notify", "on")
    shell(project, home, "unset", "notify")
    assert read(mine) == tomllib.loads(BASE)


def test_a_value_that_is_not_valid_is_not_saved(project, home, mine):
    for words, why in (
        (("max_steps", "0"), "at least 1"),
        (("max_steps", "many"), "a number"),
        (("permission_mode", "yolo"), "one of"),
        (("web", "maybe"), "on or off"),
        (("fallback_models", "m"), "already the model"),
        (("max_stepz", "3"), "no setting"),
        (("hooks", "x"), "/hooks"),
    ):
        code, _, err = shell(project, home, "set", *words)
        assert code == 64 and why in err, (words, err)
    assert mine.read_text(encoding="utf-8") == BASE


def test_what_only_the_person_may_set_is_refused_for_a_project(project, home, mine):
    code, _, err = shell(project, home, "set", "--project", "offline", "off")
    assert code == 64 and "not by a project" in err
    assert read(project_config_path(project)) == {}


def test_a_project_that_sets_the_same_is_named(project, home, mine):
    project_config_path(project).write_text("max_steps = 7\n", encoding="utf-8")
    _, out, _ = shell(project, home, "set", "max_steps", "40")
    assert "In this project it stays 7" in out


def test_a_project_setting_that_would_send_the_key_elsewhere_is_said_to_be_unused(
    project, home, mine
):
    _, out, _ = shell(project, home, "set", "--project", "base_url", "http://elsewhere/v1")
    assert "not used" in out


def test_settings_can_be_given_one_by_one_before_there_is_a_model(project, home):
    project_config_path(project).unlink()
    _, out, _ = shell(project, home, "set", "base_url", "ollama")
    assert "Still needed" in out
    shell(project, home, "set", "provider", "openai-compatible")
    code, out, _ = shell(project, home, "set", "model", "llama3:8b")
    assert code == 0 and "Still needed" not in out
    assert load_config(project, home=home).model == "llama3:8b"


def test_a_change_inside_a_session_counts_at_once(project, home, mine):
    lines = "/config set permission_mode plan\n/mode\n/config set model other\n/model\n/exit\n"
    _, out, err, _ = run_cli(project, home, [], lines=lines, interactive=True)
    assert "* plan" in out and "other (anthropic)" in out, err
    assert read(mine)["permission_mode"] == "plan" and read(mine)["model"] == "other"


def test_a_change_that_needs_a_start_says_so(project, home, mine):
    _, out, _, _ = run_cli(project, home, [], lines="/config set sandbox none\n/exit\n")
    assert "next start" in out


def test_the_menu_picks_a_setting_a_value_and_where_to_save_it(project, home, mine):
    common = [name for name, known in SETTINGS.items() if known.common]
    row, done = common.index("web") + 1, len(common) + 3
    lines = f"/config\n{row}\n1\n2\n{done}\n/exit\n"
    _, out, err, _ = run_cli(project, home, [], lines=lines, interactive=True)
    assert "It is in use now" in out, err
    assert read(project_config_path(project)) == {"web": True}


def test_values_are_read_as_what_the_setting_holds():
    assert value_of("max_budget_usd", "2.5") == 2.5
    assert value_of("ssh_hosts", "a, b") == ["a", "b"]
    assert value_of("ssh_hosts", '["a"]') == ["a"]
    assert value_of("task_review", "auto") == "auto" and value_of("task_review", "false") is False
    assert value_of("instructions", '"Be brief."') == "Be brief."


def test_setup_keeps_the_other_settings(home, fake_keyring):
    hook = '[[hooks]]\nevent = "turn_end"\ncommand = "x"\n'
    write_user_config(home, BASE + "max_steps = 9\n" + hook)
    console, _, _ = make_console("2\n1\nvendor/new\nkey\n", interactive=True)
    run_setup(console, home, {})
    data = read(user_config_path(home))
    assert data["model"] == "vendor/new" and data["base_url"] == "openrouter"
    assert data["max_steps"] == 9 and data["hooks"][0]["command"] == "x"


@pytest.fixture
def earlier(home):
    folder = home / ".config" / "nailong"
    (folder / "tools").mkdir(parents=True)
    (folder / "config.toml").write_text(BASE, encoding="utf-8")
    (folder / "tools" / "count.py").write_text("", encoding="utf-8")
    return folder


def test_the_earlier_folder_is_used_until_it_is_moved(project, home, earlier):
    (home / ".nailong").mkdir()
    assert user_directory(home) == earlier
    code, out, _ = shell(project, home, "move")
    assert code == 0 and str(home / ".nailong") in out and not earlier.exists()
    assert read(user_config_path(home))["model"] == "m"
    assert "nothing to move" in shell(project, home, "move")[1]


def test_a_tool_that_was_switched_off_stays_off_after_the_move(home, earlier):
    switch_off(home, earlier / "tools" / "count.py")
    moved = move_user_directory(home)
    assert state_of(home, "user", moved / "tools" / "count.py") == OFF
    assert list(json.loads((moved / "trusted-tools.json").read_text("utf-8"))) == [
        str((moved / "tools" / "count.py").resolve())
    ]


def test_nothing_is_moved_over_a_file_that_is_there(home, earlier):
    (home / ".nailong").mkdir()
    (home / ".nailong" / "config.toml").write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="already has config.toml"):
        move_user_directory(home)
    assert (earlier / "config.toml").read_text(encoding="utf-8") == BASE


def test_in_the_home_folder_the_one_file_is_the_persons_own(home):
    write_user_config(home, BASE + "offline = false\n")
    config = load_config(home, home=home)
    assert config.model == "m" and config.ignored_project_keys == ()
    code, _, err = shell(home, home, "set", "--project", "web", "on")
    assert code == 64 and "leave out --project" in err
