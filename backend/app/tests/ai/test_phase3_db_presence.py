"""The Article 328 presence check: one read-only exact_lookup, judged strictly, fakes only (no network)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.repositories.legal_vectors import LegalVectorStoreError
from scripts import phase3_db_presence as presence

EXPECTED = {"chunk_id": "a1" * 32, "document_id": "91/2015/QH13", "source_sha256": "e2" * 32,
            "scope_id": "main", "article_number": "328"}
NS = SimpleNamespace(namespace_id="ns-1", output_dimensionality=768)
MANIFEST = Path(r"E:\project\safenest-ai\backend\.tmp-legal-ingestion\full-run-manifest.json")


def row(**changes):
    base = {"chunk_id": EXPECTED["chunk_id"], "document_id": EXPECTED["document_id"], "scope_id": "main",
            "payload": {"chunk": {"chunk_id": EXPECTED["chunk_id"], "document_id": EXPECTED["document_id"],
                                  "source_sha256": EXPECTED["source_sha256"], "article_number": "328",
                                  "source_text": "SECRET TEXT"}}}
    chunk_changes = changes.pop("chunk", {})
    base.update(changes)
    base["payload"]["chunk"].update(chunk_changes)
    return base


class FakeRepo:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def exact_lookup(self, *args):
        self.calls.append(args)
        if self.error:
            raise self.error
        return self.result

    def search(self, *_a):          # must never be reachable
        raise AssertionError("search is not part of this check")

    def stage(self, *_a):
        raise AssertionError("write")


def test_the_expected_chunk_alone_is_present_verified():
    out = presence.run_lookup(FakeRepo([row()]), NS, EXPECTED)
    assert out["status"] == presence.PRESENT and out["rows"] == 1 and out["other_rows"] == 0
    assert out["found"] == {"chunk_id": EXPECTED["chunk_id"], "document_id": "91/2015/QH13", "scope_id": "main",
                            "article_number": "328", "source_sha256": EXPECTED["source_sha256"]}
    assert out["exact_lookup_calls"] == 1 and out["elapsed_ms"] is not None
    assert "SECRET TEXT" not in json.dumps(out)                         # no chunk text in the output


def test_no_row_is_not_found_and_says_what_that_does_and_does_not_prove():
    out = presence.run_lookup(FakeRepo([]), NS, EXPECTED)
    assert out["status"] == presence.NOT_FOUND and out["rows"] == 0


@pytest.mark.parametrize("changes", [
    {"chunk_id": "b2" * 32}, {"document_id": "27/2023/QH15"}, {"scope_id": "other"},
    {"chunk": {"source_sha256": "00" * 32}}, {"chunk": {"article_number": "329"}},
    {"chunk": {"chunk_id": "b2" * 32}},
])
def test_any_row_that_is_not_exactly_the_expected_chunk_is_never_a_success(changes):
    out = presence.run_lookup(FakeRepo([row(**changes)]), NS, EXPECTED)
    assert out["status"] == presence.INCONCLUSIVE and out["reason"].startswith("rows_returned")


def test_extra_rows_next_to_the_expected_chunk_are_not_a_clean_success():
    out = presence.run_lookup(FakeRepo([row(), row(chunk_id="c3" * 32, chunk={"chunk_id": "c3" * 32})]), NS, EXPECTED)
    assert out["status"] == presence.INCONCLUSIVE and out["other_rows"] == 1


@pytest.mark.parametrize("bad", [None, {"a": 1}, [{"chunk_id": "x"}], ["x"]])
def test_malformed_responses_are_inconclusive(bad):
    assert presence.run_lookup(FakeRepo(bad), NS, EXPECTED)["status"] == presence.INCONCLUSIVE


@pytest.mark.parametrize("error", [LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED"), TimeoutError("secret detail"),
                                   ValueError("secret detail")])
def test_errors_are_inconclusive_with_a_safe_reason_and_one_call_only(error):
    repo = FakeRepo(error=error)
    out = presence.run_lookup(repo, NS, EXPECTED)
    assert out["status"] == presence.INCONCLUSIVE and "secret detail" not in json.dumps(out)
    assert len(repo.calls) == 1                                          # no retry, no second attempt


def test_the_call_is_exactly_the_approved_lookup_and_nothing_else():
    repo = FakeRepo([row()])
    presence.run_lookup(repo, NS, EXPECTED)
    assert repo.calls == [(NS, "91/2015/QH13", "328", None, None, presence.LOOKUP_LIMIT)]
    assert presence.LOOKUP_LIMIT <= 40


def test_a_second_call_or_any_other_method_is_refused_before_it_reaches_the_repository():
    from scripts.phase3_live import LiveStop, ReadOnlyRepository

    guarded = ReadOnlyRepository(FakeRepo([row()]), max_calls=1)
    guarded.exact_lookup(NS, "91/2015/QH13", "328", None, None, 5)
    with pytest.raises(LiveStop):
        guarded.exact_lookup(NS, "91/2015/QH13", "328", None, None, 5)
    with pytest.raises(LiveStop):
        ReadOnlyRepository(FakeRepo([]), max_calls=1).stage(None)


@pytest.mark.skipif(not MANIFEST.exists(), reason="owner manifest not available")
def test_offline_plan_uses_the_full_chunk_id_from_the_approved_manifest_and_makes_no_call(monkeypatch):
    monkeypatch.setattr(presence, "make_supabase_client", lambda *_a: pytest.fail("network client created"))
    plan = presence.offline_plan(MANIFEST)
    assert plan["mode"] == "OFFLINE_PLAN_ONLY" and plan["expected_chunk_id"].startswith("a1a60731")
    assert len(plan["expected_chunk_id"]) == 64 and plan["calls_if_executed"] == 1
    assert (plan["gemini_calls"], plan["embedding_calls"], plan["writes"], plan["retries"]) == (0, 0, 0, 0)


def test_a_wrong_project_host_blocks_before_any_client_is_made(monkeypatch):
    from app.core import config

    monkeypatch.setattr(presence, "verify_namespace", lambda _p: NS)
    monkeypatch.setattr(presence, "expected_item", lambda _p: EXPECTED)
    monkeypatch.setattr(config, "get_supabase_settings",
                        lambda: SimpleNamespace(url="https://other.supabase.co", service_role_key="k"))
    monkeypatch.setattr(presence, "make_supabase_client", lambda *_a: pytest.fail("client created"))
    assert presence.execute(Path("x"))["status"] == presence.BLOCKED
