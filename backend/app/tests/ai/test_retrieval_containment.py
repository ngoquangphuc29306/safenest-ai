"""Phase 2A/2B: a retrieval failure must never cost the contract-only report; offline doubles only."""

from __future__ import annotations

import httpx
import pytest
from pydantic import ValidationError

from app.integrations.ai.gemini_embedding import GeminiEmbeddingError
from app.repositories.legal_vectors import LegalVectorStoreError
from app.schemas.legal_retrieval import RetrievedCandidate
from app.services.legal_retrieval import fuse_candidates
from app.services.mvp_contract_review import MvpContractReviewService
from app.tests.ai.test_mvp_contract_review import Generator, Retrieval, extraction

SECRET = "SECRET-DETAIL-MUST-NOT-LEAK"
TEXT = "Điều 5. Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
TWO_CLAUSES = (
    "Điều 5. Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc.\n\n"
    "Điều 6. Tiền đặt cọc được giữ lại nếu bên thuê vi phạm."
)
QUERIES = [
    "Tiền đặt cọc được hoàn trả trong trường hợp nào?",
    "Tiền đặt cọc có thể bị giữ lại khi nào?",
    "Tiền đặt cọc được xử lý ra sao khi kết thúc?",
]


def _fuse_value_error() -> Exception:
    try:
        fuse_candidates("ns", {"dense": [{"chunk_id": "x", "payload": {}}]})
    except ValueError as exc:
        return exc
    raise AssertionError("fuse_candidates accepted a malformed row")


def _validation_error() -> Exception:
    try:
        RetrievedCandidate.model_validate({})
    except ValidationError as exc:
        return exc
    raise AssertionError("empty candidate accepted")


SERVICE_ERRORS = [
    pytest.param(GeminiEmbeddingError("provider_timeout"), "retrieve", id="embedding-timeout"),
    pytest.param(LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED"), "retrieve", id="store-retry-exhausted"),
    pytest.param(LegalVectorStoreError("DATABASE_EVIDENCE_READ_FAILED"), "expand", id="store-evidence-read"),
    pytest.param(httpx.ReadTimeout(SECRET), "retrieve", id="httpx-timeout"),
]
DATA_ERRORS = [
    pytest.param(_fuse_value_error(), "retrieve", id="malformed-row-value-error"),
    pytest.param(KeyError("chunks"), "expand", id="missing-key"),
    pytest.param(TypeError(SECRET), "retrieve", id="none-rows"),
    pytest.param(_validation_error(), "expand", id="validation-error"),
]


class Scripted(Retrieval):
    """Fails on the scripted calls; ``None`` entries behave like an ordinary empty result."""

    def __init__(self, script, where="retrieve"):
        super().__init__()
        self.script, self.where, self.calls = list(script), where, 0

    def _step(self, where):
        if where != self.where:
            return
        step = self.script[min(self.calls - 1, len(self.script) - 1)]
        if step is not None:
            raise step

    def retrieve(self, query):
        self.calls += 1
        self._step("retrieve")
        return super().retrieve(query)

    def expand(self, candidates):
        if self.where == "expand":
            self.calls += 1
        self._step("expand")
        return super().expand(candidates)


def _review(text, retrieval, queries=QUERIES):
    return MvpContractReviewService(Generator(["deposit"], queries), retrieval).review_extraction(
        extraction(text))


def _baseline_risks(text, queries=QUERIES):
    return [r.model_dump() for item in _review(text, Retrieval(), queries).items
            for r in item.potential_risks]


def _failing(exc, where):
    class Failing(Retrieval):
        def retrieve(self, query):
            if where == "retrieve":
                raise exc
            return [object()]          # reaches expand

        def expand(self, candidates):
            raise exc
    return Failing()


def _assert_contract_only_intact(report, baseline):
    item = report.items[0]
    assert [r.model_dump() for r in item.potential_risks] == baseline
    assert item.potential_risks, "baseline must contain a risk for the test to mean anything"
    assert not item.legal_references and not item.reference_contexts
    assert item.legal_context_status == "no_validated_reference"
    assert SECRET not in report.model_dump_json()


@pytest.mark.parametrize(("exc", "where"), SERVICE_ERRORS)
def test_service_error_keeps_contract_only_report(exc, where):
    report = _review(TEXT, _failing(exc, where))
    _assert_contract_only_intact(report, _baseline_risks(TEXT))
    item = report.items[0]
    assert "RETRIEVAL_SERVICE_UNAVAILABLE" in item.review_flags
    assert item.query_attempts[0].outcome == "abstain"


@pytest.mark.parametrize(("exc", "where"), DATA_ERRORS)
def test_data_error_keeps_contract_only_report(exc, where):
    report = _review(TEXT, _failing(exc, where))
    _assert_contract_only_intact(report, _baseline_risks(TEXT))
    item = report.items[0]
    assert "RETRIEVAL_DATA_INVALID" in item.review_flags
    assert "RETRIEVAL_SERVICE_UNAVAILABLE" not in item.review_flags
    assert item.query_attempts[0].outcome == "abstain"


def test_programming_error_is_not_hidden():
    with pytest.raises(AttributeError):
        _review(TEXT, _failing(AttributeError("bug"), "retrieve"))


def test_two_consecutive_service_errors_stop_later_retrieval():
    retrieval = Scripted([LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")])
    report = _review(TWO_CLAUSES, retrieval)
    assert retrieval.calls == 2                       # no third call, in this or the next clause
    first, second = report.items
    assert [a.outcome for a in first.query_attempts] == ["abstain", "abstain", "budget_blocked"]
    assert [a.outcome for a in second.query_attempts] == ["budget_blocked"] * 3
    assert "RETRIEVAL_CIRCUIT_OPEN" in first.review_flags
    assert "RETRIEVAL_CIRCUIT_OPEN" in second.review_flags
    assert first.potential_risks and second.potential_risks      # contract-only report intact
    assert all(not i.legal_references and not i.reference_contexts for i in report.items)


def test_a_completed_empty_query_resets_the_counter():
    err = LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")
    retrieval = Scripted([err, None, err])
    report = _review(TEXT, retrieval)
    assert retrieval.calls == 3
    assert [a.outcome for a in report.items[0].query_attempts] == ["abstain", "abstain", "abstain"]
    assert "RETRIEVAL_CIRCUIT_OPEN" not in report.items[0].review_flags


def test_data_errors_neither_count_nor_open_the_circuit():
    retrieval = Scripted([ValueError("bad row")] * 3)
    report = _review(TEXT, retrieval)
    assert retrieval.calls == 3
    assert "RETRIEVAL_CIRCUIT_OPEN" not in report.items[0].review_flags


def test_data_error_between_service_errors_does_not_reset_the_counter():
    err = LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")
    retrieval = Scripted([err, ValueError("bad row"), err])
    _review(TEXT, retrieval)
    assert retrieval.calls == 3                       # 2 service errors were not consecutive-reset by data error
    retrieval = Scripted([err, ValueError("bad row"), err, err])
    report = _review(TWO_CLAUSES, retrieval)
    assert retrieval.calls == 3                       # err, bad, err => open after the 2nd service error
    assert "RETRIEVAL_CIRCUIT_OPEN" in report.items[1].review_flags


def test_logging_names_only_the_error_category(caplog):
    caplog.set_level("WARNING")
    _review(TEXT, _failing(httpx.ReadTimeout(SECRET), "retrieve"))
    assert any("retrieval_error" in r.getMessage() for r in caplog.records)
    assert SECRET not in caplog.text
