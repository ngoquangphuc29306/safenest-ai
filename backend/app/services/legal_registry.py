"""B2 snapshot admission from a single DB registry read, synthetic-only and inert.

No executable policy from SQL, provider calls, source fetch or production wiring.
This does not establish real curator authority, temporal applicability or freshness
after the read transaction; B4 finalization must independently revalidate sources.
"""

import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.integrations.ai.provenance import report_digest
from app.repositories.legal_corpus import EmbeddingPipeline
from app.repositories.legal_registry import LegalRegistryRepository, RegistryReadError
from app.schemas.legal_registry import (
    MAX_REGISTRY_BYTES,
    ManifestArtifact,
    RegistryScope,
    SyntheticPolicyArtifact,
)
from app.schemas.legal_resolution import ReviewedCitation
from app.schemas.review_bridge import FrozenReviewIdentity, ReviewedSourceApproval
from app.services.citation_evidence import CitationEvidenceError
from app.services.legal_resolver import ResolverPolicy
from app.services.review_citations import ReviewedResolverSnapshot


@dataclass(frozen=True)
class LoadedRegistry:
    identity: FrozenReviewIdentity
    snapshot: ReviewedResolverSnapshot | None


def _require(condition, reason="snapshot_mismatch"):
    if not condition:
        raise RegistryReadError(reason)


