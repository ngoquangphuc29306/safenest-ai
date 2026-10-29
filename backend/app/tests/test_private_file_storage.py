from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.integrations.supabase.private_files import PrivateFileStorage


@pytest.mark.parametrize(
    "bucket",
    [
        SimpleNamespace(id="proofs", public=True),
        SimpleNamespace(id="proofs", public=None),
        SimpleNamespace(id="different", public=False),
        SimpleNamespace(id="proofs"),
    ],
)
def test_private_bucket_must_be_explicit_and_matching(monkeypatch, bucket):
    sdk = SimpleNamespace(storage=SimpleNamespace(get_bucket=lambda name: bucket))
    monkeypatch.setattr("app.integrations.supabase.private_files.get_supabase_client", lambda: sdk)
    with pytest.raises((ValueError, AttributeError)):
        PrivateFileStorage("proofs").ensure_private()


def test_private_storage_only_uses_single_exact_path_and_checks_size(monkeypatch):
    target = MagicMock()
    target.download.return_value = b"[DEMO]"
    sdk = SimpleNamespace(
        storage=SimpleNamespace(
            from_=lambda name: target,
            get_bucket=lambda name: SimpleNamespace(id=name, public=False),
        )
    )
    monkeypatch.setattr("app.integrations.supabase.private_files.get_supabase_client", lambda: sdk)
    storage = PrivateFileStorage("proofs")
    storage.ensure_private()
    storage.remove("owner/case/file/source.png")
    target.remove.assert_called_once_with(["owner/case/file/source.png"])
    assert storage.download("owner/case/file/source.png", 6) == b"[DEMO]"
    with pytest.raises(ValueError):
        storage.download("owner/case/file/source.png", 7)
