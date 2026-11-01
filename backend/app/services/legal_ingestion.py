"""Offline planning and explicitly authorized, resumable small-batch ingestion."""

from __future__ import annotations

import hashlib
import uuid
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

from app.core.config import GeminiEmbeddingSettings
from app.integrations.ai.gemini_embedding import (
    MAX_RETRY_AFTER_SECONDS,
    MAX_SYNCHRONOUS_EMBEDDING_BATCH_SIZE,
    GeminiEmbeddingError,
    apply_token_count,
    embedding_payload_size_bytes,
)
from app.integrations.ai.runtime import ai_request_context
from app.repositories.legal_vectors import LegalVectorStoreError
from app.schemas.gemini_embedding import (
    EmbeddingTokenCount,
    GeminiEmbeddingRecord,
    LegalEmbeddingInput,
)
from app.schemas.legal_activation import payload_hash
from app.schemas.legal_ingestion import (
    IngestionItem,
    IngestionPlan,
    VectorNamespace,
    validate_vector,
)
from app.services.legal_corpus_activation import evaluate_corpus_activation, load_approval
from app.services.legal_embedding_input import build_document_embedding_input
from app.services.legal_markdown_chunker import chunk_markdown
from app.services.legal_markdown_parser import LegalMarkdownParser, MarkdownParseError


class LegalIngestionError(RuntimeError):
    pass


def prepare_ingestion_plan(
    corpus: Path, *, settings: GeminiEmbeddingSettings, expected_host: str,
    environment: str = "development", sample_size: int | None = 16,
    embedding_generation: str = "phase3c-v1", batch_size: int = 5,
) -> IngestionPlan:
    """Parse/validate locally; deterministic sample includes amendment, context and ordinary units."""
    if settings.output_dimensionality != 768:
        raise LegalIngestionError("STORAGE_REQUIRES_768_DIMENSIONS")
    if sample_size is not None and not 10 <= sample_size <= 100:
        raise LegalIngestionError("SAMPLE_SIZE_MUST_BE_10_TO_100")
    approval = load_approval(corpus / "verification-approval-v1.json")
    documents, contexts, items, input_fingerprints = {}, {}, [], []
    counts = Counter()
    try:
        parsed = LegalMarkdownParser().parse_corpus(corpus)
    except (MarkdownParseError, OSError):
        raise LegalIngestionError("CORPUS_SOURCE_INVALID") from None
    for doc in parsed.documents:
        result = chunk_markdown(doc, corpus_revision="verified-markdown-offline-snapshot")
        activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=corpus)
        counts["documents"] += 1
        counts["verified_documents"] += not activation.verification_errors
        counts["integrity_errors"] += len(activation.integrity_errors)
        counts["verification_errors"] += len(activation.verification_errors)
        documents[doc.source.document_id] = {
            "document_id": doc.source.document_id, "source_sha256": doc.source.source_sha256,
            "source_path": doc.source.source_path, "metadata": doc.document_metadata,
            "parser_version": doc.parser_version, "serializer_version": doc.serializer_version,
            "canonical_sha256": doc.canonical_text_sha256,
            "canonical_text": doc.canonical_text,
            "scope_ids": [s.scope_id for s in doc.scopes],
            "node_index": {n.node_id: {"scope_id": n.scope_id, "kind": n.kind.value,
                                        "parent_id": n.parent_id} for n in doc.nodes},
        }
        contexts.update({p.parent_context_id: p for p in result.parent_contexts})
        for chunk in result.retrieval_chunks:
            request = build_document_embedding_input(doc, result, chunk.chunk_id, settings=settings, activation=activation)
            input_fingerprints.append((chunk.chunk_id, request.embedding_text_sha256))
            counts["chunks"] += 1
            counts["estimated_tokens_bytes_div_4"] += (len(request.embedding_text.encode()) + 3) // 4
            if not activation.decisions[chunk.chunk_id].indexing_eligible:
                counts["indexing_blocked"] += 1
                continue
            items.append(IngestionItem(chunk=chunk, request=request))
    if counts["verification_errors"] or counts["integrity_errors"] or counts["documents"] != len(approval.documents):
        raise LegalIngestionError("CORPUS_SNAPSHOT_OR_STRUCTURE_MISMATCH")
    namespace = VectorNamespace(
        model_id=settings.model, model_revision=settings.model_revision,
        input_policy_version=settings.input_policy_version,
        eligibility_policy_version="legal-rag-eligibility-v2",
        embedding_generation=embedding_generation,
        corpus_snapshot_sha256=approval.snapshot_sha256,
        input_set_sha256=payload_hash(sorted(input_fingerprints)),
        approval_sha256=payload_hash(approval.model_dump(mode="json")),
        usable_input_tokens=settings.usable_input_tokens,
    )
    counts["indexing_eligible"] = len(items)
    selected = select_sample(items, sample_size) if sample_size is not None else items
    used_docs = {i.chunk.document_id for i in selected}
    used_contexts = {i.chunk.parent_context_id for i in selected if i.chunk.parent_context_id}
    return IngestionPlan(
        namespace=namespace, expected_host=expected_host, environment=environment,
        documents={d: documents[d] for d in sorted(used_docs)},
        contexts={c: contexts[c] for c in sorted(used_contexts)}, items=selected,
        corpus_counts=dict(counts), batch_size=batch_size,
        max_api_requests=len(selected) * 2 * settings.max_attempts,
        max_embedding_tokens=len(selected) * settings.usable_input_tokens * settings.max_attempts,
    )


