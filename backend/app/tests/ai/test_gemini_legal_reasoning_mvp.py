"""Offline checks for the bounded real-provider contract and report grounding."""

import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.integrations.ai.gemini_legal_reasoning import (
    GeminiLegalReasoner,
    GeminiReasoningCandidate,
    GeminiReasoningError,
    GeminiReasoningSettings,
    RiskSelectionResult,
    reasoning_transport_schema,
)
from app.integrations.ai.runtime import GeminiRuntime
from app.schemas.contract_legal_queries import ContractClause, LegalQuery, LegalQueryGeneration
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.schemas.legal_chunker import SourceSpan
from app.schemas.mvp_contract_review import MvpLegalReference, MvpPotentialRisk, MvpReferenceContext
from app.services.legal_reasoning_mvp import reason_from_contract, validate_gemini_reasoning
from app.services.mvp_contract_review import MvpContractReviewService


def clause():
    text = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
    return ContractClause(
        clause_id="clause-6", contract_id=uuid4(), source_text=text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(text),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{
            "page_number": 1, "block_index": 0, "start_offset": 0,
            "end_offset": len(text), "source_text": text, "source_sha256": "a" * 64,
        }],
    )


def risks(source):
    return reason_from_contract(source, ["deposit"],
                                {"deposit": ("Tiền đặt cọc",)},
                                {"deposit": ("Cần làm rõ hoàn cọc.", ("Hoàn cọc khi nào?",))})[0]


def candidate(source_quote=None, *, legal_notes=None):
    return GeminiReasoningCandidate(
        status="ready", explanation="Điều khoản nói về việc hoàn tiền cọc khi hết hợp đồng.",
        risks=[{
            "issue_code": "deposit",
            "exact_quote": source_quote or "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc.",
            "description": "Có thể cần làm rõ cách hoàn tiền cọc.",
            "reason": "Điều khoản nêu điều kiện khi hợp đồng kết thúc.",
        }],
        unclear_points=["Chưa nêu thời điểm chuyển lại tiền cọc."],
        questions=["Chủ trọ hoàn cọc trong bao lâu?"],
        legal_notes=legal_notes or [],
    )


def synthetic_risk_case(source_text, issue_code, description, reason):
    source = ContractClause(
        clause_id="synthetic-risk", contract_id=uuid4(), source_text=source_text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(source_text),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{
            "page_number": 1, "block_index": 0, "start_offset": 0,
            "end_offset": len(source_text), "source_text": source_text,
            "source_sha256": "a" * 64,
        }],
    )
    grounded = reason_from_contract(
        source, [issue_code], {issue_code: (source_text,)},
        {issue_code: ("Cần làm rõ điều khoản.", ("Điều khoản áp dụng thế nào?",))},
    )[0]
    proposal = GeminiReasoningCandidate(
        status="uncertain", explanation="Điều khoản cần được hỏi rõ trước khi ký.",
        risks=[{"issue_code": issue_code, "exact_quote": source_text,
                "description": description, "reason": reason}],
        questions=["Điều kiện áp dụng trong hợp đồng là gì?"], legal_notes=[],
    )
    return source, proposal, grounded


def conditional_reference_case(*, observation: str, quote: str | None = None,
                               reference_index: int = 0):
    source_text = "Bên thuê có thể đơn phương chấm dứt hợp đồng khi báo trước."
    source = ContractClause(
        clause_id="synthetic-termination", contract_id=uuid4(), source_text=source_text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(source_text),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{
            "page_number": 1, "block_index": 0, "start_offset": 0,
            "end_offset": len(source_text), "source_text": source_text,
            "source_sha256": "a" * 64,
        }],
    )
    exact_quote = (
        "Trong thời hạn thuê nhà, bên cho thuê không được đơn phương chấm dứt "
        "hợp đồng và thu hồi nhà, trừ trường hợp tại khoản 2."
    )
    reference = MvpReferenceContext(
        namespace_id="namespace", chunk_id="chunk", document_id="document",
        source_sha256="b" * 64, scope_id="scope",
        source_span=SourceSpan(block_index=0, start=0, end=len(exact_quote)),
        excerpt=exact_quote,
    )
    proposal = GeminiReasoningCandidate(
        status="uncertain", explanation="Điều khoản đề cập quyền chấm dứt hợp đồng khi báo trước.",
        risks=[{
            "issue_code": "termination", "exact_quote": source_text,
            "description": "Cần làm rõ điều kiện chấm dứt hợp đồng.",
            "reason": "Điều khoản có yêu cầu báo trước khi chấm dứt.",
        }],
        questions=["Cần báo trước trong bao lâu?"],
        legal_notes=[{
            "reference_index": reference_index,
            "exact_quote": quote or exact_quote,
            "observation": observation,
        }],
    )
    grounded = reason_from_contract(
        source, ["termination"], {"termination": ("đơn phương chấm dứt",)},
        {"termination": ("Cần làm rõ chấm dứt hợp đồng.", ("Báo trước khi nào?",))},
    )[0]
    return source, proposal, grounded, reference


