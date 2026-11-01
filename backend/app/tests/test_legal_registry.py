"""Synthetic-only B2 wire/SDK tests. Real PostgreSQL checks are a separate harness."""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from postgrest.exceptions import APIError

from app.integrations.ai.provenance import report_digest, tracing
from app.repositories.legal_registry import (
    LegalRegistryRepository,
    RegistryReadError,
    RegistryTransportError,
)
from app.schemas.legal_registry import RegistryScope
from app.services.legal_registry import TrustedRegistryLoader
from app.services.review_citations import generate_citation_review
from app.tests.test_legal_resolver_worker import legal_candidate
from app.tests.test_review_citation_bridge import Acknowledgements, SyntheticAdapter, inputs
from app.workers.provenance import ProvenanceRecorder


def seal(data):
    payload = data.get("payload")
    data["payload_digest"] = report_digest(payload) if payload is not None else None
    return data


def registry_wire(configured=True):
    identity, analysis, snapshot = inputs(configured=configured)
    scope = RegistryScope(
        **{
            k: getattr(identity, k)
            for k in (
                "job_id",
                "lease_token",
                "review_id",
                "run_id",
                "contract_id",
            )
        },
        execution_id=uuid4(),
        corpus_version=analysis.corpus_version,
    )
    context = identity.context.model_dump(mode="json")
    payload = None
    if snapshot:
        c = snapshot.policy.citations[0]
        approval = snapshot.approvals[0]
        reference = {
            "legal_document_id": str(c.legal_document_id),
            "document_number": c.document_number,
            "article_number": c.article_number,
            "clause_number": c.clause_number,
            "source_url": c.official_source_url,
            "corpus_version": c.corpus_version,
        }
        manifest = {
            "corpus_version": scope.corpus_version,
            "pipeline": {
                "embedding_model": "bkai-foundation-models/vietnamese-bi-encoder",
                "dimension": 768,
                **{
                    key: getattr(snapshot.pipeline, key)
                    for key in (
                        "model_revision",
                        "preprocessing_version",
                        "segmenter_id",
                        "segmenter_version",
                    )
                },
            },
            "citations": [
                {
                    "legal_document_id": str(c.legal_document_id),
                    "source_sha256": c.source_sha256,
                    "approval_epoch": approval.approval_epoch,
                    "article_number": c.article_number,
                    "clause_number": None,
                    "context_complete": True,
                    "reference": reference,
                    "chunks": [p.model_dump(mode="json") for p in c.chunks],
                }
            ],
        }
        mdigest = report_digest(manifest)
        policy = {"kind": "synthetic-reviewed-allowlist-v1", "manifest_digest": mdigest}
        pdigest = report_digest(policy)
        context.update(manifest_digest=mdigest, policy_digest=pdigest)

        def release(prefix, artifact, digest):
            return {
                "id": context[prefix + "_id"],
                "corpus_version": scope.corpus_version,
                "approved": True,
                "approval_epoch": context[prefix + "_epoch"],
                "digest": digest,
                "artifact": artifact,
            }

        document = {
            key: getattr(c, key)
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
        }
        document = {k: str(v) if v is not None else None for k, v in document.items()}
        document.update(
            title="[DEMO] Synthetic only",
            legal_status="verified_active",
            verified_by=str(uuid4()),
            verified_at="2026-10-31T00:00:00+00:00",
            approval_epoch=approval.approval_epoch,
        )
        payload = {
            "manifest": release("manifest", manifest, mdigest),
            "policy": release("policy", policy, pdigest),
            "documents": [document],
            "chunks": [chunk.model_dump(mode="json") for chunk in snapshot.chunks],
            "expected_source_count": 1,
            "expected_chunk_count": 1,
            "expected_citation_count": 1,
        }
    data = {
        "protocol_version": "trusted-registry-b2-v1",
        "outcome": "loaded" if configured else "not_configured",
        "environment": {
            "database_name": "safenest_mvp_validation_" + "a" * 32,
            "test_environment": "disposable_local",
        },
        "identity": identity.model_dump(mode="json") | {"context": context},
        "payload": payload,
    }
    return scope, analysis, seal(data)


