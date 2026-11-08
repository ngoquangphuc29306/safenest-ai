"""Phase 3: is Article 328 of 91/2015/QH13 present in the approved Supabase development namespace?

One read-only ``exact_lookup`` (document 91/2015/QH13, article 328), nothing else: no Gemini, no
embedding, no search, no write, no retry, no scan. The default run is OFFLINE (it checks the manifest and
prints the plan). The Supabase call needs ``--execute-readonly-authorized``.

Only non-sensitive metadata is printed: ids, counts, hashes, status, elapsed time. No vector, key or text.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from urllib.parse import urlparse

from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository
from scripts.phase3_live import (
    EXPECTED_HOST,
    ReadOnlyRepository,
    make_supabase_client,
    verify_namespace,
)

DOCUMENT_NUMBER = "91/2015/QH13"
ARTICLE_NUMBER = "328"
LOOKUP_LIMIT = 5          # a handful is enough to see an unexpected extra match; the RPC maximum is 40

PRESENT = "PRESENT_VERIFIED"
NOT_FOUND = "NOT_FOUND_IN_APPROVED_LOOKUP"
INCONCLUSIVE = "INCONCLUSIVE"
BLOCKED = "BLOCKED"


def expected_item(manifest_path: Path) -> dict:
    """The one manifest item for the article, with its full chunk id (never guessed)."""
    items = json.loads(manifest_path.read_text(encoding="utf-8"))["manifest"]["items"]
    found = [i for i in items if i["document_id"] == DOCUMENT_NUMBER and i["article_number"] == ARTICLE_NUMBER]
    if len(found) != 1:
        raise ValueError("manifest_article_not_unique")
    return found[0]


def classify_rows(rows, expected: dict) -> dict:
    """Judge the rows the lookup returned; any row is checked, none is trusted as a success by itself."""
    if not isinstance(rows, list):
        return {"status": INCONCLUSIVE, "reason": "unexpected_response_shape", "rows": None}
    if not rows:
        return {"status": NOT_FOUND, "reason": "no_row_matches_document_number_and_article", "rows": 0}
    matches, others = [], 0
    for row in rows:
        chunk = (row.get("payload") or {}).get("chunk") if isinstance(row, dict) else None
        if not isinstance(chunk, dict):
            return {"status": INCONCLUSIVE, "reason": "malformed_row", "rows": len(rows)}
        same = (row.get("chunk_id") == expected["chunk_id"] == chunk.get("chunk_id")
                and row.get("document_id") == expected["document_id"] == chunk.get("document_id")
                and chunk.get("source_sha256") == expected["source_sha256"]
                and row.get("scope_id") == expected["scope_id"]
                and chunk.get("article_number") == expected["article_number"])
        if same:
            matches.append(row)
        else:
            others += 1
    base = {"rows": len(rows), "other_rows": others}
    if len(matches) == 1 and others == 0:
        return {"status": PRESENT, "reason": "chunk_id_document_hash_scope_article_match", **base}
    if len(matches) == 1:
        return {"status": INCONCLUSIVE, "reason": "expected_chunk_present_with_unexpected_extra_rows", **base}
    return {"status": INCONCLUSIVE, "reason": "rows_returned_but_none_is_the_expected_chunk", **base}


def describe(rows, expected: dict) -> dict:
    """Metadata of the expected chunk only (no payload text, no vector)."""
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("chunk_id") == expected["chunk_id"]:
            chunk = (row.get("payload") or {}).get("chunk") or {}
            return {"chunk_id": row.get("chunk_id"), "document_id": row.get("document_id"),
                    "scope_id": row.get("scope_id"), "article_number": chunk.get("article_number"),
                    "source_sha256": chunk.get("source_sha256")}
    return {}


def run_lookup(repository, namespace, expected: dict) -> dict:
    timings: list[int] = []
    guarded = ReadOnlyRepository(repository, max_calls=1,
                                 on_timing=lambda _method, elapsed_ms, _outcome: timings.append(elapsed_ms))
    result: dict = {"namespace_id": namespace.namespace_id, "document_number": DOCUMENT_NUMBER,
                    "article_number": ARTICLE_NUMBER, "exact_lookup_calls": 1}
    try:
        rows = guarded.exact_lookup(namespace, DOCUMENT_NUMBER, ARTICLE_NUMBER, None, None, LOOKUP_LIMIT)
    except LegalVectorStoreError as exc:      # a safe code only; the cause (permission, namespace, timeout) is not told apart
        result.update(status=INCONCLUSIVE, reason=f"database_error:{exc}", rows=None)
    except Exception as exc:                   # noqa: BLE001 - report the type only, never the message
        result.update(status=INCONCLUSIVE, reason=f"unexpected_error:{type(exc).__name__}", rows=None)
    else:
        result.update(classify_rows(rows, expected), found=describe(rows, expected))
    result["elapsed_ms"] = timings[0] if timings else None
    result["embedding_dimensions"] = "not returned by exact_lookup (declared by namespace: "\
        f"{namespace.output_dimensionality})"
    return result


def offline_plan(manifest_path: Path) -> dict:
    namespace = verify_namespace(manifest_path)
    expected = expected_item(manifest_path)
    return {"mode": "OFFLINE_PLAN_ONLY", "namespace_id": namespace.namespace_id, "host": EXPECTED_HOST,
            "document_number": DOCUMENT_NUMBER, "article_number": ARTICLE_NUMBER,
            "expected_chunk_id": expected["chunk_id"], "expected_source_sha256": expected["source_sha256"],
            "expected_scope_id": expected["scope_id"], "calls_if_executed": 1, "retries": 0,
            "timeout_seconds": 15, "writes": 0, "gemini_calls": 0, "embedding_calls": 0}


def execute(manifest_path: Path) -> dict:
    namespace = verify_namespace(manifest_path)
    expected = expected_item(manifest_path)
    from app.core.config import get_supabase_settings
    settings = get_supabase_settings()
    if not settings.service_role_key or urlparse(settings.url).hostname != EXPECTED_HOST:
        return {"status": BLOCKED, "reason": "supabase_project_configuration_mismatch"}
    repository = SupabaseLegalVectorRepository(make_supabase_client(settings.url, settings.service_role_key),
                                               max_attempts=1)
    started = time.monotonic()
    result = run_lookup(repository, namespace, expected)
    result["wall_ms"] = round((time.monotonic() - started) * 1000)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True, help="owner-approved full-run-manifest.json (read-only)")
    parser.add_argument("--execute-readonly-authorized", action="store_true")
    args = parser.parse_args()
    try:
        out = execute(args.manifest) if args.execute_readonly_authorized else offline_plan(args.manifest)
    except (ValueError, OSError, KeyError) as exc:
        out = {"status": BLOCKED, "reason": f"{type(exc).__name__}:{exc}" if isinstance(exc, ValueError) else type(exc).__name__}
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
