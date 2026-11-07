"""Phase III-H5-B.1a: Cloud HTTP performance gate for the three Legal RAG read RPCs. READ-ONLY, sequential, bounded.

    python -m scripts.h5b1a_cloud_http_gate --plan                      # offline: print the request plan, no network, no secret
    python -m scripts.h5b1a_cloud_http_gate --run [--out result.json]   # owner-run, interactive terminal only

The only secret (the project's service_role key; the RPCs grant EXECUTE to service_role only) is typed at a hidden prompt, kept in
memory, never taken from argv/env/files and never printed. The target is fixed to the DevelopmentRAG project host; the key must be
a JWT whose ``ref`` claim names that project and whose ``role`` is service_role (claims are read, not trusted for authorization).

Calls: only legal_rag_lexical_search, legal_rag_exact_lookup, legal_rag_search(approximate=false), 30 each (90 max), one at a time,
5 s client timeout per request (the production read timeout), no retry. Inputs: the approved namespace payload (taken from the local
backup row, no Cloud table read), fixed Vietnamese keywords, article numbers 1..30 and seeded synthetic unit vectors (no Gemini; an
exact scan costs the same for any 768-d vector). Output: counts, HTTP status, p50/p95/max and error codes only: no rows, vectors or
token. STOP at the first non-200/timeout/error, or when a RPC's p95 exceeds 1500 ms.
"""

from __future__ import annotations

import base64
import getpass
import json
import math
import random
import statistics
import sys
import time
from pathlib import Path

import httpx

PROJECT_REF = "fntbymywgrjrdghqmixp"
BASE_URL = f"https://{PROJECT_REF}.supabase.co/rest/v1"
NAMESPACE_ID = "57c0396bfaa7d59abff73e84b605d262ba443232fe4d582cd3b1176e1cdcfe22"
BACKUP_DATA = Path(r"E:\SafeNest-Backups\DevelopmentRAG\pre-H5B1\data.sql")
ALLOWED = ("legal_rag_lexical_search", "legal_rag_exact_lookup", "legal_rag_search")
PER_RPC = 30
TIMEOUT_SECONDS = 5.0
P95_STOP_MS = 1500
KEYWORDS = ["hợp đồng", "thuê", "đặt cọc", "tiền", "nhà ở", "bên cho thuê", "bên thuê", "chấm dứt", "bồi thường", "thời hạn"]


INPUT_PROFILE = ("SYNTHETIC: seeded random unit vectors (not real query embeddings), 10 fixed keywords, article numbers 1..30 "
                 "(may match fewer rows than real queries); not a sample of production traffic")


class GateError(RuntimeError):
    pass


def namespace_payload(backup: Path = BACKUP_DATA) -> dict:
    """The approved namespace payload from the verified local backup (SHA-256 checked in the pre-flight): no Cloud read."""
    lines = backup.read_text(encoding="utf-8", errors="replace").splitlines()
    for index, line in enumerate(lines):
        if line.startswith("COPY public.legal_rag_namespaces "):
            fields = lines[index + 1].split("\t")
            payload = json.loads(fields[1])
            if fields[0] != NAMESPACE_ID or payload.get("namespace_id") != NAMESPACE_ID:
                raise GateError("backup namespace id does not match the approved namespace")
            return {k: v for k, v in payload.items() if k != "namespace_id"}
    raise GateError("namespace row not found in the backup")


def unit_vector(seed: int, dims: int = 768) -> list[float]:
    rng = random.Random(seed)
    raw = [rng.gauss(0, 1) for _ in range(dims)]
    norm = math.sqrt(sum(x * x for x in raw))
    return [round(x / norm, 6) for x in raw]


def build_plan(payload: dict) -> list[tuple[str, dict]]:
    base = {"p_namespace_id": NAMESPACE_ID, "p_namespace": payload}
    lexical = [("legal_rag_lexical_search", {**base, "p_query": KEYWORDS[i % len(KEYWORDS)], "p_limit": 40}) for i in range(PER_RPC)]
    exact = [("legal_rag_exact_lookup", {**base, "p_document_number": None, "p_article_number": str(i + 1), "p_clause_number": None,
                                         "p_point_label": None, "p_limit": 40}) for i in range(PER_RPC)]
    dense = [("legal_rag_search", {**base, "p_query": unit_vector(i), "p_limit": 40, "p_document_id": None,
                                   "p_scope_category": None, "p_approximate": False}) for i in range(PER_RPC)]
    plan = lexical + exact + dense
    assert len(plan) == 3 * PER_RPC and {name for name, _ in plan} == set(ALLOWED)
    return plan