def client(data):
    sdk = Mock()
    sdk.supabase_url = "http://127.0.0.1:55321/"
    sdk.rpc.return_value.execute.return_value = SimpleNamespace(data=data)
    return sdk


def load(data, scope):
    sdk = client(data)
    result = TrustedRegistryLoader(LegalRegistryRepository(sdk)).load(scope)
    sdk.table.assert_not_called()
    return result, sdk


def reseal_releases(data):
    payload = data["payload"]
    man, pol = payload["manifest"], payload["policy"]
    man["digest"] = report_digest(man["artifact"])
    pol["artifact"]["manifest_digest"] = man["digest"]
    pol["digest"] = report_digest(pol["artifact"])
    data["identity"]["context"].update(manifest_digest=man["digest"], policy_digest=pol["digest"])
    seal(data)


def test_one_fenced_rpc_builds_b1_snapshot_and_never_reads_per_finding():
    scope, analysis, data = registry_wire()
    result, sdk = load(data, scope)
    assert result.identity.context.manifest_digest == data["payload"]["manifest"]["digest"]
    assert result.snapshot.chunks[0].clause_number is None
    assert result.snapshot.policy.citations[0].article_number == "Điều 1"
    assert sdk.rpc.call_args.args == (
        "read_trusted_registry_b2",
        {
            "p_job_id": str(scope.job_id),
            "p_lease_token": str(scope.lease_token),
            "p_execution_id": str(scope.execution_id),
        },
    )
    task = SimpleNamespace(
        **{
            key: getattr(scope, key)
            for key in (
                "job_id",
                "lease_token",
                "review_id",
                "run_id",
                "contract_id",
                "corpus_version",
            )
        }
    )
    data = legal_candidate() | {"findings": legal_candidate()["findings"] * 30}
    with tracing(
        ProvenanceRecorder(Acknowledgements(), task, citation_context=result.identity.context)
    ):
        report = generate_citation_review(
            SyntheticAdapter([data]), analysis, result.identity, result.snapshot
        )
    assert len(report.bundle.findings) == 30
    assert all(f.outcome == "verified" for f in report.bundle.findings)
    sdk.rpc.assert_called_once()


def test_missing_registry_is_explicit_not_configured_not_verified():
    scope, _, data = registry_wire(False)
    result, _ = load(data, scope)
    assert result.snapshot is None and result.identity.context.policy_id is None


@pytest.mark.parametrize("field", ["job_id", "lease_token", "review_id", "run_id", "contract_id"])
def test_worker_identity_is_assertion_not_authority(field):
    scope, _, data = registry_wire()
    data["identity"][field] = str(uuid4())
    with pytest.raises(RegistryReadError, match="identity_mismatch"):
        load(data, scope)


@pytest.mark.parametrize(
    "outcome",
    [
        "stale",
        "deleted",
        "invalid_context",
        "release_withdrawn",
        "epoch_changed",
        "snapshot_mismatch",
        "unsupported_policy",
        "response_too_large",
        "source_changed",
        "incomplete_snapshot",
    ],
)
def test_db_rejection_is_not_an_empty_success(outcome):
    scope, _, data = registry_wire()
    data.update(outcome=outcome, identity=None, payload=None, payload_digest=None)
    with pytest.raises(RegistryReadError) as error:
        load(data, scope)
    assert error.value.reason == outcome


