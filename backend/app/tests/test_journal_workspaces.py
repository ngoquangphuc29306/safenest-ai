"""Actual process exits, OS locks and private scratch; no network/database provider."""

import io
import json
import multiprocessing
import os
from uuid import uuid4

import pytest

from app.workers.journal_workspaces import (
    JournalWorkspace,
    journal_root,
    recover_journals,
    upload_workspace,
)


def _crash_service(root, kind, phase):
    from PIL import Image
    from starlette.datastructures import UploadFile

    from app.services.contracts import ContractService
    from app.services.private_files import PrivateFileUploader

    os.environ["UPLOAD_WORKSPACE_ROOT"] = root
    source = io.BytesIO()
    Image.new("RGB", (3, 3)).save(source, format="PNG")
    source.seek(0)
    actor, resource = uuid4(), uuid4()

    def reserve(**data):
        if phase == "reserve":
            os._exit(9)
        return {
            "file_id": data["p_file_id"],
            "owner_id": str(actor),
            "resource_id": str(resource),
            "original_filename": "[DEMO].png",
            "detected_content_type": "image/png",
            "size_bytes": data["p_size_bytes"],
            "storage_path": f"{actor}/{resource}/{data['p_file_id']}/source.png",
            "upload_status": "pending",
            "created_at": "2026-10-29T00:00:00Z",
        }

    class Storage:
        def ensure_private(self):
            pass

        def upload(self, *args):
            if phase == "storage":
                os._exit(9)

    class Repository:
        def reserve(self, data):
            if phase == "reserve":
                os._exit(9)

        def ready(self, *args):
            os._exit(9)

    upload = UploadFile(source, filename="[DEMO].png")
    if kind == "contract":
        ContractService(Repository(), Storage()).upload_contract(actor, upload)
    else:
        PrivateFileUploader(Storage(), max_bytes=5242880, allowed_types={"image/png"}).upload(
            actor, resource, upload, reserve=reserve, transition=lambda *args: os._exit(9)
        )


