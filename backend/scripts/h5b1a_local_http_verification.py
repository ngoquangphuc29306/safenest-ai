"""Phase III-H5-B.1a: HTTP verification of migration 0018 against the LOCAL restore of DevelopmentRAG, through a local PostgREST.

LOCAL ONLY. Guards: loopback base URL (shared with the H4.3 script), the DB container must be exactly ``h5b1-restore-db`` and must
hold the restored corpus (5.548 embeddings). Tokens come from the environment and are never printed: ``H43_LOCAL_JWT``
(service_role), ``H44_ANON_JWT``, ``H44_AUTHENTICATED_JWT``. The synthetic schema ``h5b1_tmp`` (non-Legal ``sleep``/``probe`` RPCs)
must exist; nothing is written to ``public`` and no function body is touched.

A slow query is produced without changing any function: a second session holds ACCESS EXCLUSIVE locks on the restored tables for a
bounded time (then rolls back), so the real RPC waits and is cancelled by statement_timeout.

    python -m scripts.h5b1a_local_http_verification pre|applied|rolled_back
        pre / rolled_back expect the platform default (8 s) cancellation, applied expects 3 s.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time

import httpx

from scripts import h44_real_rpc_timeout_verification as h44
from scripts.h43_postgrest_timeout_experiment import NotLocal, call, local_base_url, make_client
from scripts.h44_real_rpc_timeout_verification import (
    THREE,
    finish,
    holding_locks,
    psql,
)

CONTAINER = "h5b1-restore-db"
TMP = {"Content-Profile": "h5b1_tmp", "Accept-Profile": "h5b1_tmp"}
SAMPLES = 30
EXPECTED_CANCEL = {"pre": 8.0, "rolled_back": 8.0, "applied": 3.0}


def require_restore() -> None:
    h44.CONTAINER = CONTAINER
    state = psql("select (select count(*) from public.legal_rag_embeddings) || ',' || (select count(*) from auth.users) || ',' || "
                 "coalesce((select count(*)::text from pg_namespace where nspname = 'h5b1_tmp'), '0')")
    embeddings, users, tmp = (int(x) for x in state.split(","))
    if embeddings != 5548 or users:
        raise NotLocal("this is not the restored DevelopmentRAG copy (embedding count or auth.users differs)")
    if not tmp:
        raise NotLocal("the synthetic h5b1_tmp schema has not been created")


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * pct // 100) - 1)]


def sample_requests(payload: dict) -> dict:
    """Real-corpus requests built from stored values; query vectors are stored embeddings (never printed)."""
    namespace_id = next(iter(json.loads(psql("select jsonb_agg(namespace_id) from public.legal_rag_namespaces"))))
    words = ["hợp đồng", "thuê", "đặt cọc", "tiền", "nhà ở", "bên cho thuê", "bên thuê", "chấm dứt", "bồi thường", "thời hạn"]
    articles = [a for a in psql("select distinct article_number from public.legal_rag_chunks where article_number is not null "
                                f"order by 1 limit {SAMPLES}").split() if a]
    vectors = [json.loads(v) for v in psql(f"select embedding::text from public.legal_rag_embeddings order by chunk_id limit {SAMPLES}"
                                           ).splitlines() if v]
    return {
        "legal_rag_search": [{"p_namespace_id": namespace_id, "p_namespace": payload, "p_query": v, "p_limit": 40,
                              "p_document_id": None, "p_scope_category": None, "p_approximate": False} for v in vectors],
        "legal_rag_lexical_search": [{"p_namespace_id": namespace_id, "p_namespace": payload, "p_query": words[i % len(words)], "p_limit": 40}
                                     for i in range(SAMPLES)],
        "legal_rag_exact_lookup": [{"p_namespace_id": namespace_id, "p_namespace": payload, "p_article_number": articles[i % len(articles)],
                                    "p_limit": 40} for i in range(SAMPLES)],
    }


def repository_check(request: dict, per_attempt: float) -> dict:
    """The production repository (retry + error mapping) against the local PostgREST: a normal read, then a read blocked by a lock
    until the server cancels it. The PostgREST client is configured with the same timeouts as the production client
    (``LegalRagDatabaseSettings``); this PostgREST has no Kong in front, hence no /rest/v1 prefix."""
    from postgrest import SyncPostgrestClient

    from app.integrations.ai.legal_rag_parent import LegalRagDatabaseSettings
    from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository

    token = os.environ["H43_LOCAL_JWT"]
    client = SyncPostgrestClient(local_base_url().removesuffix("/rest/v1"), headers={"apikey": token, "Authorization": f"Bearer {token}"},
                                 timeout=LegalRagDatabaseSettings().httpx_timeout())
    calls = []
    original = client.rpc
    client.rpc = lambda name, params: (calls.append(name), original(name, params))[1]
    repository = SupabaseLegalVectorRepository(client, max_attempts=2, sleep=lambda seconds: None)
    results = {}
    for label, blocked in (("normal", False), ("blocked", True)):
        calls.clear()
        holder = holding_locks(2 * per_attempt + 3) if blocked else None
        started = time.perf_counter()
        try:
            rows = repository._rpc("legal_rag_search", request["legal_rag_search"])
            verdict = f"returned {len(rows)} rows"
        except LegalVectorStoreError as error:
            verdict = f"LegalVectorStoreError({error.code})"
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        if holder:
            finish(holder)
        results[label] = {"result": verdict, "rpc_attempts": len(calls), "ms": elapsed_ms}
    return results


def run(mode: str) -> dict:
    require_restore()
    out = {"mode": mode, "proconfig": h44.configured_timeouts()}
    payload = json.loads(psql("select (payload - 'namespace_id')::text from public.legal_rag_namespaces"))
    requests = sample_requests(payload)
    expect = EXPECTED_CANCEL[mode]
    with make_client() as service:
        latency = {}
        for name in THREE:
            results = [call(service, name, body) for body in requests[name]]
            ms = [r["ms"] for r in results]
            latency[name] = {"calls": len(results), "http_200": sum(r.get("http") == 200 for r in results),
                             "p50_ms": round(statistics.median(ms)), "p95_ms": round(percentile(ms, 95)), "max_ms": max(ms),
                             "rows_min": min(len(r["body"]) for r in results if isinstance(r.get("body"), list)),
                             "errors": sorted({r.get("code") for r in results if "code" in r})}
        out["latency_on_restored_corpus"] = latency
        out["blocked_by_lock"] = {}
        for name in THREE:
            holder = holding_locks(expect + 2.5)
            try:
                out["blocked_by_lock"][name] = h44._summary(call(service, name, requests[name][0], timeout=20))
            finally:
                finish(holder)
        scratch = make_client()
        scratch.headers.update(TMP)  # the synthetic non-Legal RPCs live in the exposed schema h5b1_tmp
        holder = holding_locks(8)
        try:
            out["other_rpcs_during_lock"] = {
                "legal_rag_storage_info": h44._summary(call(service, "legal_rag_storage_info")),
                "h5b1_tmp.sleep(5s)": h44._summary(call(scratch, "sleep", {"p_seconds": 5}, timeout=20))}
        finally:
            finish(holder)
        out["leakage_probe_after_cancellations"] = sorted({call(scratch, "probe")["body"]["statement_timeout"] for _ in range(5)})
        scratch.close()
        wrong = {**requests["legal_rag_lexical_search"][0], "p_namespace": {**payload, "model_id": "wrong"}}
        unknown = {**requests["legal_rag_lexical_search"][0], "p_namespace_id": "0" * 64}
        out["namespace_guards"] = {"wrong_payload": h44._summary(call(service, "legal_rag_lexical_search", wrong)),
                                   "unknown_namespace": h44._summary(call(service, "legal_rag_lexical_search", unknown))}
    out["repository"] = repository_check({"legal_rag_search": requests["legal_rag_search"][0]}, expect)
    out["acl"] = {}
    for role, variable in (("anon", "H44_ANON_JWT"), ("authenticated", "H44_AUTHENTICATED_JWT")):
        token = os.environ.get(variable, "")
        with httpx.Client(base_url=local_base_url(), headers={"apikey": token, "Authorization": f"Bearer {token}"}) as client:
            row = {name: h44._summary(call(client, name, requests[name][0])) for name in THREE}
            get = client.get("/legal_rag_chunks?select=chunk_id&limit=1")
            row["table_get"] = [get.status_code, get.text[:40]]
            out["acl"][role] = row
    return out


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] not in EXPECTED_CANCEL:
        print(__doc__)
        return 2
    started = time.perf_counter()
    try:
        result = run(argv[0])
    except NotLocal as error:
        print(f"Refused: {error}")
        return 2
    result["wall_seconds"] = round(time.perf_counter() - started, 1)
    print(json.dumps(result, indent=1, ensure_ascii=False, default=sorted))
    return 0


if __name__ == "__main__":
    sys.exit(main())
