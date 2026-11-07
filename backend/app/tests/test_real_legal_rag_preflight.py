# ruff: noqa: F811  (fixtures are imported from other test modules, the usual pytest pattern)
"""Phase III-H4: offline database preflight and fail-closed configuration for the Real Legal RAG path.

Static checks READ the migration files and never execute SQL; a pass proves text/contract parity between the SQL and
the Python repository, NOT that the migrations were applied to, or behave correctly on, any Supabase project.
No Gemini, no Supabase, no network.
"""

import re
from pathlib import Path

import httpx
import pytest

from app.core.review_config import ReviewSettings
from app.integrations.ai.legal_rag_parent import RetrievalWiring, build_retrieval_factory
from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository
from app.schemas.legal_ingestion import VectorSearchRequest
from app.tests.test_contract_worker import FakeStorage, WorkerRepository
from app.tests.test_parent_retrieval import CORPUS, manifest, settings_for, world  # noqa: F401 - fixtures
from app.tests.test_retrieval_ipc import root as private_root  # noqa: F401 - fixture
from app.workers.contracts import ContractWorker

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


def sql(name):
    return (MIGRATIONS / name).read_text(encoding="utf-8").replace("\r\n", "\n")


SQL_0015, SQL_0016 = sql("0015_legal_rag_storage.sql"), sql("0016_legal_rag_lexical_search.sql")


def signature(source, function):
    """{parameter: has_default} of ``CREATE FUNCTION public.<function>(...)``."""
    match = re.search(r"CREATE FUNCTION public\." + function + r"\((.*?)\)\s*(?:RETURNS|LANGUAGE)", source, re.S)
    assert match, function
    params, depth, current = [], 0, ""
    for char in match.group(1):
        depth += char in "(["
        depth -= char in ")]"
        if char == "," and depth == 0:
            params.append(current)
            current = ""
        else:
            current += char
    params.append(current)
    return {p.split()[0]: " DEFAULT " in p.upper() for p in map(str.strip, params) if p}


# --- migration chain --------------------------------------------------------------------------------------------
def test_the_migration_chain_has_unique_contiguous_versions_and_a_valid_legal_rag_order():
    numbers = [int(p.name[:4]) for p in MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql")]
    assert len(numbers) == len(set(numbers)), "duplicate migration version"
    assert sorted(numbers) == list(range(1, max(numbers) + 1)) and max(numbers) >= 17
    # 0016 only adds to objects created by 0015; 0017 only replaces a function created by 0014.
    assert "legal_rag_chunks" in SQL_0016 and "CREATE TABLE public.legal_rag_chunks" not in SQL_0016
    assert "CREATE FUNCTION public.record_review_component_event" in sql("0014_review_provenance.sql")
    assert "CREATE OR REPLACE FUNCTION public.record_review_component_event" in sql(
        "0017_review_provenance_gemini_identity.sql")


# --- repository <-> SQL parity ---------------------------------------------------------------------------------
class RecordingClient:
    def __init__(self):
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, params))
        return self

    def execute(self):
        return type("R", (), {"data": []})()


def test_every_rpc_the_repository_calls_matches_a_sql_signature(world):
    client = RecordingClient()
    repo = SupabaseLegalVectorRepository(client)
    repo.search(VectorSearchRequest(namespace=world.namespace, vector=[0.5] * 768, limit=5))
    repo.lexical_search(world.namespace, "tiền đặt cọc", 5)
    repo.exact_lookup(world.namespace, article_number="1")
    calls = dict(client.calls)
    assert set(calls) == {"legal_rag_search", "legal_rag_lexical_search", "legal_rag_exact_lookup"}
    for name, params in calls.items():
        declared = signature(SQL_0015 + SQL_0016, name)
        assert set(params) <= set(declared), f"{name}: unknown parameter {set(params) - set(declared)}"
        required = {p for p, has_default in declared.items() if not has_default}
        assert required <= set(params), f"{name}: missing required {required - set(params)}"


def table_columns(table):
    body = re.search(r"CREATE TABLE public\." + table + r"\s*\((.*?)\n\);", SQL_0015, re.S).group(1)
    return {line.split()[0] for line in body.splitlines() if line.strip() and line.split()[0].isidentifier()
            and line.split()[0].lower() not in {"primary", "foreign", "unique", "check", "constraint"}}


@pytest.mark.parametrize("table,columns", [
    ("legal_rag_chunks", "namespace_id,chunk_id,document_id,source_sha256,scope_id,parent_context_id,payload"),
    ("legal_rag_documents", "namespace_id,document_id,source_sha256,payload"),
    ("legal_rag_contexts", "namespace_id,context_id,document_id,source_sha256,scope_id,payload"),
])
def test_the_evidence_loader_only_selects_columns_that_exist(table, columns):
    assert set(columns.split(",")) <= table_columns(table)


def test_the_storage_contract_is_768_dimensional_cosine_hnsw_and_closed_to_browsers():
    assert "CHECK (dimensions=768)" in SQL_0015 and "extensions.vector(768)" in SQL_0015
    assert re.search(r"USING hnsw \(embedding extensions\.vector_cosine_ops\)", SQL_0015)
    assert "OPERATOR(extensions.<=>)" in SQL_0015                      # cosine distance
    assert "ENABLE ROW LEVEL SECURITY" in SQL_0015 and "REVOKE ALL ON public.%I FROM PUBLIC,anon,authenticated" in SQL_0015
    assert "GRANT SELECT,INSERT,UPDATE,DELETE ON public.%I TO service_role" in SQL_0015
    assert SQL_0015.count("SECURITY INVOKER SET search_path=''") >= 8 and "SECURITY DEFINER" not in SQL_0015
    for function in ("legal_rag_lexical_search", "legal_rag_exact_lookup"):
        assert re.search(r"REVOKE ALL ON FUNCTION public\." + function + r".*?FROM PUBLIC,anon,authenticated", SQL_0016, re.S)
        assert re.search(r"GRANT EXECUTE ON FUNCTION public\." + function + r".*?TO service_role", SQL_0016, re.S)
    from app.core.config import GeminiEmbeddingSettings

    assert GeminiEmbeddingSettings().output_dimensionality == 768


