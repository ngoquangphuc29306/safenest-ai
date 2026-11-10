# Cloud-4F — Truyền cấu hình AI sang tiến trình con và telemetry

Không gọi Gemini, không chạy worker, không tạo review, không sửa `.env`/migration/RLS/Legal RAG/model. Chưa commit.

## 1. Nguyên nhân lỗi truyền cấu hình

`app/workers/ai_child_entrypoint.py::child_environment` dựng môi trường tối thiểu cho tiến trình AI con (chỉ `SystemRoot`,
`WINDIR`, `PATH`, `TEMP`...). Thông tin đăng nhập đi theo settings được pickle, nhưng các biến tinh chỉnh đọc **trong child** bằng
`os.environ` (`ScreeningLimits.from_environ()`, `GeminiRuntime.from_env()`, cờ lexical) không được chuyển nên child dùng mặc định
(`SAFENEST_SCREENING_MAX_REQUESTS` = 60 thay vì 12). Test tái hiện: `test_without_forwarding_the_child_falls_back_to_defaults`.

## 2. Thay đổi

| File | Thay đổi |
|---|---|
| `workers/ai_child_entrypoint.py` | `FORWARDED_CONFIG_VARIABLES` (allowlist 13 biến không bí mật: `SAFENEST_SCREENING_*`, `GEMINI_RUNTIME_*`, cờ lexical, `SAFENEST_AI_TELEMETRY_*`); `child_environment` chỉ chuyển các biến này. Không chuyển `os.environ` toàn bộ; không chuyển khóa/token |
| `integrations/ai/child_config.py` (mới) | `effective_settings()` (đọc cùng một cách ở cha và con; giá trị sai → `ValueError`), `verify_child_settings()` → `ChildConfigMismatch` chỉ nêu tên cấu hình, không nêu giá trị |
| `integrations/ai/real_legal_rag_adapter.py` | `create_real_legal_rag_adapter` chụp `effective_settings()` ngay khi khởi tạo (fail closed lúc startup); `analyze` (trong child) so khớp **trước khi OCR/gọi provider**, lệch thì dừng; mở `telemetry.review_scope(review_id)` |
| `integrations/ai/telemetry.py` (mới) | JSONL cục bộ, tắt mặc định (bật bằng `SAFENEST_AI_TELEMETRY_DIR`); allowlist trường; chuỗi phải giống định danh, ngược lại thành `redacted`; giới hạn 5 MB/tiến trình; xóa tệp cũ hơn 7 ngày (`SAFENEST_AI_TELEMETRY_RETENTION_DAYS`); không bao giờ ném lỗi |
| `integrations/ai/runtime.py` | `RequestEvent` thêm `limiter_wait_ms`, `semaphore_wait_ms`, `provider_ms` (mặc định 0, tương thích ngược); `_log_event` ghi telemetry |
| `services/mvp_contract_review.py` | Sự kiện theo điều: `clause_prepare`, `retrieval` (retrieve_ms/expand_ms, số candidates), `clause_screen`, `clause_outcome` (lý do chưa hoàn tất, `error_code`, số item bị loại); embedding gắn `clause_id` |
| `scripts/risk_heldout_v2.py` | Phân loại `telemetry` và package marker vào danh sách loại trừ (test hoàn tất phụ thuộc) |
| `tests/ai/test_cloud4f_config_telemetry.py` (mới) | 21 test |

Không đổi logic pháp lý, schema report 1.1, model, validation hay guardrail.

## 3. Bằng chứng child nhận đúng cấu hình

- `test_a_real_child_interpreter_reads_the_same_settings_as_the_parent`: khởi chạy một interpreter con thật với đúng
  `child_environment(...)`; settings đọc được **bằng** settings của cha (`screening.max_requests = 12`, RPM/TPM, hạn mức theo model).
- `test_without_forwarding_...`: cùng child, bỏ các biến → `60` (tái hiện lỗi).
- `test_adapter_stops_before_any_provider_work_when_settings_differ`: lệch cấu hình → `ChildConfigMismatch`, extractor không được gọi.
- `test_invalid_tuning_fails_instead_of_using_defaults`: 5 giá trị sai bị từ chối.
- `test_child_environment_forwards_tuning_but_never_credentials`: `GEMINI_API_KEY`/`SUPABASE_SERVICE_ROLE_KEY` không có trong env của child.

## 4. Telemetry — trường và ví dụ (đã chạy offline, review_id giả)

Trường: `event, ts, review_id, clause_id, model, operation, attempt, retry_count, outcome, error_category, http_status, retryable,
limiter_wait_ms, semaphore_wait_ms, provider_ms, latency_ms, input_tokens, output_tokens, token_status` và sự kiện tổng hợp
`summary` (số lệnh gọi, thời gian chờ, retry), `summary_operation` (theo operation), `summary_error` (theo mã lỗi).
Phân biệt: lệnh gọi API = số dòng `gemini_request`; đếm token = `operation` chứa `count_tokens`; embedding = `operation=embedding`;
lượt retrieval = sự kiện `retrieval`; retry = `retry_count`/`retries`.

