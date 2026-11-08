# Coverage Ledger và Report Schema v1.1 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mỗi điều khoản đã tách từ OCR có đúng một mục trong Coverage Ledger riêng (schema báo cáo v1.1), để không điều khoản nào bị bỏ qua im lặng; báo cáo v1.0 đã lưu vẫn đọc được.

**Architecture:** Lõi thuần (DTO, phân loại phần đầu tài liệu, hàm dựng ledger, bộ kiểm bất biến) làm offline ở Milestone 1. Milestone 2 nối vào IPC đóng (`PipelineOutput.coverage_draft`), model báo cáo V1_0/V1_1, lắp ráp ở parent, migration `0019` (phiên bản qua `create_contract_review` và claim task), artifact và tích hợp trên DB disposable.

**Tech Stack:** Python 3.12, Pydantic v2 (`extra="forbid"`), pytest, Ruff, PostgreSQL (stack Supabase local disposable do `scripts/local_mvp_stack.py` sở hữu).

**Spec:** `docs/superpowers/specs/2026-11-06-coverage-ledger-schema-v1-1-design.md` (đọc trước; mục 4 là bất biến J1–J12, mục 12 là quyết định chờ owner).

## Global Constraints

- Không sửa `docs/ai/AI_PIPELINE.md`, `.mcp.json`, migrations `0001`–`0018`, corpus, backup, Supabase Cloud. Không gọi Gemini, không chạy `--live`.
- Không commit/push/đổi branch/mở PR trừ khi owner yêu cầu; cuối mỗi task chỉ có bước "Checkpoint" (`git status --short`, `git diff --stat`).
- Không nới quote verification (`verify_quote`), `validate_candidate_policy`, provenance (`finish_review_job`/digest), điều kiện đủ để trích dẫn Legal RAG. Không severity cao hơn `informational`. Không `legal_references` mới.
- Ledger chỉ chứa enum đóng, số đếm, định danh xác định, span nguyên văn; `legal_verification="not_performed"` là hằng; không trạng thái pháp lý theo điều khoản; mọi chuỗi hiển thị nằm ở `app/services/coverage_text.py` (câu trung tính đã duyệt U1, tách phạm vi sàng lọc khỏi xác minh pháp lý).
- Phần đầu tài liệu không bao giờ được lặp lại nội dung trong ledger (U2); clause nhiều segment ghi đủ mọi segment và `quote_scope` (U6).
- Mã runtime không import `app.tests`; fixture Case B ở `app/tests/coverage_fixtures.py` (cách ly fixture).
- Không lưu văn bản hợp đồng thật hay khóa API trong fixture/artifact; fixture dùng hợp đồng tổng hợp (`scripts/mvp_real_ai_e2e.CASES`).
- Giá trị cố định: `MAX_COVERAGE_ENTRIES=20`, `incomplete_reasons ≤ 9`, `numbering_gaps ≤ 20`, quote ≤ 1000 ký tự, ledger xấu nhất ≤ 256 KiB (đo được ~185 KiB), `schema_version ∈ {"1.0","1.1"}`, `REVIEW_SCHEMA_VERSION` mặc định `"1.0"`.
- Python: `PY="E:/project/safenest-ai-limitations/backend/.venv/Scripts/python.exe"` (worktree này chưa có `.venv`); chạy từ `E:/project/safenest-ai-integration/backend` với `PYTHON_DOTENV_DISABLED=1`.
- Test chạm workspace/spawn (worker, bounded process, E2E) cần môi trường ACL siết chặt, nếu không sẽ lỗi `Workspace root ACL must allow only the service identity…`: tạo thư mục `H` có ACL chỉ owner/SYSTEM/Administrators (`icacls H /inheritance:r /grant:r "<user>:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F"`), đặt `AI_WORKSPACE_ROOT=H\ws`, `TEMP/TMP/TMPDIR=H\tmp`, `PSModulePath=%SystemRoot%\System32\WindowsPowerShell\v1.0\Modules`. Gọi là **môi trường cứng** dưới đây. Test thuần (Milestone 1) không cần.
- Chỉ chạy test mục tiêu của task; full suite tối đa một lần ở Task 15 nếu owner đồng ý.

## Review Focus

Các đầu vào mà spec ngụ ý nhưng task thông thường dễ bỏ sót (mỗi dòng có test ở task sở hữu):

1. Tài liệu không có tiêu đề điều nào: `structure="no_article_headings"`, mục theo đoạn, vẫn mỗi clause một mục, chất lượng hạ (Task 4, 6).
2. Clause xuyên trang (nhiều segment): một mục, neo segment đầu, `segment_count` đúng, tọa độ trang hợp lệ (Task 4).
3. Reasoner tắt hoặc ngân sách hết: mọi mục `incomplete` kèm lý do (mục chỉ có rủi ro từ khóa xác định là `risk_accepted`/`incomplete`, còn lại `not_screened`); không mục nào `no_risk_selected` (Task 4, 6).
4. Phần đầu đối kháng: tiêu đề chứa "phải trả …", dòng danh tính chứa số tiền, văn bản chỉ có ký hiệu, phần đầu dài nhiều dòng — không được phân loại là vô hại (Task 2).
5. Payload `coverage` thù địch từ child (khóa thừa, 21 mục, `clause_id` trùng, ordinal ngoài miền, span ngoài trang, ledger gửi cho review 1.0): thất bại đóng trước khi lưu, báo cáo không được ghi (Task 5, 7, 10).

---

## File Structure

| File | Trách nhiệm |
|---|---|
| `backend/app/schemas/coverage.py` (mới) | DTO ledger/draft, enum đóng, bất biến J3–J7, J9, J12 ở mức model |
| `backend/app/services/coverage_preamble.py` (mới) | Tìm phần đầu, phân loại phần đầu, tiêu đề điều đầu tiên (tọa độ chuỗi trang) |
| `backend/app/services/coverage_ledger.py` (mới) | Dựng `CoverageDraft` từ trích xuất + `MvpContractRiskReport`; `quality_floor` |
| `backend/app/services/coverage_validation.py` (mới) | Kiểm bất biến độc lập ở parent; `finalize_coverage` |
| `backend/app/services/coverage_text.py` (mới) | Chuỗi hiển thị nháp + danh sách từ cấm |
| `backend/app/tests/coverage_fixtures.py` (mới) | Hợp đồng Case B tổng hợp, mô hình giả, dựng pipeline cho test (chỉ trong gói test) |
| `backend/app/services/report_bridge.py` | `BridgeResult.presentation_excluded_clause_ids` |
| `backend/app/integrations/ai/adapter.py`, `extraction_adapter.py`, `real_legal_rag_adapter.py` | `PipelineOutput.coverage_draft`, `AnalysisContext.schema_version`, dựng draft khi 1.1 |
| `backend/app/workers/bounded_ai.py`, `contracts.py` | Giao thức IPC đóng, `ReviewTask.schema_version` |
| `backend/app/schemas/reviews.py`, `app/services/review_reports.py` | `ContractReviewReportV1_1`, union phản hồi, lắp ráp ở parent |
| `backend/app/core/review_config.py`, `app/repositories/reviews.py`, `app/services/reviews.py` | Cấu hình và truyền phiên bản |
| `backend/migrations/0019_*.sql`, `rollbacks/0019_*`, `tests/0019_*` (mới) | Migration, hoàn tác, smoke |
| `backend/scripts/local_mvp_stack.py`, `test_local_mvp_http.py`, `mvp_real_ai_e2e.py` | Nối 0019 vào stack, chế độ `--verify-coverage`, diễn tập hoàn tác |
| `docs/ai/schemas/contract_review-1.1.json` (mới), `docs/api/schemas/backend-mvp.openapi.json`, `docs/api/API_CONTRACT.md`, `docs/backend/MVP_FRONTEND_AI_HANDOFF.md`, `backend/migrations/README.md`, `docs/backend/COVERAGE_LEDGER_DEPLOYMENT.md` (mới) | Hợp đồng và vận hành |

---

# Milestone 1 — Coverage Core (offline: không DB, Docker, Gemini, Cloud)

