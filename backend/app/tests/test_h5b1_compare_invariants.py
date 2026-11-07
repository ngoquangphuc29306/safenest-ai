"""Phase III-H5-B.1: the baseline comparator accepts the baseline and rejects every kind of drift. Offline JSON logic only."""

import copy
import json

import pytest

from scripts import h5b1_compare_invariants as cmp

GOOD = {**cmp.EXACT,
        **{key: prefix + "0" * 24 for key, prefix in cmp.PREFIX.items()},
        "legal_read_rpc_proconfig": {name: [cmp.SEARCH_PATH] for name in cmp.RPCS},
        "migration_history": [{"version": v, "name": n, "md5": m + "f" * 24} for v, n, m in cmp.HISTORY],
        "session": {"role": "supabase_read_only_user", "read_only": "on"}}


def failing(got, **kwargs):
    return [key for key, ok, _ in cmp.compare(got, **kwargs) if not ok]


def test_the_baseline_covers_exactly_the_26_keys_of_the_invariants_script():
    assert len(cmp.KEYS) == 26 and set(GOOD) == cmp.KEYS
    assert failing(GOOD) == []


@pytest.mark.parametrize("key,value", [
    ("chunks", 5547), ("emb", 5549), ("orphan_emb", 1), ("bad_dim", 2), ("run_status", {"completed": 2, "running": 1}),
    ("emb_key_fp", "0" * 32), ("legal_idx_fp", "c785553eede5448e204b4aa6d4511e7a"), ("legal_func_fp", "deadbeef" + "0" * 24),
    ("role_cfg_fp", "00000000" + "0" * 24), ("vector_ext", "0.7.4"), ("namespace_ids", []),
])
def test_any_drift_in_a_corpus_or_schema_key_fails(key, value):
    got = copy.deepcopy(GOOD)
    got[key] = value
    assert failing(got) == [key]


def test_the_timeout_setting_is_only_accepted_when_stage_4_is_declared():
    got = copy.deepcopy(GOOD)
    got["legal_read_rpc_proconfig"]["legal_rag_search"] = [cmp.SEARCH_PATH, "statement_timeout=3s"]
    assert failing(got) == ["legal_read_rpc_proconfig"]
    for name in cmp.RPCS:
        got["legal_read_rpc_proconfig"][name] = [cmp.SEARCH_PATH, "statement_timeout=3s"]
    assert failing(got) == ["legal_read_rpc_proconfig"] and failing(got, allow_0018=True) == []


def test_history_session_and_unknown_keys_are_checked_too():
    got = copy.deepcopy(GOOD)
    got["migration_history"].append({"version": "1", "name": "extra", "md5": "0" * 32})
    got["session"] = {"role": "postgres", "read_only": "off"}
    got["surprise"] = 1
    assert failing(got) == ["migration_history", "session", "unexpected_keys"]


def test_the_command_line_exit_code_reflects_the_result(tmp_path, capsys):
    good, bad = tmp_path / "good.json", tmp_path / "bad.json"
    good.write_text(json.dumps(GOOD), encoding="utf-8")
    bad.write_text(json.dumps({**GOOD, "chunks": 1}), encoding="utf-8")
    assert cmp.main([str(good)]) == 0 and "27/27 passed" in capsys.readouterr().out  # 26 invariants + the unexpected-keys check
    assert cmp.main([str(bad)]) == 1 and "failing: chunks" in capsys.readouterr().out
    assert cmp.main([]) == 2 and cmp.main([str(good), "--bogus"]) == 2


def test_prefix_only_comparisons_are_labelled_partial_never_as_full_hash_matches(capsys):
    rows = {key: how for key, _, how in cmp.compare(GOOD)}
    assert all(rows[key] == cmp.PARTIAL for key in cmp.PREFIX) and rows["emb_key_fp"] == cmp.FULL
    assert "md5" in rows["migration_history"] and cmp.PARTIAL in rows["migration_history"]
    import json as _json
    path = __import__("pathlib").Path(__import__("tempfile").mkdtemp()) / "good.json"
    path.write_text(_json.dumps(GOOD), encoding="utf-8")
    assert cmp.main([str(path)]) == 0 and "5 of them are PARTIAL MATCH" in capsys.readouterr().out


def test_the_full_hash_diff_reports_only_unexpected_changes_as_failures(tmp_path, capsys):
    before = {"a": "1", "legal_read_rpc_proconfig": {"x": ["search_path"]}, "vector_fp": "f" * 32}
    after = {**before, "legal_read_rpc_proconfig": {"x": ["search_path", "statement_timeout=3s"]}}
    assert cmp.diff(before, after, ("legal_read_rpc_proconfig",))["unexpected"] == {}
    assert list(cmp.diff(before, {**after, "vector_fp": "0" * 32}, ("legal_read_rpc_proconfig",))["unexpected"]) == ["vector_fp"]
    assert list(cmp.diff(before, {**after, "new": 1})["unexpected"]) == ["legal_read_rpc_proconfig", "new"]
    b, a = tmp_path / "b.json", tmp_path / "a.json"
    b.write_text(json.dumps(before), encoding="utf-8")
    a.write_text(json.dumps(after), encoding="utf-8")
    assert cmp.main(["--diff", str(b), str(a)]) == 1 and "UNEXPECTED CHANGE legal_read_rpc_proconfig" in capsys.readouterr().out
    assert cmp.main(["--diff", str(b), str(a), "--allow", "legal_read_rpc_proconfig"]) == 0
    assert cmp.main(["--diff", str(b)]) == 2
