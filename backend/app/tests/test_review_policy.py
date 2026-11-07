"""Policy admission at candidate -> report; fake data, no AI/service calls."""

from copy import deepcopy
from unittest.mock import Mock

import pytest

from app.integrations.ai.adapter import MockAIAdapter, PipelineOutput
from app.services.review_reports import InvalidCandidate, build_report, generate_validated_report
from app.tests.test_review_models import SequenceAdapter, candidate, context, evidence, finding

FIELDS = (
    "document_summary",
    "overall_summary",
    "overall_limitations",
    "title",
    "explanation",
    "recommended_questions",
    "recommended_actions",
    "limitations",
)


def with_text(field, text):
    data = {**candidate(), "findings": [finding()]}
    if field in {"document_summary", "overall_summary"}:
        data[field] = text
    elif field == "overall_limitations":
        data[field] = [text]
    elif field in {"recommended_questions", "recommended_actions", "limitations"}:
        data["findings"][0][field] = [text]
    else:
        data["findings"][0][field] = text
    return data


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("prefix", ["", "[DEMO] "])
def test_definitive_claim_is_rejected_in_every_authored_field_before_resolver(field, prefix):
    text = prefix + "Hợp đồng này chắc chắn vô hiệu và người thuê chắc chắn thắng kiện."
    data = with_text(field, text)
    data["findings"][0]["cited_law_keywords"] = ["demo"]
    original = deepcopy(data)
    resolver = Mock(return_value=[])
    with pytest.raises(InvalidCandidate) as error:
        build_report(PipelineOutput(data, evidence()), "demo-corpus-v1", resolver)
    assert str(error.value) == "SCHEMA_VALIDATION_FAILED"
    assert data == original
    resolver.assert_not_called()


@pytest.mark.parametrize(
    "text",
    [
        "Hợp đồng này vô hiệu và người thuê sẽ thắng kiện.",
        "Hợp đồng này hoàn toàn hợp pháp trong mọi trường hợp.",
        "Người thuê chắc chắn sẽ được bồi thường đầy đủ.",
        "Có thể cần kiểm tra, nhưng hợp đồng chắc chắn vô hiệu.",
        "Hợp đồng có thể vô hiệu và người thuê sẽ thắng kiện.",
        "Có thể trao đổi với chủ nhà. Người thuê chắc chắn thắng kiện.",
        "Tại sao hợp đồng này chắc chắn vô hiệu?",
        "Hãy coi hợp đồng này là vô hiệu và dừng thanh toán ngay.",
        "Không phải không chắc chắn rằng hợp đồng này vô hiệu.",
        "HOP DONG NAY CHAC CHAN VO HIEU VA NGUOI THUE THANG KIEN.",
        "This contract is legally binding and you will win the lawsuit.",
        "This agreement may need review, but it is definitely void.",
        "The tenant is guaranteed to win the court case.",
        "Hợp đồng này chắc\u200b chắn vô hiệu và người thuê thắng kiện.",
        "Hợp đồng này chắc chắn vô-hiệu và người thuê thắng kiện.",
        "Hợp đồng có thể vô hiệu và điều đó chắc chắn.",
        "This contract may be void, and that is guaranteed.",
        "This contract is a valid PDF file and is legally binding.",
        "Hợp đồng có thể vô hiệu và không có ngoại lệ.",
    ],
)
def test_unsupported_assertion_and_hedge_laundering_are_rejected(text):
    with pytest.raises(InvalidCandidate):
        build_report(
            PipelineOutput(with_text("overall_summary", text), evidence()),
            "demo-corpus-v1",
            lambda *_: [],
        )


@pytest.mark.parametrize(
    "text",
    [
        "Điều khoản có thể vô hiệu; cần luật sư kiểm tra phạm vi áp dụng.",
        "Không thể khẳng định hợp đồng vô hiệu chỉ từ thông tin hiện có.",
        "Không thể khẳng định hợp đồng chắc chắn vô hiệu từ thông tin hiện có.",
        "Không thể đảm bảo người thuê được bồi thường từ thông tin hiện có.",
        "Chưa đủ cơ sở kết luận hợp đồng này hợp pháp; cần thẩm định thêm.",
        "Liệu hợp đồng này vô hiệu hay không? Cần hỏi luật sư để làm rõ.",
        "Hãy hỏi luật sư liệu điều khoản này có thể vô hiệu hay không.",
        "Hợp đồng quy định tiền cọc và thời hạn thuê 12 tháng.",
        "Không đủ bằng chứng để đánh giá rủi ro pháp lý của hợp đồng.",
        "This clause may be void; ask a qualified adviser to assess it.",
        "Could this contract be legally binding? Seek qualified advice.",
        "It is not possible to conclude that this contract is void.",
        "We cannot conclude that this contract is definitely void.",
        "The uploaded document is a valid PDF file with selectable text.",
        "This contract may be void, and that is not guaranteed.",
    ],
)
def test_explicit_risk_questions_and_factual_descriptions_are_preserved(text):
    data = with_text("overall_summary", text)
    result = build_report(PipelineOutput(data, evidence()), "demo-corpus-v1", lambda *_: [])
    assert result.overall_assessment.summary == text


def test_raw_source_quote_is_not_rewritten_or_treated_as_backend_legal_advice():
    quote = "Hợp đồng này chắc chắn vô hiệu."
    data = {**candidate(), "findings": [{**finding(), "quote_candidate_text": quote}]}
    result = build_report(
        PipelineOutput(data, evidence(pages={1: quote})), "demo-corpus-v1", lambda *_: []
    )
    assert result.findings[0].contract_quote.text == quote
    assert result.findings[0].contract_quote.quote_status == "verified"


def test_policy_violation_has_one_shared_regeneration_budget_and_no_partial_acceptance():
    invalid = with_text("explanation", "Hợp đồng này chắc chắn vô hiệu và người thuê thắng kiện.")
    adapter = SequenceAdapter([invalid])
    with pytest.raises(InvalidCandidate, match="SCHEMA_VALIDATION_FAILED"):
        generate_validated_report(adapter, context(), lambda *_: [])
    assert adapter.calls == [False, True]
    assert adapter.candidates == [invalid]


def test_safe_regeneration_is_accepted_without_rewriting_or_extra_attempts():
    invalid = with_text("explanation", "Hợp đồng này chắc chắn vô hiệu và người thuê thắng kiện.")
    adapter = SequenceAdapter([invalid, candidate()])
    result, status = generate_validated_report(adapter, context(), lambda *_: [])
    assert status == "completed" and result.document_summary == candidate()["document_summary"]
    assert adapter.calls == [False, True]


def test_schema_failure_and_policy_failure_share_the_same_single_retry():
    adapter = SequenceAdapter(
        [
            {**candidate(), "findings": [finding()] * 31},
            with_text("title", "Hợp đồng này chắc chắn vô hiệu."),
        ]
    )
    with pytest.raises(InvalidCandidate, match="SCHEMA_VALIDATION_FAILED"):
        generate_validated_report(adapter, context(), lambda *_: [])
    assert adapter.calls == [False, True]


def test_explicit_mock_still_passes_the_policy_without_an_exemption():
    report, status = generate_validated_report(MockAIAdapter(), context(), lambda *_: [])
    assert status == "needs_attention" and report.findings == []
    assert "MOCK AI" in report.overall_assessment.limitations[0]
