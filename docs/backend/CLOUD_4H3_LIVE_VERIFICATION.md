# Cloud-4H.3 — Xác minh live limiter (2026-11-10): chưa có kết luận

**Verdict: `BLOCKED`** — không phải do lỗi mã, mà vì lần chạy live duy nhất được phê duyệt dừng ở request Gemini đầu tiên, nên limiter mới **chưa được kiểm chứng trên Cloud**. Không tự chạy lại.

## Preflight (đạt)
- PDF đã che SHA-256 `a050a775296f…`; đúng project (review trước và namespace Legal RAG có mặt; 18 migration; 5.548 chunk / 20 văn bản / 0 eligible); 0 job mở; không có worker/API/dev server.
- `models.get`: 4 model khả dụng; cả ba đều hỗ trợ `countTokens`.
- Config launcher, cha = con (`verify_child_settings` ok): Flash Lite 15 RPM / 50.000 TPM, embedding 100 / 30.000, `countTokens` 60 RPM, screening 24, concurrency 2, timeout truy xuất 20 s, `REVIEW_MAX_ATTEMPTS=1`.
- Test: 70/70 (runtime, config/telemetry, concurrency, 4H.2); `ruff` sạch; `git diff --check` sạch; không thấy secret trong diff.
- Chủ dự án phê duyệt riêng đúng một lần chạy.

## Lần chạy live
Review `8909f48a-c50d-4222-8a01-d57df5787314`: 1 upload (`POST contracts` 201), 1 review (202), 1 job, 1 chu kỳ worker (02:28:07 → 02:28:30 UTC, exit 0).

| | Kết quả |
|---|---|
| Request Gemini | **1** (OCR trang 1, `generate_content`, bucket `model`, giới hạn 15/50.000) |
| Kết quả request | lỗi sau 9,6 s: `google.genai.errors.ServerError` → `provider_unavailable` (retryable); `limiter_wait_ms=0` |
| HTTP 429 | 0 |
| Retry | 0 (launcher đặt `GEMINI_OCR_MAX_ATTEMPTS=1`, `REVIEW_MAX_ATTEMPTS=1`) |
| Review | `failed`, `PIPELINE_ERROR`; job `failed`; không có báo cáo |
| `countTokens` | 0 request — bucket mới **không được dùng tới** |

Lỗi là 5xx phía Google ở request đầu tiên, khi mọi cửa sổ limiter còn trống ⇒ không liên quan tới thay đổi 4H.2, và cũng không chứng minh được gì về nó. Telemetry mới (`endpoint`, `quota_bucket`, `rpm_limit`, `tpm_limit`) ghi đúng ở dòng duy nhất này; `http_status` của lỗi OCR là `null` (bộ phân loại OCR không điền).

Phase 2 (rate limit), Phase 3 (chất lượng, frontend) và so sánh với Cloud-4H.1: **không có dữ liệu**.

## Sau chạy
Review 5 (4 `needs_attention` + 1 `failed`), contract 6, job: 4 `succeeded` + 1 `failed`, 0 job mở; corpus và `independent_citation_eligible` không đổi. API, dev server, Chrome đã tắt.

## Ghi nhận cho release
Với cấu hình một-lần-thử của launcher, **một lỗi 5xx tạm thời của Gemini làm hỏng cả review**. Cấu hình deploy cần quyết định số lần thử OCR / số lần thử job (đánh đổi với chi phí); đây là quyết định của nhóm, chưa được chốt ở đây.

## Bước tiếp theo
Cần phê duyệt mới cho một lần chạy lại y hệt (cùng PDF, cùng launcher). Tiêu chí đạt như Cloud-4H.2 mục 9: 0 lỗi 429, có dòng `quota_bucket=count_tokens`, `limiter_wait_ms` inference ≈ 0.