@pytest.mark.parametrize("kind", ["contract", "private_file"])
@pytest.mark.parametrize("phase", ["reserve", "storage", "ready"])
def test_actual_upload_service_crash_leaves_identifiable_recoverable_source(kind, phase):
    root = journal_root("upload")
    process = multiprocessing.get_context("spawn").Process(
        target=_crash_service, args=(str(root), kind, phase)
    )
    process.start()
    process.join(20)
    assert not process.is_alive() and process.exitcode == 9
    path = next(p for p in root.iterdir() if p.is_dir())
    state = json.loads((path / "manifest.json").read_text())
    assert all(state["identity"].values())
    assert (path / "source").read_bytes().startswith(b"\x89PNG")
    assert recover_journals("upload", apply=True)["removed"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("interruption", ["disconnect", "cancel"])
async def test_multipart_interruption_removes_managed_spool(interruption):
    import asyncio

    from starlette.requests import Request

    from app.core.errors import ApiError
    from app.integrations.contract_multipart import read_contract_form

    calls = 0

    async def receive():
        nonlocal calls
        calls += 1
        if calls == 1:
            return {
                "type": "http.request",
                "body": b'--demo\r\nContent-Disposition: form-data; name="file"; filename="demo.png"\r\n\r\n'
                + b"x" * (1024 * 1024 + 1),
                "more_body": True,
            }
        if interruption == "cancel":
            raise asyncio.CancelledError()
        return {"type": "http.disconnect"}

    request = Request(
        {"type": "http", "headers": [(b"content-type", b"multipart/form-data; boundary=demo")]},
        receive,
    )
    with pytest.raises(asyncio.CancelledError if interruption == "cancel" else ApiError):
        await read_contract_form(request)
    assert not any(p.is_dir() for p in journal_root("upload").iterdir())


@pytest.mark.asyncio
async def test_multipart_spool_is_inside_private_journal_until_form_close():
    from starlette.requests import Request

    from app.integrations.contract_multipart import read_contract_form

    async def receive():
        return {
            "type": "http.request",
            "body": b'--demo\r\nContent-Disposition: form-data; name="file"; filename="demo.png"\r\n\r\n'
            + b"x" * (1024 * 1024 + 1)
            + b"\r\n--demo--\r\n",
            "more_body": False,
        }

    request = Request(
        {"type": "http", "headers": [(b"content-type", b"multipart/form-data; boundary=demo")]},
        receive,
    )
    form = await read_contract_form(request)
    path = form.workspace.path
    assert form["file"].file._rolled
    if os.name == "nt":
        from pathlib import Path

        assert Path(form["file"].file.name).parent == path
    assert recover_journals("upload", apply=True)["active"] == 1
    await form.close()
    await form.close()
    assert not path.exists()


def _crash(root, kind, stage):
    os.environ[f"{kind.upper()}_WORKSPACE_ROOT"] = root
    identity = {"job_id": str(uuid4()), "contract_id": str(uuid4()), "lease_token": str(uuid4())}
    manager = JournalWorkspace(kind, identity) if kind == "execution" else upload_workspace(uuid4())
    with manager as workspace:
        if stage != "before_source":
            (workspace.path / "source").write_bytes(b"[DEMO] synthetic private source")
        if stage == "after_cleanup":

            def stop():
                os._exit(7)

            workspace.acknowledge = stop
        else:
            os._exit(7)


@pytest.mark.parametrize("kind", ["upload", "execution"])
@pytest.mark.parametrize("stage", ["before_source", "during_source", "after_cleanup"])
def test_real_process_crash_recovery_is_idempotent(kind, stage):
    root = journal_root(kind)
    process = multiprocessing.get_context("spawn").Process(
        target=_crash, args=(str(root), kind, stage)
    )
    process.start()
    process.join(15)
    assert not process.is_alive() and process.exitcode == 7
    assert recover_journals(kind)["eligible"] == 1
    entries = []

    def acknowledge(state):
        path = root / state["workspace_id"].replace("-", "")
        assert not (path / "source").exists()
        entries.append(state)

    assert recover_journals(kind, apply=True, acknowledge=acknowledge)["removed"] == 1
    assert len(entries) == (1 if kind == "execution" else 0)
    assert recover_journals(kind, apply=True, acknowledge=acknowledge)["eligible"] == 0


def test_active_workspace_is_never_recovered():
    with upload_workspace(uuid4()) as workspace:
        (workspace.path / "source").write_bytes(b"[DEMO]")
        counts = recover_journals("upload", apply=True)
        assert counts["active"] == 1 and counts["removed"] == 0
        assert (workspace.path / "source").exists()
    assert not workspace.path.exists()


def test_database_ack_failure_leaves_cleaned_journal_for_restart():
    identity = {"job_id": str(uuid4()), "contract_id": str(uuid4()), "lease_token": str(uuid4())}

    def unavailable():
        raise RuntimeError("Database unavailable")

    workspace = JournalWorkspace("execution", identity, acknowledge=unavailable)
    with pytest.raises(RuntimeError, match="unavailable"):
        with workspace:
            (workspace.path / "source").write_bytes(b"[DEMO]")
    assert workspace.path.exists() and not (workspace.path / "source").exists()
    assert recover_journals("execution", apply=True)["failed"] == 1
    assert workspace.path.exists()
    assert recover_journals("execution", apply=True, acknowledge=lambda state: None)["removed"] == 1


@pytest.mark.parametrize("damage", ["journal", "foreign", "host"])
def test_unrecognized_workspace_is_retained(damage):
    process = multiprocessing.get_context("spawn").Process(
        target=_crash, args=(str(journal_root("upload")), "upload", "during_source")
    )
    process.start()
    process.join(15)
    assert process.exitcode == 7
    path = next(p for p in journal_root("upload").iterdir() if p.is_dir())
    if damage == "journal":
        (path / "manifest.json").write_text("{}", encoding="utf8")
    elif damage == "foreign":
        path = path.rename(path.parent / "unrelated")
    else:
        state = json.loads((path / "manifest.json").read_text())
        state["host_id"] = str(uuid4())
        (path / "manifest.json").write_text(json.dumps(state))
    assert recover_journals("upload", apply=True)["unrecognized"] == 1
    assert (path / "source").exists()


def test_filesystem_cleanup_failure_never_acknowledges(monkeypatch):
    identity = {"job_id": str(uuid4()), "contract_id": str(uuid4()), "lease_token": str(uuid4())}
    acknowledged = []
    workspace = JournalWorkspace(
        "execution", identity, acknowledge=lambda: acknowledged.append(True)
    )

    def fail(path):
        raise OSError("Filesystem unavailable")

    with pytest.raises(OSError):
        with workspace:
            (workspace.path / "source").write_bytes(b"[DEMO]")
            monkeypatch.setattr("app.workers.journal_workspaces._clear_bytes", fail)
    assert not acknowledged and (workspace.path / "source").exists()


def test_parent_root_configuration_is_not_arbitrary(monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_WORKSPACE_ROOT", str(tmp_path))
    with pytest.raises(ValueError):
        upload_workspace(uuid4())
