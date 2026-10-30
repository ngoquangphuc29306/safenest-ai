"""Uncached owner/permission checks shared by workspace lifecycle and recovery.

Only inspect existing permissions; never repair an unsafe deployment directory.
Operators must also protect ancestors against replacement by untrusted identities.
"""

import os
import subprocess
from pathlib import Path


def _windows_private_root(root: str):
    # Read ACL only. Never repair permissions on an existing directory silently.
    # Constant script + environment path: no shell interpolation of configured paths.
    script = """$ErrorActionPreference='Stop';
    $allowed=@([System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value,'S-1-5-18','S-1-5-32-544');
    $acl=Get-Acl -LiteralPath $env:SAFENEST_ACL_PATH;
    $raw=[System.Security.AccessControl.RawSecurityDescriptor]::new($acl.GetSecurityDescriptorBinaryForm(),0);
    if($null -eq $raw.DiscretionaryAcl) { exit 1 }; # NULL DACL grants everyone access.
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
    if root.is_symlink() or root.is_junction() or not root.is_dir():
        raise RuntimeError("Invalid private workspace directory")
    if os.name == "nt":
        _windows_private_root(str(root.resolve()))
    else:
        state = root.stat(follow_symlinks=False)
        if state.st_mode & 0o077 or state.st_uid != os.getuid():
            raise RuntimeError("Workspace root must be owner-only")
