"""Service-role-only Supabase RPC access; no client creation or I/O at import time."""

from __future__ import annotations

import json
import logging
import random
import re
import time
from collections.abc import Callable

import httpx

from app.schemas.legal_ingestion import (
    IngestionItem,
    IngestionPlan,
    VectorNamespace,
    VectorSearchRequest,
    validate_vector,
)
from app.schemas.legal_retrieval import RetrievedCandidate

logger = logging.getLogger(__name__)
_SQLSTATE = re.compile(r"^(?:[A-Z0-9]{5}|PGRST[0-9]{3})$")  # SQLSTATE or a PostgREST code


class LegalVectorStoreError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class SupabaseLegalVectorRepository:
    def __init__(self, client, *, max_attempts: int = 3, sleep: Callable = time.sleep):
        if not 1 <= max_attempts <= 5:
            raise ValueError("invalid database retry limit")
        self.client = client
        self.max_attempts = max_attempts
        self.sleep = sleep
        # Document rows (canonical text, up to ~1 MB each) by (namespace, document_id). One repository serves ONE review, and a
        # stored (document_id, source_sha256) row never changes, so a document already read is not downloaded again for the next query.
        self._documents: dict[tuple[str, str], list[dict]] = {}

    def _rpc(self, name: str, params: dict):
        for attempt in range(self.max_attempts):
            started = time.monotonic()
            try:
                return self.client.rpc(name, params).execute().data
            except Exception as exc:
                raw_code = getattr(exc, "code", None)
                code = raw_code if isinstance(raw_code, str) and _SQLSTATE.fullmatch(raw_code) else ""
                response = getattr(exc, "response", None)
                raw_status = getattr(exc, "status_code", None)
                if raw_status is None:
                    raw_status = getattr(response, "status_code", None)
                try:
                    status = int(raw_status)
                except (ValueError, TypeError):
                    status = None
                status = status if status is not None and 100 <= status <= 599 else None
                if isinstance(exc, (httpx.TimeoutException, TimeoutError)) or code == "57014":
                    category = "timeout"
                elif isinstance(exc, (httpx.TransportError, ConnectionError)) or code in {"PGRST000", "PGRST003"}:
                    category = "connection"
                elif status == 429 or code == "53300":
                    category = "rate_limited"
                elif status is not None and status >= 500:
                    category = "server_error"
                elif code in {"40001", "40P01"}:
                    category = "transaction_retry"
                else:
                    category = "request_rejected"
                retryable = category in {"timeout", "connection", "rate_limited", "server_error", "transaction_retry"}
                logger.warning("legal_rag_rpc_error %s", json.dumps({
                    "rpc": name, "http_status": status, "sqlstate": code or None,
                    "category": category, "retryable": retryable, "attempt": attempt + 1,
                    "exception_type": type(exc).__name__,
                    "latency_ms": round((time.monotonic() - started) * 1000),
                }, separators=(",", ":")))
                if not retryable or attempt + 1 == self.max_attempts:
                    # Never surface server details, URLs, SQL payloads or credentials.
                    safe_code = {
                        "54000": "INGESTION_BUDGET_EXHAUSTED", "55000": "INGESTION_LEASE_UNAVAILABLE",
                        "42501": "DATABASE_PERMISSION_DENIED", "PGRST202": "DATABASE_SCHEMA_NOT_READY",
                        "23503": "DATABASE_REFERENCE_INVALID",
                    }.get(code, "DATABASE_REQUEST_REJECTED")
                    raise LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED" if retryable else safe_code) from None
                self.sleep(min(4.0, 0.5 * 2**attempt) * (0.5 + random.random()))
        raise AssertionError("unreachable")

    def preflight(self) -> dict:
        info = self._rpc("legal_rag_storage_info", {})
        if not isinstance(info, dict) or info.get("storage_version") != "legal-rag-storage-v1":
            raise LegalVectorStoreError("STORAGE_VERSION_MISMATCH")
        return info

    def begin(self, plan: IngestionPlan, worker_id: str, lease_seconds: int) -> None:
        self._rpc("legal_rag_begin_run", {
            "p_namespace": {"namespace_id": plan.namespace.namespace_id, **plan.namespace.model_dump(mode="json")},
            "p_manifest": plan.manifest(), "p_run_id": plan.run_id,
            "p_worker_id": worker_id, "p_lease_seconds": lease_seconds,
        })

    def run_item_states(self, run_id: str) -> dict[str, dict]:
        """Read persisted per-chunk checkpoints before staging a resumed run."""
        page_size = 1000
        offset = 0
        states = {}
        try:
            while True:
                response = (
                    self.client.table("legal_rag_ingestion_items")
                    .select("chunk_id,status,token_count")
                    .eq("run_id", run_id)
                    .range(offset, offset + page_size - 1)
                    .execute()
                )
                rows = response.data
                if not isinstance(rows, list):
                    raise TypeError("invalid checkpoint response")
                for row in rows:
                    if not isinstance(row, dict) or not isinstance(row.get("chunk_id"), str):
                        raise TypeError("invalid checkpoint row")
                    states[row["chunk_id"]] = {
                        "status": row.get("status"),
                        "token_count": row.get("token_count"),
                    }
                if len(rows) < page_size:
                    return states
                offset += page_size
        except Exception:
            logger.warning("legal_rag_checkpoint_read_failed run_id=%s", run_id)
            raise LegalVectorStoreError("DATABASE_CHECKPOINT_READ_FAILED") from None

    def stage(self, plan: IngestionPlan, items: list[IngestionItem], worker_id: str) -> dict:
        docs = {i.chunk.document_id for i in items}
        contexts = {i.chunk.parent_context_id for i in items if i.chunk.parent_context_id}
        return self._rpc("legal_rag_stage_batch", {
            "p_run_id": plan.run_id, "p_worker_id": worker_id,
            "p_documents": [plan.documents[d] for d in sorted(docs)],
            "p_contexts": [plan.contexts[c].model_dump(mode="json") for c in sorted(contexts)],
            "p_items": [i.model_dump(mode="json") for i in items],
        })

    def progress(self, run_id: str, worker_id: str, chunk_id: str, update: dict) -> None:
        self._rpc("legal_rag_record_progress", {
            "p_run_id": run_id, "p_worker_id": worker_id, "p_chunk_id": chunk_id,
            "p_update": update,
        })

    def complete(self, run_id: str, worker_id: str, item: IngestionItem, record) -> None:
        validate_vector(record.vector)
        self._rpc("legal_rag_complete_item", {
            "p_run_id": run_id, "p_worker_id": worker_id,
            "p_chunk_id": item.chunk.chunk_id,
            "p_input_sha256": item.request.embedding_text_sha256,
            "p_token_count": record.token_count,
            "p_vector": record.vector,
        })

    def finish(self, run_id: str, worker_id: str, *, cancelled: bool = False) -> dict:
        return self._rpc("legal_rag_finish_run", {
            "p_run_id": run_id, "p_worker_id": worker_id, "p_cancelled": cancelled,
        })

    def search(self, request: VectorSearchRequest) -> list[dict]:
        request = VectorSearchRequest.model_validate(request.model_dump())
        return self._rpc("legal_rag_search", {
            "p_namespace_id": request.namespace.namespace_id,
            "p_namespace": request.namespace.model_dump(mode="json"),
            "p_query": request.vector, "p_limit": request.limit,
            "p_document_id": request.document_id, "p_scope_category": request.scope_category,
            "p_approximate": request.approximate,
        })

    def lexical_search(self, namespace: VectorNamespace, query: str, limit: int = 40) -> list[dict]:
        if not query.strip() or not 1 <= limit <= 40:
            raise ValueError("invalid lexical query")
        return self._rpc("legal_rag_lexical_search", {
            "p_namespace_id": namespace.namespace_id,
            "p_namespace": namespace.model_dump(mode="json"),
            "p_query": query, "p_limit": limit,
        })

    def exact_lookup(
        self, namespace: VectorNamespace, document_number: str | None = None,
        article_number: str | None = None, clause_number: str | None = None,
        point_label: str | None = None, limit: int = 40,
    ) -> list[dict]:
        if not any((document_number, article_number, clause_number, point_label)) or not 1 <= limit <= 40:
            raise ValueError("invalid exact lookup")
        return self._rpc("legal_rag_exact_lookup", {
            "p_namespace_id": namespace.namespace_id,
            "p_namespace": namespace.model_dump(mode="json"),
            "p_document_number": document_number, "p_article_number": article_number,
            "p_clause_number": clause_number, "p_point_label": point_label,
            "p_limit": limit,
        })

    def load_evidence(self, namespace: VectorNamespace, candidates: list[RetrievedCandidate]) -> dict:
        """Read bounded source rows for a candidate pool; authorization stays in the service."""
        if not candidates:
            return {"chunks": [], "documents": [], "contexts": []}
        if len(candidates) > 120 or any(c.namespace_id != namespace.namespace_id for c in candidates):
            raise ValueError("invalid evidence batch")
        chunk_ids = sorted({c.chunk_id for c in candidates})
        try:
            chunks = (self.client.table("legal_rag_chunks")
                      .select("namespace_id,chunk_id,document_id,source_sha256,scope_id,parent_context_id,payload")
                      .eq("namespace_id", namespace.namespace_id).in_("chunk_id", chunk_ids).execute().data)
            target_ids = {
                number for row in chunks
                for number in (
                    [r.get("amendment_document") for r in row.get("payload", {}).get("request", {})
                     .get("activation_decision", {}).get("amendment_bundle_requirements", [])]
                    + [number for r in row.get("payload", {}).get("request", {})
                       .get("activation_decision", {}).get("amendment_resolution_records", [])
                       for number in r.get("target_documents", [])]
                ) if isinstance(number, str)
            }
            document_ids = sorted({c.document_id for c in candidates} | target_ids)
            if len(document_ids) > 120:
                raise ValueError("evidence target batch exceeds limit")
            missing = [d for d in document_ids if (namespace.namespace_id, d) not in self._documents]
            if missing:
                fetched = (self.client.table("legal_rag_documents")
                           .select("namespace_id,document_id,source_sha256,payload")
                           .eq("namespace_id", namespace.namespace_id).in_("document_id", missing)
                           .execute().data)
                if not isinstance(fetched, list):
                    raise LegalVectorStoreError("DATABASE_EVIDENCE_RESPONSE_INVALID")
                for document_id in missing:
                    self._documents[(namespace.namespace_id, document_id)] = [
                        row for row in fetched if isinstance(row, dict) and row.get("document_id") == document_id]
            documents = [row for d in document_ids for row in self._documents[(namespace.namespace_id, d)]]
            parent_ids = sorted({r["parent_context_id"] for r in chunks if r.get("parent_context_id")})
            contexts = ((self.client.table("legal_rag_contexts")
                         .select("namespace_id,context_id,document_id,source_sha256,scope_id,payload")
                         .eq("namespace_id", namespace.namespace_id).in_("context_id", parent_ids)
                         .execute().data) if parent_ids else [])
        except Exception:
            raise LegalVectorStoreError("DATABASE_EVIDENCE_READ_FAILED") from None
        if not all(isinstance(rows, list) for rows in (chunks, documents, contexts)):
            raise LegalVectorStoreError("DATABASE_EVIDENCE_RESPONSE_INVALID")
        return {"chunks": chunks, "documents": documents, "contexts": contexts}
