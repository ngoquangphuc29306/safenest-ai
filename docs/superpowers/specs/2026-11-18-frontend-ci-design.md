# GAP-06 — Frontend CI cho `dev` và `main` (design)

> Trạng thái: **Đề xuất, chờ owner duyệt.** Bằng chứng: [audit §1](2026-11-18-high-priority-gaps-audit.md#1-verification-matrix).

## 1. Vấn đề
PR vào `dev` (theo hướng dẫn deploy là nhánh production của Vercel — chưa xác minh) không có kiểm tra frontend tự động. Workflow hiện tại chỉ chạy cho `main`, chỉ lint, trên Node 20 — phiên bản **không chạy được** bộ unit test (`--experimental-strip-types` cần Node ≥ 22.6). `package.json` không có script `test`, nên mỗi người chạy test theo một cách.

## 2. Yêu cầu
- R1. Chạy cho `pull_request` vào `dev`, `main` và `push` vào `dev`, `main`.
- R2. Các bước: `npm ci` → lint → build (`tsc -b && vite build`, đã gồm typecheck) → unit test.
- R3. Không secret, không gọi mạng ngoài npm registry, không dữ liệu thật, không Gemini.
- R4. `permissions: contents: read`; dùng `pull_request` (không `pull_request_target`) để PR từ fork không có quyền ghi hay secret.
- R5. Thời gian mục tiêu < 5 phút; hủy lần chạy cũ khi có commit mới (`concurrency`).
- R6. Có thể đặt làm required check trên `dev` (owner bật branch protection).

## 3. Non-goals
Browser checks (`tests/browser/*.check.js` cần `playwright-cli` và dev server; thêm `@playwright/test` là thêm dependency — đề xuất giai đoạn 2, owner duyệt riêng); kiểm tra kích thước bundle; deploy preview; `npm audit` chặn build.

## 4. Quyết định
| Chủ đề | Phương án | Đề xuất |
|---|---|---|
| Lọc `paths` | (a) giữ — job không chạy khi PR không đụng frontend, required check bị treo "Expected"; (b) bỏ | **(b)**: workflow nhanh; required check luôn có kết quả |
| Node | 20 / 22 / 24 | **22** (LTS, ≥ 22.6). Máy dev hiện là 24.15.0 — chấp nhận lệch, test không dùng API riêng của 24 (chưa kiểm chứng; CI sẽ chứng minh) |
| Script test | lệnh dài trong YAML / script `test` | **script `test`** trong `package.json`: một lệnh cho người và CI |
| Biến build | không đặt / đặt giá trị giả công khai | Đặt `VITE_ENABLE_FRONTEND_PREVIEW=false`; **không** đặt `SAFENEST_REQUIRE_APPROVED_NOTICE` (GAP-02) |
| Backend CI | giữ nguyên / thêm `push: dev` | Ngoài phạm vi; ghi chú cho owner |

## 5. Baseline hợp lệ (điều kiện tiên quyết)
Số liệu test hiện có trong tài liệu (304 tests / 8 fail ở checkout không có `node_modules`; 390 tests theo session trước ở worktree khác) **không phải baseline hợp lệ**. Baseline chỉ hợp lệ khi:
1. Worktree sạch từ `dev`, `npm ci` thành công với `package-lock.json` hiện tại (không `npm install`, không đổi lockfile).
2. Chạy bằng Node 22.x (phiên bản CI dùng) — nếu máy local chỉ có Node 24, ghi rõ và để lần chạy CI đầu tiên là baseline Node 22.
3. Ghi lại: Node version, `npm ci` exit code, `npm run lint` (số lỗi/cảnh báo), `npm test` (`tests / pass / fail / skipped`), `npm run build` (exit code, kích thước initial chunk).
4. Điều kiện đạt: `fail 0`, chỉ 2 `skipped` đã biết (`RELEASE_GATE`, xuất PDF mẫu), lint 0 lỗi, build exit 0.
Nếu baseline không đạt: **dừng B0**, báo lỗi; không sửa test/không thêm `continue-on-error` để CI xanh.

## 6. Tiêu chí chấp nhận
**Kiểm chứng CI (bằng run thật trên GitHub, owner cho phép push nhánh và mở Draft PR):**
1. Run trên Draft PR vào `dev` xanh; tên check đúng `Frontend lint, typecheck, test, build`; log hiện Node 22.x.
2. Bước `npm test` in đúng số test của baseline §5 (khác ⇒ giải thích trước khi merge).
3. PR chỉ đổi file trong `docs/` vẫn kích hoạt workflow và xanh (chứng minh không phụ thuộc `paths`).
4. Một commit thử cố ý làm hỏng một assertion ⇒ run đỏ ở `npm test`; commit đó bị revert trước khi PR rời Draft, **không bao giờ merge**.
5. Một commit thử cố ý gây lỗi lint ⇒ run đỏ ở `npm run lint`; revert như trên.
6. Log không chứa secret; workflow có `permissions: contents: read` và không tham chiếu `secrets.`.
7. Ghi thời gian chạy thật từ GitHub Actions (mục tiêu < 5 phút; vượt ⇒ ghi nhận, không chặn).

**Branch protection (cài đặt GitHub, owner thực hiện):**
8. Sau khi B0 merge, owner thêm required status check `Frontend lint, typecheck, test, build` (và `Backend Lint & Test`) cho `dev`.
9. Bằng chứng: owner gửi ảnh chụp cấu hình hoặc một PR thử cho thấy nút merge bị chặn khi check đỏ/đang chạy. Chưa có bằng chứng ⇒ ghi `UNVERIFIED`; B0 vẫn được coi là xong về code, nhưng roadmap ghi rõ cổng chưa có hiệu lực.
10. Không bật "Require branches to be up to date" nếu owner không muốn (tăng số lần chạy lại) — quyết định của owner.

## 7. Rủi ro

- `npm ci` từ lockfile hiện tại chưa được chạy trong đợt lập kế hoạch (checkout không có `node_modules`); §5 bắt buộc chạy trước khi viết workflow.
- Hai test được skip theo thiết kế (`RELEASE_GATE`, xuất PDF mẫu) — không coi là lỗi.
- CI xanh không chứng minh hành vi trên thiết bị thật hay với backend thật (G-MOBILE vẫn UNVERIFIED).
