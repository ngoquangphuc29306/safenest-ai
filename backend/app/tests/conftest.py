"""Keep private scratch isolated from ambient developer directories in every mocked test."""

import pytest


@pytest.fixture(autouse=True)
def private_journal_roots(monkeypatch, tmp_path):
    for kind in ("ai", "upload", "execution"):
        monkeypatch.setenv(
            f"{kind.upper()}_WORKSPACE_ROOT", str(tmp_path / f"safenest-{kind}-workspaces")
        )
