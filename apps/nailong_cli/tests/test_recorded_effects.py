import json

from nailong_agent_sdk.tools.artifacts import DELETED_KIND, ArtifactStore

from nailong_cli.apply_patch import patch_tool
from nailong_cli.config import (
    load_config,
    project_config_path,
    user_config_path,
)
from nailong_cli.factory import authorization_policy
from tests.test_config import BASE, write


def test_a_patch_records_its_writes_and_its_deletions(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()
    (project / "old.txt").write_text("gone\n", encoding="utf-8")
    apply = patch_tool(project, record_writes=workspace)
    patch = (
        "*** Begin Patch\n*** Add File: new.txt\n+hello\n*** Delete File: old.txt\n*** End Patch"
    )
    import asyncio

    assert asyncio.run(apply.run({"patch": patch})).status == "succeeded"
    store = ArtifactStore(workspace, read_only=True)
    [added] = store.history("new.txt")
    [removed] = store.history("old.txt")
    assert added.kind == "file" and added.manifest["tool"] == "apply_patch"
    assert removed.kind == DELETED_KIND
    assert not (project / ".agent-artifacts").exists()


def test_the_authorization_policy_setting_is_user_only_and_loaded_from_its_file(home, project):
    policy_file = home / "policy.json"
    policy_file.write_text(
        json.dumps(
            {
                "policy_id": "mine",
                "version": "1",
                "rules": [{"id": "sdc", "required": "H", "when": {"path": "*.sdc"}}],
                "default_required": "D",
            }
        ),
        encoding="utf-8",
    )
    write(user_config_path(home), BASE + f"authorization_policy = {json.dumps(str(policy_file))}\n")
    config = load_config(project, home=home)
    loaded = authorization_policy(config)
    assert loaded is not None and loaded.policy_id == "mine"
    write(project_config_path(project), 'authorization_policy = "elsewhere.json"\n')
    assert load_config(project, home=home).authorization_policy == str(policy_file)


def test_no_setting_means_no_policy(home, project):
    write(user_config_path(home), BASE)
    assert authorization_policy(load_config(project, home=home)) is None