def select_sample(items: list[IngestionItem], size: int) -> list[IngestionItem]:
    chosen = {}
    # Stable hash order avoids always taking the beginning of the first document.
    ordered = sorted(items, key=lambda i: i.chunk.chunk_id)
    predicates = [
        lambda c: c.scope_category == "amendment_quote",
        lambda c: "amendment_instruction" in c.amendment_roles,
        lambda c: c.context_only,
        lambda c: c.scope_category == "appendix",
        lambda c: "OVERSIZE_UNSPLITTABLE" in c.validation_codes,
        lambda c: c.parent_expansion_required and not c.validation_codes and not c.amendment_roles,
        lambda c: bool(c.validation_codes),
    ]
    for predicate in predicates:
        candidate = next((i for i in ordered if i.chunk.chunk_id not in chosen and predicate(i.chunk)), None)
        if candidate:
            chosen[candidate.chunk.chunk_id] = candidate
    for item in ordered:
        if len(chosen) >= size:
            break
        if item.chunk.document_id not in {i.chunk.document_id for i in chosen.values()}:
            chosen[item.chunk.chunk_id] = item
    for item in ordered:
        if len(chosen) >= size:
            break
        chosen.setdefault(item.chunk.chunk_id, item)
    return sorted(chosen.values(), key=lambda i: (i.chunk.source_path, i.chunk.order))


def dry_run_report(plan: IngestionPlan) -> dict:
    manifest = plan.manifest()
    estimated = sum(row["estimated_tokens_bytes_div_4"] for row in manifest["items"])
    return {
        "mode": "DRY_RUN", "manifest_sha256": plan.manifest_sha256,
        "manifest": manifest, "corpus_counts": plan.corpus_counts,
        "documents_to_write": len(plan.documents), "parent_contexts_to_write": len(plan.contexts),
        "chunks_selected": len(plan.items), "count_token_calls_without_retries": len(plan.items),
        "embedding_calls_without_retries_or_cache": len(plan.items),
        "estimated_tokens_bytes_div_4": estimated, "token_count_status": "TOKEN_COUNT_UNVERIFIED",
        "estimated_embedding_cost_usd": round(estimated * plan.price_usd_per_million_tokens / 1_000_000, 8),
        "embedding_cost_budget_usd": plan.max_embedding_tokens * plan.price_usd_per_million_tokens / 1_000_000,
        "full_corpus_estimated_embedding_cost_usd": round(
            plan.corpus_counts["estimated_tokens_bytes_div_4"] * plan.price_usd_per_million_tokens / 1_000_000, 8
        ),
        "pricing_source": "https://ai.google.dev/gemini-api/docs/pricing#gemini-embedding-2",
        "cost_caveat": "Text input cost only; bytes/4 is unverified. Retries may bill again; not an invoice estimate.",
        "api_requests_performed": 0, "database_operations_performed": 0,
    }


