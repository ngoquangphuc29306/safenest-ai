"""Offline checks for the explicitly ordered private-image live runner."""

from types import SimpleNamespace

from PIL import Image

from scripts import run_multipage_ai_engine_e2e as runner


def test_preflight_binds_explicit_order_and_hashes_without_services(tmp_path, monkeypatch):
    Image.new("RGB", (64, 64), "red").save(tmp_path / "first.jpg")
    Image.new("RGB", (64, 64), "blue").save(tmp_path / "second.jpg")
    monkeypatch.setattr(runner, "FIXTURES", tmp_path)
    monkeypatch.setattr(runner, "ORDERED_IMAGES", ((1, "second.jpg"), (2, "first.jpg")))
    monkeypatch.setattr(runner, "load_approved_namespace",
                        lambda: SimpleNamespace(namespace_id="offline", model_id="gemini-embedding-2"))

    batch, preparation = runner.prepare()

    assert [page.page_number for page in batch.pages] == [1, 2]
    assert [page.source_path.name for page in batch.pages] == ["second.jpg", "first.jpg"]
    assert all(page.expected_sha256 == runner._sha256(page.source_path) for page in batch.pages)
    assert preparation["live_requests"] == 0
    assert preparation["limits"]["gemini_requests"] == 38
