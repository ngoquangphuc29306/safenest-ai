"""Offline checks of the owner-run real-AI E2E tool: no Docker, no Supabase, no Gemini, no key."""

import io
import json

import pytest
from PIL import Image

from scripts import mvp_real_ai_e2e as tool


def test_font_resolution_is_cross_platform_and_checks_vietnamese_coverage(tmp_path, monkeypatch):
    found = tool.resolve_font()  # Windows (Arial) or Linux/macOS (DejaVu, Liberation, ...): any host that can run the suite
    assert found.is_file() and tool.covers_vietnamese(found)
    monkeypatch.setenv(tool.FONT_ENV, str(found))
    assert tool.resolve_font() == found
    monkeypatch.setenv(tool.FONT_ENV, str(tmp_path / "missing.ttf"))  # an explicit override is never silently replaced
    with pytest.raises(tool.E2EError, match="vietnamese_font_missing"):
        tool.resolve_font()
    monkeypatch.delenv(tool.FONT_ENV)
    monkeypatch.setattr(tool, "FONT_CANDIDATES", (str(tmp_path / "nope.ttf"),))
    with pytest.raises(tool.E2EError, match="vietnamese_font_missing"):
        tool.resolve_font()


def test_a_font_without_vietnamese_glyphs_is_refused(tmp_path, monkeypatch):
    # Pillow's built-in bitmap fallback has no Vietnamese diacritics: it must never be used to render a contract for OCR.
    assert not tool.covers_vietnamese(None)
    monkeypatch.setenv(tool.FONT_ENV, str(tmp_path))  # a directory, not a font file
    with pytest.raises(tool.E2EError, match="vietnamese_font_missing"):
        tool.resolve_font()


def test_every_synthetic_contract_has_article_headings_and_fits_one_page():
    for articles in (a for _, a in tool.CASES.values()):
        assert all(title.startswith("Điều ") for title, _ in articles)
        image = Image.open(io.BytesIO(tool.render_contract(articles)))
        assert image.format == "PNG" and image.size == (1240, 1754)


def test_live_mode_refuses_without_a_terminal_or_without_the_approval_flag(monkeypatch, capsys):
    monkeypatch.setattr(tool.sys.stdin, "isatty", lambda: False, raising=False)
    assert tool.main(["--live", "--cases", "A", "--approve-gemini-calls"]) == 2
    monkeypatch.setattr(tool.sys.stdin, "isatty", lambda: True, raising=False)
    assert tool.main(["--live", "--cases", "A"]) == 2
    assert tool.main(["--live", "--cases", "Z", "--approve-gemini-calls"]) == 2
    assert "Refused" in capsys.readouterr().out


def test_the_key_reaches_only_the_worker_environment_and_the_namespace_settings_are_pinned(tmp_path):
    app_env = {"SUPABASE_URL": "http://127.0.0.1:55321"}
    env = tool.live_environment(app_env, "KEY-VALUE", tmp_path / "m.json", {"TEMP": "t"})
    assert "GEMINI_API_KEY" not in app_env and env["GEMINI_API_KEY"] == "KEY-VALUE"
    assert env["REAL_LEGAL_RAG_AI_ENABLED"] == "true" and env["LEGAL_RAG_NAMESPACE_ID"] == tool.NAMESPACE_ID
    assert env["LEGAL_RAG_CORPUS_VERSION"] == env["REVIEW_CORPUS_VERSION"] == tool.CORPUS_LABEL
    assert env["GEMINI_OCR_MAX_ATTEMPTS"] == env["GEMINI_EMBEDDING_MAX_ATTEMPTS"] == "1" and env["REVIEW_MAX_ATTEMPTS"] == "1"
    assert int(env["REVIEW_LEASE_SECONDS"]) >= 2 * int(env["REVIEW_AI_TIMEOUT_SECONDS"]) + 60
    assert 1 <= int(env["SAFENEST_SCREENING_MAX_REQUESTS"]) <= 12


def test_the_worker_environment_validates_with_the_production_settings(tmp_path, monkeypatch):
    from scripts.h5b1a_cloud_http_gate import NAMESPACE_ID  # same pinned id as the Cloud gate tool

    assert tool.NAMESPACE_ID == NAMESPACE_ID
    from app.core.review_config import ReviewSettings

    env = tool.live_environment({}, "k", tmp_path / "m.json", {})
    for name in ("REVIEW_MAX_ATTEMPTS", "REVIEW_AI_TIMEOUT_SECONDS", "REVIEW_LEASE_SECONDS"):
        monkeypatch.setenv(name, env[name])
    monkeypatch.setenv("MVP_REVIEW_API_ENABLED", "true")
    monkeypatch.setenv("REVIEW_CORPUS_VERSION", env["REVIEW_CORPUS_VERSION"])
    for scope in ("IP", "USER"):
        monkeypatch.setenv(f"REVIEW_{scope}_REQUESTS", "10")
        monkeypatch.setenv(f"REVIEW_{scope}_WINDOW_SECONDS", "60")
    assert ReviewSettings.from_env().lease_seconds == 1300


