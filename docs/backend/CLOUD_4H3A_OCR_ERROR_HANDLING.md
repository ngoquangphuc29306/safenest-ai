# Cloud-4H.3a — Xử lý lỗi provider ở OCR (2026-11-10)

**Verdict: `CLOUD_4H3A_OFFLINE_READY`.** Chỉ offline. Không gọi Gemini, không chạy worker, không tạo review Cloud, không migration/RLS, không sửa corpus/model/RPM, không bật retry cho launcher live, không commit/push.

## 1. Vì sao telemetry OCR không có HTTP status
`gemini_ocr._classify_provider_error` đã đọc được mã (`exc.code` của `google.genai.errors.APIError`, hoặc `status_code`, hoặc `response.status_code`) để chọn category, nhưng `_runtime_failure` tạo `RequestFailure(category, retryable, retry_after)` và **bỏ tham số thứ tư `http_status`**. Runtime và telemetry vốn đã có trường này (các adapter suy luận điền đủ); chỉ OCR không truyền.

## 2. Cơ chế retry: trước và sau
OCR **đã có** retry trong `GeminiRuntime.request` (một vòng duy nhất, không chồng lớp): chỉ lỗi `retryable`, backoff `initial × 2^(n-1)` chặn bởi `max_backoff`, nhân jitter 0,5–1,5, mỗi lần thử đi lại qua rate limiter, không ngủ sau lần cuối. Review ở Cloud-4H.3 hỏng vì launcher đặt `GEMINI_OCR_MAX_ATTEMPTS=1` **và** `REVIEW_MAX_ATTEMPTS=1` — là cấu hình, không phải thiếu mã.

| | Trước | Sau |
|---|---|---|
| HTTP status trong telemetry OCR | luôn `null` | mã thật (429/500/502/503/504/400/401/403…); `null` với timeout/lỗi mạng |
| 401 / 403 | `provider_invalid_response` (không retry) | `provider_auth_failed` (không retry) |
| `Retry-After` từ provider | dùng nguyên giá trị | chặn trên 60 s (một cửa sổ limiter) |
| Lỗi đã phân loại (`OcrProviderError`) đi qua runtime | phân loại lại thành `provider_invalid_response` | giữ nguyên category |
| Số lần thử, backoff, limiter, provenance mỗi lần thử | — | không đổi |

Không đổi: 408/429/5xx/timeout/lỗi mạng → retry; 400 → `provider_request_invalid` / `provider_api_key_invalid`; hết lần thử với lỗi tạm thời → `TransientAIError` ở adapter; một trang lỗi ⇒ không có kết quả OCR nào được ghi (test có sẵn `test_partial_provider_failure_does_not_persist_any_result`).

## 3. Tệp đã sửa
- `backend/app/integrations/ai/gemini_ocr.py` (+18/−8): `OcrProviderError.http_status`, `provider_auth_failed`, `MAX_RETRY_AFTER_SECONDS`, `_runtime_failure` truyền status.
- `backend/app/tests/ai/test_cloud4h3a_ocr_retry.py` (mới, 18 test).

## 4. Kết quả test
- Mới **18/18** (exception thật của `google-genai` 2.33.0, transport giả, đồng hồ ảo): thành công lần đầu; 500/502/503/504 rồi thành công; 5xx cả hai lần (đúng 2 request, không có lần thứ ba); 400/401/403/404 không retry; 429 theo `Retry-After` và vẫn qua limiter; `Retry-After` quá lớn bị chặn; timeout và lỗi mạng; retry không vượt RPM; thời gian OCR xấu nhất nằm trong timeout review; telemetry ghi đúng status và không chứa khóa, thông điệp provider, byte trang hay văn bản OCR.
- Toàn bộ backend: **3.705 đạt, 20 bỏ qua, 4 lỗi**:
  - 3 lỗi `test_legal_reasoning_risk_heldout` — baseline, có trên `HEAD` sạch (đã chứng minh ở Cloud-4H.2).
  - 1 lỗi `test_real_legal_rag_performance::test_many_clauses_scale_serially_with_the_clause_count` — test đo thời gian; đạt ở lần chạy toàn bộ trước và đạt khi chạy lại riêng (67/67 cùng nhóm OCR). Xếp loại: nhiễu do tải máy, không tái hiện.
- `ruff` sạch; `git diff --check` sạch.
- **Không có test riêng** cho "retry không tạo thêm contract/review/job": provider OCR không có handle database/Storage nên không thể tạo; đây là lập luận cấu trúc, không phải kết quả đo.
- **Deadline:** runtime không tự kiểm tra deadline giữa các lần thử (hành vi cũ). Chỉ có phép tính cận trên trong test, xem mục 6.

## 5. Cấu hình đề xuất cho demo (chưa áp dụng — cần chủ dự án duyệt)
| Biến | Hiện tại (launcher) | Đề xuất |
|---|---|---|
| `GEMINI_OCR_MAX_ATTEMPTS` | 1 | **2** |
| `GEMINI_OCR_INITIAL_BACKOFF_SECONDS` / `MAX` | 0,5 / 8,0 (mặc định) | giữ |
| `REVIEW_MAX_ATTEMPTS` | 1 | giữ 1 (không retry cả review) |
| `GEMINI_EMBEDDING_MAX_ATTEMPTS` | 1 | giữ (ngoài phạm vi) |

Sinh truy vấn đã có retry riêng theo cấu hình của nó; sàng lọc cố ý 1 lần thử (lỗi ⇒ điều khoản incomplete, không hỏng review). Sau thay đổi này, OCR và embedding là hai chặng mà một lỗi tạm thời còn làm hỏng cả review; đề xuất chỉ xử lý OCR.

## 6. Request và chi phí tăng thêm (xấu nhất)
- +1 request `generateContent` cho mỗi trang ⇒ hợp đồng 2 trang: tối đa **+2 request** (46 → 48), chỉ khi lần đầu lỗi tạm thời.
- Slot inference trên 3.1-flash-lite: 10 → tối đa 12, vẫn dưới 15 RPM ⇒ không thêm chờ limiter.
- Token: mỗi lần thử giữ chỗ 8.192 TPM; một lần thử lỗi 5xx thường không sinh output. Không có bảng giá trong cấu hình nên **không quy ra tiền được**.
- Thời gian xấu nhất của OCR: 2 trang × (2 × 30 s timeout + 12 s backoff) = 144 s, trong giới hạn 600 s của review.

## 7. Checklist chạy lại Cloud-4H.3 (cần phê duyệt riêng)
1. Chủ dự án duyệt `GEMINI_OCR_MAX_ATTEMPTS=2` trong launcher (ngoài repo; `backend/.env` không đổi).
2. Preflight như Cloud-4H.3: SHA PDF, project, 0 job mở, 0 worker, `models.get`, config cha/con.
3. Đúng 1 upload, 1 review, 1 chu kỳ worker, `REVIEW_MAX_ATTEMPTS=1`.
4. Tiêu chí limiter: 0 lỗi 429; có dòng `quota_bucket=count_tokens`; `limiter_wait_ms` inference ≈ 0.
5. Nếu OCR lỗi: telemetry phải có `http_status`; nếu lỗi cả hai lần thì dừng và báo cáo, không chạy lại.
6. Tắt API/dev server/Chrome, kiểm tra bất biến DB.

## Rủi ro còn lại
- Chưa kiểm chứng live: cả limiter 4H.2 lẫn thay đổi này.
- Embedding vẫn 1 lần thử trong launcher.
- Không theo dõi RPD; limiter theo process (một worker).
- Review `8909f48a…` trạng thái `failed` còn trên Cloud (dữ liệu thử).
