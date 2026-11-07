"""MVP real-AI end-to-end on a NEW disposable local Supabase stack, with the REAL Legal RAG corpus restored from the verified backup.

    python -m scripts.mvp_real_ai_e2e --prepare
        NO Gemini, no credential. Builds the owned stack, applies backend migrations + Legal RAG storage (0015/0016), loads the corpus
        from the checksum-verified backup copy, verifies the corpus invariants, checks that the approved namespace matches the Gemini
        embedding settings, runs real Legal RAG retrieval with STORED vectors and traces every candidate to ValidatedEvidence / source-
        checked reference context (the citation root-cause probe), then tears the stack down.
    python -m scripts.mvp_real_ai_e2e --live --cases A[,B,C] --approve-gemini-calls [--out result.json]
        Owner-run, interactive terminal only. Prompts (hidden) for GEMINI_API_KEY, kept in memory and handed to the worker process only.
        Uploads synthetic contract images, creates a review, runs ``run_contract_worker --allow-real-ai`` ONCE per case, stops at the first
        failure. Every Gemini request is made by the real providers: OCR, query generation, risk screening, embeddings, legal reasoning.

Nothing here touches Supabase Cloud, safenest-db-local-test, h5b1_restore_pgdata or the original backup (read-only). Output files hold
counts/statuses only: no contract text, no corpus text, no vectors, no key.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from PIL import Image, ImageDraw, ImageFont

from scripts.local_mvp_stack import LocalMvpStack, LocalStackError

BACKUP = Path(r"E:\SafeNest-Backups\DevelopmentRAG\pre-H5B1")
NAMESPACE_ID = "57c0396bfaa7d59abff73e84b605d262ba443232fe4d582cd3b1176e1cdcfe22"
CORPUS_LABEL = "dev-legal-rag-local"  # review label == retrieval label (the parent refuses a mismatch); 1-50 characters
LEGAL_TABLES = ("legal_rag_namespaces", "legal_rag_documents", "legal_rag_contexts", "legal_rag_chunks",
                "legal_rag_embeddings", "legal_rag_ingestion_runs", "legal_rag_ingestion_items")
# One value set for BOTH processes: the API stamps max_attempts on the job at creation, the worker enforces the lease/timeout. Case A2 showed
# what happens when only the worker had REVIEW_MAX_ATTEMPTS=1: the job kept the API default of 3, a retryable OCR failure became retry_wait
# (review "queued") and every further worker invocation would have repeated the paid calls.
REVIEW_LIMITS = {"REVIEW_MAX_ATTEMPTS": "1", "REVIEW_AI_TIMEOUT_SECONDS": "600", "REVIEW_LEASE_SECONDS": "1300",
                 "REVIEW_CORPUS_VERSION": CORPUS_LABEL}
TERMINAL_REVIEW_STATUSES = ("completed", "needs_attention", "failed", "cancelled")
MODEL = "gemini-3.5-flash-lite"  # the model recorded by the previous live run (run_ai_engine_live_mvp.py); owner may override
PRICES_USD_PER_MILLION = {MODEL: (0.30, 2.50), "gemini-embedding-2": (0.20, 0.0)}
FONT_ENV = "SAFENEST_E2E_FONT"  # explicit override: a TrueType file with Vietnamese glyphs
FONT_CANDIDATES = (  # first one that exists AND covers Vietnamese wins: Windows, Debian/Ubuntu, Fedora, macOS
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
)
_VIETNAMESE_SAMPLE = "ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệ"

CASES = {
    "A": ("Normal rental contract", [
        ("Điều 1. Đối tượng", "Bên A cho Bên B thuê một phòng trọ tại địa chỉ ghi trong phụ lục để ở. Bên B chỉ dùng phòng để ở."),
        ("Điều 2. Thời hạn", "Thời hạn thuê là 12 tháng kể từ ngày ký. Hai bên có thể gia hạn bằng thỏa thuận bằng văn bản."),
        ("Điều 3. Giá thuê và thanh toán", "Giá thuê là 3.000.000 đồng mỗi tháng, trả vào ngày 5 hằng tháng. Bên A phát biên nhận khi nhận tiền."),
        ("Điều 4. Tiền đặt cọc", "Bên B đặt cọc 3.000.000 đồng. Khi kết thúc hợp đồng đúng hạn và phòng không hư hỏng, Bên A hoàn lại toàn bộ tiền cọc trong 7 ngày."),
        ("Điều 5. Chấm dứt", "Mỗi bên muốn chấm dứt hợp đồng trước hạn phải báo trước ít nhất 30 ngày bằng văn bản."),
    ]),
    "B": ("Risky deposit/termination contract", [
        ("Điều 1. Đối tượng", "Bên A cho Bên B thuê một phòng trọ để ở."),
        ("Điều 2. Tiền đặt cọc", "Bên B đặt cọc 12.000.000 đồng, tương đương bốn tháng tiền thuê. Bên A không hoàn lại tiền cọc trong bất kỳ trường hợp nào."),
        ("Điều 3. Tăng giá", "Bên A có quyền tăng giá thuê bất cứ lúc nào mà không cần báo trước cho Bên B."),
        ("Điều 4. Chấm dứt", "Bên A được đơn phương chấm dứt hợp đồng và lấy lại phòng bất cứ lúc nào, không cần báo trước và không bồi thường. Bên B tự ý rời đi phải trả phạt bằng sáu tháng tiền thuê."),
        ("Điều 5. Ra vào phòng", "Bên A được tự do vào phòng của Bên B vào mọi thời điểm, kể cả khi Bên B không có mặt."),
    ]),
    "C": ("Insufficient legal evidence", [
        ("Điều 1. Đối tượng", "Bên A cho Bên B thuê một phòng trọ để ở."),
        ("Điều 2. Chỗ để xe", "Bên B được để một xe máy tại khu vực sân sau; mỗi xe thêm tính phí 50.000 đồng mỗi tháng."),
        ("Điều 3. Mạng và tiện ích", "Bên A cung cấp mạng wifi chung; tốc độ và độ ổn định không được Bên A cam kết."),
        ("Điều 4. Thú cưng và khách", "Bên B không được nuôi thú cưng. Khách ở lại qua đêm phải được Bên A đồng ý trước."),
    ]),
}


class E2EError(RuntimeError):
    pass


# ---------------------------------------------------------------- corpus
def verify_backup() -> Path:
    data = BACKUP / "data.sql"
    sums = dict(reversed(line.split(maxsplit=1)) for line in (BACKUP / "SHA256SUMS.txt").read_text().splitlines() if line.strip())
    digest = hashlib.sha256()
    with data.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    if sums.get("data.sql", "").strip() != digest.hexdigest():
        raise E2EError("backup_checksum_mismatch")
    return data


def extract_legal_copy_blocks(data: Path, target: Path) -> dict[str, int]:
    """The COPY blocks of the seven Legal RAG tables, in dump order (already foreign-key safe), wrapped in one transaction."""
    counts: dict[str, int] = {}
    with data.open(encoding="utf-8", errors="strict") as source, target.open("w", encoding="utf-8", newline="\n") as out:
        out.write("BEGIN;\nSET LOCAL statement_timeout=0;\n")
        current = None
        for line in source:
            if current is None:
                match = re.match(r"COPY public\.(legal_rag_\w+) ", line)
                if match and match.group(1) in LEGAL_TABLES:
                    current = match.group(1)
                    counts[current] = 0
                    out.write(line)
            else:
                out.write(line)
                if line.rstrip("\n") == "\\.":
                    current = None
                else:
                    counts[current] += 1
        out.write("COMMIT;\n")
    if set(counts) != set(LEGAL_TABLES):
        raise E2EError("backup_missing_legal_tables")
    return counts


def psql_file(stack: LocalMvpStack, path: Path, timeout: int = 900) -> None:
    with path.open("rb") as handle:
        result = subprocess.run(
            ["docker", "--context", "desktop-linux", "exec", "-i", stack.db_container, "psql", "-X", "-q", "-U", "postgres",
             "--dbname", "postgres", "--set", "ON_ERROR_STOP=1", "--set", "VERBOSITY=sqlstate", "--file", "-"],
            stdin=handle, capture_output=True, env=stack.env, timeout=timeout)
    if result.returncode:
        match = re.search(rb"ERROR:\s+([0-9A-Z]{5})", result.stderr)
        raise E2EError("corpus_load_failed_sqlstate_" + (match.group(1).decode() if match else "unknown"))


def build_stack(stack: LocalMvpStack) -> dict:
    """Owned stack + backend schema + Legal RAG storage + the verified corpus. Returns the verified invariants."""
    from scripts.h5b1_compare_invariants import EXACT

    stack.start()
    stack.stage = "apply_migrations"
    stack.apply_migrations()
    stack.stage = "legal_rag_storage"
    migrations = Path(__file__).resolve().parents[1] / "migrations"
    for name in ("0015_legal_rag_storage.sql", "0016_legal_rag_lexical_search.sql"):
        stack.sql((migrations / name).read_text(encoding="utf-8"))
    stack.stage = "load_corpus"
    data = verify_backup()
    dump = stack.root / "legal_corpus.sql"
    loaded = extract_legal_copy_blocks(data, dump)
    psql_file(stack, dump)
    dump.unlink()
    stack.sql("ANALYZE;")
    sql = (migrations / "drafts/tests/h5b0_corpus_invariants_readonly.sql").read_text(encoding="utf-8")
    # The owned stack has no supabase_migrations ledger (that key is a Cloud-history check, not a corpus check).
    sql = re.sub(r"'migration_history',.*?supabase_migrations\.schema_migrations\)", "'migration_history', NULL", sql, flags=re.S)
    stack.stage = "verify_corpus"
    invariants = json.loads(stack.sql(sql).strip())
    corpus_keys = ("ns", "docs", "ctx", "chunks", "emb", "items", "runs", "bad_dim", "orphan_emb", "chunks_without_emb",
                   "namespace_ids", "emb_key_fp", "doc_fp", "run_fp", "legal_cols_fp")
    wrong = [key for key in corpus_keys if invariants.get(key) != EXACT[key]]
    if wrong:
        raise E2EError("corpus_invariant_mismatch_" + ",".join(wrong))
    return {"loaded_rows": loaded, "invariants_compared_exactly": list(corpus_keys)}


def write_manifest(stack: LocalMvpStack) -> Path:
    """The namespace metadata of the backed-up Cloud row, written as ``{"namespace": payload}`` and re-validated by the production
    loader (its hash must equal the pinned approved id and it must agree with the Gemini embedding settings)."""
    from scripts.h5b1a_cloud_http_gate import namespace_payload

    path = stack.root / "legal-namespace-manifest.json"
    path.write_text(json.dumps({"namespace": namespace_payload(BACKUP / "data.sql")}), encoding="utf-8")
    return path


# ---------------------------------------------------------------- offline citation / retrieval probe
def citation_probe(stack: LocalMvpStack, manifest: Path, url: str, service: str) -> dict:
    """Real retrieval over the restored corpus with STORED vectors (no Gemini), then the production eligibility chain."""
    from supabase import ClientOptions, create_client

    from app.core.config import GeminiEmbeddingSettings
    from app.integrations.ai.legal_rag_parent import (
        LegalRagRetrievalSettings,
        load_approved_namespace,
    )
    from app.repositories.legal_vectors import SupabaseLegalVectorRepository
    from app.services.legal_retrieval import (
        HybridRetrievalService,
        validate_expanded_evidence,
        validate_reference_context,
    )

    settings = GeminiEmbeddingSettings.from_env()
    namespace = load_approved_namespace(LegalRagRetrievalSettings(
        enabled=True, corpus_version=CORPUS_LABEL, namespace_id=NAMESPACE_ID, namespace_manifest=manifest), settings)
    client = create_client(url, service, options=ClientOptions(auto_refresh_token=False, persist_session=False,
                                                              postgrest_client_timeout=20))
    repository = SupabaseLegalVectorRepository(client, max_attempts=2)
    topics = {"deposit": "%đặt cọc%", "termination": "%đơn phương chấm dứt%", "rent_increase": "%giá thuê%"}
    report = {}
    for name, pattern in topics.items():
        raw = stack.sql("SELECT e.embedding::text FROM public.legal_rag_embeddings e JOIN public.legal_rag_chunks c "
                        "ON c.namespace_id=e.namespace_id AND c.chunk_id=e.chunk_id "
                        f"WHERE c.payload->'chunk'->>'source_text' ILIKE '{pattern}' ORDER BY c.chunk_id LIMIT 1;").strip()
        if not raw:
            report[name] = {"stored_vector_found": False}
            continue
        vector = json.loads(raw)

        class StoredVector:
            def __init__(self, vector=vector):
                self.settings = settings
                self._vector = vector

            def embed_query(self, query):
                return self._vector

        service_ = HybridRetrievalService(namespace, StoredVector(), repository)
        candidates = service_.retrieve(name.replace("_", " "), lexical_query=pattern.strip("%"))
        expanded = service_.expand(candidates)
        evidence = [validate_expanded_evidence(item) for item in expanded]
        references = [validate_reference_context(item) for item in expanded]
        blockers: dict[str, int] = {}
        for item in expanded:
            for code in item.blocked_reason_codes:
                blockers[code] = blockers.get(code, 0) + 1
        stored_blockers: dict[str, int] = {}
        for item in expanded:
            if item.activation_decision is not None:
                for code in item.activation_decision.citation_blocked_reason_codes:
                    key = re.sub(r"^CONTEXT_REVIEW:.*", "CONTEXT_REVIEW:*", code)
                    stored_blockers[key] = stored_blockers.get(key, 0) + 1
        clean = [(item, ev) for item, ev in zip(expanded, evidence, strict=True) if not item.blocked_reason_codes]
        report[name] = {
            "unblocked_after_expansion": len(clean),
            "unblocked_but_rejected_by_stored_flags": sum(ev is None for _, ev in clean),
            "unblocked_with_stored_requires_parent_expansion": sum(
                bool(item.activation_decision and item.activation_decision.requires_parent_expansion) for item, _ in clean),
            "candidates": len(candidates), "expanded": len(expanded),
            "validated_evidence": sum(item is not None for item in evidence),
            "source_checked_reference_contexts": sum(item is not None for item in references),
            "expansion_blockers": dict(sorted(blockers.items())),
            "stored_citation_blockers": dict(sorted(stored_blockers.items())),
        }
    return report


# ---------------------------------------------------------------- synthetic contract images
def covers_vietnamese(path: Path | None) -> bool:
    """True when the font has a real glyph for every sample character (a missing glyph renders as the same .notdef box)."""
    def glyph(font, char: str) -> bytes:
        canvas = Image.new("L", (64, 64), 0)
        ImageDraw.Draw(canvas).text((8, 8), char, fill=255, font=font)
        return canvas.tobytes()

    try:
        font = ImageFont.truetype(str(path), 28)
        missing = glyph(font, "￿")
        return all(glyph(font, char) != missing for char in _VIETNAMESE_SAMPLE)
    except (OSError, TypeError, ValueError):
        return False


def resolve_font() -> Path:
    """The font used to draw the synthetic contracts. Never falls back to Pillow's built-in font: it has no Vietnamese
    diacritics, and a contract drawn without them would be sent to the paid OCR as garbage."""
    override = os.environ.get(FONT_ENV)
    for candidate in ([override] if override else list(FONT_CANDIDATES)):  # an explicit override is never replaced silently
        path = Path(candidate)
        if path.is_file() and covers_vietnamese(path):
            return path
    raise E2EError("vietnamese_font_missing")


def render_contract(articles: list[tuple[str, str]]) -> bytes:
    import io

    font = resolve_font()
    heading, body = ImageFont.truetype(str(font), 34), ImageFont.truetype(str(font), 28)
    image = Image.new("RGB", (1240, 1754), "white")
    draw, y = ImageDraw.Draw(image), 80
    draw.text((80, y), "HỢP ĐỒNG THUÊ PHÒNG TRỌ (MẪU TỔNG HỢP)", fill="black", font=heading)
    y += 70
    for title, text in articles:
        draw.text((80, y), title, fill="black", font=heading)
        y += 50
        for line in textwrap.wrap(text, 62):
            draw.text((80, y), line, fill="black", font=body)
            y += 40
        y += 20
    if y > 1700:
        raise E2EError("contract_does_not_fit_one_page")
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def adapter_construction_check(manifest: Path) -> dict:
    """Builds the REAL adapter in-process with a placeholder key to prove the environment wiring (flags, namespace manifest, pinned id,
    embedding agreement, pickling to the isolated child). Construction performs no provider call and no database read."""
    import pickle

    from app.integrations.ai.real_legal_rag_adapter import create_real_legal_rag_adapter

    env = live_environment({}, "prepare-only-placeholder", manifest, {})
    saved = {name: os.environ.get(name) for name in env}
    os.environ.update(env)
    try:
        from app.core import config

        config.get_gemini_ocr_settings.cache_clear()
        adapter = create_real_legal_rag_adapter()
        payload = pickle.dumps(adapter)
        return {"constructed": True, "pickles_for_child": True, "candidate_attempts": adapter.candidate_attempts,
                "pickle_contains_placeholder_only": b"prepare-only-placeholder" in payload and b"AIza" not in payload}
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        from app.core import config

        config.get_gemini_ocr_settings.cache_clear()


def collect_diagnostics(text: str) -> list[dict]:
    """The worker's ``PIPELINE_DIAGNOSTIC {json}`` lines (class names, codes, code locations), re-sanitized; nothing else is kept."""
    from app.workers.failure_diagnostics import clean

    found = []
    for line in text.splitlines():
        match = re.search(r"PIPELINE_DIAGNOSTIC (\{.*\})\s*$", line)
        if not match:
            continue
        try:
            raw = json.loads(match.group(1))
        except ValueError:
            continue
        phase = raw.get("phase") if isinstance(raw, dict) else None
        found.append({"phase": phase if isinstance(phase, str) and re.fullmatch(r"[a-z_]{1,40}", phase) else "unknown",
                      "chain": clean(raw.get("chain") if isinstance(raw, dict) else None)})
    return found[:5]


