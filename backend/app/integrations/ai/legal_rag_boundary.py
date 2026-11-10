"""Parent-owned trust boundary for Legal RAG reads; the isolated child never holds a database credential.

The AI core already depends on the ``LegalRetrievalRepository`` Protocol (search, lexical_search, exact_lookup,
load_evidence). ``BrokeredLegalRetrievalRepository`` implements it for the child by forwarding plain JSON to a
transport; ``RetrievalBroker`` runs in the parent, owns the real repository and serves ONLY those four reads for ONE
approved namespace within a fixed budget. No write RPC, table name, SQL, credential or provenance identity can be
named by the child. This module is transport-agnostic: wiring it onto the worker pipe is a separate, reviewed change.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.integrations.ai import telemetry
from app.integrations.ai.provenance import ComponentMetadata, ProvenanceError, event_sink, operation
from app.integrations.ai.retrieval_channel import current_transport
from app.repositories.legal_vectors import LegalVectorStoreError
from app.schemas.legal_ingestion import VectorNamespace, VectorSearchRequest
from app.schemas.legal_retrieval import RetrievedCandidate
from app.services.legal_retrieval import POOL_SIZE

MAX_SERVED_ROWS = 600  # evidence rows kept per kind so the parent can re-check what the child later names
MAX_EVIDENCE_CANDIDATES = 120  # same cap as SupabaseLegalVectorRepository.load_evidence
MVP_READS_PER_KIND = 100  # per dense / lexical / evidence kind in one review (owner trial, H3)
MVP_REWRITES_PER_QUERY = 1  # equals mvp_contract_review.MAX_RETRIEVAL_REWRITES_PER_QUERY (asserted by a test)
MAX_TEXT = 200
MAX_QUERY = 2000
_SAFE_CODE = re.compile(r"^[A-Z0-9_]{1,64}$")
_KEYS = {
    "search": {"op", "request"},
    "lexical_search": {"op", "namespace", "query", "limit"},
    "exact_lookup": {"op", "namespace", "document_number", "article_number", "clause_number", "point_label", "limit"},
    "load_evidence": {"op", "namespace", "candidates"},
}


class RetrievalRefused(RuntimeError):
    """Safe refusal; ``code`` is a fixed identifier and the message never carries request or database detail."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class RetrievalPolicy:
    namespace: VectorNamespace
    max_search: int
    max_lexical: int
    max_exact: int
    max_evidence: int
    max_pool: int = POOL_SIZE
    max_response_bytes: int = 4 * 1024 * 1024
    max_total: int | None = None  # aggregate reads across every branch; defaults to the sum of the branch budgets

    def __post_init__(self):
        budgets = (self.max_search, self.max_lexical, self.max_exact, self.max_evidence)
        if not all(type(n) is int and 1 <= n <= 500 for n in budgets):
            raise ValueError("retrieval budgets must be integers between 1 and 500")
        if self.max_total is None:
            object.__setattr__(self, "max_total", sum(budgets))
        elif type(self.max_total) is not int or not 1 <= self.max_total <= sum(budgets):
            raise ValueError("aggregate retrieval budget must be between 1 and the sum of the branch budgets")
        if type(self.max_pool) is not int or not 1 <= self.max_pool <= POOL_SIZE:
            raise ValueError("retrieval pool exceeds the AI core pool size")
        if type(self.max_response_bytes) is not int or not 1 <= self.max_response_bytes <= 16 * 1024 * 1024:
            raise ValueError("invalid response size limit")

    @classmethod
    def for_queries(cls, namespace: VectorNamespace, max_queries: int) -> RetrievalPolicy:
        return cls(namespace, max_queries, max_queries, max_queries, max_queries)

    @classmethod
    def for_mvp_review(cls, namespace: VectorNamespace) -> RetrievalPolicy:
        """AI flow: at most MAX_QUERIES_TOTAL queries, each retrieved once and rewritten once; every retrieve()
        is one dense + one lexical read and every expand() one evidence read. Exact lookup is unused by that flow,
        so it only draws from the aggregate. Database retries happen inside the parent repository, not here.

        Owner trial (Phase III-H3): 100 reads per kind, 300 in total. One full pass needs at most
        MAX_QUERIES_TOTAL * (1 + MVP_REWRITES_PER_QUERY) = 60 per kind, so a single candidate attempt always fits with
        margin; the budget is still shared by the whole review and is never reset."""
        return cls(namespace, MVP_READS_PER_KIND, MVP_READS_PER_KIND, MVP_READS_PER_KIND, MVP_READS_PER_KIND,
                   max_total=3 * MVP_READS_PER_KIND)