### Task 1: Coverage DTOs và bất biến mức model

**Files:**
- Create: `backend/app/schemas/coverage.py`, `backend/app/tests/test_coverage_schema.py`

**Interfaces:**
- Produces (Literal đóng): `CoverageOutcome` (`risk_accepted|risk_rejected|no_risk_selected|not_screened`), `CoverageCompletion` (`complete|incomplete`), `CoverageReason` (8 giá trị AI core + `presentation_excluded`), `CoverageSource` (`clear|ocr_uncertain`), `PreambleClass` (`none|title_only|party_details|substantive|unclassified`), `CoverageStructure` (`article_headings|no_article_headings`); hằng `COVERAGE_REASON_ORDER: tuple[CoverageReason, ...]` (thứ tự: 8 giá trị theo `ScreeningIncompleteReason` rồi `presentation_excluded`), `MAX_COVERAGE_ENTRIES = 20`.
- Produces (model, `StrictModel` mới trong file, `extra="forbid"`, `frozen=True`): `CoverageQuote(text: str ≤1000, page: int|None, quote_status: Literal["verified","uncertain","unavailable"])` (tự định nghĩa để tránh import vòng với `reviews.py`); `CoverageSpan(page, page_start, page_end, block_index, block_start, block_end)` (`page_end > page_start`, `block_end > block_start`); `CoverageQuoteScope = Literal["clause","first_segment","none"]`; `CoveragePreamble(classification, pages: int, end_page_offset: int, analysed: Literal[False])` (không có quote, U2); `CoverageExtraction(pages, clauses_extracted, structure, uncertain_spans, numbering_gap_count, numbering_gaps: list[int] ≤20, preamble)`; `CoverageSummary(risk_accepted, risk_rejected, no_risk_selected, not_screened, incomplete_clauses, ocr_uncertain_clauses)`; `CoverageDraftEntry(clause_id, article_number: int|None, segments: list[CoverageSpan] 1..50, outcome, completion, incomplete_reasons, source, finding_ordinal: int|None, quote: CoverageQuote|None, quote_scope: CoverageQuoteScope)` (`quote is None ⇔ quote_scope=="none"`; `quote_scope=="clause"` chỉ khi đúng một segment); `CoverageEntry` (như trên nhưng `finding_id: str|None`); `CoverageDraft(extraction, entries ≤20)`; `CoverageLedger(ledger_version: Literal["1"], scope: Literal["extracted_clauses"], legal_verification: Literal["not_performed"], extraction, summary, items ≤20)`.

- [ ] **Step 1: Viết test hỏng** trong `test_coverage_schema.py`:
  - `test_reasons_must_be_unique_and_in_canonical_order` (trùng hoặc sai thứ tự ⇒ `ValidationError`).
  - `test_j3_no_risk_selected_requires_complete_without_reasons`; `test_j7_incomplete_iff_reasons`; `test_j4_risk_rejected_requires_items_rejected_and_no_finding`; `test_j5_not_screened_requires_reason_and_no_finding`; `test_j6_risk_accepted_may_be_incomplete_and_keeps_all_reasons` (`risk_accepted`, `incomplete`, `["budget_exhausted","items_rejected"]` hợp lệ).
  - `test_finding_link_required_iff_risk_accepted` (cho cả `finding_ordinal` ở draft và `finding_id` ở ledger).
  - `test_j12_summary_must_equal_item_counts`; `test_more_than_20_items_rejected`; `test_unknown_key_rejected`.
  - `test_preamble_analysed_is_always_false_and_has_no_text_field` (U2: model không có trường văn bản; `analysed=True` ⇒ lỗi).
  - `test_quote_scope_consistency` (`none` kèm quote ⇒ lỗi; quote mà `none` ⇒ lỗi; `clause` với 2 segment ⇒ lỗi; 0 hoặc 51 segment ⇒ lỗi).
  - `test_no_free_text_fields`: duyệt `CoverageLedger.model_json_schema()`, mọi thuộc tính kiểu string phải có `enum`/`const`/`pattern`/`maxLength`, ngoại lệ duy nhất là `text` của quote.
  - `test_quote_status_values_match_report_enum` (đối chiếu với `QuoteStatusEnum`).
- [ ] **Step 2: Chạy, xác nhận hỏng**
  Run: `PYTHON_DOTENV_DISABLED=1 $PY -m pytest app/tests/test_coverage_schema.py -q -p no:cacheprovider`
  Expected: lỗi import/FAIL vì `app.schemas.coverage` chưa có.
- [ ] **Step 3: Cài đặt** các model ở trên; bất biến bằng `model_validator(mode="after")`; `clause_id` là `str` 1..128, `finding_id` là `str` 1..64.
- [ ] **Step 4: Chạy lại** cùng lệnh. Expected: tất cả PASS.
- [ ] **Step 5: Ruff + Checkpoint**
  Run: `$PY -m ruff check app/schemas/coverage.py app/tests/test_coverage_schema.py` ⇒ sạch. `git status --short` (không commit).

**Acceptance:** J3–J7, J9 (mức model), J12 được model thực thi; không có trường chuỗi tự do. **Bảo mật/riêng tư:** không có trường chứa văn bản ngoài `quote.text`. **Dừng nếu:** import vòng với `reviews.py`. **Hoàn tác:** xóa 2 file.

---

### Task 2: Tìm và phân loại phần đầu tài liệu

**Files:**
- Create: `backend/app/services/coverage_preamble.py`, `backend/app/tests/test_coverage_preamble.py`

**Interfaces:**
- Consumes: `PreambleClass` (Task 1); `_ARTICLE_HEADING`, `_ARTICLE_PREDICATE` từ `app/services/contract_legal_retrieval.py` (import, không sao chép regex).
- Produces: `@dataclass(frozen=True) PreambleSlice(text: str, pages: int, end_page_offset: int)`; `first_article_heading(pages: Mapping[int, str]) -> tuple[int, int] | None` (trang, offset trong chuỗi trang của tiêu đề điều đầu tiên theo thứ tự trang); `find_preamble(pages) -> PreambleSlice | None` (`None` khi không có tiêu đề điều hoặc phần trước tiêu đề chỉ là khoảng trắng); `classify_preamble(text: str) -> PreambleClass` (không bao giờ trả `none`).

- [ ] **Step 1: Viết test hỏng** (parametrize; ví dụ tiếng Việt tổng hợp):
  - `test_classification_table`: "HỢP ĐỒNG THUÊ PHÒNG TRỌ" ⇒ `title_only`; "Hôm nay, ngày 05 tháng 11 năm 2026" ⇒ `party_details`; "Bên A: Nguyễn Văn A, CCCD 012345678901, địa chỉ …, điện thoại …" ⇒ `party_details`; "Bên B phải trả tiền thuê hằng tháng" ⇒ `substantive`; "Căn cứ Bộ luật Dân sự năm 2015" ⇒ `unclassified`.
  - `test_adversarial_never_harmless` (Review Focus 4): "HỢP ĐỒNG THUÊ — Bên B phải trả 3.000.000 đồng" ⇒ `substantive`; "Bên A: Trần Thị B, đặt cọc 3.000.000 đồng" ⇒ `substantive`; chuỗi chỉ ký hiệu ("***" ) ⇒ `unclassified`; tiêu đề 5 dòng ⇒ `unclassified`; dòng dài >100 ký tự ⇒ `unclassified`; khoảng trắng/dòng trống đan xen vẫn đúng.
  - `test_precedence_takes_heaviest_class` (tiêu đề + danh tính + điều khoản nghĩa vụ ⇒ `substantive`).
  - `test_find_preamble_none_when_article_one_starts_the_text`; `test_find_preamble_spans_pages` (tiêu đề điều ở trang 2 ⇒ `pages == 2`, `end_page_offset` đúng); `test_no_headings_returns_none_for_both`.
  - `test_first_heading_matches_the_clause_splitter` (cross-check): với extraction Case B, vị trí `first_article_heading` (đổi sang tọa độ khối) bằng vị trí đầu của clause đầu tiên do `extract_contract_clauses` trả về.
