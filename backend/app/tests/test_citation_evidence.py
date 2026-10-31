"""Phase 2A content-free protocol, fake RPCs only; SQL tests are separate."""

import json
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.repositories.citation_ledger import CitationLedgerRepository
from app.schemas.citation_evidence import CitationEvidenceBundle, FrozenCitationContext
from app.services.citation_evidence import (
    CitationEvidenceError,
    canonical_evidence,
    evidence_digest,
    not_configured_bundle,
    validate_report_binding,
)
from app.tests.test_review_models import report


def empty_bundle():
    artifact = report()
    bundle = not_configured_bundle(artifact, review_id=uuid4(), run_id=uuid4(), contract_id=uuid4())
    return artifact, bundle


def test_zero_citation_header_is_not_fake_verification_and_digest_is_deterministic():
    artifact, bundle = empty_bundle()
    assert bundle.findings == () and bundle.context.policy_id is None
    shuffled = dict(reversed(list(bundle.model_dump(mode="json").items())))
    assert evidence_digest(bundle) == evidence_digest(CitationEvidenceBundle.model_validate(shuffled))
    assert evidence_digest(bundle) == sha256(canonical_evidence(bundle)).hexdigest()
    assert b"document_summary" not in canonical_evidence(bundle)
    validate_report_binding(artifact, bundle)


@pytest.mark.parametrize("key,value", [
    ("protocol_version", "unapproved-v2"), ("report_digest", "f"),
    ("corpus_version", "another"), ("raw_prompt", "private"),
    ("private_embedding", [0.1]), ("query", "private"),
])
def test_protocol_rejects_unknown_fields_and_identity_mismatch(key, value):
    _, bundle = empty_bundle()
    data = bundle.model_dump(mode="json") | {key: value}
    with pytest.raises(ValidationError):
        CitationEvidenceBundle.model_validate(data)


@pytest.mark.parametrize("field", ["policy_id", "manifest_id", "policy_epoch", "manifest_digest"])
def test_registry_context_must_be_complete(field):
    context = FrozenCitationContext(corpus_version="demo").model_dump(mode="json")
    context[field] = str(uuid4()) if field.endswith("_id") else 1 if field.endswith("epoch") else "a"*64
    with pytest.raises(ValidationError):
        FrozenCitationContext.model_validate(context)


def test_evidence_cannot_be_bound_to_changed_report_or_arbitrary_reference():
    artifact, bundle = empty_bundle()
    artifact.document_summary += " changed"
    with pytest.raises(CitationEvidenceError):
        validate_report_binding(artifact, bundle)


def verified_data():
    _, bundle = empty_bundle()
    data = bundle.model_dump(mode="json")
    data["context"].update(policy_id=str(uuid4()), manifest_id=str(uuid4()), policy_epoch=1,
                           manifest_epoch=1, policy_digest="a"*64, manifest_digest="b"*64)
    data["findings"] = [{"finding_ordinal": 1, "finding_id": "finding-1", "outcome": "verified",
                         "references": [{"reference_ordinal": 1, "legal_document_id": str(uuid4()),
                                         "source_sha256": "a"*64, "approval_epoch": 2,
                                         "article_number": "1", "clause_number": None,
                                         "chunks": [{"legal_chunk_id": str(uuid4()), "chunk_index": 0,
                                                     "content_sha256": "c"*64, "article_number": "1",
                                                     "clause_number": None}]}]}]
    return data


@pytest.mark.parametrize("mutation", [
    lambda d: d["findings"][0].update(outcome="abstained"),
    lambda d: d["findings"][0].update(references=[]),
    lambda d: d["findings"][0].update(finding_id="finding-2"),
    lambda d: d["findings"][0].update(finding_ordinal=2),
    lambda d: d["findings"][0]["references"][0].update(reference_ordinal=2),
    lambda d: d["findings"][0]["references"][0].update(approval_epoch=0),
    lambda d: d["findings"][0]["references"][0]["chunks"][0].update(article_number="different"),
    lambda d: d["findings"][0]["references"][0]["chunks"].append(
        deepcopy(d["findings"][0]["references"][0]["chunks"][0])),
    lambda d: d["findings"][0]["references"].append(
        d["findings"][0]["references"][0] | {"reference_ordinal": 2}),
    lambda d: d["findings"][0]["references"][0].update(raw_text="forbidden"),
    lambda d: d["findings"][0]["references"][0]["chunks"][0].update(private_query="forbidden"),
])
def test_evidence_bijection_bounds_and_no_private_payload(mutation):
    data = verified_data()
    mutation(data)
    with pytest.raises(ValidationError):
        CitationEvidenceBundle.model_validate(data)


def test_canonical_is_utf8_and_size_is_bounded():
    data = verified_data()
    data["findings"][0]["references"][0]["article_number"] = "Điều 1"
    data["findings"][0]["references"][0]["chunks"][0]["article_number"] = "Điều 1"
    bundle = CitationEvidenceBundle.model_validate(data)
    assert "Điều 1".encode() in canonical_evidence(bundle)
    # 30 findings * 5 references * 100 complete chunks exceed the protocol budget.
    ref = deepcopy(data["findings"][0]["references"][0])
    ref["chunks"] = [ref["chunks"][0] | {"legal_chunk_id": str(uuid4()), "chunk_index": i}
                     for i in range(100)]
    data["findings"] = [{"finding_ordinal": f, "finding_id": f"finding-{f}", "outcome": "verified",
                         "references": [ref | {"reference_ordinal": r, "legal_document_id": str(uuid4())}
                                        for r in range(1, 6)]} for f in range(1, 31)]
    with pytest.raises(CitationEvidenceError):
        canonical_evidence(CitationEvidenceBundle.model_validate(data))


@pytest.mark.parametrize("response", [None, False, {}, {"outcome": "empty"}, {"outcome": "accepted", "extra": True}])
def test_lost_or_malformed_finish_ack_does_not_become_success(response):
    artifact, bundle = empty_bundle()
    client = Mock()
    client.rpc.return_value.execute.return_value = SimpleNamespace(data=response)
    with pytest.raises(CitationEvidenceError):
        CitationLedgerRepository(client).finish(uuid4(), uuid4(), artifact, bundle)


@pytest.mark.parametrize("outcome", ["accepted", "replayed", "source_changed", "stale", "deleted", "conflict"])
def test_internal_outcomes_are_not_new_http_statuses(outcome):
    artifact, bundle = empty_bundle()
    client = Mock()
    client.rpc.return_value.execute.return_value = SimpleNamespace(data={"outcome": outcome})
    assert CitationLedgerRepository(client).finish(uuid4(), uuid4(), artifact, bundle).outcome == outcome
    assert json.dumps(client.rpc.call_args.args[1]["p_bundle"], ensure_ascii=False)


def test_database_timeout_is_trusted_pipeline_failure_not_empty_evidence():
    artifact, bundle = empty_bundle()
    client = Mock()
    client.rpc.return_value.execute.side_effect = httpx.ReadTimeout("synthetic transport failure")
    with pytest.raises(httpx.ReadTimeout):
        CitationLedgerRepository(client).finish(uuid4(), uuid4(), artifact, bundle)


@pytest.mark.parametrize("ack", [False, None, "true", {}])
def test_parent_validation_ack_is_strict(ack):
    artifact, bundle = empty_bundle()
    client = Mock()
    client.rpc.return_value.execute.return_value = SimpleNamespace(data=ack)
    with pytest.raises(CitationEvidenceError):
        CitationLedgerRepository(client).acknowledge(uuid4(), uuid4(), uuid4(), artifact, bundle)