def check_key(key: str) -> str:
    """Identity from the key's own claims, without printing it. Legacy JWT keys carry ``ref`` and ``role``."""
    if not key.strip():
        raise GateError("no key entered")
    parts = key.split(".")
    if len(parts) != 3:
        raise GateError("the key is not a JWT service_role key; refusing (cannot confirm project from it)")
    try:
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except Exception:  # noqa: BLE001
        raise GateError("the key claims are unreadable") from None
    if claims.get("ref") != PROJECT_REF or claims.get("role") != "service_role":
        raise GateError("the key does not belong to the DevelopmentRAG project as service_role")
    return "service_role key for the expected project"


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * pct // 100) - 1)]


def run_plan(client: httpx.Client, plan: list[tuple[str, dict]]) -> dict:
    """Sequential; stops at the first anomaly. ``client`` must already point at BASE_URL."""
    if len(plan) > 3 * PER_RPC or str(client.base_url).rstrip("/") != BASE_URL:
        raise GateError("plan too large or client not pointed at the DevelopmentRAG project")
    results: dict[str, dict] = {name: {"ms": [], "http": [], "rows": []} for name in ALLOWED}
    stopped = None
    for name, body in plan:
        if name not in ALLOWED:
            raise GateError("RPC not allowed")
        started = time.perf_counter()
        try:
            response = client.post(f"/rpc/{name}", json=body, timeout=TIMEOUT_SECONDS)
        except httpx.HTTPError as error:
            stopped = {"rpc": name, "reason": f"client {type(error).__name__}"}
            break
        elapsed = round((time.perf_counter() - started) * 1000)
        bucket = results[name]
        bucket["ms"].append(elapsed)
        bucket["http"].append(response.status_code)
        try:
            data = response.json() if response.content else None
        except ValueError:
            data = None
        if response.status_code != 200 or not isinstance(data, list):
            code = data.get("code") if isinstance(data, dict) else None
            stopped = {"rpc": name, "reason": f"HTTP {response.status_code}", "code": code}
            break
        bucket["rows"].append(len(data))
    return {"results": results, "stopped": stopped}


def summarize(run: dict) -> dict:
    summary, verdict = {}, "PASS"
    for name, bucket in run["results"].items():
        ms = bucket["ms"]
        row = {"requests": len(ms), "http_200": sum(s == 200 for s in bucket["http"])}
        if ms:
            row.update(p50_ms=round(statistics.median(ms)), p95_ms=round(percentile(ms, 95)), max_ms=max(ms))
            row["rows_min"] = min(bucket["rows"]) if bucket["rows"] else None
            row["rows_median"] = statistics.median(bucket["rows"]) if bucket["rows"] else None
            if row["p95_ms"] > P95_STOP_MS:
                verdict = "STOP: p95 above threshold"
        summary[name] = row
    if run["stopped"] or any(r["requests"] != PER_RPC or r["http_200"] != PER_RPC for r in summary.values()):
        verdict = "STOP: request failed or incomplete"
    return {"verdict": verdict, "input_profile": INPUT_PROFILE, "per_rpc": summary, "stopped": run["stopped"], "threshold_p95_ms": P95_STOP_MS}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in ("--plan", "--run"):
        print(__doc__)
        return 2
    try:
        plan = build_plan(namespace_payload())
        if argv[0] == "--plan":
            counts = {name: sum(n == name for n, _ in plan) for name in ALLOWED}
            print(json.dumps({"target": BASE_URL, "namespace_id": NAMESPACE_ID, "requests": counts, "sequential": True,
                              "timeout_s": TIMEOUT_SECONDS, "network_used": False}, indent=1))
            return 0
        key = getpass.getpass("service_role key for DevelopmentRAG (hidden, kept in memory only): ").strip()
        print(check_key(key))
        with httpx.Client(base_url=BASE_URL, headers={"apikey": key, "Authorization": f"Bearer {key}"}) as client:
            result = summarize(run_plan(client, plan))
    except GateError as error:
        print(f"Refused: {error}")
        return 2
    text = json.dumps(result, indent=1)
    print(text)
    if "--out" in argv[:-1]:
        Path(argv[argv.index("--out") + 1]).write_text(text, encoding="utf-8")
    return 0 if result["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
