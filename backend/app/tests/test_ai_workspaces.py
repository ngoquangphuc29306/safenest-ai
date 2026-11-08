"""Real local process/OS lock checks, synthetic bytes only; no SDK/provider calls."""

import json
import multiprocessing
import time
from pathlib import Path
from uuid import uuid4

import pytest

from app.integrations.ai.adapter import AnalysisContext
from app.workers.bounded_ai import BoundedAdapter
from app.workers.workspaces import (
    ManagedAIWorkspace,
    child_workspace,
    default_root,
    recover_workspaces,
)


def test_service_owned_root_is_configurable_and_is_shared_by_recovery(monkeypatch, tmp_path):
    root = tmp_path / "safenest-ai-workspaces"
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(root))
    assert default_root() == root
    with ManagedAIWorkspace() as directory:
        assert directory.parent == root.resolve()
        assert recover_workspaces(min_age_seconds=0, apply=True)["removed"] == 0
    assert not directory.exists()


@pytest.mark.parametrize("value", ["relative/safenest-ai-workspaces", "/", "relative", ""])
def test_configured_root_rejects_ambiguous_or_broad_paths(monkeypatch, value):
    if not value:
        monkeypatch.delenv("AI_WORKSPACE_ROOT", raising=False)
        assert default_root().name == "safenest-ai-workspaces"
    else:
        monkeypatch.setenv("AI_WORKSPACE_ROOT", value)
        with pytest.raises(ValueError):
            default_root()


def test_normal_workspace_removed_and_active_never_eligible(tmp_path):
    root = tmp_path / "scratch"
    with ManagedAIWorkspace(root) as directory:
        (directory / "private.txt").write_text("[DEMO]", encoding="utf-8")
        result = recover_workspaces(root=root, min_age_seconds=0, apply=True)
        assert result["removed"] == 0 and result["active_or_recent"] == 1
        assert (directory / "private.txt").exists()
    assert not directory.exists()


def stale_workspace(root):
    root.mkdir(mode=0o700, exist_ok=True)
    path = root / uuid4().hex
    path.mkdir(mode=0o700)
    (path / "manifest.json").write_text(
        json.dumps(
            {
                "version": 2,
                "created_at": time.time() - 10000,
                "contract_id": None,
                "review_id": None,
            }
        ),
        encoding="utf-8",
    )
    for name in ("parent.lock", "child.lock"):
        (path / name).write_bytes(b"0")
    (path / "source.txt").write_text("[DEMO]", encoding="utf-8")
    return path


def test_recovery_dry_run_stale_unlocked_only_and_idempotent(tmp_path):
    root = tmp_path / "scratch"
    path = stale_workspace(root)
    unknown = root / "unrelated"
    unknown.mkdir()
    (unknown / "keep.txt").write_text("[DEMO]", encoding="utf-8")
    assert recover_workspaces(root=root)["eligible"] == 1
    assert path.exists()
    result = recover_workspaces(root=root, apply=True)
    assert result["removed"] == 1 and result["unrecognized"] == 1
    assert not path.exists() and (unknown / "keep.txt").exists()
    assert recover_workspaces(root=root, apply=True)["removed"] == 0


def test_active_child_lock_prevents_recovery_even_when_parent_is_absent(tmp_path):
    root = tmp_path / "scratch"
    path = stale_workspace(root)
    with child_workspace(str(path)):
        result = recover_workspaces(root=root, min_age_seconds=0, apply=True)
        assert result["removed"] == 0 and path.exists()
    assert recover_workspaces(root=root, min_age_seconds=0, apply=True)["removed"] == 1


def test_unrecognized_manifest_never_deleted(tmp_path):
    root = tmp_path / "scratch"
    path = stale_workspace(root)
    (path / "manifest.json").write_text("{}", encoding="utf-8")
    assert recover_workspaces(root=root, min_age_seconds=0, apply=True)["unrecognized"] == 1
    assert path.exists()


def test_contract_scoped_recovery_does_not_touch_other_contracts(tmp_path):
    root = tmp_path / "scratch"
    target = uuid4()
    other = uuid4()
    matching = stale_workspace(root)
    unrelated = stale_workspace(root)
    for path, identifier in ((matching, target), (unrelated, other)):
        state = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        state.update(contract_id=str(identifier), review_id=str(uuid4()))
        (path / "manifest.json").write_text(json.dumps(state), encoding="utf-8")
    result = recover_workspaces(root=root, contract_id=target, min_age_seconds=0, apply=True)
    assert result["removed"] == 1 and not matching.exists() and unrelated.exists()


class OrphanProbeAdapter:
    def __init__(self, sender):
        self.sender = sender

    def analyze(self, context, *, regeneration=False):
        (Path(context.work_dir) / "source.txt").write_text("[DEMO]", encoding="utf-8")
        self.sender.send(context.work_dir)
        multiprocessing.Event().wait()  # Parent watchdog must stop this orphan, not a cooperative timeout.


def parent_runner(root, sender):
    context = AnalysisContext(uuid4(), uuid4(), "demo", b"[DEMO]", "image/jpeg", 60)
    BoundedAdapter(OrphanProbeAdapter(sender), workspace_root=Path(root)).analyze(context)


def test_parent_crash_stops_child_and_recovery_removes_leftover(tmp_path):
    root = tmp_path / "scratch"
    mp = multiprocessing.get_context("spawn")
    receiver, sender = mp.Pipe(duplex=False)
    parent = mp.Process(target=parent_runner, args=(str(root), sender))
    parent.start()
    sender.close()
    try:
        assert receiver.poll(20), "Local spawn did not start"
        path = Path(receiver.recv())
        assert path.is_relative_to(root) and (path / "source.txt").exists()
        parent.terminate()
        parent.join(10)
        assert not parent.is_alive()
        # EOF proves every sender handle closed, including the orphan adapter child.
        assert receiver.poll(20), "Orphan watchdog did not close child connection"
        with pytest.raises(EOFError):
            receiver.recv()
        assert recover_workspaces(root=root, min_age_seconds=0, apply=True)["removed"] == 1
        assert not path.exists()
    finally:
        if parent.is_alive():
            parent.kill()
            parent.join(10)
        receiver.close()