```
{"clause_id":"clause-04","event":"gemini_request","limiter_wait_ms":57000,"model":"gemini-3.5-flash-lite","operation":"generation","outcome":"success","provider_ms":3000,"retry_count":0,"review_id":"84aaa89e-demo","semaphore_wait_ms":0,"ts":1794153910.316}
{"clause_id":"clause-04","event":"clause_outcome","reasons":["items_rejected"],"rejected_items":1,"requests":2,"screening_status":"incomplete"}
{"calls":2,"elapsed_ms":0,"event":"summary","retries":0,"wait_ms":57000}
```

Không ghi prompt, nội dung hợp đồng, phản hồi provider, khóa, header, JWT (test `test_only_allowed_identifier_like_fields_are_written`).

## 5. Phân tích screening budget (offline, fake reasoner 2 request/điều, 8 điều)

`SAFENEST_SCREENING_MAX_REQUESTS` đếm request Gemini của **sàng lọc** (count_tokens + generate, thêm 1 lần đếm lại khi có reference);
không tính OCR, sinh truy vấn, embedding. Một điều chỉ bắt đầu khi `đã dùng + 2 ≤ giới hạn` (3 nếu có tham chiếu ở cửa sổ đầu).

| Giới hạn | Điều được sàng lọc | Điều `budget_exhausted` | Trạng thái báo cáo |
|---|---|---|---|
| 12 | 6 | 2 | incomplete |
| 24 | 8 | 0 | complete (dùng 16) |
| 36 | 8 | 0 | complete |
| 60 | 8 | 0 | complete |

Điều chưa tới lượt: `screening_status=incomplete`, lý do `budget_exhausted`, không bao giờ `complete` (test khẳng định; thêm test
overrun, provider_error, items_rejected hiện có và mới). Điều dài nhiều cửa sổ hoặc có tham chiếu tiêu thụ nhiều hơn 2 request.
**Đề xuất budget demo: 24** (đủ 8 điều với biên cho cửa sổ phụ/tham chiếu; tối đa hợp đồng 20 điều cần ~40–60). Chưa đổi budget live.

## 6. Kết quả test

- Test mới: 21/21 đạt. Test bị ảnh hưởng (`test_retrieval_ipc`, `test_risk_heldout_v2_eval`, mới): 148 đạt.
- Toàn bộ backend: 3383 đạt, 158 lỗi, 20 bỏ qua (30 phút).
- **Baseline trên HEAD sạch** (`git archive HEAD`, cùng máy, cùng Python): 156 lỗi trong các file đó; 156 lỗi giống hệt. Nguyên nhân chủ đạo ở cả hai:
  `RuntimeError: Workspace root ACL must allow only the service identity, SYSTEM and administrators` (85 lần) — môi trường Windows/thư mục tạm,
  không liên quan thay đổi này. Hai lỗi chỉ có ở cây đã sửa: `test_every_first_party_dependency_is_covered...` (đã sửa bằng phân loại
  loại trừ ở trên, nay đạt) và `test_a_hung_database_call_is_abandoned...` (đạt khi chạy riêng và trong lần chạy lại; khả năng cao là nhạy với tải).
- `ruff check app scripts ...` sạch; `pip check` sạch; `git diff --check` sạch.
- Giới hạn: 156 lỗi nền (ACL, mocks 500) chưa được sửa nên tôi không chứng minh được các test đó đạt trên cây đã sửa; chỉ chứng minh không có lỗi mới.
  Chưa kiểm thử thật với Gemini/Cloud (cấm trong phase này).

## 7. Việc hiệu năng nên làm tiếp (chưa làm)

1. Chạy **một** review live có telemetry (cần duyệt riêng: số lần, model, budget 24) để đo cơ cấu 193 s: thời gian chờ limiter vs provider.
2. Dựa số đo: tách bucket `count_tokens` (cần xác minh quota/semantics của Google trước), RPM theo quota thật, song song hóa có giới hạn theo điều,
   cache ACL (Windows), song song nhánh đọc DB. Chưa làm cái nào.
3. Lưu `rejections`/mã lỗi theo điều vào kết quả (hiện chỉ telemetry cục bộ).

## 8. Rủi ro còn lại

- Vẫn **không có giới hạn cứng tổng request/chi phí** (OCR, query, embedding nằm ngoài budget sàng lọc).
- Với giới hạn sàng lọc 12 có hiệu lực thật, 2/8 điều sẽ `incomplete` — cần chọn budget (đề xuất 24).
- Allowlist biến là thay đổi bảo mật nhỏ: mọi biến thêm vào là child đọc được; chỉ chứa số/cờ/đường dẫn telemetry.
- Telemetry ghi đĩa cục bộ (clause_id, review_id, thời gian); thư mục cần quyền riêng tư, giữ 7 ngày.
- 156 test nền lỗi do ACL/môi trường làm giảm độ tin cậy của CI cục bộ.

**Verdict: CLOUD_4F_CONFIG_TELEMETRY_VERIFIED** cho phần cấu hình và telemetry offline; chưa xác nhận tác động latency (cần đo live).
