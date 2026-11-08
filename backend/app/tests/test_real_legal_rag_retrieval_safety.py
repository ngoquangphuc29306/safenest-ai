# ruff: noqa: F811  (fixtures are imported from the E2E and IPC tests, the usual pytest pattern)
"""Phase III-H2: a Legal RAG budget or retrieval failure must never produce a clean ``completed`` report.

Real spawn path (see test_real_legal_rag_e2e.py). Fakes only: no Gemini, no Supabase, no network. Budgets below are
test-local policies; production budgets are unchanged.
"""

from app.integrations.ai.legal_rag_boundary import RetrievalPolicy
from app.tests.test_real_legal_rag_e2e import manifest, world  # noqa: F401 - fixtures
from app.tests.test_real_legal_rag_performance import measure
from app.tests.test_retrieval_ipc import root as private_root  # noqa: F401 - fixture


def scarce_policy(reads_per_kind):
    return lambda namespace: RetrievalPolicy(namespace, reads_per_kind, reads_per_kind, reads_per_kind,
                                             reads_per_kind, max_total=3 * reads_per_kind)


def test_an_exhausted_retrieval_budget_never_produces_a_completed_report(
        world, manifest, private_root, monkeypatch, tmp_path):
    # One full pass needs 30 reads per kind, so a 45-read budget is only exhausted by the REGENERATION pass
    # (the first candidate is made invalid on purpose to force it).
    result, repository = measure("budget-exhausted", world, manifest, private_root, monkeypatch, tmp_path,
                                 clauses=15, per_clause=2, policy_factory=scarce_policy(45), invalidate_first=True)
    assert result["children"] == 2 and result["broker_reads_total"] <= 3 * 45
    assert result["status"] == "needs_attention", "clauses whose legal retrieval was refused must not read as complete"
    assert repository.report is not None  # the analysed findings are kept, not discarded
    # Partial retrieval is recorded: some clauses kept their legal context, the refused ones are counted in the report.
    import json
    import re as regex

    from app.services.report_bridge import TEXT_RETRIEVAL_INCOMPLETE

    pattern = regex.escape(TEXT_RETRIEVAL_INCOMPLETE).replace(r"\{count\}", r"(\d+)")
    limitations = repository.report["overall_assessment"]["limitations"]
    counts = [int(m.group(1)) for line in limitations if (m := regex.fullmatch(pattern, line))]
    assert len(counts) == 1 and 1 <= counts[0] < 15, json.dumps(limitations, ensure_ascii=False)[:300]


def test_a_full_two_pass_regeneration_is_completed_when_the_shared_budget_is_not_refused(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, repository = measure("regeneration-just-enough", world, manifest, private_root, monkeypatch, tmp_path,
                                 clauses=15, per_clause=2, invalidate_first=True)
    assert result["children"] == 2 and result["broker_reads_total"] == 180
    assert result["status"] == "completed", "a retrieval that was not refused is not a degraded review"


def test_an_empty_search_that_triggers_a_query_rewrite_is_not_an_error(
        world, manifest, private_root, monkeypatch, tmp_path):
    # Empty legal results are findings of absence: the rewrite runs (2 reads per kind per query) and the review
    # still completes. This is the spawn-level counterpart of the bridge's empty-retrieval rule.
    result, _ = measure("rewrite-empty", world, manifest, private_root, monkeypatch, tmp_path, clauses=2, per_clause=1,
                        dense="none", wordings=("hoàn lại tiền cọc khi hủy",))
    assert result["broker_reads_by_kind"] == {"search": 4, "lexical_search": 4, "load_evidence": 4}
    assert result["status"] == "completed"


def test_the_parent_logs_never_carry_contract_text_or_secrets_when_retrieval_is_refused(
        world, manifest, private_root, monkeypatch, tmp_path, caplog):
    import logging

    with caplog.at_level(logging.DEBUG):
        measure("logs-budget", world, manifest, private_root, monkeypatch, tmp_path, clauses=15, per_clause=2,
                policy_factory=scarce_policy(45), invalidate_first=True)
    assert "Điều 1" not in caplog.text and "tiền đặt cọc" not in caplog.text.lower()
    assert "SENTINEL" not in caplog.text
