"""Phase 1 development set for contract-risk validation. Used to guide rule review; NOT held-out.

These cases exercise the contract-risk validator on synthetic clauses. They are not
evidence of accuracy on real contracts. Known gaps are asserted as current behaviour and
named `test_known_gap_*` so the limitation stays visible rather than hidden by xfail.
"""

from uuid import uuid4

import pytest

from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningCandidate
from app.schemas.contract_legal_queries import ContractClause
from app.services.legal_reasoning_mvp import reason_from_contract, validate_gemini_reasoning


def _case(source_text, issue_code, description, reason):
    source = ContractClause(
        clause_id="heldout", contract_id=uuid4(), source_text=source_text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(source_text),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{
            "page_number": 1, "block_index": 0, "start_offset": 0,
            "end_offset": len(source_text), "source_text": source_text,
            "source_sha256": "c" * 64,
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


# (source, issue, description, reason) — proposal must be accepted.
ACCEPTED = [
    ("Bên thuê phải thanh toán tiền thuê vào đầu mỗi tháng.", "tenant_obligation",
     "Cần làm rõ nghĩa vụ thanh toán của người thuê.",
     "Bên thuê có nghĩa vụ trả tiền thuê vào đầu tháng."),
    ("Tiền cọc sẽ được trả lại sau khi kiểm tra phòng.", "deposit",
     "Cần làm rõ điều kiện hoàn cọc.",
     "Việc trả lại cọc phụ thuộc kết quả kiểm tra phòng."),
    ("Mỗi bên có quyền chấm dứt hợp đồng khi báo trước 30 ngày.", "termination",
     "Cần làm rõ quyền chấm dứt của các bên.",
     "Mỗi bên có thể chấm dứt hợp đồng khi thông báo trước."),
    ("Các bên thống nhất thời hạn thông báo chấm dứt hợp đồng.", "termination",
     "Cần làm rõ thời hạn thông báo.",
     "Cần hỏi thời hạn thông báo áp dụng cho trường hợp nào."),
    ("Bên thuê được chấm dứt hợp đồng khi báo trước 30 ngày.", "termination",
     "Cần làm rõ cách gửi thông báo chấm dứt.",
     "Quyền chấm dứt của bên thuê cần thông báo trước 30 ngày."),
]

# (source, issue, description, reason, expected error code).
REJECTED = [
    ("Chủ nhà được vào phòng khi có thông báo trước.", "privacy",
     "Cần làm rõ quyền vào phòng.",
     "Bên thuê được vào phòng khi chủ nhà đồng ý.",
     "reasoning_contract_actor_narrowed"),
    ("Bên thuê có thể chấm dứt hợp đồng khi báo trước.", "termination",
     "Cần làm rõ quyền chấm dứt.",
     "Chủ nhà có thể chấm dứt hợp đồng khi thuê báo trước.",
     "reasoning_contract_actor_narrowed"),
    ("Tiền cọc được hoàn khi trả phòng.", "deposit",
     "Cần làm rõ khoản cọc.",
     "Tiền cọc đã bị khấu trừ khi trả phòng.",
     "reasoning_contract_inference_as_fact"),
    ("Bên thuê được chấm dứt hợp đồng khi báo trước 30 ngày.", "termination",
     "Cần làm rõ quyền chấm dứt.",
     "Bên thuê được chấm dứt hợp đồng trong mọi trường hợp.",
     "reasoning_contract_condition_generalized"),
    ("Bên thuê đặt cọc khi ký hợp đồng.", "deposit",
     "Cần làm rõ khoản cọc.",
     "Tiền cọc là 90 ngày lương của bên thuê.",
     "reasoning_unsupported_contract_claim"),
    ("Bên nào vi phạm sẽ phải bồi thường.", "compensation",
     "Cần làm rõ trách nhiệm bồi thường.",
     "Bên thuê phải bồi thường cho chủ nhà.",
     "reasoning_contract_actor_narrowed"),
]


@pytest.mark.parametrize(("source", "issue", "description", "reason"), ACCEPTED)
def test_devset_neutral_or_correct_proposals_are_accepted(source, issue, description, reason):
    source_clause, proposal, grounded = _case(source, issue, description, reason)
    accepted, _ = validate_gemini_reasoning(source_clause, proposal, grounded, [])
    assert len(accepted) == 1


@pytest.mark.parametrize(("source", "issue", "description", "reason", "error"), REJECTED)
def test_devset_unsupported_proposals_are_rejected(source, issue, description, reason, error):
    source_clause, proposal, grounded = _case(source, issue, description, reason)
    with pytest.raises(ValueError, match=error):
        validate_gemini_reasoning(source_clause, proposal, grounded, [])


def test_known_gap_paraphrased_generalization_is_not_detected():
    """'bất cứ lúc nào' broadens a conditional right; the keyword list does not cover it."""
    source, proposal, grounded = _case(
        "Bên thuê được chấm dứt hợp đồng khi báo trước 30 ngày.", "termination",
        "Cần làm rõ quyền chấm dứt.",
        "Bên thuê có thể chấm dứt hợp đồng bất cứ lúc nào.",
    )
    accepted, _ = validate_gemini_reasoning(source, proposal, grounded, [])
    assert len(accepted) == 1


def test_known_gap_party_label_swap_outside_landlord_tenant_is_not_detected():
    """Bên A/Bên B roles defined inside the contract are not mapped to the actor check."""
    source, proposal, grounded = _case(
        "Bên A được chấm dứt hợp đồng khi Bên B vi phạm.", "termination",
        "Cần làm rõ quyền chấm dứt.",
        "Bên B được chấm dứt hợp đồng khi Bên A vi phạm.",
    )
    accepted, _ = validate_gemini_reasoning(source, proposal, grounded, [])
    assert len(accepted) == 1
