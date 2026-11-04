"""The retrieval-evaluation query set stays UNREVIEWED, complete, well-formed and consistent with the manifest."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
DATA = ROOT / "docs" / "ai" / "RETRIEVAL_EVAL_QUERIES_UNREVIEWED.jsonl"
MANIFEST = Path(r"E:\project\safenest-ai\backend\.tmp-legal-ingestion\full-run-manifest.json")
SAVED_GEMINI = {
    "Điều kiện hoàn trả tiền đặt cọc khi chấm dứt hợp đồng thuê nhà theo pháp luật Việt Nam",
    "Nghĩa vụ hoàn trả tiền đặt cọc của bên cho thuê khi kết thúc hợp đồng thuê",
    "Thời hạn bên cho thuê phải hoàn trả tiền đặt cọc cho bên thuê sau khi kết thúc hợp đồng",
    "Quy định về việc khấu trừ tiền đặt cọc để bồi thường thiệt hại trong hợp đồng thuê nhà",
    "Quyền và nghĩa vụ của bên cho thuê khi khấu trừ tiền đặt cọc để bồi thường thiệt hại",
    "Nghĩa vụ hoàn trả tiền cọc và bồi thường thiệt hại của các bên khi kết thúc hợp đồng thuê nhà",
    "Quyền trừ tiền đặt cọc để bồi thường thiệt hại của bên cho thuê",
}
ROWS = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_five_groups_with_at_least_six_distinct_queries_each():
    counts = Counter(r["group"] for r in ROWS)
    assert set(counts) == {"1", "2", "3", "4", "5"} and min(counts.values()) >= 6
    assert len({r["query_id"] for r in ROWS}) == len(ROWS)
    assert len({r["variants"]["natural"] for r in ROWS}) == len(ROWS)


def test_every_label_is_unreviewed_and_nothing_is_held_out_or_for_g5b():
    for r in ROWS:
        assert r["label_status"] == "UNREVIEWED" and r["reviewer_approved"] is False
        assert r["reviewers"] == [] and r["adjudication"] is None
        assert r["held_out"] is False and r["use_for_g5b"] is False
        assert r["labeled_by"].startswith("AI_PROPOSED")
        assert r["notes"]["effective_date"].startswith("UNVERIFIED")


def test_each_query_has_short_and_natural_variants_gold_and_a_hard_negative():
    for r in ROWS:
        assert r["variants"]["short"].strip() and r["variants"]["natural"].strip()
        assert r["gold"] and r["hard_negatives"], r["query_id"]
        for g in r["gold"]:
            assert g["chunk_relevance"] in (1, 2) and g["unit_labels"] and g["rationale"]
            assert all(u["relevance"] in (0, 1, 2) for u in g["unit_labels"])
        gold_ids = {g["chunk_id"] for g in r["gold"]}
        assert not gold_ids & {n["chunk_id"] for n in r["hard_negatives"]}, r["query_id"]
        assert all(re.fullmatch(r"[0-9a-f]{64}", c) for c in gold_ids)


def test_saved_gemini_variants_are_exactly_the_queries_from_the_artifacts():
    used = {r["variants"]["gemini_saved"] for r in ROWS if r["variants"]["gemini_saved"]}
    assert used == SAVED_GEMINI


def test_article_328_is_labeled_but_unreviewed_like_every_other_label():
    q = next(r for r in ROWS if r["query_id"] == "RQ-101")
    assert q["gold"][0]["ref"] == "91/2015/QH13 Điều 328" and q["gold"][0]["chunk_id"].startswith("a1a60731")
    assert q["label_status"] == "UNREVIEWED"


@pytest.mark.skipif(not MANIFEST.exists(), reason="owner manifest not available")
def test_every_chunk_id_exists_in_the_approved_manifest_with_the_stated_reference():
    items = {i["chunk_id"]: i for i in json.loads(MANIFEST.read_text(encoding="utf-8"))["manifest"]["items"]}
    for r in ROWS:
        for entry in r["gold"] + r["hard_negatives"]:
            item = items[entry["chunk_id"]]
            assert entry["ref"].startswith(item["document_id"] + " Điều " + item["article_number"]), entry["ref"]
