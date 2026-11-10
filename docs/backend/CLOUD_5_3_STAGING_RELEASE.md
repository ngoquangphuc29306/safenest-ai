# Cloud-5.3 — Phát hành Git và triển khai thử từ `dev`

Quy trình đã chốt: `feature/cloud-5-demo-release → PR vào dev → merge sau phê duyệt → deploy staging từ dev`. **Không đưa thay đổi vào `main`.** Chiến lược nhánh A (một nhánh từ HEAD của `integration/frontend`, giữ nguyên 10 commit sẵn có, thêm 4 commit mới). Chi tiết kiểm chứng: `CLOUD_5_1_RENDER_FREE.md`, `CLOUD_5_2_RELEASE_PREPARATION.md`.

## 1. Bốn commit phát hành
| # | Thông điệp | Phạm vi |
|---|---|---|
| 1 | `feat(ai): integrate contract review reliability and legal RAG improvements` | `backend/app`, `backend/scripts`, `backend/.env.example`, `docs/ai`, `docs/api` |
| 2 | `feat(frontend): complete contract history and review resume flow` | `frontend/src`, `frontend/tests` |
| 3 | `chore(deploy): prepare Render Free and Vercel staging deployment` | `backend/Dockerfile`, `backend/.dockerignore`, `backend/deploy`, `frontend/vercel.json` |
| 4 | `docs: document MVP validation and staging release readiness` | `docs/backend/CLOUD_*` (không gồm `cloud2b/`, `CLOUD_2A`, `CLOUD_2B`) |
Loại khỏi mọi commit: `.claude/`, `.mcp.json`, `graphify-out/`, `.gitignore`, `backend/.env`, log/cache/PDF/ảnh/telemetry, `docs/backend/cloud2b/`.

## 2. Triển khai staging từ `dev` (sau khi PR được duyệt và merge; chưa thực hiện)
**Render Free (Web Service):** Docker · Root Directory `backend` · Dockerfile `./Dockerfile` · Free · đúng 1 instance · Health Check `/health` · **Auto-Deploy Off** · không đặt `PORT` · biến môi trường theo `backend/deploy/env.production.example` (secret nhập tay: `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`) · nhánh triển khai `dev`.
**Vercel Hobby:** Framework Vite · Root `frontend` · `npm run build` · output `dist` · **Production Branch = `dev`** (Project → Settings → Git) để bản demo luôn dùng đúng commit trên `dev`; nhánh khác chỉ tạo Preview, không dùng cho demo · chỉ biến `VITE_*` công khai (`VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `VITE_ENABLE_FRONTEND_PREVIEW=false`). Preview Deployment nhận domain khác nên **không** nằm trong `CORS_ORIGINS`/Redirect URLs: chỉ dùng domain Production.
**Supabase:** giữ project; thêm domain Vercel Production vào Auth → Redirect URLs, đặt Site URL tương ứng; không sửa schema/RLS/corpus.
**Giới hạn Render Free cần nhớ:** 512 MB RAM, 0,1 CPU, ngủ sau 15 phút không có lưu lượng, đánh thức ≥ 76 s (frontend timeout 120 s), restart giữa lúc review ⇒ review đó thất bại sau khi lease hết hạn (~22 phút). Không keep-alive; không giảm chất lượng OCR hay bỏ cô lập tiến trình để tiết kiệm RAM.

## 3. Kế hoạch smoke test (khi đã có URL thật)
1. `/health` trả 200. 2. Frontend mở được. 3. Đăng nhập Supabase. 4. Lịch sử hợp đồng tải được. 5. Mở review đã lưu `a6f4219d-8e27-4a42-921f-905275d06b3e`. 6. Refresh vẫn mở đúng review. 7. Báo cáo hiển thị 8 điều khoản, 2 incomplete. 8. Đoạn tham khảo có nhãn "Chưa xác minh tính áp dụng". 9. Không có lỗi CORS/auth. 10. Log không có secret. 11. API và worker hoạt động (log worker không lặp "restarting").
**Sau khi chủ dự án duyệt chi phí live Gemini:** tạo đúng một review bằng hợp đồng tổng hợp/đã che; theo dõi RAM/CPU, `OOMKilled`/restart, thời gian worker, Coverage Ledger và diagnostics. Nếu thất bại thì dừng và báo cáo, không chạy lại.

## 4. Hành động cần chủ dự án phê duyệt tiếp
Push nhánh `feature/cloud-5-demo-release` · tạo PR (base `dev`) · merge PR · tạo dịch vụ Render/Vercel · nhập secret · cập nhật Supabase Redirect URLs · một review live có chi phí.
