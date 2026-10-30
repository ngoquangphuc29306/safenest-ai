"""Crash-recoverable local AI scratch, with OS locks instead of PID/age guesses.

The root lock serializes child startup and cleanup. Parent and child each hold a
separate lock for their actual lifetime. Recovery requires BOTH locks to be free.
It never follows arbitrary names, symlinks/junctions, or unrecognized manifests.
Deployment must place the OS temp directory on a private, access-controlled disk.
"""

import contextlib
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from uuid import UUID, uuid4

from app.workers.workspace_security import _check_private

if os.name == "nt":
    import msvcrt
else:
    import fcntl


def default_root() -> Path:
    configured = os.getenv("AI_WORKSPACE_ROOT", "")
    if configured:
        path = Path(configured)
        if not path.is_absolute() or path.name != "safenest-ai-workspaces":
            raise ValueError(
                "AI_WORKSPACE_ROOT requires an absolute dedicated safenest-ai-workspaces directory"
            )
        return path
    return Path(tempfile.gettempdir()) / "safenest-ai-workspaces"


def _plain_directory(path: Path):
    if path.is_symlink() or path.is_junction() or not path.is_dir():
        raise RuntimeError("Invalid managed workspace directory")


class FileLock:
    def __init__(self, path: Path, *, blocking: bool = False):
        if path.is_symlink() or path.is_junction():
            raise RuntimeError("Invalid workspace lock")
        self.file = path.open("r+b")
        try:
            if os.name == "nt":
                self.file.seek(0)
                msvcrt.locking(
                    self.file.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1
                )
            else:
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BaseException:
            self.file.close()
            raise

    def close(self):
        if not self.file.closed:
            try:
                if os.name == "nt":
                    self.file.seek(0)
                    msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            finally:
                self.file.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


@contextlib.contextmanager
def _root_lock(root: Path):
    if root.is_symlink() or root.is_junction():
        raise RuntimeError("Invalid workspace root")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_private(root)  # Before even creating/opening a lock in an existing root.
    lock = root / ".recovery.lock"
    if lock.is_symlink() or lock.is_junction():
        raise RuntimeError("Invalid root lock")
    with lock.open("ab") as file:
        if file.tell() == 0:
            file.write(b"0")
    with FileLock(lock, blocking=True):
        _check_private(root)  # Permissions may have changed while waiting.
        yield


def _validate_tree(path: Path):
    """Inspect before traversal/removal; never follow a symlink or junction."""
    _check_private(path)
    for child in path.iterdir():
        if child.is_symlink() or child.is_junction():
            raise RuntimeError("Unexpected link in managed workspace")
        if child.is_dir():
            _validate_tree(child)
        elif not child.is_file():
            raise RuntimeError("Unexpected workspace file type")


class ManagedAIWorkspace:
    def __init__(
        self,
        root: Path | None = None,
        *,
        contract_id: UUID | None = None,
        review_id: UUID | None = None,
    ):
        self.root = Path(root) if root is not None else default_root()
        self.path = self.root / uuid4().hex
        self.parent_lock = None
        self.contract_id = contract_id
        self.review_id = review_id

    def __enter__(self) -> Path:
        with _root_lock(self.root):
            self.path.mkdir(mode=0o700)
            _check_private(self.path)
            for name in ("parent.lock", "child.lock"):
                (self.path / name).write_bytes(b"0")
            self.parent_lock = FileLock(self.path / "parent.lock")
            try:
                with (self.path / "manifest.json").open("w", encoding="utf-8") as file:
                    json.dump(
                        {
                            "version": 2,
                            "created_at": time.time(),
                            "contract_id": str(self.contract_id) if self.contract_id else None,
                            "review_id": str(self.review_id) if self.review_id else None,
                        },
                        file,
                    )
                    file.flush()
                    os.fsync(file.fileno())
            except BaseException:
                self.parent_lock.close()
                raise
        return self.path.resolve()

    def __exit__(self, *args):
        # Caller has joined the child before leaving. Keep the root lock through removal
        # so an orphan's delayed startup cannot race file handles closing on Windows.
        try:
            with _root_lock(self.root):
                _check_private(self.path)
                with FileLock(self.path / "child.lock"):
                    _check_private(self.root)
                    _validate_tree(self.path)
                if self.parent_lock:
                    self.parent_lock.close()
                _check_private(self.root)
                _validate_tree(self.path)
                shutil.rmtree(self.path)
        finally:
            if self.parent_lock:
                self.parent_lock.close()


