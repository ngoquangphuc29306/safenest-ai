# Cloud-5.2 — Chuẩn bị phát hành Git và deploy (2026-11-10)

**Verdict: `CLOUD_5_2_RELEASE_READY_WITH_LIMITATIONS`.** Mã, test và container đã sẵn sàng; **chưa commit, push, tạo PR hay deploy** (đang ở cổng phê duyệt, mục 8). Các giới hạn: bộ nhớ/CPU của Render Free chưa kiểm chứng bằng một review thật (mục 5), lựa chọn phạm vi PR cần chủ dự án quyết (mục 2).

## 1. Audit Git (đã `git fetch`, chỉ cập nhật tham chiếu từ xa)
- Nhánh `integration/frontend`, HEAD `a75bdb1`; đã có trên `origin/integration/frontend`.
- **`dev` cục bộ đã cũ** (`1b0b04e`), **`origin/dev` = `1c8aa7d`, đi trước `dev` cục bộ 32 commit**. Không được dùng `dev` cục bộ làm gốc.
- So với `origin/dev`: HEAD **đi trước 10 commit, đi sau 0** ⇒ merge là fast-forward, **không có xung đột**. "42 commit ngoài dev" trong brief là so với `dev` cục bộ cũ: 32 commit trong đó (PR #3, #5, #8, các phase backend/AI) **đã nằm trong `origin/dev`**.
- Chưa commit: 40 tệp sửa + 54 tệp mới (nay 105 tệp sau khi thêm tệp deploy/docs) ngoài các tệp cá nhân.
- Không có `gh` CLI trên máy nên không tra được PR đang mở.

**10 commit thật sự ngoài `origin/dev` (đều frontend):**
| Commit | Tác giả | Nội dung |
|---|---|---|
| `e18d62a` | Thanh | trang đầu frontend |
| `b1c01ed`, `6a3b626` | Banh | màn hình theo vai trò, thông báo, tài nguyên thiết kế |
| `960dee4` | Thanh | luồng xem trước, khám phá phòng |
| `2faf39c` | chủ dự án | merge trang A+B, điều hướng thống nhất |
| `99fba1c` | chủ dự án | bỏ tuyên bố không được hỗ trợ, mật khẩu mặc định |
| `78edca6` | chủ dự án | merge `origin/dev` vào nhánh |
| `6879b0f` | chủ dự án | báo cáo 1.0/1.1 và Coverage Ledger |
| `d0a4d3a`, `a75bdb1` | chủ dự án | nền Supabase Auth, client API dùng chung, điều hướng theo vai trò |
Toàn bộ 10 commit **cần cho MVP** (đăng nhập, điều hướng, báo cáo). Lịch sử có sẵn không bị sửa.

## 2. Chiến lược nhánh (cần chủ dự án chọn)
AGENTS.md: nhánh mới tạo từ `dev`, PR vào `dev`, không commit trực tiếp lên `dev`/`main`, không force push/tự merge.
| | Mô tả | Ưu | Nhược |
|---|---|---|---|
| **A (đề xuất)** | `git switch -c feature/cloud-5-demo-release` **từ HEAD** (mang theo thay đổi chưa commit, không mất gì); 4 commit; PR vào `dev` | một PR, giữ đủ phụ thuộc frontend; fast-forward được | PR gồm 10 commit có sẵn của 3 tác giả + 4 commit mới (14 commit, ~150 tệp) |
| B | PR 1: `integration/frontend` → `dev` (10 commit có sẵn); PR 2: 4 commit mới sau khi PR 1 vào | diff từng PR nhỏ, tách trách nhiệm | hai vòng review, trễ hạn 13/11 nếu review chậm |
| C | Backend (nhóm 1, 3 phần backend, 4) tách từ `origin/dev`; frontend theo A | PR backend độc lập (không phụ thuộc 10 commit frontend) | cần chia thủ công, dễ lỗi |
Không cherry-pick/rebase/merge nào được thực hiện.

## 3. Kế hoạch commit (đã kiểm bằng **chỉ mục tạm**; chỉ mục thật và cây làm việc không bị đụng)
Loại khỏi commit: `.claude/`, `.mcp.json`, `graphify-out/`, `.gitignore` (chỉ thêm `.playwright-cli/`; chủ dự án quyết). `backend/.env` thật không nằm trong bất kỳ nhóm nào.
| # | Nhóm | Lệnh stage | Tệp | Thay đổi |
|---|---|---|---:|---|
| 1 | AI Review backend, Legal RAG bridge, test, hợp đồng API/schema | `git add backend/app backend/scripts backend/.env.example docs/ai docs/api` | 47 | +4.299 / −55 |
| 2 | Frontend lịch sử, resume, độ tin cậy mạng | `git add frontend/src frontend/tests` | 24 | +1.378 / −27 |
| 3 | Docker / Render / Vercel | `git add backend/Dockerfile backend/.dockerignore backend/deploy frontend/vercel.json` | 5 | +178 |
| 4 | Tài liệu và báo cáo phát hành | `git add docs/backend` | 29 | +2.4xx |
Tổng 105 tệp, đủ khớp danh sách (0 tệp chưa phân loại). Gợi ý thông điệp: `feat(ai): …`, `feat(frontend): …`, `chore(deploy): …`, `docs: …`, mỗi commit kết thúc bằng dòng attribution theo hệ thống.
**Quét bí mật/cá nhân trên dòng được thêm:** nhóm 1–3 sạch (0 kết quả); nhóm 4 còn 5 dòng khớp mẫu `password` — đều là script drill Cloud-2B **hỏi** mật khẩu (`read -rsp`, `SecureString`), không có giá trị. Đã **gỡ 3 đường dẫn cá nhân** (`C:\Users\…\safenest-private`) khỏi 3 báo cáo. Không có `.env`, cache, log, PDF, ảnh trong bất kỳ nhóm nào. `backend/.env.example` chỉ chứa placeholder.
**Lưu ý nhóm 4 (đã quyết định ở Cloud-5.3):** `docs/backend/cloud2b/*` (script drill sao lưu/di trú Cloud-2B, có rollback) và hai báo cáo phụ thuộc chúng, `CLOUD_2A_MIGRATION_PREFLIGHT.md` và `CLOUD_2B_CHECKPOINT1.md`, **bị loại khỏi phát hành demo**; chỉ còn là tệp chưa theo dõi trên máy cục bộ.

## 4. Kiểm tra cuối
| Hạng mục | Kết quả |
|---|---|
| Frontend `tsc -b`, `eslint`, build | sạch; **142/142** test; bundle không có secret (`sb_secret_` chỉ trong mã từ chối khóa bí mật) |
| Backend mục tiêu (worker/lease/recovery, OCR retry, runtime, limiter, diagnostics, reference passages, relevance, preamble, E2E Legal RAG) | **396 passed** (Windows, đúng `PSModulePath`) |
| `ruff`, `pip check`, `git diff --check` | sạch |
| Docker build (`backend/Dockerfile`) | thành công, image 443 MB |
| Container | `/health` 200; đúng 1 uvicorn; worker lặp khởi động lại; người dùng non-root (uid 10001), `/srv/data` quyền 700; log không có chuỗi khóa giả (0); image không chứa `.env`/PDF; không dùng volume; `docker stop` 1,6 s mã 0; giết API → container thoát 137 |
Không có thay đổi hành vi so với Cloud-5.1 ngoài timeout mặc định của frontend (120 s, xem mục 5). Không gọi Gemini/Supabase production.

## 5. Kiểm tra dung lượng Render Free (512 MB RAM, 0,1 CPU, theo xác nhận của chủ dự án)
Đo thật trong container giới hạn `--memory=512m --memory-swap=512m --cpus=0.1` (không OOM, 0 restart):
| Thành phần | Đo được |
|---|---|
| API (uvicorn) | RSS ≈ 92 MB |
| Worker cha | RSS ≈ 89 MB |
| Tiến trình AI con (nạp module + dựng 2 trang PDF đã che ở 2×) | **đỉnh RSS 160 MB**; ảnh PNG 2,7 MB + 2,0 MB |
| **Cả container (API + worker cha mô phỏng + AI con + một worker khởi động lại đồng thời)** | **cgroup peak ≈ 410 MiB / 512 MiB** |
| Khởi động API tới khi `/health` OK (0,1 CPU, đồng thời nạp worker) | **76 s** |
| Worker cha nạp module / AI con nạp module / dựng 2 trang | 58 s / 41 s / 15 s |
**Diễn giải.**
- **OOM:** ước tính đỉnh khi chạy một review thật ≈ 340–420 MB: **sát nhưng chưa vượt** 512 MB. PDF hai trang chỉ thêm ~25 MB (từng trang một, giải phóng sau mỗi trang). Chưa đo phần dữ liệu Legal RAG/embedding/phản hồi Gemini trong bộ nhớ ⇒ **UNVERIFIED** cho cả một review.
- **CPU 0,1:** mỗi review có thêm ≈ 55 s chi phí cố định (nạp AI con + dựng ảnh) so với máy đầy đủ; phần xử lý Python của retrieval/validation chưa đo. Ước tính thời gian review 200–400 s thay vì 136 s: **UNVERIFIED**; vẫn trong trần 600 s của `REVIEW_AI_TIMEOUT_SECONDS` nếu ước tính đúng. Rủi ro riêng: cha bị đói CPU có thể làm các lần đọc DB qua broker vượt hạn 10 s/lần (hậu quả: thiếu đoạn tham khảo ở một số điều khoản, không phải lỗi sai dữ liệu).
- **Khởi động/đánh thức:** 76 s cho API ⇒ **đánh thức sau khi ngủ có thể ~80–90 s**. Vì vậy timeout mặc định của frontend đã nâng **30 s → 120 s** (trước đó tôi để 70 s; đo mới cho thấy không đủ).
- **Giảm RAM bằng cấu hình nhỏ:** `MALLOC_ARENA_MAX=2` đo thử không cải thiện (160 → 159 MB) nên **không thêm**. Các cách khác (gộp worker vào API, bộ nhớ đệm, bỏ cô lập tiến trình con, hạ độ phân giải ảnh OCR) đánh đổi kiến trúc/độ chính xác ⇒ **không làm**.
- Cách kiểm chứng cuối cùng: một review tổng hợp/đã che trên Render thật (cần phê duyệt chi phí), theo dõi `OOMKilled`/log khởi động lại.

## 6. Thông số deploy (không tạo dịch vụ, không nhập secret)
**Render Free:** Web Service → Docker; Root Directory `backend`; Dockerfile `./Dockerfile`; Health Check `/health`; Auto-Deploy **Off**; 1 instance; không đặt `PORT`; env theo `backend/deploy/env.production.example` (secret chỉ `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`); `CORS_ORIGINS` = đúng domain Vercel; `APP_ENV=production`. Log khởi động mong đợi: `Uvicorn running on http://0.0.0.0:10000`; có thể thấy "review worker exited… restarting" nếu cấu hình thiếu.
**Vercel Hobby:** Root `frontend`, Vite, `npm run build`, output `dist`, `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `VITE_ENABLE_FRONTEND_PREVIEW=false`; SPA rewrite và header trong `frontend/vercel.json`.
**Supabase:** Site URL và Redirect URLs gồm domain Vercel; không đổi database/RLS/storage.
Hướng dẫn 10 bước và checklist secret: `CLOUD_5_1_RENDER_FREE.md` mục 7–9.

## 7. Blocker / giới hạn còn lại
1. Chưa có review thật trên Render ⇒ RAM đỉnh, thời gian review, hành vi SIGTERM/health check (Render không nêu trong trang đã đọc) là UNVERIFIED.
2. Đánh thức ~80–90 s: mở `/health` trước buổi demo (thủ công, không keep-alive).
3. Restart/redeploy giữa lúc review ⇒ review đó treo ~22 phút rồi `failed` (lease), không trùng lặp.
4. Giới hạn từ trước: Điều 6/Điều 3 có thể incomplete, preamble `unclassified`, không có trần chi phí/RPD, giới hạn IP chung sau proxy.
5. Chưa tra được PR đang mở (thiếu `gh`).
Không có blocker kỹ thuật không khắc phục được.

## 8. Cần chủ dự án phê duyệt
1. **Chiến lược nhánh:** A (đề xuất), B hoặc C (mục 2), và tên nhánh.
2. **Commit** theo 4 nhóm ở mục 3 (`.gitignore` và `docs/backend/cloud2b/` đã được quyết định loại).
3. **Push và tạo PR** vào `dev` (theo `.github/pull_request_template.md`), không tự merge.
4. Tạo dịch vụ Render/Vercel, nhập secret, cập nhật Supabase Redirect URLs.
5. Một review thật có chi phí trên môi trường deploy để đo RAM/thời gian.