def test_compact_schema_and_one_request_per_operation_with_mocked_sdk():
    source = clause()
    seen = []
    raw_responses = []

    class Models:
        def count_tokens(self, **kwargs):
            seen.append(("count", kwargs))
            return SimpleNamespace(total_tokens=120)

        def generate_content(self, **kwargs):
            seen.append(("generate", kwargs))
            return SimpleNamespace(
                text=candidate().model_dump_json(),
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(value="STOP"))],
                usage_metadata=SimpleNamespace(prompt_token_count=120, candidates_token_count=150),
            )

    provider = GeminiLegalReasoner(
        GeminiReasoningSettings(api_key="offline-placeholder", model="gemini-3.5-flash-lite"),
        client=SimpleNamespace(models=Models()),
        runtime=GeminiRuntime(event_sink=lambda _event: None),
        on_response=lambda *response: raw_responses.append(response),
    )
    result = provider.generate(source, risks(source), [])

    assert result.request_count == 2
    assert (result.input_tokens, result.output_tokens) == (120, 150)
    assert result.correlation_id
    assert raw_responses == [("legal_reasoning_generation", candidate().model_dump_json(), "STOP", 120, 150)]
    assert [kind for kind, _ in seen] == ["count", "generate"]
    prompt = seen[0][1]["contents"]
    assert "Distinguish a right shared by either party" in prompt
    assert "do not state an unstated deduction or event as fact" in prompt
    config = seen[1][1]["config"]
    assert config.response_json_schema == reasoning_transport_schema()
    assert config.response_mime_type == "application/json"
    assert config.temperature is None
    assert "$defs" not in json.dumps(reasoning_transport_schema())
    assert "response_schema" not in config.model_dump(exclude_none=True)


def test_invalid_json_is_rejected_without_extra_request():
    class Models:
        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=80)

        def generate_content(self, **_kwargs):
            return SimpleNamespace(
                text="{invalid", candidates=[SimpleNamespace(finish_reason="STOP")],
            )

    provider = GeminiLegalReasoner(
        GeminiReasoningSettings(api_key="offline-placeholder", model="gemini-3.5-flash-lite"),
        client=SimpleNamespace(models=Models()),
        runtime=GeminiRuntime(event_sink=lambda _event: None),
    )
    with pytest.raises(GeminiReasoningError) as error:
        provider.generate(clause(), risks(clause()), [])
    assert error.value.category == "provider_invalid_response"
    assert error.value.request_count == 2


def test_raw_proposal_callback_runs_before_dto_validation():
    raw_proposals = []

    class Models:
        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=80)

        def generate_content(self, **_kwargs):
            return SimpleNamespace(
                text='{"legal_notes":[{"reference_index":9}]}',
                candidates=[SimpleNamespace(finish_reason="STOP")],
            )

    provider = GeminiLegalReasoner(
        GeminiReasoningSettings(api_key="offline-placeholder", model="gemini-3.5-flash-lite"),
        client=SimpleNamespace(models=Models()),
        runtime=GeminiRuntime(event_sink=lambda _event: None),
        on_response=lambda *response: raw_proposals.append(response),
    )
    with pytest.raises(GeminiReasoningError) as error:
        provider.generate(clause(), risks(clause()), [])

    assert error.value.category == "provider_invalid_response"
    assert error.value.request_count == 2
    assert raw_proposals[0][0:2] == (
        "legal_reasoning_generation", '{"legal_notes":[{"reference_index":9}]}',
    )


def test_quote_grounding_and_fake_reference_are_rejected():
    source = clause()
    grounded = risks(source)
    with pytest.raises(ValueError, match="source_quote_invalid"):
        validate_gemini_reasoning(source, candidate("Tiền cọc sẽ mất toàn bộ."), grounded, [])
    fake_note = {
        "reference_index": 0,
        "exact_quote": "Khoản tiền cọc có thể hoàn trả.",
        "observation": "Khoản tiền cọc có thể hoàn trả.",
    }
    with pytest.raises(ValueError, match="reference_index_invalid"):
        validate_gemini_reasoning(source, candidate(legal_notes=[fake_note]), grounded, [])


def test_validated_reference_note_keeps_backend_reference_binding():
    source = clause()
    reference = MvpLegalReference(
        document_id="doc-1", source_sha256="b" * 64, scope_id="scope-1",
        source_span=SourceSpan(block_index=0, start=0, end=37),
        excerpt="Khoản tiền cọc có thể hoàn trả theo thỏa thuận.",
    )
    note = {"reference_index": 0, "exact_quote": "Khoản tiền cọc có thể hoàn trả",
            "observation": "Tài liệu có đoạn Khoản tiền cọc có thể hoàn trả."}
    bound_risks, observations = validate_gemini_reasoning(
        source, candidate(legal_notes=[note]), risks(source), [reference],
    )
    assert bound_risks[0].source_spans[0].source_sha256 == "a" * 64
    assert observations[0].reference_index == 0
    assert observations[0].legal_status == "Chưa xác minh hiệu lực pháp lý"


