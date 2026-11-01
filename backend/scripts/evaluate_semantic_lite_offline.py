"""Payload-free readiness audit of the private development contract for Lite."""

import json
from pathlib import Path

from app.integrations.ai.gemini_semantic_query_planner_lite import lite_transport_schema
from app.schemas.contract_legal_queries import ContractClause
from app.services.semantic_legal_query_planning_lite import _bind_quote


def main() -> None:
    directory = (Path(__file__).resolve().parents[1]
                 / "tests/fixtures/contracts/review_output/3.0-3.1-3.2")
    clauses = json.loads((directory / "clauses.json").read_text(encoding="utf-8"))
    pages = json.loads((directory / "ocr_pages.json").read_text(encoding="utf-8"))
    page_by_number = {item["page_number"]: item for item in pages["pages"]}
    if clauses["run_id"] != pages["run_id"] or clauses["contract_id"] != pages["contract_id"]:
        raise ValueError("private_source_identity_mismatch")
    eligible = []
    blocked = 0
    for row in clauses["clauses"]:
        clause = ContractClause.model_validate({
            key: value for key, value in row.items() if key in ContractClause.model_fields
        })
        for segment in clause.source_segments:
            page = page_by_number[segment.page_number]
            if (segment.source_sha256 != page["verified_source_sha256"] or
                    page["blocks"][segment.block_index]["text"][
                        segment.start_offset:segment.end_offset] != segment.source_text):
                raise ValueError("private_source_segment_mismatch")
        if clause.query_generation_blockers:
            blocked += 1
        else:
            eligible.append(clause)
    schema = lite_transport_schema()
    schema_bytes = len(json.dumps(schema, sort_keys=True, separators=(",", ":")).encode())
    mechanically_bound = 0
    for clause in eligible:
        quote = clause.source_segments[0].source_text[:500]
        try:
            _bind_quote(clause, quote)
            mechanically_bound += 1
        except ValueError:
            pass
    print(json.dumps({
        "source_preflight": "pass", "clauses": len(clauses["clauses"]),
        "eligible": len(eligible), "blocked": blocked,
        "eligible_over_single_quote_cap": sum(len(c.source_text) > 500 for c in eligible),
        "mechanical_first_quote_bound": mechanically_bound,
        "mechanical_first_quote_total": len(eligible),
        "schema_bytes": schema_bytes, "gemini_requests": 0,
        "semantic_quality": "not_evaluated", "whole_clause_completeness": "not_approved",
    }))


if __name__ == "__main__":
    main()