def submit_case(http, articles, name: str) -> str:
    upload = http.post("/contracts", files={"file": (f"[DEMO]{name}.png", render_contract(articles), "application/octet-stream")})
    if upload.status_code != 201:
        raise E2EError(f"upload_http_{upload.status_code}")
    created = http.post(f"/contracts/{upload.json()['contract_id']}/reviews", json={}, headers={"Idempotency-Key": str(uuid4())})
    if created.status_code not in (200, 202):
        raise E2EError(f"review_create_http_{created.status_code}")
    return created.json()["review_id"]


def verify_provenance(http, stack: LocalMvpStack) -> dict:
    """Replays the live Case A failure WITHOUT Gemini against the real database rules (finish_review_job, 0014): the same review is
    produced by a stub whose candidate has (a) no ``llm_generation`` provenance, like the adapter before the fix, and (b) the
    ``llm_generation`` operation the real adapter now records. Content is the MOCK report; only the provenance differs."""
    import logging
    from contextlib import nullcontext

    from supabase import ClientOptions, create_client

    from app.core.review_config import ReviewSettings
    from app.integrations.ai.adapter import MockAIAdapter
    from app.integrations.ai.gemini_ocr import OcrProviderError
    from app.integrations.ai.provenance import operation
    from app.integrations.ai.real_legal_rag_adapter import candidate_provenance
    from app.integrations.supabase.contract_storage import ContractStorage
    from app.repositories.reviews import ReviewRepository
    from app.workers.bounded_ai import TransientAIError
    from app.workers.contracts import ContractWorker
    from app.workers.workspaces import recover_workspaces

    class Stub:
        candidate_attempts = 1

        def __init__(self, instrumented: bool, retryable_ocr_failure: bool = False):
            self.instrumented = instrumented
            self.retryable_ocr_failure = retryable_ocr_failure

        def analyze(self, context, *, regeneration=False):
            if self.retryable_ocr_failure:  # the mapping extraction_adapter applies to a retryable OCR provider error
                try:
                    raise OcrProviderError("provider_rate_limited", retryable=True)
                except OcrProviderError:
                    raise TransientAIError("OCR dependency unavailable") from None
            scope = (operation(candidate_provenance(MODEL).model_copy(update={"corpus_version": context.corpus_version}))
                     if self.instrumented else nullcontext())
            with scope:
                return MockAIAdapter()._analyze(context, regeneration=regeneration)

    class Collect(logging.Handler):
        def __init__(self):
            super().__init__(logging.WARNING)
            self.lines: list[str] = []

        def emit(self, record):
            self.lines.append(record.getMessage())

    client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"], options=ClientOptions(
        auto_refresh_token=False, persist_session=False, postgrest_client_timeout=10, storage_client_timeout=20))
    recover_workspaces(apply=True)
    out = {}
    scenarios = (("without_candidate_provenance", False, False, None), ("with_candidate_provenance", True, False, None),
                 ("retryable_ocr_failure_job_max_attempts_1", True, True, None),
                 ("retryable_ocr_failure_job_max_attempts_3", True, True, 3))
    for name, instrumented, retryable, job_max in scenarios:
        review_id = submit_case(http, CASES["A"][1], name)
        if job_max is not None:  # the job as created by an API whose REVIEW_MAX_ATTEMPTS was the default (the Case A2 condition)
            stack.sql(f"UPDATE public.review_jobs SET max_attempts={int(job_max)} WHERE review_id='{UUID(review_id)}';")
        collector = Collect()
        logging.getLogger("app.workers.contracts").addHandler(collector)
        try:
            ContractWorker(ReviewRepository(client), ContractStorage(client), Stub(instrumented, retryable), ReviewSettings.from_env(),
                           bounded=False).review_once()
        finally:
            logging.getLogger("app.workers.contracts").removeHandler(collector)
        body = http.get(f"/reviews/{review_id}").json()
        out[name] = {**{k: v for k, v in summarize_report(body).items() if k in ("status", "error_code", "input_quality", "overall_risk")},
                     "pipeline_diagnostics": collect_diagnostics(chr(10).join(collector.lines)),
                     "component_calls": component_calls(stack, review_id), "job": job_state(stack, review_id)}
        out[name].update(terminal_verdict(0, body.get("status"), out[name]["job"]))
    return out


