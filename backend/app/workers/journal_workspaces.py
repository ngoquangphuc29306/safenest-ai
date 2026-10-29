"""Private, explicitly owned scratch. Recovery proves inactivity using OS locks.

The journal survives byte cleanup until the external execution fence is acknowledged.
An unavailable database therefore leaves a recoverable empty workspace, never a false ACK.
No age/retention policy, PID guesses, global temp scanning or foreign path deletion.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from uuid import UUID, uuid4

from app.workers.workspaces import FileLock, _plain_directory, _root_lock

KINDS = {"upload", "execution"}
CONTROL = {"manifest.json", "parent.lock", "child.lock"}


@lru_cache(maxsize=128)
def _windows_private_root(root: str):
    # Read ACL only. Never repair permissions on an existing directory silently.
    # Constant script + environment path: no shell interpolation of configured paths.
    script = """$ErrorActionPreference='Stop';
    $allowed=@([System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value,'S-1-5-18','S-1-5-32-544');
    $acl=Get-Acl -LiteralPath $env:SAFENEST_ACL_PATH;
    if($acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value -notin $allowed) { exit 1 };
    $allowed += 'S-1-3-4'; # OWNER RIGHTS, restricted to the already verified object owner.
    $rules=$acl.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier]);
    foreach($rule in $rules) { if($rule.AccessControlType -eq 'Allow' -and $rule.IdentityReference.Value -notin $allowed) { exit 1 } }; exit 0"""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        env={**os.environ, "SAFENEST_ACL_PATH": root},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise RuntimeError(
            "Workspace root ACL must allow only the service identity, SYSTEM and administrators"
        )


def _check_private(root: Path):
    if os.name == "nt":
        _windows_private_root(str(root.resolve()))
    elif root.stat().st_mode & 0o077 or root.stat().st_uid != os.getuid():
        raise RuntimeError("Workspace root must be owner-only")


def journal_root(kind: str) -> Path:
    if kind not in KINDS:
        raise ValueError("Invalid workspace kind")
    name = f"safenest-{kind}-workspaces"
    configured = os.getenv(f"{kind.upper()}_WORKSPACE_ROOT", "")
    if configured:
        root = Path(configured)
        if not root.is_absolute() or root.name != name:
            raise ValueError("A dedicated absolute workspace root is required")
        return root
    base = (
        Path(os.environ["AI_WORKSPACE_ROOT"]).parent
        if os.getenv("AI_WORKSPACE_ROOT")
        else Path(tempfile.gettempdir())
    )
    return base / name


def _write(path: Path, value: dict):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file)
        file.flush()
        os.fsync(file.fileno())


def _host(root: Path) -> str:
    path = root / ".host"
    if not path.exists():
        with path.open("x", encoding="ascii") as file:
            file.write(str(uuid4()))
            file.flush()
            os.fsync(file.fileno())
    if path.is_symlink() or path.is_junction():
        raise ValueError("Invalid workspace host marker")
    return str(UUID(path.read_text(encoding="ascii")))


def _read(path: Path, kind: str, host: str) -> dict:
    _plain_directory(path)
    for name in CONTROL:
        control = path / name
        if control.is_symlink() or control.is_junction() or not control.is_file():
            raise ValueError("Invalid workspace control file")
    manifest = path / "manifest.json"
    if manifest.is_symlink() or manifest.stat().st_size > 2048:
        raise ValueError("Invalid journal")
    state = json.loads(manifest.read_text(encoding="utf-8"))
    if (
        set(state) != {"version", "kind", "host_id", "workspace_id", "identity"}
        or type(state["version"]) is not int
        or state["version"] != 1
        or state["kind"] != kind
        or state["host_id"] != host
        or state["workspace_id"] != str(UUID(path.name))
    ):
        raise ValueError("Unrecognized journal")
    identity = state["identity"]
    expected = (
        {"job_id", "contract_id", "lease_token"}
        if kind == "execution"
        else {"upload_id", "owner_id", "resource_id"}
    )
    if not isinstance(identity, dict) or set(identity) != expected:
        raise ValueError("Invalid journal identity")
    for value in identity.values():
        if value is not None and (not isinstance(value, str) or str(UUID(value)) != value):
            raise ValueError("Invalid journal identifier")
    if kind == "execution" and any(v is None for v in identity.values()):
        raise ValueError("Missing execution identity")
    if kind == "upload" and identity["upload_id"] is None:
        raise ValueError("Missing upload identity")
    return state


def _clear_bytes(path: Path):
    # Validate the whole tree first; never traverse a reparse point, even in an owned root.
    for child in path.rglob("*"):
        if child.is_symlink() or child.is_junction():
            raise RuntimeError("Unexpected link in managed workspace")
    for child in path.iterdir():
        if child.name in CONTROL:
            if not child.is_file():
                raise RuntimeError("Invalid journal control file")
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


class JournalWorkspace:
    def __init__(self, kind: str, identity: dict, *, acknowledge=None):
        self.kind = kind
        self.root = journal_root(kind)
        self.id = uuid4()
        self.path = self.root / self.id.hex
        self.identity = identity
        self.acknowledge = acknowledge
        self.lock = None

    def __enter__(self):
        # mkdir(0700) uses a user/SYSTEM/admin-only DACL on supported Windows Python
        # and owner-only permissions on POSIX. Operators must protect parent directories.
        with _root_lock(self.root):
            _check_private(self.root)
            self.host_id = _host(self.root)
            self.path.mkdir(mode=0o700)
            for name in ("parent.lock", "child.lock"):
                (self.path / name).write_bytes(b"0")
            self.lock = FileLock(self.path / "parent.lock")
            try:
                _write(
                    self.path / "manifest.json",
                    {
                        "version": 1,
                        "kind": self.kind,
                        "host_id": self.host_id,
                        "workspace_id": str(self.id),
                        "identity": self.identity,
                    },
                )
            except BaseException:
                self.lock.close()
                raise
        return self

    def __exit__(self, *args):
        try:
            with _root_lock(self.root):
                _read(self.path, self.kind, self.host_id)
                with FileLock(self.path / "child.lock"):
                    _clear_bytes(self.path)
                    if self.acknowledge is not None:
                        self.acknowledge()
                self.lock.close()
                shutil.rmtree(self.path)
        finally:
            self.lock.close()


def upload_workspace(
    upload_id: UUID, owner_id: UUID | None = None, resource_id: UUID | None = None
):
    return JournalWorkspace(
        "upload",
        {
            "upload_id": str(upload_id),
            "owner_id": str(owner_id) if owner_id else None,
            "resource_id": str(resource_id) if resource_id else None,
        },
    )


def recover_journals(kind: str, *, apply: bool = False, acknowledge=None) -> dict[str, int]:
    root = journal_root(kind)
    counts = {"eligible": 0, "removed": 0, "active": 0, "unrecognized": 0, "failed": 0}
    if not root.exists():
        return counts
    with _root_lock(root):
        _check_private(root)
        host = _host(root)
        for path in root.iterdir():
            if path.name in {".host", ".recovery.lock"}:
                continue
            try:
                if not re.fullmatch("[0-9a-f]{32}", path.name):
                    raise ValueError("Foreign workspace")
                state = _read(path, kind, host)
            except (OSError, ValueError, TypeError):
                counts["unrecognized"] += 1
                continue
            try:
                with FileLock(path / "parent.lock"), FileLock(path / "child.lock"):
                    counts["eligible"] += 1
                    if apply:
                        try:
                            _clear_bytes(path)
                            if kind == "execution":
                                if acknowledge is None:
                                    raise RuntimeError(
                                        "Execution release requires database acknowledgement"
                                    )
                                acknowledge(state)
                        except Exception:
                            raise RuntimeError(
                                "Workspace cleanup or acknowledgement failed"
                            ) from None
                if apply:
                    try:
                        shutil.rmtree(path)
                    except OSError:
                        raise RuntimeError("Workspace directory removal incomplete") from None
                    counts["removed"] += 1
            except OSError:
                counts["active"] += 1
            except Exception:
                counts["failed"] += 1
    return counts
