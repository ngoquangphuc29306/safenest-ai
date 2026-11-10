"""Cloud-4H: institution relevance of reference passages (offline). Real law text, no network.

The labelled set is docs/ai/RETRIEVAL_EVAL_QUERIES_UNREVIEWED.jsonl: AI-proposed, NOT reviewed by a lawyer. The numbers below measure the rule
on that set's gold/hard-negative pool only (it re-ranks a pool; it is not a retrieval precision@k), and say nothing general about accuracy.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from app.schemas.reference_passages import ReferenceDraft
from app.services.legal_relevance import (
    UNKNOWN,
    ContractProfile,
    contract_profile,
    institution_mismatch,
    lead_sentence,
)
from app.services.reference_passages import resolve_reference_passages
from app.tests.ai.legal_rag_world import World
from app.tests.test_reference_passages import BLDS, entry_for, provision_ids, served_from

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = json.loads((Path(__file__).parent / "fixtures/legal_relevance/eval_chunks.json").read_text(encoding="utf-8"))
CHUNKS = {c["chunk_id"]: c for c in FIXTURE["chunks"] + FIXTURE["controls"]}
BY_REF = {c["ref"]: c for c in CHUNKS.values()}
ROOM_LEASE = ContractProfile("lease", "immovable")
LABELS = [json.loads(line) for line in (ROOT / "docs/ai/RETRIEVAL_EVAL_QUERIES_UNREVIEWED.jsonl").read_text(encoding="utf-8").splitlines()
          if line.strip()]
# The set's own transaction notes -> the profile a contract with that title would get. Comparisons and "general" stay unknown.
PROFILE_OF_NOTE = {
    "đặt cọc cho thuê phòng/nhà (bất động sản)": ROOM_LEASE,
    "thuê nhà ở/phòng trọ (thuê, không phải thuê mua)": ROOM_LEASE,
    "thuê mua nhà ở (khác thuê)": ContractProfile("lease_purchase", "immovable"),
    "thuê động sản (không phải phòng trọ)": ContractProfile("lease", "movable"),
    "thuê động sản": ContractProfile("lease", "movable"),
}


def verdict(ref, profile=ROOM_LEASE):
    chunk = BY_REF[ref]
    return institution_mismatch(profile, chunk["heading"], chunk["text"])


@pytest.mark.parametrize("title,expected", [
    ("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM\nHỢP ĐỒNG THUÊ NHÀ TRỌ\nSố: /HĐTNT", ("lease", "immovable")),
    ("HỢP ĐỒNG THUÊ PHÒNG", ("lease", "immovable")),
    ("HỢP ĐỒNG THUÊ MUA NHÀ Ở XÃ HỘI", ("lease_purchase", "immovable")),
    ("HỢP ĐỒNG THUÊ XE Ô TÔ", ("lease", "movable")),
    ("HỢP ĐỒNG MUA BÁN CĂN HỘ", ("sale", "immovable")),
    ("HỢP ĐỒNG THUÊ KHOÁN ĐẤT", ("unknown", "immovable")),
    ("BIÊN BẢN BÀN GIAO", ("unknown", "unknown")),
    ("", ("unknown", "unknown")),
])
def test_the_profile_comes_only_from_the_contract_title(title, expected):
    profile = contract_profile(title)
    assert (profile.transaction, profile.property_kind) == expected


def test_the_two_weak_cloud_4g2_passages_are_now_explained_and_dropped():
    assert verdict("91/2015/QH13 Điều 329") == "object_mismatch"          # ký cược: "bên thuê tài sản là động sản"
    assert verdict("91/2015/QH13 Điều 448") == "transaction_mismatch"     # "Bên bán phải sửa chữa vật": a seller's warranty


@pytest.mark.parametrize("ref", [
    "91/2015/QH13 Điều 328", "91/2015/QH13 Điều 472", "91/2015/QH13 Điều 477", "91/2015/QH13 Điều 479", "91/2015/QH13 Điều 481",
    "91/2015/QH13 Điều 482", "29/2023/QH15 Điều 18 khoản 2 điểm g", "29/2023/QH15 Điều 18 khoản 2 điểm d",
    "29/2023/QH15 Điều 21 khoản 4", "91/2015/QH13 Điều 357", "91/2015/QH13 Điều 418", "91/2015/QH13 Điều 584",
])
def test_lease_provisions_and_general_rules_are_kept_for_a_room_lease(ref):
    assert verdict(ref) is None


@pytest.mark.parametrize("ref", ["91/2015/QH13 Điều 430", "91/2015/QH13 Điều 457", "91/2015/QH13 Điều 463", "91/2015/QH13 Điều 492",
                                 "27/2023/QH15 Điều 176", "29/2023/QH15 Điều 18 khoản 1", "29/2023/QH15 Điều 25 khoản 2"])
def test_provisions_written_for_another_transaction_are_dropped(ref):
    assert verdict(ref) == "transaction_mismatch"


def test_the_lead_sentence_decides_when_a_heading_names_several_transactions():
    """Điều 18's heading names sale, lease AND lease-purchase; khoản 1 is about seller/lease-purchase, khoản 2 about the lessor."""
    assert lead_sentence(BY_REF["29/2023/QH15 Điều 18 khoản 1"]["text"]).startswith("Bên bán, cho thuê mua")
    assert verdict("29/2023/QH15 Điều 18 khoản 1") == "transaction_mismatch"
    assert verdict("29/2023/QH15 Điều 18 khoản 2 điểm d") is None


