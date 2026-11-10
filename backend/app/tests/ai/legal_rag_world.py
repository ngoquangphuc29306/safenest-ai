"""A synthetic legal-RAG world for offline end-to-end tests.

REAL: the Markdown parser, chunker, activation, embedding-input builder, ``HybridRetrievalService``
(fusion, expansion, source checking), the Gemini query/reasoning adapters and the review service.
FAKE: the vector repository (Supabase), the embedding provider and the Gemini SDK.

The "law" below is SYNTHETIC text written for tests; it is not Vietnamese law and says nothing about
legal applicability. Nothing here calls a network service.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from app.core.config import GeminiEmbeddingSettings
from app.schemas.legal_ingestion import IngestionItem, VectorNamespace
from app.services.legal_corpus_activation import evaluate_corpus_activation
from app.services.legal_embedding_input import build_document_embedding_input
from app.tests.ai.legal_parser.activation_fixtures import approved_corpus

SYNTHETIC_LAW = """### Điều 1. Đặt cọc

1. Đặt cọc là việc một bên giao cho bên kia một khoản tiền để bảo đảm thực hiện hợp đồng thuê.

2. Khi hợp đồng thuê được thực hiện thì tiền đặt cọc được trả lại hoặc được trừ vào nghĩa vụ trả tiền, trừ trường hợp có thỏa thuận khác.

### Điều 2. Bồi thường thiệt hại

Bên thuê làm hư hỏng tài sản thuê thì phải bồi thường thiệt hại tương ứng với mức hư hỏng.

### Điều 3. Chấm dứt hợp đồng thuê

Mỗi bên được chấm dứt hợp đồng thuê khi báo trước cho bên kia theo thời hạn đã thỏa thuận.

### Điều 4. Sửa chữa tài sản thuê

Bên cho thuê phải sửa chữa hư hỏng của tài sản thuê không do lỗi của bên thuê.

### Điều 5. Tiền điện và tiền nước

Tiền điện và tiền nước được tính theo số đo thực tế và thanh toán đúng hạn.

### Điều 6. Chế độ riêng cho nhà ở xã hội

