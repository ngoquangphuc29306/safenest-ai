# Cloud-4G.1 — Preflight tích hợp trước review AI live

Không tạo contract/review, không gọi Gemini, không chạy worker, không ghi Cloud, không migration/RLS, không sửa `independent_citation_eligible` hay dữ liệu Legal RAG,
không đổi model, không commit. Mọi truy cập Cloud đều **chỉ đọc**. Ngày: 2026-11-09.

## 1. Tính tương thích Cloud

**Danh tính project:** project ref bắt đầu `fntb…`, 16 migration `mvp_*`, 20 văn bản / 5.548 chunks, namespace `57c0396bfaa7…`; 0 job/review đang mở (job chờ = 0, nên worker
chỉ có thể nhận job mới của chính mình); 2 review và 3 contract hiện có; bucket `contracts` private.

**Cột/ràng buộc DB (đọc migration + kiểm tra):**
- `contract_reviews.result_json` chỉ bị CHECK: là object, `findings` là mảng ≤ 30, `schema_version`/`corpus_version`/`input_quality` khớp hàng, v1.1 phải có `coverage` object.
  **Không có danh sách khóa cho phép** → `reference_passages` được lưu mà không cần migration.
- `finish_review_job` so digest của receipt với `safenest_private.canonical_review_json(p_report)` (đệ quy tổng quát, mọi khóa). Hàm bị REVOKE khỏi mọi vai trò nên không gọi được; tôi kiểm
  chứng **từng lá** của một passage (chuỗi tiếng Việt, xuống dòng, dấu nháy, `\`, `/`, tab, `…`, bool, null, số nguyên) bằng `jsonb::text` trên Cloud và `json.dumps` ở Python:
  hai MD5 **giống hệt** (`babd0c18…`). Test cũng khóa từ vựng JSON của passage (chỉ str/int/bool/null/list/dict, không float).
- Báo cáo v1.1 **thật** đang lưu (review Cloud-4D, 5 finding, 8 mục ledger) đọc qua đúng đường của API (`get_my_review`) và validate bằng model mới: **đạt**; phản hồi GET chỉ khác bản lưu ở
  `reference_passages: []` (mặc định); mọi trường lưu không đổi.

**Hàng `legal_rag_*` thật qua `resolve_reference_passages`** (script chỉ đọc qua `RetrievalBroker` thật: `lexical_search`, `exact_lookup`, `load_evidence`; không embedding, không Gemini, không ghi):
- 52 candidate thật (6 truy vấn lexical + 7 tra cứu điều cụ thể) → **49 hiển thị**, 3 bị loại: 2 `not_a_provision` (chunk chỉ là tiêu đề Điều; chunk loại `unresolved`) và 1 `source_check_failed`
  (đoạn trích trong văn bản sửa đổi 54/2026/NĐ-CP). Không có lỗi `row_invalid`/`metadata_missing`.
- Điều 328 BLDS và Điều 172 Luật Nhà ở đều hiển thị (Điều 172 qua các chunk khoản; chunk tiêu đề riêng bị loại). 13/49 có `structure_review_pending`; 5/49 bị rút gọn; tối đa 1.500 ký tự.
- Metadata của 7/7 văn bản chạm tới: `source_url` https, `legal_status=effective`, `title`, `document_number` đều có. Mọi link là `thuvienphapluat.vn` (chủ dự án đã xác nhận nguồn).
- Điều kiện khiến một đoạn KHÔNG hiển thị (mã cố định, nay đưa vào telemetry): `row_not_served`, `identity_mismatch`, `row_invalid`, `source_check_failed`, `not_a_provision`,
  `amendment_context`, `metadata_missing`, `document_not_in_force`, `empty_excerpt`, `invalid_passage`, `duplicate`, `limit_reached`.
- Giới hạn: chỉ nhánh lexical + exact; nhánh dense cần embedding (Gemini) nên chưa thử. Cổng "liên quan" theo từng đoạn nằm ở phía child và chưa thể kiểm bằng dữ liệu thật nếu không có query thật.
- Kích thước: hàng `legal_rag_documents` mang cả `canonical_text` (lớn nhất BLDS ≈ 0,86 MB). Hàng được broker giữ lại cho 52 candidate ≈ 4,0 MB trong bộ nhớ tiến trình cha; một review thật
  (≤ 30 chunk) nhỏ hơn. Một lô `load_evidence` 40 candidate bị broker từ chối (`RETRIEVAL_RESPONSE_INVALID`, quá 4 MB) nhưng luồng thật chỉ nạp ≤ 5 candidate/lần và không bị từ chối.

## 2. Tính tương thích IPC

Chạy bằng **spawn thật** (ContractWorker → BoundedAdapter → tiến trình con cô lập → kênh IPC → broker của cha), fake provider/OCR/Gemini/repo, môi trường đúng (xem mục 3):
- `test_reference_passages_survive_the_real_spawn_and_ipc_and_are_reverified_by_the_parent`: đạt. Con gọi truy xuất qua broker, gửi `references` chỉ gồm id; cha xác minh lại bằng hàng nó phục vụ; báo cáo v1.1 có đoạn Điều 328 gắn đúng finding; `legal_references` rỗng.
- `test_a_v1_0_review_through_the_real_spawn_never_carries_passages`: đạt.
- `test_the_spawned_child_honours_the_screening_budget_and_writes_payload_free_telemetry`: đạt. Với `SAFENEST_SCREENING_MAX_REQUESTS=2`, tiến trình con **thực sự** chạy với 2 (điều khoản thứ hai `budget_exhausted`;
  không có lần nào "âm thầm 60"); tệp telemetry do con ghi có `effective_settings.match=true`, `retrieval`, `clause_screen`, `clause_outcome`, và `reference_passages` do cha ghi; không chứa văn bản hợp đồng/luật.
- `test_the_child_stops_before_any_ocr_when_its_settings_differ_from_the_parents`: đạt — cấu hình lệch → `failed`, không báo cáo, **OCR không được gọi** (marker không tồn tại).
- Bản tin cuối của con chỉ chấp nhận tập khóa đóng `{candidate, evidence, [coverage], [references]}`; `references` sai định dạng bị bỏ (không làm hỏng review).

## 3. Tình trạng lỗi test

**156 lỗi "nền" (ACL, 500, …) là do môi trường chạy test, không phải mã.** Trên máy này pytest dưới Git Bash dùng thư mục tạm có ACL rộng và `PSModulePath` của PowerShell 7, nên kiểm tra quyền
thư mục (`powershell.exe`) thất bại ("Workspace root ACL must allow only…"). Với `TEMP/TMP=<thư mục riêng tư>\tmp` (ACL riêng) và `PSModulePath` của Windows PowerShell,
`test_workspace_security.py` + `test_ai_workspaces.py` (25 test, trước đó lỗi 15) **đạt 25/25**, cùng các test spawn mới ở trên. Mỗi test dùng workspace mất 25–60 s vì ~20 lần gọi PowerShell (đã ghi ở Cloud-4).

**`test_retrieval_ipc::test_a_hung_database_call_is_abandoned…` — không phải regression, là phụ thuộc thời gian:**
- Test khẳng định `elapsed < 20 s` cho cả chu trình (tạo workspace + spawn con + 1 lệnh treo có hạn 1 s). Phần chi phối là chi phí môi trường (ACL PowerShell + spawn), không phải logic "bỏ lệnh treo".
- Đo cùng điều kiện (máy đang tải): **bản HEAD sạch** 28,2 s và 27,7 s (FAIL); **cây hiện tại** 27,2 s và 27,5 s (FAIL). Hai cây không khác nhau; cây hiện tại không chậm hơn. Khi máy rảnh (chạy riêng trước đó) test đạt với biên mỏng (~18–19 s).
- Không tăng ngưỡng. Đề xuất (chưa áp dụng, cần duyệt): thay ngưỡng tuyệt đối bằng so sánh tương đối với một lần chạy đối chứng cùng quy trình (không treo) trong chính test, ví dụ
  `elapsed_hung < elapsed_control + 3 × call_timeout`; hành vi cần chứng minh là "con bị trả `RETRIEVAL_DEADLINE` đúng hạn và cuộc gọi muộn không được trả lời" — các khẳng định đó vẫn giữ nguyên.
- 3 test `test_legal_reasoning_risk_heldout` lỗi trên cả HEAD sạch (không liên quan, có từ trước).

**Kết quả hiện tại:** suite liên quan 550 đạt (reference passages 30, Cloud-4F, schema/OpenAPI, coverage, bridge, adapter, broker, heldout-dependency…), `ruff` sạch, `pip check` sạch, `git diff --check` sạch;
frontend 128/128, `tsc`/`eslint`/build sạch. **Bộ worker/IPC chạy thật** (môi trường đúng; `test_retrieval_ipc`, `test_child_authority`, `test_coverage_ipc`, `test_coverage_worker`, `test_contract_worker`, `test_review_provenance`,
`test_review_trust_worker`, `test_legal_resolver_worker`, `test_ocr_review_adapter`, `test_real_legal_rag_e2e`, `test_real_legal_rag_runtime_config`, `test_pipeline_failure_diagnostics_and_candidate_provenance`,
`test_retry_wait_and_terminal_state`, `test_review_citation_bridge`): **318 đạt, 2 lỗi** (35 phút). Hai lỗi đều **có sẵn trên HEAD sạch**: `test_a_hung_database_call…` (thời gian, ở trên) và
`test_ocr_review_adapter::test_bounded_regeneration_reuses_ocr_and_cleans_private_cache` (`TimeoutError: LLM_TIMEOUT` do hạn thời gian ngắn của test bị chi phí ACL/spawn vượt; chạy riêng trên HEAD sạch lỗi y hệt, 19,8 s;
cây hiện tại 17,9 s). Không có lỗi nào mới.

## 4. Sẵn sàng hợp đồng API (§8.4b)

Người dùng (chủ dự án) đã phê duyệt hướng trường tùy chọn trong 1.1 (ghi trong §8.4b là "approved by the project owner"; chưa có ghi nhận review của nhóm). Tương thích với consumer:
| Consumer | Kết quả |
|---|---|
| `VersionedContractReviewResponse` / `GET /reviews/{id}` / lịch sử | đọc lại nguyên vẹn (test + báo cáo thật trên Cloud) |
| Báo cáo v1.1 đã lưu (không có trường) | mở được; GET thêm `reference_passages: []` |
| Báo cáo v1.0 | không bao giờ có trường |
| Artifact schema/OpenAPI | chỉ thêm (545 dòng thêm, 0 xóa) |
| Digest provenance / CHECK DB | không đổi; không cần migration |
| Frontend (`parseReview`, `ReportScreen`) | bỏ đoạn sai định dạng, không hỏng báo cáo; không có trường → không hiển thị mục |
| Client cũ bỏ qua khóa lạ | không ảnh hưởng |

## 5. Sẵn sàng worker

- `create_real_legal_rag_adapter()` chạy được với đúng env của launcher live (dry-run, không mạng): `candidate_attempts=1`, `expected_settings` = screening 24/60.000/30.720, RPM 15, TPM 50.000, concurrency 2,
  lexical false; con nhận 10 biến tinh chỉnh + telemetry, không nhận khóa/token (tên chứa "TOKENS" trong `…_PER_MILLION_TOKENS` là giá đơn vị, không phải token xác thực).
- Giá trị sai ở tiến trình cha → lỗi ngay khi khởi tạo; lệch ở con → dừng trước OCR (đã kiểm).
- Telemetry: thư mục riêng `safenest-private\telemetry` (ACL do launcher đặt), giữ 7 ngày, file ≤ 5 MB/tiến trình. Cha ghi thêm `reference_passages` (số đoạn được đặt tên/hiển thị và lý do loại).
- Launcher đã chuẩn bị, **chưa chạy**: `tmp\run_one_review_4g.ps1`.

## 6. Còn lại / blocker

Không có blocker chặn chạy live. Rủi ro và việc cần biết:
1. **Không có trần cứng tổng request/chi phí.** Ước lượng từ mã (không phải đo): thường ≈ 50–70 request (OCR 2; sinh truy vấn ≈ 16; embedding ≈ 12–24 gồm đếm token; sàng lọc ≤ 24); **tối đa lý thuyết ≈ 180 với 8 điều và ≈ 230 với 20 điều** (OCR 2 + sinh truy vấn ≤ số điều × 2 lần thử × 2 request + embedding ≤ 60 lượt truy xuất × 2 request + sàng lọc ≤ 24). Giá: không cấu hình (`PRICING_JSON={}`) nên chi phí không được tính; quota thật chưa xác nhận.
2. Chưa kiểm nhánh dense và cổng liên quan trên dữ liệu thật (cần embedding).
3. Độ trễ vẫn ≈ 250 s như Cloud-4D (không tối ưu nào được áp dụng); không kết luận p50/p95 từ một mẫu.
4. `thuvienphapluat.vn` làm nguồn liên kết: quyết định của chủ dự án đã ghi; hệ thống không có allowlist host.
5. Test phụ thuộc thời gian + môi trường chạy test (mục 3) cần được xử lý để CI cục bộ đáng tin; không ảnh hưởng chức năng.
6. Thay đổi trong cây làm việc không thuộc phạm vi các phase này: `.gitignore` (thêm `.playwright-cli/`), thư mục `.claude/skills`, `.mcp.json`, `graphify-out/` — không do tôi tạo/sửa.

## 7. Phân loại Git diff (chưa commit; nhánh `integration/frontend`)

| Nhóm | Tệp |
|---|---|
| Cloud-4B/4D — luồng review frontend + tài liệu Cloud | `frontend/src/features/contract-review/{ContractReview,ContractReviewFlow}.tsx` (sửa), `useLiveReview.ts`, `lib/api/{pollReview,reviewApi}.ts`, `tests/lib/review-api.test.ts`, `docs/backend/CLOUD_2A_MIGRATION_PREFLIGHT.md`, `CLOUD_2B_CHECKPOINT1.md`, `docs/backend/cloud2b/` |
| Cloud-4E/4F — cấu hình + telemetry | `workers/ai_child_entrypoint.py`, `integrations/ai/{child_config,telemetry}.py`, `runtime.py`, `real_legal_rag_adapter.py`, `services/mvp_contract_review.py` (telemetry), `scripts/risk_heldout_v2.py`, `tests/ai/test_cloud4f_config_telemetry.py`, `docs/backend/CLOUD_4E_LATENCY_PROFILE.md`, `CLOUD_4F_CONFIG_TELEMETRY.md` |
| Audit Legal RAG | `docs/backend/LEGAL_RAG_SOURCE_AUDIT.md` |
| Cloud-4G / 4G.1 — reference passages | `schemas/{reviews,reference_passages}.py`, `services/{reference_passages,reference_draft,review_reports}.py`, `integrations/ai/{adapter,extraction_adapter,legal_rag_boundary}.py`, `workers/bounded_ai.py`, `tests/{test_reference_passages,test_real_legal_rag_e2e}.py`, `tests/fixtures/legal_real/`, fixtures `activation_fixtures.py`/`legal_rag_world.py`, frontend `ReferencePassages.tsx`, `ReportScreen.tsx`, `reportText.ts`, `types.ts`, `report.css`, `lib/api/referencePassages.ts`, `devReferencePassages.ts`, `devPreviewData.ts`, `tests/lib/reference-passages.test.ts`, `docs/api/{API_CONTRACT.md, schemas/backend-mvp.openapi.json, examples/review-v1.1.reference-passages.synthetic.json}`, `docs/ai/schemas/contract_review-1.1.json`, `docs/backend/CLOUD_4G_*.md` |
| Ngoài phạm vi | `.gitignore`, `.claude/`, `.mcp.json`, `graphify-out/` |

## 8. Kế hoạch một review live (chờ phê duyệt, KHÔNG chạy)

**Tiền đề:** (a) mục 6.1 được chấp nhận bằng văn bản; (b) quota Gemini thực (RPM/TPM) do chủ dự án xác nhận; (c) worker và API chạy mã trong cây này.

1. Kiểm tra trước (chỉ đọc): `open_jobs=0`, `open_reviews=0`, 16 migration, bucket private, manifest namespace khớp `57c0396bfaa7…`, thư mục workspace/telemetry có ACL đúng, `dryrun_4g.ps1` in ra `expected_settings` đúng (24 / RPM 15 / TPM 50.000).
2. **Một PDF đã che:** `prepared\contract1_redacted_image_only.pdf` (2 trang, ảnh, sha256 `a050a775…`); không dùng ảnh gốc.
3. Khởi động API cục bộ (loopback) với cờ review bật, không `--loop`; đăng nhập bằng tài khoản demo hiện có (mật khẩu do chủ dự án nhập, không lưu).
4. Tải lên **một** contract và tạo **một** review qua UI (`ui_upload_once.mjs`: một lần bấm, một khóa idempotency); không thử lại tự động.
5. Chạy worker **một chu kỳ**: `powershell -File tmp\run_one_review_4g.ps1` (`--allow-real-ai`, không `--loop`, `REVIEW_MAX_ATTEMPTS=1`, một lần sinh ứng viên, `SAFENEST_SCREENING_MAX_REQUESTS=24`, telemetry bật).
6. Dừng ngay nếu: worker thoát lỗi, vượt 600 s, hoặc `AI_CHILD_CONFIG_MISMATCH`. Không chạy lại; không tạo review thứ hai.
7. Kiểm tra sau (chỉ đọc): `GET /reviews/{id}`; `reference_passages` (số đoạn, `applicability=not_verified`, link mở được, liên kết đúng điều khoản); `legal_references=[]`; độ hoàn chỉnh (số điều `complete/incomplete`, lý do);
   telemetry (số lệnh gọi theo loại, tổng thời gian chờ limiter, mã lỗi, `reference_passages` lý do loại); độ trễ từng đoạn (OCR / suy luận / chờ). Báo cáo là **một mẫu**: không kết luận p50/p95.
8. Hiển thị trên giao diện thật (Chrome) và đối chiếu một đoạn với Công báo.

**Rủi ro nêu rõ:** không trần cứng request/chi phí (mục 6.1); quota/giá chưa xác nhận; có thể ≈ 4 phút; 1–2 điều khoản có thể `incomplete` (như Cloud-4D); nhánh dense chưa được thử với dữ liệu thật.

**Cần chủ dự án phê duyệt bằng văn bản trước khi chạy:** tạo 1 contract + 1 review; gọi Gemini có phí không trần cứng; budget sàng lọc 24; telemetry cục bộ 7 ngày; chạy worker một chu kỳ với lệnh trên.