def test_legal_copy_blocks_are_extracted_in_order_and_other_tables_are_skipped(tmp_path):
    dump = tmp_path / "data.sql"
    lines = ["COPY public.profiles (id) FROM stdin;", "u1", "\\.", ""]
    for table in tool.LEGAL_TABLES:
        lines += [f"COPY public.{table} (a) FROM stdin;", "r1", "r2", "\\.", ""]
    dump.write_text("\n".join(lines), encoding="utf-8")
    out = tmp_path / "out.sql"
    counts = tool.extract_legal_copy_blocks(dump, out)
    text = out.read_text(encoding="utf-8")
    assert counts == dict.fromkeys(tool.LEGAL_TABLES, 2) and "profiles" not in text and "u1" not in text
    assert text.startswith("BEGIN;") and text.rstrip().endswith("COMMIT;")
    positions = [text.index(f"COPY public.{t} ") for t in tool.LEGAL_TABLES]
    assert positions == sorted(positions)


def test_a_dump_missing_a_legal_table_is_refused(tmp_path):
    dump = tmp_path / "data.sql"
    dump.write_text("COPY public.legal_rag_namespaces (a) FROM stdin;\nx\n\\.\n", encoding="utf-8")
    with pytest.raises(tool.E2EError):
        tool.extract_legal_copy_blocks(dump, tmp_path / "o.sql")


def test_the_summary_carries_counts_and_codes_only():
    body = {"status": "completed", "error_code": None, "report": {
        "input_quality": "acceptable", "overall_assessment": {"overall_risk_level": "medium", "limitations": ["x"]},
        "findings": [{"category": "deposit", "severity": "high", "title": "SECRET TITLE", "explanation": "SECRET TEXT",
                      "contract_quote": {"text": "SECRET QUOTE", "quote_status": "verified"}, "legal_references": [], "limitations": []}]}}
    text = json.dumps(tool.summarize_report(body))
    assert "SECRET" not in text and '"severity": "high"' in text and '"legal_references": 0' in text


def test_the_summary_lists_review_flag_codes_but_never_the_surrounding_text():
    body = {"status": "needs_attention", "error_code": None, "report": {
        "input_quality": "degraded", "overall_assessment": {"overall_risk_level": "undetermined", "limitations": [
            "1 điều khoản chưa được sàng lọc đầy đủ. Cờ kiểm tra của AI: AI_RISK_ITEM_REJECTED, ISSUE_ANCHOR_ONLY_IN_TITLE. SECRET CLAUSE TEXT"]},
        "findings": [{"category": "deposit", "severity": "informational", "contract_quote": {"text": "SECRET QUOTE", "quote_status": "uncertain"},
                      "legal_references": [], "limitations": ["Cờ kiểm tra của AI: QUERY_SOURCE_TOPIC_UNRESOLVED"]}]}}
    summary = tool.summarize_report(body)
    assert summary["limitation_codes"] == ["AI_RISK_ITEM_REJECTED", "ISSUE_ANCHOR_ONLY_IN_TITLE", "QUERY_SOURCE_TOPIC_UNRESOLVED"]
    assert "SECRET" not in json.dumps(summary)


def test_verify_coverage_tool_is_offered_without_any_key():
    from scripts import verify_coverage_v1_1 as verify

    args = verify.build_parser().parse_args(["--out", "x.json"])
    assert args.out == "x.json" and not hasattr(args, "approve_gemini_calls")


def test_coverage_summary_has_counts_and_codes_only():
    from scripts.verify_coverage_v1_1 import summarize_coverage

    report = {"schema_version": "1.1", "coverage": {"summary": {"risk_accepted": 3, "risk_rejected": 1, "no_risk_selected": 1,
                                                                 "not_screened": 0, "incomplete_clauses": 1, "ocr_uncertain_clauses": 0},
              "items": [{"article_number": 2, "outcome": "risk_rejected", "completion": "incomplete",
                         "incomplete_reasons": ["items_rejected"], "quote": {"text": "SECRET CONTRACT TEXT"}}]}}
    summary = summarize_coverage(report)
    assert summary["articles"] == {"2": ["risk_rejected", "incomplete", ["items_rejected"]]}
    assert "SECRET" not in json.dumps(summary)
    assert summarize_coverage({"schema_version": "1.0"}) == {"schema_version": "1.0"}
