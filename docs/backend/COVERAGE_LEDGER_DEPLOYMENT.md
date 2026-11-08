# Coverage Ledger v1.1 — triển khai và rollback

Trạng thái: **đề xuất, chưa triển khai lên Cloud**. Đã kiểm chứng chỉ trên stack Supabase local dùng một lần
(`scripts/verify_coverage_v1_1.py`, `scripts/test_local_mvp_http.py`). Thiết kế:
[spec](../superpowers/specs/2026-11-06-coverage-ledger-schema-v1-1-design.md). Hợp đồng API: [§8.4a](../api/API_CONTRACT.md).

## Thứ tự bắt buộc

1. **Worker tương thích** (code của nhánh này) chạy trước. Worker đọc `schema_version` từ task; thiếu trường → `1.0`.
   API GET/list đọc cả `1.0` và `1.1` (`VersionedContractReviewResponse`). Chỉ adapter Real Legal RAG tạo được coverage:
   worker chạy mock/fixture adapter mà nhận task 1.1 sẽ cho `failed`/`PIPELINE_ERROR` sau khi phân tích xong.
2. **Migration 0019** (`backend/migrations/0019_review_report_schema_v1_1.sql`), chạy bằng owner, một transaction,
   `lock_timeout=5s`. Nó: nới CHECK `schema_version IN ('1.0','1.1')`; thêm CHECK report 1.1 phải có object `coverage`;
   thay `create_contract_review` bằng một chữ ký duy nhất có `p_schema_version DEFAULT '1.0'` (giữ SECURITY DEFINER,
   `search_path=''`, EXECUTE chỉ `service_role`); `claim_review_job_v2` trả thêm `schema_version`. Không đụng
   `finish_review_job`, digest, provenance; không CASCADE. Dữ liệu 1.0 không bị sửa (digest giữ nguyên — đã kiểm local).
3. **Bật** `REVIEW_SCHEMA_VERSION=1.1` cho mọi process API. API đọc biến này lúc khởi động: phải restart.
   Bỏ trống hoặc `1.0` → API gửi RPC không có `p_schema_version` (tương thích trước 0019).

Không bao giờ bật `1.1` trước bước 2: RPC sẽ lỗi vì tham số chưa tồn tại.

## Rollback

- Bước 1: đặt `REVIEW_SCHEMA_VERSION=1.0` (hoặc bỏ) và restart API. Review 1.1 đã lưu vẫn đọc được, không bị hạ cấp.
- Chỉ khi **chưa từng lưu review 1.1** mới chạy `backend/migrations/rollbacks/0019_review_report_schema_v1_1_rollback.sql`.
  Nếu có bất kỳ dòng `schema_version='1.1'`, script dừng với SQLSTATE `55000` và không thay đổi gì (đã kiểm local: catalog
  không đổi, digest review 1.1 không đổi). Khi đó giữ 0019; worker/API mới vẫn phục vụ cả hai phiên bản.
- Rollback không xóa, không viết lại `result_json` nào.

## Cloud

Chưa áp dụng. 0019 cần được gộp vào đợt triển khai baseline đầu tiên (sau 0014/0017) với phê duyệt riêng, preflight
xác định project, sao lưu, và kiểm tra lại chữ ký hàm/grants sau khi chạy. Tài liệu này không cấp quyền thao tác Cloud.

## Kiểm chứng local (synthetic, không Gemini)

`python -m scripts.verify_coverage_v1_1 --out result.json` (từ `backend`, cần Docker + Supabase CLI) dựng stack riêng
`safenest-mvp-http-<hex>`, chạy: review 1.0 trước 0019 → 0019 → digest 1.0 không đổi → rollback khi chưa có 1.1 (catalog
khớp trạng thái trước 0019) → 0019 lại → review 1.1 Case B qua API thứ hai (Điều 2: `risk_rejected` / `incomplete` /
`items_rejected`, digest khớp, 1 dòng provenance) → draft coverage hỏng → `failed`/`PIPELINE_ERROR`, không có report →
list trả cả 1.0 và 1.1 → API 1.0 sau 0019 vẫn tạo 1.0 → rollback khi có 1.1 bị từ chối → xóa stack. Thoát 1 nếu bất kỳ
kỳ vọng nào sai. Đầu ra chỉ gồm trạng thái, mã, số đếm.

Giới hạn: AI là stub xác định chạy trong process (không qua child process); đường IPC được phủ bởi unit test.
Chưa kiểm chứng: Cloud, nhiều instance, PDF nhiều trang thật, model Gemini thật.
