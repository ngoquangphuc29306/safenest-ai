"""Print public JSON Schema only; never loads application config or user data."""

import json

from app.schemas.reviews import ContractReviewReport, ContractReviewResponse, LLMCandidateReport


def main() -> None:
    models = (ContractReviewResponse, ContractReviewReport, LLMCandidateReport)
    print(
        json.dumps(
            {model.__name__: model.model_json_schema() for model in models},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