def test_a_lease_purchase_contract_gets_the_mirror_image():
    lp = ContractProfile("lease_purchase", "immovable")
    assert verdict("29/2023/QH15 Điều 25 khoản 2", lp) is None
    assert verdict("91/2015/QH13 Điều 481", lp) == "transaction_mismatch"


def test_an_unknown_profile_never_drops_anything():
    assert all(institution_mismatch(UNKNOWN, c["heading"], c["text"]) is None for c in CHUNKS.values())


def test_movable_property_restriction_only_applies_to_immovable_contracts():
    assert verdict("91/2015/QH13 Điều 329", ContractProfile("lease", "movable")) is None


def test_measured_on_the_unreviewed_labelled_pool():
    """Pool = every (query, gold or hard-negative chunk) pair of the 30 queries. Locked numbers: a change in either direction is visible."""
    counts, lost = Counter(), []
    for row in LABELS:
        profile = PROFILE_OF_NOTE.get(row["notes"]["transaction_type"], UNKNOWN)
        for kind, items in (("gold", row["gold"]), ("negative", row["hard_negatives"])):
            for item in items:
                chunk = CHUNKS[item["chunk_id"]]
                kept = institution_mismatch(profile, chunk["heading"], chunk["text"]) is None
                counts[kind] += 1
                counts[f"{kind}_kept"] += kept
                if kind == "gold" and not kept:
                    lost.append((row["query_id"], item["ref"]))
    precision_before = counts["gold"] / (counts["gold"] + counts["negative"])
    precision_after = counts["gold_kept"] / (counts["gold_kept"] + counts["negative_kept"])
    assert (counts["gold"], counts["negative"]) == (51, 38)
    assert counts["gold_kept"] == 50 and counts["negative"] - counts["negative_kept"] == 24
    assert round(precision_before, 3) == 0.573 and round(precision_after, 3) == 0.781
    # The one gold pair lost: a QUESTION comparing đặt cọc and ký cược for a room; for a room-lease contract it is the intended drop.
    assert lost == [("RQ-103", "91/2015/QH13 Điều 329")]