@pytest.mark.parametrize(
    "mutation",
    [
        "payload",
        "policy_digest",
        "manifest_digest",
        "manifest_epoch",
        "policy_epoch",
        "manifest_id",
        "policy_id",
        "policy_approval",
        "manifest_approval",
    ],
)
def test_context_release_digest_epoch_and_approval_are_bound(mutation):
    scope, _, data = registry_wire()
    if mutation == "payload":
        data["payload_digest"] = "f" * 64
    elif mutation.endswith("_approval"):
        data["payload"][mutation.split("_")[0]]["approved"] = False
        seal(data)
    else:
        key = mutation
        data["identity"]["context"][key] = (
            str(uuid4()) if key.endswith("_id") else 99 if key.endswith("epoch") else "f" * 64
        )
    with pytest.raises(RegistryReadError):
        load(data, scope)


@pytest.mark.parametrize(
    "damage",
    [
        "missing_chunk",
        "duplicate_chunk",
        "missing_document",
        "duplicate_document",
        "duplicate_citation",
        "missing_exception",
        "incomplete_context",
        "count",
    ],
)
def test_incomplete_truncated_or_ambiguous_inventory_fails(damage):
    scope, _, data = registry_wire()
    p = data["payload"]
    citation = p["manifest"]["artifact"]["citations"][0]
    if damage == "missing_chunk":
        p["chunks"] = []
    elif damage == "duplicate_chunk":
        p["chunks"] *= 2
    elif damage == "missing_document":
        p["documents"] = []
    elif damage == "duplicate_document":
        p["documents"] *= 2
    elif damage == "duplicate_citation":
        p["manifest"]["artifact"]["citations"] *= 2
        p["expected_citation_count"] = 2
    elif damage == "missing_exception":
        citation["chunks"].append(
            citation["chunks"][0] | {"legal_chunk_id": str(uuid4()), "chunk_index": 1}
        )
    elif damage == "incomplete_context":
        citation["context_complete"] = False
    else:
        p["expected_chunk_count"] = 9
    reseal_releases(data)
    with pytest.raises(RegistryReadError):
        load(data, scope)


@pytest.mark.parametrize(
    "field,value",
    [
        ("content_sha256", "f" * 64),
        ("corpus_version", "other"),
        ("model_revision", "e" * 40),
        ("preprocessing_version", "wrong"),
        ("segmenter_id", "wrong"),
        ("segmenter_version", "wrong"),
        ("article_number", "wrong"),
        ("clause_number", "wrong"),
        ("chunk_text", "changed text"),
    ],
)
def test_chunk_hash_metadata_and_pinned_pipeline_must_match(field, value):
    scope, _, data = registry_wire()
    data["payload"]["chunks"][0][field] = value
    seal(data)
    with pytest.raises(RegistryReadError):
        load(data, scope)


@pytest.mark.parametrize(
    "field,value",
    [
        ("legal_status", "unverified"),
        ("verified_by", None),
        ("verified_at", None),
        ("verified_at", "2026-10-31T00:00:00"),
        ("official_source_url", "https://forged.invalid/law"),
        ("corpus_version", "other"),
        ("approval_epoch", 99),
        ("source_sha256", "f" * 64),
        ("effective_from", None),
    ],
)
def test_source_must_match_reviewed_status_reviewer_host_hash_and_context(field, value):
    scope, _, data = registry_wire()
    data["payload"]["documents"][0][field] = value
    seal(data)
    with pytest.raises(RegistryReadError):
        load(data, scope)