def retrieval_metadata(namespace: VectorNamespace, corpus_version: str) -> ComponentMetadata:
    """Index identity for provenance; Gemini reports no revision, so none is recorded."""
    return ComponentMetadata(
        stage="retrieval", provider="gemini", pipeline_version=namespace.storage_version,
        embedding_model=namespace.model_id, dimension=namespace.output_dimensionality,
        corpus_version=corpus_version, input_policy_version=namespace.input_policy_version,
        embedding_namespace_id=namespace.namespace_id,
    )


@dataclass
class RetrievalBroker:
    repository: object
    policy: RetrievalPolicy
    guard: Callable[[], None] | None = None  # parent deadline/lease check; raises to stop retrieval
    metadata: ComponentMetadata | None = None  # parent-chosen provenance identity; never child-supplied
    # True: refuse to read unless an acknowledging recorder is active. The recorder's receipt is the fence: the
    # database checks lease token, execution and contract state when it accepts the start and finish receipts.
    require_fence: bool = False
    _used: dict = field(default_factory=dict, init=False, repr=False)
    _total: int = field(default=0, init=False, repr=False)
    _closed: bool = field(default=False, init=False, repr=False)
    _served: dict = field(default_factory=lambda: {"chunks": {}, "documents": {}, "contexts": {}}, init=False, repr=False)

    def __post_init__(self):
        if self.repository is None:
            raise RetrievalRefused("RETRIEVAL_UNAVAILABLE")
        if self.metadata is not None and (
            self.metadata.stage != "retrieval" or self.metadata.provider != "gemini"
            or self.metadata.embedding_namespace_id != self.policy.namespace.namespace_id
        ):
            raise RetrievalRefused("RETRIEVAL_METADATA_MISMATCH")

    def close(self) -> None:
        """Stop serving for good (deadline, lease loss or an abandoned database call)."""
        self._closed = True

    def served_evidence(self) -> dict:
        """The evidence rows this parent-owned broker itself returned (never anything the child sent), keyed by identity."""
        return {kind: dict(rows) for kind, rows in self._served.items()}

    def _remember(self, data: dict) -> None:
        identity = {
            "chunks": lambda row: (row["namespace_id"], row["chunk_id"]),
            "documents": lambda row: (row["namespace_id"], row["document_id"], row["source_sha256"]),
            "contexts": lambda row: (row["namespace_id"], row["context_id"]),
        }
        for kind, rows in data.items():
            store = self._served[kind]
            for row in rows:
                try:
                    key = identity[kind](row)
                except KeyError:
                    continue
                if key not in store and len(store) < MAX_SERVED_ROWS:
                    store[key] = row

    def handle(self, request: object) -> dict:
        try:
            if self._closed:
                raise RetrievalRefused("RETRIEVAL_UNAVAILABLE")
            return {"ok": self._serve(request)}
        except RetrievalRefused as refusal:
            return {"error": refusal.code}
        except Exception:  # noqa: BLE001 - never surface exception text, which may hold queries or secrets
            return {"error": "RETRIEVAL_FAILED"}

    # --- request validation ---------------------------------------------------------------------
    def _namespace(self, raw: object) -> VectorNamespace:
        try:
            namespace = VectorNamespace.model_validate(raw)
        except (ValidationError, TypeError, ValueError):
            raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID") from None
        if namespace != self.policy.namespace:
            raise RetrievalRefused("RETRIEVAL_NAMESPACE_DENIED")
        return namespace

    def _limit(self, value: object) -> int:
        if type(value) is not int:
            raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID")
        if not 1 <= value <= self.policy.max_pool:
            raise RetrievalRefused("RETRIEVAL_LIMIT_EXCEEDED")
        return value

    @staticmethod
    def _text(value: object, maximum: int, *, required: bool = True) -> str | None:
        if value is None and not required:
            return None
        if not isinstance(value, str) or not value.strip() or len(value) > maximum:
            raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID")
        return value

    def _prepare(self, request: object):
        if not isinstance(request, dict):
            raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID")
        op = request.get("op")
        if not isinstance(op, str):
            raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID")
        if op not in _KEYS:
            raise RetrievalRefused("RETRIEVAL_OP_NOT_ALLOWED")
        if set(request) != _KEYS[op]:
            raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID")
        policy = self.policy
        if op == "search":
            try:
                search = VectorSearchRequest.model_validate(request["request"])
            except (ValidationError, TypeError, ValueError):
                raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID") from None
            if search.namespace != policy.namespace:
                raise RetrievalRefused("RETRIEVAL_NAMESPACE_DENIED")
            if search.approximate:
                raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID")
            self._limit(search.limit)
            return op, policy.max_search, (search,), search.limit
        namespace = self._namespace(request["namespace"])
        if op == "lexical_search":
            query = self._text(request["query"], MAX_QUERY)
            limit = self._limit(request["limit"])
            return op, policy.max_lexical, (namespace, query, limit), limit
        if op == "exact_lookup":
            selectors = [self._text(request[k], MAX_TEXT, required=False)
                         for k in ("document_number", "article_number", "clause_number", "point_label")]
            if not any(selectors):
                raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID")
            limit = self._limit(request["limit"])
            return op, policy.max_exact, (namespace, *selectors, limit), limit
        raw = request["candidates"]
        if not isinstance(raw, list):
            raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID")
        if len(raw) > MAX_EVIDENCE_CANDIDATES:
            raise RetrievalRefused("RETRIEVAL_LIMIT_EXCEEDED")
        try:
            candidates = [RetrievedCandidate.model_validate(item) for item in raw]
        except (ValidationError, TypeError, ValueError):
            raise RetrievalRefused("RETRIEVAL_REQUEST_INVALID") from None
        if any(c.namespace_id != policy.namespace.namespace_id for c in candidates):
            raise RetrievalRefused("RETRIEVAL_NAMESPACE_DENIED")
        return op, policy.max_evidence, (namespace, candidates), MAX_EVIDENCE_CANDIDATES

    # --- execution ------------------------------------------------------------------------------
    def _check(self) -> None:
        if self.guard is None:
            return
        try:
            self.guard()
        except TimeoutError:
            raise RetrievalRefused("RETRIEVAL_DEADLINE") from None
        except Exception:  # noqa: BLE001 - lost lease, cancellation or any parent-side stop
            raise RetrievalRefused("RETRIEVAL_FENCED") from None

    def _serve(self, request: object):
        op, budget, args, limit = self._prepare(request)
        if self.require_fence and event_sink() is None:
            raise RetrievalRefused("RETRIEVAL_FENCED")
        self._check()
        if self._used.get(op, 0) >= budget or self._total >= self.policy.max_total:
            raise RetrievalRefused("RETRIEVAL_BUDGET_EXCEEDED")
        self._used[op] = self._used.get(op, 0) + 1  # failed reads also consume budget
        self._total += 1
        method = getattr(self.repository, op)
        started, outcome = time.monotonic(), "error"
        try:
            if self.metadata is not None:
                with operation(self.metadata):  # ACK happens before the read
                    data = method(*args)
            else:
                data = method(*args)
            outcome = "success"
        except RetrievalRefused:
            raise
        except ProvenanceError:
            raise RetrievalRefused("RETRIEVAL_PROVENANCE_REJECTED") from None
        except LegalVectorStoreError as error:
            raise RetrievalRefused(error.code if _SAFE_CODE.fullmatch(str(error.code)) else "RETRIEVAL_FAILED") from None
        except Exception:  # noqa: BLE001
            raise RetrievalRefused("RETRIEVAL_FAILED") from None
        finally:
            # Where retrieval time goes, per database read (no query text, no rows). Recorded even for a read the session abandoned.
            telemetry.record("broker_read", operation=op, outcome=outcome,
                             elapsed_ms=round((time.monotonic() - started) * 1000))
        self._check()  # a result that arrives after the deadline or lease loss is discarded
        validated = self._validated(op, data, limit)
        if op == "load_evidence":
            self._remember(validated)
        return validated

    def _validated(self, op: str, data: object, limit: int):
        namespace_id = self.policy.namespace.namespace_id
        try:
            size = len(json.dumps(data, allow_nan=False, ensure_ascii=False).encode("utf-8"))
        except (TypeError, ValueError):
            raise RetrievalRefused("RETRIEVAL_RESPONSE_INVALID") from None
        if size > self.policy.max_response_bytes:
            raise RetrievalRefused("RETRIEVAL_RESPONSE_INVALID")
        if op == "load_evidence":
            if not isinstance(data, dict) or set(data) != {"chunks", "documents", "contexts"}:
                raise RetrievalRefused("RETRIEVAL_RESPONSE_INVALID")
            for rows in data.values():
                if not isinstance(rows, list) or len(rows) > MAX_EVIDENCE_CANDIDATES or not all(
                    isinstance(row, dict) for row in rows
                ):
                    raise RetrievalRefused("RETRIEVAL_RESPONSE_INVALID")
                if any(row.get("namespace_id") != namespace_id for row in rows):
                    raise RetrievalRefused("RETRIEVAL_NAMESPACE_DENIED")
            return data
        if not isinstance(data, list) or len(data) > limit or not all(isinstance(row, dict) for row in data):
            raise RetrievalRefused("RETRIEVAL_RESPONSE_INVALID")
        if any(row.get("namespace_id", namespace_id) != namespace_id for row in data):
            raise RetrievalRefused("RETRIEVAL_NAMESPACE_DENIED")
        for row in data:
            self._bound_to_namespace(row)
        return data

    def _bound_to_namespace(self, row: dict) -> None:
        """legal_rag_search / _lexical_search / _exact_lookup return no namespace_id column. The RPC filters by the
        namespace id the parent supplied; independently, the stored payload must carry that namespace's identity."""
        request = row.get("payload", {}).get("request") if isinstance(row.get("payload"), dict) else None
        decision = request.get("activation_decision") if isinstance(request, dict) else None
        if not isinstance(request, dict) or not isinstance(decision, dict):
            raise RetrievalRefused("RETRIEVAL_RESPONSE_INVALID")
        ns = self.policy.namespace
        if (request.get("model_id"), request.get("model_revision"), request.get("output_dimensionality"),
                request.get("input_policy_version"), decision.get("policy_version"), decision.get("approval_sha256")
                ) != (ns.model_id, ns.model_revision, ns.output_dimensionality, ns.input_policy_version,
                      ns.eligibility_policy_version, ns.approval_sha256):
            raise RetrievalRefused("RETRIEVAL_NAMESPACE_DENIED")


