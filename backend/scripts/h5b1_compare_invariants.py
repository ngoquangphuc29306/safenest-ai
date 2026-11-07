"""Phase III-H5-B.1: compare invariants/snapshots. Pure JSON logic: no database, no network.

    python -m scripts.h5b1_compare_invariants result.json [--allow-0018]
        compare the one-row output of h5b0_corpus_invariants_readonly.sql with the H5-B.0 (Cloud) baseline
    python -m scripts.h5b1_compare_invariants --diff before.json after.json [--allow key[,key...]]
        full-hash diff of two snapshots taken on the SAME environment (every key must be identical except the allowed ones)

Two strengths of evidence, always labelled:
  * ``exact``  the full value equals the baseline (counts, 32-hex hashes recorded in full).
  * ``PARTIAL MATCH (prefix 8)`` the H5-B.0 report recorded only the first 8 hex characters of that hash; only the prefix is
    compared, which is NOT a full-hash match. Full-hash assurance for those keys comes from ``--diff`` between two local snapshots.

Run the SQL in a session whose search_path is ``"$user", public`` (use scripts/h5b1_run_snapshot.py, which pins and verifies it).
With ``extensions`` on the search_path, ``pg_get_indexdef`` / ``pg_get_constraintdef`` render ``vector_cosine_ops`` / ``vector_norm``
unqualified and legal_idx_fp / legal_constraints_fp differ although nothing changed (observed in H5-B.1 Stage 0). The baseline is
never edited to make a result pass.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

NAMESPACE = "57c0396bfaa7d59abff73e84b605d262ba443232fe4d582cd3b1176e1cdcfe22"
SEARCH_PATH = 'search_path=""'
EXACT = {
    "ns": 1, "docs": 20, "ctx": 1688, "chunks": 5548, "emb": 5548, "items": 5664, "runs": 3,
    "run_status": {"completed": 3}, "bad_dim": 0, "orphan_emb": 0, "chunks_without_emb": 0, "namespace_ids": [NAMESPACE],
    "emb_key_fp": "bb5c960d30a6ea3897319811ef73b877", "doc_fp": "aa4d96ac164c15b969e88123ac0aa085",
    "run_fp": "f1c36bb71d0a3b439add2f3a0c6e2b56", "legal_idx_fp": "8e2f1507a4d2377e431b939caddbb712",
    "legal_cols_fp": "59aaf9d6e65d4604c6b6445a573e60be", "legal_constraints_fp": "da36fe113fa6dee278236e393aa15ed1",
    "vector_ext": "0.8.2",
}
PREFIX = {"legal_rls_acl_fp": "e2ba7c08", "legal_func_fp": "eaa822fe", "legal_other_func_proconfig_fp": "32c19039",
          "role_cfg_fp": "5bd8ab92"}
RPCS = ("legal_rag_search", "legal_rag_lexical_search", "legal_rag_exact_lookup")
HISTORY = [("20261030125815", "0004_legal_rag_storage", "9770d01c"), ("20261031131206", "0005_legal_rag_lexical_search", "80751e9d")]
KEYS = {*EXACT, *PREFIX, "legal_read_rpc_proconfig", "migration_history", "session"}
FULL, PARTIAL = "exact", "PARTIAL MATCH (prefix 8)"


def compare(got: dict, *, allow_0018: bool = False, session=("supabase_read_only_user", "on")) -> list[tuple[str, bool, str]]:
    rows = [(key, got.get(key) == want, FULL) for key, want in EXACT.items()]
    rows += [(key, str(got.get(key, "")).startswith(prefix), PARTIAL) for key, prefix in PREFIX.items()]
    config = [SEARCH_PATH, "statement_timeout=3s"] if allow_0018 else [SEARCH_PATH]
    rpc = got.get("legal_read_rpc_proconfig") or {}
    rows.append(("legal_read_rpc_proconfig", set(rpc) == set(RPCS) and all(sorted(v or []) == sorted(config) for v in rpc.values()), FULL))
    history = [(h.get("version"), h.get("name"), str(h.get("md5", ""))[:8]) for h in got.get("migration_history") or []]
    rows.append(("migration_history", history == HISTORY, "exact versions/names + " + PARTIAL + " md5"))
    observed = got.get("session") or {}
    rows.append(("session", (observed.get("role"), observed.get("read_only")) == session, "environment"))
    extra = sorted(set(got) - KEYS)
    rows.append(("unexpected_keys", not extra, ",".join(extra) or "none"))
    return rows


def diff(before: dict, after: dict, allowed=()) -> dict:
    """Keys whose value differs, split into 'allowed' (listed by the caller) and 'unexpected'."""
    changed = {k: (before.get(k), after.get(k)) for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)}
    return {"unexpected": {k: v for k, v in changed.items() if k not in allowed},
            "allowed": {k: v for k, v in changed.items() if k in allowed}}


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--diff"]:
        rest, allowed = argv[1:], ()
        if "--allow" in rest:
            index = rest.index("--allow")
            allowed, rest = tuple(rest[index + 1].split(",")), rest[:index] + rest[index + 2:]
        if len(rest) != 2:
            print(__doc__)
            return 2
        result = diff(_load(rest[0]), _load(rest[1]), allowed)
        for key in result["allowed"]:
            print(f"ALLOWED CHANGE {key}")
        for key in result["unexpected"]:
            print(f"UNEXPECTED CHANGE {key}")
        print(f"{len(result['unexpected'])} unexpected, {len(result['allowed'])} allowed changes")
        return 1 if result["unexpected"] else 0
    paths = [a for a in argv if not a.startswith("--")]
    if len(paths) != 1 or set(argv) - {paths[0], "--allow-0018"}:
        print(__doc__)
        return 2
    rows = compare(_load(paths[0]), allow_0018="--allow-0018" in argv)
    for key, ok, how in rows:
        print(f"{'PASS' if ok else 'FAIL'} {key} [{how}]")
    failed = [k for k, ok, _ in rows if not ok]
    partial = [k for k, ok, how in rows if ok and PARTIAL in how]
    print(f"{len(rows) - len(failed)}/{len(rows)} passed; {len(partial)} of them are PARTIAL MATCH (prefix only)"
          + (f"; failing: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
