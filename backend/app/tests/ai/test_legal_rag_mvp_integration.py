"""Legal RAG MVP integration, offline: the REAL pipeline over a synthetic legal corpus with fake providers.

Real: OCR-result -> clause mapping, Gemini query/reasoning adapters (fake SDK), query gate, hybrid retrieval
(fusion, expansion, source checking), reference ranking/selection, validators, report. Fake: Supabase, the
embedding provider, the Gemini SDK. OCR itself is NOT exercised (a digital-text extraction result is used at
the boundary): live OCR integration is UNVERIFIED.

These are TECHNICAL guarantees. They say nothing about whether any provision is legally applicable.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.integrations.ai.gemini_embedding import GeminiEmbeddingError
from app.repositories.legal_vectors import LegalVectorStoreError
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    ExtractionMethod,
    InputQuality,
    PageSourceProvenance,
)
from app.services import legal_lexical_query as llq
from app.services.contract_legal_retrieval import extract_contract_clauses
from app.services.legal_retrieval import POOL_SIZE, RRF_K, HybridRetrievalService
from app.services.mvp_contract_review import build_mvp_contract_review_service
from app.tests.ai.legal_rag_world import FakeProvider, FakeRepository, ScriptedSdk, World
from app.tests.ai.risk_report_invariants import (
    assert_closed_vocabulary,
    assert_reference_provenance,
)
from app.tests.ai.test_phase3_live_runner import BIG, KEY, Ledger, pipeline_for
from scripts import phase3_live as live

UNVERIFIED = "Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng."
P3C05 = ("Điều 1. Hoàn trả tiền đặt cọc\nKhi hợp đồng kết thúc, Bên cho thuê hoàn trả tiền đặt cọc cho Bên thuê "
         "sau khi trừ các khoản bồi thường thiệt hại do Bên thuê gây ra.")
Q_DEPOSIT = "Quy định về việc khấu trừ tiền bồi thường thiệt hại từ tiền đặt cọc thuê nhà"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return World(tmp_path_factory.mktemp("legal-world") / "corpus")


def extraction_of(texts: list[str]) -> ContractExtractionResult:
    return live.build_extraction({"clauses": texts})


class Run:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def run_review(world, monkeypatch, texts, sdk, *, dense_articles=("1", "6", "2", "3", "4", "5"), flag=False,
               search_error=None, lexical_error=None, lexical_empty=False, provider_error=None, extraction=None):
    if flag:
        monkeypatch.setenv(llq.FLAG_NAME, "true")
    else:
        monkeypatch.delenv(llq.FLAG_NAME, raising=False)
    repo = FakeRepository(world, dense=[world.by_article(a) for a in dense_articles], lexical_empty=lexical_empty,
                          search_error=search_error, lexical_error=lexical_error)
    provider = FakeProvider(error=provider_error)
    ledger = Ledger(BIG)
    pipeline = pipeline_for(sdk, ledger, retrieval=HybridRetrievalService(world.namespace, provider, repo))
    extraction = extraction or extraction_of(texts)
    clauses = extract_contract_clauses(extraction)
    service = pipeline.service({"clauses": texts + texts}, "live")      # the runner sizes its screening budget by clause count
    report, traces = service.review_clauses_traced(clauses, contract_id=extraction.contract_id,
                                                   ocr_run_id=extraction.ocr_run_id)
    return Run(report=report, traces=traces, clauses=clauses, repo=repo, provider=provider, sdk=sdk, ledger=ledger,
               service=service, extraction=extraction)


def assert_safe(world, run):
    """Invariants that must hold for every review, whatever the scenario."""
    for item in run.report.items:
        assert_closed_vocabulary(item, run.clauses)
        assert item.legal_references == []                                  # nothing is ValidatedEvidence
        for ref in item.reference_contexts:
            assert ref.legal_status == UNVERIFIED
            assert ref.excerpt in world.document.canonical_text             # verbatim from the stored source
            assert ref.chunk_id in world.items and ref.namespace_id == world.namespace.namespace_id
        if item.legal_observations:
            assert item.reference_contexts                                  # no observation without a checked reference
    assert_reference_provenance(run.report, run.clauses)
    dumped = run.report.model_dump_json()
    assert KEY not in dumped and "fake-service" not in dumped
    assert run.ledger.stop_reason is None


def counts(run):
    return {"gemini": sorted(run.sdk.calls), "embedding": len(run.provider.embedded),
            "rpc": sorted(c[0] for c in run.repo.calls)}


def plan(marker, issues, queries, picks=()):
    return {"marker": marker, "issues": issues, "queries": queries, "picks": list(picks)}


A = dict(texts=[P3C05], plans=[plan("Hoàn trả tiền đặt cọc", ["deposit", "compensation"], [Q_DEPOSIT],
                                      [("hoàn trả tiền đặt cọc", "deposit", "deposit_terms")])])
B = dict(texts=["Điều 2. Bồi thường\nBên thuê làm hư hỏng tài sản thì phải bồi thường thiệt hại cho Bên cho thuê."],
         plans=[plan("Bồi thường", ["compensation"], ["Bên thuê phải bồi thường thiệt hại như thế nào?"],
                     [("phải bồi thường thiệt hại", "compensation", "penalty_or_compensation")])])
C = dict(texts=["Điều 3. Chấm dứt\nMỗi bên được chấm dứt hợp đồng khi báo trước cho bên kia ba mươi ngày."],
         plans=[plan("Chấm dứt", ["termination"], ["Điều kiện chấm dứt hợp đồng là gì?"],
                     [("chấm dứt hợp đồng khi báo trước", "termination", "time_or_notice")])])
D = dict(texts=["Điều 4. Sửa chữa\nBên thuê phải sửa chữa hư hỏng do mình gây ra trong phòng."],
         plans=[plan("Sửa chữa", ["repair"], ["Ai phải sửa chữa hư hỏng trong phòng?"],
                     [("sửa chữa hư hỏng do mình gây ra", "repair", "responsibility_scope")])])
E = dict(texts=["Điều 5. Chi phí\nTiền điện và tiền nước thanh toán hằng tháng theo số đo thực tế."],
         plans=[plan("Chi phí", ["electricity", "water"], ["Tiền điện và tiền nước tính thế nào?"],
                     [("theo số đo thực tế", "electricity", "amount_basis")])])
A["dense"], B["dense"], C["dense"], D["dense"], E["dense"] = (("1", "6", "2", "3", "4", "5"), ("2", "1", "6", "3", "4", "5"),
    ("3", "1", "6", "2", "4", "5"), ("4", "1", "6", "2", "3", "5"), ("5", "1", "6", "2", "3", "4"))
SCENARIOS = {"A_deposit_P3C05": A, "B_compensation": B, "C_termination": C, "D_repair": D, "E_utilities": E}


EXPECTED_LEXICAL = {"A_deposit_P3C05": "đặt cọc", "B_compensation": "bồi thường thiệt hại", "C_termination": "chấm dứt hợp đồng",
                    "D_repair": "sửa chữa", "E_utilities": "tiền điện"}


def lexical_texts(run):
    return [c[1] for c in run.repo.calls if c[0] == "lexical_search"]


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_each_clause_type_flows_through_the_real_pipeline_flag_off_and_on(world, monkeypatch, name):
    s = SCENARIOS[name]
    semantic = s["plans"][0]["queries"][0]
    off = run_review(world, monkeypatch, s["texts"], ScriptedSdk(plans=s["plans"]), dense_articles=s["dense"])
    on = run_review(world, monkeypatch, s["texts"], ScriptedSdk(plans=s["plans"]), flag=True, dense_articles=s["dense"])
    for run in (off, on):
        assert_safe(world, run)
        assert run.provider.embedded == [semantic]                         # dense always embeds the semantic query
        assert run.report.items[0].potential_risks and run.report.items[0].reference_contexts
    assert lexical_texts(off) == [semantic]                                 # OFF: one query for both branches
    assert lexical_texts(on) == [EXPECTED_LEXICAL[name]]                    # ON: a short phrase taken from the clause
    assert counts(off) == counts(on)                                        # no extra Gemini, embedding or database call


def test_the_request_budget_is_one_embedding_and_three_rpcs_per_retrieved_query(world, monkeypatch):
    run = run_review(world, monkeypatch, A["texts"], ScriptedSdk(plans=A["plans"]), flag=True)
    assert run.repo.calls == [("search", POOL_SIZE, False), ("lexical_search", "đặt cọc", POOL_SIZE), ("load_evidence", 5)]
    assert sorted(run.sdk.calls) == ["count", "count", "query", "selection"] and len(run.provider.embedded) == 1
    assert (POOL_SIZE, RRF_K) == (40, 60)                                   # Top-K 5 above: load_evidence got 5 candidates


def test_a_neutral_clause_makes_no_retrieval_and_produces_no_reference_or_observation(world, monkeypatch):
    texts = ["Điều 7. Chung\nCác bên cam kết thực hiện đúng hợp đồng."]
    run = run_review(world, monkeypatch, texts, ScriptedSdk(plans=[plan("Chung", [], [])]), flag=True)
    assert_safe(world, run)
    item = run.report.items[0]
    assert run.repo.calls == [] and run.provider.embedded == [] and not item.reference_contexts
    assert not item.legal_observations and not item.potential_risks


def test_no_suitable_reference_means_no_reference_and_no_observation(world, monkeypatch):
    run = run_review(world, monkeypatch, A["texts"], ScriptedSdk(plans=A["plans"], note_from_reference=True), dense_articles=("5",))
    assert_safe(world, run)
    item = run.report.items[0]
    assert item.reference_contexts == [] and item.legal_observations == [] and item.legal_context_status == "no_validated_reference"
    assert item.potential_risks                                              # the contract-based review still stands


def test_an_empty_lexical_branch_leaves_dense_retrieval_working(world, monkeypatch):
    run = run_review(world, monkeypatch, A["texts"], ScriptedSdk(plans=A["plans"]), flag=True, lexical_empty=True)
    assert_safe(world, run)
    assert run.report.items[0].reference_contexts and lexical_texts(run) == ["đặt cọc"]


@pytest.mark.parametrize(("kwargs", "calls"), [
    ({"search_error": LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")}, [("search", POOL_SIZE, False)]),
    ({"provider_error": GeminiEmbeddingError("provider_timeout")}, []),
    ({"lexical_error": LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")},
     [("search", POOL_SIZE, False), ("lexical_search", "đặt cọc", POOL_SIZE)]),
])
def test_retrieval_failure_falls_back_to_the_contract_only_review_without_retry(world, monkeypatch, kwargs, calls):
    run = run_review(world, monkeypatch, A["texts"], ScriptedSdk(plans=A["plans"]), flag=True, **kwargs)
    assert_safe(world, run)
    item = run.report.items[0]
    assert "RETRIEVAL_SERVICE_UNAVAILABLE" in item.review_flags and item.reference_contexts == [] and item.potential_risks
    assert run.repo.calls == calls and len(run.provider.embedded) <= 1      # one attempt, never a second


def test_query_generation_failure_still_gives_a_contract_review_and_makes_no_retrieval(world, monkeypatch):
    run = run_review(world, monkeypatch, A["texts"], ScriptedSdk(plans=A["plans"], query_error=RuntimeError("secret detail")), flag=True)
    assert_safe(world, run)
    item = run.report.items[0]
    assert "QUERY_GENERATION_FAILED" in item.review_flags and run.repo.calls == [] and run.provider.embedded == []
    assert "secret detail" not in run.report.model_dump_json()


def test_risk_selection_failure_falls_back_to_the_deterministic_review(world, monkeypatch):
    run = run_review(world, monkeypatch, A["texts"], ScriptedSdk(plans=A["plans"], invalid_selection=True), flag=True)
    assert_safe(world, run)
    item = run.report.items[0]
    assert item.reasoning_status == "deterministic_fallback" and "LEGAL_REASONING_FALLBACK" in item.review_flags
    assert item.screening_status == "incomplete" and item.legal_observations == []


def test_a_three_clause_contract_gets_its_own_phrase_per_clause_within_the_request_limits(world, monkeypatch):
    texts = [A["texts"][0], B["texts"][0], D["texts"][0].replace("Điều 4.", "Điều 3.")]
    plans = A["plans"] + B["plans"] + D["plans"]
    off = run_review(world, monkeypatch, texts, ScriptedSdk(plans=plans))
    on = run_review(world, monkeypatch, texts, ScriptedSdk(plans=plans), flag=True)
    assert_safe(world, on)
    assert len(on.report.items) == 3 and lexical_texts(on) == ["đặt cọc", "bồi thường thiệt hại", "sửa chữa"]
    assert len(lexical_texts(off)) == 3 and counts(off) == counts(on)
    assert len(on.provider.embedded) == on.repo.count("search") == on.repo.count("load_evidence") == 3


def test_negation_and_exception_choose_the_right_phrase_or_none(world, monkeypatch):
    texts = ["Điều 1. Cọc\nTiền đặt cọc được hoàn trả, trừ trường hợp có thỏa thuận khác về đặt cọc.",
             "Điều 2. Cọc khác\nBên cho thuê không thu tiền đặt cọc của Bên thuê."]
    plans = [plan("Điều 1. Cọc\n", ["deposit"], ["Tiền đặt cọc được hoàn trả khi nào?"]),
             plan("Cọc khác", ["deposit"], ["Tiền đặt cọc được thu thế nào?"])]
    run = run_review(world, monkeypatch, texts, ScriptedSdk(plans=plans), flag=True)
    assert_safe(world, run)
    assert lexical_texts(run) == ["đặt cọc", "Tiền đặt cọc được thu thế nào?"]   # second clause: negated, so the old call


def test_a_clause_that_continues_on_the_next_page_keeps_spans_and_quotes_inside_the_source(world, monkeypatch):
    cut = P3C05.index("sau khi trừ")
    first, second = P3C05[:cut].rstrip() + ",", P3C05[cut:]     # the extractor joins pages only at a comma + lower-case start

    def page(number, text):
        return ExtractedPage(page_number=number, blocks=[ExtractedBlock(text=text)],
                             provenance=PageSourceProvenance(source_sha256=hashlib.sha256(text.encode()).hexdigest(),
                                                             provider="pymupdf"))

    extraction = ContractExtractionResult(
        contract_id=uuid4(), method=ExtractionMethod.OCR, input_quality=InputQuality.ACCEPTABLE,
        pages=[page(1, first), page(2, second)], metadata=ExtractionMetadata(provider="pymupdf", attempts=0, latency_ms=0))
    plans = [plan("Hoàn trả tiền đặt cọc", ["deposit", "compensation"], [Q_DEPOSIT],
                  [("trừ các khoản bồi thường thiệt hại", "compensation", "penalty_or_compensation")])]
    run = run_review(world, monkeypatch, [P3C05], ScriptedSdk(plans=plans), flag=True, extraction=extraction)
    assert_safe(world, run)
    assert {s.page_number for c in run.clauses for s in c.source_segments} == {1, 2}
    assert run.report.items[0].potential_risks


def test_a_lexical_match_is_never_presented_as_verified_law_even_when_a_social_housing_article_is_quoted(world, monkeypatch):
    sdk = ScriptedSdk(plans=A["plans"], note_from_reference=True, note_contains="nhà ở xã hội")
    run = run_review(world, monkeypatch, A["texts"], sdk, flag=True, dense_articles=("6", "1", "2", "3", "4", "5"))
    assert_safe(world, run)
    item = run.report.items[0]
    assert item.legal_references == [] and item.legal_context_status == "source_checked_reference_available"
    for note in item.legal_observations:
        assert note.basis == "source_checked_reference" and note.legal_status == UNVERIFIED
        assert "chưa xác minh" in note.observation.lower()
    if item.legal_observations:
        assert "LEGAL_OBSERVATION_REQUIRES_HUMAN_REVIEW" in item.review_flags
    assert "hợp pháp" not in (item.legal_context_explanation or "").replace("Chưa có kết luận về tính hợp pháp", "")


def test_reference_choice_follows_the_clause_not_a_fixed_preference_for_the_deposit_article(world, monkeypatch):
    run = run_review(world, monkeypatch, E["texts"], ScriptedSdk(plans=E["plans"]), flag=True,
                     dense_articles=("1", "5", "6", "2", "3", "4"))
    sent = json.loads(next(p for p in run.sdk.prompts if "retrieval questions" not in p).splitlines()[-1])
    excerpts = [r["excerpt"] for v in sent.values() if isinstance(v, list) for r in v if isinstance(r, dict) and "excerpt" in r]
    assert excerpts and all("đặt cọc" not in e for e in excerpts) and any("tiền điện" in e.lower() for e in excerpts)


def test_review_saved_contract_is_the_service_boundary_and_checks_the_contract_identity(world, monkeypatch):
    run = run_review(world, monkeypatch, A["texts"], ScriptedSdk(plans=A["plans"]), flag=True)
    owner, seen = uuid4(), []

    class Extraction:
        def __init__(self, extraction, contract_id):
            self.extraction, self.contract_id = extraction, contract_id

        def extract_and_persist(self, owner_id, contract_id):
            seen.append((owner_id, contract_id))
            return self.extraction.model_copy(update={"contract_id": self.contract_id})

    cid = run.extraction.contract_id
    report = run.service.review_saved_contract(owner, cid, Extraction(run.extraction, cid))
    assert seen == [(owner, cid)] and report.items
    with pytest.raises(ValueError, match="identity mismatch"):
        run.service.review_saved_contract(owner, cid, Extraction(run.extraction, uuid4()))


def world_namespace():
    from app.core.config import GeminiEmbeddingSettings
    from app.schemas.legal_ingestion import VectorNamespace
    return VectorNamespace(
        model_id="gemini-embedding-2", input_policy_version="gemini-embedding-2-retrieval-v1",
        eligibility_policy_version="legal-rag-eligibility-v2", embedding_generation="test", corpus_snapshot_sha256="a" * 64,
        input_set_sha256="b" * 64, approval_sha256="c" * 64, usable_input_tokens=GeminiEmbeddingSettings().usable_input_tokens)


def test_the_application_factory_wires_the_builder_only_through_the_flag(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    monkeypatch.setenv("GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED", "true")
    reasoner = SimpleNamespace(generate_selection=lambda *a, **k: None)

    def build(**kw):
        return build_mvp_contract_review_service(
            world_namespace(), supabase_client=SimpleNamespace(), generator=SimpleNamespace(), reasoner=reasoner, **kw)

    monkeypatch.delenv(llq.FLAG_NAME, raising=False)
    assert build().lexical_query_builder is None and isinstance(build().retrieval, HybridRetrievalService)
    monkeypatch.setenv(llq.FLAG_NAME, "true")
    assert isinstance(build().lexical_query_builder, llq.LegalLexicalQueryBuilder)
    assert build(lexical_query_builder=None).lexical_query_builder is None          # an explicit None always wins
    monkeypatch.setenv(llq.FLAG_NAME, "false")
    assert build().lexical_query_builder is None


def test_the_flag_is_not_enabled_by_default_or_in_the_example_environment_files(monkeypatch):
    monkeypatch.delenv(llq.FLAG_NAME, raising=False)
    assert llq.source_grounded_lexical_enabled() is False
    root = Path(__file__).resolve().parents[3]
    for example in (root / ".env.example", root / "backend" / ".env.example"):
        if example.exists():
            assert f"{llq.FLAG_NAME}=true" not in example.read_text(encoding="utf-8").lower().replace(" ", "").replace(
                llq.FLAG_NAME.lower(), llq.FLAG_NAME)