- [ ] **Step 2: Chạy, xác nhận hỏng** — `$PY -m pytest app/tests/test_coverage_preamble.py -q -p no:cacheprovider` ⇒ FAIL (module chưa có).
- [ ] **Step 3: Cài đặt** ba hàm. Quy tắc (quyết định của tôi, tinh chỉnh bằng fixture, spec U3): `title_only` ⇔ ≤3 dòng không rỗng, mỗi dòng ≤100 ký tự, không dấu kết câu `.;:` cuối dòng, không khớp `_ARTICLE_PREDICATE`, không chữ số liền nhau ≥3 và không từ khóa tiền/thời hạn; `party_details` ⇔ mọi dòng khớp tập nhãn danh tính/ngày tháng và không khớp predicate/số tiền; `substantive` ⇔ khớp predicate hoặc mẫu số tiền/thời hạn; còn lại `unclassified`. Mặc định luôn đi về phía nặng hơn. Chuẩn hóa bằng `app.services.review_quotes.normalized`.
- [ ] **Step 4: Chạy lại** ⇒ PASS.
- [ ] **Step 5: Ruff + Checkpoint.**

**Acceptance:** phân loại bảo thủ; tọa độ chuỗi trang. **Riêng tư:** hàm chỉ trả lớp và vị trí; việc có lặp lại văn bản do Task 4 quyết (chỉ `substantive`/`unclassified`). **Dừng nếu:** cross-check với bộ tách điều khoản lệch trên fixture — sửa ở đây, không sửa bộ tách. **Hoàn tác:** xóa 2 file.

---

### Task 3: Bridge lộ danh sách điều khoản bị loại phần trình bày

**Files:**
- Modify: `backend/app/services/report_bridge.py` (`BridgeResult`, vòng lặp `bridge_risk_report`)
- Test: `backend/app/tests/test_report_bridge.py`

**Interfaces:**
- Produces: `BridgeResult.presentation_excluded_clause_ids: tuple[str, ...] = ()` — `clause_id` của item có finding mà `counts["essential_content_lost"] > 0` hoặc `counts["risks_not_shown"] > 0`, theo thứ tự item.

- [ ] **Step 1: Viết test hỏng** (trong `test_report_bridge.py`, tái dùng fixture hiện có kích hoạt `essential_content_lost`/`risks_not_shown`; tìm bằng grep): `test_presentation_excluded_ids_list_only_items_whose_risk_statement_was_lost`; `test_normal_report_has_empty_presentation_excluded_ids`; `test_secondary_exclusions_do_not_count` (chỉ `questions_not_shown`/`actions_not_shown` ⇒ rỗng).
- [ ] **Step 2: Chạy** `$PY -m pytest app/tests/test_report_bridge.py -q -p no:cacheprovider -k presentation_excluded` ⇒ FAIL.
- [ ] **Step 3: Cài đặt:** thêm trường dataclass có mặc định (additive; không đổi hành vi nào khác) và thu thập trong vòng lặp finding.
- [ ] **Step 4: Chạy cả file** `app/tests/test_report_bridge.py` ⇒ toàn bộ PASS (không hồi quy).
- [ ] **Step 5: Ruff + Checkpoint.**

**Acceptance:** bridge hiện hành không đổi; thêm dữ liệu xác định. **Dừng nếu:** test cũ của bridge đổi kết quả.

---

### Task 4: Hàm dựng ledger xác định + fixture Case B

**Files:**
- Create: `backend/app/services/coverage_ledger.py`, `backend/app/tests/coverage_fixtures.py`, `backend/app/tests/test_coverage_ledger.py`

**Interfaces:**
- Consumes: Task 1 DTO; Task 2 `find_preamble`, `classify_preamble`, `first_article_heading`; Task 3 `BridgeResult.presentation_excluded_clause_ids`; `MvpContractRiskReport`, `ContractClause`, `ContractExtractionResult`, `_ARTICLE_HEADING`.
- Produces:
  - `block_page_offsets(extraction: ContractExtractionResult) -> dict[tuple[int, int], int]` — `(page, block_index) → offset của khối trong chuỗi trang` (`Σ(len(khối)+1)`).
  - `article_number_of(text: str) -> int | None`; `numbering_gaps(numbers: Sequence[int]) -> list[int]` (số thiếu giữa 1 và max, chỉ khi max ≤200).
  - `build_coverage_draft(*, report: MvpContractRiskReport, clauses: Sequence[ContractClause], extraction: ContractExtractionResult, pages: Mapping[int, str], uncertain_pages: Sequence[int], finding_clause_ids: Sequence[str], presentation_excluded: Collection[str]) -> CoverageDraft` — ném `ValueError` nếu tập `clause_id` của `report.items` khác của `clauses` hoặc `finding_clause_ids` không phải dãy con có thứ tự của chúng.
  - `quality_floor(draft: CoverageDraft) -> InputQualityEnum` (`DEGRADED` nếu có mục `incomplete`, `not_screened`, phần đầu `substantive|unclassified`, `numbering_gap_count>0` hoặc `structure="no_article_headings"`; ngược lại `ACCEPTABLE`).
  - `app/tests/coverage_fixtures.py`: `case_b_extraction(articles=None, *, title=True, extra_pages=None) -> ContractExtractionResult`; `class PerfectModel` (giống `test_case_b_risk_clauses.PerfectModel`, có tham số `paraphrase`, `omit`); `case_b_pipeline(tmp_path, *, schema_version="1.1", paraphrase=(), omit=(), reasoner=True, articles=None, title=True) -> tuple[ContractExtractionResult, list[ContractClause], MvpContractRiskReport, BridgeResult, CoverageDraft | None]` (dùng `World`/`FakeRepository` từ `app.tests.ai.legal_rag_world`; dev-only).
- Quy tắc ánh xạ (theo spec mục 4): `accepted = bool(item.potential_risks)`; `reasons = canonical(screening_incomplete_reasons ∪ {presentation_excluded nếu id ∈ presentation_excluded})`; `outcome = risk_accepted` nếu accepted, `risk_rejected` nếu `items_rejected ∈ reasons`, `no_risk_selected` nếu `screening_status=="complete"` và không lý do, ngược lại `not_screened`; `source = ocr_uncertain` iff clause có `uncertainty_spans`; `segments` = mọi `source_segments` theo thứ tự (tọa độ khối và `page_start = block_page_offsets + start_offset`); `finding_ordinal` = vị trí trong `finding_clause_ids`; `quote` chỉ khi mục cần chú ý (`incomplete`, hoặc `ocr_uncertain`, hoặc `risk_rejected`/`not_screened`): một segment và ≤1000 ký tự ⇒ cả clause (`quote_scope="clause"`); ngược lại segment đầu nếu ≤1000 ký tự (`"first_segment"`); ngược lại `none`. `quote_status` từ `verify_quote` trên `pages`. Không bao giờ cắt/nối văn bản. Phần đầu: chỉ loại và vị trí, không văn bản (U2).

