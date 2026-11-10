"""Cloud-4G: legal reference passages, offline, end to end (no Gemini, no database, no spawn).

REAL: Markdown parser, chunker, activation overlay, hybrid retrieval, the parent RetrievalBroker (which records what it serves),
the AI core, the Report Bridge, the Coverage Ledger, the parent re-verification and the report assembly.
FAKE: the vector repository, the embedding provider and the Gemini model (a deterministic stand-in).

The two law fixtures are the verbatim text of BLDS 2015 Điều 328 and Luật Nhà ở 2023 Điều 172, compared word for word with the
Công báo PDFs (see docs/backend/LEGAL_RAG_SOURCE_AUDIT.md). The source links are the ones stored in the Legal RAG metadata.
Nothing here says the passages are legally applicable: the report always labels them ``not_verified``.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.integrations.ai.adapter import PipelineOutput
from app.integrations.ai.extraction_evidence import evidence_from_extraction
from app.integrations.ai.legal_rag_boundary import (
    MAX_SERVED_ROWS,
    BrokeredLegalRetrievalRepository,
    RetrievalBroker,
    RetrievalPolicy,
)
from app.integrations.ai.provenance import ProvenanceError
from app.integrations.ai.real_legal_rag_adapter import (
    ServiceCandidateGenerator,
    compose_review_service,
)
from app.schemas.contract_legal_queries import LegalQuery, LegalQueryGeneration
from app.schemas.reference_passages import ClausePassage, ReferenceDraft, ReferenceDraftEntry
from app.schemas.reviews import (
    ContractReviewReport,
    ContractReviewReportV1_1,
    OverallRiskLevelEnum,
    ReferencePassage,
)
from app.services.contract_legal_retrieval import extract_contract_clauses
from app.services.reference_draft import draft_from_report, passage_is_relevant
from app.services.reference_passages import resolve_reference_passages
from app.services.review_reports import generate_validated_report
from app.tests.ai.legal_rag_world import FakeProvider, FakeRepository, World
from app.tests.coverage_fixtures import RISKS, PerfectModel, case_b_blocks, make_extraction
from app.tests.test_coverage_assembly import context_for, output_of
from app.workers.bounded_ai import parse_reference_draft, resolve_references

FIXTURES = Path(__file__).parent / "fixtures" / "legal_real"
BLDS = {
    "document_number": "91/2015/QH13", "title": "Bộ luật Dân sự", "document_type": "Bộ luật", "effective_from": "2017-01-01",
    "source_url": "https://thuvienphapluat.vn/van-ban/Quyen-dan-su/Bo-luat-dan-su-2015-296215.aspx",
}
LUAT_NHA_O = {
    "document_number": "27/2023/QH15", "title": "Luật Nhà ở", "document_type": "Luật", "effective_from": "2024-08-01",
    "source_url": "https://thuvienphapluat.vn/van-ban/Bat-dong-san/Luat-Nha-o-27-2023-QH15-528669.aspx",
}
DEPOSIT_QUERY = "điều kiện hoàn trả tiền cọc: tài sản đặt cọc được trả lại cho bên đặt cọc khi hợp đồng được giao kết, thực hiện"
TERMINATION_QUERY = "điều kiện chấm dứt hợp đồng: bên cho thuê đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở và thu hồi nhà ở đang cho thuê"
# Queries of the clauses the law fixture does NOT speak about: they must come back without any passage.
UNRELATED_QUERIES = {"compensation": "mức bồi thường thiệt hại khi vi phạm sáu tháng tiền thuê", "privacy": "quyền vào phòng riêng tư của người thuê"}


class QueryModel(PerfectModel):
    """Deterministic stand-in for the Gemini query generator and risk selection: one scripted query per clause topic."""

    def __init__(self, queries: dict[str, str]):
        super().__init__()
        self.queries = queries

    def generate(self, clause):
        tags = [code for code, (_, sentence) in RISKS.items() if sentence in clause.source_text and code in self.queries]
        if not tags:
            return LegalQueryGeneration(clause_id=clause.clause_id, status="insufficient_context", legal_issues=[], queries=[])
        return LegalQueryGeneration(clause_id=clause.clause_id, status="ready", legal_issues=tags,
                                    queries=[LegalQuery(text=self.queries[tags[0]])])


class Fixed:
    def __init__(self, output):
        self.output = output

    def analyze(self, context, *, regeneration=False):
        return self.output


def world_of(tmp_path, name: str, metadata: dict, **override) -> World:
    return World(tmp_path / name, (FIXTURES / name).read_text(encoding="utf-8"), metadata={**metadata, **override})


def run_real_review(world: World, queries: dict[str, str], pages=None):
    """The whole offline path for ONE contract: retrieval through the parent broker -> AI core -> bridge -> ledger -> parent
    re-verification -> assembled schema 1.1 report. Returns (report, broker, extraction, assessment)."""
    extraction = make_extraction(pages or case_b_blocks())
    repository = FakeRepository(world, dense=list(world.items))
    broker = RetrievalBroker(repository, RetrievalPolicy.for_mvp_review(world.namespace))
    model = QueryModel(queries)
    service = compose_review_service(world.namespace, provider=FakeProvider(), query_generator=model, reasoner=model,
                                     repository=BrokeredLegalRetrievalRepository(broker.handle))
    context = replace(context_for(extraction, "1.1"), corpus_version="dev-legal-rag-local")
    assessment = ServiceCandidateGenerator(lambda: service)(extraction, context, regeneration=False)
    evidence = evidence_from_extraction(extraction, contract_id=extraction.contract_id, evidence_sufficient=False,
                                        assessed_risk=OverallRiskLevelEnum.UNDETERMINED)
    output = PipelineOutput(assessment.candidate, replace(evidence, input_quality=assessment.input_quality),
                            coverage_draft=assessment.coverage_draft, reference_draft=assessment.reference_draft)
    # What crosses the process boundary is JSON of ids; the parent parses it and resolves it against its own served rows.
    wire = json.loads(json.dumps(output.reference_draft.model_dump(mode="json")))
    resolved = resolve_references(parse_reference_draft(wire), SimpleNamespace(broker=broker), context)
    report, status = generate_validated_report(Fixed(replace(output, reference_passages=resolved)), context, lambda *_: [],
                                               candidate_attempts=1)
    return report, broker, extraction, assessment


def clause_article(report, finding_id):
    return next(item.article_number for item in report.coverage.items if item.finding_id == finding_id)


# ---- end to end, real law text --------------------------------------------------------------------------------------

def test_deposit_clause_gets_the_civil_code_passage_with_its_real_source(tmp_path):
    world = world_of(tmp_path, "dieu_328_blds_2015.md", BLDS)
    pages = [["HỢP ĐỒNG THUÊ PHÒNG", "Điều 1. Tiền cọc\nBên B giao tiền đặt cọc 3.000.000 đồng cho Bên A. " + RISKS["deposit"][1],
              "Điều 2. Ra vào phòng\n" + RISKS["privacy"][1],
              "Điều 3. Bồi thường\nBên B bồi thường thiệt hại do mình gây ra. " + RISKS["compensation"][1]]]
    report, broker, extraction, _ = run_real_review(world, {"deposit": DEPOSIT_QUERY, **UNRELATED_QUERIES}, pages)
    assert type(report) is ContractReviewReportV1_1 and report.schema_version == "1.1"
    assert report.reference_passages, "the deposit clause found Điều 328 and it must be shown"
    for passage in report.reference_passages:
        assert (passage.document_number, passage.document_title, passage.article_number) == ("91/2015/QH13", "Bộ luật Dân sự", "328")
        assert str(passage.source_url) == BLDS["source_url"] and passage.effective_from == "2017-01-01"
        assert passage.applicability == "not_verified" and passage.source_check == "source_snapshot_checked"
        assert passage.excerpt and passage.corpus_version == report.corpus_version
        assert passage.finding_id in {f.finding_id for f in report.findings}
        assert passage.contract_article_number == clause_article(report, passage.finding_id)
    law = (FIXTURES / "dieu_328_blds_2015.md").read_text(encoding="utf-8")
    assert any("Đặt cọc là việc một bên" in p.excerpt and p.excerpt.split("\n")[-1][:30] in law for p in report.reference_passages)
    # Only the deposit clause is linked: the other clauses' queries match nothing in this law.
    clauses = extract_contract_clauses(extraction)
    deposit = {item.article_number for item, clause in zip(report.coverage.items, clauses, strict=True)
               if RISKS["deposit"][1] in clause.source_text}
    assert deposit and {p.contract_article_number for p in report.reference_passages} == deposit
    # Nothing was promoted to a verified legal basis, and the permission flag was never touched.
    assert all(f.legal_references == [] for f in report.findings)
    for row in broker.served_evidence()["chunks"].values():
        assert row["payload"]["request"]["activation_decision"]["independent_citation_eligible"] is False


def test_termination_clause_gets_the_housing_law_passage_for_a_different_contract(tmp_path):
    """A different contract, a different law, the same code: nothing is tied to one contract or review."""
    world = world_of(tmp_path, "dieu_172_luat_nha_o_2023.md", LUAT_NHA_O)
    pages = [["HỢP ĐỒNG THUÊ NHÀ", "Điều 1. Giá thuê\nGiá thuê là 3.000.000 đồng một tháng.",
              "Điều 2. Chấm dứt hợp đồng\n" + RISKS["termination"][1]]]
    report, _, extraction, _ = run_real_review(world, {"termination": TERMINATION_QUERY, **UNRELATED_QUERIES}, pages)
    assert len(report.coverage.items) == 2
    passages = report.reference_passages
    assert passages and all(p.document_number == "27/2023/QH15" and p.article_number == "172" for p in passages)
    assert {p.contract_article_number for p in passages} == {2}                      # only the termination clause
    assert {p.clause_number for p in passages} <= {"1", "2", "3", "4"}
    assert all(str(p.source_url) == LUAT_NHA_O["source_url"] and p.applicability == "not_verified" for p in passages)
    finding = next(f for f in report.findings if f.finding_id == passages[0].finding_id)
    assert any("chưa xác minh tính áp dụng" in text for text in finding.limitations)
    assert not any("các đoạn này không được đưa vào báo cáo" in text for text in finding.limitations)


def test_the_child_sends_the_contract_title_profile_with_the_ids(tmp_path):
    world = world_of(tmp_path, "dieu_328_blds_2015.md", BLDS)
    _, _, _, assessment = run_real_review(world, {"deposit": DEPOSIT_QUERY})
    draft = assessment.reference_draft
    assert (draft.contract_transaction, draft.contract_property) == ("lease", "immovable")     # "HỢP ĐỒNG THUÊ PHÒNG TRỌ …"


def test_no_matching_law_means_no_passage_and_the_report_is_unchanged(tmp_path):
    world = world_of(tmp_path, "dieu_328_blds_2015.md", BLDS)
    report, _, _, _ = run_real_review(world, UNRELATED_QUERIES)
    assert report.reference_passages == []
    assert type(report) is ContractReviewReportV1_1 and report.coverage.legal_verification == "not_performed"


def test_the_code_names_no_trial_contract_review_or_clause(tmp_path):
    root = Path(__file__).resolve().parents[2]
    sources = [root / "app/services/reference_passages.py", root / "app/services/reference_draft.py",
               root / "app/schemas/reference_passages.py", root / "app/services/review_reports.py",
               root / "app/workers/bounded_ai.py", root / "app/integrations/ai/legal_rag_boundary.py",
               *(root.parent / "frontend/src/features/contract-review").glob("*.tsx"),
               *(root.parent / "frontend/src/lib/api").glob("*.ts")]
    forbidden = re.compile(r"84aaa89e|d60a08a1|1f631059|contract_id\s*==|review_id\s*==|Điều\s*[456]\b")
    assert sources and not [str(p) for p in sources if forbidden.search(p.read_text(encoding="utf-8"))]


# ---- parent re-verification -----------------------------------------------------------------------------------------

def served_from(world: World, chunk_ids) -> dict:
    from app.schemas.legal_retrieval import RetrievedCandidate

    candidates = [RetrievedCandidate(namespace_id=world.namespace.namespace_id, chunk_id=cid, document_id=world.items[cid][0].document_id,
                                     source_sha256=world.items[cid][0].source_sha256, scope_id=world.items[cid][0].scope_id,
                                     scope_category=world.items[cid][0].scope_category, amendment_roles=[], branch_ranks={},
                                     rrf_score=1.0) for cid in chunk_ids]
    rows = world.evidence(candidates)
    return {"chunks": {(r["namespace_id"], r["chunk_id"]): r for r in rows["chunks"]},
            "documents": {(r["namespace_id"], r["document_id"], r["source_sha256"]): r for r in rows["documents"]},
            "contexts": {(r["namespace_id"], r["context_id"]): r for r in rows["contexts"]}}


def entry_for(world: World, chunk_id: str, clause_id="k1") -> ReferenceDraftEntry:
    chunk = world.items[chunk_id][0]
    return ReferenceDraftEntry(clause_id=clause_id, chunk_id=chunk_id, document_id=chunk.document_id,
                               source_sha256=chunk.source_sha256, scope_id=chunk.scope_id)


def provision_ids(world: World) -> list[str]:
    return [cid for cid, (chunk, _) in world.items.items() if not chunk.context_only and chunk.article_number]


def resolve(world, served, entries):
    return resolve_reference_passages(ReferenceDraft(entries=entries), served, world.namespace, "dev-legal-rag-local")


def test_a_checked_provision_resolves_from_its_own_rows(tmp_path):
    world = world_of(tmp_path, "dieu_172_luat_nha_o_2023.md", LUAT_NHA_O)
    ids = provision_ids(world)
    (passage,) = [p.passage for p in resolve(world, served_from(world, ids), [entry_for(world, ids[0])])]
    assert passage.document_number == "27/2023/QH15" and passage.article_heading.startswith("Điều 172.")
    assert not passage.excerpt.startswith("#") and passage.applicability == "not_verified"


@pytest.mark.parametrize("break_it,reason", [
    (lambda w, s, cid: s["chunks"].clear(), "chunk was never served by the parent"),
    (lambda w, s, cid: s["documents"].clear(), "document row was never served"),
    (lambda w, s, cid: next(iter(s["chunks"].values()))["payload"]["chunk"].update(source_text="Nội dung bị sửa"), "stored text altered"),
])
def test_an_entry_that_cannot_be_rechecked_is_not_shown(tmp_path, break_it, reason):
    world = world_of(tmp_path, "dieu_172_luat_nha_o_2023.md", LUAT_NHA_O)
    cid = provision_ids(world)[0]
    served = served_from(world, [cid])
    break_it(world, served, cid)
    assert resolve(world, served, [entry_for(world, cid)]) == (), reason


def test_a_child_cannot_name_an_identity_that_differs_from_the_stored_row(tmp_path):
    world = world_of(tmp_path, "dieu_172_luat_nha_o_2023.md", LUAT_NHA_O)
    cid = provision_ids(world)[0]
    forged = entry_for(world, cid).model_copy(update={"scope_id": "other-scope"})
    assert resolve(world, served_from(world, [cid]), [forged]) == ()


@pytest.mark.parametrize("override", [
    {"source_url": None},                                    # no link: the origin cannot be checked
    {"source_url": "http://thuvienphapluat.vn/x"},           # not https
    {"title": None},
])
def test_a_document_without_verifiable_metadata_is_not_shown(tmp_path, override):
    world = world_of(tmp_path, "dieu_172_luat_nha_o_2023.md", LUAT_NHA_O, **override)
    ids = provision_ids(world)
    assert resolve(world, served_from(world, ids), [entry_for(world, ids[0])]) == ()


def test_a_document_that_is_not_in_force_is_never_shown(tmp_path):
    world = world_of(tmp_path, "dieu_172_luat_nha_o_2023.md", LUAT_NHA_O)
    ids = provision_ids(world)
    served = served_from(world, ids)
    next(iter(served["documents"].values()))["payload"]["metadata"]["legal_status"] = "repealed"
    assert resolve(world, served, [entry_for(world, ids[0])]) == ()


def test_a_heading_only_chunk_is_not_a_passage(tmp_path):
    world = world_of(tmp_path, "dieu_172_luat_nha_o_2023.md", LUAT_NHA_O)
    heading = next(cid for cid, (chunk, _) in world.items.items() if chunk.context_only)
    assert resolve(world, served_from(world, [heading]), [entry_for(world, heading)]) == ()


def test_every_entry_gets_one_fixed_reason_code(tmp_path):
    from collections import Counter

    world = world_of(tmp_path, "dieu_172_luat_nha_o_2023.md", LUAT_NHA_O)
    ids = provision_ids(world)
    heading = next(cid for cid, (chunk, _) in world.items.items() if chunk.context_only)
    served = served_from(world, [*ids, heading])
    unserved = ReferenceDraftEntry(clause_id="k1", chunk_id="f" * 64, document_id="x", source_sha256="a" * 64, scope_id="main")
    entries = [entry_for(world, ids[0], "k1"), entry_for(world, ids[0], "k1"), unserved, entry_for(world, heading, "k2")]
    reasons: Counter = Counter()
    resolved = resolve_reference_passages(ReferenceDraft(entries=entries), served, world.namespace, "dev-legal-rag-local", reasons=reasons)
    assert len(resolved) == 1
    assert reasons == {"shown": 1, "duplicate": 1, "row_not_served": 1, "not_a_provision": 1}


def test_limits_per_clause_and_overall_hold_for_every_clause_alike(tmp_path):
    world = world_of(tmp_path, "dieu_172_luat_nha_o_2023.md", LUAT_NHA_O)
    ids = provision_ids(world)
    assert len(ids) >= 4
    served = served_from(world, ids)
    one_clause = [entry_for(world, cid, "k1") for cid in ids]
    assert len(resolve(world, served, one_clause)) == 3
    spread = [entry_for(world, ids[0], f"k{n}") for n in range(15)]
    assert len(resolve(world, served, spread)) == 15
    with pytest.raises(ValidationError):
        ReferenceDraft(entries=[*spread, entry_for(world, ids[0], "k15")])


def test_the_broker_keeps_only_rows_it_served_and_stops_at_its_cap(tmp_path):
    world = world_of(tmp_path, "dieu_172_luat_nha_o_2023.md", LUAT_NHA_O)
    broker = RetrievalBroker(FakeRepository(world, dense=[]), RetrievalPolicy.for_mvp_review(world.namespace))
    assert broker.served_evidence() == {"chunks": {}, "documents": {}, "contexts": {}}
    broker._remember({"chunks": [{"namespace_id": "n", "chunk_id": str(n)} for n in range(MAX_SERVED_ROWS + 50)],
                      "documents": [], "contexts": []})
    assert len(broker.served_evidence()["chunks"]) == MAX_SERVED_ROWS


# ---- relevance, child draft -----------------------------------------------------------------------------------------

def test_a_weak_neighbour_of_a_good_hit_is_not_named():
    queries = ["bên cho thuê đơn phương chấm dứt hợp đồng thuê nhà ở"]
    assert passage_is_relevant(queries, "Bên cho thuê nhà ở có quyền đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở")
    assert not passage_is_relevant(queries, "Vốn để phát triển nhà ở thương mại bao gồm vốn của chủ đầu tư")
    assert not passage_is_relevant([], "bất kỳ")


def test_draft_names_at_most_three_relevant_chunks_per_clause_in_order():
    def context(n, text):
        return SimpleNamespace(chunk_id=f"{n:064x}", document_id="d", source_sha256="a" * 64, scope_id="main", excerpt=text)

    good = "Bên cho thuê nhà ở đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở"
    item = SimpleNamespace(clause_id="c1", query_attempts=[SimpleNamespace(query_text="đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở")],
                           reference_contexts=[context(1, good), context(2, "Vốn phát triển"), context(3, good), context(3, good),
                                               context(4, good), context(5, good)])
    draft = draft_from_report(SimpleNamespace(items=[item]))
    assert [e.chunk_id for e in draft.entries] == [f"{n:064x}" for n in (1, 3, 4)]


def test_a_malformed_child_draft_is_ignored_never_fatal():
    assert parse_reference_draft({"entries": [{"clause_id": "c", "chunk_id": "zz"}]}) is None
    assert parse_reference_draft("not a dict") is None
    assert resolve_references(None, SimpleNamespace(broker=None), None) == ()


# ---- report assembly: v1.1 / v1.0 / compatibility --------------------------------------------------------------------

def a_passage(**override) -> ReferencePassage:
    data = dict(passage_id="ref-1", finding_id=None, contract_article_number=None, document_number="91/2015/QH13",
                document_title="Bộ luật Dân sự", document_type="Bộ luật", article_number="328", clause_number=None, point_label=None,
                article_heading="Điều 328. Đặt cọc", excerpt="Đặt cọc là việc một bên giao cho bên kia một khoản tiền.",
                excerpt_truncated=False, source_url=BLDS["source_url"], effective_from="2017-01-01",
                corpus_version="dev-legal-rag-local", source_check="source_snapshot_checked", applicability="not_verified",
                structure_review_pending=False)
    return ReferencePassage(**{**data, **override})


def assemble(tmp_path, version, passages_for):
    extraction, output = output_of(tmp_path, version)
    clause_ids = [e.clause_id for e in output.coverage_draft.entries] if output.coverage_draft else []
    output = replace(output, reference_passages=tuple(passages_for(clause_ids)))
    context = replace(context_for(extraction, version), corpus_version="dev-legal-rag-local")
    return generate_validated_report(Fixed(output), context, lambda *_: [], candidate_attempts=1)[0]


def test_v1_1_links_passages_to_the_ledger_and_drops_unknown_clauses(tmp_path):
    report = assemble(tmp_path, "1.1", lambda ids: [ClausePassage(ids[0], a_passage()), ClausePassage("not-a-clause", a_passage())])
    (passage,) = report.reference_passages
    first = report.coverage.items[0]
    assert (passage.passage_id, passage.finding_id, passage.contract_article_number) == ("ref-1", first.finding_id, first.article_number)
    assert all(f.legal_references == [] for f in report.findings)


def test_a_clause_without_a_finding_still_carries_its_reference(tmp_path):
    def free_clause(ids):
        return [ClausePassage(ids[-1], a_passage())]
    report = assemble(tmp_path, "1.1", free_clause)
    assert len(report.reference_passages) == 1
    assert report.reference_passages[0].contract_article_number == report.coverage.items[-1].article_number


def test_v1_0_never_carries_passages(tmp_path):
    report = assemble(tmp_path, "1.0", lambda ids: [ClausePassage("x", a_passage())])
    assert type(report) is ContractReviewReport and "reference_passages" not in report.model_dump(mode="json")


def test_a_stored_v1_1_report_without_the_field_still_opens(tmp_path):
    report = assemble(tmp_path, "1.1", lambda ids: [])
    stored = report.model_dump(mode="json")
    del stored["reference_passages"]                              # exactly what a report saved before Cloud-4G looks like
    reopened = ContractReviewReportV1_1.model_validate(stored)
    assert reopened.reference_passages == [] and reopened.coverage == report.coverage


def test_the_report_schema_refuses_unverifiable_or_misleading_passages(tmp_path):
    base = assemble(tmp_path, "1.1", lambda ids: []).model_dump(mode="json")
    bad_finding = {**base, "reference_passages": [a_passage(finding_id="finding-99").model_dump(mode="json")]}
    other_corpus = {**base, "reference_passages": [a_passage(corpus_version="another").model_dump(mode="json")]}
    duplicate = {**base, "reference_passages": [a_passage().model_dump(mode="json")] * 2}
    for payload in (bad_finding, other_corpus, duplicate):
        with pytest.raises(ValidationError):
            ContractReviewReportV1_1.model_validate(payload)
    with pytest.raises(ValidationError):
        a_passage(applicability="verified")                      # the label can never be upgraded
    with pytest.raises(ValidationError):
        a_passage(source_url="http://insecure.example/x")
    with pytest.raises(ValidationError):
        ReferencePassage.model_validate({**a_passage().model_dump(mode="json"), "independent_citation_eligible": True})


def test_the_digest_covers_the_passages(tmp_path):
    from app.integrations.ai.provenance import report_digest

    plain = assemble(tmp_path, "1.1", lambda ids: [])
    with_passage = assemble(tmp_path / "second", "1.1", lambda ids: [ClausePassage(ids[0], a_passage())])
    assert report_digest(plain.model_dump(mode="json")) != report_digest(with_passage.model_dump(mode="json"))


def test_a_pure_message_with_references_is_still_a_closed_child_message():
    from app.workers.bounded_ai import classify_child_message

    assert classify_child_message({"candidate": {}, "evidence": {}, "references": {}}) == "final"
    assert classify_child_message({"candidate": {}, "evidence": {}, "coverage": {}, "references": {}}) == "final"
    with pytest.raises(ProvenanceError):
        classify_child_message({"candidate": {}, "evidence": {}, "references": {}, "passages": {}})


def test_the_published_examples_validate_and_carry_only_unverified_references():
    path = Path(__file__).resolve().parents[3] / "docs/api/examples/review-v1.1.reference-passages.synthetic.json"
    examples = json.loads(path.read_text(encoding="utf-8"))
    assert set(examples) == {"termination_example", "deposit_example"}
    for report in examples.values():
        model = ContractReviewReportV1_1.model_validate(report)
        assert model.reference_passages and all(p.applicability == "not_verified" for p in model.reference_passages)
        assert all(f.legal_references == [] for f in model.findings)


# ---- storage and read path (GET /reviews/{id}, history) ---------------------------------------------------------------

def test_stored_reports_with_and_without_passages_are_read_back_unchanged(tmp_path):
    from app.core.review_config import ReviewSettings
    from app.services.reviews import ReviewService
    from app.tests.test_review_api_versions import Repo, row

    with_passage = assemble(tmp_path / "a", "1.1", lambda ids: [ClausePassage(ids[0], a_passage())])
    old = assemble(tmp_path / "b", "1.1", lambda ids: [])
    old_json = old.model_dump(mode="json")
    del old_json["reference_passages"]                              # a report persisted before Cloud-4G
    contract = uuid4()
    status = "completed" if with_passage.input_quality == "acceptable" else "needs_attention"
    new_row, old_row = row(with_passage, status, contract), row(old, status, contract)
    old_row["report"] = old_json
    service = ReviewService(Repo([new_row, old_row]), ReviewSettings())
    from uuid import UUID

    new_read = service.get(uuid4(), UUID(new_row["review_id"]))
    old_read = service.get(uuid4(), UUID(old_row["review_id"]))
    assert new_read.report.model_dump(mode="json") == new_row["report"]            # passages survive the read path byte for byte
    assert new_read.report.reference_passages[0].applicability == "not_verified"
    assert old_read.report.model_dump(mode="json") == {**old_json, "reference_passages": []}   # the only difference is the empty default
    assert [type(i.report) for i in service.history(uuid4(), contract, 20, 0).items] == [ContractReviewReportV1_1] * 2


def test_the_report_digest_is_over_plain_json_types_that_postgres_canonicalizes_identically(tmp_path):
    """finish_review_job compares the receipt digest with safenest_private.canonical_review_json(report) (migration 0014): strings, integers,
    booleans, null, arrays and objects only. The passages must stay inside that vocabulary (no floats, no non-JSON types)."""
    report = assemble(tmp_path, "1.1", lambda ids: [ClausePassage(ids[0], a_passage(excerpt_truncated=True))])
    data = report.model_dump(mode="json")

    def kinds(value, found):
        found.add(type(value).__name__)
        for child in (value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()):
            kinds(child, found)
        return found

    assert kinds(data["reference_passages"], set()) <= {"dict", "list", "str", "int", "bool", "NoneType"}


_ = uuid4  # keep import used for fixtures that mint identifiers
