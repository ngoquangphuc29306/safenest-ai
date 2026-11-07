"""Phase 1 admission core; inert without explicit trusted curation and policy.

No encoder, legal-effect date default, source allowlist, SQL write or worker wiring.
Publication can still change after lookup: transactional finalization is Phase 2.
"""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

from app.repositories.legal_corpus import EmbeddingPipeline, LegalCorpusError, LegalCorpusRepository
from app.schemas.legal_resolution import (
    CorpusChunk,
    ResolutionResult,
    RetrievalCandidate,
    RetrievalRequest,
    ReviewedCitation,
)
from app.schemas.reviews import LegalReference

UNVERIFIED_BASIS = "Chưa xác minh được căn cứ pháp luật tương ứng trong corpus đã chọn."
MISSING_POLICY = "Chưa có đủ chính sách hoặc dữ liệu kiểm duyệt để xác minh căn cứ pháp luật."
AMBIGUOUS_BASIS = "Nguồn hoặc phạm vi điều/khoản còn mơ hồ; chưa xác nhận căn cứ pháp luật."


@dataclass(frozen=True)
class ResolverPolicy:
    """Trusted deployment/curation input, not candidate fields or default legal rules.

    expected_chunk_ids is the COMPLETE reviewed inventory for the pinned pipeline.
    Otherwise an empty inner-join view could hide missing embeddings. is_applicable
    must decide temporal applicability AND relevance using the approved policy;
    returning None means insufficient evidence. No date or ranking is inferred here.
    """

    citations: tuple[ReviewedCitation, ...] = ()
    expected_chunk_ids: frozenset[UUID] | None = None
    approved_source_hosts: frozenset[str] | None = None
    is_applicable: Callable[
        [ReviewedCitation, RetrievalRequest, tuple[CorpusChunk, ...]], bool | None
    ] | None = None

    def __post_init__(self):
        # Dataclass annotations alone do not validate runtime configuration. In
        # particular, host membership in a string would mean substring matching.
        if not isinstance(self.citations, tuple) or any(
            not isinstance(citation, ReviewedCitation) for citation in self.citations
        ):
            raise ValueError("Reviewed citations must be an immutable typed manifest")
        if self.expected_chunk_ids is not None and (
            not isinstance(self.expected_chunk_ids, frozenset)
            or any(not isinstance(value, UUID) for value in self.expected_chunk_ids)
        ):
            raise ValueError("Corpus inventory must contain immutable UUID identities")
        if self.approved_source_hosts is not None and (
            not isinstance(self.approved_source_hosts, frozenset)
            or any(not isinstance(host, str) or not host or any(c.isspace() for c in host)
                   for host in self.approved_source_hosts)
        ):
            raise ValueError("Source hosts must be an explicit immutable set")
        if self.is_applicable is not None and not callable(self.is_applicable):
            raise ValueError("Applicability policy must be a trusted callable")


def _normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def keyword_candidates(
    request: RetrievalRequest, chunks: tuple[CorpusChunk, ...]
) -> tuple[RetrievalCandidate, ...]:
    """Literal bounded keyword search, no raw PostgREST filter or legal verification.

    Phrase/token boundaries avoid incidental substring hits; this is deliberately
    not BM25, semantic ranking, or a sufficient condition for citation admission.
    """
    terms = {_normalized(hint) for hint in request.search_hints if hint.strip()}
    patterns = [re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)") for term in sorted(terms)]
    return tuple(
        RetrievalCandidate(legal_chunk_id=chunk.legal_chunk_id)
        for chunk in chunks
        if any(pattern.search(_normalized(chunk.chunk_text)) for pattern in patterns)
    )


