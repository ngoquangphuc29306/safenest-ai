import json
from pathlib import Path

from app.schemas.reviews import ContractReviewReport, ContractReviewResponse, LLMCandidateReport


def test_shared_schema_artifact_matches_runtime_models():
    artifact = Path(__file__).resolve().parents[3] / "docs/ai/schemas/contract_review-1.0.json"
    schema = json.loads(artifact.read_text(encoding="utf-8"))
    assert schema == {
        m.__name__: m.model_json_schema()
        for m in (ContractReviewResponse, ContractReviewReport, LLMCandidateReport)
    }