def test_source_checked_note_is_labeled_and_bound_without_fabricated_law_id():
    source = clause()
    reference = MvpReferenceContext(
        namespace_id="namespace", chunk_id="chunk", document_id="doc-1",
        source_sha256="b" * 64, scope_id="scope-1",
        source_span=SourceSpan(block_index=0, start=0, end=45),
        excerpt="Khoản tiền cọc có thể hoàn trả theo thỏa thuận.",
    )
    note = {"reference_index": 0, "exact_quote": "Khoản tiền cọc có thể hoàn trả",
            "observation": "Tài liệu có đoạn Khoản tiền cọc có thể hoàn trả."}
    _, observations = validate_gemini_reasoning(
        source, candidate(legal_notes=[note]), risks(source), [reference],
    )
    assert observations[0].basis == "source_checked_reference"
    assert observations[0].document_id == reference.document_id
    assert observations[0].legal_status == reference.legal_status
    fabricated = {**note, "observation": "Theo Điều 12, Khoản tiền cọc có thể hoàn trả."}
    with pytest.raises(ValueError, match="reference_claim_unsupported"):
        validate_gemini_reasoning(source, candidate(legal_notes=[fabricated]), risks(source),
                                  [reference])


def test_reference_note_can_paraphrase_without_repeating_exact_quote():
    observation = (
        "Tài liệu nêu bên cho thuê không được đơn phương chấm dứt hợp đồng và thu hồi nhà "
        "trong thời hạn thuê, trừ ngoại lệ tại khoản 2; chưa có nội dung khoản 2 ở đây."
    )
    source, proposal, grounded, reference = conditional_reference_case(observation=observation)

    bound_risks, observations = validate_gemini_reasoning(
        source, proposal, grounded, [reference],
    )

    assert len(bound_risks) == 1
    assert len(observations) == 1
    assert proposal.legal_notes[0].exact_quote not in observations[0].observation
    assert observations[0].exact_quote == reference.excerpt
    assert observations[0].document_id == reference.document_id
    assert observations[0].source_sha256 == reference.source_sha256
    assert observations[0].basis == "source_checked_reference"
    assert observations[0].legal_status == reference.legal_status


def test_source_backed_actor_paraphrase_is_allowed():
    observation = (
        "Tài liệu nêu chủ nhà không được đơn phương chấm dứt hợp đồng và thu hồi nhà "
        "trong thời hạn thuê, trừ ngoại lệ tại khoản 2; chưa có nội dung khoản 2 ở đây."
    )
    source, proposal, grounded, reference = conditional_reference_case(observation=observation)
    _, observations = validate_gemini_reasoning(source, proposal, grounded, [reference])
    assert len(observations) == 1


@pytest.mark.parametrize(("observation", "error_code"), [
    (
        "Tài liệu nêu bên cho thuê không được đơn phương chấm dứt hợp đồng "
        "và thu hồi nhà trong thời hạn thuê.",
        "reasoning_reference_qualifier_omitted",
    ),
    (
        "Tài liệu nêu bên cho thuê không được đơn phương chấm dứt hợp đồng "
        "và thu hồi nhà, trừ ngoại lệ tại khoản 2.",
        "reasoning_reference_qualifier_omitted",
    ),
    (
        "Tài liệu nêu bên thuê không được đơn phương chấm dứt hợp đồng "
        "và thu hồi nhà trong thời hạn thuê, trừ ngoại lệ tại khoản 2.",
        "reasoning_reference_claim_unsupported",
    ),
    (
        "Tài liệu nêu bên cho thuê không được đơn phương chấm dứt hợp đồng "
        "và thu hồi nhà trong mọi trường hợp.",
        "reasoning_reference_claim_unsupported",
    ),
    (
        "Tài liệu nêu bên cho thuê không được tăng giá trong thời hạn thuê, "
        "trừ ngoại lệ tại khoản 2.",
        "reasoning_reference_claim_unsupported",
    ),
    (
        "Tài liệu nêu theo Điều 999, bên cho thuê không được đơn phương chấm dứt "
        "và thu hồi nhà trong thời hạn thuê, trừ ngoại lệ tại khoản 2.",
        "reasoning_reference_claim_unsupported",
    ),
    (
        "Tài liệu nêu bên cho thuê không được đơn phương chấm dứt hợp đồng "
        "trong 30 ngày, trừ ngoại lệ tại khoản 2.",
        "reasoning_reference_claim_unsupported",
    ),
])
def test_reference_observation_rejects_scope_change_or_unsupported_claim(observation, error_code):
    source, proposal, grounded, reference = conditional_reference_case(observation=observation)
    with pytest.raises(ValueError, match=error_code):
        validate_gemini_reasoning(source, proposal, grounded, [reference])


