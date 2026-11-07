"""Gemini embedding identity in the Python provenance layer; synthetic values, no remote I/O."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.config import GeminiEmbeddingSettings
from app.integrations.ai.provenance import (
    ComponentMetadata,
    MetadataEvent,
    ProvenanceError,
    operation,
    tracing,
)

NAMESPACE_ID = "a" * 64  # synthetic; never an environment namespace
SETTINGS = GeminiEmbeddingSettings()


def gemini(**overrides):
    values = {
        "stage": "embedding",
        "provider": "gemini",
        "pipeline_version": "legal-rag-storage-v1",
        "requested_model": SETTINGS.model,
        "dimension": SETTINGS.output_dimensionality,
        "corpus_version": "synthetic-corpus-v1",
        "input_policy_version": SETTINGS.input_policy_version,
        "embedding_namespace_id": NAMESPACE_ID,
    }
    values.update(overrides)
    return ComponentMetadata(**values)


def test_defaults_match_the_ai_core_gemini_settings():
    assert SETTINGS.model == "gemini-embedding-2" and SETTINGS.output_dimensionality == 768
    assert SETTINGS.input_policy_version == "gemini-embedding-2-retrieval-v1"


def test_valid_gemini_embedding_needs_no_revision_or_segmenter():
    metadata = gemini()
    assert metadata.embedding_namespace_id == NAMESPACE_ID
    assert metadata.requested_revision is None and metadata.segmenter_id is None
    assert metadata.preprocessing_version is None and metadata.embedding_revision is None


@pytest.mark.parametrize("missing", [
    "requested_model", "dimension", "corpus_version", "input_policy_version", "embedding_namespace_id",
])
def test_gemini_embedding_rejects_each_missing_required_field(missing):
    with pytest.raises(ValidationError):
        gemini(**{missing: None})


@pytest.mark.parametrize("namespace", ["", "A" * 64, "a" * 63, "a" * 65, "g" * 64, "ns-" + "a" * 61, " " + "a" * 63, "a" * 64 + "\n"])
def test_gemini_namespace_must_be_64_lowercase_hex(namespace):
    with pytest.raises(ValidationError):
        gemini(embedding_namespace_id=namespace)


@pytest.mark.parametrize("dimension", [512, 1536, 3072, 0])
def test_gemini_dimension_must_be_768(dimension):
    with pytest.raises(ValidationError):
        gemini(dimension=dimension)


@pytest.mark.parametrize("field,value", [
    ("segmenter_id", "invented-segmenter"),
    ("segmenter_version", "1"),
    ("preprocessing_version", "invented-preprocessing-v1"),
    ("embedding_revision", "b" * 40),
    ("requested_revision", "b" * 40),
])
def test_gemini_cannot_carry_invented_revision_segmenter_or_preprocessing(field, value):
    with pytest.raises(ValidationError):
        gemini(**{field: value})


@pytest.mark.parametrize("provider", ["local", "unknown", "Gemini", "gemini-fake", "bkai"])
def test_other_providers_do_not_get_the_gemini_shape(provider):
    with pytest.raises(ValidationError):
        gemini(provider=provider)


def test_non_gemini_providers_cannot_carry_gemini_identity_fields():
    with pytest.raises(ValidationError):
        ComponentMetadata(
            stage="ocr", provider="local", pipeline_version="v1", embedding_namespace_id=NAMESPACE_ID
        )
    with pytest.raises(ValidationError):
        ComponentMetadata(
            stage="retrieval", provider="backend", pipeline_version="v1",
            input_policy_version=SETTINGS.input_policy_version,
        )


def test_legacy_bkai_shape_is_still_accepted_for_non_gemini_providers():
    metadata = ComponentMetadata(
        stage="embedding", provider="local", pipeline_version="legacy-v1",
        requested_model="legacy-model", requested_revision="b" * 40, corpus_version="c",
        preprocessing_version="p", segmenter_id="s", segmenter_version="1", dimension=768,
    )
    assert metadata.input_policy_version is None and metadata.embedding_namespace_id is None


@pytest.mark.parametrize("field", ["input_policy_version", "requested_model", "corpus_version"])
@pytest.mark.parametrize("value", ["eyJfake", "sk-fake", "sb_secret_fake", "sb_publishable_fake"])
def test_credential_shaped_gemini_metadata_is_rejected(field, value):
    with pytest.raises(ValidationError):
        gemini(**{field: value})


def test_gemini_namespace_id_cannot_smuggle_text_through_the_new_fields():
    with pytest.raises(ValidationError):
        gemini(input_policy_version="https://provider.invalid/policy")
    with pytest.raises(ValidationError):
        ComponentMetadata(stage="ocr", provider="x", pipeline_version="v1", private_note="x")


def test_gemini_finish_without_reported_revision_is_valid_and_not_reported():
    event = MetadataEvent(
        kind="finish", call_id=uuid4(), operation_id=uuid4(), outcome="succeeded",
        reported_model="gemini-embedding-2", revision_status="not_reported",
    )
    assert event.reported_revision is None and event.revision_status == "not_reported"


def test_reported_status_still_requires_a_reported_revision():
    with pytest.raises(ValidationError):
        MetadataEvent(
            kind="finish", call_id=uuid4(), operation_id=uuid4(), outcome="succeeded",
            revision_status="reported",
        )


def test_operation_derives_not_reported_for_gemini_and_acks_before_the_body():
    events, order = [], []

    def sink(event):
        events.append(event)
        order.append(event.kind)

    with tracing(sink), operation(gemini()) as receipt:
        order.append("body")
        receipt.reported_model = "gemini-embedding-2"
    assert order == ["start", "body", "finish"]
    assert events[0].metadata.embedding_namespace_id == NAMESPACE_ID
    assert events[1].revision_status == "not_reported" and events[1].reported_revision is None


def test_rejected_ack_stops_a_gemini_operation_before_provider_io():
    events, called = [], []

    def sink(event):
        events.append(event)
        raise ProvenanceError("ACK unavailable")

    with tracing(sink), pytest.raises(ProvenanceError), operation(gemini()):
        called.append(True)
    assert not called and [e.kind for e in events] == ["start"]


def test_backend_retrieval_metadata_without_embedding_identity_is_valid():
    metadata = ComponentMetadata(
        stage="retrieval", provider="backend", pipeline_version="resolver-dispatch-v1",
        corpus_version="synthetic-corpus-v1",
    )
    assert metadata.embedding_namespace_id is None and metadata.embedding_model is None


def test_gemini_retrieval_index_identity_is_complete_and_has_no_invented_revision():
    metadata = ComponentMetadata(
        stage="retrieval", provider="gemini", pipeline_version="legal-rag-storage-v1",
        embedding_model="gemini-embedding-2", dimension=768, corpus_version="synthetic-corpus-v1",
        input_policy_version=SETTINGS.input_policy_version, embedding_namespace_id=NAMESPACE_ID,
    )
    assert metadata.embedding_revision is None
    with pytest.raises(ValidationError):
        ComponentMetadata(
            stage="retrieval", provider="gemini", pipeline_version="legal-rag-storage-v1",
            embedding_model="gemini-embedding-2", dimension=768, corpus_version="c",
            input_policy_version=SETTINGS.input_policy_version,
        )
    with pytest.raises(ValidationError):
        ComponentMetadata(
            stage="retrieval", provider="gemini", pipeline_version="legal-rag-storage-v1",
            embedding_model="gemini-embedding-2", dimension=768, corpus_version="c",
            input_policy_version=SETTINGS.input_policy_version, embedding_namespace_id=NAMESPACE_ID,
            segmenter_id="invented",
        )


def test_gemini_identity_fields_exist_only_on_embedding_or_retrieval_stages():
    with pytest.raises(ValidationError):
        ComponentMetadata(
            stage="ocr", provider="gemini", pipeline_version="v1",
            input_policy_version=SETTINGS.input_policy_version,
        )
    with pytest.raises(ValidationError):
        ComponentMetadata(
            stage="llm_generation", provider="gemini", pipeline_version="v1",
            embedding_namespace_id=NAMESPACE_ID,
        )


def test_gemini_embedding_stage_cannot_also_claim_an_index_model():
    with pytest.raises(ValidationError):
        gemini(embedding_model="gemini-embedding-2")


def test_embedding_model_is_only_valid_on_the_retrieval_stage():
    with pytest.raises(ValidationError):
        ComponentMetadata(
            stage="ocr", provider="gemini", pipeline_version="v1", embedding_model="gemini-embedding-2",
            dimension=768, corpus_version="c", input_policy_version=SETTINGS.input_policy_version,
            embedding_namespace_id=NAMESPACE_ID,
        )


def test_gemini_ocr_without_embedding_identity_is_unaffected():
    metadata = ComponentMetadata(
        stage="ocr", provider="gemini", pipeline_version="gemini-ocr-transport-v1",
        requested_model="gemini-3-flash-preview", prompt_version="ocr-v1",
    )
    assert metadata.embedding_namespace_id is None