def test_the_parent_applies_the_rule_with_the_reason_code(tmp_path):
    body = (FIXTURE["controls"][0]["text"] + "\n\n### Điều 481. Trả tiền thuê\n\n1. Bên thuê phải trả đủ tiền thuê đúng thời hạn đã thỏa thuận.\n")
    world = World(tmp_path / "corpus", body, metadata=BLDS)
    ids = provision_ids(world)
    served = served_from(world, ids)
    entries = [entry_for(world, cid, f"k{n}") for n, cid in enumerate(ids)]
    for profile, expected in ((("lease", "immovable"), {"shown": 1, "transaction_mismatch": 1}),
                              (("unknown", "unknown"), {"shown": 2})):
        reasons: Counter = Counter()
        draft = ReferenceDraft(entries=entries, contract_transaction=profile[0], contract_property=profile[1])
        shown = resolve_reference_passages(draft, served, world.namespace, "dev-legal-rag-local", reasons=reasons)
        assert reasons == expected
        assert all("Bên bán" not in p.passage.excerpt for p in shown) or profile[0] == "unknown"


# ---- Cloud-4H.1 P4: the Cloud-4G.2 weak passages, end to end through the real offline pipeline, with real law text ---------------------
FOUR_G2_BODY = (Path(__file__).parent / "fixtures/legal_real/dieu_329_448_481_blds_2015.md").read_text(encoding="utf-8")
WIDE_QUERY = "tiền cọc: bên thuê trả lại tài sản thuê và trả tiền thuê, bên bán bảo đảm vật đủ tiêu chuẩn chất lượng"


def _articles(report):
    return sorted({p.article_number for p in report.reference_passages})


def _pages(title):
    from app.tests.coverage_fixtures import RISKS

    return [[title, "Điều 1. Tiền cọc\nBên B giao tiền đặt cọc 3.000.000 đồng cho Bên A. " + RISKS["deposit"][1],
             "Điều 2. Ra vào phòng\n" + RISKS["privacy"][1]]]


def test_a_room_lease_keeps_the_rent_article_and_drops_the_movable_deposit_and_the_sale_warranty(tmp_path):
    from app.tests.test_reference_passages import run_real_review

    world = World(tmp_path / "corpus", FOUR_G2_BODY, metadata=BLDS)
    report, *_ = run_real_review(world, {"deposit": WIDE_QUERY}, _pages("HỢP ĐỒNG THUÊ PHÒNG TRỌ"))
    assert _articles(report) == ["481"]                                  # Điều 329 (ký cược động sản) and Điều 448 (bên bán) are gone
    assert all(p.applicability == "not_verified" and p.source_check == "source_snapshot_checked" for p in report.reference_passages)
    assert all(f.legal_references == [] for f in report.findings)


def test_without_a_contract_title_nothing_is_filtered_and_nothing_is_concluded(tmp_path):
    """Missing or ambiguous contract type: the rule abstains (all three stay, labelled unverified) instead of guessing."""
    from app.tests.test_reference_passages import run_real_review

    world = World(tmp_path / "corpus", FOUR_G2_BODY, metadata=BLDS)
    for title in ("BIÊN BẢN THỎA THUẬN", "HỢP ĐỒNG"):
        report, *_ = run_real_review(world, {"deposit": WIDE_QUERY}, _pages(title))
        assert _articles(report) == ["329", "448", "481"], title
        assert all(p.applicability == "not_verified" for p in report.reference_passages)


def test_a_sale_contract_gets_the_mirror_image(tmp_path):
    from app.tests.test_reference_passages import run_real_review

    world = World(tmp_path / "corpus", FOUR_G2_BODY, metadata=BLDS)
    report, *_ = run_real_review(world, {"deposit": WIDE_QUERY}, _pages("HỢP ĐỒNG MUA BÁN CĂN HỘ"))
    assert "448" in _articles(report) and "481" not in _articles(report)


def test_the_filter_is_decided_by_the_provision_not_by_its_number():
    """No article number appears in the rule: renumbering the same text gives the same verdicts."""
    import inspect

    from app.services import legal_relevance

    assert not any(token in inspect.getsource(legal_relevance) for token in ("329", "448", "Điều 3", "Điều 4"))
    renumbered = BY_REF["91/2015/QH13 Điều 329"]["text"].replace("Điều 329", "Điều 9999")
    assert institution_mismatch(ROOM_LEASE, "Điều 9999. Ký cược", renumbered) == "object_mismatch"