@pytest.mark.parametrize(("quote", "reference_index", "error_code"), [
    ("Nguồn không có câu này về chấm dứt hợp đồng.", 0, "reasoning_reference_quote_invalid"),
    (None, 1, "reasoning_reference_index_invalid"),
])
def test_reference_quote_and_index_have_separate_rejection_codes(quote, reference_index, error_code):
    observation = (
        "Tài liệu nêu bên cho thuê không được đơn phương chấm dứt hợp đồng "
        "trong thời hạn thuê, trừ ngoại lệ tại khoản 2."
    )
    source, proposal, grounded, reference = conditional_reference_case(
        observation=observation, quote=quote, reference_index=reference_index,
    )
    with pytest.raises(ValueError, match=error_code):
        validate_gemini_reasoning(source, proposal, grounded, [reference])


def test_quote_cannot_drop_an_exception_from_the_same_source_sentence():
    observation = (
        "Tài liệu nêu bên cho thuê không được đơn phương chấm dứt hợp đồng "
        "và thu hồi nhà trong thời hạn thuê, trừ ngoại lệ tại khoản 2."
    )
    shortened_quote = (
        "Trong thời hạn thuê nhà, bên cho thuê không được đơn phương chấm dứt "
        "hợp đồng và thu hồi nhà"
    )
    source, proposal, grounded, reference = conditional_reference_case(
        observation=observation, quote=shortened_quote,
    )
    with pytest.raises(ValueError, match="reasoning_reference_quote_omits_qualifier"):
        validate_gemini_reasoning(source, proposal, grounded, [reference])


@pytest.mark.parametrize(("source_text", "issue_code", "valid_actor", "wrong_actor"), [
    ("Bên nào vi phạm có thể chấm dứt hợp đồng.", "termination",
     "Bên vi phạm có thể chấm dứt hợp đồng.", "Bên thuê có thể chấm dứt hợp đồng."),
    ("Mỗi bên có thể yêu cầu bồi thường khi bị thiệt hại.", "compensation",
     "Mỗi bên có thể yêu cầu bồi thường khi bị thiệt hại.",
     "Chủ nhà có thể yêu cầu bồi thường khi bị thiệt hại."),
    ("Bên thuê được chấm dứt hợp đồng nếu chủ nhà không sửa chữa.", "termination",
     "Bên thuê được chấm dứt hợp đồng nếu chủ nhà không sửa chữa.",
     "Chủ nhà được chấm dứt hợp đồng nếu bên thuê không sửa chữa."),
    ("Bên cho thuê được vào phòng khi bên thuê đồng ý.", "privacy",
     "Chủ nhà được vào phòng khi bên thuê đồng ý.",
     "Bên thuê được vào phòng khi chủ nhà đồng ý."),
])
def test_actor_scope_uses_each_contract_source(source_text, issue_code, valid_actor, wrong_actor):
    source, proposal, grounded = synthetic_risk_case(
        source_text, issue_code, "Cần hỏi rõ quyền theo điều khoản.", valid_actor,
    )
    assert len(validate_gemini_reasoning(source, proposal, grounded, [])[0]) == 1
    wrong = proposal.model_copy(update={"risks": [
        proposal.risks[0].model_copy(update={"reason": wrong_actor}),
    ]})
    with pytest.raises(ValueError, match="reasoning_contract_actor_narrowed"):
        validate_gemini_reasoning(source, wrong, grounded, [])


def test_actor_mention_in_question_does_not_reject_neutral_risk():
    source, proposal, grounded = synthetic_risk_case(
        "Bên nào vi phạm có thể chấm dứt hợp đồng.", "termination",
        "Cần hỏi rõ quyền chấm dứt của bên còn lại.",
        "Bên thuê nên hỏi chủ nhà khi nào quyền chấm dứt được áp dụng.",
    )
    assert len(validate_gemini_reasoning(source, proposal, grounded, [])[0]) == 1


@pytest.mark.parametrize("days", [7, 15, 30, 60, None])
def test_notice_periods_do_not_require_fixture_wording(days):
    period = f"ít nhất {days} ngày" if days else "theo thỏa thuận"
    source, proposal, grounded = synthetic_risk_case(
        f"Bên thuê được chấm dứt hợp đồng nếu báo trước {period}.", "termination",
        "Cần làm rõ cách gửi thông báo chấm dứt.",
        "Điều khoản nêu quyền của bên thuê khi báo trước.",
    )
    assert len(validate_gemini_reasoning(source, proposal, grounded, [])[0]) == 1
    if days:
        invented = proposal.model_copy(update={"risks": [
            proposal.risks[0].model_copy(update={"reason": "Bên thuê phải báo trước 90 ngày."}),
        ]})
        with pytest.raises(ValueError, match="reasoning_unsupported_contract_claim"):
            validate_gemini_reasoning(source, invented, grounded, [])


