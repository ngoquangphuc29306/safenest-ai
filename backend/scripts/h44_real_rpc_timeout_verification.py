"""Phase III-H4.4: prove, over real HTTP against a LOCAL PostgREST, that migration 0018's function-level timeout limits the three
real Legal RAG read RPCs, and that nothing else changes.

LOCAL ONLY. Guards: loopback base URL (shared with the H4.3 script), a ``supabase_db_*`` container, and a database with no
users and no Storage objects. Tokens come from the environment (never printed): ``H43_LOCAL_JWT`` (service_role),
``H44_ANON_JWT``, ``H44_AUTHENTICATED_JWT``. Needs the synthetic fixtures of ``drafts/tests/h44_legal_fixture_setup.sql`` and
``h43_postgrest_timeout_setup.sql`` (only for its non-Legal probe/sleep RPCs; the hook it defines is NOT enabled).

A slow query is produced WITHOUT touching any function body: a second session holds ACCESS EXCLUSIVE locks on the synthetic
tables for a bounded time, so the real RPC waits and is cancelled by statement_timeout.

    python -m scripts.h44_real_rpc_timeout_verification applied|rolled_back
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

import httpx

from scripts.h43_postgrest_timeout_experiment import NotLocal, call, local_base_url, make_client

CONTAINER = os.environ.get("H44_DB_CONTAINER", "supabase_db_safenest-db-local-test")
NS_A, NS_B = "a" * 64, "b" * 64
THREE = ("legal_rag_search", "legal_rag_lexical_search", "legal_rag_exact_lookup")
LOCKED_TABLES = "public.legal_rag_chunks, public.legal_rag_embeddings, public.legal_rag_documents"


def psql(sql: str) -> str:
    if not re.fullmatch(r"supabase_db_[a-z0-9_-]+|h5b1-restore-db", CONTAINER):
        raise NotLocal("the database container must be a local supabase_db_* container or the h5b1 restore container")
    result = subprocess.run(["docker", "exec", "-i", CONTAINER, "psql", "-U", "postgres", "-d", "postgres", "-X", "-A", "-t"],
                            input=sql, capture_output=True, text=True, timeout=60)
    return result.stdout.strip()


def require_disposable_local_database() -> None:
    state = psql("select (select count(*) from auth.users) || ',' || (select count(*) from storage.objects) || ',' || "
                 "(select count(*) from pg_proc where proname = 'h43_probe')")
    users, objects, probe = (int(x) for x in state.split(","))
    if users or objects:
        raise NotLocal("the database holds users or Storage objects; refusing to run")
    if not probe:
        raise NotLocal("h43_postgrest_timeout_setup.sql has not been loaded")


def configured_timeouts() -> dict:
    rows = psql("select proname || '=' || coalesce(proconfig::text, 'NULL') from pg_proc where pronamespace = 'public'::regnamespace "
                "and proname in ('legal_rag_search','legal_rag_lexical_search','legal_rag_exact_lookup') order by 1")
    return dict(line.split("=", 1) for line in rows.splitlines())


def holding_locks(seconds: float) -> subprocess.Popen:
    """A separate session that blocks the synthetic tables for a bounded time, then rolls back."""
    holder = subprocess.Popen(["docker", "exec", "-i", CONTAINER, "psql", "-U", "postgres", "-d", "postgres", "-X", "-q"],
                              stdin=subprocess.PIPE, text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    holder.stdin.write(f"begin; lock table {LOCKED_TABLES} in access exclusive mode; select pg_sleep({seconds}); rollback;\n")
    holder.stdin.flush()
    deadline = time.time() + 5
    while time.time() < deadline:
        if psql("select count(*) from pg_locks where mode = 'AccessExclusiveLock' and granted and "
                "relation = 'public.legal_rag_chunks'::regclass") != "0":
            return holder
        time.sleep(0.1)
    holder.kill()
    raise RuntimeError("the lock holder did not obtain its locks")


def finish(holder: subprocess.Popen) -> None:
    holder.stdin.close()
    holder.wait(timeout=30)


def bodies(payload: dict) -> dict:
    vec = [((i * 7919) % 1000) / 1000 - 0.5 for i in range(768)]
    return {
        "legal_rag_search": {"p_namespace_id": NS_A, "p_namespace": payload, "p_query": vec, "p_limit": 40,
                             "p_document_id": None, "p_scope_category": None, "p_approximate": False},
        "legal_rag_lexical_search": {"p_namespace_id": NS_A, "p_namespace": payload, "p_query": "dat coc", "p_limit": 40},
        "legal_rag_exact_lookup": {"p_namespace_id": NS_A, "p_namespace": payload, "p_article_number": "1", "p_limit": 40},
    }


def repository_check(request: dict, per_attempt: float) -> dict:
    """The production repository against the real PostgREST: a normal read, and a read blocked until the server cancels it."""
    from app.integrations.ai.legal_rag_parent import LegalRagDatabaseSettings, build_bounded_client
    from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository

    client = build_bounded_client(local_base_url().rsplit("/rest/v1", 1)[0], os.environ["H43_LOCAL_JWT"], LegalRagDatabaseSettings())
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
        elapsed_ms = round((time.perf_counter() - started) * 1000)  # before waiting for the lock holder to finish
        if holder:
            finish(holder)
        results[label] = {"result": verdict, "rpc_attempts": len(calls), "ms": elapsed_ms}
    return results


def run(mode: str) -> dict:
    require_disposable_local_database()
    out = {"mode": mode, "proconfig": configured_timeouts()}
    payload = json.loads(psql(f"select (payload - 'namespace_id')::text from public.legal_rag_namespaces where namespace_id = '{NS_A}'"))
    request = bodies(payload)
    expect_cancel = 3.0 if mode == "applied" else 8.0   # 3 s from 0018, otherwise the 8 s platform default
    with make_client() as service:
        out["normal"] = {name: _summary(call(service, name, request[name])) for name in THREE}
        out["blocked_by_lock"] = {}
        for name in THREE:
            holder = holding_locks(expect_cancel + 2.5)
            try:
                out["blocked_by_lock"][name] = _summary(call(service, name, request[name], timeout=20))
            finally:
                finish(holder)
        # Other RPCs while the same locks are held: Legal RAG storage info (no table), a non-Legal 5 s function.
        holder = holding_locks(8)
        try:
            out["other_rpcs_during_lock"] = {"legal_rag_storage_info": _summary(call(service, "legal_rag_storage_info")),
                                              "h43_sleep_plain(5s)": _summary(call(service, "h43_sleep_plain", {"p_seconds": 5}))}
        finally:
            finish(holder)
        probes = [call(service, "h43_probe")["body"]["statement_timeout"] for _ in range(5)]
        out["leakage_probe_after_cancellations"] = sorted(set(probes))
        # Namespace isolation over HTTP.
        ids = {ns: [r["chunk_id"] for r in call(service, "legal_rag_lexical_search", {**request["legal_rag_lexical_search"], "p_namespace_id": ns})["body"]]
               for ns in (NS_A, NS_B)}
        owned = {ns: set(psql(f"select chunk_id from public.legal_rag_chunks where namespace_id = '{ns}'").split()) for ns in ids}
        out["namespace_isolation"] = {"a_results": len(ids[NS_A]), "b_results": len(ids[NS_B]),
                                       "a_only_own": set(ids[NS_A]) <= owned[NS_A], "b_only_own": set(ids[NS_B]) <= owned[NS_B],
                                       "disjoint": not set(ids[NS_A]) & set(ids[NS_B])}
        wrong = call(service, "legal_rag_lexical_search", {**request["legal_rag_lexical_search"], "p_namespace": {**payload, "model_id": "wrong"}})
        out["namespace_isolation"]["wrong_payload"] = _summary(wrong)
        out["rls_service_table_read"] = call(service, "legal_rag_storage_info")["http"]
        table = service.get("/legal_rag_namespaces?select=model_id&limit=1")
        out["service_table_get"] = table.status_code
    out["repository"] = repository_check(request, expect_cancel)
    out["acl"] = {}
    for role, variable in (("anon", "H44_ANON_JWT"), ("authenticated", "H44_AUTHENTICATED_JWT")):
        token = os.environ.get(variable, "")
        with httpx.Client(base_url=local_base_url(), headers={"apikey": token, "Authorization": f"Bearer {token}"}) as client:
            out["acl"][role] = {name: _summary(call(client, name, request[name])) for name in THREE}
            get = client.get("/legal_rag_chunks?select=chunk_id&limit=1")
            out["acl"][role]["table_get"] = [get.status_code, get.text[:60]]
    return out


def _summary(result: dict) -> dict:
    body = result.get("body")
    summary = {k: result[k] for k in ("http", "code", "ms", "client_timeout") if k in result}
    if isinstance(body, list):
        summary["rows"] = len(body)
    elif body is not None:
        summary["body"] = body if len(str(body)) < 60 else str(body)[:60]
    return summary


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] not in {"applied", "rolled_back"}:
        print(__doc__)
        return 2
    try:
        print(json.dumps(run(argv[0]), indent=1, ensure_ascii=False, default=sorted))
    except NotLocal as error:
        print(f"Refused: {error}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