# --- database failures reach the AI core as safe codes --------------------------------------------------------------
class RaisingClient(RecordingClient):
    def __init__(self, error):
        super().__init__()
        self.error = error

    def execute(self):
        raise self.error


class PostgrestError(Exception):
    def __init__(self, code, status=400):
        super().__init__("secret server detail https://x.supabase.co service_role=KEY")
        self.code, self.status_code = code, status


@pytest.mark.parametrize("error,safe,attempts", [
    (PostgrestError("PGRST202", 404), "DATABASE_SCHEMA_NOT_READY", 1),      # RPC missing / schema cache stale
    (PostgrestError("42501", 403), "DATABASE_PERMISSION_DENIED", 1),        # service_role lacks EXECUTE
    (PostgrestError("42883", 404), "DATABASE_REQUEST_REJECTED", 1),         # function does not exist (SQL level)
    (PostgrestError("57014", 400), "DATABASE_RETRY_EXHAUSTED", 3),          # statement_timeout / cancelled
    (httpx.ReadTimeout("slow"), "DATABASE_RETRY_EXHAUSTED", 3),
])
def test_database_failures_become_safe_codes_with_the_right_retry_behaviour(error, safe, attempts, world, caplog):
    client = RaisingClient(error)
    repo = SupabaseLegalVectorRepository(client, max_attempts=3, sleep=lambda seconds: None)
    with pytest.raises(LegalVectorStoreError) as caught:
        repo.lexical_search(world.namespace, "tiền đặt cọc", 5)
    assert caught.value.code == safe and len(client.calls) == attempts
    assert "secret" not in caplog.text and "service_role" not in caplog.text and "supabase.co" not in caplog.text
    assert "tiền đặt cọc" not in caplog.text


# --- fail-closed configuration ---------------------------------------------------------------------------------
def test_a_worker_refuses_to_start_when_the_review_corpus_differs_from_the_retrieval_corpus(world, manifest):
    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: "client",
                                      repository_factory=lambda client, db: object())
    with pytest.raises(ValueError, match="corpus"):
        ContractWorker(WorkerRepository(), FakeStorage(), object(), ReviewSettings(corpus_version="another-corpus"),
                       retrieval_factory=factory, retrieval_timeout_seconds=5.0)
    ContractWorker(WorkerRepository(), FakeStorage(), object(), ReviewSettings(corpus_version=CORPUS),
                   retrieval_factory=factory, retrieval_timeout_seconds=5.0)  # same corpus: accepted


def test_the_trial_timing_is_accepted_together_with_the_default_retrieval_timeout():
    settings = ReviewSettings(ai_timeout_seconds=200, lease_seconds=600)
    ContractWorker(WorkerRepository(), FakeStorage(), object(), settings,
                   retrieval_factory=lambda context: None, retrieval_timeout_seconds=10.0)
    with pytest.raises(ValueError):  # a retrieval read must stay shorter than one AI attempt
        ContractWorker(WorkerRepository(), FakeStorage(), object(), settings,
                       retrieval_factory=lambda context: None, retrieval_timeout_seconds=200.0)


def test_the_real_adapter_factory_refuses_to_build_without_live_gemini_configuration(
        world, manifest, monkeypatch):
    from app.integrations.ai.real_legal_rag_adapter import create_real_legal_rag_adapter

    for name, value in {"REAL_LEGAL_RAG_AI_ENABLED": "true", "LEGAL_RAG_RETRIEVAL_ENABLED": "true",
                        "LEGAL_RAG_CORPUS_VERSION": CORPUS, "LEGAL_RAG_NAMESPACE_ID": world.namespace.namespace_id,
                        "LEGAL_RAG_NAMESPACE_MANIFEST": str(manifest)}.items():
        monkeypatch.setenv(name, value)
    # A key and models are present (missing ones already fail closed in the provider settings); only the live switch
    # is off, which would otherwise make EVERY review fail later inside the child.
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    monkeypatch.setenv("GEMINI_MODEL", "synthetic-model")
    monkeypatch.delenv("GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED", raising=False)
    with pytest.raises(RuntimeError, match="live requests are disabled"):
        create_real_legal_rag_adapter()


def test_retrieval_wiring_is_off_by_default():
    assert RetrievalWiring() == RetrievalWiring(None, None)


# --- the review stays honest when the database is not ready --------------------------------------------------------
@pytest.mark.parametrize("code", ["DATABASE_SCHEMA_NOT_READY", "DATABASE_PERMISSION_DENIED", "DATABASE_RETRY_EXHAUSTED"])
def test_a_database_that_is_not_ready_never_yields_a_completed_review(
        code, world, manifest, private_root, monkeypatch, tmp_path):
    from app.tests.test_real_legal_rag_performance import measure

    result, repository = measure("db-" + code, world, manifest, private_root, monkeypatch, tmp_path, clauses=3,
                                 database_error=code, candidate_attempts=1)
    assert result["children"] == 1 and result["status"] == "needs_attention"
    assert repository.report is not None and result["lease_token_consistent"]