@pytest.mark.parametrize(("source_text", "issue_code"), [
    ("Tiền cọc được hoàn nếu phòng còn nguyên trạng.", "deposit"),
    ("Bên thuê thanh toán tiền thuê vào đầu tháng.", "tenant_obligation"),
    ("Bên thuê thanh toán tiền điện vào cuối tháng.", "electricity"),
    ("Chủ nhà sửa chữa hư hỏng khi được báo.", "repair"),
    ("Bên thuê trả tiền nước theo đồng hồ.", "water"),
    ("Bên vi phạm bồi thường nếu gây tổn thất.", "compensation"),
])
def test_diverse_risks_keep_exact_grounding(source_text, issue_code):
    source, proposal, grounded = synthetic_risk_case(
        source_text, issue_code, "Cần làm rõ điều kiện và chi phí.",
        "Điều khoản nêu nghĩa vụ có điều kiện cần hỏi rõ.",
    )
    accepted, _ = validate_gemini_reasoning(source, proposal, grounded, [])
    assert accepted[0].source_spans[0].source_text == source_text
    assert accepted[0].source_spans[0].source_sha256 == "a" * 64


def test_unstated_deduction_as_fact_is_rejected_without_hard_coding_natural_wear():
    source, proposal, grounded = synthetic_risk_case(
        "Tiền cọc được hoàn nếu phòng còn nguyên trạng.", "deposit",
        "Cần hỏi rõ khoản cọc khi trả phòng.",
        "Tiền cọc đã bị khấu trừ vì dùng phòng.",
    )
    with pytest.raises(ValueError, match="reasoning_contract_inference_as_fact"):
        validate_gemini_reasoning(source, proposal, grounded, [])
    cautious = proposal.model_copy(update={"risks": [
        proposal.risks[0].model_copy(update={
            "reason": "Cần hỏi liệu tiền cọc có thể bị khấu trừ khi trả phòng.",
        }),
    ]})
    assert len(validate_gemini_reasoning(source, cautious, grounded, [])[0]) == 1


def test_multiple_conditions_and_unclear_relationship_remain_reviewable():
    source, proposal, grounded = synthetic_risk_case(
        "Bên thuê có thể chấm dứt nếu phòng hư hỏng và đã báo chủ nhà. "
        "Hai bên thống nhất cách thông báo trước khi trả phòng.",
        "termination", "Cần hỏi cách áp dụng thủ tục thông báo.",
        "Điều khoản nêu quyền có điều kiện của bên thuê.",
    )
    assert len(validate_gemini_reasoning(source, proposal, grounded, [])[0]) == 1
    generalized = proposal.model_copy(update={"risks": [
        proposal.risks[0].model_copy(update={
            "reason": "Bên thuê được chấm dứt trong mọi trường hợp.",
        }),
    ]})
    with pytest.raises(ValueError, match="reasoning_contract_condition_generalized"):
        validate_gemini_reasoning(source, generalized, grounded, [])


def test_conflicting_clauses_are_reported_as_uncertain_without_invented_resolution():
    source, proposal, grounded = synthetic_risk_case(
        "Bên thuê được chấm dứt hợp đồng sau khi báo trước. "
        "Bên thuê không được chấm dứt hợp đồng trước hạn.",
        "termination", "Cần làm rõ hai câu về quyền chấm dứt.",
        "Điều khoản có hai câu cần đối chiếu trước khi kết luận.",
    )
    accepted, _ = validate_gemini_reasoning(source, proposal, grounded, [])
    assert proposal.status == "uncertain"
    assert accepted[0].source_spans[0].source_text == source.source_text


@pytest.mark.parametrize("target", ["khoản 3", "điều 5", "điểm a"])
def test_missing_referenced_exception_is_checked_for_any_provision(target):
    excerpt = f"Bên cho thuê không được chấm dứt hợp đồng, trừ trường hợp tại {target}."
    source, proposal, grounded, reference = conditional_reference_case(
        observation=f"Tài liệu nêu bên cho thuê không được chấm dứt hợp đồng, "
                    f"trừ trường hợp tại {target}.",
    )
    reference = reference.model_copy(update={"excerpt": excerpt})
    note = proposal.legal_notes[0].model_copy(update={"exact_quote": excerpt})
    missing = proposal.model_copy(update={"legal_notes": [note]})
    with pytest.raises(ValueError, match="reasoning_reference_exception_context_missing"):
        validate_gemini_reasoning(source, missing, grounded, [reference])
    disclosed = note.model_copy(update={
        "observation": f"Tài liệu nêu bên cho thuê không được chấm dứt hợp đồng, "
                       f"trừ trường hợp tại {target}; chưa có nội dung {target} ở đây.",
    })
    accepted = proposal.model_copy(update={"legal_notes": [disclosed]})
    assert len(validate_gemini_reasoning(source, accepted, grounded, [reference])[1]) == 1
    invented = disclosed.model_copy(update={
        "observation": disclosed.observation + f" {target.capitalize()} gồm trường hợp đặc biệt.",
    })
    with pytest.raises(ValueError, match="reasoning_reference_exception_context_missing"):
        validate_gemini_reasoning(
            source, proposal.model_copy(update={"legal_notes": [invented]}),
            grounded, [reference],
        )


