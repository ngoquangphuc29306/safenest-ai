"""Cloud-5.4A: the container image must name its workspace roots the way the backend demands.

The Cloud-5.3 image used /srv/data/ai, /srv/data/upload and /srv/data/execution. The backend refuses those names
(AI_WORKSPACE_ROOT must end in ``safenest-ai-workspaces``), so the worker in that image stopped at startup
(phase=workspace_recovery) and restarted forever while the API still answered /health. These tests read ``backend/Dockerfile`` and
feed its ENV values to the backend's own validators, so a rename on either side fails here instead of on Render.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

import pytest

from app.workers.journal_workspaces import journal_root
from app.workers.workspaces import default_root

DOCKERFILE = Path(__file__).resolve().parents[2] / "Dockerfile"
ROOT_VARIABLES = ("AI_WORKSPACE_ROOT", "UPLOAD_WORKSPACE_ROOT", "EXECUTION_WORKSPACE_ROOT")


def logical_lines(text: str) -> list[str]:
    """Dockerfile lines with backslash continuations joined and comments dropped."""
    joined = re.sub(r"\\\r?\n", " ", text)
    return [line.strip() for line in joined.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def image_env(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in logical_lines(text):
        if line.split(None, 1)[0].upper() == "ENV":
            values.update(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)=(\S+)", line))
    return values


def created_directories(text: str) -> set[str]:
    created: set[str] = set()
    for line in logical_lines(text):
        for command in re.findall(r"mkdir\s+-p\s+([^&;]+)", line):
            created.update(command.split())
    return created


@pytest.fixture(scope="module")
def dockerfile() -> str:
    return DOCKERFILE.read_text(encoding="utf-8")


def test_the_image_roots_pass_the_backends_own_name_checks(dockerfile, tmp_path, monkeypatch):
    env = image_env(dockerfile)
    assert all(name in env for name in ROOT_VARIABLES), "the image must set every workspace root explicitly"
    # Only the final directory NAME is enforced by the backend; use an absolute parent that exists on any OS.
    for name in ROOT_VARIABLES:
        monkeypatch.setenv(name, str(tmp_path / PurePosixPath(env[name]).name))
    assert default_root().name == "safenest-ai-workspaces"
    assert journal_root("upload").name == "safenest-upload-workspaces"
    assert journal_root("execution").name == "safenest-execution-workspaces"


def test_the_layout_used_by_the_cloud_5_3_image_is_refused(tmp_path, monkeypatch):
    """Documents the backend rule that the old image broke."""
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(tmp_path / "ai"))
    with pytest.raises(ValueError):
        default_root()
    monkeypatch.setenv("UPLOAD_WORKSPACE_ROOT", str(tmp_path / "upload"))
    with pytest.raises(ValueError):
        journal_root("upload")


def test_every_root_is_created_in_the_image_under_one_private_parent(dockerfile):
    env = image_env(dockerfile)
    roots = [env[name] for name in ROOT_VARIABLES]
    assert set(roots) <= created_directories(dockerfile)
    assert len({str(PurePosixPath(root).parent) for root in roots} | {str(PurePosixPath(env["TMPDIR"]).parent)}) == 1
    assert env["TMPDIR"] in created_directories(dockerfile)
    text = " ".join(logical_lines(dockerfile))
    assert "chmod -R 700 /srv/data" in text and "chown -R safenest:safenest" in text


def test_the_container_runs_as_a_non_root_user_and_starts_the_supervisor(dockerfile):
    lines = logical_lines(dockerfile)
    users = [line.split(None, 1)[1] for line in lines if line.split(None, 1)[0].upper() == "USER"]
    assert users and users[-1] not in {"root", "0"}
    assert lines[-1] == 'CMD ["bash", "deploy/start.sh"]'
    assert (DOCKERFILE.parent / "deploy" / "start.sh").is_file()


def test_no_secret_is_baked_into_the_image_environment(dockerfile):
    assert not [name for name in image_env(dockerfile) if re.search(r"KEY|SECRET|TOKEN|PASSWORD", name, re.IGNORECASE)]