- [ ] **Step 1: Viết test hỏng** trong `test_coverage_ledger.py` (dùng `case_b_pipeline`):
  - `test_every_clause_has_exactly_one_entry` (J1: bijection, sắp theo vị trí, không chồng).
  - `test_case_b_perfect_model_states` (Điều 1 `no_risk_selected`/`complete`; Điều 2–5 `risk_accepted`; `finding_ordinal` 0..3; Điều 4 mang cả `termination` và `compensation`).
  - `test_rejected_deposit_is_visible_in_coverage` (`paraphrase=("deposit",)` ⇒ Điều 2 `risk_rejected`/`incomplete`/`["items_rejected"]`, `finding_ordinal is None`, quote chứa "không hoàn lại tiền cọc").
  - `test_mixed_accepted_and_rejected_stays_incomplete` (paraphrase `compensation` ⇒ Điều 4 `risk_accepted`/`incomplete`/`["items_rejected"]`, vẫn có `finding_ordinal`).
  - `test_all_not_screened_without_reasoner` (`reasoner=False` ⇒ mọi mục `not_screened`, lý do chứa `no_reasoner`; không mục nào `no_risk_selected`) — Review Focus 3.
  - `test_missing_ocr_clause_creates_no_entry_and_records_gap` (bỏ Điều 3 ⇒ 4 mục, `numbering_gaps==[3]`, không mục nào mang `article_number==3`).
  - `test_uncertain_span_marks_source_ocr_uncertain`.
  - `test_page_continuation_clause_records_every_segment` (Điều 4 tách qua hai trang) — Review Focus 2: một mục, 2 segment trên 2 trang, mỗi lát trang bằng `source_text` của segment, `quote_scope=="first_segment"` khi cần quote.
  - `test_page_coordinates_slice_equals_segment_text` (`pages[seg.page][page_start:page_end]` bằng `source_text` của từng segment).
  - `test_preamble_text_is_never_copied` (Case B có tiêu đề/thông tin các bên tổng hợp ⇒ không chuỗi nào của phần đầu xuất hiện trong `draft.model_dump_json()`).
  - `test_unstructured_document_is_covered_once_per_clause` (không "Điều") — Review Focus 1: `structure=="no_article_headings"`, `quality_floor == DEGRADED`.
  - `test_presentation_excluded_adds_reason`; `test_quality_floor_matrix` (parametrize: title_only+sạch ⇒ ACCEPTABLE; substantive ⇒ DEGRADED; gap ⇒ DEGRADED; incomplete ⇒ DEGRADED).
  - `test_draft_contains_no_model_text`: mô hình trả quote paraphrase chứa canary `"CANARY-9f3"`; `draft.model_dump_json()` không chứa canary.
- [ ] **Step 2: Chạy, xác nhận hỏng** — `$PY -m pytest app/tests/test_coverage_ledger.py -q -p no:cacheprovider` ⇒ FAIL.
- [ ] **Step 3: Cài đặt** các hàm trên và `app/tests/coverage_fixtures.py`. Thuần, không I/O, không cache toàn cục.
- [ ] **Step 4: Chạy lại** ⇒ PASS; cộng `app/tests/test_case_b_risk_clauses.py` ⇒ vẫn PASS.
- [ ] **Step 5: Ruff + Checkpoint.**

**Acceptance:** J1, J2 (phía child), J3–J7, J9–J12 thỏa với mọi biến thể trên. **Riêng tư:** draft không chứa văn bản nào ngoài quote; không lặp lại `party_details`. **Dừng nếu:** `item` và `clause` không khớp 1–1 ngoài lỗi dữ liệu (không bịa mục thiếu). **Hoàn tác:** xóa 3 file.

---

### Task 5: Bộ kiểm bất biến độc lập ở parent

**Files:**
- Create: `backend/app/services/coverage_validation.py`, `backend/app/tests/test_coverage_validation.py`

**Interfaces:**
- Consumes: Task 1, 2, 4.
- Produces:
  - `class CoverageInvalid(Exception)` với `code` thuộc `CODES = ("duplicate_clause","entry_order","span_out_of_bounds","spans_overlap","quote_mismatch","finding_link","summary_mismatch","gap_mismatch","preamble_mismatch","uncertain_page_mismatch","quality_inconsistent","structure_mismatch","clause_missing")` (thông báo = mã; không đính văn bản; `clause_missing` = một tiêu đề điều trên trang không là neo của mục nào).
  - `validate_coverage(draft: CoverageDraft, *, pages: Mapping[int, str], uncertain_pages: Sequence[int], finding_quotes: Sequence[CoverageQuote | None], input_quality: InputQualityEnum) -> None`.
  - `finalize_coverage(draft, *, finding_ids: Sequence[str], pages, uncertain_pages, finding_quotes, input_quality) -> CoverageLedger` (gọi `validate_coverage`, đổi `finding_ordinal` → `finding_id`, tính `summary`).
- Kiểm: ordinal đúng `0..n-1` mỗi giá trị một lần và `n == len(finding_quotes)`; quote của finding (khác null) phải nằm trọn trong lát trang của **một** segment bất kỳ của mục liên kết (hỗ trợ clause nhiều trang); quote của mục bằng đúng lát của segment do `quote_scope` chỉ định (`clause`/`first_segment` ⇒ `segments[0]`) và `quote_status` bằng `verify_quote` tính lại; mỗi segment nằm trong trang, các segment của một mục tăng dần, các mục không chồng nhau; `numbering_gaps`/`article_number`/`structure` tính lại từ `pages` bằng `_ARTICLE_HEADING`; phần đầu và loại tính lại bằng Task 2 và phải **bằng** loại child báo; mục `ocr_uncertain` phải nằm trên trang ∈ `uncertain_pages`; `input_quality == ACCEPTABLE` mà `quality_floor == DEGRADED` ⇒ `quality_inconsistent`.

- [ ] **Step 1: Viết test hỏng:** `test_valid_draft_from_case_b_passes`; `test_multi_segment_clause_validates_finding_quote_on_its_second_page`; `test_finding_quote_outside_every_segment_is_rejected`; mỗi mã lỗi một test thù địch (Review Focus 5) bằng cách sửa một draft hợp lệ (dùng `model_copy(update=…)` hoặc dựng dict rồi `model_validate`, ưu tiên các thay đổi vẫn qua DTO để thử đúng lớp parent): `clause_id` trùng, mục sai thứ tự, span ngoài trang, hai mục chồng nhau, quote khác văn bản trang, ordinal trùng/thiếu/ngoài miền, finding quote nằm ngoài phạm vi điều khoản liên kết, tổng `summary` sai, gap sai, loại phần đầu nhẹ hơn tính lại, `ocr_uncertain` trên trang không chắc, `ACCEPTABLE` với ledger đòi `DEGRADED`; cộng `test_finalize_maps_ordinals_to_backend_finding_ids` và `test_serialized_ledger_has_no_canary`.
- [ ] **Step 2: Chạy, xác nhận hỏng** — `$PY -m pytest app/tests/test_coverage_validation.py -q -p no:cacheprovider`.
- [ ] **Step 3: Cài đặt** theo chữ ký ở trên; lỗi đầu tiên ném ngay (không tích lũy, không dung thứ).
- [ ] **Step 4: Chạy lại** ⇒ PASS; cộng `test_coverage_ledger.py`.
- [ ] **Step 5: Ruff + Checkpoint.**

**Acceptance:** parent chỉ khẳng định những gì kiểm được (OCR đủ/không không nằm trong danh sách). **Dừng nếu:** một bất biến cần dữ liệu parent không có — ghi vào Mục 12 spec thay vì nới. **Hoàn tác:** xóa 2 file.

---

### Task 6: Chuỗi hiển thị nháp, từ cấm và bộ hồi quy Case B/OCR

**Files:**
- Create: `backend/app/services/coverage_text.py`, `backend/app/tests/test_coverage_case_b.py`

**Interfaces:**
- Produces: `TEXT_COVERAGE_SCOPE`, `TEXT_COVERAGE_SUMMARY` (mẫu có trường đếm), `TEXT_OUTCOME: Mapping[CoverageOutcome, str]`, `TEXT_REASON: Mapping[CoverageReason, str]`, `TEXT_PREAMBLE: Mapping[PreambleClass, str]`; `asserts_safety(text: str) -> bool` — bộ phát hiện mức câu: câu chứa khẳng định (`an toàn`, `hợp pháp`, `đúng (pháp )?luật`, `không vi phạm`) **và không** chứa dấu hiệu phủ định/miễn trừ (`không có nghĩa`, `không bảo đảm`, `không khẳng định`, `chưa xác minh`, `chưa được`, `không phải là`) ⇒ True (U1, không lọc chuỗi con).