class TrustedRegistryLoader:
    def __init__(self, repository: LegalRegistryRepository):
        self.repository = repository

    def load(self, scope: RegistryScope) -> LoadedRegistry:
        data = self.repository.read(scope)
        identity = data.identity
        _require(identity is not None, "invalid_context")
        _require(
            all(
                getattr(identity, name) == getattr(scope, name)
                for name in (
                    "job_id",
                    "lease_token",
                    "review_id",
                    "run_id",
                    "contract_id",
                )
            )
            and identity.context.corpus_version == scope.corpus_version,
            "identity_mismatch",
        )
        _require(scope.corpus_version.startswith("demo-"), "unsupported_policy")
        if data.outcome == "not_configured":
            _require(
                identity.context.policy_id is None
                and data.payload is None
                and data.payload_digest is None,
                "invalid_context",
            )
            return LoadedRegistry(identity, None)
        _require(
            data.payload is not None and identity.context.policy_id is not None, "invalid_context"
        )
        payload = data.payload
        # Hash ORIGINAL artifact dictionaries, not a model_dump that could coerce
        # values/insert defaults. SQL/Python use the existing canonical protocol.
        # The repository checked the original wire payload digest before coercion.
        _require(
            len(
                json.dumps(
                    payload.model_dump(mode="json"),
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode()
            )
            <= MAX_REGISTRY_BYTES,
            "response_too_large",
        )
        for prefix in ("policy", "manifest"):
            release = getattr(payload, prefix)
            _require(release.approved, "release_withdrawn")
            _require(
                release.id == getattr(identity.context, prefix + "_id")
                and release.digest == getattr(identity.context, prefix + "_digest")
                and release.corpus_version == scope.corpus_version
            )
            _require(
                release.approval_epoch == getattr(identity.context, prefix + "_epoch"),
                "epoch_changed",
            )
            _require(report_digest(release.artifact) == release.digest)
        try:
            manifest = ManifestArtifact.model_validate(payload.manifest.artifact)
            policy = SyntheticPolicyArtifact.model_validate(payload.policy.artifact)
        except ValidationError:
            raise RegistryReadError("unsupported_policy") from None
        _require(
            policy.manifest_digest == payload.manifest.digest
            and manifest.corpus_version == scope.corpus_version
        )
        documents = {d.legal_document_id: d for d in payload.documents}
        chunks = {c.legal_chunk_id: c for c in payload.chunks}
        expected_sources = {c.legal_document_id for c in manifest.citations}
        expected_chunks = {p.legal_chunk_id for c in manifest.citations for p in c.chunks}
        _require(
            len(documents)
            == len(payload.documents)
            == payload.expected_source_count
            == len(expected_sources)
            and len(chunks)
            == len(payload.chunks)
            == payload.expected_chunk_count
            == len(expected_chunks)
            and len(manifest.citations) == payload.expected_citation_count
            and set(documents) == expected_sources
            and set(chunks) == expected_chunks,
            "incomplete_snapshot",
        )
        identities = [
            (c.legal_document_id, c.article_number, c.clause_number) for c in manifest.citations
        ]
        _require(len(identities) == len(set(identities)), "incomplete_snapshot")
        reviewed = []
        for citation in manifest.citations:
            document = documents[citation.legal_document_id]
            _require(citation.context_complete, "incomplete_snapshot")
            _require(
                document.title.startswith("[DEMO]")
                and document.document_number.startswith("[DEMO]")
                and document.issuing_authority.startswith("[DEMO]"),
                "unsupported_policy",
            )
            try:
                url = urlsplit(document.official_source_url)
                _require(
                    url.scheme == "https"
                    and url.hostname == "example.invalid"
                    and url.port in (None, 443)
                    and not url.username
                    and not url.password
                    and not url.fragment
                    and not any(c.isspace() for c in document.official_source_url),
                    "unreviewed_host",
                )
            except ValueError:
                raise RegistryReadError("unreviewed_host") from None
            _require(
                document.corpus_version == scope.corpus_version
                and citation.source_sha256 == document.source_sha256
                and citation.approval_epoch == document.approval_epoch
            )
            ref = citation.reference
            _require(
                ref.legal_document_id == document.legal_document_id
                and ref.document_number == document.document_number
                and str(ref.source_url) == document.official_source_url
                and ref.corpus_version == scope.corpus_version
                and (ref.article_number, ref.clause_number)
                == (citation.article_number, citation.clause_number)
            )
            _require(
                document.effective_from is not None
                and (
                    document.effective_until is None
                    or document.effective_until >= document.effective_from
                ),
                "incomplete_snapshot",
            )
            _require(
                len({p.legal_chunk_id for p in citation.chunks}) == len(citation.chunks)
                and any(
                    (p.article_number, p.clause_number)
                    == (citation.article_number, citation.clause_number)
                    for p in citation.chunks
                ),
                "incomplete_snapshot",
            )
            for part in citation.chunks:
                chunk = chunks[part.legal_chunk_id]
                _require(
                    all(
                        getattr(chunk, key) == getattr(document, key)
                        for key in (
                            "legal_document_id",
                            "document_number",
                            "issuing_authority",
                            "official_source_url",
                            "source_sha256",
                            "corpus_version",
                            "effective_from",
                            "effective_until",
                        )
                    )
                    and all(
                        getattr(chunk, key) == getattr(part, key)
                        for key in (
                            "legal_chunk_id",
                            "chunk_index",
                            "content_sha256",
                            "article_number",
                            "clause_number",
                        )
                    )
                )
            reviewed.append(
                ReviewedCitation(
                    **{
                        key: getattr(document, key)
                        for key in (
                            "legal_document_id",
                            "document_number",
                            "issuing_authority",
                            "official_source_url",
                            "source_sha256",
                            "corpus_version",
                            "effective_from",
                            "effective_until",
                        )
                    },
                    article_number=citation.article_number,
                    clause_number=citation.clause_number,
                    context_complete=True,
                    chunks=tuple(p.model_dump() for p in citation.chunks),
                )
            )
        approved = tuple(reviewed)

        def synthetic_applicability(citation, request, context):
            # Reviewed SYNTHETIC allowlist membership only. No real legal-effect
            # date, transitional rule, AI relevance or policy code is inferred.
            return request.corpus_version == scope.corpus_version and citation in approved

        pipeline = manifest.pipeline
        try:
            snapshot = ReviewedResolverSnapshot(
                identity.context,
                EmbeddingPipeline(
                    scope.corpus_version,
                    pipeline.model_revision,
                    pipeline.preprocessing_version,
                    pipeline.segmenter_id,
                    pipeline.segmenter_version,
                ),
                ResolverPolicy(
                    approved,
                    frozenset(expected_chunks),
                    frozenset({"example.invalid"}),
                    synthetic_applicability,
                ),
                payload.chunks,
                tuple(
                    ReviewedSourceApproval(
                        legal_document_id=d.legal_document_id,
                        corpus_version=d.corpus_version,
                        source_sha256=d.source_sha256,
                        approval_epoch=d.approval_epoch,
                    )
                    for d in payload.documents
                ),
            )
        except (ValidationError, ValueError, CitationEvidenceError):
            raise RegistryReadError("snapshot_mismatch") from None
        return LoadedRegistry(identity, snapshot)
