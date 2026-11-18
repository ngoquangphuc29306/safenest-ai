# High-priority functional gaps — Verification & cross-feature analysis

> Tài liệu **lập kế hoạch**. Không thay đổi code, API contract, schema hay quyết định kiến trúc.
> Mọi lựa chọn ghi "Đề xuất" là đề xuất chưa được duyệt (AGENTS.md). Quyết định đã duyệt dẫn nguồn `DECISION_LOG.md`.

| Mục | Giá trị |
|---|---|
| Ngày | 2026-11-18 |
| Revision phân tích | `origin/dev` = `800ad0a` (Merge PR #33), working tree sạch trừ `SAFENEST_SESSION_CONTEXT.md` (chưa theo dõi) |
| Nhánh tài liệu | `docs/high-priority-gaps-plans` (tạo từ `dev`, chưa commit/push) |
| Phạm vi | GAP-01, GAP-02, GAP-03, GAP-04, GAP-06. **GAP-05 (retry/Idempotency-Key, I-1) đã được owner loại khỏi phạm vi ngày 2026-11-18.** Theo yêu cầu rà soát lần 2 (2026-11-18), **cách Gemini xử lý dữ liệu, tier API và billing nằm ngoài phạm vi lập kế hoạch**; các sự thật quan sát được vẫn giữ ở §1.2 để không mất thông tin. |
| Rà soát | Lần 1: tạo 11 tài liệu. Lần 2 (cùng ngày): tinh chỉnh theo review owner; xem "Lịch sử sửa đổi" cuối tài liệu roadmap |
| Phương pháp | Đọc code backend (endpoint → service → repository → SQL migration), frontend (screen → hook → API client), workflow CI, tài liệu quyết định. Không truy vấn Supabase/Render/Vercel/GitHub settings. Không gọi Gemini. |

## 1. Verification matrix

| Gap | Trạng thái | Bằng chứng | Frontend | Backend | DB/RLS | Rủi ro | Phụ thuộc |
|---|---|---|---|---|---|---|---|
| GAP-01 Xóa hợp đồng | **Confirmed** (thiếu tích hợp frontend; backend đầy đủ) | `features/contracts/LiveContractsScreen.tsx:14` `onRemove={() => undefined}`; nút xóa chỉ render khi `import.meta.env.DEV && preview` (`SavedContractsScreen.tsx:101-105`), `requestRemoval` thoát ngay khi không DEV (`:51`). Backend `DELETE /contracts/{id}` (`api/v1/endpoints/reviews.py:156-160`) → `request_contract_deletion` (`migrations/0005…:362-387`, bọc ở `0014…:376-383`) | Thêm client `deleteContract`, nút + xác nhận trên thẻ lịch sử, trạng thái | Không cần đổi | Không cần đổi | Cao (quyền riêng tư: người dùng không xóa được dữ liệu nhạy cảm) | Không |
| GAP-02 Thông báo dữ liệu / G-PRIV | **Confirmed**, phần cổng phát hành **Changed** | `pages/dataNotice.ts:8,15` `status:'demo'`, `policyUrl:null`; `isNoticeReleasable` chỉ được gọi trong test (`tests/lib/data-notice.test.ts:42-43`, bị skip trừ `RELEASE_GATE=1`); `vite.config.ts` không có gate. Nhánh `fix/privacy-notice-release-gate` **không còn** ở local lẫn origin (đã kiểm `git branch`, `git ls-remote`) | Gate build + nội dung | Không bắt buộc (xem thiết kế) | Không | Cao (công bố sai/thiếu về xử lý dữ liệu) | Nội dung thông báo đã duyệt + URL chính sách thật (owner) |
| GAP-03 Hiện/Ẩn tin | **Confirmed** (thiếu tích hợp frontend; backend đầy đủ) | Backend `POST /landlord/listings/{id}/hide|show` (`listings.py:91-98`) → `set_my_listing_visibility` (`0004…:259-269`, khóa theo owner qua `lock_owned_listing` `0007…:17-26`, không chạm admin block). `createLandlordApi` không có method show/hide (`lib/api/landlordApi.ts:198-238`). Nhãn đã có (`features/landlord/listingStatus.ts:22-30`) | API method + nút | Không cần đổi | Không cần đổi | Trung bình (tin đã duyệt không lên công khai) | Không; GAP-04 để có tin `approved` khi test thật |
| GAP-04 Admin kiểm duyệt | **Partially Confirmed**: API kiểm duyệt có, **UI thiếu hoàn toàn**, **backend thiếu endpoint xem ảnh cho admin** | `admin_router` (`listings.py:101-136`): queue, detail, moderation, emergency hide/unhide. `moderate_listing_version` (`0004…:276-300`) kiểm `admin`, chỉ nhận version `pending_review`, ghi `listing_moderation_logs`. `get_listing_moderation_version` (`0004…:331-346`) trả `images[].id` nhưng **không route nào trả bytes ảnh cho admin** (`listing_media.py`: chỉ owner `:68-79` và public `:87-98`). Frontend: `AppRole` có `admin` (`accountApi.ts:10`) nhưng `navigation.ts` không có screen admin; admin-only account → `role-selection` (`navigation.ts:112`), hành vi này được **test cố định** (`tests/lib/navigation.test.ts:44` "admin alone is not a shell role") | Màn hình admin mới | Endpoint ảnh admin mới | **Migration mới** (function đọc ảnh theo version với kiểm `admin`) | Cao (kiểm duyệt mù ảnh; hiện duyệt bằng curl/SQL) | GAP-03 (tin duyệt xong vẫn `hidden`) |
| GAP-06 Frontend CI | **Confirmed** + phát hiện thêm | `.github/workflows/frontend-ci.yml:3-13` chỉ `main`; `:27-30` Node 20; `:37-38` chỉ `npm run lint`. `package.json` **không có script `test`** (`:6-10`); test chạy bằng `node --test --experimental-strip-types` cần Node ≥ 22.6 → **không chạy được trên Node 20**. Không có khối `permissions`. Backend CI chạy PR → `dev`,`main` (`backend-ci.yml:9-10`) | Workflow + script | Không | Không | Trung bình (PR vào `dev` = production theo hướng dẫn, không có cổng) | Không; nên làm trước để bảo vệ các batch khác |

### 1.1 GAP-01 — chi tiết đã xác minh

Ngữ nghĩa xóa ở backend (đọc SQL, **chưa chạy trên Cloud**):

1. `request_contract_deletion` (khóa `contracts FOR UPDATE`): idempotent theo `(requester, contract)` — gọi lại trả **cùng** `deletion_id` (`0005…:367-369`); đặt `deletion_status='deletion_requested'`; tạo `data_deletion_requests`; đặt mọi `contract_reviews` của hợp đồng sang `cancelled/REVIEW_CANCELLED` và `result_json=NULL`; hủy `review_jobs` đang `queued|running|retry_wait`, job đang chạy được đặt `quiescence_until = lease_expires_at`; ghi `audit_logs`. 0014 bổ sung: đóng `review_runs`/`review_component_calls` đang chạy.
2. Đọc bị chặn ngay: `list_my_contracts`, `get_my_contract`, `get_my_review` đều yêu cầu `deletion_status='active'` (`0005…:187-201,215-218`) → API trả 404 `RESOURCE_NOT_ACCESSIBLE` (`services/operations.py:23-26`).
3. Worker vòng lặp gọi `deletion_once()` sau `review_once()` (`scripts/run_contract_worker.py:95-97`). `claim_contract_deletion` (`0010…:114-144`) chờ tới khi không còn `review_executions` chưa release **và** hết `quiescence_until` (tối đa thời lượng lease, `REVIEW_LEASE_SECONDS=1300` theo `CLOUD_5_1_RENDER_FREE.md:40`).
4. Worker kiểm manifest (`workers/contracts.py:251-262`), dọn workspace, xóa từng object Storage: **file gốc** + mọi `extracted_text_path`. Chỉ khi tất cả thành công mới `finish_contract_deletion(success=true)` xóa hàng `contract_extractions`, `review_jobs`, `contract_reviews`, `contracts`, `review_report_provenance`, `review_component_calls`, `review_runs`, `review_executions`.
5. Thất bại: tối đa 3 lần, cách 30 s; sau đó `deletion_status='deletion_failed'`, request `failed/DELETION_FAILED`. Hợp đồng vẫn **ẩn** khỏi người dùng nhưng dữ liệu **còn** → cần xử lý vận hành.

Hành vi lặp lại / đồng thời (đọc SQL `0005…:362-372`): `request_contract_deletion` khóa hàng `contracts` rồi mới tìm `data_deletion_requests` → hai request đồng thời bị tuần tự hóa và cùng nhận **một** `deletion_id`. Vì bản ghi `data_deletion_requests` được giữ lại sau khi hoàn tất, gọi `DELETE` lần nữa **sau khi đã xóa xong** vẫn trả **202 cùng id** (không phải 404). 404 chỉ xảy ra khi hợp đồng không thuộc người gọi, chưa `ready`, hoặc chưa từng có yêu cầu xóa mà đã không còn `active`.

**202 ≠ đã xóa vật lý.** 202 nghĩa là: đọc bị chặn, review bị hủy, yêu cầu được ghi. Xóa vật lý xảy ra sau, khi worker claim được (sau `quiescence_until` của review đang chạy) và tất cả object Storage xóa thành công; kết quả chỉ thấy qua `GET /deletion-requests/{id}` (`accepted → processing → completed | failed`).

Phân trang lịch sử: `GET /contracts` dùng `limit/offset` sắp `created_at DESC` (`0005…:199-201`); hook giữ `loaded.current = offset + entries.length` (`useContractHistory.ts:51`). Xóa một mục đã tải làm mọi mục sau dịch lên 1 → lần "Tải thêm" kế tiếp **bỏ sót đúng 1 hợp đồng** nếu offset không giảm theo. Một upload mới ở tab khác đẩy danh sách xuống → có thể **trùng 1 mục** khi tải thêm.

Còn lại sau khi xóa (theo thiết kế, metadata không chứa nội dung): `data_deletion_requests` (tombstone), `audit_logs`, `idempotency_keys`. Không thuộc phạm vi backend: bản sao phía nhà cung cấp (Gemini), backup Supabase (`DATA_RETENTION.md` §6 chưa tick).

Báo cáo **không** phải tài nguyên riêng: là `contract_reviews.result_json` của hợp đồng; không có API xóa riêng một báo cáo.

Hạn chế khác đã xác minh: hợp đồng `upload_status <> 'ready'` (upload dở) không xóa được qua API (`0005…:370`) và không hiện trong danh sách — chỉ `scripts/recover_pending_uploads.py` xử lý. Khi `MVP_REVIEW_API_ENABLED=false`, `DELETE` trả 503 (`reviews.py:31-34` → `require_enabled`).

Test backend đã có: `test_review_lifecycle.py::test_deletion_immediately_blocks_reads_history_and_new_work_before_cleanup` (`:292`), `test_contract_worker.py::test_deletion_manifest_is_validated_before_any_storage_removal` (`:288`), `::test_deletion_only_completes_after_all_objects_succeed` (`:303`), `::test_deletion_does_not_complete_with_active_or_unknown_private_workspace` (`:320`), `::test_worker_cannot_persist_after_delete_or_lease_loss` (`:193`); SQL smoke `migrations/tests/0005_contract_review_lifecycle_smoke.sql`. **Chưa chạy trong đợt này.**

### 1.2 GAP-02 — luồng dữ liệu đã xác minh

| Dữ liệu | Đi đâu | Bằng chứng |
|---|---|---|
| File gốc (PDF / JPG / PNG ≤ 20 MiB) | Supabase Storage private | `services/contracts.py`, `integrations/supabase/contract_storage.py` (từ chối bucket public, theo audit 15/11) |
| Bytes từng trang (ảnh trang PDF render, hoặc ảnh gốc khi upload ảnh) | **Gemini** (`generate_content`, `Part.from_bytes`) | `integrations/ai/gemini_ocr.py:229-237` |
| Văn bản điều khoản (OCR) | Gemini — sinh truy vấn pháp lý và sàng lọc rủi ro | `integrations/ai/gemini_legal_queries.py:187`, `gemini_legal_reasoning.py:348` |
| Văn bản truy vấn | Gemini Embedding | `integrations/ai/gemini_embedding.py` |
| Văn bản OCR trích xuất | Storage private (`extracted_text_path`) | `0005…:425` |
| Báo cáo | DB `contract_reviews.result_json` | `0005…:327` |
| Xác nhận đã đọc thông báo | **Chỉ state React**, không gửi server | `ContractReviewFlow.tsx:64`, `startGate.ts:26` |

Thời hạn lưu: **không có job TTL**; dữ liệu còn đến khi người dùng xóa (GAP-01). EXIF của ảnh một trang: theo session trước là được giữ — **Unverified trong đợt này**.

**Ngoài phạm vi lập kế hoạch (owner loại trừ ngày 2026-11-18, giữ lại làm ghi chú quan sát):** owner xác nhận ngày 18/11 rằng Google AI Studio hiển thị 15 RPM cho cả hai model, tức tài khoản đang ở **tier không trả phí**. Điều khoản Gemini API cho dịch vụ không trả phí có thể cho phép Google dùng nội dung gửi lên để cải thiện sản phẩm. Tài liệu này **không** khẳng định điều khoản hiện hành; owner phải đọc điều khoản Gemini API Additional Terms tại thời điểm phát hành. Nếu đúng như vậy, hợp đồng thuê nhà thật (họ tên, CCCD, địa chỉ) đang được gửi tới một dịch vụ có thể dùng chúng cho mục đích khác. Không có kế hoạch nào trong bộ tài liệu này xử lý điểm này; nó thuộc quyết định riêng của owner.

### 1.3 GAP-03/04 — mô hình trạng thái đã xác minh

```mermaid
stateDiagram-v2
    [*] --> draft: create_my_listing (landlord_visibility mặc định hidden)
    draft --> pending_review: submit
    pending_review --> approved: admin approved → current_public_version_id = version
    pending_review --> rejected: admin rejected / needs_more_info (reason bắt buộc)
    rejected --> [*]: landlord tạo version mới
    approved --> [*]: version bất biến (D-02)
```

Công khai ⇔ `current_public_version_id` trỏ tới version `approved` **và** `landlord_visibility='visible'` **và** `admin_hidden_at IS NULL` (view `public_room_versions`, `0001…:357-364`; D-01). Ba trục độc lập: trạng thái version (moderation), hiển thị do chủ trọ, chặn khẩn của admin. `set_my_listing_visibility` cho phép đặt `visible` **trước** khi được duyệt (không lộ gì vì view yêu cầu `approved`). Tin `archived` (`deleted_at`) bị `lock_owned_listing` từ chối.

Kiểm duyệt: `moderate_listing_version` khóa listing + version, từ chối khi version không còn `pending_review` (`23514` → HTTP 409 `INVALID_STATE`), nên duyệt hai lần đồng thời chỉ một lần thành công. Lý do bắt buộc với `rejected`/`needs_more_info` (cả schema `schemas/listings.py:145-154` và SQL). `needs_more_info` lưu version ở trạng thái `rejected` kèm lý do. Landlord đã thấy lý do (`CreateListingScreen.tsx:81`).

Thiếu cho admin: xem ảnh (không có route bytes), thông tin chủ trọ trong queue (cố ý — không cần cho MVP), UI.

## 2. Phân tích liên tính năng

| Liên kết | Nội dung | Hệ quả kế hoạch |
|---|---|---|
| GAP-01 ↔ GAP-02 | Nội dung thông báo phải mô tả đúng việc xóa: "đã nhận yêu cầu, đang xóa" chứ không phải "xóa ngay"; không hứa thời hạn trong backup hay phía Gemini | Câu chữ UI của GAP-01 và bản nháp thông báo GAP-02 dùng cùng ngữ nghĩa (mục 4 của mỗi thiết kế) |
| GAP-02 → mọi upload | G-PRIV là blocker phát hành cho upload hợp đồng, không phải cho listing | Gate chỉ áp lên luồng upload; không chặn GAP-03/04 |
| GAP-03 ↔ GAP-04 | Cùng mô hình `listing` 3 trục; admin duyệt xong tin vẫn `hidden` nếu chủ trọ chưa bật | GAP-03 làm trước; màn admin hiển thị trục hiển thị dạng chỉ đọc; nhãn dùng chung `listingStatus.ts` |
| GAP-06 → tất cả | Không có cổng CI cho `dev` | Làm đầu tiên hoặc song song đầu tiên |
| File chồng lấn | `App.tsx`, `navigation.ts`, `AccountScreen.tsx` (chỉ GAP-04); `listingStatus.ts` (chỉ GAP-03); `landlordApi.ts` (GAP-03 thêm method, GAP-04 chỉ export parser); `package.json` (chỉ GAP-06) | Rà soát lần 2: GAP-03 → GAP-04 chỉ là phụ thuộc kiểm thử thật, không phải phụ thuộc code (roadmap §2); GAP-06 merge trước các batch frontend |
| Database | Chỉ GAP-04 cần migration mới (`0020`) | Batch riêng, cần owner duyệt và áp dụng có kiểm soát lên Cloud |

## 3. Không thuộc phạm vi nhưng đã ghi nhận

- Thông báo timeout sai (`useLiveReview.ts:25` chặn nhánh `:29`) — trước gộp với GAP-05, nay để riêng.
- Upload `POST /contracts` không idempotent (hợp đồng trùng khi mất phản hồi) — thuộc GAP-05 đã bỏ.
- Test frontend trong checkout này: `node --test --experimental-strip-types "tests/**/*.test.ts"` → 304 tests, 294 pass, **8 fail**, 2 skipped; **cả 8 lỗi là `ERR_MODULE_NOT_FOUND`** (`@supabase/supabase-js`) vì checkout `E:\project\safenest-ai` chưa có `node_modules`. Không chạy `npm ci` theo ràng buộc không cài dependency. Đây không phải baseline hợp lệ; baseline trước đó ở worktree khác là 390 tests (388 pass) theo `SAFENEST_SESSION_CONTEXT.md`.

## 4. Giả định chưa kiểm chứng

- Migration 0001–0019 đã áp dụng đúng trên Supabase Cloud (không truy vấn).
- `MVP_REVIEW_API_ENABLED`, `LISTING_MEDIA_*` đang bật trên Render (API ảnh công khai được xác nhận bật ngày 17/11 theo session trước; các cờ khác chưa).
- Vercel Production Branch = `dev` (chỉ là hướng dẫn trong `CLOUD_5_3_STAGING_RELEASE.md`).
- Không có branch protection trên `dev` (không xem được cài đặt GitHub).