@pytest.mark.parametrize(
    "damage",
    [
        "partial_context",
        "partial_unconfigured",
        "wrong_db",
        "wrong_environment",
        "null",
        "extra",
        "oversized",
    ],
)
def test_malformed_or_nonlocal_rpc_envelope_is_fail_closed(damage):
    scope, _, data = registry_wire()
    if damage == "partial_context":
        del data["identity"]["context"]["policy_epoch"]
    elif damage == "partial_unconfigured":
        data.update(outcome="not_configured", payload=None, payload_digest=None)
    elif damage == "wrong_db":
        data["environment"]["database_name"] = "postgres"
    elif damage == "wrong_environment":
        data["environment"]["test_environment"] = "production"
    elif damage == "null":
        data = None
    elif damage == "extra":
        data["client_asserted_policy"] = True
    else:
        data["payload"]["chunks"][0]["chunk_text"] = "x" * 1100000
    with pytest.raises(RegistryReadError):
        load(data, scope)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.supabase.co",
        "https://127.0.0.1.evil.invalid",
        "http://user:pass@localhost",
        "http://localhost:bad",
        None,
    ],
)
def test_no_cloud_or_credentialed_url_even_if_app_env_says_dev(url, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    sdk = client(None)
    sdk.supabase_url = url
    with pytest.raises(RegistryReadError, match="nonlocal_client"):
        LegalRegistryRepository(sdk)
    sdk.rpc.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("private-do-not-print"),
        APIError(
            {"message": "private-do-not-print", "code": "XX000", "details": None, "hint": None}
        ),
    ],
)
def test_transport_and_database_failures_remain_distinct_safe_pipeline_errors(error):
    scope, _, data = registry_wire()
    sdk = client(data)
    sdk.rpc.side_effect = error
    with pytest.raises(RegistryReadError) as failed:
        TrustedRegistryLoader(LegalRegistryRepository(sdk)).load(scope)
    assert "private-do-not-print" not in str(failed.value)
    assert isinstance(failed.value, RegistryTransportError) == isinstance(
        error, httpx.TransportError
    )


def test_unsupported_policy_is_not_executed_and_cannot_be_production_approved():
    scope, _, data = registry_wire()
    data["payload"]["policy"]["artifact"]["kind"] = "__import__('os').system('no')"
    reseal_releases(data)
    with pytest.raises(RegistryReadError, match="unsupported_policy"):
        load(data, scope)


def test_second_read_does_not_reuse_a_previously_approved_snapshot():
    scope, _, data = registry_wire()
    sdk = client(data)
    loader = TrustedRegistryLoader(LegalRegistryRepository(sdk))
    assert loader.load(scope).snapshot is not None
    data["payload"]["policy"]["approved"] = False
    seal(data)
    with pytest.raises(RegistryReadError, match="release_withdrawn"):
        loader.load(scope)
    assert sdk.rpc.call_count == 2


def test_db_loaded_snapshot_does_not_let_mock_mint_citations():
    scope, analysis, data = registry_wire()
    loaded, _ = load(data, scope)
    task = SimpleNamespace(
        **{
            key: getattr(scope, key)
            for key in (
                "job_id",
                "lease_token",
                "review_id",
                "run_id",
                "contract_id",
                "corpus_version",
            )
        }
    )
    from app.services.citation_evidence import CitationEvidenceError

    with tracing(
        ProvenanceRecorder(Acknowledgements(), task, citation_context=loaded.identity.context)
    ):
        with pytest.raises(CitationEvidenceError, match="MOCK"):
            generate_citation_review(
                SyntheticAdapter(stage="mock"), analysis, loaded.identity, loaded.snapshot
            )


def test_real_sdk_sends_only_fenced_handles_to_one_local_rpc():
    import json

    from supabase import ClientOptions, create_client

    scope, _, data = registry_wire()
    requests = []

    def handle(request):
        requests.append(request)
        assert request.method == "POST"
        assert request.url.path == "/rest/v1/rpc/read_trusted_registry_b2"
        assert json.loads(request.content) == {
            "p_job_id": str(scope.job_id),
            "p_lease_token": str(scope.lease_token),
            "p_execution_id": str(scope.execution_id),
        }
        return httpx.Response(200, json=data)

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        sdk = create_client(
            "http://127.0.0.1:55321",
            "synthetic-test-key",
            options=ClientOptions(
                httpx_client=http,
                persist_session=False,
                auto_refresh_token=False,
            ),
        )
        loaded = TrustedRegistryLoader(LegalRegistryRepository(sdk)).load(scope)
    assert loaded.snapshot and len(requests) == 1