def _saved_live_reasoning_case():
    private_root = (Path(__file__).resolve().parents[3]
                    / "tests/fixtures/contracts/review_output/2.0-2.2")
    run = private_root / "final_rag_retest/raglive20261101b"
    required = [
        run / "raw_gemini_proposal.json", run / "selected_references.json",
        private_root / "multipage_e2e_20261101_result.json",
        private_root / "multipage_e2e_20261101_clauses.json",
    ]
    if any(not path.is_file() for path in required):
        pytest.skip("private live artifacts are unavailable")
    original = json.loads(required[2].read_text(encoding="utf-8"))
    item = next(value for value in original["report"]["items"]
                if "REFERENCE_CONTEXT_UNUSED" in value["review_flags"])
    saved_clauses = json.loads(required[3].read_text(encoding="utf-8"))
    source = ContractClause.model_validate(next(
        value for value in saved_clauses if value["clause_id"] == item["clause_id"]
    ))
    raw = json.loads(required[0].read_text(encoding="utf-8"))
    proposal = GeminiReasoningCandidate.model_validate_json(raw["raw_response_text"])
    references = [MvpReferenceContext.model_validate(value)
                  for value in json.loads(required[1].read_text(encoding="utf-8"))]
    grounded = [MvpPotentialRisk.model_validate(value) for value in item["potential_risks"]]

    return source, proposal, grounded, references


def test_saved_live_proposal_flags_human_review_defects_without_changing_source():
    source, proposal, grounded, references = _saved_live_reasoning_case()
    with pytest.raises(ValueError, match="reasoning_contract_actor_narrowed"):
        validate_gemini_reasoning(source, proposal, grounded, references)
    assert proposal.status == "uncertain"
    assert len(proposal.risks) == 3
    assert proposal.legal_notes[0].exact_quote in references[1].excerpt
    assert all(span.source_sha256 for risk in grounded for span in risk.source_spans)


def test_saved_clause_prompt_keeps_adjacent_notice_sentence_and_original_issue_anchors():
    source, _proposal, grounded, references = _saved_live_reasoning_case()
    sent = []

    class Models:
        def count_tokens(self, **kwargs):
            sent.append(kwargs["contents"])
            return SimpleNamespace(total_tokens=700)

        def generate_content(self, **kwargs):
            sent.append(kwargs["contents"])
            return SimpleNamespace(
                text="{}", candidates=[SimpleNamespace(finish_reason="STOP")],
            )

    provider = GeminiLegalReasoner(
        GeminiReasoningSettings(api_key="offline-placeholder", model="gemini-3.5-flash-lite"),
        client=SimpleNamespace(models=Models()),
        runtime=GeminiRuntime(event_sink=lambda _event: None),
    )
    with pytest.raises(GeminiReasoningError, match="provider_invalid_response"):
        provider.generate(source, grounded, references)

    assert len(sent) == 2 and sent[0] == sent[1]
    payload = json.loads(sent[0].split("Return JSON only.\n", 1)[1])
    assert payload["source_segments"] == [
        {"page": segment.page_number, "block": segment.block_index, "text": segment.source_text}
        for segment in source.source_segments
    ]
    assert "báo trước" in payload["source_segments"][0]["text"]
    assert "30 ngày" in payload["source_segments"][0]["text"]
    assert "thống nhất" in payload["source_segments"][0]["text"]
    assert {issue["issue_code"] for issue in payload["issues"]} == {
        "termination", "compensation", "deposit",
    }


def test_saved_clause_accepts_only_a_cautious_synthetic_revision_for_review():
    source, proposal, grounded, references = _saved_live_reasoning_case()
    revised_risks = [
        risk.model_copy(update={
            "description": "Cần làm rõ trường hợp một bên được chấm dứt hợp đồng khi bên kia vi phạm.",
            "reason": "Điều khoản nêu quyền của bên còn lại nhưng chưa rõ quan hệ với thủ tục báo trước.",
        }) if risk.issue_code == "termination" else risk.model_copy(update={
            "description": "Bên vi phạm có thể phải bồi thường nếu gây tổn thất cho bên bị vi phạm.",
        }) if risk.issue_code == "compensation" else risk
        for risk in proposal.risks
    ]
    note = proposal.legal_notes[0].model_copy(update={
        "observation": (
            "Tài liệu nêu trong thời hạn thuê nhà, bên cho thuê không được đơn phương "
            "chấm dứt hợp đồng và thu hồi nhà trừ ngoại lệ tại khoản 2; "
            "chưa có nội dung khoản 2 trong excerpt này."
        ),
    })
    revised = proposal.model_copy(update={
        "risks": revised_risks,
        "questions": [*proposal.questions,
                      "Báo trước ít nhất 30 ngày và sự thống nhất của hai bên áp dụng "
                      "cho trường hợp chấm dứt nào?"],
        "legal_notes": [note],
    })
    risks_after, observations = validate_gemini_reasoning(source, revised, grounded, references)
    assert len(risks_after) == 3
    assert len(observations) == 1
    assert all(risk.source_spans[0].source_sha256 == source.source_segments[0].source_sha256
               for risk in risks_after)
    assert observations[0].exact_quote in references[1].excerpt
    assert observations[0].document_id == references[1].document_id
    assert observations[0].source_sha256 == references[1].source_sha256
    assert observations[0].legal_status == references[1].legal_status


