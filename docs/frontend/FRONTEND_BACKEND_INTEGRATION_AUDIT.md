# SafeNest-AI — Audit Frontend trước khi tích hợp Backend + AI

Ngày 2026-11-08 · nhánh `integration/frontend` · HEAD `2faf39c` (merge Page A + Page B) · **chỉ audit, không sửa code, không dependency, không Git ghi**.
Môi trường: Windows 11, Node 24.15.0, npm 11.12.1, Chrome headless (DevTools protocol), không backend chạy, không Gemini, không Cloud.

Quy ước bằng chứng: **CODE** = đọc mã · **MEASURED** = đo trong trình duyệt thật (Chrome headless, giả lập mobile) · **LIVE-API** = gọi backend thật (không có mục nào trong audit này) · **NOT_RUN** = chưa thực hiện. Chrome headless giả lập kích thước/cảm ứng; không phải thiết bị thật, không có screen reader.

## 0. An toàn kho mã (Phase 0)

| Kiểm tra | Kết quả |
|---|---|
| Nhánh / HEAD | `integration/frontend` / `2faf39c merge(frontend): integrate pages A and B with unified navigation` |
| Merge đang dở? | **Không** (`MERGE_HEAD` không tồn tại; chủ repo đã hoàn tất merge) |
| `git status` | Chỉ 3 mục chưa theo dõi, không phải của audit: `.mcp.json`, `graphify-out/`, `docs/backend/BACKEND_AI_PRE_FRONTEND_AUDIT.md` |
| Sau audit | Cùng trạng thái, cộng file báo cáo này. `package.json`/`package-lock.json` không đổi (`npm audit` chỉ đọc). Server dev/preview/Chrome tự bật đã tắt (cổng 5199/5198/9333 không còn lắng nghe). |
| Lệch nhánh | Nhánh này **không chứa PR #8 của backend**: thiếu `docs/api/schemas/backend-mvp.openapi.json`, `docs/api/examples/review-v1.1.synthetic.json`, code Coverage Ledger. Tôi đọc chúng bằng `git show origin/dev:<path>` (chỉ đọc). Xem P0-5. |
| `AGENTS.md` | Root `AGENTS.md` (backend-centric) và `frontend/AGENTS.md` đã đọc; các điều áp dụng: không tự thêm dependency/đổi router/design system (§1), phân biệt mock và API thật (§5, §8), không bịa endpoint/field (§5). |

## 1. Tóm tắt điều hành

| Hạng mục | Kết luận |
|---|---|
| **Hoàn thiện giao diện** | **≈ 77 %** (24/31 tính năng; cách tính ở §3.2). Gần đủ màn hình cho cả người thuê và chủ trọ, bố cục mobile ổn (không tràn ngang ở 4 cỡ màn hình). |
| **Tích hợp backend** | **≈ 4 %**: 1/24 tính năng có backend phục vụ được và có gọi API thật (`GET /api/v1/rooms` ở SafeRoom); **1/53** operation của OpenAPI; **0** tính năng đã kiểm chứng với backend chạy thật. |
| Xác thực | **Chưa có** (không Supabase client, không phiên, không token; Login/Register/Forgot chỉ là biểu mẫu). Màn hình sau đăng nhập chỉ vào được ở chế độ xem thử (`VITE_ENABLE_FRONTEND_PREVIEW=true`, chỉ `DEV`); bản production không vào được (đã kiểm chứng). |
| AI Review | Giao diện **chưa biểu diễn được** report backend v1.0/1.1: thiếu Coverage Ledger, `quote_status`, `limitations`, `disclaimer`, trạng thái chưa sàng lọc/bị loại/OCR không chắc; ngược lại mang nhiều chữ pháp lý cứng. Nút "Bắt đầu rà soát" luôn bị khóa. |
| Lỗi đã xác nhận | **0 critical · 3 high · 9 medium · 6 low** (§11). |
| Đã chạy | Lint, `tsc -b`, build: **qua**. `npm audit`: 10 moderate, toàn công cụ dev. Không có test frontend nào được cấu hình. |
| **Verdict** | **READY_WITH_REQUIRED_FIXES** (§14). |

Ba điều quan trọng nhất: (1) chữ trấn an/pháp lý không có căn cứ đang hiển thị ngay ở onboarding production; (2) lớp báo cáo AI phải được thiết kế lại theo hợp đồng v1.0/1.1 trước khi có dữ liệu thật; (3) chưa có nền tảng auth + API client dùng chung, mà mọi thứ khác phụ thuộc vào nó (cần phê duyệt thêm `@supabase/supabase-js`).

## 2. Kiến trúc frontend hiện tại

| Thành phần | Thực tế (CODE) |
|---|---|
| Stack | React 19.3.1, TypeScript 6.0.3, Vite 8.3.5, lucide-react (chỉ dùng ở `RoomDetailPage`). Không router library, không state library, không data-fetching library, không test tool. `frontend/package.json` |
| Điều hướng | Máy trạng thái `screen` trong `src/app/App.tsx` (416 dòng) + `history.pushState` thủ công; 10 đường dẫn xem thử (`previewScreenPaths`, `App.tsx:73-84`) và `/rooms/:id`. Các màn hình xác thực (login/register/role/forgot) **không có URL**. |
| Tổ chức | `src/app/` = Page A + dùng chung (Login, Register, Home, Search, RoomDetail…); `src/features/*` = Page B (safe-room, contract-review, contracts, account, landlord, notifications). `src/app/router.tsx` là **file mẫu Vite còn sót**, không được import. |
| Trạng thái | `useState` cục bộ; `App.tsx` giữ hồ sơ, hợp đồng đã lưu, thông báo, dữ liệu chủ trọ ở cấp cao nhất; tìm kiếm lưu qua query `ui_*` (`searchFilters.ts`). |
| Cổng xem thử | `frontendPreviewEnabled = import.meta.env.DEV && VITE_ENABLE_FRONTEND_PREVIEW === 'true'` (`frontendPreview.ts:6`); dữ liệu mock nạp qua `import()` sau `import.meta.env.DEV` literal (`App.tsx:187,266`) nên **không có chunk mock trong bản production** (đã kiểm: `dist/assets` không có `dev*.js`). |
| Mạng | **Một** nơi gọi `fetch`: `features/safe-room/roomApi.ts:41` (`GET {VITE_API_BASE_URL}/api/v1/rooms`). Không `Authorization`, không `@supabase/*`, không upload, không polling. |
| Styling | 23 file CSS, 2.264 dòng; 21 biến CSS nhưng **365 màu hex khác nhau**, 141 khai báo `font-size` < 12px; font Inter TTF 877 KB (`index.css:2-6`, `font-display: swap`). |
| Tài liệu có sẵn | `docs/frontend/FRONTEND_GUIDE.md`, `docs/api/FRONTEND_API_INTEGRATION.md`, `docs/api/API_CONTRACT.md`. `FRONTEND_API_INTEGRATION.md` **chưa nhắc `schema_version` 1.1/Coverage Ledger**; `UI_UX_SPEC.md` được nhắc nhưng chưa tồn tại. |

## 3. Ma trận hoàn thiện tính năng

### 3.1 Từng tính năng

Trạng thái: UI_COMPLETE · UI_PARTIAL · MOCK_ONLY · API_CONNECTED_UNVERIFIED · API_CONNECTED_VERIFIED · NOT_IMPLEMENTED · BLOCKED (có thể ghép).

