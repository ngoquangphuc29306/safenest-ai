"""Phase III-H4.3: measure which statement_timeout mechanisms really cancel an RPC served by a LOCAL PostgREST.

LOCAL ONLY: the base URL must be loopback (the Supabase CLI default is http://127.0.0.1:54321/rest/v1) and the bearer
token is read from ``H43_LOCAL_JWT`` (an ephemeral token for the disposable local stack; never printed, never stored).
Expects the synthetic objects of ``migrations/drafts/tests/h43_postgrest_timeout_setup.sql`` and calls only ``h43_*`` RPCs
plus, optionally, the real Legal RAG RPC names on an empty/synthetic namespace. Nothing here can reach a hosted project.

    python -m scripts.h43_postgrest_timeout_experiment matrix      # sleeps, controls, leak probe, concurrency
"""

from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx

DEFAULT_URL = "http://127.0.0.1:54321/rest/v1"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class NotLocal(ValueError):
    pass


def local_base_url(url: str | None = None) -> str:
    url = (url or os.environ.get("H43_LOCAL_REST_URL") or DEFAULT_URL).rstrip("/")
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in LOOPBACK or parts.username or parts.password:
        raise NotLocal("this experiment only talks to a plain-http loopback PostgREST")
    return url


def call(client: httpx.Client, name: str, payload: dict | None = None, *, timeout: float = 30.0) -> dict:
    """One RPC. Reports HTTP status, PostgREST error code/message (never the token) and wall-clock milliseconds."""
    started = time.perf_counter()
    try:
        response = client.post(f"/rpc/{name}", json=payload or {}, timeout=timeout)
    except httpx.TimeoutException as error:
        return {"rpc": name, "client_timeout": type(error).__name__, "ms": round((time.perf_counter() - started) * 1000)}
    body = response.json() if response.content else None
    result = {"rpc": name, "http": response.status_code, "ms": round((time.perf_counter() - started) * 1000)}
    if isinstance(body, dict) and "code" in body:
        result.update(code=body.get("code"), message=body.get("message"))
    else:
        result["body"] = body
    return result


def make_client(token: str | None = None, url: str | None = None) -> httpx.Client:
    token = token or os.environ.get("H43_LOCAL_JWT", "")
    if not token:
        raise SystemExit("H43_LOCAL_JWT is not set; nothing was run.")
    return httpx.Client(base_url=local_base_url(url), headers={"apikey": token, "Authorization": f"Bearer {token}"})


def matrix(client: httpx.Client) -> dict:
    out = {"controls": [call(client, "h43_sleep_plain", {"p_seconds": 3}),
                        call(client, "h43_sleep_fnset", {"p_seconds": 3}),
                        call(client, "h43_probe")]}
    out["guarded"] = [call(client, "h43_sleep_guarded_1s", {"p_seconds": 3}),
                      call(client, "h43_sleep_guarded_3s", {"p_seconds": 10}),
                      call(client, "h43_sleep_guarded_5s", {"p_seconds": 10})]
    # Leak probe: guarded (cancelled) and unguarded requests interleaved; every probe must see the default timeout.
    probes = []
    for _ in range(15):
        call(client, "h43_sleep_guarded_1s", {"p_seconds": 3})
        probes.append(call(client, "h43_probe")["body"])
    out["leak_probe"] = {"timeouts_seen": sorted({p["statement_timeout"] for p in probes}),
                         "distinct_backend_pids": len({p["pid"] for p in probes}), "requests": len(probes)}
    with ThreadPoolExecutor(8) as pool:
        mixed = list(pool.map(lambda i: call(client, "h43_sleep_guarded_1s" if i % 2 else "h43_sleep_plain", {"p_seconds": 3}),
                              range(8)))
    out["concurrent"] = [{"rpc": r["rpc"], "http": r.get("http"), "code": r.get("code"), "ms": r["ms"]} for r in mixed]
    return out


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv != ["matrix"]:
        print(__doc__)
        return 2
    try:
        with make_client() as client:
            print(json.dumps(matrix(client), indent=2, ensure_ascii=False))
    except NotLocal as error:
        print(f"Refused: {error}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