- [ ] **Step 1: Viết test hỏng** (`test_coverage_case_b.py`, gộp builder → validate → finalize):
  - `test_case_b_perfect_model_acceptance` (5 điều khoản, Điều 2–5 `risk_accepted`, mỗi câu rủi ro nằm trong quote của đúng một finding qua `appears_verbatim`, severity `informational`, 0 `legal_references`, mọi finding có `UNVERIFIED_BASIS`).
  - `test_rejected_deposit_acceptance` (mục `risk_rejected`, `finding_id is None`, quote chứa "không hoàn lại tiền cọc", `input_quality != acceptable`, canary vắng mặt toàn bộ report đã serialize).
  - `test_mixed_outcome_acceptance`; `test_model_omission_is_documented_limitation` (`omit=("deposit",)` ⇒ `no_risk_selected` và chuỗi hiển thị không chứa từ cấm — test ghi nhận giới hạn, không tuyên bố bao phủ).
  - `test_ocr_omitted_clause_acceptance` (không mục Điều 3; chất lượng hạ).
  - `test_title_only_preamble_does_not_degrade_but_substantive_does` (spec J11/U3).
  - `test_asserts_safety_detector_examples` ("Điều khoản này an toàn." ⇒ True; "Điều khoản hợp pháp." ⇒ True; "Không có điểm cần chú ý không có nghĩa là điều khoản an toàn." ⇒ False; "Chưa xác minh tính hợp pháp." ⇒ False).
  - `test_display_strings_are_neutral_and_complete` (mọi outcome/reason/preamble class có câu; không câu nào `asserts_safety`; câu phạm vi nói rõ sàng lọc khác xác minh pháp lý).
  - `test_production_code_does_not_import_test_fixtures` (quét `app/schemas`, `app/services`, `app/integrations`, `app/workers` không có `app.tests`).
  - `test_worst_case_ledger_size_is_bounded` (20 mục × 50 segment, quote 1000 ký tự 3 byte, 20 gap; ≤256 KiB).
- [ ] **Step 2: Chạy, xác nhận hỏng**; **Step 3:** tạo `coverage_text.py`; **Step 4:** chạy toàn bộ Milestone 1: `$PY -m pytest app/tests/test_coverage_schema.py app/tests/test_coverage_preamble.py app/tests/test_coverage_ledger.py app/tests/test_coverage_validation.py app/tests/test_coverage_case_b.py app/tests/test_case_b_risk_clauses.py app/tests/test_report_bridge.py -q -p no:cacheprovider` ⇒ PASS.
- [ ] **Step 5: Ruff + compileall + Checkpoint:** `$PY -m ruff check app scripts && $PY -m compileall -q app scripts`.

**Acceptance:** xem checklist Milestone 1 bên dưới. **Dừng nếu:** cần gọi DB/Docker/Gemini để làm test đạt (không được). **Hoàn tác:** Milestone 1 chỉ thêm file mới và một trường additive ở `BridgeResult`.

---

## Milestone 1 — Checklist chấp nhận
- [ ] Mỗi điều khoản đã tách có đúng một mục (J1) trên Case B và mọi biến thể.
- [ ] Điều 2 bị loại hiện rõ ở coverage; hỗn hợp `risk_accepted/incomplete/items_rejected` đúng.
- [ ] OCR thiếu điều khoản không tạo mục bịa; khoảng trống số điều được ghi.
- [ ] Phần đầu đối kháng không bị phân loại vô hại; tiêu đề thuần không hạ chất lượng.
- [ ] Không severity cao hơn `informational`, không citation/`legal_references`, không từ cấm.
- [ ] Không DB/Docker/Gemini/Cloud; Ruff, compileall sạch; không file ngoài danh sách bị đổi (`git status`).

---

# Milestone 2 — Schema v1.1 Integration

### Task 7: `PipelineOutput.coverage_draft` và giao thức IPC đóng

**Files:**
- Modify: `backend/app/integrations/ai/adapter.py`, `backend/app/integrations/ai/extraction_adapter.py`, `backend/app/workers/bounded_ai.py`
- Test: `backend/app/tests/test_coverage_ipc.py`

**Interfaces:**
- Consumes: `CoverageDraft` (Task 1).
- Produces: `PipelineOutput.coverage_draft: CoverageDraft | None = None`; `AnalysisContext.schema_version: str = "1.0"` (trường cuối, có mặc định); `CandidateAssessment.coverage_draft: CoverageDraft | None = None`; `classify_child_message` chấp nhận thêm đúng `frozenset({"candidate","evidence","coverage"})`; thông điệp cuối của child có khóa `coverage` khi có draft; parent: `CoverageDraft.model_validate(result["coverage"])`, lỗi ⇒ `ValueError("Invalid coverage")` (đường PIPELINE_ERROR, không retry).
- `ExtractionReviewAdapter.analyze`: `schema_version=="1.1"` mà thiếu draft ⇒ `ValueError`; `"1.0"` mà có draft ⇒ `ValueError`.

- [ ] **Step 1: Viết test hỏng** (`test_coverage_ipc.py`): `test_closed_protocol_accepts_coverage_only_with_candidate_and_evidence` (các tập `{"coverage"}`, `{"candidate","evidence","coverage","x"}`, `{"error","coverage"}` ⇒ `ProvenanceError`); `test_adapter_rejects_draft_for_v1_0_and_missing_draft_for_v1_1`; `test_spawn_round_trip_carries_the_draft` (mẫu `test_real_spawn_roundtrip_uses_mock_only` trong `test_contract_worker.py`: adapter cấp module trả `PipelineOutput` kèm draft Case B từ `case_b_pipeline`; parent nhận draft bằng nhau) — **môi trường cứng**; `test_hostile_coverage_payload_fails_closed` (khóa thừa, 21 mục); `test_legacy_final_message_without_coverage_still_parses` (hồi quy v1.0).
- [ ] **Step 2: Chạy, xác nhận hỏng** (môi trường cứng cho test spawn).
- [ ] **Step 3: Cài đặt** như Interfaces; giữ nguyên các tập khóa cũ.
- [ ] **Step 4: Chạy lại** + `test_contract_worker.py test_retrieval_ipc.py test_worker_entrypoint.py` ⇒ PASS (môi trường cứng).
- [ ] **Step 5: Ruff + Checkpoint.**

**Acceptance:** mọi adapter hiện có (mock, real, tests) chạy không đổi. **Dừng nếu:** test giao thức đóng hiện có phải bị nới. **Hoàn tác:** trường mới đều mặc định `None`/`"1.0"`; revert 3 file.

---

### Task 8: Model báo cáo V1_1, phản hồi hợp nhất, tương thích v1.0

**Files:**
- Modify: `backend/app/schemas/reviews.py`, `backend/app/tests/test_exported_ai_schema.py`
- Test: `backend/app/tests/test_review_models.py` (thêm), `backend/app/tests/test_report_versions.py` (mới)

**Interfaces:**
- Consumes: `CoverageLedger` (Task 1).
- Produces: `ContractReviewReport` **giữ nguyên** (v1.0); `class ContractReviewReportV1_1(ContractReviewReport)` ghi đè `schema_version: Literal["1.1"]` và thêm `coverage: CoverageLedger` ở cuối, thêm validator J2 ở mức model (mỗi `finding_id` của ledger thuộc `findings`; mỗi finding được liên kết đúng một lần; số `risk_accepted` bằng số finding); `AnyContractReviewReport = Annotated[ContractReviewReport | ContractReviewReportV1_1, Field(discriminator="schema_version")]`; `ContractReviewResponse.report: AnyContractReviewReport | None`; `class ContractReviewResponseV1_0` đóng băng (`report: ContractReviewReport | None`, `model_config` đặt `title="ContractReviewResponse"` nếu schema chỉ khác ở tiêu đề) chỉ để giữ artifact 1.0.

- [ ] **Step 1: Viết test hỏng** (`test_report_versions.py`): `test_v1_0_report_validates_unchanged_and_forbids_coverage`; `test_v1_1_requires_coverage_and_rejects_1_0_literal`; `test_union_selects_class_by_schema_version`; `test_response_round_trip_both_versions`; `test_v1_1_ledger_links_must_match_findings`; `test_v1_1_rejects_coverage_finding_id_not_in_findings`; `test_citation_code_accepts_both_versions` (isinstance); sửa `test_exported_ai_schema.py` để so artifact 1.0 với `{"ContractReviewResponse": ContractReviewResponseV1_0, "ContractReviewReport": ContractReviewReport, "LLMCandidateReport": …}` và **file `contract_review-1.0.json` không đổi**.
- [ ] **Step 2: Chạy, xác nhận hỏng**.
- [ ] **Step 3: Cài đặt** như trên.
- [ ] **Step 4: Chạy lại** `test_report_versions.py test_review_models.py test_exported_ai_schema.py test_review_citation_bridge.py test_citation_evidence.py` ⇒ PASS.
- [ ] **Step 5: Ruff + Checkpoint** (`git diff --stat docs/ai/schemas/contract_review-1.0.json` phải rỗng).

