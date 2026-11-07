"""Source-grounded lexical query: the builder's rules, and the flag-gated hook in the review service.

Everything here is a TECHNICAL guarantee (what is chosen, what is never chosen, what stays unchanged). A
phrase being chosen says nothing about legal relevance or applicability of any provision.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import GeminiEmbeddingSettings
from app.repositories.legal_vectors import LegalVectorStoreError
from app.schemas.contract_legal_queries import ContractClause
from app.schemas.legal_ingestion import VectorNamespace
from app.services import legal_lexical_query as llq
from app.services import mvp_contract_review as mvp_module
from app.services.legal_lexical_query import LegalLexicalQueryBuilder, lexical_builder_from_env
from app.services.legal_retrieval import POOL_SIZE, RRF_K, HybridRetrievalService, fuse_candidates
from app.tests.ai.test_mvp_contract_review import Generator, Retrieval
from app.tests.ai.test_phase3_probe import hexid, rows_for
from scripts import phase3_live as live
from scripts import phase3_retrieval_diagnostics as rd
from scripts import phase3_retrieval_experiments as ex

B = LegalLexicalQueryBuilder()
DEPOSIT_Q = "Quy định về việc khấu trừ tiền bồi thường thiệt hại từ tiền đặt cọc thuê nhà"
CLAUSE = ("Điều 1. Hoàn trả tiền đặt cọc\nKhi hợp đồng kết thúc, Bên cho thuê hoàn trả tiền đặt cọc cho Bên thuê "
          "sau khi trừ các khoản bồi thường thiệt hại do Bên thuê gây ra.")


def concept(text, query=DEPOSIT_Q):
    found = B.build(text, query)
    return None if found is None else found.phrase


# ---- the builder -------------------------------------------------------------------------------
def test_a_phrase_verbatim_in_the_clause_and_asked_about_by_the_query_is_chosen():
    assert concept(CLAUSE) == "đặt cọc"
    assert B.build(CLAUSE, DEPOSIT_Q).topic == "deposit"


def test_the_preferred_phrase_is_used_and_a_variant_only_when_the_preferred_one_is_absent():
    assert concept("Điều 2. Cọc\nBên thuê nộp tiền cọc khi nhận phòng.") == "tiền cọc"
    assert concept("Điều 2. Cọc\nBên thuê nộp tiền đặt cọc khi nhận phòng.") == "đặt cọc"
    only = "Điều 3. Phạt\nBên thuê phải bồi thường cho Bên cho thuê."
    assert concept(only, "bồi thường thiệt hại của bên thuê") == "bồi thường"


def test_no_concept_means_no_phrase_and_never_an_exception():
    assert concept("Điều 4. Chung\nCác bên cam kết thực hiện đúng hợp đồng.") is None
    for text, query in (("", ""), ("  ", DEPOSIT_Q), (CLAUSE, ""), ("\x00퟿???", "cọc"), (None, DEPOSIT_Q), (CLAUSE, None)):
        assert B.build(text, query) is None


def test_priority_is_the_catalog_order_and_is_deterministic():
    both_ask = concept(CLAUSE, DEPOSIT_Q)
    assert both_ask == "đặt cọc" and all(concept(CLAUSE, DEPOSIT_Q) == both_ask for _ in range(5))
    assert concept(CLAUSE, "bồi thường thiệt hại do bên thuê gây ra") == "bồi thường thiệt hại"   # query asks only this
    swapped = LegalLexicalQueryBuilder(tuple(reversed(llq.DEFAULT_CATALOG)))
    assert swapped.build(CLAUSE, DEPOSIT_Q).phrase == "bồi thường thiệt hại"                    # the catalog IS the priority


def test_a_topic_that_only_the_query_mentions_is_never_chosen():
    """The query comes from Gemini: a topic that is not in the contract clause must not become a lexical phrase."""
    assert concept("Điều 5. Điện\nTiền điện tính theo công tơ riêng.", DEPOSIT_Q) is None
    assert concept("Điều 5. Điện\nTiền điện tính theo công tơ riêng.", "tiền điện theo công tơ") == "tiền điện"


def test_a_phrase_only_in_the_article_title_is_not_chosen():
    assert concept("Điều 6. Đặt cọc\nBên thuê thanh toán đúng hạn.", DEPOSIT_Q) is None
    assert concept("Điều 6. Đặt cọc\nBên thuê nộp đặt cọc khi nhận phòng.", DEPOSIT_Q) == "đặt cọc"


@pytest.mark.parametrize(("text", "expected"), [
    ("Điều 7. Cọc\nBên cho thuê không thu tiền đặt cọc.", None),                                    # negated
    ("Điều 7. Cọc\nBên cho thuê chưa nhận đặt cọc của Bên thuê.", None),
    ("Điều 7. Cọc\nTiền đặt cọc được hoàn trả, trừ trường hợp có bồi thường thiệt hại.", "đặt cọc"),   # before the marker
    ("Điều 7. Cọc\nBên thuê không phải trả phí; tiền đặt cọc được hoàn trả.", "đặt cọc"),              # another sentence
    ("Điều 7. Cọc\nMiễn tiền đặt cọc cho sinh viên.", None),
])
def test_a_negated_or_excepted_mention_does_not_count(text, expected):
    assert concept(text) == expected


def test_a_negated_main_topic_lets_a_non_negated_topic_win():
    text = "Điều 8. Điện\nTiền điện tính theo công tơ, không bao gồm tiền đặt cọc."
    assert concept(text, "tiền điện và tiền đặt cọc thuê nhà") == "tiền điện"


@pytest.mark.parametrize(("text", "query", "phrase"), [
    ("Điều 9. Sửa\nBên thuê phải sửa chữa hư hỏng do mình gây ra.", "ai phải sửa chữa hư hỏng", "sửa chữa"),
    ("Điều 10. Điện\nTiền điện tính theo công tơ.", "tiền điện tính thế nào", "tiền điện"),
    ("Điều 11. Nước\nTiền nước chia đều.", "tiền nước chia thế nào", "tiền nước"),
    ("Điều 12. Chấm dứt\nMột bên được chấm dứt hợp đồng khi báo trước.", "điều kiện chấm dứt hợp đồng", "chấm dứt hợp đồng"),
    ("Điều 13. Vào phòng\nBên cho thuê chỉ được vào phòng khi báo trước.", "chủ nhà vào phòng", "vào phòng"),
])
def test_other_kinds_of_clauses_are_handled_not_only_deposits(text, query, phrase):
    assert concept(text, query) == phrase


def test_the_result_is_one_short_catalog_phrase_not_clause_text():
    found = B.build(CLAUSE, DEPOSIT_Q)
    assert len(found.phrase.split()) <= llq.MAX_PHRASE_SYLLABLES and found.phrase in CLAUSE.lower()
    assert found.phrase in {p for e in llq.DEFAULT_CATALOG for p in e.phrases}
    assert len(B.build(CLAUSE, DEPOSIT_Q).phrase) <= 40
    with pytest.raises(ValueError, match="lexical phrase length invalid"):
        LegalLexicalQueryBuilder((llq._Entry("x", ("một hai ba bốn năm",), re.compile("x")),))


def test_words_are_matched_whole_and_case_insensitively():
    assert concept("Điều 14. Cọc\nTiền ĐẶT CỌC được giữ.") == "đặt cọc"
    assert concept("Điều 14. Cọc\nBên thuê giữ đặt cọcxyz.") is None


def test_the_builder_is_fast_enough_to_run_per_query():
    started = time.perf_counter()
    for _ in range(200):
        B.build(CLAUSE * 20, DEPOSIT_Q)
    assert time.perf_counter() - started < 3


def test_the_flag_defaults_off_and_only_explicit_truthy_values_turn_it_on(monkeypatch):
    monkeypatch.delenv(llq.FLAG_NAME, raising=False)
    assert llq.source_grounded_lexical_enabled() is False and lexical_builder_from_env() is None
    for value in ("true", "1", "YES", " on "):
        monkeypatch.setenv(llq.FLAG_NAME, value)
        assert llq.source_grounded_lexical_enabled() is True and lexical_builder_from_env() is not None
    for value in ("", "false", "0", "no", "enabled?", "2"):
        monkeypatch.setenv(llq.FLAG_NAME, value)
        assert llq.source_grounded_lexical_enabled() is False and lexical_builder_from_env() is None


# ---- the hook in the review service ---------------------------------------------------------------
class RecordingRetrieval(Retrieval):
    def __init__(self, *, error=None, **kw):
        super().__init__(**kw)
        self.calls, self.error = [], error

    def retrieve(self, query, **options):
        self.calls.append((query, options))
        if self.error:
            raise self.error
        return super().retrieve(query)


class SpyBuilder(LegalLexicalQueryBuilder):
    def __init__(self):
        super().__init__()
        self.seen = []

    def build(self, clause_source_text, semantic_query):
        self.seen.append((clause_source_text, semantic_query))
        return super().build(clause_source_text, semantic_query)


def clause_of(text, clause_id="c1"):
    return ContractClause(
        clause_id=clause_id, contract_id=uuid4(), source_text=text, page_number=1, block_index=0, start_offset=0,
        end_offset=len(text), clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{"page_number": 1, "block_index": 0, "start_offset": 0, "end_offset": len(text),
                          "source_text": text, "source_sha256": "a" * 64}])


def run(clauses, issues, queries, monkeypatch, *, builder=None, retrieval=None):
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    retrieval = retrieval or RecordingRetrieval()
    service = mvp_module.MvpContractReviewService(Generator(issues, queries), retrieval, lexical_query_builder=builder)
    report = service.review_clauses(clauses, contract_id=clauses[0].contract_id, ocr_run_id=OCR_RUN)
    return report, retrieval


OCR_RUN = uuid4()
DQ = ["Tiền đặt cọc được hoàn trả khi nào?"]
DC = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."


def test_flag_off_calls_retrieve_exactly_as_before(monkeypatch):
    _, retrieval = run([clause_of(DC)], ["deposit"], DQ, monkeypatch)
    assert retrieval.calls == [(DQ[0], {})]


def test_flag_on_gives_the_lexical_branch_its_own_phrase_and_leaves_the_semantic_query_alone(monkeypatch):
    _, retrieval = run([clause_of(DC)], ["deposit"], DQ, monkeypatch, builder=B)
    assert retrieval.calls == [(DQ[0], {"lexical_query": "đặt cọc"})]


def test_without_a_concept_flag_on_falls_back_to_the_old_call(monkeypatch):
    clause = clause_of("Bên cho thuê không thu tiền đặt cọc.")                  # the only mention is negated
    queries = ["Tiền đặt cọc được thu thế nào?"]
    off = run([clause], ["deposit"], queries, monkeypatch)
    on = run([clause], ["deposit"], queries, monkeypatch, builder=B)
    assert on[1].calls == off[1].calls == [(queries[0], {})]


def test_on_and_off_produce_the_same_report_when_the_retrieval_ignores_the_phrase(monkeypatch):
    clauses = [clause_of(DC)]
    off, _ = run(clauses, ["deposit"], DQ, monkeypatch)
    on, retrieval = run(clauses, ["deposit"], DQ, monkeypatch, builder=B)
    assert retrieval.calls[0][1] == {"lexical_query": "đặt cọc"}
    assert on.model_dump(mode="json") == off.model_dump(mode="json")        # references, flags, ordering: identical


def test_request_counts_do_not_change(monkeypatch):
    clauses = [clause_of(DC)]
    _, off = run(clauses, ["deposit"], DQ, monkeypatch)
    _, on = run(clauses, ["deposit"], DQ, monkeypatch, builder=B)
    assert len(on.calls) == len(off.calls) == 1


def test_a_query_blocked_by_the_source_gate_never_reaches_the_builder_or_retrieval(monkeypatch):
    spy = SpyBuilder()
    _, retrieval = run([clause_of(DC)], ["deposit"], ["Điều kiện chấm dứt hợp đồng là gì?"], monkeypatch, builder=spy)
    assert retrieval.calls == [] and spy.seen == []


def test_the_builder_receives_the_clause_source_text_and_each_clause_gets_its_own_phrase(monkeypatch):
    spy = SpyBuilder()
    repair = "Bên thuê phải sửa chữa hư hỏng do mình gây ra."
    retrieval = RecordingRetrieval()
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    contract = uuid4()
    clauses = [clause_of(DC, "c1"), clause_of(repair, "c2")]
    clauses = [c.model_copy(update={"contract_id": contract}) for c in clauses]
    service = mvp_module.MvpContractReviewService(
        SequenceGenerator({"c1": (["deposit"], DQ), "c2": (["repair"], ["Ai phải sửa chữa hư hỏng?"])}),
        retrieval, lexical_query_builder=spy)
    service.review_clauses(clauses, contract_id=contract, ocr_run_id=uuid4())
    assert [s[0] for s in spy.seen] == [DC, repair]                       # the verified clause text, nothing else
    assert [c[1] for c in retrieval.calls] == [{"lexical_query": "đặt cọc"}, {"lexical_query": "sửa chữa"}]


class SequenceGenerator(Generator):
    def __init__(self, plan):
        self.plan = plan

    def generate(self, clause, *args, **kwargs):
        issues, queries = self.plan[clause.clause_id]
        return Generator(issues, queries).generate(clause, *args, **kwargs)


def test_model_text_is_never_a_source_of_the_phrase(monkeypatch):
    """A repair clause; the query (model output) also talks about a deposit the clause never mentions."""
    spy = SpyBuilder()
    clause = "Bên thuê phải sửa chữa hư hỏng do mình gây ra."
    _, blocked = run([clause_of(clause)], ["repair"], ["Ai phải sửa chữa hư hỏng, kể cả tiền đặt cọc?"], monkeypatch, builder=spy)
    assert blocked.calls == [] and spy.seen == []                              # the source gate stops it first
    _, retrieval = run([clause_of(clause)], ["repair"], ["Ai phải sửa chữa hư hỏng?"], monkeypatch, builder=spy)
    assert retrieval.calls[0][1] == {"lexical_query": "sửa chữa"} and [s for s, _ in spy.seen] == [clause]


def test_a_lexical_branch_failure_is_handled_exactly_as_without_the_feature(monkeypatch):
    error = LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")
    off, _ = run([clause_of(DC)], ["deposit"], DQ, monkeypatch, retrieval=RecordingRetrieval(error=error))
    on, _ = run([clause_of(DC)], ["deposit"], DQ, monkeypatch, builder=B, retrieval=RecordingRetrieval(error=error))
    assert off.items[0].review_flags == on.items[0].review_flags and "RETRIEVAL_SERVICE_UNAVAILABLE" in on.items[0].review_flags


def test_the_runner_wires_the_builder_only_when_the_flag_is_on(monkeypatch):
    monkeypatch.delenv(llq.FLAG_NAME, raising=False)
    pipeline = live.Pipeline(generator=None, reasoner=SimpleNamespace(generate_selection=lambda *a, **k: None), live_retrieval=object())
    case = {"clauses": [1]}
    assert pipeline.service(case, "live").lexical_query_builder is None
    monkeypatch.setenv(llq.FLAG_NAME, "true")
    assert pipeline.service(case, "live").lexical_query_builder is not None


# ---- retrieval service: dense, fusion and limits stay the same -------------------------------------
NS = VectorNamespace(
    model_id="gemini-embedding-2", input_policy_version="gemini-embedding-2-retrieval-v1",
    eligibility_policy_version="legal-rag-eligibility-v2", embedding_generation="test",
    corpus_snapshot_sha256="a" * 64, input_set_sha256="b" * 64, approval_sha256="c" * 64, usable_input_tokens=7936)


class Repo:
    def __init__(self):
        self.items = {hexid(n): {"chunk_id": hexid(n), "document_id": "d", "article_number": str(n), "clause_number": None,
                                 "point_label": None, "source_sha256": "a" * 64, "scope_id": "main",
                                 "scope_category": "document", "amendment_roles": []} for n in range(1, 60)}
        self.calls = []

    def search(self, request):
        self.calls.append(("search", request.limit, request.approximate))
        return rows_for(self.items, [hexid(n) for n in range(1, 41)], "distance")

    def lexical_search(self, namespace, query, limit):
        self.calls.append(("lexical_search", query, limit))
        return rows_for(self.items, [hexid(55), hexid(3)], "score")


class Provider:
    def __init__(self):
        self.settings, self.embedded = GeminiEmbeddingSettings(), []

    def embed_query(self, text):
        self.embedded.append(text)
        return [0.5] * 768


def test_retrieve_with_a_lexical_query_changes_only_the_lexical_text():
    plain, with_lexical = Repo(), Repo()
    p1, p2 = Provider(), Provider()
    a = HybridRetrievalService(NS, p1, plain).retrieve("câu hỏi dài về đặt cọc")
    b = HybridRetrievalService(NS, p2, with_lexical).retrieve("câu hỏi dài về đặt cọc", lexical_query="đặt cọc")
    assert p1.embedded == p2.embedded == ["câu hỏi dài về đặt cọc"]            # dense input unchanged, one embedding
    assert plain.calls[1] == ("lexical_search", "câu hỏi dài về đặt cọc", POOL_SIZE)
    assert with_lexical.calls[1] == ("lexical_search", "đặt cọc", POOL_SIZE)
    assert plain.calls[0] == with_lexical.calls[0] == ("search", POOL_SIZE, False)
    assert [c for c, *_ in plain.calls] == [c for c, *_ in with_lexical.calls] == ["search", "lexical_search"]
    direct = fuse_candidates(NS.namespace_id, {"dense": rows_for(Repo().items, [hexid(n) for n in range(1, 41)]),
                                               "lexical": rows_for(Repo().items, [hexid(55), hexid(3)]), "exact": []})
    assert [c.model_dump() for c in b] == [c.model_dump() for c in direct] and len(a) >= 40


def test_an_empty_lexical_query_is_refused_and_limits_are_unchanged():
    service = HybridRetrievalService(NS, Provider(), Repo())
    with pytest.raises(ValueError, match="lexical query must not be empty"):
        service.retrieve("q", lexical_query="  ")
    assert (POOL_SIZE, RRF_K, mvp_module.MAX_EXPANDED_PER_QUERY) == (40, 60, 5)


# ---- telemetry --------------------------------------------------------------------------------------
def test_the_diagnostics_note_that_an_override_was_used_but_never_the_text(monkeypatch):
    diag = live.Diagnostics()
    diag.case_id = "C"
    diag.retrieval = rd.RetrievalObserver(NS.namespace_id, {})
    repo = Repo()
    retrieval = live.TimedRetrieval(HybridRetrievalService(NS, Provider(), repo), diag)
    retrieval.retrieve("câu hỏi dài", lexical_query="đặt cọc")
    retrieval.retrieve("câu hỏi dài")
    assert ("lexical_search", "đặt cọc", POOL_SIZE) in repo.calls          # the option really reached the service
    first, second = diag.retrieval.export("C")
    assert first["lexical_query_override"] is True and len(first["lexical_query_sha256"]) == 64
    assert second["lexical_query_override"] is False and second["lexical_query_sha256"] is None
    dumped = json.dumps([first, second], ensure_ascii=False)
    assert "đặt cọc" not in dumped and "câu hỏi dài" not in dumped


def test_the_new_module_has_no_model_network_or_database_import():
    source = Path(llq.__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(import|from)\s+(google|supabase|httpx|requests|openai|app\.repositories|app\.integrations)", source, re.M)
    assert "generate" not in source.replace("generate_", "")
    assert ex.fuse_candidates is fuse_candidates