def job_state(stack: LocalMvpStack, review_id: str) -> dict:
    """Queue state of the review's job: safe codes and counters only."""
    raw = stack.sql(
        "SELECT coalesce(jsonb_build_object('job_status', j.status, 'attempt_count', j.attempt_count, 'max_attempts', j.max_attempts, "
        "'last_error_code', j.last_error_code, 'retry_in_seconds', greatest(0, extract(epoch FROM (j.available_at - clock_timestamp()))::int)), "
        f"'{{}}'::jsonb)::text FROM public.review_jobs j WHERE j.review_id='{UUID(review_id)}';").strip()
    return json.loads(raw or "{}")


def terminal_verdict(worker_exit: int, review_status: str | None, job: dict) -> dict:
    """worker_exit==0 only means "the worker cycle ended": a retried review is still queued. Only these statuses are final."""
    final = review_status in TERMINAL_REVIEW_STATUSES
    accepted = review_status in ("completed", "needs_attention")
    row = {"terminal": final, "accepted_report": accepted and worker_exit == 0}
    if not final:
        row["non_terminal_reason"] = ("retry_wait: the job was released for another attempt" if job.get("job_status") == "retry_wait"
                                      else f"review_status_{review_status}")
    return row


# ---------------------------------------------------------------- live run
def live_environment(app_env: dict, key: str, manifest: Path, workspace_env: dict) -> dict:
    env = {**app_env, **workspace_env}
    env.update(
        AI_ADAPTER_FACTORY="app.integrations.ai.real_legal_rag_adapter:create_real_legal_rag_adapter",
        REAL_LEGAL_RAG_AI_ENABLED="true",
        LEGAL_RAG_RETRIEVAL_ENABLED="true", LEGAL_RAG_CORPUS_VERSION=CORPUS_LABEL, LEGAL_RAG_NAMESPACE_ID=NAMESPACE_ID,
        LEGAL_RAG_NAMESPACE_MANIFEST=str(manifest),
        **REVIEW_LIMITS,
        GEMINI_API_KEY=key, GEMINI_MODEL=MODEL, GEMINI_LEGAL_QUERY_MODEL=MODEL, GEMINI_LEGAL_REASONING_MODEL=MODEL,
        GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED="true", GEMINI_EMBEDDING_MAX_ATTEMPTS="1", GEMINI_OCR_MAX_ATTEMPTS="1",
        SAFENEST_SCREENING_MAX_REQUESTS="12",
        GEMINI_RUNTIME_MODEL_PRICING_JSON=json.dumps({m: {"input_usd_per_million_tokens": p[0], "output_usd_per_million_tokens": p[1]}
                                                      for m, p in PRICES_USD_PER_MILLION.items() if p[1]}),
    )
    return env