**Acceptance:** báo cáo v1.0 cũ validate y nguyên; mã dùng kiểu `ContractReviewReport` không phải sửa. **Dừng nếu:** artifact 1.0 buộc phải đổi byte. **Hoàn tác:** revert `reviews.py` và test.

---

### Task 9: Generator dựng draft khi 1.1 (nối Report Bridge)

**Files:**
- Modify: `backend/app/integrations/ai/real_legal_rag_adapter.py` (`ServiceCandidateGenerator._generate`)
- Test: `backend/app/tests/test_coverage_generator.py`

**Interfaces:**
- Consumes: Tasks 3, 4, 7.
- Behaviour: khi `context.schema_version == "1.1"`: dựng `CoverageDraft` từ `report`, `clauses`, `extraction`, `evidence.pages`, `bridged.finding_clause_ids`, `bridged.presentation_excluded_clause_ids`; chất lượng = `min(quality hiện hành, quality_floor(draft))` thay cho `analysed_completely`; trả trong `CandidateAssessment.coverage_draft`. Khi `"1.0"`: hành vi cũ nguyên vẹn (kể cả `analysed_completely`), `coverage_draft=None`.

- [ ] **Step 1: Viết test hỏng:** `test_v1_0_path_is_byte_for_byte_unchanged` (Case B có tiêu đề ⇒ `degraded`, không draft); `test_v1_1_title_only_preamble_is_acceptable_when_everything_is_complete`; `test_v1_1_substantive_preamble_degrades_and_is_quoted`; `test_v1_1_draft_has_one_entry_per_clause`; `test_generator_failure_still_records_candidate_unknown` (hồi quy provenance của Task trước: thất bại ⇒ `unknown`).
- [ ] **Step 2: Chạy, xác nhận hỏng**; **Step 3: Cài đặt**; **Step 4:** chạy cùng `test_real_legal_rag_adapter.py test_pipeline_failure_diagnostics_and_candidate_provenance.py` (môi trường cứng) ⇒ PASS; **Step 5:** Ruff + Checkpoint.

**Acceptance:** phần `analysed_completely` còn nguyên cho 1.0. **Dừng nếu:** nhánh 1.0 đổi bất kỳ output nào. **Hoàn tác:** revert 1 file.

---

### Task 10: Lắp ráp ở parent, cấu hình và truyền phiên bản qua worker/API

**Files:**
- Modify: `backend/app/services/review_reports.py`, `backend/app/workers/contracts.py`, `backend/app/core/review_config.py`, `backend/app/repositories/reviews.py`, `backend/app/services/reviews.py`
- Test: `backend/app/tests/test_coverage_assembly.py`, `backend/app/tests/test_coverage_worker.py`, `backend/app/tests/test_review_config_schema_version.py`

**Interfaces:**
- Consumes: Tasks 5, 7, 8.
- Produces: `ReviewSettings.schema_version: str = "1.0"` (env `REVIEW_SCHEMA_VERSION`, giá trị ngoài `{"1.0","1.1"}` ⇒ `ValueError`); `ReviewRepository.create(..., schema_version: str = "1.0")` chỉ gửi `p_schema_version` **khi khác `"1.0"`** (an toàn khi DB chưa có 0019); `ReviewTask.schema_version: str = "1.0"`; worker đặt `AnalysisContext.schema_version = task.schema_version`; `_assemble_report(output, candidate, corpus_version, resolve_references, *, schema_version="1.0")` dựng V1_0 hoặc V1_1 bằng `finalize_coverage`; mọi `CoverageInvalid`/thiếu/thừa draft ⇒ `ValueError("Invalid trusted pipeline metadata")` (đường hiện có, PIPELINE_ERROR, không sinh lại); `input_quality` của report V1_1 không được cao hơn `quality_floor`.

- [ ] **Step 1: Viết test hỏng:**
  - `test_assembly_builds_v1_1_with_backend_assigned_finding_ids` (ledger `finding_id == f"finding-{n}"` khớp `findings[n].finding_id`).
  - `test_assembly_rejects_each_hostile_draft_without_leaking` (tái dùng các payload Task 5; kết quả `ValueError`, thông điệp không chứa canary).
  - `test_regeneration_uses_only_the_accepted_attempts_draft` (`candidate_attempts=2`: lần đầu ứng viên sai schema, lần hai đúng; ledger là của lần hai).
  - Worker (dùng `worker()` + `WorkerRepository` của `test_contract_worker.py`, task có `schema_version="1.1"`): `test_worker_finishes_v1_1_report_with_coverage_and_digest` (payload `finish_review_job` có `schema_version=="1.1"` và `coverage`; `report_digest` khớp); `test_worker_task_without_schema_version_defaults_to_1_0`; `test_hostile_draft_ends_in_pipeline_error_with_no_report`; `test_v1_0_task_with_draft_is_rejected`.
  - `ReviewSettings`/repository: `test_schema_version_env_validation`; `test_repository_omits_p_schema_version_for_1_0_and_sends_it_for_1_1`.
- [ ] **Step 2: Chạy, xác nhận hỏng**; **Step 3: Cài đặt**; **Step 4:** chạy ba file mới + `test_contract_worker.py test_review_lifecycle.py test_real_legal_rag_e2e.py test_review_citation_bridge.py` (môi trường cứng) ⇒ PASS; **Step 5:** Ruff + Checkpoint.

**Acceptance:** J8 (ledger chỉ tồn tại trong báo cáo được chấp nhận); finding_id do backend gán; ledger nằm trong report nên bị digest ràng buộc mà không đổi SQL. **Riêng tư:** log/chẩn đoán chỉ chứa mã `CoverageInvalid`. **Dừng nếu:** phải nới `validate_candidate_policy`, `verify_quote` hoặc kiểm digest. **Hoàn tác:** mọi mặc định giữ hành vi 1.0; revert các file.

---

### Task 11: Migration 0019, hoàn tác và smoke (soạn offline)

**Files:**
- Create: `backend/migrations/0019_review_report_schema_v1_1.sql`, `backend/migrations/rollbacks/0019_review_report_schema_v1_1_rollback.sql`, `backend/migrations/tests/0019_review_report_schema_v1_1_smoke.sql`
- Modify: `backend/migrations/README.md` (thêm mục 0019; không sửa 0001–0018)
- Test: `backend/app/tests/test_migration_0019_contract.py`

**Interfaces:**
- Produces (nội dung migration, một giao dịch, `BEGIN … COMMIT`, guard tiên quyết như 0017: bắt buộc có `contract_reviews`, `create_contract_review`, `claim_review_job_v2`): (1) bỏ CHECK `schema_version` cũ (tên lấy bằng `DO` đọc `pg_constraint`, không đoán) và thêm `CHECK (schema_version IN ('1.0','1.1'))`; (2) `DROP FUNCTION public.create_contract_review(uuid,uuid,text,text,text,integer)` rồi `CREATE FUNCTION public.create_contract_review(uuid,uuid,text,text,text,integer,text DEFAULT '1.0')` (`SECURITY DEFINER`, `SET search_path=''`, kiểm `IN ('1.0','1.1')` ⇒ `22023`, chèn `p_schema_version`, `REVOKE ALL … FROM PUBLIC,anon,authenticated`, `GRANT EXECUTE … TO service_role`); (3) `CREATE OR REPLACE public.claim_review_job_v2(uuid,integer)` giữ nguyên thân 0014 và thêm `'schema_version'` lấy từ `contract_reviews`; (4) CHECK phụ: `schema_version='1.0' OR result_json IS NULL OR jsonb_typeof(result_json->'coverage')='object'`. Không đổi `finish_review_job`, CHECK của `result_json`, digest.
- Rollback: chạy được chỉ khi `NOT EXISTS (SELECT 1 FROM public.contract_reviews WHERE schema_version='1.1')`, nếu không `RAISE EXCEPTION … USING ERRCODE='55000'` và không đổi gì; khi hợp lệ thì khôi phục CHECK `='1.0'`, chữ ký 6 tham số cũ (nội dung 0005) và thân claim của 0014.
- Smoke (mẫu 0017/0018: guard `safenest.test_environment='disposable_local'` và tên DB `safenest_mvp_validation_<32 hex>`, kết thúc `ROLLBACK`).

