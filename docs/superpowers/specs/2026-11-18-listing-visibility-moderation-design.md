# GAP-03 Hiện/Ẩn tin + GAP-04 Giao diện kiểm duyệt cho admin (design)

> Trạng thái: **Đề xuất, chờ owner duyệt (rà soát lần 2, 2026-11-18).** Gộp vì hai gap dùng chung mô hình 3 trục của listing (D-01, D-02). Migration 0020 và endpoint ảnh admin **chỉ được thực hiện sau khi owner duyệt rõ ràng**.
> Bằng chứng: [audit §1.3](2026-11-18-high-priority-gaps-audit.md#13-gap-0304--mô-hình-trạng-thái-đã-xác-minh). Hai PR riêng (xem roadmap).

## 1. Vấn đề và tác động
- Tin mới mặc định `landlord_visibility='hidden'`. Duyệt xong vẫn ẩn, và chủ trọ **không có nút** để bật → tin không bao giờ lên SafeRoom trừ khi ai đó gọi API bằng tay.
- Duyệt tin hiện phải dùng curl/SQL với token admin. Admin **không xem được ảnh** của version chờ duyệt vì không có route trả bytes ảnh cho admin.

## 2. Mô hình (đã có, giữ nguyên)
| Trục | Ai đổi | Giá trị | Nguồn |
|---|---|---|---|
| Trạng thái version | landlord (submit), admin (moderate) | `draft → pending_review → approved | rejected` | `0004…:276-300` |
| Hiển thị của chủ trọ | landlord | `visible | hidden` | `set_my_listing_visibility` `0004…:259-269` |
| Chặn khẩn | admin | `admin_blocked` | `set_listing_admin_block` `0001…:312` |
Công khai ⇔ có version `approved` làm `current_public_version_id` ∧ `visible` ∧ ¬`admin_blocked` (`public_room_versions` `0001…:357-364`).

---

## Phần A — GAP-03: Hiện/Ẩn tin (frontend-only)

### A1. Yêu cầu
- A-F1. Trên màn hình sửa tin (`CreateListingScreen`, đang hiện dòng trạng thái tại `:79`), chủ trọ thấy trạng thái hiển thị và **một** nút chuyển: "Hiển thị tin" khi `hidden`, "Ẩn tin" khi `visible`.
- A-F2. Nút có cả trước khi được duyệt. Câu giải thích lấy từ **bảng trạng thái A1.1** (một hàm thuần, không suy diễn trong component).
- A-F3. Khi `admin_blocked`: nút vô hiệu, câu "Tin bị quản trị viên tạm ẩn. Bạn không thể tự bật lại." (D-01).

#### A1.1 Bảng trạng thái hiển thị (ba trục tách biệt)
Đầu vào chỉ gồm: `admin_blocked`, `landlord_visibility`, `current_public_version_id` (có/không), `latest_version_status`. Trạng thái duyệt **không bao giờ** tự suy ra "công khai".

| # | admin_blocked | landlord_visibility | Có bản công khai | latest_version_status | Nhãn trạng thái (giữ `visibilityLabel`) | Câu giải thích | Nút |
|---|---|---|---|---|---|---|---|
| 1 | true | bất kỳ | bất kỳ | bất kỳ | Bị quản trị viên ẩn | Tin bị quản trị viên tạm ẩn. Bạn không thể tự bật lại. | không có |
| 2 | false | hidden | không | draft / pending_review / rejected / null | Đang ẩn | Tin sẽ không hiển thị kể cả khi được duyệt. | Hiển thị tin |
| 3 | false | visible | không | draft / pending_review / rejected / null | Chưa hiển thị công khai | Tin sẽ hiển thị ngay khi được duyệt. | Ẩn tin |
| 4 | false | hidden | có | approved | Đang ẩn | Tin đã được duyệt nhưng đang ẩn. Bấm "Hiển thị tin" để đăng công khai. | Hiển thị tin |
| 5 | false | visible | có | approved | Đang hiển thị công khai | Người thuê đang thấy tin này. | Ẩn tin |
| 6 | false | visible | có | pending_review / draft / rejected | Đang hiển thị công khai | Người thuê đang thấy bản đã duyệt trước đó; thay đổi mới chỉ hiển thị sau khi được duyệt. | Ẩn tin |
| 7 | false | hidden | có | pending_review / draft / rejected | Đang ẩn | Tin đang ẩn. Bản đã duyệt trước đó sẽ hiển thị lại khi bạn bấm "Hiển thị tin". | Hiển thị tin |

Hàng 6–7 phản ánh D-02 (bản đã duyệt cũ vẫn là bản công khai trong khi bản mới chờ duyệt). `withdrawn` xử lý như `draft`.
- A-F4. Sau khi bấm: gọi `POST …/show|hide`, dùng `ManagedListing` trả về làm state mới (không đoán); lỗi → giữ state cũ + thông báo an toàn.
- A-F5. Danh sách "Tin của tôi" (`LandlordRoomsScreen.tsx:121-122`) đã hiện `visibilityLabel`; chỉ cần nhận đúng dữ liệu mới khi quay lại (reload hiện có).

### A2. Non-goals
Nút trên từng thẻ danh sách; lưu trữ tin (`DELETE /landlord/listings/{id}` soft-archive); đổi backend.

### A3. Phương án
| Chủ đề | Phương án | Đề xuất |
|---|---|---|
| Khi nào cho bật | (a) mọi lúc (backend cho phép, không lộ gì trước duyệt); (b) chỉ khi đã `approved` | **(a)**: chủ trọ đặt sẵn ý định một lần; giải quyết đúng gốc "duyệt xong vẫn ẩn" mà không cần admin |
| Mặc định khi tạo | (a) giữ `hidden` (DB default); (b) tự gọi `show` sau khi tạo | **(a)**: không ngầm công khai; A-F2 nói rõ |

### A4. Lỗi và tình huống biên
404 (tin đã lưu trữ/không phải của mình) → "Không tìm thấy tin đăng này."; 403 (mất vai trò landlord) → câu sẵn có của luồng landlord; mạng/5xx → `describe` sẵn có của editor; bấm liên tiếp → nút `aria-disabled` khi đang gửi; request đến sau khi rời màn hình → bỏ qua (AbortController).

### A5. Tiêu chí chấp nhận
0. Mỗi hàng 1–7 của bảng A1.1 có một test đơn vị cho nhãn, câu giải thích và nút; nhãn danh sách (`LandlordRoomsScreen.tsx:121-122`) không đổi.
1. Chủ trọ bật "Hiển thị", admin duyệt → tin xuất hiện trong `GET /rooms` (kiểm tra thật cần owner cho phép).
2. "Ẩn tin" trên tin đang công khai → biến mất khỏi `GET /rooms` và `GET /rooms/{id}` trả 404 (đã có SQL smoke `0004_account_listing_api_smoke.sql`; test backend `test_listing_ownership_hidden_and_admin_block_are_separate`).
3. `admin_blocked` → nút vô hiệu, không request.
4. Kiểm thử mock: request đúng URL/method/token, dùng body trả về.

---

## Phần B — GAP-04: Giao diện kiểm duyệt cho admin

### B1. Yêu cầu
- B-F1. Người có vai trò `admin` (cấp bằng SQL, D-06: không tự cấp) thấy lối vào "Kiểm duyệt tin đăng" trong màn hình Tài khoản.
- B-F2. Hàng đợi version `pending_review`, cũ nhất trước (thứ tự backend `submitted_at,id`), 20/trang, "Tải thêm".
- B-F3. Chi tiết version: tiêu đề, mô tả, địa chỉ, tỉnh/quận/phường, giá, cọc, diện tích, tình trạng, ngày trống, tiện ích, chi phí (`costs[]` với `unknown` ≠ 0, D-09), **ảnh**.
- B-F4. Ba hành động: **Duyệt**, **Yêu cầu bổ sung** (`needs_more_info`), **Từ chối**. Hai hành động sau bắt buộc lý do 1–200 ký tự (`Text`, `schemas/listings.py:12`; `ModerationDecision` `:145-154`). Xác nhận trước khi gửi.
- B-F5. 204 → quay về hàng đợi, bỏ item. 409 `INVALID_STATE` → "Tin này đã được xử lý bởi người khác." + tải lại hàng đợi. 403 → "Tài khoản không có quyền quản trị." + về màn hình Tài khoản.
- B-F6. Màn chi tiết nói rõ: "Duyệt không làm tin hiển thị nếu chủ trọ đang ẩn tin." (liên kết GAP-03).

### B2. Non-goals (MVP)
Chặn khẩn/bỏ chặn (API có sẵn; dùng curl theo runbook tới khi cần UI); hàng đợi `approved/rejected`; xác minh danh tính (VER-*); dashboard số liệu; cấp vai trò admin qua UI; xem hợp đồng (D-11).

### B3. Thay đổi backend (cần duyệt)
**Endpoint mới**: `GET /api/v1/admin/listing-versions/{version_id}/images/{image_id}/content` → bytes JPEG/PNG, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`. Phụ thuộc cờ media như các route ảnh khác (`require_listing_media_enabled`).
- Router: thêm vào `api/v1/endpoints/listing_media.py` (cùng service/storage), dependency `require_admin` (`accounts.py:46`).
- Service: `ListingMediaService.admin_content(actor, version_id, image_id)` — kiểm tra định danh như `content()` (`services/listing_media.py:101-111`): content type, `upload_status`, kích thước ≤ 5 MiB, `storage_path == f"{owner_id}/{resource_id}/{file_id}/source.{ext}"`.
- **Migration `0020_admin_listing_version_image.sql`** (chỉ được viết/merge/áp dụng sau khi owner duyệt rõ ràng — xem Q2):
  - `public.get_admin_listing_version_image(p_actor_id uuid, p_version_id uuid, p_image_id uuid) RETURNS jsonb`, `LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=''`, không SQL động.
  - Bước 1: `PERFORM safenest_private.require_app_role(p_actor_id,'admin')` **trước mọi đọc** (lỗi `42501`).
  - Bước 2: một truy vấn duy nhất ràng buộc **cả ba khóa**: `listing_versions v (v.id=p_version_id AND v.status <> 'draft')` ⋈ `listing_images i (i.id=p_image_id AND i.listing_version_id=v.id)` ⋈ `listing_media m (m.storage_path=i.storage_path AND m.listing_id=v.listing_id AND m.upload_status='ready')`. Ràng buộc `m.listing_id=v.listing_id` chặn trường hợp hai listing trỏ cùng `storage_path` (mẫu `get_public_room_image`, `0007…:118-120`). `draft` bị loại: admin chỉ cần xem bản đã gửi (giảm phạm vi so với `get_listing_moderation_version`, vốn trả cả draft — giữ nguyên function đó, ghi nhận là khác biệt).
  - Không thấy → `P0002` (không phân biệt "sai version", "sai ảnh", "chưa ready" để không lộ cấu trúc).
  - Trả `safenest_private.listing_file_projection(m)` (cùng projection với route owner/public, không thêm trường).
  - `REVOKE ALL ON FUNCTION … FROM PUBLIC,anon,authenticated,service_role; GRANT EXECUTE … TO service_role` (mẫu `0004…:347-348`). Không đổi bảng, RLS, policy hay grant bảng.
  - SQL smoke `migrations/tests/0020_…_smoke.sql`: admin đọc được; landlord (kể cả chủ tin) `42501`; ảnh của version B gọi dưới version A `P0002`; version `draft` `P0002`; media khác listing cùng path `P0002`; media `pending` `P0002`; role `anon`/`authenticated` không có quyền EXECUTE.
- Không đổi RLS (bảng vẫn deny-all, truy cập qua RPC service-role).
- API contract: thêm một dòng vào §admin của `API_CONTRACT.md` trong cùng PR (thay đổi hợp đồng ⇒ owner duyệt).

### B4. Frontend
- `Screen` thêm `'admin-moderation'`, path `/admin/moderation` (`navigation.ts:9-30`). Guard chỉ là UX; quyền thật ở backend (comment `navigation.ts:3-4`).
- **Điều hướng theo vai trò** (sửa hành vi hiện tại "admin-only → role-selection", đang được cố định ở `tests/lib/navigation.test.ts:44`; đổi assertion là thay đổi có chủ đích của GAP-04):

| Vai trò | Yêu cầu | Kết quả |
|---|---|---|
| chỉ `admin` | `admin-moderation` | `admin-moderation` |
| chỉ `admin` | màn shell bất kỳ (`home`, `safe-room`, `contracts`, `landlord-*`, `account`), public-auth, `role-selection` | `admin-moderation` (landing của admin-only) |
| `admin` + `tenant`/`landlord` | `admin-moderation` | `admin-moderation` |
| `admin` + `tenant`/`landlord` | màn khác | như hôm nay (shell theo vai trò) |
| không có `admin` | `admin-moderation` | landing như hôm nay (`role-selection` nếu không có vai trò nào) |
| chưa đăng nhập | `admin-moderation` | `onboarding` (preview không mở được màn admin) |

  Tài khoản admin-only không vào `account`/`role-selection` (các màn đó gắn với thanh điều hướng tenant/landlord). Vì vậy màn admin **tự có** nút "Đăng xuất" (dùng `signOut` hiện có của `App.tsx`) và, khi người dùng còn vai trò shell, liên kết "Về ứng dụng" (`landingFor`). Không cho admin-only tự kích hoạt tenant/landlord từ màn admin (non-goal).
- API client mới `frontend/src/lib/api/adminApi.ts` theo mẫu `createLandlordApi`: `listPendingVersions`, `getVersion`, `moderate`, `getVersionImageBlob`. Tái dùng `parseVersion`/parser của `landlordApi.ts` cho `ManagedVersion` (export nếu chưa export).
- Màn hình `frontend/src/features/admin/AdminModerationScreen.tsx` (hàng đợi + chi tiết trong một screen, state cục bộ). Ảnh: blob → object URL, thu hồi khi rời (mẫu `getMediaBlob` + comment `landlordApi.ts:231`).

```mermaid
sequenceDiagram
    participant A as Admin UI
    participant B as Backend
    A->>B: GET /admin/listing-versions?status=pending_review
    B-->>A: items[]
    A->>B: GET /admin/listing-versions/{vid}
    B-->>A: ManagedVersion (images[].id)
    A->>B: GET /admin/listing-versions/{vid}/images/{iid}/content (mới)
    A->>B: POST /admin/listing-versions/{vid}/moderation {decision, reason?}
    B-->>A: 204 | 409 INVALID_STATE | 403
```

### B5. Phương án
| Chủ đề | Phương án | Đề xuất |
|---|---|---|
| Ảnh | (a) endpoint admin mới + migration; (b) duyệt không xem ảnh; (c) dùng route owner bằng service key | **(a)**. (b) duyệt mù nội dung có rủi ro; (c) bỏ qua kiểm tra quyền (cấm bởi D-06/AGENTS) |
| Nơi đặt UI | (a) màn hình trong app hiện tại; (b) app admin riêng | **(a)**: không thêm build/deploy; guard backend là đủ |
| Ba hay hai hành động | (a) 3 (backend hỗ trợ `needs_more_info`); (b) chỉ duyệt/từ chối | **(a)**: không tốn thêm backend; lý do giúp chủ trọ sửa |

### B6. Bảo mật
- Hai lớp độc lập: `require_admin` (FastAPI, `accounts.py:46` → `service.require_role`) **và** `require_app_role` (SQL). Actor luôn lấy từ JWT đã xác minh (`get_current_user_id`); không tham số nào từ client mang actor/role.
- Endpoint ảnh: path chỉ chứa `version_id`, `image_id` (UUID, FastAPI kiểm kiểu); service tái kiểm định danh projection (content type JPEG/PNG, `upload_status`, ≤ 5 MiB, `storage_path == f"{owner_id}/{resource_id}/{file_id}/source.{ext}"`) **trước** khi tải bytes; lỗi kiểm → lỗi an toàn, không tải.
- Response: `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Content-Type` từ projection đã kiểm.
- Không có nhánh frontend nào cấp quyền. Admin chỉ thấy dữ liệu listing đã gửi duyệt, không thấy hợp đồng (D-11).
- Hành động kiểm duyệt ghi `listing_moderation_logs` (actor, action, reason). Xem ảnh không ghi audit (dữ liệu dự định công khai) — owner có thể yêu cầu thêm sau.
- **Review bảo mật độc lập bắt buộc** cho B3a (migration + endpoint) và cho phần guard/điều hướng của B3b, bởi một subagent riêng, trước khi PR rời Draft.

### B7. Tiêu chí chấp nhận
1. Tài khoản không có `admin`: mở `/admin/moderation` → về landing; gọi API trực tiếp → 403. Tài khoản chỉ có `admin`: đăng nhập → vào thẳng màn kiểm duyệt (không qua chọn vai trò), đăng xuất được từ màn đó.
2. Admin thấy hàng đợi, mở chi tiết, thấy ảnh.
3. Duyệt → 204, item biến mất; duyệt lại cùng version (tab khác) → 409 → câu B-F5.
4. Từ chối/yêu cầu bổ sung không có lý do → nút gửi vô hiệu; lý do > 200 ký tự bị chặn ở client và 422 ở server.
5. Endpoint ảnh: non-admin 403 (kể cả chủ tin); version/ảnh không khớp 404; ảnh của version khác 404; version `draft` 404; projection sai định danh → không tải bytes.
6. Migration 0020 chỉ thêm function; SQL smoke đạt trên DB local. Áp dụng lên Cloud **chỉ khi owner duyệt**, theo quy trình MCP của AGENTS.md.

## Câu hỏi mở (owner)
- Q1: Duyệt câu chữ A-F2/A-F3/B-F5/B-F6.
- Q2 **(blocker B3a)**: Duyệt rõ ràng migration 0020 (nội dung function ở B3) và endpoint mới (thay đổi API contract). Duyệt việc viết code ≠ duyệt áp dụng lên Cloud: áp dụng cần lần duyệt thứ hai (plan Task 6).
- Q5: Chấp nhận thay đổi hành vi điều hướng cho admin-only (B4) — đổi test `navigation.test.ts:44`.
- Q3: Ai là admin và cấp thế nào (đề xuất: SQL theo runbook, ghi lại trong `MVP_RECOVERY_RUNBOOK.md`).
- Q4: Có cần UI chặn khẩn ngay không (đề xuất: chưa).
