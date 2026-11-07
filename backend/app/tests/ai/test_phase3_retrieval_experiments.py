"""The offline retrieval-experiment helpers: pure functions on a tiny synthetic corpus. No network, no real labels."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts import phase3_retrieval_experiments as ex
from scripts.phase3_retrieval_diagnostics import summarize_branch

NS = "ns-X"


def corpus():
    texts = {
        "c1": "đặt cọc là việc một bên giao tiền cho bên kia",
        "c2": "đặt cọc thuê nhà được hoàn trả khi kết thúc hợp đồng",
        "c3": "bồi thường thiệt hại do bên thuê gây ra",
        "c4": "cọc tiền ký cược khác với đặt cọc",
    }
    texts.update({f"f{i}": "các bên có quyền và nghĩa vụ theo hợp đồng này của luật " + str(i) for i in range(80)})
    return ex.Corpus([{"chunk_id": k, "document_id": "d", "article": "1", "text": v} for k, v in texts.items()])


def test_tokens_are_lower_case_syllables_with_vietnamese_letters_and_no_punctuation():
    assert ex.tokens("Đặt cọc, BỒI thường (khoản 2).") == ["đặt", "cọc", "bồi", "thường", "khoản", "2"]


def test_and_needs_every_term_or_needs_any_and_a_missing_term_empties_and():
    c = corpus()
    assert ex.match_and(c, ["đặt", "cọc"]) == {"c1", "c2", "c4"}
    assert ex.match_and(c, ["đặt", "cọc", "khấu"]) == set()                 # one absent syllable -> nothing
    assert ex.match_or(c, ["bồi", "khấu"]) == {"c3"}
    assert ex.match_and(c, []) == set() and ex.match_or(c, []) == set()


def test_stop_syllables_are_derived_from_document_frequency():
    c = corpus()
    assert c.stop("các") and c.stop("hợp") and not c.stop("cọc")


def test_phrases_need_adjacent_non_stop_syllables_that_really_collocate():
    c = corpus()
    pairs = ex.phrases(c, "đặt cọc thuê nhà tiền đặt")
    assert ("đặt", "cọc") in pairs and ("cọc", "tiền") not in pairs
    assert all(not c.stop(t) for p in pairs for t in p)
    assert ex.match_phrase(c, ("đặt", "cọc")) == {"c1", "c2", "c4"}


def test_proxy_ranking_is_deterministic_and_ties_break_by_chunk_id():
    c = corpus()
    ranked = ex.proxy_rank(c, {"c1", "c2", "c4"}, ["đặt", "cọc"])
    assert ranked == sorted(ranked) and ranked == ex.proxy_rank(c, {"c4", "c2", "c1"}, ["đặt", "cọc"])


def test_strategies_report_rpc_calls_and_the_current_strategy_is_a_single_and():
    c = corpus()
    out = ex.strategies(c, "đặt cọc khấu trừ bồi thường")
    assert out["A_and_all (current)"]["rpc_calls"] == 1 and out["A_and_all (current)"]["ids"] == set()
    assert out["B_or_all"]["ids"] >= {"c1", "c3"}
    assert 1 <= out["E_original_plus_subqueries"]["rpc_calls"] <= 1 + ex.MAX_SUBQUERIES
    assert set(out) == {"A_and_all (current)", "B_or_all", "C1_and_content", "C2_and_top4_idf", "D_phrase_or",
                        "E_original_plus_subqueries"}


def test_describe_strategy_counts_targets_and_hard_negative_share_without_labels_as_gold():
    c = corpus()
    res = ex.strategies(c, "đặt cọc")["D_phrase_or"]
    d = ex.describe_strategy(c, res, {"t": "c1", "u": "c3"}, {"c4"})
    assert d["targets_in_match_set"] == {"t": True, "u": False} and d["hard_negative_share_in_top40"] == pytest.approx(1 / 3)


def test_spearman_known_values():
    assert ex.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert ex.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert ex.spearman([1, 1, 1], [1, 2, 3]) is None and ex.spearman([1, 2], [1, 2]) is None
    assert ex.jaccard({"a", "b"}, {"b", "c"}) == pytest.approx(1 / 3) and ex.jaccard(set(), set()) is None


def item(chunk_id, doc="d"):
    return {"chunk_id": chunk_id, "document_id": doc, "source_sha256": "a" * 64, "scope_id": "main",
            "scope_category": "document", "amendment_roles": []}


def rows(*ids):
    return [ex.make_row(item(i)) for i in ids]


def test_production_fuse_keeps_dense_order_when_lexical_is_empty():
    dense = rows(*[f"{n:0>8}" for n in range(1, 31)])
    fused = ex.fuse(NS, dense, [])
    assert [c.chunk_id for c in fused] == [r["chunk_id"] for r in dense]
    assert ex.rank_of(fused, "00000029") == 29 and ex.top_k_needed(29) == 29


def test_a_lexical_hit_lifts_a_deep_dense_candidate_and_dilution_pushes_it_down_when_it_is_absent():
    dense = rows(*[f"{n:0>8}" for n in range(1, 31)])
    target = ex.make_row(item("00000029"))
    only = ex.fuse(NS, dense, [target])
    assert ex.rank_of(only, "00000029") == 1                               # 1/89 + 1/61 beats any single-branch score
    diluted = ex.fuse(NS, dense, rows(*[f"x{n:0>7}" for n in range(1, 41)]))
    assert ex.rank_of(diluted, "00000029") > 29                            # 40 lexical-only rows outrank it


def test_rank_sweep_and_position_sweep_use_the_production_fusion():
    dense = rows(*[f"{n:0>8}" for n in range(1, 31)])
    target, fillers = ex.make_row(item("00000029")), rows(*[f"x{n:0>7}" for n in range(1, 41)])
    sweep = ex.single_lexical_rank_sweep(NS, dense, target, fillers)
    assert [s["lexical_rank_of_target"] for s in sweep][:3] == [1, 2, 3] and all(s["in_top5"] for s in sweep)
    pos = ex.target_position_sweep(NS, dense, [target, *rows("00000003", "x0000001")], "00000029")
    assert pos["best"] <= pos["worst"] and pos["rows_also_in_dense"] == 1 and len(pos["fused_rank_by_target_position"]) == 3


def test_dense_report_describes_inputs_next_to_recorded_distances_and_computes_no_embedding_score():
    attempt = {"dense": summarize_branch("search", [
        {"chunk_id": "c1", "document_id": "d", "scope_id": "s", "distance": 0.3, "payload": {"chunk": {}}},
        {"chunk_id": "c2", "document_id": "d", "scope_id": "s", "distance": 0.4, "payload": {"chunk": {}}},
        {"chunk_id": "c3", "document_id": "d", "scope_id": "s", "distance": 0.5, "payload": {"chunk": {}}}])}
    infos = {c: {"source_text": f"đặt cọc {c}", "embedding_text": f"title | Tiểu mục đặt cọc\nđặt cọc {c}"} for c in ("c1", "c2", "c3")}
    out = ex.dense_report(infos, attempt, "đặt cọc bồi thường", {})
    assert [r["distance"] for r in out["rows"]] == [0.3, 0.4, 0.5]          # the recorded values, unchanged
    assert out["rows"][0]["prefix_chars"] == len("title | Tiểu mục đặt cọc\n")
    assert out["rows"][0]["groups_in_body"]["dat_coc"] == ["cọc", "đặt"]
    assert "cosine" not in str(sorted(out)) and out["distance_spread"] == pytest.approx(0.2)


def test_the_experiment_module_makes_no_network_or_model_imports():
    source = Path(ex.__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(import|from)\s+(supabase|google|httpx|requests|openai)\b", source, re.M)
    assert "embed_query" not in source and "embed_content" not in source


def test_common_prefix_counts_characters():
    assert ex.common_prefix_chars("abcdef", "abcxyz") == 3 and ex.common_prefix_chars("", "a") == 0


def test_a_bigram_whose_syllables_rarely_touch_is_not_a_phrase_and_stop_syllables_never_form_one():
    texts = {f"n{i}": "các bên có quyền và nghĩa vụ theo hợp đồng của luật " + str(i) for i in range(80)}
    texts.update({f"a{i}": "cọc tiền " + str(i) for i in range(3)})                       # adjacent 3 times
    texts.update({f"b{i}": "tiền ở đây còn cọc ở kia " + str(i) for i in range(10)})      # both present, never adjacent
    texts.update({f"z{i}": "các xyzzy " + str(i) for i in range(3)})                       # stop syllable + a rare one
    c = ex.Corpus([{"chunk_id": k, "document_id": "d", "article": "1", "text": v} for k, v in texts.items()])
    pairs = ex.phrases(c, "cọc tiền các xyzzy")
    assert ("cọc", "tiền") not in pairs                      # 3 adjacent of 13 chunks holding both: not a collocation
    assert ("các", "xyzzy") not in pairs and c.stop("các")


def test_position_sweep_matches_an_independent_hand_calculation_of_the_rrf_ranks():
    dense = rows(*[f"{n:0>8}" for n in range(1, 31)])
    target, other_a, other_b = "00000029", "00000025", "00000026"
    lexical = rows(other_a, other_b, target)
    sweep = ex.target_position_sweep(NS, dense, [ex.make_row(item(i)) for i in (target, other_a, other_b)], target)
    dense_rank = {r["chunk_id"]: n for n, r in enumerate(dense, 1)}
    expected = []
    for position in (1, 2, 3):
        order = [other_a, other_b]
        order.insert(position - 1, target)
        scores = {c: 1 / (60 + dense_rank[c]) for c in dense_rank}
        for rank, c in enumerate(order, 1):
            scores[c] += 1 / (60 + rank)
        ordered = sorted(scores, key=lambda c: (-scores[c], c))
        expected.append(ordered.index(target) + 1)
    assert sweep["fused_rank_by_target_position"] == expected and len(set(expected)) > 1
    assert lexical                                                 # (kept for readability of the scenario)
