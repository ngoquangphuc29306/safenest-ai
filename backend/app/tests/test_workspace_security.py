"""Permission changes on disposable synthetic directories only; no provider/database."""

import os
import subprocess
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest

from app.workers import journal_workspaces as journals
from app.workers import workspace_security as security
from app.workers.workspaces import ManagedAIWorkspace, child_workspace, recover_workspaces


def share(path, enabled):
    if os.name == "nt":
        args = ["icacls.exe", str(path), "/grant", "*S-1-1-0:(OI)(CI)R"] if enabled else [
            "icacls.exe", str(path), "/remove:g", "*S-1-1-0"
        ]
        result = subprocess.run(args, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        assert result.returncode == 0, "Could not change disposable fixture permissions"
    else:
        path.chmod(0o755 if enabled else 0o700)


def test_ai_recovery_rejects_shared_root_before_scanning(tmp_path):
    root = tmp_path / "safenest-ai-workspaces"
    root.mkdir(mode=0o700)
    share(root, True)
    try:
        with patch.object(type(root), "iterdir", side_effect=AssertionError("Must not scan")):
            with pytest.raises(RuntimeError, match="owner-only|ACL"):
                recover_workspaces(root=root, min_age_seconds=0, apply=True)
    finally:
        share(root, False)


def test_ai_cleanup_rechecks_root_permissions_after_creation(tmp_path):
    manager = ManagedAIWorkspace(tmp_path / "safenest-ai-workspaces")
    path = manager.__enter__()
    source = path / "source"
    source.write_bytes(b"[DEMO]")
    share(manager.root, True)
    try:
        with pytest.raises(RuntimeError, match="owner-only|ACL"):
            manager.__exit__(None, None, None)
        assert source.read_bytes() == b"[DEMO]"
    finally:
        share(manager.root, False)
        if manager.parent_lock:
            manager.parent_lock.close()
    assert recover_workspaces(root=manager.root, min_age_seconds=0, apply=True)["removed"] == 1


@pytest.mark.parametrize("kind", ["upload", "execution"])
def test_journal_cleanup_rechecks_root_permissions_after_creation(kind):
    identity = {"job_id": str(uuid4()), "contract_id": str(uuid4()), "lease_token": str(uuid4())}
    acknowledged = []
    manager = journals.JournalWorkspace(kind, identity, acknowledge=lambda: acknowledged.append(True)) if kind == "execution" else journals.upload_workspace(uuid4())
    manager.__enter__()
    source = manager.path / "source"
    source.write_bytes(b"[DEMO]")
    share(manager.root, True)
    try:
        with pytest.raises(RuntimeError, match="owner-only|ACL"):
            manager.__exit__(None, None, None)
        assert source.read_bytes() == b"[DEMO]" and not acknowledged
    finally:
        share(manager.root, False)
        manager.lock.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows ACL helper")
def test_windows_acl_success_is_not_cached(tmp_path):
    with patch("subprocess.run", side_effect=[SimpleNamespace(returncode=0), SimpleNamespace(returncode=1)]) as probe:
        security._windows_private_root(str(tmp_path))
        with pytest.raises(RuntimeError, match="ACL"):
            security._windows_private_root(str(tmp_path))
    assert probe.call_count == 2


def test_child_startup_rechecks_workspace_permissions(tmp_path):
    manager = ManagedAIWorkspace(tmp_path / "safenest-ai-workspaces")
    path = manager.__enter__()
    share(path, True)
    try:
        with pytest.raises(RuntimeError, match="owner-only|ACL"):
            with child_workspace(str(path)):
                pytest.fail("Unsafe child must never start")
    finally:
        share(path, False)
        manager.__exit__(None, None, None)


def test_creation_refuses_existing_shared_root_without_repair_or_lock_write(tmp_path):
    root = tmp_path / "safenest-ai-workspaces"
    root.mkdir(mode=0o700)
    share(root, True)
    try:
        with pytest.raises(RuntimeError, match="owner-only|ACL"):
            ManagedAIWorkspace(root).__enter__()
        assert not (root / ".recovery.lock").exists()
        with pytest.raises(RuntimeError, match="owner-only|ACL"):
            security._check_private(root)  # It was not silently repaired.
    finally:
        share(root, False)


@pytest.mark.parametrize("kind", ["ai", "upload", "execution"])
def test_recovery_rechecks_permissions_of_each_inactive_workspace(kind, tmp_path):
    if kind == "ai":
        manager = ManagedAIWorkspace(tmp_path / "safenest-ai-workspaces")
        path = manager.__enter__()
        manager.parent_lock.close()  # Synthetic abandoned parent; no child exists.
    else:
        identity = {"job_id": str(uuid4()), "contract_id": str(uuid4()), "lease_token": str(uuid4())}
        manager = journals.JournalWorkspace(kind, identity) if kind == "execution" else journals.upload_workspace(uuid4())
        manager.__enter__()
        path = manager.path
        manager.lock.close()
    source = path / "source"
    source.write_bytes(b"[DEMO]")
    share(path, True)
    try:
        with pytest.raises(RuntimeError, match="owner-only|ACL"):
            if kind == "ai":
                recover_workspaces(root=manager.root, min_age_seconds=0, apply=True)
            else:
                journals.recover_journals(kind, apply=True)
        assert source.read_bytes() == b"[DEMO]"
    finally:
        share(path, False)


def test_cleanup_never_follows_nested_directory_link(tmp_path):
    manager = ManagedAIWorkspace(tmp_path / "safenest-ai-workspaces")
    path = manager.__enter__()
    target = tmp_path / "foreign"
    target.mkdir(mode=0o700)
    (target / "keep").write_bytes(b"[DEMO]")
    link = path / "foreign-link"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)
    try:
        with pytest.raises(RuntimeError, match="Unexpected link"):
            manager.__exit__(None, None, None)
        assert (target / "keep").read_bytes() == b"[DEMO]" and path.exists()
    finally:
        if os.name == "nt":
            assert link.is_junction() and link.parent == path
            link.rmdir()
        else:
            link.unlink()
        manager.__exit__(None, None, None)


@pytest.mark.parametrize("mode,owner,safe", [(0o700,1000,True),(0o755,1000,False),(0o700,1001,False)])
def test_posix_mode_and_owner_are_both_required(monkeypatch, mode, owner, safe):
    from unittest.mock import Mock

    monkeypatch.setattr(security,"os",SimpleNamespace(name="posix",getuid=lambda:1000))
    path=Mock()
    path.is_symlink.return_value=False
    path.is_junction.return_value=False
    path.is_dir.return_value=True
    path.stat.return_value=SimpleNamespace(st_mode=mode,st_uid=owner)
    if safe:
        security._check_private(path)
    else:
        with pytest.raises(RuntimeError,match="owner-only"):
            security._check_private(path)