def component_calls(stack: LocalMvpStack, review_id: str) -> dict:
    rows = stack.sql(
        "SELECT coalesce(jsonb_object_agg(stage||'/'||provider, n), '{}'::jsonb)::text FROM (SELECT c.stage, c.metadata->>'provider' AS provider, "
        "count(*) AS n FROM public.review_component_calls c JOIN public.review_runs r ON r.id=c.run_id "
        f"JOIN public.review_jobs j ON j.id=r.job_id WHERE j.review_id='{UUID(review_id)}' GROUP BY 1,2) s;").strip()
    return json.loads(rows or "{}")


def summarize_report(body: dict) -> dict:
    report = body.get("report") or {}
    findings = report.get("findings") or []
    return {
        "status": body.get("status"), "error_code": body.get("error_code"), "input_quality": report.get("input_quality"),
        "overall_risk": (report.get("overall_assessment") or {}).get("overall_risk_level"),
        "overall_limitations": len((report.get("overall_assessment") or {}).get("limitations") or []),
        # The review-flag CODES the report prints inside its limitations (fixed enumerations such as AI_RISK_ITEM_REJECTED): they say
        # which screening problem occurred without exposing any contract or model text.
        "limitation_codes": sorted({code for line in [*((report.get("overall_assessment") or {}).get("limitations") or []),
                                                      *(x for f in findings for x in (f.get("limitations") or []))]
                                    for code in re.findall(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+){1,6}", line)}),
        "findings": [{"category": f.get("category"), "severity": f.get("severity"), "quote_status": (f.get("contract_quote") or {}).get("quote_status"),
                      "legal_references": len(f.get("legal_references") or []), "limitations": len(f.get("limitations") or [])} for f in findings],
    }


def cleanup_orphans(backend: Path) -> int:
    stack = LocalMvpStack(backend)
    removed = []
    try:
        for project in stack.orphans():
            stack.cleanup_orphan(project)
            removed.append(project)
    except LocalStackError as error:
        print(json.dumps({"error": str(error), "removed": removed, "diagnostics": stack.last_failure}, indent=1))
        return 1
    print(json.dumps({"removed": removed}, indent=1))
    return 0


def run(arguments) -> int:
    backend = Path(__file__).resolve().parents[1]
    if arguments.cleanup_orphans:
        return cleanup_orphans(backend)
    key = ""
    wanted = [c for c in arguments.cases.split(",") if c]
    if arguments.live or arguments.rehearse_mock:
        if not wanted or any(c not in CASES for c in wanted) or len(wanted) > 3:
            print("Refused: --cases must be a subset of A,B,C")
            return 2
    if arguments.live:
        if not sys.stdin.isatty():
            print("Refused: --live needs an interactive terminal (the key is typed at a hidden prompt).")
            return 2
        if not arguments.approve_gemini_calls:
            print("Refused: pass --approve-gemini-calls to confirm the owner approved the Gemini request/cost budget.")
            return 2
        key = getpass.getpass("GEMINI_API_KEY (hidden, kept in memory only): ").strip()
        if not key:
            print("Refused: no key entered.")
            return 2
    stack = LocalMvpStack(backend)
    mode = ("live" if arguments.live else "rehearse_mock" if arguments.rehearse_mock
            else "verify_provenance" if arguments.verify_provenance else "prepare")
    result: dict = {"mode": mode, "model": MODEL if arguments.live else None, "cases": {}}
    try:
        result["corpus"] = build_stack(stack)
        manifest = write_manifest(stack)
        url, anon, service = stack.credentials()
        os.environ.update(SUPABASE_URL=url, SUPABASE_SERVICE_ROLE_KEY=service, SUPABASE_ANON_KEY=anon, PYTHON_DOTENV_DISABLED="1")
        result["citation_probe"] = citation_probe(stack, manifest, url, service)
        result["adapter_construction"] = adapter_construction_check(manifest)
        if not (arguments.live or arguments.rehearse_mock or arguments.verify_provenance):
            return finish(result, arguments)
        from supabase import ClientOptions, create_client

        from scripts.test_local_mvp_http import application_environment

        app_env = application_environment(stack, url, anon, service)
        app_env.update(REVIEW_LIMITS)  # the API stamps the label and max_attempts on the review/job; the worker enforces the rest
        workspace_env = {k: os.environ[k] for k in ("TEMP", "TMP", "TMPDIR", "PSModulePath", "SystemRoot") if k in os.environ}
        os.environ.update(app_env)
        options = ClientOptions(auto_refresh_token=False, persist_session=False, postgrest_client_timeout=10, storage_client_timeout=20)
        sdk = create_client(url, service, options=options)
        email, password = f"e2e-{uuid4().hex[:8]}@example.test", secrets.token_urlsafe(18)
        sdk.auth.admin.create_user({"email": email, "password": password, "email_confirm": True})
        token = create_client(url, anon, options=options).auth.sign_in_with_password(
            {"email": email, "password": password}).session.access_token
        sdk.storage.create_bucket("contracts", options={"public": False})
        import uvicorn

        from app.main import create_app

        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(16)
        server = uvicorn.Server(uvicorn.Config(create_app(), log_level="critical", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 15
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise E2EError("api_startup_failed")
            time.sleep(0.05)
        headers = {"Authorization": "Bearer " + token}
        worker_env = live_environment(app_env, key, manifest, workspace_env) if arguments.live else {**app_env, **workspace_env}
        worker_flag = "--allow-real-ai" if arguments.live else "--allow-demo"
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{listener.getsockname()[1]}/api/v1", timeout=60, headers=headers) as http:
                if arguments.verify_provenance:
                    result["provenance_gate"] = verify_provenance(http, stack)
                    return finish(result, arguments)
                for case in wanted:
                    title, articles = CASES[case]
                    started = time.monotonic()
                    upload = http.post("/contracts", files={"file": (f"[DEMO]{case}.png", render_contract(articles), "application/octet-stream")})
                    if upload.status_code != 201:
                        raise E2EError(f"upload_http_{upload.status_code}")
                    contract_id = upload.json()["contract_id"]
                    created = http.post(f"/contracts/{contract_id}/reviews", json={}, headers={"Idempotency-Key": str(uuid4())})
                    if created.status_code not in (200, 202):
                        raise E2EError(f"review_create_http_{created.status_code}")
                    review_id = created.json()["review_id"]
                    process = subprocess.run([sys.executable, "-B", "-m", "scripts.run_contract_worker", worker_flag], cwd=backend,
                                             env=worker_env, capture_output=True, text=True, timeout=900, check=False)
                    row = {"title": title, "worker_exit": process.returncode,
                           "worker_safe_fields": dict(re.findall(r"\b(phase|exception_type|error_code|status_code)=([A-Za-z0-9_]{1,80})\b", process.stdout))}
                    row["pipeline_diagnostics"] = collect_diagnostics(process.stdout + chr(10) + process.stderr)
                    body = http.get(f"/reviews/{review_id}").json()
                    row.update(summarize_report(body), seconds=round(time.monotonic() - started),
                               component_calls=component_calls(stack, review_id), job=job_state(stack, review_id))
                    row.update(terminal_verdict(process.returncode, body.get("status"), row["job"]))
                    result["cases"][case] = row
                    if not row["accepted_report"]:
                        row["stopped_here"] = True  # never continue, never re-run the worker: a retry would repeat paid calls
                        break
        finally:
            server.should_exit = True
            thread.join(15)
            listener.close()
        return finish(result, arguments)
    except E2EError as error:
        result["error"] = str(error)
        return finish(result, arguments, 1)
    except LocalStackError as error:
        # Stage, exit code and the redacted stderr tail only (see local_mvp_stack.redact); never the raw CLI output.
        result.update(error=str(error), stage=stack.stage, diagnostics=stack.last_failure)
        return finish(result, arguments, 1)
    finally:
        stack.close()


def finish(result: dict, arguments, code: int = 0) -> int:
    text = json.dumps(result, indent=1, ensure_ascii=False)
    print(text)
    if arguments.out:
        Path(arguments.out).write_text(text, encoding="utf-8")
    return code


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--cleanup-orphans", action="store_true", help="stop+remove earlier stacks of THIS runner (proved by name, directory and config)")
    mode.add_argument("--verify-provenance", action="store_true", help="replay the live failure against the real DB rules, no Gemini")
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--rehearse-mock", action="store_true", help="same plumbing as --live with the MOCK worker: no key, no Gemini")
    parser.add_argument("--cases", default="A")
    parser.add_argument("--approve-gemini-calls", action="store_true")
    parser.add_argument("--out")
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