def test_saved_clause_does_not_require_fixture_specific_notice_question():
    source, proposal, grounded, references = _saved_live_reasoning_case()
    neutral_risks = [
        risk.model_copy(update={
            "description": "Cần làm rõ quyền chấm dứt của bên còn lại khi bên kia vi phạm.",
            "reason": "Điều khoản không nêu mức độ vi phạm.",
        }) if risk.issue_code == "termination" else risk.model_copy(update={
            "description": "Bên vi phạm có thể phải bồi thường khi gây tổn thất.",
        }) if risk.issue_code == "compensation" else risk
        for risk in proposal.risks
    ]
    revised = proposal.model_copy(update={"risks": neutral_risks, "legal_notes": []})
    risks_after, observations = validate_gemini_reasoning(source, revised, grounded, references)
    assert len(risks_after) == 3
    assert observations == []


def test_saved_reference_requires_disclosing_missing_exception_content():
    source, proposal, grounded, references = _saved_live_reasoning_case()
    neutral_risks = [
        risk.model_copy(update={
            "description": "Cần làm rõ quyền chấm dứt của bên còn lại khi bên kia vi phạm.",
            "reason": "Điều khoản không nêu mức độ vi phạm.",
        }) if risk.issue_code == "termination" else risk.model_copy(update={
            "description": "Bên vi phạm có thể phải bồi thường khi gây tổn thất.",
        }) if risk.issue_code == "compensation" else risk
        for risk in proposal.risks
    ]
    adjusted = proposal.model_copy(update={
        "risks": neutral_risks,
        "questions": [*proposal.questions,
                      "Báo trước ít nhất 30 ngày và sự thống nhất áp dụng cho trường hợp nào?"],
    })
    with pytest.raises(ValueError, match="reasoning_reference_exception_context_missing"):
        validate_gemini_reasoning(source, adjusted, grounded, references)

    misleading = adjusted.legal_notes[0].model_copy(update={
        "observation": (
            "Tài liệu nêu bên cho thuê không được chấm dứt hợp đồng trong thời hạn thuê "
            "trừ ngoại lệ tại khoản 2; chưa có nội dung khoản 2 ở đây, "
            "nhưng khoản 2 cho phép thu hồi nhà."
        ),
    })
    with pytest.raises(ValueError, match="reasoning_reference_exception_context_missing"):
        validate_gemini_reasoning(
            source, adjusted.model_copy(update={"legal_notes": [misleading]}),
            grounded, references,
        )


def test_deposit_wear_remains_a_conditional_question_on_saved_clause():
    source, proposal, grounded, references = _saved_live_reasoning_case()
    deposit = next(risk for risk in proposal.risks if risk.issue_code == "deposit")
    assert "hao mòn" not in source.source_text.casefold()
    assert "có thể" in deposit.reason.casefold()
    assert any("hao mòn" in question.casefold() for question in proposal.questions)
    asserted_fact = deposit.model_copy(update={
        "reason": "Hao mòn tự nhiên đã bị khấu trừ khỏi tiền cọc.",
    })
    changed = proposal.model_copy(update={"risks": [
        asserted_fact if risk.issue_code == "deposit" else risk.model_copy(update={
            "description": "Bên vi phạm cần làm rõ nghĩa vụ theo hợp đồng.",
            "reason": "Điều khoản nêu quyền và nghĩa vụ của hai bên.",
        }) for risk in proposal.risks
    ], "questions": [*proposal.questions,
                     "Báo trước ít nhất 30 ngày và sự thống nhất áp dụng khi nào?"]})
    with pytest.raises(ValueError, match="reasoning_contract_inference_as_fact"):
        validate_gemini_reasoning(source, changed, grounded, references)


def test_english_student_facing_reasoning_falls_back_at_validation():
    source = clause()
    proposal = candidate().model_copy(update={"explanation": "The clause returns the deposit."})
    with pytest.raises(ValueError, match="reasoning_language_invalid"):
        validate_gemini_reasoning(source, proposal, risks(source), [])


def test_uncertain_gemini_response_can_keep_distinct_grounded_contract_risks():
    text = "Tiền đặt cọc được hoàn trả. Tiền cọc bị giữ nếu rời đi."
    source = ContractClause(
        clause_id="clause-6", contract_id=uuid4(), source_text=text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(text),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{
            "page_number": 1, "block_index": 0, "start_offset": 0,
            "end_offset": len(text), "source_text": text, "source_sha256": "a" * 64,
        }],
    )
    proposal = GeminiReasoningCandidate(
        status="uncertain", explanation="Điều khoản đề cập việc hoàn và giữ tiền cọc.",
        risks=[
            {"issue_code": "deposit", "exact_quote": "Tiền đặt cọc được hoàn trả.",
             "description": "Cần làm rõ thời điểm hoàn cọc.",
             "reason": "Điều khoản nhắc đến hoàn cọc."},
            {"issue_code": "deposit", "exact_quote": "Tiền cọc bị giữ nếu rời đi.",
             "description": "Cần làm rõ điều kiện giữ cọc.",
             "reason": "Điều khoản gắn việc giữ cọc với rời đi."},
        ],
        unclear_points=[], questions=["Khi nào cọc được hoàn?"], legal_notes=[],
    )

    bound, notes = validate_gemini_reasoning(source, proposal, risks(source), [])
    assert len(bound) == 2
    assert bound[0].source_spans[0].end_offset < bound[1].source_spans[0].start_offset
    assert notes == []


