"""Offline audit of Gemini embedding inputs; this script never calls the API."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from statistics import median

from app.core.config import GeminiEmbeddingSettings
from app.services.legal_corpus_activation import evaluate_corpus_activation, load_approval
from app.services.legal_embedding_input import build_document_embedding_input
from app.services.legal_markdown_chunker import chunk_markdown
from app.services.legal_markdown_parser import LegalMarkdownParser

REPORT_VERSION = "gemini-embedding-readiness-v0.3"
STANDARD_PRICE_USD_PER_MILLION_TEXT_TOKENS = 0.20


def _body_start(raw: bytes) -> int:
    text = raw.decode("utf-8")
    match = re.match(r"\A---\r?\n.*?\r?\n---\r?\n", text, re.DOTALL)
    if not match:
        raise ValueError("Source frontmatter missing")
    return len(text[: match.end()].encode("utf-8"))


def _source_excerpt(text: str, limit: int = 180) -> str:
    normalized = " ".join(text.split())
    return normalized if len(normalized) <= limit else normalized[: limit - 1] + "…"


def _percentile(values: list[int], percentile: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * percentile))]


def evaluate_corpus(corpus: Path) -> dict:
    """Prepare all logical chunk inputs in bounded per-document memory only."""
    parsed = LegalMarkdownParser().parse_corpus(corpus)
    settings = GeminiEmbeddingSettings()
    approval_path = corpus / "verification-approval-v1.json"
    approval = load_approval(approval_path) if approval_path.is_file() else None
    reason_counts: Counter[str] = Counter()
    chunks_by_type: Counter[str] = Counter()
    estimated_token_counts: list[int] = []
    estimated_byte_counts: list[int] = []
    oversize_logical_units: list[dict] = []
    failures: list[dict] = []
    snapshot = []
    totals: Counter[str] = Counter()

    for document in parsed.documents:
        snapshot.append((document.source.source_path, document.source.source_sha256))
        try:
            chunking = chunk_markdown(
                document,
                corpus_revision="verified-markdown-offline-snapshot",
            )
        except Exception as exc:  # per-document quarantine; no text in diagnostics
            failures.append(
                {
                    "document_id": document.source.document_id,
                    "source_path": document.source.source_path,
                    "source_sha256": document.source.source_sha256,
                    "error_type": type(exc).__name__,
                    "error_code": str(exc)[:240],
                }
            )
            totals["documents_failed_chunking"] += 1
            continue

        totals["documents_chunked"] += 1
        totals["parent_contexts"] += len(chunking.parent_contexts)
        activation = (
            evaluate_corpus_activation(document, chunking, approval=approval, corpus_root=corpus)
            if approval else None
        )
        blocks = {block.block_index: block for block in document.blocks}
        for chunk in chunking.retrieval_chunks:
            totals["candidate_inputs"] += 1
            chunks_by_type[chunk.chunk_type.value] += 1
            try:
                prepared = build_document_embedding_input(
                    document, chunking, chunk.chunk_id, settings=settings, activation=activation
                )
            except Exception as exc:
                failures.append(
                    {
                        "document_id": document.source.document_id,
                        "source_path": document.source.source_path,
                        "chunk_id": chunk.chunk_id,
                        "error_type": type(exc).__name__,
                        "error_code": str(exc)[:240],
                    }
                )
                totals["input_build_failures"] += 1
                continue

            totals["generation_context_fragments"] += len(prepared.generation_context)
            totals["token_count_unverified"] += prepared.token_count_status == "TOKEN_COUNT_UNVERIFIED"
            totals["retrieval_excluded"] += prepared.retrieval_eligibility != "ELIGIBLE"
            totals["legal_effect_unverified"] += prepared.legal_effect_verification != "VERIFIED"
            totals["chunks_with_review_flags"] += bool(prepared.review_flags)
            totals["chunks_blocked_from_embedding"] += prepared.eligibility == "BLOCKED"
            for reason in prepared.block_reasons:
                reason_counts[reason] += 1
            for code in prepared.review_flags:
                totals["review_code:" + code] += 1

            byte_count = len(prepared.embedding_text.encode("utf-8"))
            # Kept solely as an explicitly unverified planning heuristic.
            estimated_tokens = (byte_count + 3) // 4
            estimated_byte_counts.append(byte_count)
            estimated_token_counts.append(estimated_tokens)
            totals["estimated_over_usable_token_budget"] += (
                estimated_tokens > settings.usable_input_tokens
            )

            if "OVERSIZE_UNSPLITTABLE" in chunk.validation_codes:
                first_span = chunk.source_spans[0] if chunk.source_spans else None
                raw_path = corpus / chunk.source_path
                raw = raw_path.read_bytes()
                prefix_bytes = _body_start(raw)
                source_text = "\n\n".join(
                    blocks[index].text for index in chunk.source_block_indices if index in blocks
                )
                absolute_line = None
                if first_span:
                    canonical_prefix = document.canonical_text[: first_span.start]
                    absolute_line = raw[:prefix_bytes].count(b"\n") + canonical_prefix.count("\n") + 1
                oversize_logical_units.append(
                    {
                        "chunk_id": chunk.chunk_id,
                        "document_id": chunk.document_id,
                        "source_path": chunk.source_path,
                        "scope_id": chunk.scope_id,
                        "chunk_type": chunk.chunk_type.value,
                        "article_number": chunk.article_number,
                        "clause_number": chunk.clause_number,
                        "point_label": chunk.point_label,
                        "source_spans": [span.model_dump(mode="json") for span in chunk.source_spans],
                        "source_line_approx": absolute_line,
                        "source_text_utf8_bytes": len(chunk.source_text.encode("utf-8")),
                        "final_embedding_input_utf8_bytes": byte_count,
                        "unverified_estimated_tokens_bytes_div_4": estimated_tokens,
                        "model_limit_tokens": settings.max_input_tokens,
                        "usable_budget_with_margin": settings.usable_input_tokens,
                        "review_flags": chunk.validation_codes,
                        "source_excerpt": _source_excerpt(source_text),
                        "recommendation": (
                            "Preserve the full logical source unit. Obtain a model-specific token count; "
                            "if over budget, propose reviewed structure-preserving segments without truncation."
                        ),
                    }
                )

    snapshot_hash = hashlib.sha256(
        json.dumps(sorted(snapshot), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    estimated_input_tokens = sum(estimated_token_counts)
    hypothetical_cost = (
        estimated_input_tokens / 1_000_000 * STANDARD_PRICE_USD_PER_MILLION_TEXT_TOKENS
    )
    return {
        "report_version": REPORT_VERSION,
        "corpus_snapshot_sha256": snapshot_hash,
        "parser_version": parsed.parser_version,
        "serializer_version": (
            parsed.documents[0].serializer_version if parsed.documents else None
        ),
        "chunker_version": "legal-markdown-chunker-v0.1.1",
        "model": settings.model,
        "model_revision": settings.model_revision,
        "model_alias_is_pinned": bool(settings.model_revision),
        "output_dimensionality": settings.output_dimensionality,
        "input_policy_version": settings.input_policy_version,
        "model_max_input_tokens": settings.max_input_tokens,
        "safety_margin_tokens": settings.safety_margin_tokens,
        "usable_input_budget": settings.usable_input_tokens,
        "live_api_requests_made": 0,
        "token_counting": {
            "status": "TOKEN_COUNT_UNVERIFIED",
            "api_count_tokens_model_support": "NOT_TESTED_IN_THIS_OFFLINE_RUN",
            "count_tokens_implementation": "google-genai models.count_tokens(model=configured_embedding_model, contents=final_embedding_text)",
            "fallback_tokenizer_used": False,
            "offline_estimate": "ceil(UTF-8 bytes / 4); planning heuristic only, not reported as real tokens",
        },
        "records": {
            "documents_discovered": parsed.source_documents_discovered,
            "documents_parsed": parsed.documents_parsed,
            "documents_skipped_by_parser": parsed.documents_skipped,
            **dict(totals),
            "review_required": totals["chunks_with_review_flags"],
            "chunks_by_type": dict(chunks_by_type),
            "review_reason_counts_overlapping": dict(reason_counts),
            "oversize_logical_units": len(oversize_logical_units),
            "estimated_over_usable_token_budget": totals["estimated_over_usable_token_budget"],
        },
        "final_input_size_unverified_estimates": {
            "utf8_bytes_min": min(estimated_byte_counts) if estimated_byte_counts else None,
            "utf8_bytes_median": median(estimated_byte_counts) if estimated_byte_counts else None,
            "utf8_bytes_p95": _percentile(estimated_byte_counts, 0.95),
            "utf8_bytes_max": max(estimated_byte_counts) if estimated_byte_counts else None,
            "estimated_tokens_total": estimated_input_tokens,
            "estimated_tokens_min": min(estimated_token_counts) if estimated_token_counts else None,
            "estimated_tokens_median": median(estimated_token_counts) if estimated_token_counts else None,
            "estimated_tokens_p95": _percentile(estimated_token_counts, 0.95),
            "estimated_tokens_max": max(estimated_token_counts) if estimated_token_counts else None,
        },
        "api_volume_and_cost": {
            "planned_requests_with_current_eligibility": 0,
            "eligible_inputs_pending_verified_token_preflight": totals["candidate_inputs"] - totals["chunks_blocked_from_embedding"],
            "reason": "Offline only; content-eligible candidates still require exact model token counts and explicit live opt-in.",
            "hypothetical_embedding_requests_if_all_5548_candidates_were_later_individually_approved": totals[
                "candidate_inputs"
            ],
            "hypothetical_cost_usd_using_unverified_estimate": round(hypothetical_cost, 6),
            "pricing_tier": "paid_standard",
            "pricing_basis_usd_per_million_text_tokens": STANDARD_PRICE_USD_PER_MILLION_TEXT_TOKENS,
            "pricing_source": "https://ai.google.dev/gemini-api/docs/pricing (standard Gemini Embedding 2 text rate; verify before use)",
            "not_a_quote": True,
        },
        "oversize_cases": oversize_logical_units,
        "failures": failures,
        "readiness": "NO_GO_FOR_EMBEDDING_REQUESTS_UNTIL_ELIGIBILITY_AND_TOKEN_COUNT_ARE_VERIFIED",
    }


def render_markdown(report: dict) -> str:
    records = report["records"]
    sizes = report["final_input_size_unverified_estimates"]
    costs = report["api_volume_and_cost"]
    lines = [
        "# Gemini Embedding Readiness v0.3",
        "",
        "> Offline static audit only. No Gemini API requests, vectors, or database writes were made.",
        "",
        "## Snapshot and configuration",
        "",
        f"- Corpus snapshot SHA-256: `{report['corpus_snapshot_sha256']}`",
        f"- Parser / serializer / chunker: `{report['parser_version']}` / `{report['serializer_version']}` / `{report['chunker_version']}`",
        f"- Model / dimensions / input policy: `{report['model']}` / {report['output_dimensionality']} / `{report['input_policy_version']}`",
        f"- Immutable model revision metadata: `{report['model_revision'] or 'not pinned; stable model alias only'}`.",
        f"- Model input ceiling: {report['model_max_input_tokens']} tokens; configured safety margin: {report['safety_margin_tokens']} (usable {report['usable_input_budget']}).",
        "",
        "## Offline corpus readiness",
        "",
        f"- Parsed documents: {records.get('documents_parsed', 0)} / {records.get('documents_discovered', 0)} discovered.",
        f"- Logical candidate inputs: {records.get('candidate_inputs', 0)}; parent contexts: {records.get('parent_contexts', 0)}.",
        f"- Search candidates excluded (not citation status): {records.get('retrieval_excluded', 0)}; legal effect unverified: {records.get('legal_effect_unverified', 0)}.",
        f"- Chunks carrying Chunker review flags: {records.get('review_required', 0)}; chunks blocked by content indexing policy: {records.get('chunks_blocked_from_embedding', 0)}.",
        f"- Inputs failing the byte/4 budget estimate: {records.get('estimated_over_usable_token_budget', 0)} (estimate only).",
        f"- Existing chunker oversize logical units: {records.get('oversize_logical_units', 0)}; see individual cases below.",
        "",
        "### Overlapping block reason counts",
        "",
        "| Reason | Input occurrences |",
        "|---|---:|",
    ]
    lines.extend(f"| `{reason}` | {count} |" for reason, count in sorted(records.get("review_reason_counts_overlapping", {}).items()))
    lines.extend(
        [
            "",
            "## Input size estimates (not verified token counts)",
            "",
            f"- UTF-8 bytes: min {sizes['utf8_bytes_min']}, median {sizes['utf8_bytes_median']}, p95 {sizes['utf8_bytes_p95']}, max {sizes['utf8_bytes_max']}.",
            f"- `ceil(bytes / 4)` heuristic: total {sizes['estimated_tokens_total']}, min {sizes['estimated_tokens_min']}, median {sizes['estimated_tokens_median']}, p95 {sizes['estimated_tokens_p95']}, max {sizes['estimated_tokens_max']}.",
            "- Corpus status remains `TOKEN_COUNT_UNVERIFIED`. This offline run makes no API calls. Synthetic model compatibility was verified separately; no corpus counts or substitute tokenizer results are asserted here.",
            "",
            "## Five pre-existing oversized logical units",
            "",
            "| Chunk | Source | Scope | Structural identity | Source bytes | Input bytes | Estimate | Source evidence |",
            "|---|---|---|---|---:|---:|---:|---|",
        ]
    )
    for case in report["oversize_cases"]:
        identity = " / ".join(filter(None, [case["article_number"], case["clause_number"], case["point_label"]])) or "unresolved"
        lines.append(
            f"| `{case['chunk_id'][:12]}` | `{case['source_path']}`:{case['source_line_approx']} | `{case['scope_id']}` | {identity} | {case['source_text_utf8_bytes']} | {case['final_embedding_input_utf8_bytes']} | {case['unverified_estimated_tokens_bytes_div_4']} | {case['source_excerpt'].replace('|', '\\|')} |"
        )
    lines.extend(
        [
            "",
            "All five remain unchanged as logical legal units. The report recommends model-specific count verification and human-reviewed structure-preserving segmentation only if needed; no source is truncated.",
            "",
            "## API and cost safety",
            "",
            f"- Live API calls made: {report['live_api_requests_made']}. Planned requests under current eligibility: {costs['planned_requests_with_current_eligibility']}.",
            f"- Potential embedding requests after token preflight and explicit job authorization: {costs['hypothetical_embedding_requests_if_all_5548_candidates_were_later_individually_approved']}.",
            f"- Hypothetical paid Standard-tier cost from unverified estimate: USD {costs['hypothetical_cost_usd_using_unverified_estimate']}; not a quote. Pricing reference: [Google Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing).",
            "- No live requests, batch requests, embeddings, or Supabase writes were made.",
            "",
            "## Decision and blockers",
            "",
            f"**{report['readiness']}**",
            "",
            "Document-version approval is applied only when a matching verification-approval-v1.json exists. Indexing exclusions are listed above. Search permission does not authorize evidence/citation use; see LEGAL_RAG_ELIGIBILITY_V2.md. All corpus token counts remain unverified; no API requests are authorized by this offline report. Synthetic API support was verified separately in GEMINI_EMBEDDING_LIVE_SMOKE_TEST.md; it does not verify corpus input counts.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("data/legal-corpus"))
    parser.add_argument("--json-output", type=Path, default=Path("../docs/ai/GEMINI_EMBEDDING_READINESS.json"))
    parser.add_argument("--markdown-output", type=Path, default=Path("../docs/ai/GEMINI_EMBEDDING_READINESS.md"))
    args = parser.parse_args()
    report = evaluate_corpus(args.corpus)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.markdown_output.write_text(render_markdown(report), encoding="utf-8")
    print(json.dumps(report["records"], ensure_ascii=False, sort_keys=True))
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