- [ ] **Step 1: Viết test hỏng** `test_migration_0019_contract.py` (đọc file, không chạy SQL): có `DROP FUNCTION public.create_contract_review(uuid,uuid,text,text,text,integer)`; chữ ký mới có `DEFAULT '1.0'`; có `SECURITY DEFINER` và `SET search_path=''`; grant chỉ `service_role`; claim wrapper chứa `'schema_version'`; không chứa `finish_review_job` hay `canonical_review_json`; không `DROP TABLE`/`DROP COLUMN`/`TRUNCATE`; rollback chứa guard `schema_version='1.1'` và `55000`; không file migration 0001–0018 bị đổi (so sánh `git diff --name-only` trong test không khả thi — kiểm bằng Step 5).
- [ ] **Step 2: Chạy, xác nhận hỏng**; **Step 3: Viết 3 file SQL + README**; **Step 4:** chạy test ⇒ PASS.
- [ ] **Step 5: Checkpoint:** `git diff --stat -- backend/migrations/0001*.sql … backend/migrations/0018*.sql` phải rỗng; Ruff.

**Smoke SQL cần khẳng định** (chạy ở Task 12/14): CHECK nhận `1.1`, từ chối `2.0`; tạo review mặc định ⇒ `1.0`; tham số `'1.1'` ⇒ `1.1`; `'2.0'` ⇒ `22023`; đúng **một** overload `create_contract_review`; `anon`/`authenticated` không có EXECUTE; claim task có `schema_version`; hàng 1.1 có `result_json` thiếu `coverage` bị CHECK phụ từ chối.

**Dừng nếu:** phải sửa bất kỳ migration 0001–0018. **Hoàn tác:** xóa 3 file + dòng README; chưa áp lên DB nào.

---

### Task 12: Nối 0019 vào stack local và hồi quy v1.0 (Docker, disposable)

**Files:**
- Modify: `backend/scripts/local_mvp_stack.py` (`STACK_MIGRATIONS` thêm 0019), `backend/scripts/test_local_mvp_http.py` (kỳ vọng số file SQL của `validate_sql`)
- Test: chạy `scripts.test_local_mvp_http --run`

- [ ] **Step 1:** xác định số file SQL mới: `validate_sql` hiện kỳ vọng 31; thêm 0019 + smoke ⇒ tính lại bằng cách đếm `STACK_MIGRATIONS` và smoke tồn tại (dự kiến 33; xác nhận bằng chạy thật, không đoán).
- [ ] **Step 2:** cập nhật hằng kỳ vọng và danh sách; chạy `$PY -m scripts.mvp_real_ai_e2e --cleanup-orphans` rồi (môi trường cứng) `$PY -m scripts.test_local_mvp_http --run` (nền, có timeout; không polling vô hạn).
  Expected: `PASS original_bootstrap_migrations_smokes`, `PASS local_http_assertions=103`, `PASS owned_local_stack_removed`, exit 0 (mặc định `REVIEW_SCHEMA_VERSION=1.0` ⇒ hành vi cũ).
- [ ] **Step 3:** nếu smoke 0019 lỗi, sửa **SQL của 0019/smoke** (chưa áp ở nơi nào khác), không nới guard.
- [ ] **Step 4:** kiểm không còn container/volume/thư mục của stack: `docker ps -a`, `docker volume ls`, `ls backend/tmp`.
- [ ] **Step 5: Ruff + Checkpoint.**

**Acceptance:** API cũ và DB mới tương thích (tham số mặc định); không tài nguyên mồ côi. **Dừng nếu:** cổng 55320–55322 bị chiếm (dùng `--cleanup-orphans` chỉ cho stack có bằng chứng của runner); không xóa tài nguyên khác. **Hoàn tác:** revert 2 file script.

---

### Task 13: Hợp đồng API: JSON Schema 1.1, OpenAPI, tài liệu, ví dụ

**Files:**
- Create: `docs/ai/schemas/contract_review-1.1.json`, `docs/api/examples/review-v1.1.synthetic.json`
- Modify: `docs/api/schemas/backend-mvp.openapi.json`, `docs/api/API_CONTRACT.md`, `docs/backend/MVP_FRONTEND_AI_HANDOFF.md`, `backend/app/tests/test_exported_ai_schema.py`
- Test: `test_exported_ai_schema.py`, `test_mvp_openapi.py`, `backend/app/tests/test_review_examples.py` (mới)

- [ ] **Step 1: Viết test hỏng:** `test_v1_1_schema_artifact_matches_runtime_models` (artifact 1.1 = `{ContractReviewResponse, ContractReviewReport, ContractReviewReportV1_1, CoverageLedger, LLMCandidateReport}` `.model_json_schema()`); `test_v1_1_example_validates_and_is_synthetic` (nạp ví dụ bằng `ContractReviewResponse.model_validate`, kiểm không chứa chuỗi khóa/URL thật); `test_openapi_artifact_matches_all_routes_and_binary_success_is_documented` (đã có, ban đầu hỏng vì schema đổi).
- [ ] **Step 2: Chạy** ⇒ FAIL.
- [ ] **Step 3: Sinh artifact** từ runtime: `json.dumps(schema, indent=<khớp file hiện có>, ensure_ascii=<khớp>)`; kiểm tra định dạng byte của file 1.0/OpenAPI hiện có trước khi ghi để diff tối thiểu; ví dụ v1.1 lấy từ đầu ra Case B của `case_b_pipeline` (chỉ dữ liệu tổng hợp). Cập nhật `API_CONTRACT.md` (hai phiên bản báo cáo, ledger là mô tả xử lý chứ không phải kết luận pháp lý, `scope`, giới hạn OCR) và handoff frontend (cách đọc union theo `schema_version`; chưa có consumer nào).
- [ ] **Step 4: Chạy lại** ba file test ⇒ PASS; `git diff --stat docs/ai/schemas/contract_review-1.0.json` rỗng.
- [ ] **Step 5: Checkpoint.**

**Dừng nếu:** OpenAPI diff chứa thay đổi ngoài `ContractReviewResponse`/schema mới. **Hoàn tác:** revert các file docs/artifact.

---

### Task 14: Tích hợp trên DB disposable: lưu, digest, đọc lại, 1.0/1.1 song song

**Files:**
- Modify: `backend/scripts/mvp_real_ai_e2e.py` (thêm `--verify-coverage`), `backend/scripts/test_local_mvp_http.py` (`application_environment` nhận `REVIEW_SCHEMA_VERSION`)
- Test: `backend/app/tests/test_mvp_real_ai_e2e_tools.py` (thêm), chạy thật `--verify-coverage`

**Interfaces:** chế độ không Gemini: dựng stack + corpus như `--prepare` (hoặc stack rút gọn không corpus nếu đủ), adapter in-process trả `PipelineOutput` Case B từ `case_b_pipeline` (không phụ thuộc file upload), `ContractWorker(..., bounded=False)`; kết quả chỉ gồm trạng thái/mã/đếm.

Kịch bản:
1. Review tạo ở 1.0 ⇒ báo cáo 1.0 không `coverage`, GET/list hợp lệ (hồi quy).
2. Review tạo ở 1.1 (API với `REVIEW_SCHEMA_VERSION=1.1`) ⇒ `finish_review_job` chấp nhận (digest khớp), `GET /reviews/{id}` và list trả V1_1 với ledger; `finding_id` khớp; bản ghi `review_report_provenance` tồn tại.
3. Draft thù địch (span ngoài trang) ⇒ review `failed/PIPELINE_ERROR`, `result_json` NULL.
4. Review tạo ở 1.0, cờ đổi sang 1.1 trước khi claim ⇒ vẫn kết thúc ở 1.0 (worker theo hàng review).
5. Hàng 1.1 `result_json` thiếu `coverage` bị CHECK phụ từ chối (qua SQL trực tiếp trong giao dịch rollback).