Tiền đặt cọc của nhà ở xã hội được thu theo chế độ riêng và không áp dụng cho thuê phòng của cá nhân.
"""


class World:
    """Rows for every synthetic chunk plus a fake repository/provider in front of them."""

    def __init__(self, tmp_path, body: str = SYNTHETIC_LAW, *, metadata: dict | None = None) -> None:
        self.document, self.result, self.approval = approved_corpus(tmp_path, body, metadata=metadata)
        activation = evaluate_corpus_activation(self.document, self.result, approval=self.approval, corpus_root=tmp_path)
        self.items, self.requests = {}, {}
        for chunk in self.result.retrieval_chunks:
            request = build_document_embedding_input(self.document, self.result, chunk.chunk_id, activation=activation)
            self.items[chunk.chunk_id] = (chunk, IngestionItem(chunk=chunk, request=request))
            self.requests[chunk.chunk_id] = request
        sample = next(iter(self.requests.values()))
        self.namespace = VectorNamespace(
            model_id=sample.model_id, model_revision=sample.model_revision, input_policy_version=sample.input_policy_version,
            eligibility_policy_version=sample.activation_decision.policy_version, embedding_generation="test",
            corpus_snapshot_sha256="a" * 64, input_set_sha256="b" * 64,
            approval_sha256=sample.activation_decision.approval_sha256,
            usable_input_tokens=GeminiEmbeddingSettings().usable_input_tokens)

    def by_article(self, number: str) -> str:
        return next(cid for cid, (chunk, _) in self.items.items()
                    if chunk.article_number == number and chunk.chunk_type.value == "article")

    def article_of(self, chunk_id: str) -> str | None:
        return self.items[chunk_id][0].article_number

    def row(self, chunk_id: str, **extra) -> dict:
        chunk, item = self.items[chunk_id]
        return {"chunk_id": chunk_id, "document_id": chunk.document_id, "scope_id": chunk.scope_id,
                "payload": item.model_dump(mode="json"), **extra}

    def evidence(self, candidates) -> dict:
        ids = [c.chunk_id for c in candidates]
        chunks = [{"namespace_id": self.namespace.namespace_id, "chunk_id": cid, "document_id": self.items[cid][0].document_id,
                   "source_sha256": self.items[cid][0].source_sha256, "scope_id": self.items[cid][0].scope_id,
                   "parent_context_id": self.items[cid][0].parent_context_id,
                   "payload": self.items[cid][1].model_dump(mode="json")} for cid in ids]
        doc = self.document
        chunk0 = self.items[ids[0]][0] if ids else None
        documents = [] if not ids else [{
            "namespace_id": self.namespace.namespace_id, "document_id": chunk0.document_id, "source_sha256": chunk0.source_sha256,
            "payload": {"document_id": chunk0.document_id, "source_sha256": chunk0.source_sha256,
                        "canonical_sha256": doc.canonical_text_sha256, "canonical_text": doc.canonical_text,
                        "metadata": dict(doc.document_metadata),
                        "node_index": {n.node_id: {"scope_id": n.scope_id} for n in doc.nodes}}}]
        parents = {p.parent_context_id: p for p in self.result.parent_contexts}
        contexts = [{"namespace_id": self.namespace.namespace_id, "context_id": pid, "document_id": chunk0.document_id,
                     "source_sha256": chunk0.source_sha256, "scope_id": chunk0.scope_id,
                     "payload": parents[pid].model_dump(mode="json")}
                    for pid in dict.fromkeys(self.items[c][0].parent_context_id for c in ids)
                    if pid and pid in parents]
        return {"chunks": chunks, "documents": documents, "contexts": contexts}


class FakeRepository:
    """search/lexical_search/load_evidence over the world; records every call; can fail on demand."""

    def __init__(self, world: World, *, dense: list[str], lexical_empty: bool = False, search_error=None, lexical_error=None) -> None:
        self.world, self.dense_order, self.lexical_empty = world, dense, lexical_empty
        self.search_error, self.lexical_error = search_error, lexical_error
        self.calls: list[tuple] = []

    def search(self, request):
        self.calls.append(("search", request.limit, request.approximate))
        if self.search_error:
            raise self.search_error
        return [self.world.row(cid, distance=0.1 + 0.001 * n) for n, cid in enumerate(self.dense_order)]

    def lexical_search(self, namespace, query, limit):
        self.calls.append(("lexical_search", query, limit))
        if self.lexical_error:
            raise self.lexical_error
        terms = set(query.lower().split())
        rows = []
        if self.lexical_empty:
            return rows
        for cid, (chunk, _) in self.world.items.items():
            words = set(chunk.source_text.lower().replace(",", " ").replace(".", " ").split())
            if terms and terms <= words:
                rows.append(self.world.row(cid, score=1.0))
        return rows[:limit]

    def load_evidence(self, namespace, candidates):
        self.calls.append(("load_evidence", len(candidates)))
        return self.world.evidence(candidates)

    def count(self, name: str) -> int:
        return sum(1 for call in self.calls if call[0] == name)


class FakeProvider:
    def __init__(self, *, error=None) -> None:
        self.settings, self.error, self.embedded = GeminiEmbeddingSettings(), error, []

    def embed_query(self, text):
        self.embedded.append(text)
        if self.error:
            raise self.error
        return [0.5] * 768


class ScriptedSdk:
    """Gemini SDK double: a scripted query answer and a scripted selection (verbatim quotes from the prompt)."""

    def __init__(self, *, issues=(), queries=(), picks=(), plans=None, note_from_reference=False, note_contains=None, query_error=None,
                 selection_error=None, invalid_selection=False):
        # one plan per clause: the first whose marker occurs in the prompt answers it
        self.plans = plans or [{"marker": "", "issues": list(issues), "queries": list(queries), "picks": list(picks)}]
        self.note_from_reference, self.note_contains = note_from_reference, note_contains
        self.query_error, self.selection_error, self.invalid_selection = query_error, selection_error, invalid_selection
        self.calls: list[str] = []
        self.prompts: list[str] = []
        self.ledger = None

    def count_tokens(self, **_kwargs):
        self.calls.append("count")
        return SimpleNamespace(total_tokens=300)

    def generate_content(self, **kwargs):
        prompt = kwargs["contents"]
        self.prompts.append(prompt)
        if "retrieval questions" in prompt:
            self.calls.append("query")
            if self.query_error:
                raise self.query_error
            plan = self._plan(prompt)
            payload = {"status": "ready", "legal_issues": plan["issues"], "queries": plan["queries"]}
        else:
            self.calls.append("selection")
            if self.selection_error:
                raise self.selection_error
            if self.invalid_selection:
                return self._response("{not json")
            items = [{"issue_code": code, "risk_type": risk, "focus_quote": quote, "related_quotes": []}
                     for quote, code, risk in self._plan(prompt)["picks"] if quote in prompt][:1]
            notes = []
            if self.note_from_reference:
                data = json.loads(prompt.splitlines()[-1])
                refs = next((v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict)
                             and "excerpt" in v[0]), [])
                index = next((i for i, ref in enumerate(refs) if self.note_contains in ref["excerpt"]), None)                     if self.note_contains else (0 if refs else None)
                if index is not None:
                    notes = [{"reference_index": index, "exact_quote": refs[index]["excerpt"][:120]}]
            payload = {"items": items, "legal_notes": notes}
        return self._response(json.dumps(payload, ensure_ascii=False))

    def _plan(self, prompt):
        return next((p for p in self.plans if p["marker"] in prompt), self.plans[-1])

    @staticmethod
    def _response(text):
        return SimpleNamespace(text=text, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(value="STOP"))],
                               usage_metadata=SimpleNamespace(prompt_token_count=300, candidates_token_count=40))