| # | Tính năng | File chính | Trạng thái | Bằng chứng / giới hạn |
|---|---|---|---|---|
| 1 | Splash | `app/App.tsx` | UI_COMPLETE | MEASURED; không có `h1` |
| 2 | Onboarding 3 slide | `app/Onboarding.tsx` | UI_COMPLETE | Chữ trấn an không có căn cứ (D1) |
| 3 | Đăng nhập | `app/Login.tsx` | UI_COMPLETE; **không nối Auth** | `Login.tsx:52` luôn trả "Đăng nhập hiện chưa khả dụng"; mật khẩu điền sẵn `Login.tsx:46` (D4) |
| 4 | Đăng ký | `app/Register.tsx` | UI_COMPLETE; không nối Auth | Validate email/SĐT/khớp mật khẩu; **không có chính sách độ mạnh mật khẩu**; mật khẩu giữ trong state `App` đến khi tải lại |
| 5 | Quên mật khẩu | `app/ForgotPassword.tsx` | UI_COMPLETE; không nối | Có chọn email/SĐT; backend/Supabase chưa cấu hình SMS (chưa kiểm) |
| 6 | Chọn vai trò | `app/RoleSelection.tsx` | UI_COMPLETE + preview | Production: dừng với thông báo "Chưa thể hoàn tất đăng ký" (MEASURED). Backend có `POST /me/roles` (chỉ tenant/landlord) — chưa gọi |
| 7 | Bảo vệ chế độ xem thử | `app/frontendPreview.ts`, `App.tsx` | Hoàn tất | MEASURED: production build chuyển `/home`, `/landlord`, `/safe-room`, `/contracts`, `/account` về onboarding |
| 8 | Trang chủ | `app/HomePage.tsx` | UI_COMPLETE + **MOCK_ONLY** | Phòng từ `roomFixtures.ts`; thẻ placeholder "Mô tả/Địa chỉ/Ghi chú" |
| 9 | Tìm kiếm từ khóa | `app/SearchPage.tsx` | UI_COMPLETE + MOCK_ONLY | Backend **không có** tham số từ khóa → **NOT_AVAILABLE** |
| 10 | Bộ lọc | `app/SearchFilterSheet.tsx`, `searchFilters.ts` | UI_COMPLETE + MOCK_ONLY | Quận/khoảng giá/diện tích/tiện ích có tham số tương ứng; "Xác minh CCCD/Chính chủ" **không có** tham số danh sách. Bộ lọc mặc định chọn sẵn (`searchFilters.ts:13`) |
| 11 | Kết quả tìm kiếm | `app/SearchResultsPage.tsx` | UI_COMPLETE + MOCK_ONLY | Có ghi chú "không lọc phòng mẫu" (`:57`) — trung thực |
| 12 | Chi tiết phòng | `app/RoomDetailPage.tsx` | UI_COMPLETE + MOCK_ONLY | Khóa `sessionStorage` "đã lưu" cho phòng mẫu (`:26,32`); id lạ có màn hình rỗng |
| 13 | SafeRoom | `features/safe-room/*` | **API_CONNECTED_UNVERIFIED** | Gọi API thật nhưng chưa từng chạy với backend: không có proxy Vite, `VITE_API_BASE_URL` trống → 404 trên dev server (MEASURED, console) |
| 14 | Tài khoản | `features/account/AccountScreen.tsx` | UI_COMPLETE + MOCK_ONLY | Mô hình hồ sơ lệch backend (D16) |
| 15 | Sửa hồ sơ | `features/account/EditProfileScreen.tsx` | UI_COMPLETE + MOCK_ONLY | MEASURED: không tràn, validation chạy. Trường ngày sinh/giới tính/trường học/ảnh **không có API** |
| 16 | Hợp đồng đã lưu | `features/contracts/*` | UI_COMPLETE + MOCK_ONLY | Thẻ "Rủi ro vừa phải/Đạt chuẩn an toàn" không suy ra được từ backend (D17) |
| 17 | AI Review — tải lên | `features/contract-review/ContractReview.tsx` | **UI_PARTIAL** | Chọn/kéo thả, kiểm tra cục bộ 20 MiB + pdf/jpeg/png (`:5-7`, khớp backend), xem trước blob; **"Bắt đầu rà soát" luôn `disabled`** (`:161`) |
| 18 | AI Review — xử lý | `ProcessingScreen.tsx` | UI_COMPLETE + MOCK_ONLY | Bước/`%` cứng; backend chỉ có `status`, không có tiến độ (D2) |
| 19 | AI Review — báo cáo | `ReportScreen.tsx` | **UI_PARTIAL + MOCK_ONLY** | Không biểu diễn được v1.0/1.1 (§7) |
| 20 | Trung tâm thông báo | `features/notifications/*` | UI_COMPLETE + MOCK_ONLY | Backend **không có API thông báo** → **NOT_AVAILABLE** |
| 21 | Dashboard chủ trọ | `features/landlord/LandlordDashboard.tsx` | UI_COMPLETE + MOCK_ONLY | Có `GET /landlord/listings` — chưa gọi |
| 22 | Danh sách tin chủ trọ | `LandlordRoomsScreen.tsx` | UI_COMPLETE + MOCK_ONLY | như trên |
| 23 | Đăng tin | `CreateListingScreen.tsx` | UI_COMPLETE (form); gửi **chưa nối** | `:96` nói rõ chưa gửi; backend có `POST /landlord/listings` + versions + media |
| 24 | Xác minh chủ trọ | — | **NOT_IMPLEMENTED** | Chỉ có nhãn "Chưa xác minh"; backend có `/landlord/verification-cases*` |
| 25 | Đăng xuất / Đổi mật khẩu / Cài đặt | `AccountScreen.tsx:82` | UI_PARTIAL (nút báo "không khả dụng") | Trung thực nhưng chưa có chức năng |
| 26 | Lịch sử review thật | — | **NOT_IMPLEMENTED** | Backend: `GET /contracts`, `/contracts/{id}/reviews` |
| 27 | Xóa hợp đồng | `SavedContractsScreen.tsx:28` | UI_PARTIAL + MOCK_ONLY | "Yêu cầu xóa" chỉ xóa bản xem thử cục bộ (`window.confirm`); backend `DELETE` bất đồng bộ + poll chưa dùng |
| 28 | Điều hướng, lịch sử trình duyệt, deep link | `App.tsx` | Hoàn tất (xem thử) | MEASURED: Back/refresh/URL phòng/bộ lọc hoạt động (18/18 smoke test lượt trước + audit này) |
| 29 | Error boundary | — | **NOT_IMPLEMENTED** | `grep ErrorBoundary` = 0 |
| 30 | API client + phiên xác thực | — | **NOT_IMPLEMENTED** | chỉ `roomApi.ts` |
| 31 | Quản lý tin (sửa/ẩn/phiên bản/ảnh) | — | NOT_IMPLEMENTED | backend có đủ |
| 32 | Màn hình admin | — | NOT_IMPLEMENTED (ngoài phạm vi MVP frontend) | loại khỏi phép tính |

### 3.2 Cách tính phần trăm (để kiểm lại)