- [ ] **Step 1: Viết test hỏng** (`test_mvp_real_ai_e2e_tools.py`): `test_verify_coverage_mode_is_offered_and_needs_no_key`; `test_coverage_summary_reports_counts_and_codes_only` (không chứa quote/văn bản).
- [ ] **Step 2: Chạy, xác nhận hỏng**; **Step 3: Cài đặt chế độ**; **Step 4:** (môi trường cứng) `$PY -m scripts.mvp_real_ai_e2e --verify-coverage --out <đường dẫn ngoài repo>`.
  Expected: 5 kịch bản đúng như trên, exit 0, stack tự gỡ.
- [ ] **Step 5: Ruff + Checkpoint;** xác nhận không còn tài nguyên docker/thư mục.

**Acceptance:** "v1.1 reports persist and pass integrity checks" và "existing v1.0 reports remain valid" được chứng minh trên DB thật. **Riêng tư:** kết quả không chứa văn bản hợp đồng. **Dừng nếu:** `finish_review_job` từ chối report hợp lệ (không sửa 0014; kiểm provenance của adapter giả). **Hoàn tác:** revert 2 script.

---

### Task 15: Diễn tập hoàn tác, checklist triển khai và hồi quy cuối

**Files:**
- Modify: `backend/scripts/mvp_real_ai_e2e.py` (thêm `--rehearse-0019-rollback`)
- Create: `docs/backend/COVERAGE_LEDGER_DEPLOYMENT.md`

- [ ] **Step 1: Viết test hỏng** (offline): `test_rollback_rehearsal_mode_is_offered`; `test_deployment_doc_lists_order_worker_then_migration_then_flag` (kiểm văn bản tài liệu chứa đúng ba bước theo thứ tự và lệnh hoàn tác).
- [ ] **Step 2: Cài đặt chế độ diễn tập** trên DB disposable: (a) 0 hàng 1.1 ⇒ chạy rollback thành công, kiểm chữ ký cũ, CHECK `='1.0'`; áp lại 0019 ⇒ thành công; (b) tạo 1 hàng 1.1 ⇒ rollback phải `55000` và schema không đổi (đối chiếu trước/sau bằng truy vấn catalog); (c) sau (b), báo cáo 1.1 vẫn đọc được qua GET.
  Run: (môi trường cứng) `$PY -m scripts.mvp_real_ai_e2e --rehearse-0019-rollback --out <ngoài repo>` ⇒ exit 0.
- [ ] **Step 3: Viết `COVERAGE_LEDGER_DEPLOYMENT.md`:** thứ tự worker tương thích → 0019 → bật `REVIEW_SCHEMA_VERSION=1.1`; trạng thái cần kiểm trước/sau; hoàn tác (đặt cờ về 1.0; giữ CHECK; chỉ chạy rollback khi 0 hàng 1.1); cảnh báo "worker cũ + hàng 1.1 ⇒ lãng phí request"; Cloud: gộp 0019 vào gói nền tảng đầu tiên; mọi bước Cloud cần phê duyệt riêng.
- [ ] **Step 4: Hồi quy cuối (môi trường cứng):**
  `$PY -m pytest app/tests/test_coverage_schema.py app/tests/test_coverage_preamble.py app/tests/test_coverage_ledger.py app/tests/test_coverage_validation.py app/tests/test_coverage_case_b.py app/tests/test_coverage_ipc.py app/tests/test_report_versions.py app/tests/test_coverage_generator.py app/tests/test_coverage_assembly.py app/tests/test_coverage_worker.py app/tests/test_migration_0019_contract.py app/tests/test_review_config_schema_version.py app/tests/test_exported_ai_schema.py app/tests/test_mvp_openapi.py app/tests/test_review_examples.py app/tests/test_mvp_real_ai_e2e_tools.py app/tests/test_report_bridge.py app/tests/test_real_legal_rag_adapter.py app/tests/test_real_legal_rag_e2e.py app/tests/test_contract_worker.py app/tests/test_review_lifecycle.py app/tests/test_review_citation_bridge.py app/tests/test_gemini_provenance_sql_contract.py -q -p no:cacheprovider --durations=15`
  rồi `$PY -m ruff check app scripts`, `$PY -m compileall -q app scripts`, `git diff --check`. Expected: tất cả PASS/sạch. Full suite chỉ khi owner đồng ý.
- [ ] **Step 5: Kiểm ranh giới:** `git status --short` không liệt kê `docs/ai/AI_PIPELINE.md`, `.mcp.json`, `backend/migrations/0001*`–`0018*`; `docker ps -a` và `docker volume ls` không còn tài nguyên của runner; ghi kết quả vào mục 10 của `docs/backend/SAFENEST_AI_MVP_FAST_TRACK_REPORT.md` (một mục ngắn "Coverage Ledger").

**Dừng nếu:** diễn tập (b) làm đổi schema; bất kỳ test hồi quy 1.0 đổi kết quả.

---

## Checklist chấp nhận Milestone 2
- [ ] Giao thức IPC chỉ thêm đúng `{candidate, evidence, coverage}`; mọi khóa khác vẫn vi phạm giao thức.
- [ ] Parent từ chối mọi draft thù địch trước khi lưu; không báo cáo/ledger nào được ghi khi thất bại.
- [ ] Báo cáo v1.0 cũ: model, API, artifact 1.0 không đổi; V1_1 lưu được, qua digest, đọc lại qua GET và list.
- [ ] `finding_id` do backend gán, ledger trỏ đúng một finding; không `legal_references`, không severity mới.
- [ ] 0019 áp được trên DB disposable; smoke đạt; không migration 0001–0018 bị đổi.
- [ ] Phiên bản đi qua hàng review → claim task → worker → lắp ráp; review đang chạy ở 1.0 kết thúc ở 1.0.
- [ ] OpenAPI, JSON Schema 1.1, ví dụ, `API_CONTRACT.md`, handoff đồng bộ và có test so khớp.

## Checklist tương thích, migration và hoàn tác
- [ ] Mặc định `REVIEW_SCHEMA_VERSION=1.0`: DB cũ (chưa 0019) vẫn chạy vì repository không gửi `p_schema_version`.
- [ ] Thứ tự: worker tương thích (đọc `schema_version` mặc định `"1.0"`) → 0019 → bật cờ 1.1.
- [ ] Một overload duy nhất của `create_contract_review` sau 0019.
- [ ] Hoàn tác: cờ về 1.0 (không đụng dữ liệu); giữ CHECK mở rộng và mã đọc hai phiên bản; script rollback chỉ chạy khi 0 hàng 1.1 và cờ đã về 1.0.
- [ ] Không chuyển đổi hàng 1.1 sang 1.0 (phá digest).
- [ ] Cloud: không thực hiện trong kế hoạch này; 0019 gộp vào gói nền tảng đầu tiên khi owner phê duyệt triển khai.

## Quyết định chưa chốt (chờ owner; mặc định đã nêu ở spec mục 12)
U1–U9 đã duyệt 2026-11-07 (xem spec mục 12). Còn mở: CHECK phụ của 0019 (đề xuất bật); ở Milestone 2, script `--verify-coverage` (T14) dùng fixture trong `app/tests` — mã dev-only, không phải runtime.

## Thứ tự thực thi và phạm vi offline
- Thứ tự: T1 → T2 → T3 → T4 → T5 → T6 (Milestone 1) → T7 → T8 → T9 → T10 → T11 → T12 → T13 → T14 → T15. T2 và T3 độc lập, có thể làm song song sau T1; T13 có thể làm sau T8 nhưng cần T10/T14 để ví dụ phản ánh dữ liệu thật.
- Hoàn toàn offline (không DB/Docker): T1–T10 và T13; T11 soạn offline, chạy SQL ở T12/T14.
- Cần Docker disposable: T12, T14, T15.
