"""Several model services by name, and changing the settings file without spoiling it."""

from __future__ import annotations

import tomllib

import pytest

from nailong_cli.config import (
    ConfigError,
    load_config,
    project_config_path,
    user_config_path,
)
from nailong_cli.model_commands import fetch_offers
from nailong_cli.settings_file import change, edited
from tests.conftest import run_cli

SERVICES = """\
service = "router"
model = "big:free"
fallback_models = ["local:llama3:8b"]

[parameters]
reasoning_effort = "low"

[services.router]
base_url = "openrouter"
api_key_env = "ROUTER_KEY"

[services.local]
base_url = "ollama"

[services.direct]
provider = "anthropic"
api_key_env = "DIRECT_KEY"
"""


@pytest.fixture
def own(home, project):
    project_config_path(project).unlink(missing_ok=True)
    path = user_config_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(SERVICES, encoding="utf-8")
    return path


def test_a_model_is_named_with_its_service_and_may_hold_colons_itself(own, project, home):
    config = load_config(project, home=home)
    assert (config.provider, config.base_url, config.model) == (
        "openai-compatible",
        "openrouter",
        "big:free",
    )
    local = config.with_model("local:llama3:8b")
    assert (local.base_url, local.api_key_env, local.model) == ("ollama", "", "llama3:8b")
    assert local.model_ref == "local:llama3:8b" and local.parameters == config.parameters
    direct = config.with_model("direct:claude")
    assert (direct.provider, direct.base_url, direct.parameters) == ("anthropic", None, {})
    assert config.with_model("other:free").base_url == "openrouter"


def test_a_flag_can_name_another_service(own, project, home):
    config = load_config(project, home=home, overrides={"model": "direct:claude"})
    assert (config.provider, config.api_key_env) == ("anthropic", "DIRECT_KEY")


def test_a_service_that_is_not_there_is_named_in_the_error(own, project, home):
    own.write_text(SERVICES.replace('service = "router"', 'service = "gone"'), encoding="utf-8")
    with pytest.raises(ConfigError, match='service "gone" is not among'):
        load_config(project, home=home)


def test_each_agent_uses_the_service_of_its_model(own, project, home):
    own.write_text(
        SERVICES + '[agents.reader]\ndescription = "Reads"\ninstructions = "Read."\n'
        'model = "local:llama3"\n',
        encoding="utf-8",
    )
    asked = []

    def factory(config, environ):
        from nailong_agent_sdk.starter import ModelSetup

        asked.append((config.base_url, config.model))
        return ModelSetup(object(), "scripted", config.model)

    run_cli(project, home, ["-p", "hello"], build=factory)
    assert ("openrouter", "big:free") in asked and ("ollama", "llama3") in asked


def test_a_project_cannot_send_the_key_of_the_person_elsewhere(own, project, home):
    path = project_config_path(project)
    path.write_text('base_url = "https://elsewhere.example/v1"\nmodel = "x"\n', encoding="utf-8")
    config = load_config(project, home=home)
    assert (config.base_url, config.model) == ("openrouter", "big:free")
    assert {"base_url", "model"} <= set(config.ignored_project_keys)

    path.write_text('model = "local:llama3"\n', encoding="utf-8")
    assert load_config(project, home=home).base_url == "ollama"


def test_a_project_that_is_trusted_may(own, project, home):
    from nailong_cli import project_trust

    path = project_config_path(project)
    path.write_text('base_url = "https://lab.example/v1"\nmodel = "x"\n', encoding="utf-8")
    shared = project_trust.shared_part(tomllib.loads(path.read_text(encoding="utf-8")))
    assert "lab.example" in project_trust.describe(shared)[0]
    project_trust.trust(home, path, shared)
    own.write_text('provider = "openai-compatible"\nbase_url = "openrouter"\nmodel = "y"\n')
    assert load_config(project, home=home).base_url == "https://lab.example/v1"


WRITTEN = '''\
# mine
model = "a"   # the one I like
instructions = """
model = "not a setting"
[not.a.table]
"""
add_dirs = [
    "C:/one",
]

[prices."a/b"]
input_per_million = 1
# keep me

[[rules]]
action = "deny"
tool = "run_command"
pattern = "rm *"

[[hooks]]
event = "pre_tool"
command = "check"
'''


def test_an_edit_leaves_the_rest_of_the_file_alone():
    new = edited(
        WRITTEN,
        values={"model": "b", "web": True, "add_dirs": None},
        tables={("prices", "a/b"): None, ("services", "x"): {"base_url": "ollama"}},
        rules=[{"action": "ask", "tool": "run_command", "pattern": "git push*"}],
    )
    found = tomllib.loads(new)
    assert found["model"] == "b" and found["web"] is True and "add_dirs" not in found
    assert found["services"] == {"x": {"base_url": "ollama"}} and "prices" not in found
    assert [rule["pattern"] for rule in found["rules"]] == ["git push*"]
    assert found["hooks"][0]["command"] == "check"
    assert found["instructions"] == tomllib.loads(WRITTEN)["instructions"]
    assert new.startswith("# mine\n")


def test_a_file_that_cannot_be_edited_safely_is_not_touched(tmp_path):
    path = tmp_path / "config.toml"
    text = 'services = { x = { base_url = "ollama" } }\n'
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="by hand"):
        change(path, tables={("services", "x"): {"base_url": "vllm"}})
    assert path.read_text(encoding="utf-8") == text


def test_values_keep_their_characters(tmp_path):
    path = tmp_path / "new" / "config.toml"
    odd = 'quote " slash \\ tab \t line \n é 😀 \x7f'
    change(path, values={"instructions": odd, "max_budget_usd": 1.5})
    assert tomllib.loads(path.read_text(encoding="utf-8"))["instructions"] == odd


def test_the_price_comes_with_the_list_where_the_service_says_it(monkeypatch):
    import io
    import json

    listed = [
        {"id": "a", "pricing": {"prompt": "0.0000003", "completion": "0.0000012"}},
        {"id": "b", "pricing": {"prompt": "-1", "completion": "-1"}},
        {"id": "c"},
    ]
    body = json.dumps({"data": listed}).encode()
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: io.BytesIO(body))
    offers = fetch_offers("https://x.example/models", {})
    assert offers["a"] == {
        "input_per_million": 0.3,
        "cached_input_per_million": 0.3,
        "output_per_million": 1.2,
    }
    assert offers["b"] is None and offers["c"] is None


def test_hooks_are_replaced_and_the_rest_stays(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '# mine\nmodel = "m"\n\n[[hooks]]\nevent = "pre_tool"\ncommand = "a"\n', "utf-8"
    )
    hooks = [{"event": "post_tool", "command": "b", "enabled": False}]
    change(path, hooks=hooks)
    text = path.read_text("utf-8")
    assert text.startswith("# mine\n")
    assert tomllib.loads(text) == {"model": "m", "hooks": hooks}
    change(path, hooks=[])
    assert "hooks" not in tomllib.loads(path.read_text("utf-8"))