class TrustedLegalResolver:
    def __init__(
        self, repository: LegalCorpusRepository, pipeline: EmbeddingPipeline,
        policy: ResolverPolicy | None = None,
    ):
        self.repository = repository
        self.pipeline = pipeline
        self.policy = policy

    def __call__(self, hints: list[str], corpus_version: str) -> ResolutionResult:
        # Compatibility entry point for the existing parent-owned worker injection.
        return self.resolve(RetrievalRequest(corpus_version=corpus_version, search_hints=tuple(hints)))

    def resolve(self, request: RetrievalRequest) -> ResolutionResult:
        return self._resolve(request)

    def resolve_snapshot(
        self, request: RetrievalRequest, chunks: tuple[CorpusChunk, ...],
    ) -> ResolutionResult:
        """Pure admission over an already loaded trusted snapshot; NO repository I/O."""
        if not isinstance(chunks, tuple) or any(not isinstance(c, CorpusChunk) for c in chunks):
            raise LegalCorpusError("Expected an immutable typed corpus snapshot")
        return self._resolve(request, chunks)

    def _resolve(
        self, request: RetrievalRequest, snapshot: tuple[CorpusChunk, ...] | None = None,
    ) -> ResolutionResult:
        if request.corpus_version != self.pipeline.corpus_version:
            raise LegalCorpusError("Resolver corpus differs from job corpus")
        policy = self.policy
        if (
            policy is None or policy.expected_chunk_ids is None
            or not policy.approved_source_hosts or policy.is_applicable is None
        ):
            return ResolutionResult(limitations=(MISSING_POLICY,))
        if any(c.corpus_version != self.pipeline.corpus_version for c in policy.citations):
            raise LegalCorpusError("Reviewed manifest differs from pinned corpus")
        if any(part.legal_chunk_id not in policy.expected_chunk_ids
               for citation in policy.citations for part in citation.chunks):
            raise LegalCorpusError("Reviewed citation is outside the approved inventory")
        # Read only the filtered view; no caller-supplied IDs or URLs are looked up.
        chunks = self.repository.read_verified_chunks(self.pipeline) if snapshot is None else snapshot
        by_id = {chunk.legal_chunk_id: chunk for chunk in chunks}
        if frozenset(by_id) != policy.expected_chunk_ids:
            raise LegalCorpusError("Reviewed corpus inventory is unavailable or has changed")
        candidates = {item.legal_chunk_id for item in keyword_candidates(request, chunks)}
        if not candidates:
            return ResolutionResult(limitations=(UNVERIFIED_BASIS,))
        admitted = []
        abstained = False
        for citation in policy.citations:
            if not candidates.intersection(part.legal_chunk_id for part in citation.chunks):
                continue
            context = tuple(by_id.get(part.legal_chunk_id) for part in citation.chunks)
            if not self._matches_review(citation, context, policy):
                abstained = True
                continue
            # A trusted policy must explicitly accept; truthy strings/unknown do not qualify.
            if policy.is_applicable(citation, request, context) is not True:
                abstained = True
                continue
            admitted.append(citation)

        # Conflicting snapshots for the same named citation cannot be resolved by score/UUID.
        groups = defaultdict(list)
        for citation in admitted:
            groups[(citation.document_number, citation.issuing_authority,
                    citation.article_number, citation.clause_number)].append(citation)
        paired = []
        for values in groups.values():
            identities = {value.model_dump_json() for value in values}
            if len(identities) != 1:
                abstained = True
                continue
            citation = values[0]
            paired.append((LegalReference(
                legal_document_id=citation.legal_document_id,
                document_number=citation.document_number,
                article_number=citation.article_number,
                clause_number=citation.clause_number,
                source_url=citation.official_source_url,
                corpus_version=self.pipeline.corpus_version,
            ), citation))
        paired.sort(key=lambda pair: (
            pair[0].document_number, pair[0].article_number, pair[0].clause_number or "",
            str(pair[0].legal_document_id)
        ))
        limitations = (AMBIGUOUS_BASIS,) if abstained else ()
        if not paired:
            limitations = tuple(dict.fromkeys((*limitations, UNVERIFIED_BASIS)))
        return ResolutionResult(
            tuple(ref for ref, _ in paired[:5]), limitations,
            tuple(citation for _, citation in paired[:5]),
        )

    @staticmethod
    def _matches_review(citation, context, policy) -> bool:
        try:
            url = urlsplit(citation.official_source_url)
            port = url.port
        except ValueError:
            return False
        if (
            not citation.context_complete or url.scheme != "https"
            or any(character.isspace() for character in citation.official_source_url)
            or url.hostname not in policy.approved_source_hosts or url.username or url.password
            or url.fragment or port not in (None, 443)
            or citation.effective_from is None
            or (citation.effective_until is not None and citation.effective_until < citation.effective_from)
            or len({part.legal_chunk_id for part in citation.chunks}) != len(citation.chunks)
        ):
            return False
        if not any((part.article_number, part.clause_number) == (
            citation.article_number, citation.clause_number
        ) for part in citation.chunks):
            return False
        for part, chunk in zip(citation.chunks, context, strict=True):
            if chunk is None or any(getattr(chunk, field) != getattr(citation, field) for field in (
                "legal_document_id", "document_number", "issuing_authority", "official_source_url",
                "source_sha256", "corpus_version", "effective_from", "effective_until",
            )) or any(getattr(chunk, field) != getattr(part, field) for field in (
                "legal_chunk_id", "chunk_index", "content_sha256", "article_number", "clause_number",
            )):
                return False
        return True