- **Giao diện**: mỗi tính năng 1,0 (UI_COMPLETE), 0,5 (UI_PARTIAL), 0 (NOT_IMPLEMENTED), trên 31 tính năng của bảng 3.1 (#1–#31; bỏ #32 admin, ngoài phạm vi). Điểm: #1–#16 = 16 (mỗi mục 1); #17 = 0,5; #18 = 1; #19 = 0,5; #20–#23 = 4; #24 = 0; #25 = 0,5; #26 = 0; #27 = 0,5; #28 = 1; #29–#31 = 0. Tổng = **24,0/31 = 77,4 % ≈ 77 %**. Một mục có UI hoàn chỉnh nhưng chỉ chạy trên dữ liệu mock vẫn được tính điểm UI đầy đủ — con số này **không** phản ánh mức sẵn sàng dùng thật.
- **Tích hợp backend**: mẫu số = 24 tính năng mà backend phục vụ được: #3–6, 8, 10–19, 21–27, 30, 31 (loại #1, 2, 7, 28, 29 vì không cần API; #9 và #20 vì backend **không có** API tương ứng). Tử số = tính năng có gọi API thật = 1 (#13) → 1/24 ≈ **4 %**. Kiểm chứng với backend chạy: **0 %**. Theo operation OpenAPI: **1/53 ≈ 1,9 %**.

## 4. Đánh giá UI/UX (Impeccable)

**Phương pháp.** Skill Impeccable **có sẵn** (`C:\Users\quang\.claude\skills\impeccable`). Đã chạy `impeccable context` (chỉ đọc; không có `PRODUCT.md`/`DESIGN.md` → coi là critique cho mã hiện có, không chạy `init`) và `impeccable detect --json frontend/src` (chỉ đọc). **Không** chạy `init`, `live`, `critique-storage`, không lưu snapshot, không chèn overlay, không tạo `.impeccable/` (đã kiểm `ls -a`). Method: dual-agent — **A** = sub-agent cô lập (đọc mã + 24 ảnh chụp, không thấy kết quả detector), **B** = detector xác định chạy ở phiên chính sau khi A xong. Nhận định của A đã được tôi đối chiếu với mã nguồn trước khi dùng (các dòng được xác nhận: `Login.tsx:52`, `Register.tsx:71`, `RoleSelection.tsx:20,22,122`, `ContractReview.tsx:106-108`, `EditProfileScreen.tsx:133`; "không có chữ miễn trừ" xác nhận bằng grep = 0 kết quả). Hạn chế: một ảnh `edit-profile` do script chụp nhầm đã được chụp lại và đo riêng.

**Bản sắc**: giữ nguyên (xanh SafeNest, Inter, banner xanh đậm, nút AI nổi). Không đề xuất thiết kế lại.

### 4.1 Detector (Assessment B)

5 cảnh báo, 0 lỗi: 4× `overused-font` (Inter: `index.css:2,10`, `RoomDetailPage.css:1`, `SearchFilterSheet.css:13`), 1× `gradient-text` (`SmallBrandLogo.css:25`, chữ logo). **Tất cả thuộc bản sắc Figma được ghim → bỏ qua** (nguyên tắc "brief wins").

### 4.2 Điểm sức khỏe thiết kế (Nielsen, từ Assessment A)

| # | Tiêu chí | Điểm /4 | Vấn đề chính |
|---|---|---|---|
| 1 | Trạng thái hệ thống | 2 | Màn hình xử lý hiện "86 %/Xong" cho việc không chạy; lỗi hiện "HTTP 404" |
| 2 | Khớp thế giới thực | 3 | Từ vựng thuê trọ tốt; lẫn chữ "DEV PREVIEW" |
| 3 | Kiểm soát/tự do | 2 | Đăng nhập/đăng ký/vai trò là ngõ cụt; không đường về Home thống nhất |
| 4 | Nhất quán | 2 | Header/nút/nav Page A và B khác nhau; nav chủ trọ không có ô AI |
| 5 | Ngăn lỗi | 2 | Đăng ký báo cả 5 lỗi một lúc |
| 6 | Nhận diện hơn ghi nhớ | 3 | Nav có nhãn, trạng thái rõ |
| 7 | Linh hoạt/hiệu quả | 2 | Bộ lọc tốt; thiếu lối tắt về Home |
| 8 | Tối giản | 2 | Nhiều chữ 8–11px, thẻ báo cáo dày |
| 9 | Phục hồi lỗi | 2 | Thông báo kỹ thuật, không gợi ý bước tiếp |
| 10 | Trợ giúp/tài liệu | 1 | Không có "không phải tư vấn pháp lý", không giải thích phạm vi AI |
| | **Tổng** | **21/40 — cần cải thiện** | |

### 4.3 Phát hiện giao diện (tách lỗi chức năng và trau chuốt thị giác)

**Lỗi chức năng/UX (xếp hạng theo ảnh hưởng thực tế)**

| ID | Mức | Màn hình/thành phần | File:dòng | Bằng chứng | Tác động | Cải thiện tối thiểu |
|---|---|---|---|---|---|---|
| U1 | HIGH | Onboarding, chọn vai trò, AI Review (hiển thị ở **production**) | `Onboarding.tsx:19,25`; `RoleSelection.tsx:20,22`; `ContractReview.tsx:106-108` | "100 % phòng trọ được xác minh thực tế và kiểm tra pháp lý", "bảo vệ tiền cọc… chỉ giải ngân khi…", "minh bạch 100 %", "Trợ lý Pháp lý 4.0", "bảo vệ tối đa quyền lợi". OpenAPI **không có** endpoint thanh toán/ký quỹ; xác minh chỉ là 2 boolean theo tin (`/rooms/{id}/verification`) | Sinh viên tin vào cam kết không tồn tại | Thay bằng mô tả đúng chức năng (xem P0-1); owner duyệt từng câu |
| U2 | HIGH | Báo cáo AI | `ReportScreen.tsx:27,62,99`, `devPreviewData.ts`, `ProcessingScreen.tsx:69,73,98` | Chuỗi cứng "Bộ luật Dân sự 2015", "Căn cứ pháp lý đối chiếu", nhãn "ĐIỀU KHOẢN ĐẠT CHUẨN AN TOÀN", "AI v3.2", "rà soát pháp lý đa lớp" nằm **trong component**, không chỉ trong dữ liệu mock → sẽ hiện cả khi có dữ liệu thật | Báo cáo thật bị gắn nhãn pháp lý/an toàn mà backend không cung cấp (`legal_references` luôn rỗng) | Component chỉ hiển thị trường backend; bỏ chuỗi cứng |
| U3 | HIGH | Báo cáo AI + thẻ hợp đồng đã lưu | toàn `src/` | `grep -riE "tư vấn\|luật sư\|không thay thế\|tham khảo"` = **0 kết quả**; chữ duy nhất là banner DEV (sẽ biến mất ở production) | Kết quả AI có thể bị hiểu là tư vấn pháp lý đã xác minh | Hiển thị `disclaimer` của backend + câu miễn trừ cố định, cố định trên màn hình báo cáo |
| U4 | MEDIUM | Đăng nhập | `Login.tsx:46` | `useState('abcd123@')` — mật khẩu điền sẵn trong bản production | Thông tin đăng nhập giả, trông như tài khoản thử; vệ sinh bảo mật | Khởi tạo chuỗi rỗng |
| U5 | MEDIUM | Trang chủ (bàn phím) | `HomePage.tsx:55,126` | `onFocus={openSearch}`: MEASURED bằng phím Tab thật — Tab tới ô tìm kiếm **điều hướng sang `/search`**, thứ tự Tab rơi vào `body` rồi "Quay lại" | Người dùng bàn phím/trợ năng mất vị trí (WCAG 3.2.1) | Mở tìm kiếm khi bấm/Enter, không khi focus |
| U6 | MEDIUM | Nhãn tab đang chọn, chữ nhỏ | `HomePage.css`, `safe-room.css`, `landlord.css` | MEASURED: nhãn đang chọn ≈ **2,1:1** ở 9–10px (Trang chủ/SafeRoom/Hợp đồng); tới 37 nút chữ < 12px mỗi màn hình; dashboard chủ trọ 17/32 phần tử chữ không đạt 4,5:1 (đo bỏ qua nền gradient/ảnh) | Khó đọc đúng ở trạng thái quan trọng nhất | ≥ 12px, tương phản ≥ 4,5:1 |
| U7 | MEDIUM | Vùng chạm | nhiều file | MEASURED: chấm onboarding **10×10**, "Quên mật khẩu?" 92×15, "Đăng ký ngay" 94×17, nút tìm/lọc ở Home ≈ 21–25×30, nút quay lại 36–38×28–36; 1–25 mục < 44px mỗi màn hình (ở 390px) | Khó bấm trên điện thoại nhỏ (WCAG 2.5.8 tối thiểu 24px bị vi phạm ở chấm onboarding) | ≥ 44px hoặc mở rộng vùng bấm |
| U8 | MEDIUM | Luồng xác thực | `Login.tsx:52`, `Register.tsx:71`, `RoleSelection.tsx:122` | Nút luôn dẫn tới "chưa khả dụng"; thông báo nhỏ ở cuối form | Ngõ cụt (kỳ vọng trước khi nối Auth, nhưng cần nói trước khi người dùng nhập) | Khi nối Auth thì hết; tạm thời nói rõ từ đầu |
| U9 | MEDIUM | Quản lý vai trò | `AccountScreen.tsx:48,82`; `RoleSelection.tsx:122` | Ghi "chuyển đổi vai trò trong mục Cài đặt" nhưng công tắc ở Tài khoản và ghi "chỉ trong bản xem thử"; nav chủ trọ khác nav người thuê | Không rõ vai trò thật hay giả, đổi ở đâu | Hiển thị vai trò cố định ở header; thống nhất nơi đổi |
| U10 | MEDIUM | Dữ liệu giả lẫn thật | `HomePage.tsx`, `RoomCard.tsx`, `SavedContractsScreen.tsx:51` | Thẻ phòng có "Xác minh CCCD/Chính chủ" cạnh chữ giữ chỗ "Mô tả/Địa chỉ/Ghi chú"; nhãn "DEV" nhỏ ở thẻ hợp đồng | Khó phân biệt giữ chỗ với dữ liệu thật | Một nhãn "Dữ liệu minh họa" rõ trên mỗi thẻ; bỏ huy hiệu xác minh khỏi phòng mẫu |
| U11 | MEDIUM | Đường về Home | `ContractReview`/`ReportScreen`/`NotificationCenter`/`CreateListingScreen.tsx:225` | Nhiều màn hình chỉ có mũi tên quay lại, không có tab Home; màn "phòng không tồn tại" không có liên kết Home | Kẹt trong ngăn xếp một chiều, nhất là sau deep link | Quy tắc thống nhất: Back rồi Home |
| U12 | LOW | Lỗi mạng | `roomApi.ts:50` | "Không thể tải danh sách phòng (HTTP 404)." | Lộ chi tiết kỹ thuật | Thông báo thân thiện; mã trạng thái vào log |
| U13 | LOW | Nút chính bị khóa | `ContractReview.tsx:161` + dòng ghi chú | "Cần tích hợp đăng nhập và dịch vụ upload/rà soát…" (ngôn ngữ nhà phát triển) | Người dùng không hiểu | Chỉ cần khi chưa nối; xóa khi tích hợp |
| U14 | LOW | Biểu mẫu | `Login.tsx` | Nhãn "Tên đăng nhập" nhưng placeholder "SDT/email"; đăng ký báo 5 lỗi cùng lúc | Chậm hoàn tất | Nhãn khớp placeholder; focus ô lỗi đầu tiên |
| U15 | LOW | Tiêu đề trang | MEASURED | Không có `h1` ở splash, tìm kiếm, kết quả, SafeRoom | Điều hướng bằng screen reader kém | Thêm `h1` (có thể ẩn thị giác) |

**Trau chuốt thị giác (tùy chọn)**: header/nav Page A và B khác kiểu (A: biểu tượng viền; B: nền mint, biểu tượng ảnh/inline); tên tệp dài cắt giữa từ trong thẻ hợp đồng ("HoaKhan h.pdf") và chuỗi "đã được rà s…" bị cắt; màn hình lớn hiển thị cột điện thoại 390px giữa trang trắng (1440×900); footer cố định của form đăng tin có thể chồng nav (A báo cáo, chưa đo).

### 4.4 Câu hỏi/rủi ro người dùng (Assessment A, đã đối chiếu)

- Sinh viên đọc báo cáo: huy hiệu đỏ/vàng + trích điều luật → giọng điệu có thẩm quyền, lời cảnh báo gần như không có.
- Thẻ hợp đồng: thanh tiến độ xanh + "Đạt chuẩn an toàn" đọc như phán quyết.
- Chủ trọ: nav không có ô AI; "Chưa xác minh" không có bước tiếp theo; "Gửi Admin duyệt" không nói thời gian duyệt.

## 5. Audit trình duyệt / responsive (MEASURED)

**Cách chạy**: Chrome headless qua DevTools protocol; `vite` dev có `VITE_ENABLE_FRONTEND_PREVIEW=true` (cổng 5199) và `vite preview` bản production build **không** bật xem thử (cổng 5198). Script tạm nằm ngoài repo. **136 phép đo**, 33 màn hình × 4 cỡ (390×844 và 360×800 mobile; 768×1024; 1440×900) + đo bổ sung `edit-profile`. Ảnh chụp: 390 toàn bộ; 360/768/1440 màn hình chính (lưu ở thư mục tạm của job, không trong repo).

| Kiểm tra | Kết quả |
|---|---|
| Tràn ngang | **0** màn hình ở cả 4 cỡ; thêm thử tên rất dài (đăng ký, hồ sơ) và giả lập zoom 200 % (195px) cho Home/dashboard chủ trọ: không tràn |
| Ảnh hỏng | **0** |
| Exception/console error | **0 exception**. 1 lỗi lặp lại: SafeRoom `GET /api/v1/rooms` → **404** (không backend/proxy) |
| Màn hình không tới được | **0** màn hình trong danh sách yêu cầu (xem bảng dưới) |
| Production, xem thử tắt | `/home`, `/landlord`, `/safe-room`, `/contracts`, `/account` → về `/`, hiện onboarding; hoàn tất chọn vai trò hiện thông báo "Chưa thể hoàn tất…" |
| Tab bàn phím (Home, SafeRoom, Onboarding) | Vòng focus **có** (outline 2–3px); riêng ô tìm kiếm Home không có outline (`ring=false`); Tab ô tìm kiếm điều hướng đi (U5) |
| Chữ < 12px | Có ở hầu hết màn hình (vd. Home 23, hợp đồng 37, báo cáo 34 nút/chữ) |
| Tương phản | Phần tử không đạt: Home 1/31, hợp đồng 7/45, dashboard chủ trọ 17/32, đăng tin 12/37 (đo bỏ qua nền gradient/ảnh) |
| Vùng chạm < 44px | Mọi màn hình trừ Landlord Rooms (0); < 24px còn ở onboarding (5), Home (2), bộ lọc (4) |

**Lưu ý đo lường**: lần đầu tôi dùng `element.focus()` lập trình và thu được "không có chỉ báo focus" — đó là **dương tính giả**; kiểm bằng phím Tab thật cho thấy vòng focus tồn tại, nên chỉ số đó bị loại khỏi báo cáo.

**Các luồng đã chạy** (tất cả đạt, trừ ghi chú): onboarding → đăng nhập/quên mật khẩu/đăng ký → lỗi đăng ký → chọn vai trò → Home; Home → SafeRoom/AI Review/Hợp đồng/Tài khoản (và Back); bộ lọc nhiều mục (Thanh Khê + Wifi) → kết quả; tìm kiếm; chi tiết phòng + Back + id lạ; xem trước file hợp đồng (blob mở được, trang không đổi); xử lý/báo cáo xem trước; Hợp đồng đã lưu; Tài khoản; Sửa hồ sơ (validation hiện lỗi); Trung tâm thông báo (tenant và landlord); dashboard/ds tin/đăng tin chủ trọ; deep link + refresh.

**Chưa kiểm**: thiết bị thật (Safari iOS, safe-area, `100svh`), screen reader, trình duyệt khác ngoài Chrome, so sánh pixel với Figma (không có công cụ Figma), hành vi `refresh` ở host tĩnh thật (cần fallback SPA).

## 6. Ma trận tương thích API Backend

Nguồn: `origin/dev:docs/api/schemas/backend-mvp.openapi.json` (53 operation), `origin/dev:docs/api/API_CONTRACT.md`, bằng chứng LOCAL từ `docs/backend/BACKEND_AI_PRE_FRONTEND_AUDIT.md` (113 PASS/103 assertion HTTP local, hạ tầng thật). Cột "FE gọi?" và "Tích hợp kiểm chứng?" là kết quả của audit này.
Ký hiệu: **Có**/**Test**= có test; **LOCAL**= đã chạy HTTP local thật (backend); **FE** = frontend thực sự gọi; **XM** = tích hợp FE↔BE đã kiểm chứng (hiện **không có**).

| # | Chức năng | Thành phần UI | Endpoint | Auth | Cờ / env cần | Mã lỗi chính | Backend | FE gọi? | Tương thích | Việc tối thiểu |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Đăng nhập/đăng ký | Login/Register | *Supabase Auth (client)*; backend không có endpoint | Supabase JWT | `VITE_SUPABASE_URL/ANON_KEY` | 401, 503 `DEPENDENCY_UNAVAILABLE` | Test+LOCAL (`verified_auth_and_stored_roles`) | **Không** | Chưa tích hợp | Thêm Supabase client (cần duyệt dependency) + phiên |
| 2 | Hồ sơ | AccountScreen | `GET/PATCH /me` | Bearer | — | 401/422 | Test+LOCAL | Không | **Lệch mô hình**: backend `{user_id, full_name, phone, phone_sharing_consent_at, roles[]}`; FE cần email/ngày sinh/giới tính/trường/ảnh/`role` đơn | Ánh xạ 2 trường; email lấy từ phiên Supabase; bỏ/ẩn 4 trường không có API |
| 3 | Vai trò | RoleSelection, Account | `POST /me/roles` (`{role: tenant\|landlord}`) | Bearer | — | 401/422 | Test+LOCAL | Không | Tương thích (admin không tự cấp) | Gọi khi hoàn tất đăng ký |
| 4 | Danh sách phòng | Home, SafeRoom | `GET /rooms` (limit≤100, offset≤10000, sort, province, district, min/max_rent_vnd, min/max_deposit_vnd, min/max_area_m2, availability, amenities) | **Không cần** (công khai) | `CORS_ORIGINS`; `VITE_API_BASE_URL` | 422, 429 | Test+LOCAL | **Có** (SafeRoom) | Tương thích schema (`roomApi.ts` khớp `Room`/`RoomPage`); Home/Search dùng fixture | Dùng API ở Home/Search; **không có từ khóa**, **không lọc xác minh**; không tải hết trang để đếm (`roomApi.ts:3-4,55-63`) |
| 5 | Chi tiết phòng | RoomDetail | `GET /rooms/{id}`, `/rooms/{id}/images`, `/images/{id}/content`, `/verification`, `GET /rooms/{id}/contact` (cần Auth) | công khai / Bearer (contact) | — | 404 | Test+LOCAL | Không | List chỉ trả `images[{display_order, alt_text}]` — id ảnh lấy ở endpoint `/images` | Gọi 2–3 endpoint; liên hệ cần đăng nhập + đồng ý chia sẻ |
| 6 | Tin chủ trọ | Landlord* | `GET/POST /landlord/listings`, `…/{id}`, `/versions`, `PATCH …/versions/{vid}`, `/submit`, `/hide`, `/show`, `DELETE` | Bearer + vai trò landlord | — | 403, 404, 409, 422 | Test+LOCAL | Không | Mô hình khác (`LandlordListingPreview` vs phiên bản/duyệt) | P2: ánh xạ DTO, thêm luồng gửi duyệt |
| 7 | Ảnh tin | CreateListing | `POST /landlord/listings/{id}/media` (multipart `file`, JPEG/PNG ≤ 5 MiB), `GET …/media`, `/content` | Bearer | `MVP_LISTING_MEDIA_API_ENABLED`, `LISTING_MEDIA_PRIVATE_BUCKET` | 413, 415, 429 | Test+LOCAL | Không | FE nói "định dạng/dung lượng cần xác nhận" — backend đã định rõ | Dùng ràng buộc backend |
| 8 | Xác minh chủ trọ | (chưa có UI) | `/landlord/verification-cases*` | Bearer | `MVP_VERIFICATION_API_ENABLED` | 403/409 | Test+LOCAL | Không | NOT_IMPLEMENTED ở FE | P2 |
| 9 | Upload hợp đồng | ContractReview | `POST /contracts` multipart `file`, 201 `ContractCreated{contract_id, original_filename, detected_content_type, size_bytes, deletion_status, created_at}` | Bearer | — (không cần cờ review) | 400/413 `FILE_TOO_LARGE`/415/422/429 + `Retry-After` | Test+LOCAL | Không | Ràng buộc client khớp (20 MiB; pdf/jpeg/png); backend xác thực magic bytes | Gọi upload; ánh xạ lỗi |
| 10 | Tạo review | ContractReview | `POST /contracts/{id}/reviews` body `{}`, `Content-Type: application/json`, **`Idempotency-Key` UUID v4**; **202** mới / **200** replay; `Location` | Bearer | `MVP_REVIEW_API_ENABLED`, `REVIEW_*` | 409 `CONTRACT_NOT_READY`/`IDEMPOTENCY_CONFLICT`, 413, 415, 422, 429, 503 `FEATURE_NOT_ENABLED` | Test+LOCAL | Không | Header tùy biến → CORS preflight đã cho phép `Idempotency-Key`; `Location`/`Retry-After` đã expose | Sinh key một lần cho mỗi ý định, **giữ nguyên khi retry mạng** |
| 11 | Poll review | ProcessingScreen | `GET /reviews/{id}` | Bearer | review | 404 | Test+LOCAL | Không | `ReviewStatus` FE (6 giá trị) **khớp**; `error_code` (5 giá trị) FE chưa có | Hook poll (§7) |
| 12 | Báo cáo | ReportScreen | `GET /reviews/{id}` → `report` (v1.0/v1.1) | Bearer | review | — | Test+LOCAL (v1.1: AI giả) | Không | **Không tương thích** mô hình FE (§7) | Viết kiểu theo OpenAPI + adapter hiển thị |
| 13 | Lịch sử | SavedContracts | `GET /contracts`, `GET /contracts/{id}/reviews` (limit≤100, offset≤10000) | Bearer | review | 404 | Test+LOCAL | Không | FE dùng mock "hồ sơ" có `auditStatus`; backend **không có** kết quả tóm tắt ở danh sách hợp đồng | Danh sách → mở review mới nhất |
| 14 | Xóa hợp đồng | SavedContracts | `DELETE /contracts/{id}` → 202 `{deletion_request_id, status_url}`; `GET /deletion-requests/{id}` (accepted/processing/completed/failed/retention_exception) | Bearer | review | 404/409 | Test+LOCAL | Không | FE xóa cục bộ | Gọi DELETE + poll; đọc bị chặn ngay |
| 15 | Thông báo | NotificationCenter | **Không có endpoint** | — | — | — | — | — | **NOT_AVAILABLE** | Ngoài MVP (P3, cần backend) |
| — | Phụ | — | Từ khóa, yêu thích/đã lưu phòng, chat | — | — | — | Không có | — | **NOT_AVAILABLE** | P3 |

**Phong bì lỗi**: `{error:{code, message, request_id, details?}}`; mã quan sát trong code: `AUTHENTICATION_REQUIRED`(401), `FORBIDDEN`(403), `RESOURCE_NOT_ACCESSIBLE`(404), `CONTRACT_NOT_READY`/`IDEMPOTENCY_CONFLICT`/`INVALID_STATE`(409), `FILE_TOO_LARGE`/`REQUEST_TOO_LARGE`(413), `UNSUPPORTED_MEDIA_TYPE`(415), `VALIDATION_ERROR`(422), 429 + `Retry-After`, `FEATURE_NOT_ENABLED`/`DEPENDENCY_UNAVAILABLE`(503). Hiển thị cho người dùng: thông báo an toàn theo mã, `request_id` chỉ để hỗ trợ.

**Cấu hình cần để chạy local**: backend `CORS_ORIGINS=http://localhost:5173` (mặc định `.env.example` backend), FE `VITE_API_BASE_URL=http://localhost:8000` (có trong `frontend/.env.example`; **không có proxy Vite** nên bắt buộc đặt), Supabase local URL + anon key, `MVP_REVIEW_API_ENABLED=true` + 4 biến `REVIEW_*_REQUESTS/WINDOW`, worker chạy riêng; v1.1 cần `REVIEW_SCHEMA_VERSION=1.1` + migration 0019 + worker Real Legal RAG (nếu không mọi review `failed`).

## 7. Ánh xạ AI Review và Coverage Ledger v1.1

### 7.1 Vòng đời mong đợi so với frontend

| Bước | Backend | Frontend hiện tại |
|---|---|---|
| Xác thực | Bearer JWT Supabase | Không có |
| Upload | `POST /contracts` → `contract_id` | Chọn file + kiểm tra cục bộ; **không upload** |
| Tạo review | `POST …/reviews`, `{}` + Idempotency-Key v4 → 202/200 | Nút bị khóa |
| Poll | `GET /reviews/{id}`; `queued` bao gồm `retry_wait`; kết thúc: `completed`, `needs_attention`, `failed`, `cancelled`; `report` = null đến khi xong | Không |
| Báo cáo | `schema_version` 1.0 hoặc 1.1 | Mô hình mock |
| Lịch sử/xóa | §6 hàng 13–14 | Mock cục bộ |

Khuyến nghị poll (chưa có số chính thức trong hợp đồng): bắt đầu 2 s, tăng dần tới ≤ 10 s, dừng khi unmount hoặc trạng thái cuối, tôn trọng `Retry-After` khi 429, hiển thị thông báo "vẫn đang xử lý" sau một ngưỡng dài (review thật quan sát khoảng 90 s trong lần chạy Gemini trước; `REVIEW_AI_TIMEOUT_SECONDS` mặc định 60, lease 180). `needs_attention` là **kết quả hợp lệ phổ biến** (tiêu đề trước Điều 1 khiến `input_quality=degraded`), không phải lỗi ứng dụng.

### 7.2 Mô hình hiển thị hiện tại có biểu diễn được report v1.1 không? — **Không**

| Trường backend | Có trong FE (`contract-review/types.ts`)? | Hệ quả |
|---|---|---|
| `schema_version`, `input_quality` (acceptable/degraded/unreadable), `corpus_version` | Không | Không phân biệt 1.0/1.1, không báo chất lượng đầu vào |
| `overall_assessment` (`overall_risk_level` luôn `undetermined` + `limitations[]`), `document_summary`, `disclaimer` | Không (FE tự cứng `previewDisclaimer`) | Mất toàn bộ phần giới hạn/miễn trừ do backend cung cấp |
| `findings[].category` (8 giá trị), `title`, `explanation` (20–2000 ký tự), `recommended_questions[]`, `recommended_actions[]`, `limitations[]` | Chỉ `label`, `explanationTitle`, `explanation` | Mất câu hỏi/hành động gợi ý và giới hạn từng phát hiện |
| `findings[].contract_quote{text, page, quote_status}` | `quote: string` (không trạng thái) | Mất `uncertain`/`unavailable` |
| `findings[].legal_references[]` (≤5, **luôn rỗng** ở MVP) | `legalBasis?: string` tự do | Có chỗ để hiển thị "căn cứ" như thể đã xác minh |
| `findings[].severity` (luôn `informational` ở MVP) | có | UI mock dùng high/medium → không bao giờ xảy ra với dữ liệu thật |
| Khái niệm "điều khoản đạt chuẩn an toàn" (`safeClause`) | Có (`types.ts`, `ReportScreen.tsx:27`) | **Backend không có**; nguy cơ diễn giải "không chọn rủi ro = an toàn" |
| `coverage.items[]` (≤20): `outcome`, `completion`, `incomplete_reasons`, `source`, `segments[]`, `quote`+`quote_scope`, `finding_id`; `extraction` (pages, clauses_extracted, structure, uncertain_spans, numbering gaps, preamble); `summary`; `scope`; `legal_verification="not_performed"` | **Không có gì** | Không hiển thị được: `risk_accepted`, `risk_rejected` (+ `items_rejected`), `no_risk_selected`, `not_screened`, `completion=incomplete`, `ocr_uncertain` |
| `error_code` (5 giá trị) | Không | Không hiển thị được lý do `failed` |
| Tiến độ xử lý theo bước (OCR 100 %, "86 %") | `ProcessingPreviewData.steps` | **Không có nguồn dữ liệu**; chỉ có `status` |

### 7.3 Quy tắc hiển thị bắt buộc (từ hợp đồng backend + `FRONTEND_GUIDE.md §9.2`)

| Tình huống | Không được nói | Cách nói đúng (tinh thần `coverage_text.py` backend) |
|---|---|---|
| `outcome=no_risk_selected` | "an toàn", "hợp pháp", "đạt chuẩn" | "AI không ghi nhận điểm cần chú ý theo danh mục hiện có; điều này không có nghĩa điều khoản an toàn hay hợp pháp." |
| `risk_rejected` / `items_rejected` | ẩn đi | "Có gợi ý của AI bị loại khi kiểm tra tự động; điều khoản chưa được sàng lọc đầy đủ — hãy đọc kỹ nguyên văn." |
| `not_screened`, `completion=incomplete` | coi như đã xong | Nêu lý do bằng chữ trung tính theo `incomplete_reasons` |
| `source=ocr_uncertain` / `quote_status=uncertain` | trình bày như trích đúng | Cảnh báo "bản đọc OCR có thể sai" (mức **trang**) |
| `legal_references` rỗng | "căn cứ pháp lý", tên luật/điều | "Báo cáo này không trích dẫn văn bản pháp luật; mọi tài liệu pháp luật AI tìm được đều chưa xác minh." |
| `legal_verification="not_performed"` | "đã đối chiếu pháp lý" | Hiển thị nguyên trạng |
| `needs_attention` | lỗi/thất bại | Kết quả hợp lệ cần đọc kỹ; `failed` mới là lỗi |
| `overall_risk_level="undetermined"` | điểm/mức rủi ro tổng | Không hiển thị mức tổng |

Bằng chứng nội dung có sẵn để dựng: `origin/dev:docs/api/examples/review-v1.1.synthetic.json` (Case B: Điều 2 `risk_rejected`/`incomplete`/`items_rejected`).

## 8. Xác thực và bảo mật

| # | Hạng mục | Kết luận | Bằng chứng |
|---|---|---|---|
| 1 | Supabase Auth thật | **Không có** | không `supabase-js`; Login/Register chỉ UI (`Login.tsx:50-53`) |
| 2 | Dùng JWT người dùng | Chưa | không có `Authorization` ở frontend; backend xác minh bằng `auth.get_user` và từ chối service-role key (`backend/app/core/security.py`) |
| 3 | Cách ly xem thử | **Tốt** | cờ cần `DEV` **và** `VITE_ENABLE_FRONTEND_PREVIEW=true`; mock bị loại khỏi production (không có chunk `dev*`); MEASURED: production build không vào được màn hình sau đăng nhập bằng URL |
| 4 | UI gating ≠ phân quyền | Đúng nguyên tắc | quyền thật do backend (JWT + RLS); khi nối Auth, route guard chỉ là UX (`FRONTEND_GUIDE.md §4`) |
| 5 | Biến môi trường | Đạt | `frontend/.env.example` chỉ có URL công khai + anon key; `.env` bị `.gitignore`; không thấy service-role key trong `src/` |
| 6 | Lưu trữ phía client | Thấp rủi ro hiện tại | `sessionStorage`: vai trò xem thử (`frontendPreview.ts`), cờ "đã lưu phòng" xem thử (`RoomDetailPage.tsx:26,32`); không token. **Quyết định cần chủ repo**: `supabase-js` mặc định lưu phiên ở `localStorage` (lộ qua XSS) |
| 7 | Dữ liệu hợp đồng riêng tư | Chưa phát sinh | không upload; xem trước dùng object URL tạo khi bấm và thu hồi sau 60 s (`ContractReview.tsx:56-59`); `CreateListingScreen` thu hồi khi unmount; ảnh đại diện là data URL trong bộ nhớ (không giới hạn dung lượng, `EditProfileScreen.tsx:84-91`) |
| 8 | XSS / nội dung AI | Không rủi ro hiện tại | không `dangerouslySetInnerHTML`/`innerHTML`; React escape văn bản; trích dẫn AI hiển thị trong `<blockquote>` dạng text — giữ nguyên khi nối dữ liệu thật |
| 9 | Lộ thông tin lỗi | Nhẹ | hiển thị "HTTP 404" (`roomApi.ts:50`); phong bì lỗi backend có `request_id` (dùng cho hỗ trợ) |
| 10 | CORS/CSRF | Phù hợp | backend: `allow_credentials=False`, header cho phép `Authorization`, `Content-Type`, `Idempotency-Key`, expose `Retry-After`/`Location`; Bearer qua header → không CSRF cookie. Cần thêm origin FE thật vào `CORS_ORIGINS` khi deploy |
| 11 | Đăng xuất/đổi tài khoản | **Chưa có** | nút "Đăng xuất" báo không khả dụng (`AccountScreen.tsx:82`); `App.tsx` giữ hợp đồng/thông báo/hồ sơ ở state cấp cao nhất → khi có Auth phải xóa sạch khi đăng xuất/đổi người dùng |
| 12 | Cache dữ liệu nhạy cảm | Chưa phát sinh | không có service worker/cache; **khi làm PWA tuyệt đối không cache JWT, API có xác thực, tệp hợp đồng, báo cáo AI** |
| 13 | Mật khẩu | 2 điểm | điền sẵn `Login.tsx:46` (U4); mật khẩu đăng ký nằm trong state `App` suốt phiên (`registerValues`); không có chính sách độ mạnh |
| 14 | Header bảo mật/CSP | NOT_RUN | `index.html` không có CSP; thuộc cấu hình host |

Kết luận bảo mật: **chưa sẵn sàng cho dữ liệu thật** nhưng **không có lỗ hổng khai thác được** hiện tại (không dữ liệu, không token). Trước khi nối: xử lý U4, quyết định lưu phiên, xóa state khi đăng xuất.

## 9. Hiệu năng và mức sẵn sàng PWA

### 9.1 Đo đạc (build production, 2026-11-08)

| Hạng mục | Giá trị |
|---|---|
| JS | 1 chunk `index-*.js` **355 KB** (gzip **103 KB**); không code-splitting theo màn hình (mọi màn hình A+B nằm chung); chunk mock đã loại khỏi production |
| CSS | 111 KB (gzip 19,7 KB); 23 file / 2.264 dòng; 21 biến CSS vs 365 màu hex |
| Font | `Inter-Variable.ttf` **877 KB** — tài sản lớn nhất; TTF không woff2/không subset tiếng Việt; không `preload` (`index.css:2-6`, `font-display: swap`) |
| Ảnh | 34 thẻ `<img>`, **0** có `loading="lazy"`/`decoding`; ảnh nhỏ (≤ 18 KB mỗi PNG) |
| Tối ưu render | 8 điểm dùng `useMemo/useCallback/lazy/Suspense` (không đo được rerender thừa — NOT_RUN profiling) |
| Danh sách phòng | `fetchPublicRooms` lặp tới 101 trang × 100 để đếm kết quả (`roomApi.ts:3-4,55-63`) → với kho lớn có thể tải ~10.000 phòng ở máy khách (D13) |
| Layout shift, mạng thác nước, bộ nhớ | **NOT_RUN** (cần Lighthouse/Performance trace; không chạy trong audit này) |
| Hoạt ảnh | `prefers-reduced-motion` có ở 1/2 file CSS dùng animation/transition (một phần) |
| Safe area | 24 chỗ dùng `safe-area-inset`; 44 chỗ dùng đơn vị viewport; chưa kiểm trên thiết bị thật |

### 9.2 PWA — có khả thi không? **Có, nhưng chưa sẵn sàng**

SPA Vite thuần tĩnh phù hợp PWA. Thiếu: `manifest.webmanifest`, icon 192/512 (+ maskable), `<meta name="theme-color">`, `lang="vi"` (`index.html:2` đang `en`), tiêu đề (`index.html:7` đang `frontend`), service worker (chưa có `vite-plugin-pwa`).

| Việc cần cho PWA (chưa làm) | Ghi chú |
|---|---|
| Manifest + icon + theme-color + `lang=vi` + tên/tiêu đề | cần icon từ đội thiết kế |
| Phạm vi service worker | **chỉ tài sản tĩnh của shell** (JS/CSS/font/ảnh có hash) |
| Chiến lược cache | cache-first cho tài sản có hash; network-only cho mọi `/api/*`; **không cache JWT, phản hồi có xác thực, tệp hợp đồng, báo cáo AI** |
| Offline | trang fallback "không có kết nối", không hiển thị dữ liệu riêng tư offline |
| Cập nhật | thông báo "có phiên bản mới" + người dùng chủ động tải lại; không tự `skipWaiting` giữa luồng upload/poll |
| HTTPS | bắt buộc (service worker); dev local dùng `localhost` |
| Fallback SPA ở host | cần cho refresh/deep link |

## 10. Kiểm thử và phụ thuộc

| # | Lệnh (thư mục `frontend`) | Kết quả | Môi trường / giới hạn |
|---|---|---|---|
| 1 | `npx tsc -b` | **Pass** | TS 6.0.3 |
| 2 | `npm run lint` (`eslint .`) | **Pass**, 0 lỗi/cảnh báo | (lượt trước đã sửa `set-state-in-effect` ở `ContractReview.tsx`) |
| 3 | `npm run build` | **Pass** — 2.138 module, ~0,7–0,85 s | không có chunk mock trong `dist` |
| 4 | `npm audit --json` (chỉ đọc) | **10 moderate, 0 high/critical**; tất cả là công cụ dev (`eslint`, `@eslint/js`, `typescript-eslint`, `@typescript-eslint/*`, `minimatch`, `@eslint/config-array`) — không có dependency runtime | `package-lock.json` không đổi |
| 5 | `npm ci` | **NOT_RUN** (cố ý: `node_modules` đã có; `npm ci` sẽ xóa/cài lại) | |
| 6 | Test tự động frontend | **Không có** (`package.json` không có script test, không Vitest/Jest/Playwright/Testing Library) | khoảng trống chất lượng lớn khi nối API |
| 7 | Smoke trình duyệt (Chrome headless, 4 cỡ, 136 phép đo, mock + production) | Hoàn tất (§5); và 18/18 smoke lượt trước | **mock + production tĩnh; không backend chạy** |
| 8 | Tích hợp với backend chạy thật | **NOT_RUN** | không backend, không Supabase local trong audit này |

Dependency runtime: `react`, `react-dom`, `lucide-react` (chỉ `RoomDetailPage`). `@types/node` ở devDependencies.

## 11. Lỗi đã xác nhận

Mức: CRITICAL/HIGH/MEDIUM/LOW theo tác động thực tế (Assessment A xếp U1/U2 mức CRITICAL; tôi hạ xuống HIGH vì chưa có dữ liệu thật hay mất dữ liệu, nhưng chủ sản phẩm có thể nâng).

| ID | Mức | Mô tả | Vị trí | Loại bằng chứng |
|---|---|---|---|---|
| D1 | HIGH | Chữ trấn an/pháp lý không có căn cứ ở onboarding, vai trò, AI Review | `Onboarding.tsx:19,25`; `RoleSelection.tsx:20,22`; `ContractReview.tsx:106-108` | CODE + OpenAPI (không có ký quỹ/thanh toán) |
| D2 | HIGH | Component báo cáo/xử lý mang chữ pháp lý & "đạt chuẩn an toàn" cứng, không biểu diễn được v1.0/1.1 | `ReportScreen.tsx:27,62,99`; `ProcessingScreen.tsx:69,73,98`; `types.ts` | CODE |
| D3 | HIGH | Không có câu miễn trừ "không phải tư vấn pháp lý" ở bất kỳ đâu | toàn `src/` | grep = 0 |
| D4 | MEDIUM | Mật khẩu điền sẵn `abcd123@` trong bundle production | `Login.tsx:46` | CODE |
| D5 | MEDIUM | Focus ô tìm kiếm Home điều hướng sang `/search` | `HomePage.tsx:55,126` | MEASURED (Tab thật) |
| D6 | MEDIUM | Tương phản nhãn tab đang chọn 2,1:1 ở 9–10px; nhiều chữ < 12px | CSS nav + 141 khai báo | MEASURED + CSS |
| D7 | MEDIUM | Vùng chạm < 24–44px (chấm onboarding 10×10…) | nhiều file | MEASURED |
| D8 | MEDIUM | Luồng đăng nhập/đăng ký/vai trò là ngõ cụt ở production | `Login.tsx:52`; `RoleSelection.tsx:122` | CODE + MEASURED |
| D13 | MEDIUM | SafeRoom tải toàn bộ trang (tới 101×100) để đếm | `roomApi.ts:3-4,55-63` | CODE |
| D16 | MEDIUM | Mô hình hồ sơ FE lệch `Profile` backend (4 trường không có API; `role` đơn vs `roles[]`) | `features/account/types.ts:3-12`; `EditProfileScreen.tsx:96-100` | CODE + OpenAPI |
| D17 | MEDIUM | Thẻ hợp đồng hiển thị phán quyết "Rủi ro vừa phải/Đạt chuẩn an toàn" + thanh tiến độ; backend không có mức rủi ro tổng (`undetermined`) và danh sách hợp đồng không kèm kết quả | `devSavedContracts.ts:14,26`; `contracts/types.ts:3`; `SavedContractsScreen.tsx:51` | CODE + OpenAPI |
| D19 | MEDIUM | Không có `ErrorBoundary` | toàn `src/` | grep = 0 |
| D12 | LOW | Hiển thị "HTTP 404" cho người dùng | `roomApi.ts:50` | MEASURED |
| D10 | LOW | `index.html` `lang="en"`, `<title>frontend</title>`, không theme-color | `index.html:2,7` | CODE |
| D11 | LOW | `src/app/router.tsx` là mẫu Vite chưa dùng (liên kết `target=_blank` không `rel`) | `router.tsx` | CODE (không import) |
| D14 | LOW | Font TTF 877 KB, không woff2/subset | `index.css:2-6` | MEASURED |
| D15 | LOW | Thiếu `h1` ở splash, tìm kiếm, kết quả, SafeRoom | MEASURED | |
| D20 | LOW | Ghi chú "DEV" của Page B dùng `import.meta.env.DEV`, không gắn cờ `frontendPreviewEnabled` như Page A (hai cơ chế song song) | `AccountScreen.tsx:41`, `LandlordDashboard.tsx:108`, `SavedContractsScreen.tsx:71,128` | CODE |

Tổng: **0 critical · 3 high (D1–D3) · 9 medium (D4–D8, D13, D16, D17, D19) · 6 low (D10–D12, D14, D15, D20)**. Các ID không liên tục vì giữ nguyên mã đã dùng trong phân tích (D9, D18 đã gộp/loại).

## 12. Rủi ro chưa kiểm chứng (không phải lỗi đã xác nhận)

| # | Rủi ro | Vì sao chưa chắc | Cần |
|---|---|---|---|
| R1 | Hiển thị report **thật** từ Gemini v1.1 (độ dài chuỗi, nhiều trang, ≤ 20 điều, `needs_attention`) | Backend v1.1 chưa chạy Gemini; FE chưa có dữ liệu thật | Một lần chạy có kiểm soát chi phí, hoặc dùng `review-v1.1.synthetic.json` cho UI trước |
| R2 | CORS/proxy dev với backend thật (preflight `Idempotency-Key`, `Location`) | Chưa chạy backend cùng FE | Thử local sau P0-4 |
| R3 | Lưu phiên Supabase (`localStorage` mặc định) và làm mới token | Chưa có Auth | Quyết định của chủ repo |
| R4 | iOS Safari (safe-area, `100svh`, bàn phím ảo che footer cố định) | Chỉ giả lập Chrome | Thử trên thiết bị thật |
| R5 | Screen reader (đọc `aria-live`, glyph trang trí ⚠/✓/▤, `%`) | Chưa chạy NVDA/VoiceOver/TalkBack | Thử thủ công |
| R6 | Footer cố định của form đăng tin chồng nav; mục cuối thẻ hợp đồng bị nút AI che | A báo cáo từ ảnh; chưa đo tương tác | Đo lại khi sửa |
| R7 | Sai khác với Figma | Không có công cụ Figma trong audit | So khung sau khi sửa |
| R8 | Hiệu năng thật (Lighthouse, CLS, rerender, bộ nhớ object URL) | Chưa profile | Lighthouse mobile |
| R9 | Refresh/deep link trên host tĩnh | Chưa chọn host | Cấu hình fallback SPA |
| R10 | Quota/chi phí Gemini khi FE retry (mỗi Idempotency-Key mới = review mới) | Hành vi retry FE chưa có | Giữ key khi retry; test mất mạng |
| R11 | Độ chính xác phép đo tương tương phản | Bỏ qua nền gradient/ảnh | Công cụ chuyên dụng |
| R12 | Trình duyệt khác Chrome | Chỉ Chrome headless | Firefox/Safari |

## 13. Lộ trình tích hợp ưu tiên (theo thứ tự phụ thuộc)

Nguyên tắc: sửa nhỏ trên mã hiện có; không viết lại; tách **hạ tầng/API**, **UI** và **trau chuốt**; mỗi nhiệm vụ một thay đổi có thể review riêng. Mọi dependency mới cần chủ repo duyệt (`frontend/AGENTS.md §1`).

### P0 — Bắt buộc trước khi tích hợp thật (5)

| ID | Việc | File sửa / tạo | Endpoint | Cấu hình | Kiểm chứng / chấp nhận |
|---|---|---|---|---|---|
| P0-1 | Gỡ chữ trấn an/pháp lý không có căn cứ (D1) | sửa `Onboarding.tsx`, `RoleSelection.tsx`, `ContractReview.tsx` | — | — | grep không còn "100 %", "giải ngân", "đã được xác minh pháp lý"; owner duyệt câu chữ mới |
| P0-2 | Bỏ mật khẩu điền sẵn (D4) | `Login.tsx:46` | — | — | ô mật khẩu rỗng khi mở; test hiển thị |
| P0-3 | Hợp đồng dữ liệu báo cáo: kiểu TS theo OpenAPI v1.0/1.1 (union `schema_version`), bỏ `safeClause`/`legalBasis`/chuỗi pháp lý cứng, thêm miễn trừ + giới hạn (D2, D3, D17) | sửa `features/contract-review/types.ts`, `ReportScreen.tsx`, `ProcessingScreen.tsx`, `features/contracts/*`; tạo bộ chuyển đổi hiển thị | `GET /reviews/{id}` | dùng `review-v1.1.synthetic.json` làm fixture | dựng được Case B (Điều 2 bị loại/chưa hoàn tất); không chuỗi pháp lý cứng; có miễn trừ |
| P0-4 | Nền tảng xác thực + API client dùng chung (một `fetch` wrapper: base URL, Bearer, phong bì lỗi, Retry-After, abort) | tạo `src/lib/api/client.ts`, `src/lib/auth/session.ts`; sửa `roomApi.ts` dùng client | Supabase Auth + mọi `/api/v1` | `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`; **cần duyệt thêm `@supabase/supabase-js`** và quyết định nơi lưu phiên | test đơn vị chuẩn hóa lỗi; 401 → về đăng nhập; không token trong log |
| P0-5 | Đồng bộ nhánh tích hợp với `dev` để có OpenAPI/ví dụ/COVERAGE (chủ repo thực hiện; audit này **không** làm Git) | (Git) | — | — | `docs/api/schemas/backend-mvp.openapi.json` có trong nhánh FE |

### P1 — Bắt buộc cho MVP đầu-cuối (12)

| ID | Việc | File | Endpoint | Chấp nhận |
|---|---|---|---|---|
| P1-1 | Nối Login/Register/Forgot với Supabase Auth; gọi `POST /me/roles` khi hoàn tất; đăng xuất | `Login.tsx`, `Register.tsx`, `ForgotPassword.tsx`, `RoleSelection.tsx`, `App.tsx` | Supabase Auth, `POST /me/roles`, `GET /me` | đăng nhập tài khoản local thật; 401/503 hiển thị đúng |
| P1-2 | Cổng route theo phiên (UX) + xóa state khi đăng xuất/đổi người dùng; giữ tách biệt với cờ xem thử | `App.tsx` | — | refresh giữ phiên; đăng xuất xóa hợp đồng/báo cáo |
| P1-3 | Upload hợp đồng multipart | `ContractReview.tsx`, `lib/api/contracts.ts` | `POST /contracts` | PDF/JPEG/PNG ≤ 20 MiB; 413/415/422/429 có thông báo |
| P1-4 | Tạo review: body `{}`, `Idempotency-Key` v4 giữ nguyên khi retry mạng, xử lý 200 vs 202 | `lib/api/reviews.ts` | `POST /contracts/{id}/reviews` | retry không tạo review mới |
| P1-5 | Hook poll: backoff 2→10 s, dừng khi unmount/trạng thái cuối, `queued` gồm `retry_wait` | `features/contract-review/useReviewPolling.ts` | `GET /reviews/{id}` | dừng đúng; mọi 6 trạng thái hiển thị |
| P1-6 | Hiển thị báo cáo v1.0 + v1.1 gồm Coverage Ledger, `quote_status`, `limitations`, OCR không chắc, chưa sàng lọc/bị loại; `needs_attention` không phải lỗi | `ReportScreen.tsx` + thành phần Coverage | — | khớp bảng §7.3; không từ "an toàn" |
| P1-7 | Lịch sử/danh sách hợp đồng thật thay mock | `features/contracts/*` | `GET /contracts`, `GET /contracts/{id}/reviews` | phân trang; trạng thái rỗng/lỗi |
| P1-8 | Xóa hợp đồng + poll deletion | `SavedContractsScreen.tsx` | `DELETE /contracts/{id}`, `GET /deletion-requests/{id}` | trạng thái accepted→completed/failed |
| P1-9 | Home/Search/RoomDetail dùng API thật; ánh xạ bộ lọc; bỏ/ẩn từ khóa và lọc xác minh; ảnh qua `/images` | `HomePage.tsx`, `SearchResultsPage.tsx`, `RoomDetailPage.tsx`, `searchFilters.ts` | `GET /rooms`, `/rooms/{id}`, `/images`, `/verification` | lọc ra đúng tham số; không tải hết trang |
| P1-10 | Ánh xạ hồ sơ `GET/PATCH /me` (2 trường); bỏ/ẩn trường không có API | `AccountScreen.tsx`, `EditProfileScreen.tsx`, `account/types.ts` | `GET/PATCH /me` | chỉnh sửa lưu thật |
| P1-11 | Cấu hình môi trường/CORS/proxy dev; `lang=vi`, tiêu đề; cập nhật `FRONTEND_API_INTEGRATION.md` về v1.1 | `index.html`, `vite.config.ts`/`.env.example`, docs | — | chạy FE↔BE local; tài liệu khớp |
| P1-12 | Công cụ kiểm thử tối thiểu cho bộ chuyển đổi/API client/poll (cần duyệt `vitest` + Testing Library) | `package.json`, test mới | — | test đơn vị + mock `fetch` chạy trong CI |

### P2 — Cải thiện UX/hiệu năng (11)

P2-1 sửa focus ô tìm kiếm Home (D5) · P2-2 cỡ chữ ≥ 12px, tương phản nhãn tab, vùng chạm ≥ 44px (D6, D7) · P2-3 mẫu header/Back/Home thống nhất, liên kết Home ở màn rỗng/lỗi (U11) · P2-4 vai trò hiển thị cố định + chỗ đổi vai trò rõ (U9) · P2-5 nhãn dữ liệu minh họa nhất quán, bỏ chữ giữ chỗ/huy hiệu giả ở production (U10) · P2-6 font woff2/subset + preload, tách mã theo màn hình (lazy), `loading="lazy"` cho ảnh, phân trang SafeRoom (D13, D14) · P2-7 `ErrorBoundary` + thông báo lỗi thân thiện (D12, D19) · P2-8 tích hợp chủ trọ (danh sách/tạo/phiên bản/ảnh/xác minh) · P2-9 `h1`/landmark còn thiếu (D15) · P2-10 xóa `app/router.tsx` (D11) · P2-11 bố cục tablet/desktop (tùy chọn).

### P3 — Sau MVP / PWA (7)

P3-1 manifest + icon + theme-color · P3-2 service worker chỉ tài sản tĩnh, trang offline, quy trình cập nhật · P3-3 HTTPS, CSP và header bảo mật ở host · P3-4 thông báo thật (cần backend API) · P3-5 yêu thích/đã lưu phòng (cần backend API) · P3-6 tìm kiếm từ khóa (cần backend API) · P3-7 trò chuyện/tính năng ngoài hợp đồng.

**Tổng: P0 = 5 · P1 = 12 · P2 = 11 · P3 = 7 → 35 nhiệm vụ.**

Thứ tự phụ thuộc: P0-5 → P0-4 → (P0-1, P0-2, P0-3 độc lập, nên làm sớm) → P1-1 → P1-2 → P1-3 → P1-4 → P1-5 → P1-6 → P1-7 → P1-8; P1-9/P1-10 song song sau P1-1; P1-11 song song; P1-12 chạy xuyên suốt (viết test cùng từng nhiệm vụ).

## 14. Kết luận mức sẵn sàng

**READY_WITH_REQUIRED_FIXES**

Lý do (bằng chứng):
- Nền tốt: giao diện mobile hoàn chỉnh và nhất quán ở mức nhận diện, **không tràn ngang/ảnh hỏng/exception ở 4 cỡ màn hình**, lint/tsc/build đạt, cách ly xem thử hoạt động (production không vào được màn hình sau đăng nhập), `roomApi.ts` khớp schema backend.
- Không phải BLOCKED: không lỗi chặn việc bắt đầu tích hợp; mọi việc P0 đều nhỏ hoặc không cần quyết định kiến trúc lớn (trừ phê duyệt `supabase-js`).
- Không phải READY_TO_INTEGRATE: (1) chữ pháp lý/trấn an không có căn cứ đang ở production; (2) lớp báo cáo AI không biểu diễn được hợp đồng v1.0/1.1 và có thể bị hiểu là tư vấn pháp lý; (3) chưa có xác thực, API client dùng chung, test tự động; (4) nhánh chưa có OpenAPI/PR #8.

**Nhiệm vụ triển khai đầu tiên đề xuất: P0-1 + P0-2 (một thay đổi nhỏ, không thêm dependency)** — gỡ chữ trấn an/pháp lý không có căn cứ ở `Onboarding.tsx`, `RoleSelection.tsx`, `ContractReview.tsx` (câu chữ do chủ sản phẩm duyệt) và bỏ mật khẩu điền sẵn ở `Login.tsx:46`. Ngay sau đó là P0-4 (API client + Auth) khi chủ repo duyệt `@supabase/supabase-js`.

---
*Phụ lục bằng chứng (không nằm trong repo)*: script đo, JSON kết quả (`audit-results.json`) và ảnh chụp nằm trong thư mục tạm của job; chạy lại cần Chrome và `vite` dev với `VITE_ENABLE_FRONTEND_PREVIEW=true`. Báo cáo này không thay thế thử nghiệm trên thiết bị thật, screen reader hay backend chạy thật.