def validate_destination(url: str, expected_host: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != expected_host or parsed.username or parsed.password or parsed.port not in {None, 443}:
        raise LegalIngestionError("DATABASE_DESTINATION_MISMATCH")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise LegalIngestionError("DATABASE_DESTINATION_MISMATCH")


class LegalEmbeddingIngestionWorker:
    """One leased writer per namespace. DB checkpoints survive process restarts."""

    def __init__(self, repository, provider, *, cancelled: Callable[[], bool] = lambda: False):
        self.repository, self.provider, self.cancelled = repository, provider, cancelled

    def run(
        self, plan: IngestionPlan, *, execute: bool = False,
        allow_live_api: bool = False, allow_database_writes: bool = False,
        approved_manifest_sha256: str | None = None, database_url: str = "",
        execution_batch_size: int | None = None,
    ) -> dict:
        # Dry-run never touches injected clients (even preflight is forbidden here).
        if not execute:
            return dry_run_report(plan)
        if execution_batch_size is not None and not 1 <= execution_batch_size <= MAX_SYNCHRONOUS_EMBEDDING_BATCH_SIZE:
            raise LegalIngestionError("EXECUTION_BATCH_SIZE_OUT_OF_RANGE")
        if not allow_live_api or not allow_database_writes or approved_manifest_sha256 != plan.manifest_sha256:
            raise LegalIngestionError("EXPLICIT_EXECUTION_APPROVAL_REQUIRED")
        validate_destination(database_url, plan.expected_host)
        plan = IngestionPlan.model_validate(plan.model_dump())
        settings = self.provider.settings
        settings.require_live_configuration()
        ns = plan.namespace
        if self.provider.cache_enabled and self.provider.cache_namespace != ns.namespace_id:
            raise LegalIngestionError("EMBEDDING_CACHE_NAMESPACE_MISMATCH")
        if (settings.model, settings.model_revision, settings.output_dimensionality,
            settings.input_policy_version, settings.usable_input_tokens) != (
            ns.model_id, ns.model_revision, ns.output_dimensionality,
            ns.input_policy_version, ns.usable_input_tokens
        ):
            raise LegalIngestionError("PROVIDER_NAMESPACE_MISMATCH")
        lease_seconds = 900
        max_wait = max(settings.max_backoff_seconds * 1.5, MAX_RETRY_AFTER_SECONDS)
        if settings.max_attempts * (settings.timeout_ms / 1000 + max_wait) * 2 >= lease_seconds:
            raise LegalIngestionError("PROVIDER_TIMEOUT_EXCEEDS_LEASE")
        self.repository.preflight()
        worker_id = str(uuid.uuid4())
        self.repository.begin(plan, worker_id, lease_seconds)
        active = {
            "chunk_id": None, "items": [], "token_counts": [], "token_count": 0,
            "payload_bytes": 0,
        }
        pending_buffer = []
        target_batch_size = execution_batch_size or plan.batch_size
        max_batch_tokens = self.provider.runtime.limits_for(settings.model).tokens_per_minute
        stopped = False

        def on_request(operation: str):
            if self.cancelled():
                raise LegalIngestionError("INGESTION_CANCELLED")
            batch_request_id = str(uuid.uuid4())
            active_items = active["items"] or [None]
            active_counts = active["token_counts"] or [active["token_count"]]
            for item, token_count in zip(active_items, active_counts, strict=True):
                chunk_id = item.chunk.chunk_id if item is not None else active["chunk_id"]
                self.repository.progress(plan.run_id, worker_id, chunk_id, {
                    "event_id": str(uuid.uuid4()), "operation": operation,
                    "embedding_tokens_upper_bound": token_count if operation == "embedding" else 0,
                    "batch_token_total": active["token_count"] if operation == "embedding" else 0,
                    "batch_request_id": batch_request_id,
                    "batch_input_count": len(active_items) if operation == "embedding" else 1,
                    "batch_payload_bytes": active["payload_bytes"] if operation == "embedding" else 0,
                    "accounting_unit": "per_item_budget_reservation",
                })

        def flush_pending(*, force: bool = False) -> None:
            nonlocal stopped
            while pending_buffer and (force or len(pending_buffer) >= target_batch_size):
                candidate_count = min(target_batch_size, len(pending_buffer))
                batch_count = _largest_fitting_embedding_batch(
                    pending_buffer[:candidate_count],
                    max_tokens=max_batch_tokens,
                    max_payload_bytes=settings.max_batch_payload_bytes,
                )
                if batch_count == 0:
                    item = pending_buffer[0][0]
                    self.repository.progress(plan.run_id, worker_id, item.chunk.chunk_id, {
                        "status": "failed", "error_code": "EMBEDDING_BATCH_LIMIT_EXCEEDED",
                    })
                    stopped = True
                    return
                current = pending_buffer[:batch_count]
                pending_items = [entry[0] for entry in current]
                requests = [entry[1] for entry in current]
                token_counts = [entry[2] for entry in current]
                payload_bytes = embedding_payload_size_bytes(requests)
                active.update(
                    chunk_id=pending_items[0].chunk.chunk_id,
                    items=pending_items,
                    token_counts=token_counts,
                    token_count=sum(token_counts),
                    payload_bytes=payload_bytes,
                )
                try:
                    with ai_request_context(
                        run_id=plan.run_id, item_id=pending_items[0].chunk.chunk_id
                    ):
                        records = self.provider.embed_many(requests)
                    if len(records) != len(current):
                        raise LegalIngestionError("EMBEDDING_BATCH_RESPONSE_COUNT_MISMATCH")
                    for (item, _, token_count), record in zip(current, records, strict=True):
                        _validate_record(item, record, token_count)
                    # Keep each validated vector cached before its per-chunk database write.
                    for (item, _, _), record in zip(current, records, strict=True):
                        self.repository.complete(plan.run_id, worker_id, item, record)
                    del pending_buffer[:batch_count]
                except GeminiEmbeddingError as exc:
                    for item in pending_items:
                        self.repository.progress(plan.run_id, worker_id, item.chunk.chunk_id, {
                            "status": "failed", "error_code": "GEMINI_" + exc.category.upper(),
                        })
                    stopped = True
                except (LegalIngestionError, ValueError):
                    for item in pending_items:
                        if not self.cancelled():
                            self.repository.progress(plan.run_id, worker_id, item.chunk.chunk_id, {
                                "status": "failed", "error_code": "EMBEDDING_RECORD_INVALID",
                            })
                    stopped = True
                if stopped:
                    return

        previous_observer = self.provider.on_request
        self.provider.on_request = on_request
        try:
            checkpoint_states = self.repository.run_item_states(plan.run_id)
            for offset in range(0, len(plan.items), plan.batch_size):
                if self.cancelled():
                    stopped = True
                    break
                batch = [
                    item for item in plan.items[offset:offset + plan.batch_size]
                    if checkpoint_states.get(item.chunk.chunk_id, {}).get("status")
                    not in {"embedded", "skipped", "blocked"}
                ]
                if not batch:
                    continue
                states = self.repository.stage(plan, batch, worker_id)
                pending = []
                for item in batch:
                    if self.cancelled():
                        stopped = True
                        break
                    state = states[item.chunk.chunk_id]
                    if state["status"] in {"embedded", "skipped", "blocked"}:
                        continue
                    active.update(
                        chunk_id=item.chunk.chunk_id, items=[item], token_counts=[0], token_count=0
                    )
                    try:
                        with ai_request_context(run_id=plan.run_id, item_id=item.chunk.chunk_id):
                            if state.get("token_count") is not None:
                                count = EmbeddingTokenCount(
                                    model_id=item.request.model_id,
                                    input_text_sha256=item.request.embedding_text_sha256,
                                    token_count=state["token_count"],
                                )
                            else:
                                count = self.provider.count_tokens(item.request)
                            request = apply_token_count(
                                item.request, count, usable_input_tokens=ns.usable_input_tokens
                            )
                            self.repository.progress(plan.run_id, worker_id, item.chunk.chunk_id, {
                                "token_count": count.token_count,
                                "status": "blocked" if request.eligibility == "BLOCKED" else "token_counted",
                                "error_code": "INPUT_TOKEN_BUDGET_EXCEEDED"
                                if request.eligibility == "BLOCKED" else None,
                            })
                            if request.eligibility == "BLOCKED":
                                continue
                            pending.append((item, request, count.token_count))
                    except GeminiEmbeddingError as exc:
                        self.repository.progress(plan.run_id, worker_id, item.chunk.chunk_id, {
                            "status": "failed", "error_code": "GEMINI_" + exc.category.upper(),
                        })
                        # Stop after a provider failure; resume retries only the remaining items.
                        stopped = True
                        break
                    except (LegalIngestionError, ValueError):
                        if not self.cancelled():
                            self.repository.progress(plan.run_id, worker_id, item.chunk.chunk_id, {
                                "status": "failed", "error_code": "EMBEDDING_RECORD_INVALID",
                            })
                        stopped = True
                        break
                if stopped:
                    break
                pending_buffer.extend(pending)
                flush_pending()
                if stopped:
                    break
            if not stopped:
                flush_pending(force=True)
        except LegalIngestionError:
            stopped = True
            if not self.cancelled():
                raise
        except LegalVectorStoreError:
            # Release when reachable; otherwise the lease expires and checkpoints remain recoverable.
            try:
                self.repository.finish(plan.run_id, worker_id, cancelled=self.cancelled())
            except LegalVectorStoreError:
                pass
            raise
        finally:
            self.provider.on_request = previous_observer
        return self.repository.finish(plan.run_id, worker_id, cancelled=self.cancelled())


def _largest_fitting_embedding_batch(
    pending: list[tuple[IngestionItem, LegalEmbeddingInput, int]],
    *, max_tokens: int,
    max_payload_bytes: int,
) -> int:
    """Find the largest stable-order prefix fitting item, TPM and payload limits."""
    for count in range(len(pending), 0, -1):
        requests = [entry[1] for entry in pending[:count]]
        if sum(entry[2] for entry in pending[:count]) > max_tokens:
            continue
        if embedding_payload_size_bytes(requests) > max_payload_bytes:
            continue
        return count
    return 0


def _validate_record(item: IngestionItem, record: GeminiEmbeddingRecord, token_count: int) -> None:
    record = GeminiEmbeddingRecord.model_validate(record.model_dump())
    request = item.request
    if (
        record.processing_status != "EMBEDDED" or record.token_count_status != "VERIFIED"
        or record.token_count != token_count or record.chunk_id != request.chunk_id
        or record.document_id != request.document_id or record.source_sha256 != request.source_sha256
        or record.source_spans != request.source_spans or record.scope_id != request.scope_id
        or record.model_id != request.model_id or record.model_revision != request.model_revision
        or record.output_dimensionality != 768 or record.input_policy_version != request.input_policy_version
        or record.embedding_text_sha256 != hashlib.sha256(request.embedding_text.encode()).hexdigest()
        or record.activation_decision != request.activation_decision
    ):
        raise LegalIngestionError("EMBEDDING_RECORD_MISMATCH")
    validate_vector(record.vector)