def test_report_falls_back_when_gemini_fails_and_keeps_contract_source():
    source = clause()

    class Generator:
        def generate(self, item):
            return LegalQueryGeneration(
                clause_id=item.clause_id, status="ready", legal_issues=["deposit"],
                queries=[LegalQuery(text="Tiền cọc hoàn trả khi nào?")],
            )

    class Retrieval:
        def retrieve(self, _query):
            return []

        def expand(self, _candidates):
            return []

    class FailingReasoner:
        def generate_selection(self, *_args, **_kwargs):
            raise GeminiReasoningError("provider_unavailable", request_count=1)

    report = MvpContractReviewService(Generator(), Retrieval(), reasoner=FailingReasoner()).review_clauses(
        [source], contract_id=source.contract_id, ocr_run_id=uuid4(),
    )
    item = report.items[0]
    assert item.reasoning_status == "deterministic_fallback"
    assert item.reasoning_error_code == "provider_unavailable"
    assert item.reasoning_request_count == 1
    assert item.potential_risks[0].source_spans[0].source_sha256 == "a" * 64
    assert not item.legal_references and not item.legal_observations
    assert "LEGAL_REASONING_FALLBACK" in item.review_flags


def test_report_drops_an_item_that_carries_a_claim_and_keeps_grounded_source():
    source = clause()

    class Generator:
        def generate(self, item):
            return LegalQueryGeneration(
                clause_id=item.clause_id, status="ready", legal_issues=["deposit"],
                queries=[LegalQuery(text="Tiền cọc hoàn trả khi nào?")],
            )

    class Retrieval:
        def retrieve(self, _query):
            return []

        def expand(self, _candidates):
            return []

    class Reasoner:
        def generate_selection(self, *_args, **_kwargs):
            # The model can only name quotes, so a claim has to be smuggled in as a "quote".
            claim = "Tiền cọc đã bị khấu trừ khỏi khoản hoàn trả."
            return RiskSelectionResult(RiskSelectionCandidate.model_validate({
                "items": [{"issue_code": "deposit", "risk_type": "deposit_terms",
                           "focus_quote": claim, "related_quotes": []}],
                "legal_notes": [],
            }), 120, 150, 2)

    report = MvpContractReviewService(Generator(), Retrieval(), reasoner=Reasoner()).review_clauses(
        [source], contract_id=source.contract_id, ocr_run_id=uuid4(),
    )
    item = report.items[0]
    # Items are checked one by one now: the claim is dropped, the keyword risk keeps the topic.
    assert item.reasoning_status == "gemini_partial_source_checked"
    assert item.reasoning_error_code is None and "AI_RISK_ITEM_REJECTED" in item.review_flags
    assert item.legal_observations == []
    assert item.potential_risks[0].source_spans[0].source_sha256 == "a" * 64
    shown = " ".join([item.issue_explanation, *item.student_questions,
                      *(f"{r.description} {r.reason}" for r in item.potential_risks)])
    assert "đã bị khấu trừ" not in shown


def test_report_uses_grounded_gemini_proposal_without_retrieval_result():
    source = clause()

    class Generator:
        def generate(self, item):
            return LegalQueryGeneration(
                clause_id=item.clause_id, status="ready", legal_issues=["deposit"],
                queries=[LegalQuery(text="Tiền cọc hoàn trả khi nào?")],
            )

    class Retrieval:
        def retrieve(self, _query):
            return []

        def expand(self, _candidates):
            return []

    class Reasoner:
        def generate_selection(self, *_args, **_kwargs):
            return RiskSelectionResult(RiskSelectionCandidate.model_validate({
                "items": [{"issue_code": "deposit", "risk_type": "deposit_terms",
                           "focus_quote": "hoàn trả", "related_quotes": []}],
                "legal_notes": [],
            }), 120, 150, 2)

    report = MvpContractReviewService(Generator(), Retrieval(), reasoner=Reasoner()).review_clauses(
        [source], contract_id=source.contract_id, ocr_run_id=uuid4(),
    )
    item = report.items[0]
    assert item.reasoning_status == "gemini_source_checked"
    # Report wording now comes from the catalog; the model only chose the quote and the type.
    assert item.issue_explanation == "Điều khoản có 1 điểm nên kiểm tra trước khi ký: Tiền cọc."
    assert item.potential_risks[0].source_spans[0].source_text == source.source_text
    assert item.retrieval_status == "insufficient_information"
    assert item.legal_observations == []
    assert item.reasoning_request_count == 2
