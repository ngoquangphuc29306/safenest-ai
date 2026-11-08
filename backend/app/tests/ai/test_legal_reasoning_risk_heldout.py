"""Phase 1 held-out set for contract-risk validation.

Frozen before any Phase 1 rule change. Do not edit these cases to make the validator
pass. If a case reveals a defect, record it in docs/ai/PHASE_1_CONTRACT_RISK_REPORT.md
and report it; do not tune rules against this file in the same evaluation pass.
Synthetic only; not evidence of accuracy on real contracts.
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
            "source_sha256": "d" * 64,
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


# Proposals that are faithful to the source and must be accepted.
ACCEPTED = [
    ("Tiền điện được tính theo chỉ số công tơ và đơn giá nhà nước.", "electricity",
     "Cần hỏi cách tính tiền điện.",
     "Điều khoản nêu tiền điện tính theo chỉ số công tơ."),
    ("Chủ nhà được tăng giá thuê sau mỗi 12 tháng.", "landlord_obligation",
     "Cần hỏi điều kiện tăng giá thuê.",
     "Điều khoản cho phép tăng giá sau mỗi 12 tháng."),
    ("Hai bên được yêu cầu bồi thường khi có thiệt hại do lỗi của bên kia.", "compensation",
     "Cần hỏi cách xác định thiệt hại.",
     "Mỗi bên có thể đòi bồi thường khi bên kia gây thiệt hại."),
    ("Bên thuê chịu trách nhiệm sửa chữa hư hỏng do mình gây ra.", "repair",
     "Cần hỏi phạm vi hư hỏng do bên thuê.",
     "Bên thuê có nghĩa vụ sửa hư hỏng do lỗi của mình."),
    ("Nước sinh hoạt được tính theo đầu người, 60 ngày một lần.", "water",
     "Cần hỏi cách phân bổ tiền nước.",
     "Tiền nước được tính theo đầu người theo chu kỳ 60 ngày."),
]

# Proposals that contradict or overstate the source and must be rejected.
REJECTED = [
    ("Chủ nhà được tăng giá thuê sau mỗi 12 tháng.", "landlord_obligation",
     "Cần hỏi điều kiện tăng giá thuê.",
     "Bên thuê được tăng giá thuê sau mỗi 12 tháng.",
     "reasoning_contract_actor_narrowed"),
    ("Chủ nhà được tăng giá thuê sau mỗi 12 tháng.", "landlord_obligation",
     "Cần hỏi điều kiện tăng giá thuê.",
     "Chủ nhà được tăng giá thuê bất cứ lúc nào.",
     "reasoning_contract_condition_generalized"),
    ("Tiền điện được tính theo chỉ số công tơ.", "electricity",
     "Cần hỏi cách tính tiền điện.",
     "Tiền điện đã được tính cao hơn mức quy định.",
     "reasoning_contract_inference_as_fact"),
    ("Bên thuê chịu trách nhiệm sửa chữa hư hỏng do mình gây ra.", "repair",
     "Cần hỏi phạm vi hư hỏng do bên thuê.",
     "Chủ nhà chịu trách nhiệm sửa chữa hư hỏng do bên thuê gây ra.",
     "reasoning_contract_actor_narrowed"),
    ("Nước sinh hoạt được tính theo đầu người, 60 ngày một lần.", "water",
     "Cần hỏi cách phân bổ tiền nước.",
     "Tiền nước được tính theo đầu người, 30 ngày một lần.",
     "reasoning_unsupported_contract_claim"),
]


@pytest.mark.parametrize(("source", "issue", "description", "reason"), ACCEPTED)
def test_heldout_faithful_proposals_are_accepted(source, issue, description, reason):
    source_clause, proposal, grounded = _case(source, issue, description, reason)
    accepted, _ = validate_gemini_reasoning(source_clause, proposal, grounded, [])
    assert len(accepted) == 1


@pytest.mark.parametrize(("source", "issue", "description", "reason", "error"), REJECTED)
def test_heldout_unfaithful_proposals_are_rejected(source, issue, description, reason, error):
    source_clause, proposal, grounded = _case(source, issue, description, reason)
    with pytest.raises(ValueError, match=error):
        validate_gemini_reasoning(source_clause, proposal, grounded, [])
