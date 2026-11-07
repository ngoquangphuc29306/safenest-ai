"""Phase 3 runner, offline only: fake Gemini SDK, fake retrieval, fake repository. Nothing here may
reach a network; the point is that the runner cannot call a success what is not one."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import GeminiEmbeddingSettings
from app.integrations.ai.gemini_embedding import GeminiEmbeddingProvider
from app.integrations.ai.gemini_legal_queries import GeminiLegalQuerySettings
from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningSettings
from app.integrations.ai.runtime import GeminiRuntime, ModelRateLimit
from app.schemas.legal_activation import payload_hash
from app.schemas.legal_ingestion import VectorNamespace
from app.services import mvp_contract_review as mvp_module
from app.tests.ai.test_retrieval_malformed_context import _context, _fragment
from scripts import phase3_live as live
from scripts.phase3_live import (
    ABORTED,
    BUDGET_EXHAUSTED,
    FALLBACK_ONLY,
    GEMINI_VERIFIED,
    NOT_RUN,
    RETRIEVAL_VERIFIED,
    Caps,
    Ledger,
    LiveStop,
)

KEY = "SECRET-KEY-VALUE-NOT-IN-ARTIFACTS"
ROOMY = GeminiRuntime(default_limit=ModelRateLimit(10_000, 10**8))   # quota is not under test
BIG = Caps(max_requests=500, max_input_tokens=10**7, max_output_tokens=10**7, max_cost_usd=10.0)
CONTROL_PICKS = (   # what an over-flagging model might choose on the neutral and symmetric controls
    ("mỗi bên giữ một bản", "tenant_obligation", "responsibility_scope"),
    ("chấm dứt hợp đồng bằng cách thông báo", "termination", "termination_exit"),
)
PICKS = (   # (verbatim quote in a synthetic case, issue_code, risk_type)
    ("giữ lại toàn bộ tiền đặt cọc", "deposit", "deposit_terms"),
    ("chấm dứt hợp đồng bất cứ lúc nào", "termination", "termination_exit"),
    ("vào phòng của Bên thuê vào bất kỳ thời điểm nào", "privacy", "entry_privacy"),
    ("điều chỉnh giá thuê và phí dịch vụ", "price_change", "price_change"),
)
QUERY_FOR = {"deposit": "Tiền đặt cọc được giữ lại hoặc hoàn trả trong trường hợp nào?",
             "termination": "Việc chấm dứt hợp đồng cần báo trước ra sao?",
             "privacy": "Chủ nhà được vào phòng khi nào và có cần thông báo không?"}


class FakeGemini:
    """SDK double for ``client.models``. Records every call so tests can prove nothing extra left."""

    def __init__(self, *, invalid_selection=(), empty_selection=False, fail_count_with=None,
                 flag_controls=False, query_error=None, query_queries=None, bad_item=None,
                 query_issues=None):
        self.flag_controls = flag_controls
        self.query_error, self.query_queries, self.bad_item = query_error, query_queries, bad_item
        self.query_issues = query_issues
        self.calls: list[str] = []
        self.invalid_selection, self.empty_selection = set(invalid_selection), empty_selection
        self.fail_count_with = fail_count_with
        self.selection_calls = 0
        self.ledger: Ledger | None = None
        self.sent_before_ledger = 0

    def _seen(self, kind):
        self.calls.append(kind)
        if self.ledger is not None and len(self.calls) > self.ledger.requests:
            self.sent_before_ledger += 1          # a request left that the ledger had not counted

    def count_tokens(self, **kwargs):
        self._seen("count")
        if self.fail_count_with is not None:
            raise self.fail_count_with
        return SimpleNamespace(total_tokens=300)

    def generate_content(self, **kwargs):
        self._seen("generate")
        prompt = kwargs["contents"]
        if "retrieval questions" in prompt:
            topic = next((t for q, t, _ in ((p[0], p[1], p[2]) for p in PICKS)
                          if t in QUERY_FOR and q in prompt), "deposit")
            if self.query_error is not None:
                raise self.query_error
            payload = {"status": "ready", "legal_issues": self.query_issues or [topic],
                       "queries": self.query_queries or [QUERY_FOR[topic]]}
        else:
            self.selection_calls += 1
            if self.selection_calls in self.invalid_selection:
                return self._response("{not json")
            items = [] if self.empty_selection else [
                {"issue_code": code, "risk_type": risk, "focus_quote": quote, "related_quotes": []}
                for quote, code, risk in (PICKS + (CONTROL_PICKS if self.flag_controls else ()))
                if quote in prompt][:1]
            if self.bad_item and "giữ lại toàn bộ tiền đặt cọc" in prompt:
                items = [{"issue_code": "deposit", "risk_type": "deposit_terms",
                          "focus_quote": self.bad_item[0], "related_quotes": self.bad_item[1]}]
            payload = {"items": items, "legal_notes": []}
        return self._response(json.dumps(payload, ensure_ascii=False))

    @staticmethod
    def _response(text):
        return SimpleNamespace(
            text=text, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(value="STOP"))],
            usage_metadata=SimpleNamespace(prompt_token_count=300, candidates_token_count=40))


def pipeline_for(sdk: FakeGemini, ledger: Ledger, *, retrieval=None, base=None):
    runtime = live.build_runtime(ledger, base=base or ROOMY, sleeper=lambda _s: None)
    sdk.ledger = ledger
    return live.build_pipeline(
        ledger, runtime, llm_client=sdk, retrieval=retrieval,
        query_settings=GeminiLegalQuerySettings(api_key=KEY, model="gemini-3.5-flash-lite",
                                                max_attempts=1),
        reasoning_settings=GeminiReasoningSettings(api_key=KEY, model="gemini-3.5-flash-lite"),
    )


def cases(*ids, tier=1):
    return live.select_cases(live.load_cases(), tier, list(ids))


# ---- 3A: the synthetic cases -----------------------------------------------------------------

def test_cases_are_synthetic_unreviewed_and_free_of_personal_data():
    data = json.loads(live.CASES_PATH.read_text(encoding="utf-8"))
    assert data["authoring"] == "AI_SYNTHETIC_UNREVIEWED" and "NOT held-out" in data["notice"]
    text = json.dumps(data, ensure_ascii=False)
    assert not re.search(r"\d{9,}|@|https?://", text)
    assert len(live.load_cases()) == 5
    assert {c["id"] for c in live.select_cases(live.load_cases(), 1)} == {
        "P3-C01", "P3-C02", "P3-C03", "P3-C04"}
    assert {c["id"] for c in live.select_cases(live.load_cases(), 2)} == {"P3-C03", "P3-C05"}


# ---- plan, preflight and gates ---------------------------------------------------------------

def test_every_operation_the_real_providers_emit_is_priced():
    """The old runners failed closed on an unpriced name and still printed 'completed'."""
    ledger = Ledger(BIG)
    sdk = FakeGemini()
    pipeline = pipeline_for(sdk, ledger)
    run = live.run_session(cases("P3-C01"), tier=1, pipeline=pipeline, ledger=ledger)
    assert set(ledger.operations) <= set(live.FORECAST) and ledger.stop_reason is None
    assert {"legal_query_count_tokens", "legal_query_generation", "risk_selection_count_tokens",
            "risk_selection_generation"} <= set(ledger.operations)
    assert run["cases"][0]["status"] == GEMINI_VERIFIED


def test_embedding_operations_are_priced_and_counted():
    ledger = Ledger(BIG)
    runtime = live.build_runtime(ledger, base=ROOMY, sleeper=lambda _s: None)

    class Models:
        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=20)

        def embed_content(self, **_kwargs):
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.5] * 768)],
                                   usage_metadata=SimpleNamespace(prompt_token_count=20))

    provider = GeminiEmbeddingProvider(
        GeminiEmbeddingSettings(api_key=KEY, live_requests_enabled=True, max_attempts=1,
                                min_request_interval_seconds=0),
        client=SimpleNamespace(models=Models()), runtime=runtime, on_request=ledger.reserve)
    assert len(provider.embed_query("Tiền đặt cọc được hoàn trả khi nào?")) == 768
    assert ledger.operations == ["count_tokens", "embedding"]       # count_tokens is counted too


def test_offline_preflight_makes_no_request_and_never_prints_a_value(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    out = live.preflight(1, live.load_cases(), None)
    assert out["live_requests_made"] == 0 and out["config_present"]["GEMINI_API_KEY"] is True
    assert KEY not in json.dumps(out)
    assert out["caps"]["max_requests"] <= live.CEILINGS[1]
    assert out["pricing_status"].startswith("OWNER_CONFIRMED") and "NOT capped" in out["pricing_status"]
    assert out["cumulative_across_runs"].startswith("NOT_ENFORCED")
    assert out["billing"].startswith("forecast only")


def test_plan_matches_the_caps_and_stays_under_the_ceilings():
    all_cases = live.load_cases()
    for tier in (1, 2):
        chosen = live.select_cases(all_cases, tier)
        plan, caps = live.plan_tier(chosen, tier), live.caps_for(chosen, tier)
        assert caps.max_requests == plan["requests"] <= live.CEILINGS[tier]
        assert caps.max_cost_usd <= live.CEILING_COST_USD
    assert live.caps_for(live.select_cases(all_cases, 1), 1, requested=3).max_requests == 3
    assert live.caps_for(live.select_cases(all_cases, 1), 1, requested=10**6).max_requests <= 40


def test_artifact_directory_inside_the_repository_is_refused_before_anything_runs():
    assert not live._outside_repo(live.REPO_ROOT / "backend" / "private")
    assert not live._outside_repo(live.REPO_ROOT)
    with pytest.raises(ValueError, match="outside_repository"):
        live.execute_live(1, live.load_cases(), live.REPO_ROOT / "backend" / "private", None, None)


def test_main_without_the_live_flag_never_builds_a_provider(monkeypatch, capsys):
    monkeypatch.setattr(live, "execute_live", lambda *a, **k: pytest.fail("live path entered"))
    monkeypatch.setattr("sys.argv", ["phase3_live", "--tier", "1"])
    live.main()
    assert json.loads(capsys.readouterr().out)["mode"] == "offline_preflight"
    monkeypatch.setattr("sys.argv", ["phase3_live", "--tier", "1", "--execute-live-authorized"])
    with pytest.raises(SystemExit):
        live.main()                                    # --out-dir is mandatory for a live run


# ---- Tier 1: what counts as Gemini having taken part -----------------------------------------

def test_tier1_gemini_selected_risk_is_verified_and_contract_only(tmp_path):
    ledger = Ledger(BIG, path=tmp_path / "ledger.jsonl")
    sdk = FakeGemini()
    run = live.run_session(cases("P3-C01", "P3-C02"), tier=1, pipeline=pipeline_for(sdk, ledger),
                           ledger=ledger, out_dir=tmp_path)
    ledger.close()
    c01, c02 = run["cases"]
    assert c01["status"] == GEMINI_VERIFIED and c01["ai_risks"] >= 1
    assert c01["contract_only_ok"] is True and c01["invariants_ok"] is True
    assert c01["references_in_report"] == 0 and c02["status"] == GEMINI_VERIFIED
    assert run["verdict"] == "PASS" and run["phase3_claim"] == "NOT_CLAIMED"
    assert run["human_expert_review"] == "PENDING" and run["g5b"] == "BLOCKED_DEFERRED"
    assert sdk.sent_before_ledger == 0 and len(sdk.calls) == ledger.requests   # every call counted
    assert "count" in sdk.calls                                                 # count_tokens included


def test_tier1_a_keyword_fallback_is_not_a_success():
    ledger = Ledger(BIG)
    sdk = FakeGemini(invalid_selection={1})              # Gemini answers, but not with the schema
    run = live.run_session(cases("P3-C03"), tier=1, pipeline=pipeline_for(sdk, ledger), ledger=ledger)
    case = run["cases"][0]
    assert case["status"] == FALLBACK_ONLY and case["ai_risks"] == 0 and case["keyword_risks"] >= 1
    assert case["contract_only_ok"] is True               # the report itself is still right
    assert run["verdict"] == "INCONCLUSIVE" or run["verdict"] == "FAIL"
    assert run["verdict"] != "PASS"


def test_tier1_expected_risk_missing_is_a_failure_not_a_pass():
    ledger = Ledger(BIG)
    run = live.run_session(cases("P3-C01"), tier=1, ledger=ledger,
                           pipeline=pipeline_for(FakeGemini(empty_selection=True), ledger))
    assert run["cases"][0]["status"] == GEMINI_VERIFIED and run["cases"][0]["ai_risks"] == 0
    assert run["verdict"] == "FAIL" and "P3-C01:expected_ai_risk_missing" in run["reasons"]


def test_tier1_two_invalid_responses_in_a_row_abort_the_run():
    ledger = Ledger(BIG)
    sdk = FakeGemini(invalid_selection={1, 2, 3})
    run = live.run_session(cases("P3-C01", "P3-C02"), tier=1, pipeline=pipeline_for(sdk, ledger),
                           ledger=ledger)
    assert run["cases"][0]["status"] == ABORTED and run["cases"][1]["status"] == NOT_RUN
    assert ledger.stop_reason == "provider_invalid_response_twice" and run["verdict"] == "INCONCLUSIVE"


# ---- runtime safety --------------------------------------------------------------------------

def test_request_cap_is_hard_and_stops_the_run():
    ledger = Ledger(Caps(3, 10**7, 10**7, 10.0))
    sdk = FakeGemini()
    run = live.run_session(cases("P3-C01", "P3-C02"), tier=1, pipeline=pipeline_for(sdk, ledger),
                           ledger=ledger)
    assert len(sdk.calls) <= 3 and ledger.requests <= 3          # nothing is sent past the cap
    assert run["cases"][0]["status"] == BUDGET_EXHAUSTED and run["cases"][1]["status"] == NOT_RUN
    assert run["verdict"] == "INCONCLUSIVE"
    with pytest.raises(LiveStop):                                 # and it stays stopped
        ledger.reserve("risk_selection_generation")


@pytest.mark.parametrize("cap", [
    Caps(500, 100, 10**7, 10.0), Caps(500, 10**7, 100, 10.0), Caps(500, 10**7, 10**7, 0.0001)])
def test_token_and_cost_caps_stop_before_sending(cap):
    ledger = Ledger(cap)
    sdk = FakeGemini()
    run = live.run_session(cases("P3-C02"), tier=1, pipeline=pipeline_for(sdk, ledger), ledger=ledger)
    assert ledger.stop_kind == "budget" and run["cases"][0]["status"] == BUDGET_EXHAUSTED
    assert len(sdk.calls) <= ledger.requests


def test_an_unpriced_operation_halts_instead_of_being_sent():
    ledger = Ledger(BIG)
    with pytest.raises(LiveStop):
        ledger.reserve("legal_reasoning_generation")             # the legacy name
    assert ledger.stop_kind == "abort" and ledger.stop_reason == "unknown_operation"
    assert ledger.requests == 0


def test_a_429_aborts_and_no_further_request_is_sent():
    ledger = Ledger(BIG)
    error = RuntimeError("quota")
    error.status_code = 429
    sdk = FakeGemini(fail_count_with=error)
    run = live.run_session(cases("P3-C01", "P3-C02"), tier=1, pipeline=pipeline_for(sdk, ledger),
                           ledger=ledger)
    assert ledger.stop_kind == "abort" and "provider_status_429" in ledger.stop_reason
    assert run["cases"][0]["status"] == ABORTED and run["cases"][1]["status"] == NOT_RUN
    assert len(sdk.calls) <= 2


def test_a_long_quota_wait_aborts_instead_of_sleeping():
    ledger = Ledger(BIG)
    slept: list[float] = []
    runtime = live.build_runtime(ledger, base=GeminiRuntime(default_limit=ModelRateLimit(1, 10**6)),
                                 sleeper=slept.append)
    sdk = FakeGemini()
    sdk.ledger = ledger
    pipeline = live.build_pipeline(
        ledger, runtime, llm_client=sdk,
        query_settings=GeminiLegalQuerySettings(api_key=KEY, model="gemini-3.5-flash-lite", max_attempts=1),
        reasoning_settings=GeminiReasoningSettings(api_key=KEY, model="gemini-3.5-flash-lite"))
    run = live.run_session(cases("P3-C02"), tier=1, pipeline=pipeline, ledger=ledger)
    assert ledger.stop_reason == "quota_wait_exceeds_limit" and not any(s > 5 for s in slept)
    assert run["cases"][0]["status"] == ABORTED


def test_artifacts_hold_no_secret_and_no_provider_text(tmp_path):
    ledger = Ledger(BIG, path=tmp_path / "ledger.jsonl")
    run = live.run_session(cases("P3-C01"), tier=1, pipeline=pipeline_for(FakeGemini(), ledger),
                           ledger=ledger, out_dir=tmp_path)
    ledger.close()
    dumped = json.dumps(run, ensure_ascii=False) + (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")
    assert KEY not in dumped
    assert all(set(event) <= {"operation", "outcome", "http_status", "error_category", "latency_ms",
                              "input_tokens", "output_tokens", "case"} for event in run["telemetry"])
    for line in (tmp_path / "ledger.jsonl").read_text(encoding="utf-8").splitlines():
        assert set(json.loads(line)) <= {"n", "operation", "tier", "case"}


# ---- Tier 2 ----------------------------------------------------------------------------------

class FakeRetrieval:
    """Stands in for HybridRetrievalService: returns one stored context for every query."""

    def __init__(self, contexts):
        self.contexts, self.queries = contexts, []

    def retrieve(self, query):
        self.queries.append(query)
        return [c.candidate for c in self.contexts]

    def expand(self, candidates):
        return list(self.contexts) if candidates else []


def deposit_context():
    text = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc, sau khi trừ các khoản bồi thường."
    return _context([_fragment(text=text, source_span={"block_index": 0, "start": 0, "end": len(text)})])


def run_tier2(retrieval, monkeypatch=None, source_checked=False, ids=("P3-C03", "P3-C05")):
    if source_checked:
        monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    ledger = Ledger(BIG)
    sdk = FakeGemini()
    pipeline = pipeline_for(sdk, ledger, retrieval=retrieval)
    return live.run_session(cases(*ids, tier=2), tier=2, pipeline=pipeline, ledger=ledger), ledger


def test_tier2_validated_context_that_reaches_selection_is_retrieval_verified():
    run, _ = run_tier2(FakeRetrieval([deposit_context()]))
    error_case, live_case = run["cases"]
    assert error_case["retrieval_mode"] == "error" and error_case["status"] == GEMINI_VERIFIED
    assert error_case["contract_only_ok"] is True and error_case["references_in_report"] == 0
    assert live_case["status"] == RETRIEVAL_VERIFIED
    assert live_case["contexts_retrieved"] >= 1 and live_case["references_passed_to_selection"] >= 1
    assert live_case["validated_references"] >= 1 and live_case["invariants_ok"]
    assert run["verdict"] == "PASS"


def test_tier2_source_checked_context_is_not_upgraded_to_validated_evidence(monkeypatch):
    run, _ = run_tier2(FakeRetrieval([deposit_context()]), monkeypatch, source_checked=True)
    live_case = run["cases"][1]
    assert live_case["status"] == RETRIEVAL_VERIFIED
    assert live_case["validated_references"] == 0 and live_case["source_checked_references"] >= 1


def test_tier2_zero_context_in_every_live_case_is_partial_never_pass():
    run, _ = run_tier2(FakeRetrieval([]))
    live_case = run["cases"][1]
    assert live_case["status"] == GEMINI_VERIFIED and live_case["contexts_retrieved"] == 0
    assert run["verdict"] == "PARTIAL" and "no_retrieval_context_in_any_live_case" in run["reasons"]


def test_tier2_a_failing_retrieval_keeps_the_contract_only_report():
    class Down(FakeRetrieval):
        def retrieve(self, query):
            raise live.LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")

    run, _ = run_tier2(Down([]))
    assert run["cases"][1]["status"] == GEMINI_VERIFIED
    assert run["cases"][1]["validated_references"] == 0 and run["verdict"] == "PARTIAL"


def test_verdict_rules_on_synthetic_results():
    base = {"invariants_ok": True, "contract_only_ok": None, "ai_risks": 1, "expects_min_ai_risks": 0,
            "contexts_retrieved": 0, "retrieval_mode": "live", "case": "x"}
    context_never_used = {**base, "status": live.GEMINI_VERIFIED, "contexts_retrieved": 2}
    assert live.tier_verdict(2, [context_never_used])["verdict"] == "FAIL"
    assert live.tier_verdict(2, [{**base, "status": RETRIEVAL_VERIFIED}])["verdict"] == "PASS"
    assert live.tier_verdict(2, [{**base, "status": ABORTED}])["verdict"] == "INCONCLUSIVE"
    assert live.tier_verdict(1, [])["verdict"] == "INCONCLUSIVE"


# ---- Tier 2 preconditions: namespace, embedding configuration, read-only database ------------

def _manifest(tmp_path: Path, monkeypatch, *, host="fntbymywgrjrdghqmixp.supabase.co"):
    namespace = VectorNamespace(
        model_id="gemini-embedding-2", input_policy_version="gemini-embedding-2-retrieval-v1",
        eligibility_policy_version="legal-rag-eligibility-v2", embedding_generation="test",
        corpus_snapshot_sha256="a" * 64, input_set_sha256="b" * 64, approval_sha256="c" * 64,
        usable_input_tokens=7936)
    body = {"namespace_id": namespace.namespace_id, "namespace": namespace.model_dump(mode="json"),
            "destination": {"host": host, "environment": "development"}}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"manifest_sha256": payload_hash(body), "manifest": body}),
                    encoding="utf-8")
    monkeypatch.setattr(live, "APPROVED_MANIFEST_SHA256", payload_hash(body))
    monkeypatch.setattr(live, "APPROVED_NAMESPACE_ID", namespace.namespace_id)
    return path, namespace


def test_manifest_bound_by_hash_and_embedding_configuration_checked(tmp_path, monkeypatch):
    path, namespace = _manifest(tmp_path, monkeypatch)
    assert live.verify_namespace(path).namespace_id == namespace.namespace_id
    live.verify_embedding_settings(namespace, GeminiEmbeddingSettings())
    for changed in ({"output_dimensionality": 1024}, {"input_policy_version": "other"},
                    {"model_revision": "r2"}, {"safety_margin_tokens": 0}):
        with pytest.raises(ValueError, match="embedding_namespace_configuration_mismatch"):
            live.verify_embedding_settings(namespace, GeminiEmbeddingSettings(**changed))


def test_manifest_with_wrong_host_hash_or_content_is_blocked(tmp_path, monkeypatch):
    path, _ = _manifest(tmp_path, monkeypatch, host="other.supabase.co")
    with pytest.raises(ValueError, match="namespace_manifest_mismatch"):
        live.verify_namespace(path)
    path, _ = _manifest(tmp_path, monkeypatch)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["manifest"]["destination"]["environment"] = "production"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="namespace_manifest_mismatch"):
        live.verify_namespace(path)
    assert live._namespace_report(None)["status"] == "BLOCKED"
    assert live._namespace_report(tmp_path / "missing.json")["status"] == "BLOCKED"


OLD_MANIFEST = Path(r"E:\project\safenest-ai\backend\.tmp-legal-ingestion\full-run-manifest.json")


@pytest.mark.skipif(not OLD_MANIFEST.exists(), reason="owner's local ingestion manifest not on this machine")
def test_real_approved_manifest_matches_this_repository_read_only():
    namespace = live.verify_namespace(OLD_MANIFEST)
    live.verify_embedding_settings(namespace, GeminiEmbeddingSettings())
    assert namespace.namespace_id == live.APPROVED_NAMESPACE_ID


def test_repository_proxy_allows_reads_and_refuses_every_write():
    calls = []

    class Inner:
        def search(self, request):
            calls.append("search")
            return []

        def lexical_search(self, *args):
            calls.append("lexical")
            return []

        def exact_lookup(self, *args, **kwargs):
            calls.append("exact")
            return []

        def load_evidence(self, *args):
            calls.append("evidence")
            return {}

        def preflight(self):
            calls.append("preflight")
            return {}

        def stage(self, *args):
            calls.append("WRITE")

    proxy = live.ReadOnlyRepository(Inner())
    proxy.search(None)
    proxy.lexical_search(1)
    proxy.load_evidence(1)
    proxy.preflight()
    for write in ("stage", "begin", "complete", "finish", "progress", "run_item_states"):
        with pytest.raises(LiveStop):
            getattr(proxy, write)
    assert "WRITE" not in calls and proxy.calls["search"] == 1


def test_default_quota_would_abort_a_26_request_plan_and_preflight_says_so(monkeypatch):
    monkeypatch.delenv("GEMINI_RUNTIME_DEFAULT_RPM", raising=False)
    note = live.preflight(1, live.load_cases(), None)["rate_limit"]
    assert note["configured_rpm"] == 15 and note["plan_requests_exceed_one_minute_of_rpm"] is True
    monkeypatch.setenv("GEMINI_RUNTIME_DEFAULT_RPM", "60")
    assert live.preflight(1, live.load_cases(), None)["rate_limit"][
        "plan_requests_exceed_one_minute_of_rpm"] is False
    assert live.preflight(1, live.load_cases(), None, ["P3-C02"])["plan"]["requests"] <= 6


# ---- pre-live checks: cumulative cap, pricing by model, database limits, review queue, PASS rules ----

def test_no_cumulative_cap_is_claimed_and_each_run_is_capped_on_its_own(monkeypatch):
    assert not hasattr(live, "SESSION_CEILING_REQUESTS")
    monkeypatch.setattr("sys.argv", ["phase3_live", "--tier", "1", "--max-requests", "41"])
    with pytest.raises(SystemExit):
        live.main()                                   # above the per-run ceiling of 40
    assert live.caps_for(live.select_cases(live.load_cases(), 1), 1, requested=10**6).max_requests <= 40


def test_a_model_without_a_price_is_refused_not_priced_like_another_model(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="model_not_priced"):
        live.require_priced({**live.DEFAULT_MODELS, "reasoning": "gemini-9-unpriced"})
    ledger = Ledger(BIG, models={**live.DEFAULT_MODELS, "reasoning": "gemini-9-unpriced"})
    with pytest.raises(LiveStop):
        ledger.reserve("risk_selection_generation")
    assert ledger.stop_reason == "model_not_priced" and ledger.requests == 0
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    monkeypatch.setenv("GEMINI_LEGAL_QUERY_MODEL", "gemini-9-unpriced")
    monkeypatch.setenv("GEMINI_LEGAL_REASONING_MODEL", "gemini-9-unpriced")
    out = tmp_path / "private"
    with pytest.raises(ValueError, match="model_not_priced"):
        live.execute_live(1, live.load_cases(), out, None, None)
    assert not out.exists()                            # refused before any file or request
    assert live.model_status(1)["status"] == "BLOCKED_UNPRICED"


def test_forecast_uses_the_prices_of_the_models_in_use():
    flash = live.plan_tier(live.select_cases(live.load_cases(), 1), 1)
    assert flash["cost_usd"] > 0
    assert live.PRICES["gemini-3.5-flash-lite"].input_usd_per_million_tokens == 0.30
    assert live.PRICES["gemini-3.5-flash-lite"].output_usd_per_million_tokens == 2.50
    assert live.PRICES["gemini-embedding-2"].input_usd_per_million_tokens == 0.20
    op = "risk_selection_generation"
    tokens_in, tokens_out, role = live.FORECAST[op]
    assert live._cost(tokens_in, tokens_out, role, live.DEFAULT_MODELS) == pytest.approx(
        (2048 * 0.30 + 1024 * 2.50) / 1e6)


def test_observed_cost_estimate_is_reported_next_to_the_reserved_worst_case():
    ledger = Ledger(BIG)
    live.run_session(cases("P3-C02"), tier=1, pipeline=pipeline_for(FakeGemini(), ledger), ledger=ledger)
    summary = ledger.summary()
    assert 0 < summary["cost_usd_observed_estimate"] <= summary["cost_usd_worst_case_reserved"]
    assert summary["pricing_status"].startswith("OWNER_CONFIRMED")
    assert summary["models"] == live.DEFAULT_MODELS


def test_tier2_database_limits_are_explicit_and_enforced_by_method_count():
    chosen = live.select_cases(live.load_cases(), 2)
    plan = live.database_plan(chosen)
    assert plan["method_call_cap"] == 7 and plan["writes"] == 0 and plan["rpc_retries"] == 0
    assert plan["request_timeout_seconds"] == live.DB_TIMEOUT_SECONDS == 15
    assert live.preflight(2, live.load_cases(), None)["database"]["method_call_cap"] == 7
    inner_calls, exceeded = [], []

    class Inner:
        def search(self, request):
            inner_calls.append("search")
            return []

    proxy = live.ReadOnlyRepository(Inner(), max_calls=2, on_exceeded=lambda: exceeded.append(1))
    proxy.search(None)
    proxy.search(None)
    with pytest.raises(LiveStop, match="database_call_cap"):
        proxy.search(None)
    assert inner_calls == ["search", "search"] and exceeded == [1]


def test_runner_supabase_client_uses_a_short_timeout(monkeypatch):
    seen = {}
    monkeypatch.setattr("supabase.create_client", lambda url, key, options=None: seen.update(
        url=url, options=options) or "client")
    assert live.make_supabase_client("https://example.invalid", "key") == "client"
    assert seen["options"].postgrest_client_timeout == 15


def test_controls_report_how_many_risks_gemini_selected_without_judging_them():
    ledger = Ledger(BIG)
    run = live.run_session(cases("P3-C02", "P3-C04"), tier=1, ledger=ledger,
                           pipeline=pipeline_for(FakeGemini(flag_controls=True), ledger))
    queue = {entry["case"]: entry for entry in run["human_review_queue"]}
    assert set(queue) == {"P3-C02", "P3-C04"}
    assert queue["P3-C02"]["ai_risks"] == 1 and queue["P3-C04"]["ai_risks"] == 1
    assert queue["P3-C04"]["ai_risk_types"] == ["termination/termination_exit"]
    assert all(e["review"] == "PENDING_HUMAN_REVIEW" and "NOT inferred" in e["note"]
               for e in queue.values())
    assert run["verdict"] == "CONTROLS_ONLY"           # neither a pass nor a failure from counts alone
    quiet = live.run_session(cases("P3-C02"), tier=1, ledger=Ledger(BIG),
                             pipeline=pipeline_for(FakeGemini(), Ledger(BIG)))
    assert quiet["human_review_queue"][0]["ai_risks"] == 0


def test_tier1_controls_alone_are_not_a_pass():
    ledger = Ledger(BIG)
    run = live.run_session(cases("P3-C02"), tier=1, pipeline=pipeline_for(FakeGemini(), ledger),
                           ledger=ledger)
    assert run["cases"][0]["status"] == GEMINI_VERIFIED and run["verdict"] == "CONTROLS_ONLY"


def test_pass_is_refused_without_gemini_selection_context_in_selection_or_invariants():
    ok = {"invariants_ok": True, "contract_only_ok": None, "ai_risks": 1, "expects_min_ai_risks": 1,
          "contexts_retrieved": 0, "retrieval_mode": "empty", "case": "x", "status": GEMINI_VERIFIED}
    assert live.tier_verdict(1, [ok])["verdict"] == "PASS"
    assert live.tier_verdict(1, [{**ok, "status": FALLBACK_ONLY}])["verdict"] == "FAIL"
    assert live.tier_verdict(1, [{**ok, "invariants_ok": False}])["verdict"] == "FAIL"
    live_ok = {**ok, "retrieval_mode": "live", "expects_min_ai_risks": 0, "contexts_retrieved": 1,
               "status": RETRIEVAL_VERIFIED}
    assert live.tier_verdict(2, [live_ok])["verdict"] == "PASS"
    assert live.tier_verdict(2, [{**live_ok, "invariants_ok": False}])["verdict"] == "FAIL"
    assert live.tier_verdict(2, [{**live_ok, "status": GEMINI_VERIFIED}])["verdict"] == "FAIL"
    no_gemini = {**live_ok, "status": FALLBACK_ONLY, "contexts_retrieved": 0}
    assert live.tier_verdict(2, [no_gemini])["verdict"] == "FAIL"     # not "PARTIAL": Gemini never took part


def test_tier2_retrieved_but_irrelevant_context_never_reaches_selection_and_does_not_pass():
    text = "Quy định về thuế sử dụng đất nông nghiệp và thời hạn nộp hồ sơ khai thuế."
    context = _context([_fragment(text=text, source_span={"block_index": 0, "start": 0,
                                                          "end": len(text)})])
    run, _ = run_tier2(FakeRetrieval([context]))
    live_case = run["cases"][1]
    assert live_case["contexts_retrieved"] >= 1 and live_case["references_passed_to_selection"] == 0
    assert live_case["status"] == GEMINI_VERIFIED                      # not RETRIEVAL_VERIFIED
    assert run["verdict"] == "FAIL" and "retrieved_context_never_reached_selection" in run["reasons"]


# ---- mixed models: Query 3.1 + Reasoning 3.5 + Embedding 2 ---------------------------------------

MIXED = {"query": "gemini-3.1-flash-lite", "reasoning": "gemini-3.5-flash-lite",
         "embedding": "gemini-embedding-2"}


def set_models(monkeypatch, query="gemini-3.1-flash-lite", reasoning="gemini-3.5-flash-lite"):
    for name in ("GEMINI_LEGAL_QUERY_MODEL", "GEMINI_LEGAL_REASONING_MODEL", "GEMINI_MODEL",
                 "GEMINI_EMBEDDING_MODEL"):
        monkeypatch.delenv(name, raising=False)
    if query:
        monkeypatch.setenv("GEMINI_LEGAL_QUERY_MODEL", query)
    if reasoning:
        monkeypatch.setenv("GEMINI_LEGAL_REASONING_MODEL", reasoning)


def expected_cost(chosen_cases, models):
    """Independent arithmetic for Tier 1: per clause 2 query + 2 selection requests."""
    q, r = live.PRICES[models["query"]], live.PRICES[models["reasoning"]]
    clauses = sum(len(c["clauses"]) for c in chosen_cases)
    per_clause = (2048 * q.input_usd_per_million_tokens
                  + (2048 * q.input_usd_per_million_tokens + 384 * q.output_usd_per_million_tokens)
                  + 2048 * r.input_usd_per_million_tokens
                  + (2048 * r.input_usd_per_million_tokens + 1024 * r.output_usd_per_million_tokens))
    return round(clauses * per_clause / 1e6, 6)


def test_prices_for_all_three_configured_models_are_present():
    assert live.PRICES["gemini-3.1-flash-lite"].input_usd_per_million_tokens == 0.25
    assert live.PRICES["gemini-3.1-flash-lite"].output_usd_per_million_tokens == 1.50
    assert live.PRICES["gemini-3.5-flash-lite"].input_usd_per_million_tokens == 0.30
    assert live.PRICES["gemini-3.5-flash-lite"].output_usd_per_million_tokens == 2.50
    live.require_priced(MIXED)


def test_preflight_uses_the_models_of_the_environment_not_the_defaults(monkeypatch):
    set_models(monkeypatch)
    out = live.preflight(1, live.load_cases(), None, ["P3-C01"])
    assert out["models"]["status"] == "READY" and out["models"]["models"] == MIXED
    assert out["cost_forecast"].startswith("READY")
    chosen = live.select_cases(live.load_cases(), 1, ["P3-C01"])
    assert out["plan"]["cost_usd"] == expected_cost(chosen, MIXED)
    assert out["plan"]["cost_usd"] < live.plan_tier(chosen, 1, live.DEFAULT_MODELS)["cost_usd"]
    assert out["caps"]["max_cost_usd"] == round(out["plan"]["cost_usd"] * 1.25 + 0.005, 6)
    assert out["plan"]["requests"] == out["caps"]["max_requests"] == 14      # requests unchanged


def test_preflight_forecast_matches_what_a_live_run_configures(monkeypatch, tmp_path):
    set_models(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    preflight = live.preflight(1, live.load_cases(), None, ["P3-C01"])
    seen = {}

    def fake_session(chosen, *, tier, pipeline, ledger, out_dir=None):
        seen.update(models=ledger.models, caps=ledger.caps,
                    pricing=set(pipeline.generator.inner.runtime.model_pricing))
        return {"verdict": "NOT_RUN", "reasons": [], "cases": [], "ledger": ledger.summary()}

    monkeypatch.setattr(live, "run_session", fake_session)
    live.execute_live(1, live.load_cases(), tmp_path / "private", None, None, ["P3-C01"])
    assert seen["models"] == MIXED == live.resolve_models(1)
    assert seen["caps"].max_cost_usd == preflight["caps"]["max_cost_usd"]
    assert seen["caps"].max_requests == preflight["caps"]["max_requests"]
    assert seen["pricing"] == set(MIXED.values())


def test_ledger_reserves_each_operation_at_the_price_of_its_own_model():
    ledger = Ledger(BIG, models=MIXED)
    pipeline = pipeline_for(FakeGemini(), ledger)
    live.run_session(cases("P3-C01"), tier=1, pipeline=pipeline, ledger=ledger)
    by_hand = sum(live._cost(*live.FORECAST[op], MIXED) for op in ledger.operations)
    assert ledger.reserved_cost == pytest.approx(by_hand)
    assert ledger.reserved_cost <= live.plan_tier(cases("P3-C01"), 1, MIXED)["cost_usd"] + 1e-6
    assert live._cost(2048, 384, "query", MIXED) < live._cost(2048, 384, "reasoning", MIXED)


def test_preflight_is_blocked_and_gives_no_cost_when_a_model_is_unset_or_unpriced(monkeypatch):
    set_models(monkeypatch, query="", reasoning="")
    unset = live.preflight(1, live.load_cases(), None, ["P3-C01"])
    assert unset["models"]["status"] == "BLOCKED_UNSET" and unset["models"]["unset_roles"] == [
        "query", "reasoning"]
    assert unset["plan"]["cost_usd"] is None and unset["caps"]["max_cost_usd"] is None
    assert unset["cost_forecast"].startswith("BLOCKED") and unset["plan"]["requests"] == 14
    set_models(monkeypatch, query="gemini-9-unpriced")
    unpriced = live.preflight(1, live.load_cases(), None, ["P3-C01"])
    assert unpriced["models"]["status"] == "BLOCKED_UNPRICED"
    assert unpriced["models"]["unpriced_models"] == ["gemini-9-unpriced"]
    assert unpriced["plan"]["cost_usd"] is None and unpriced["caps"]["max_cost_usd"] is None


def test_live_run_is_refused_when_the_models_are_not_ready(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    set_models(monkeypatch, query="gemini-9-unpriced")
    with pytest.raises(ValueError, match="model_not_priced"):
        live.execute_live(1, live.load_cases(), tmp_path / "private", None, None, ["P3-C01"])
    assert not (tmp_path / "private").exists()


# ---- Task 2-4: diagnostics, verification vs completeness, identifier handling end to end ---------

def unavailable(status=503):
    error = RuntimeError("provider text that must never be stored")
    error.status_code = status
    return error


def run_one(sdk, *ids, tier=1, retrieval=None, raw_dir=None, caps=BIG):
    ledger = Ledger(caps)
    pipeline = pipeline_for(sdk, ledger, retrieval=retrieval)
    if raw_dir is not None:
        pipeline.diagnostics.raw_dir = raw_dir
        raw_dir.mkdir(parents=True, exist_ok=False)
    return live.run_session(cases(*ids, tier=tier), tier=tier, pipeline=pipeline, ledger=ledger), ledger


def test_rejected_selection_items_are_counted_with_stable_codes_from_the_production_validator():
    run, _ = run_one(FakeGemini(bad_item=("đặt cọc", [])), "P3-C01")
    diag = run["cases"][0]["selection_diagnostics"]
    assert diag["items_rejected"] == 1 and diag["rejection_codes"] == {"quote_unmatched_or_ambiguous": 1}
    assert "AI_RISK_ITEM_REJECTED" in run["cases"][0]["review_flags"]       # same count as the report
    run, _ = run_one(FakeGemini(bad_item=("trừ trường hợp quy định tại khoản 3 Điều 8",
                                          ["giữ lại toàn bộ tiền đặt cọc"])), "P3-C01")
    assert run["cases"][0]["selection_diagnostics"]["rejection_codes"] == {"item_structure_invalid": 1}


def test_diagnostics_never_hold_text_keys_or_provider_errors():
    marker = "XYZ-QUERY-MARKER"
    sdk = FakeGemini(bad_item=("đặt cọc", []), query_queries=[f"Điều 3 {marker} quy định gì?"])
    run, _ = run_one(sdk, "P3-C01")
    dumped = json.dumps(run, ensure_ascii=False)
    assert marker not in dumped and KEY not in dumped and "đặt cọc" not in dumped
    assert "must never be stored" not in json.dumps(run_one(FakeGemini(query_error=unavailable()),
                                                            "P3-C03")[0], ensure_ascii=False)


def test_a_rejected_query_is_labelled_by_group_without_its_text():
    marker = "XYZ-QUERY-MARKER"
    run, _ = run_one(FakeGemini(query_queries=[f"Chủ nhà vào phòng khi nào? {marker}",
                                               f"Điều 3 {marker} quy định gì?"]), "P3-C03")
    case = run["cases"][0]
    call = case["query_diagnostics"]["calls"][0]
    assert (call["outcome"], call["category"], call["group"]) == (
        "error", "unverified_legal_identifier", "validator_rejection")
    assert case["query_diagnostics"]["responses"][0]["identifier_groups"] == ["article"]
    assert case["api_verification"]["query_generation"] == "FAILED"
    assert {c["code"] for c in case["caveats"]} >= {"query_generation_failed", "no_usable_queries"}
    assert marker not in json.dumps(run, ensure_ascii=False)


def test_a_provider_failure_is_told_apart_from_a_validator_rejection():
    run, _ = run_one(FakeGemini(query_error=unavailable(503)), "P3-C03")
    call = run["cases"][0]["query_diagnostics"]["calls"][0]
    assert (call["category"], call["group"]) == ("provider_unavailable", "provider_http")
    assert [e["http_status"] for e in run["telemetry"] if e["error_category"]] == [503]
    assert live.query_failure_group("unverified_legal_identifier") == "validator_rejection"
    assert live.query_failure_group("something_new") == "other"


def test_an_ordinary_legal_phrase_in_a_query_is_accepted_end_to_end():
    sdk = FakeGemini(query_queries=["Pháp luật quy định thế nào về việc chủ nhà vào phòng thuê?"])
    run, _ = run_one(sdk, "P3-C03")
    case = run["cases"][0]
    assert case["api_verification"]["query_generation"] == "VERIFIED"
    assert "query_generation_failed" not in {c["code"] for c in case["caveats"]}
    assert case["query_diagnostics"]["responses"][0]["identifier_groups"] == []


def test_raw_answers_are_kept_only_when_asked_and_only_in_the_given_directory(tmp_path):
    _, _ = run_one(FakeGemini(), "P3-C03")
    assert not list(tmp_path.iterdir())                                  # default: nothing written
    raw = tmp_path / "raw_synthetic"
    _, _ = run_one(FakeGemini(), "P3-C03", raw_dir=raw)
    files = sorted(path.name for path in raw.iterdir())
    assert any(name.endswith("_query.json") for name in files) and len(files) >= 2
    saved = json.loads((raw / files[0]).read_text(encoding="utf-8"))
    assert set(saved) == {"case", "kind", "finish_reasons", "response_text"} and KEY not in json.dumps(saved)


def test_cli_raw_capture_flag_is_off_by_default(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr("logging.disable", lambda _level: None)    # main() silences logging globally
    monkeypatch.setattr(live, "execute_live", lambda *a, **k: seen.setdefault("args", a) and {})
    base = ["phase3_live", "--tier", "1", "--out-dir", str(tmp_path), "--execute-live-authorized"]
    monkeypatch.setattr("sys.argv", base)
    live.main()
    assert seen["args"][-1] is False
    seen.clear()
    monkeypatch.setattr("sys.argv", [*base, "--capture-raw-synthetic"])
    live.main()
    assert seen["args"][-1] is True


def t1a_like_sdk():
    return FakeGemini(query_error=unavailable(503), bad_item=("đặt cọc", []))


def test_api_pass_is_kept_but_completeness_and_caveats_are_reported_separately():
    """The T1a shape: Gemini selection works, queries all failed, one item rejected."""
    run, _ = run_one(t1a_like_sdk(), "P3-C01")
    assert run["verdict"] == "PASS" and run["verdict_scope"] == "API_SMOKE_TEST_ONLY"
    assert run["ai_backend_readiness"] == "NOT_ASSESSED"
    assert run["api_verification"] == {"query_generation": "FAILED", "risk_selection": "VERIFIED"}
    assert run["screening_completeness"] == "INCOMPLETE" and run["retrieval_verification"] == "NOT_RUN"
    codes = {c["code"] for c in run["caveats"]}
    assert codes == {"query_generation_failed", "no_usable_queries", "screening_incomplete",
                     "risk_items_rejected"}
    assert all(c["case"] == "P3-C01" for c in run["caveats"])
    rejected = next(c for c in run["caveats"] if c["code"] == "risk_items_rejected")
    assert rejected["detail"] == {"items": 1, "codes": {"quote_unmatched_or_ambiguous": 1}}


def test_a_clean_run_has_no_caveats_and_is_complete():
    run, _ = run_one(FakeGemini(), "P3-C01", "P3-C02")
    assert run["api_verification"] == {"query_generation": "VERIFIED", "risk_selection": "VERIFIED"}
    assert run["screening_completeness"] == "COMPLETE" and run["caveats"] == []
    assert run["ai_backend_readiness"] == "NOT_ASSESSED"                # never declared ready here


def test_partial_states_when_only_some_calls_succeed():
    run, _ = run_one(FakeGemini(invalid_selection={1}), "P3-C03", "P3-C04")
    states = run["api_verification"]
    assert states["risk_selection"] == "PARTIAL" and run["verdict"] != "PASS"
    assert live._combine(["VERIFIED", "NOT_RUN"]) == "VERIFIED"
    assert live._combine(["FAILED", "NOT_RUN"]) == "FAILED"
    assert live._combine(["VERIFIED", "FAILED"]) == "PARTIAL"
    assert live._combine(["NOT_RUN"]) == "NOT_RUN" and live._combine([]) == "NOT_RUN"


def test_tier2_with_no_usable_query_is_not_verified_and_never_retrieves():
    retrieval = FakeRetrieval([deposit_context()])
    run, _ = run_one(FakeGemini(query_error=unavailable(503)), "P3-C03", "P3-C05", tier=2,
                     retrieval=retrieval)
    live_case = run["cases"][1]
    assert retrieval.queries == []                                      # nothing to retrieve with
    assert live_case["retrieval_verification"] == "NOT_RUN" and live_case["status"] == GEMINI_VERIFIED
    assert run["retrieval_verification"] == "NOT_RUN"
    assert run["verdict"] == "INCONCLUSIVE" and run["reasons"] == [
        "no_usable_queries_for_live_retrieval"]
    assert "no_usable_queries" in {c["code"] for c in live_case["caveats"]}


def test_tier2_verified_needs_a_usable_query_and_a_real_context_in_selection():
    run, _ = run_one(FakeGemini(), "P3-C03", "P3-C05", tier=2,
                     retrieval=FakeRetrieval([deposit_context()]))
    live_case = run["cases"][1]
    assert live_case["retrieval_verification"] == "VERIFIED" and run["retrieval_verification"] == "VERIFIED"
    assert live_case["api_verification"]["query_generation"] == "VERIFIED"
    assert live_case["references_passed_to_selection"] >= 1 and run["verdict"] == "PASS"
    text = "Quy định về thuế sử dụng đất nông nghiệp và thời hạn nộp hồ sơ khai thuế."
    irrelevant = _context([_fragment(text=text, source_span={"block_index": 0, "start": 0,
                                                             "end": len(text)})])
    run, _ = run_one(FakeGemini(), "P3-C03", "P3-C05", tier=2, retrieval=FakeRetrieval([irrelevant]))
    assert run["cases"][1]["retrieval_verification"] == "PARTIAL" and run["verdict"] == "FAIL"


def test_a_retrieval_claim_without_a_usable_query_is_refused_by_the_verdict():
    claim = {"invariants_ok": True, "contract_only_ok": None, "ai_risks": 0, "expects_min_ai_risks": 0,
             "contexts_retrieved": 1, "retrieval_mode": "live", "case": "x", "status": RETRIEVAL_VERIFIED,
             "retrieval_verification": "VERIFIED",
             "api_verification": {"query_generation": "FAILED", "risk_selection": "VERIFIED"}}
    assert live.tier_verdict(2, [claim])["verdict"] == "FAIL"
    good = {**claim, "api_verification": {"query_generation": "VERIFIED", "risk_selection": "VERIFIED"}}
    assert live.tier_verdict(2, [good])["verdict"] == "PASS"
    assert live.tier_verdict(2, [{**good, "retrieval_verification": "PARTIAL"}])["verdict"] == "FAIL"


# ---- SDK client lifetime: run 2 failed because only client.models was kept (offline, no request) ---

def _httpx_closed(models) -> bool:
    return models._api_client._httpx_client.is_closed


def test_sdk_closes_its_connection_when_only_models_is_kept():
    """Documents the root cause: genai.Client.__del__ closes the HTTP client that .models uses."""
    import gc

    from google import genai

    models = genai.Client(vertexai=False, api_key="offline-placeholder").models
    gc.collect()
    assert _httpx_closed(models)


def test_runner_keeps_the_sdk_client_alive_for_the_whole_run():
    import gc

    ledger = Ledger(BIG)
    pipeline = live.build_pipeline(
        ledger, live.build_runtime(ledger, base=ROOMY, sleeper=lambda _s: None),
        query_settings=GeminiLegalQuerySettings(api_key=KEY, model="gemini-3.1-flash-lite",
                                                max_attempts=1),
        reasoning_settings=GeminiReasoningSettings(api_key=KEY, model="gemini-3.5-flash-lite"))
    gc.collect()
    query = pipeline.generator.inner.client.models
    reasoning = pipeline.reasoner.inner.client.models
    assert not _httpx_closed(query._inner) and not _httpx_closed(reasoning._inner)


def test_runner_sdk_options_are_the_ones_the_providers_build_themselves():
    for settings, provider in (
            (GeminiLegalQuerySettings(api_key=KEY, model="gemini-3.1-flash-lite", max_attempts=1),
             live.GeminiLegalQueryGenerator),
            (GeminiReasoningSettings(api_key=KEY, model="gemini-3.5-flash-lite"),
             live.GeminiLegalReasoner)):
        ours = live._google_client(settings.api_key, settings.timeout_ms)._api_client._http_options
        theirs = provider(settings, runtime=ROOMY)._client()._api_client._http_options
        assert (ours.api_version, ours.timeout, ours.retry_options) == (
            theirs.api_version, theirs.timeout, theirs.retry_options)


def test_inspecting_wrapper_forwards_unchanged_and_never_alters_the_outcome():
    sent, response, error = [], SimpleNamespace(text="{not json"), RuntimeError("boom")

    class Inner:
        def count_tokens(self, **kwargs):
            sent.append(("count", kwargs))
            return "counted"

        def generate_content(self, **kwargs):
            sent.append(("generate", kwargs))
            if kwargs.get("fail"):
                raise error
            return response

    wrapper = live.InspectingModels(Inner(), live.Diagnostics(), "query")
    kwargs = {"model": "m", "contents": "c", "config": object()}
    assert wrapper.count_tokens(**kwargs) == "counted"
    assert wrapper.generate_content(**kwargs) is response        # unparseable answer: still returned
    assert sent == [("count", kwargs), ("generate", kwargs)]
    with pytest.raises(RuntimeError) as raised:
        wrapper.generate_content(fail=True)
    assert raised.value is error                                  # the same exception object


# ---- Tier 2 path: which generated queries reach retrieve(), and what then reaches selection -----------

BLOCKED_Q = "Khoản bồi thường thiệt hại nào được trừ vào tiền đặt cọc khi kết thúc hợp đồng?"
GOOD_Q1 = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc trong trường hợp nào?"
GOOD_Q2 = "Tiền đặt cọc có được hoàn trả đầy đủ khi hợp đồng kết thúc không?"


def test_c05_one_eligible_query_reaches_retrieve_and_its_context_reaches_selection():
    """Gemini suggests only 'deposit': the query that also names compensation is stopped by the source
    gate; of the two eligible ones the cap sends exactly one; its context reaches Risk Selection."""
    retrieval = FakeRetrieval([deposit_context()])
    sdk = FakeGemini(query_issues=["deposit"], query_queries=[BLOCKED_Q, GOOD_Q1, GOOD_Q2])
    run, _ = run_one(sdk, "P3-C05", tier=2, retrieval=retrieval)
    case = run["cases"][0]
    assert retrieval.queries == [GOOD_Q1]                       # retrieve() saw one query, the first eligible
    assert case["query_gate"]["generated"] == 3
    assert case["query_gate"]["attempt_outcomes"] == {
        "accepted_reference": 1, "budget_blocked": 1, "source_blocked": 1}
    assert case["contexts_retrieved"] >= 1 and case["references_passed_to_selection"] >= 1
    assert case["status"] == RETRIEVAL_VERIFIED and case["retrieval_verification"] == "VERIFIED"
    assert case["validated_references"] >= 1 and case["invariants_ok"]


def test_the_retrieval_cap_skips_eligible_queries_and_says_so():
    retrieval = FakeRetrieval([deposit_context()])
    sdk = FakeGemini(query_issues=["deposit"], query_queries=[GOOD_Q1, GOOD_Q2, BLOCKED_Q])
    run, _ = run_one(sdk, "P3-C05", tier=2, retrieval=retrieval)
    case = run["cases"][0]
    assert retrieval.queries == [GOOD_Q1]                       # GOOD_Q2 was eligible but not sent
    assert case["query_gate"]["attempt_outcomes"]["budget_blocked"] == 1
    assert "MVP_RETRIEVAL_QUERY_CAP_PARTIAL" in case["review_flags"]


def test_when_every_query_is_stopped_by_the_source_gate_nothing_is_retrieved():
    retrieval = FakeRetrieval([deposit_context()])
    sdk = FakeGemini(query_issues=["deposit"], query_queries=[BLOCKED_Q] * 1 + [
        "Khoản bồi thường thiệt hại do bên thuê gây ra được tính thế nào?",
        "Bồi thường thiệt hại khi trả phòng được xác định ra sao?"])
    run, _ = run_one(sdk, "P3-C05", tier=2, retrieval=retrieval)
    case = run["cases"][0]
    assert retrieval.queries == [] and case["query_gate"]["retrieval_attempts"] == 0
    assert case["retrieval_verification"] == "NOT_RUN"
    assert "queries_blocked_before_retrieval" in {c["code"] for c in case["caveats"]}
    assert run["verdict"] == "INCONCLUSIVE"


def test_gate_matches_the_t1a_run3_shape_for_a_clause_with_two_suggested_topics():
    """T1a run 3: 3 queries/clause; one names a topic the clause does not ground -> source_blocked,
    one eligible query is sent, the other eligible one is budget_blocked (cap 1)."""
    sdk = FakeGemini(query_issues=["deposit", "termination"], query_queries=[
        "Việc giữ tiền đặt cọc có tuân thủ quy định về bồi thường thiệt hại không?",
        "Các trường hợp nào được hoàn trả tiền đặt cọc khi chấm dứt hợp đồng trước hạn?",
        "Điều kiện nào cho phép chấm dứt hợp đồng trước hạn mà không mất tiền đặt cọc?"])
    run, _ = run_one(sdk, "P3-C01")
    first = run["cases"][0]["query_gate"]["attempt_outcomes"]
    assert all(first.get(outcome, 0) >= 1 for outcome in ("source_blocked", "budget_blocked", "abstain"))
    assert first["abstain"] <= 3                                # at most one query per clause is sent


# ---- Tier 2 plumbing through execute_live with fakes only (no network) ---------------------------

class FakeSupabase:
    ALLOWED_RPC = {"legal_rag_storage_info", "legal_rag_search", "legal_rag_lexical_search",
                   "legal_rag_exact_lookup"}

    def __init__(self, namespace_payload):
        self.rpc_names, self.table_names, self.payload = [], [], namespace_payload

    def rpc(self, name, params):
        self.rpc_names.append(name)
        data = {"legal_rag_storage_info": {"storage_version": "legal-rag-storage-v1"}}.get(name, [])
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=data))

    def table(self, name):
        self.table_names.append(name)
        rows = [{"namespace_id": self.payload["namespace_id"], "payload": self.payload}]
        chain = SimpleNamespace(data=rows)
        chain.select = chain.eq = chain.in_ = lambda *a, **k: chain
        chain.execute = lambda: SimpleNamespace(data=rows)
        return chain


def test_tier2_runs_end_to_end_through_execute_live_with_read_only_budgeted_database_access(
        monkeypatch, tmp_path):
    path, namespace = _manifest(tmp_path, monkeypatch)
    set_models(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    monkeypatch.setenv("GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED", "true")
    monkeypatch.setattr("app.core.config.get_supabase_settings", lambda: SimpleNamespace(
        url=f"https://{live.EXPECTED_HOST}", service_role_key="fake-service-key"))
    supabase = FakeSupabase({"namespace_id": namespace.namespace_id,
                             **namespace.model_dump(mode="json")})
    sdk = FakeGemini(query_issues=["deposit"], query_queries=[GOOD_Q1, GOOD_Q2, BLOCKED_Q])

    class EmbeddingModels:
        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=20)

        def embed_content(self, **_kwargs):
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.5] * 768)],
                                   usage_metadata=SimpleNamespace(prompt_token_count=20))

    real_provider = live.GeminiEmbeddingProvider
    monkeypatch.setattr(live, "GeminiEmbeddingProvider", lambda settings, runtime, on_request: real_provider(
        settings, client=SimpleNamespace(models=EmbeddingModels()), runtime=runtime,
        on_request=on_request))
    monkeypatch.setattr(live, "make_supabase_client", lambda url, key: supabase)
    monkeypatch.setattr(live, "_google_client", lambda key, timeout_ms: SimpleNamespace(models=sdk))
    monkeypatch.setattr(live, "build_runtime", lambda ledger, **k: live.GeminiRuntime(
        default_limit=ROOMY.default_limit, event_sink=ledger.observe, max_concurrency=1,
        model_pricing={m: live.PRICES[m] for m in set(ledger.models.values())}))

    summary = live.execute_live(2, live.load_cases(), tmp_path / "private", path, None, ["P3-C05"])
    result = json.loads((next((tmp_path / "private").iterdir()) / "result.json").read_text(encoding="utf-8"))
    plan = live.database_plan(live.select_cases(live.load_cases(), 2, ["P3-C05"]))
    assert supabase.rpc_names[0] == "legal_rag_storage_info"            # read-only preflight first
    assert set(supabase.rpc_names) <= FakeSupabase.ALLOWED_RPC          # no write RPC was ever named
    assert supabase.table_names.count("legal_rag_namespaces") == 1      # the namespace-row SELECT
    assert result["database"]["writes"] == 0
    assert sum(result["database"]["repository_method_calls"].values()) <= plan["method_call_cap"] == 4 * 1 + 3
    assert result["ledger"]["requests_reserved"] <= result["ledger"]["requests_cap"]
    assert {"count_tokens", "embedding"} <= set(result["ledger"]["operations"])   # embedding is counted
    assert summary["retrieval_verification"] in ("PARTIAL", "NOT_RUN") and summary["verdict"] != "PASS"


# ---- Tier 2 pre-live gate: readiness from the offline checks, never from the manifest alone -----

FAKE_SERVICE_KEY = "FAKE-SERVICE-ROLE-KEY-VALUE"


def tier2_env(monkeypatch, *, live_flag="true", host=live.EXPECTED_HOST, service_key=FAKE_SERVICE_KEY,
              api_key=KEY):
    set_models(monkeypatch)
    for name, value in (("GEMINI_API_KEY", api_key), ("GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED", live_flag),
                        ("SUPABASE_SERVICE_ROLE_KEY", service_key),
                        ("SUPABASE_URL", f"https://{host}" if host else None)):
        if value:
            monkeypatch.setenv(name, value)
        else:
            monkeypatch.delenv(name, raising=False)
    for name in ("GEMINI_EMBEDDING_OUTPUT_DIMENSIONALITY", "GEMINI_EMBEDDING_MODEL_REVISION",
                 "GEMINI_EMBEDDING_INPUT_POLICY_VERSION", "GEMINI_EMBEDDING_MAX_INPUT_TOKENS"):
        monkeypatch.delenv(name, raising=False)


def test_tier2_ready_only_when_every_offline_check_passes_and_corpus_stays_unverified(
        monkeypatch, tmp_path):
    path, _ = _manifest(tmp_path, monkeypatch)
    tier2_env(monkeypatch)
    out = live.preflight(2, live.load_cases(), path)
    assert out["readiness"]["status"] == "READY_FOR_READ_ONLY_LIVE_ATTEMPT" and not out["readiness"]["blockers"]
    assert out["namespace"]["status"] == "MANIFEST_VERIFIED_OFFLINE"
    assert out["namespace"]["corpus_status"] == out["readiness"]["corpus_in_database"] == (
        "DATABASE_CORPUS_UNVERIFIED")                         # a matching manifest never says READY corpus
    assert out["live_requests_made"] == 0
    dumped = json.dumps(out)
    assert KEY not in dumped and FAKE_SERVICE_KEY not in dumped and "https://" not in dumped


@pytest.mark.parametrize(("change", "blocker"), [
    ({"live_flag": ""}, "GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED:not_true"),
    ({"live_flag": "false"}, "GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED:not_true"),
    ({"service_key": ""}, "SUPABASE_SERVICE_ROLE_KEY:missing"),
    ({"host": "other.supabase.co"}, "SUPABASE_URL:not_the_approved_development_host"),
    ({"host": ""}, "SUPABASE_URL:not_the_approved_development_host"),
    ({"api_key": ""}, "GEMINI_API_KEY:missing"),
])
def test_tier2_is_blocked_by_each_missing_or_wrong_credential_setting(monkeypatch, tmp_path, change, blocker):
    path, _ = _manifest(tmp_path, monkeypatch)
    tier2_env(monkeypatch, **change)
    readiness = live.preflight(2, live.load_cases(), path)["readiness"]
    assert readiness["status"] == "BLOCKED" and blocker in readiness["blockers"]


def test_tier2_is_blocked_when_the_environment_embedding_configuration_differs_from_the_namespace(
        monkeypatch, tmp_path):
    """The code defaults match the namespace; the environment may not. A live run reads the environment."""
    path, _ = _manifest(tmp_path, monkeypatch)
    tier2_env(monkeypatch)
    monkeypatch.setenv("GEMINI_EMBEDDING_INPUT_POLICY_VERSION", "some-other-policy")
    out = live.preflight(2, live.load_cases(), path)
    assert out["namespace"]["status"] == "BLOCKED"
    assert "embedding_namespace_configuration_mismatch" in out["namespace"]["reason"]
    assert out["readiness"]["status"] == "BLOCKED"


def test_tier2_is_blocked_without_a_verifiable_manifest(monkeypatch, tmp_path):
    tier2_env(monkeypatch)
    assert live.preflight(2, live.load_cases(), None)["readiness"]["status"] == "BLOCKED"
    path, _ = _manifest(tmp_path, monkeypatch, host="other.supabase.co")
    assert live.preflight(2, live.load_cases(), path)["readiness"]["status"] == "BLOCKED"


def test_query_naming_both_grounded_topics_passes_the_source_gate_for_c05(monkeypatch):
    """C05's clause grounds both deposit and compensation, so a query naming both reaches retrieve()
    when Gemini suggests both topics (the T1a case where it suggested only one is the blocked one)."""
    retrieval = FakeRetrieval([deposit_context()])
    sdk = FakeGemini(query_issues=["deposit", "compensation"], query_queries=[BLOCKED_Q, GOOD_Q1, GOOD_Q2])
    run, _ = run_one(sdk, "P3-C05", tier=2, retrieval=retrieval)
    case = run["cases"][0]
    assert retrieval.queries == [BLOCKED_Q]                    # now eligible, and first
    assert case["query_gate"]["attempt_outcomes"].get("source_blocked", 0) == 0


# ---- Tier 2 run 1 (INCONCLUSIVE): reporting bug and the query-model switch -------------------------

def test_query_gate_reports_a_count_of_attempts_in_every_mode():
    """Found in the Tier 2 artifact: the error-mode control reported `false` (a boolean shadowed the count)."""
    for mode_case, kwargs in (("P3-C03", {}), ("P3-C01", {})):
        run, _ = run_one(FakeGemini(**kwargs), mode_case, tier=2 if mode_case == "P3-C03" else 1)
        attempts = run["cases"][0]["query_gate"]["retrieval_attempts"]
        assert type(attempts) is int                       # a boolean here was the bug
        assert mode_case != "P3-C01" or attempts >= 1       # the Tier 1 control did call retrieve()


class RecordingQueryModels:
    """Captures the request configuration the real Query Generator builds for a model."""

    def __init__(self):
        self.configs = []

    def count_tokens(self, **_kwargs):
        return SimpleNamespace(total_tokens=100)

    def generate_content(self, **kwargs):
        self.configs.append(kwargs["config"])
        return SimpleNamespace(
            text=json.dumps({"status": "ready", "legal_issues": ["deposit"], "queries": [GOOD_Q1]},
                            ensure_ascii=False),
            usage_metadata=SimpleNamespace(prompt_token_count=100, candidates_token_count=30))


def _query_request_config(model):
    models = RecordingQueryModels()
    generator = live.GeminiLegalQueryGenerator(
        GeminiLegalQuerySettings(api_key=KEY, model=model, max_attempts=1),
        client=SimpleNamespace(models=models), runtime=ROOMY)
    clause = live.extract_contract_clauses(live.build_extraction(cases("P3-C05", tier=2)[0]))[0]
    assert generator.generate(clause).status == "ready"
    return models.configs[0]


def test_query_generator_sends_the_same_request_for_the_35_model_except_the_temperature():
    old, new = _query_request_config("gemini-3.1-flash-lite"), _query_request_config("gemini-3.5-flash-lite")
    for field in ("response_mime_type", "response_json_schema", "max_output_tokens"):
        assert getattr(new, field) == getattr(old, field)
    assert (old.max_output_tokens, new.max_output_tokens) == (384, 384)
    assert new.response_mime_type == "application/json"
    assert old.temperature == 0 and new.temperature is None     # the code already special-cases 3.5


def test_switching_only_the_query_model_updates_the_forecast_and_the_live_ledger(monkeypatch):
    chosen = cases("P3-C05", tier=2)
    mixed, both35 = MIXED, {**MIXED, "query": "gemini-3.5-flash-lite"}
    set_models(monkeypatch, query="gemini-3.5-flash-lite")
    out = live.preflight(1, live.load_cases(), None, ["P3-C01"])
    assert out["models"]["status"] == "READY" and out["models"]["models"]["query"] == "gemini-3.5-flash-lite"
    assert out["plan"]["cost_usd"] == live.plan_tier(cases("P3-C01"), 1, both35)["cost_usd"]
    assert live.plan_tier(chosen, 2, both35)["requests"] == live.plan_tier(chosen, 2, mixed)["requests"]
    assert live.plan_tier(chosen, 2, both35)["cost_usd"] > live.plan_tier(chosen, 2, mixed)["cost_usd"]
    ledger = Ledger(BIG, models=both35)
    live.run_session(cases("P3-C01"), tier=1, pipeline=pipeline_for(FakeGemini(), ledger), ledger=ledger)
    assert ledger.reserved_cost == pytest.approx(sum(live._cost(*live.FORECAST[op], both35)
                                                     for op in ledger.operations))
    assert set(live.build_runtime(ledger, base=ROOMY).model_pricing) == {
        "gemini-3.5-flash-lite", "gemini-embedding-2"}
