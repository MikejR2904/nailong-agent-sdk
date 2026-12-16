import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.tools.artifacts import ArtifactStore  # noqa: E402
from tests.agent import test_delegation_evidence as delegation  # noqa: E402


def workspace(services):
    return services.run_root / "workspaces" / "t1"


def deliverables(evidence, services):
    return delegation.verify(evidence, services)["deliverables"]


def test_files_that_match_their_last_recorded_write_pass(tmp_path):
    evidence, services = delegation.governed(tmp_path)
    found = deliverables(evidence, services)
    assert found.ok and "1 file(s) on disk match the last write recorded" in found.detail


def test_a_file_edited_after_the_run_is_found_by_name_with_both_digests(tmp_path):
    evidence, services = delegation.governed(tmp_path)
    target = workspace(services) / "out" / "a.txt"
    target.write_text("edited afterwards", encoding="utf-8")
    found = deliverables(evidence, services)
    assert not found.ok
    assert '"out/a.txt" on disk hashes to' in found.detail
    assert "its last recorded write (write 1) hashed to" in found.detail


def test_a_file_removed_after_the_run_is_found(tmp_path):
    evidence, services = delegation.governed(tmp_path)
    (workspace(services) / "out" / "a.txt").unlink()
    found = deliverables(evidence, services)
    assert (
        not found.ok
        and '"out/a.txt" was last written at write 1 and is not on disk' in found.detail
    )


def test_a_run_that_wrote_nothing_has_nothing_to_compare(tmp_path):
    store = ArtifactStore(tmp_path)
    assert store.verify_on_disk() == []


def test_the_store_reports_each_kind_of_difference(tmp_path):
    store = ArtifactStore(tmp_path)
    store.write_text("kept.txt", "kept", kind="draft")
    store.write_text("changed.txt", "before", kind="draft")
    store.write_text("gone.txt", "was here", kind="draft")
    store.write_text("deleted.txt", "bye", kind="draft")
    store.record_deletion("deleted.txt")
    (tmp_path / "changed.txt").write_text("after", encoding="utf-8")
    (tmp_path / "gone.txt").unlink()
    (tmp_path / "deleted.txt").write_text("back again", encoding="utf-8")
    found = {item.relative_path: item for item in store.verify_on_disk()}
    assert set(found) == {"changed.txt", "gone.txt", "deleted.txt"}
    assert found["changed.txt"].problem == "changed"
    assert found["changed.txt"].found_sha256 != found["changed.txt"].recorded_sha256
    assert found["gone.txt"].problem == "missing"
    assert found["deleted.txt"].problem == "present-after-deletion"


def test_a_later_write_replaces_the_one_a_file_is_compared_with(tmp_path):
    store = ArtifactStore(tmp_path)
    store.write_text("a.txt", "one", kind="draft")
    store.write_text("a.txt", "two", kind="draft")
    assert store.verify_on_disk() == []
    (tmp_path / "a.txt").write_text("one", encoding="utf-8")
    (found,) = store.verify_on_disk()
    assert found.problem == "changed" and "write 2" in found.detail