class BrokeredLegalRetrievalRepository:
    """Child-side ``LegalRetrievalRepository``: no client, URL or key; every read is a JSON request to the parent."""

    __slots__ = ("_transport",)

    def __init__(self, transport: Callable[[dict], dict] | None):
        self._transport = transport

    def _call(self, request: dict):
        if self._transport is None:
            raise LegalVectorStoreError("RETRIEVAL_UNAVAILABLE")
        try:
            response = self._transport(request)
        except Exception:  # noqa: BLE001
            response = None
        if not isinstance(response, dict) or ("ok" in response) == ("error" in response):
            raise LegalVectorStoreError("RETRIEVAL_UNAVAILABLE")
        if "error" in response:
            code = response["error"]
            raise LegalVectorStoreError(code if isinstance(code, str) and _SAFE_CODE.fullmatch(code) else "RETRIEVAL_FAILED")
        return response["ok"]

    def search(self, request: VectorSearchRequest) -> list[dict]:
        return self._call({"op": "search", "request": request.model_dump(mode="json")})

    def lexical_search(self, namespace: VectorNamespace, query: str, limit: int) -> list[dict]:
        return self._call({"op": "lexical_search", "namespace": namespace.model_dump(mode="json"),
                           "query": query, "limit": limit})

    def exact_lookup(self, namespace: VectorNamespace, document_number: str | None, article_number: str | None,
                     clause_number: str | None, point_label: str | None, limit: int) -> list[dict]:
        return self._call({"op": "exact_lookup", "namespace": namespace.model_dump(mode="json"),
                           "document_number": document_number, "article_number": article_number,
                           "clause_number": clause_number, "point_label": point_label, "limit": limit})

    def load_evidence(self, namespace: VectorNamespace, candidates: list[RetrievedCandidate]) -> dict:
        return self._call({"op": "load_evidence", "namespace": namespace.model_dump(mode="json"),
                           "candidates": [c.model_dump(mode="json") for c in candidates]})


def current_retrieval_repository() -> BrokeredLegalRetrievalRepository:
    """Seam for a future adapter running in the isolated child: the repository bound to the parent pipe.

    Outside the child there is no transport, so every read fails closed with RETRIEVAL_UNAVAILABLE."""
    return BrokeredLegalRetrievalRepository(current_transport())