@contextlib.contextmanager
def child_workspace(directory: str):
    path = Path(directory)
    if not re.fullmatch("[0-9a-f]{32}", path.name):
        raise RuntimeError("Invalid managed workspace")
    with _root_lock(path.parent):
        _check_private(path)
        lock = FileLock(path / "child.lock")
        try:
            _check_private(path)
        except BaseException:
            lock.close()
            raise
    try:
        yield path
    finally:
        lock.close()


def recover_workspaces(
    *,
    root: Path | None = None,
    min_age_seconds: float = 7200,
    apply: bool = False,
    contract_id: UUID | None = None,
) -> dict[str, int]:
    """Default dry run. Only known, stale, inactive workspace directories are eligible."""
    if min_age_seconds < 0:
        raise ValueError("Invalid recovery age")
    root = Path(root) if root is not None else default_root()
    counts = {"eligible": 0, "removed": 0, "active_or_recent": 0, "unrecognized": 0}
    if root.is_symlink() or root.is_junction():
        raise RuntimeError("Invalid workspace root")
    if not root.exists():
        return counts
    with _root_lock(root):
        for path in root.iterdir():
            if path.name == ".recovery.lock":
                continue
            if (
                not re.fullmatch("[0-9a-f]{32}", path.name)
                or path.is_symlink()
                or path.is_junction()
                or not path.is_dir()
            ):
                counts["unrecognized"] += 1
                continue
            try:
                _check_private(path)
                manifest = path / "manifest.json"
                if manifest.is_symlink() or manifest.stat().st_size > 1024:
                    raise ValueError
                state = json.loads(manifest.read_text(encoding="utf-8"))
                if (
                    set(state) != {"version", "created_at", "contract_id", "review_id"}
                    or type(state["version"]) is not int
                    or state["version"] != 2
                    or type(state["created_at"]) not in (float, int)
                    or not 0 < state["created_at"] <= time.time()
                ):
                    raise ValueError
                for name in ("contract_id", "review_id"):
                    if state[name] is not None and (
                        not isinstance(state[name], str) or str(UUID(state[name])) != state[name]
                    ):
                        raise ValueError
            except (OSError, ValueError, TypeError):
                counts["unrecognized"] += 1
                continue
            if contract_id is not None:
                if state["contract_id"] is None:
                    counts["unrecognized"] += 1
                    continue
                if state["contract_id"] != str(contract_id):
                    continue
            if time.time() - state["created_at"] < min_age_seconds:
                counts["active_or_recent"] += 1
                continue
            try:
                with FileLock(path / "parent.lock"), FileLock(path / "child.lock"):
                    _check_private(root)
                    _validate_tree(path)
                    counts["eligible"] += 1
                # Root lock is still held. Neither a child startup nor normal parent
                # cleanup can begin between lock release and removal.
                if apply:
                    _check_private(root)
                    _validate_tree(path)
                    shutil.rmtree(path)
                    counts["removed"] += 1
            except OSError:
                counts["active_or_recent"] += 1
    return counts


def remove_contract_workspaces(contract_id: UUID):
    counts = recover_workspaces(contract_id=contract_id, min_age_seconds=0, apply=True)
    if counts["active_or_recent"] or counts["unrecognized"]:
        raise RuntimeError("Local private workspace cleanup is incomplete")
