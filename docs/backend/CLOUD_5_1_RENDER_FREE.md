# Cloud-5.1 — Chuẩn bị deploy Render Free + Vercel Hobby (2026-11-10)

**Verdict: `CLOUD_5_1_RENDER_FREE_READY_WITH_LIMITATIONS`.** Kiến trúc hiện tại chạy được trên Render Free ở mức demo, với ba giới hạn phải chấp nhận (mục 1). Image Docker đã build và chạy thử thật trên máy này (cấu hình giả, không kết nối production). Không tạo dịch vụ Render/Vercel, không push, không nhập secret, không đổi Supabase, không gọi Gemini, không commit.

## 1. Render Free có tương thích không?
Nguồn chính thức đã đọc: [Render Free](https://render.com/docs/free), [Web services](https://render.com/docs/web-services).
| Điều Render nói | Ảnh hưởng tới SafeNest |
|---|---|
| Web Service Free: 750 giờ/tháng/workspace; ngủ sau **15 phút không có lưu lượng vào**; thức lại ~1 phút | Một dịch vụ chạy cả tháng = 744 giờ: vừa đủ. Review chỉ được tạo qua API (lúc đó dịch vụ đang thức) và giao diện polling mỗi 3–6 s giữ nó thức; review mất ~2–5 phút ≪ 15 phút nên không ngủ giữa chừng. |
| Background worker / cron **không có Free** | Vì vậy worker chạy chung container với API (không dùng dịch vụ worker riêng). |
| Hệ thống file tạm; mất khi redeploy/restart/ngủ | Không cần lưu bền: hợp đồng ở Supabase Storage riêng tư, thư mục làm việc chỉ tạm. |
| "Render might restart a Free web service at any time" | Đã xử lý bằng lease trong database (mục 4) và `start.sh` giám sát. |
| Không mở rộng quá 1 instance | Đúng ràng buộc của limiter Gemini (theo process). |
| Cổng `PORT` mặc định 10000, bind `0.0.0.0` | `start.sh` dùng `$PORT` (đã thử với 10000). |
| RAM/CPU Free, thời gian SIGTERM→SIGKILL, health check, secret file | **Trang chính thức đã đọc không nêu.** Tôi không khẳng định số liệu nào (thường được trích 512 MB RAM; chưa xác minh). |

**Ba giới hạn chấp nhận được cho demo:**
1. **RAM là rủi ro chính.** Đo trong container: API ≈ 92 MB, worker ≈ 90 MB, tiến trình AI con ≈ 131 MB (chỉ tính nạp module; thêm bộ nhớ khi dựng ảnh trang PDF/OCR) ⇒ ước tính đỉnh ≈ 370–420 MB. Nếu Free chỉ có 512 MB thì còn rất ít dư; hết RAM thì tiến trình bị giết, review hỏng (không sai dữ liệu). **Chưa đo trong một review thật.**
2. **Đánh thức mất ~1 phút.** Yêu cầu đầu tiên sau khi ngủ phải chờ. Frontend nay cho mỗi request tối đa 70 s (trước 30 s) để không báo lỗi giả. **Trước buổi demo hãy tự mở `https://<tên-dịch-vụ>.onrender.com/health` ~2 phút trước** (thao tác thủ công, không phải ping giữ thức — không triển khai keep-alive).
3. **Redeploy/restart giữa lúc đang review ⇒ review đó thất bại.** Xem mục 4. Tắt Auto-Deploy trong ngày demo.

## 2. Lỗi trong Dockerfile/start.sh (bản Cloud-5) và cách sửa
`start.sh` cũ (sh) chỉ `exec` uvicorn và để vòng lặp worker chạy nền: (a) worker chết không ai biết khi vòng lặp chết; (b) SIGTERM không được chuyển tới worker; (c) không có tiến trình giám sát. Đã viết lại thành supervisor `bash` (PID 1):
- API và vòng lặp worker là tiến trình con; **một trong hai thoát ⇒ container thoát mã ≠ 0** để Render khởi động lại.
- Worker crash ⇒ vòng lặp khởi động lại sau 15 s.
- SIGTERM/SIGINT được chuyển cho cả hai, chờ tối đa 10 s rồi KILL.
- Xóa `LEGAL_RAG_NAMESPACE_MANIFEST_JSON` khỏi môi trường sau khi ghi file (quyền 0600).
`Dockerfile`: `CMD ["bash","deploy/start.sh"]`; người dùng không phải root (uid 10001), thư mục dữ liệu quyền 700; không có `.env`/secret trong image (`.dockerignore`).

## 3. Kết quả build và chạy thử container (Docker 29.9.2 trên máy này)
- `docker build`: **thành công**, image 443 MB (Python 3.12-slim, dependencies cố định theo `requirements.txt`).
- Chạy với `PORT=10000`, `APP_ENV=production`, khóa giả: `/health` → `{"status":"ok"}`; API ≈ 72–92 MB; không có chuỗi khóa giả trong log (0 lần).
- Worker (cấu hình giả khiến nó lỗi): log "Worker failed… restarting in 15 s", **lặp lại đúng chu kỳ**; API vẫn phục vụ.
- `docker stop`: **1,6 s, mã thoát 0**, uvicorn tắt êm.
- Giết uvicorn bên trong: container **thoát mã 137** kèm dòng "a supervised process exited… stopping the container".
- **Chưa thử:** giết riêng vòng lặp worker (đường mã `wait -n`, suy ra từ đọc mã); chạy worker thật với Supabase thật (cần dữ liệu và chi phí Gemini); hành vi trên Render thật.

## 4. Worker bị dừng giữa review: khôi phục / lease (đọc mã + test, chưa thử trên Cloud)
- Quyền sở hữu job là **lease trong database**: `claim_review_job_v2` cấp `lease_token` + hạn; `finish_review_job` chỉ ghi khi `status='running'`, đúng token và chưa hết hạn, nếu không trả `false` ⇒ **không ghi kết quả sau khi mất lease** (test: `test_worker_cannot_persist_after_delete_or_lease_loss`).
- Một worker bị dừng bất ngờ để job ở `running` tới hết lease (`REVIEW_LEASE_SECONDS=1300` ≈ 21,7 phút). Khi hết hạn, `claim_review_job` thấy `attempt_count ≥ max_attempts` (=1) ⇒ **đặt `failed/PIPELINE_ERROR`, không chạy lại** ⇒ không trùng lặp, không tạo review/job mới. Giao diện polling tối đa 25 phút nên thấy kết quả "thất bại" và cho người dùng tải lại.
- Hệ quả demo: review bị ngắt "treo" tới ~22 phút rồi thất bại; người dùng tạo review mới. Không rút ngắn được lease vì `bounded_ai` cần ≈ 2×timeout+10 s.
- `recover_workspaces` chạy lúc khởi động; thư mục tạm mới nên không có gì để dọn; cũng không phụ thuộc đĩa bền.
- Worker treo (không chết) thì vòng lặp không phát hiện được: giới hạn còn lại, chấp nhận cho demo.

## 5. Kết quả test
- Frontend: `tsc -b` sạch, `eslint` sạch, **142/142**, build đạt; bundle không chứa secret (chuỗi `sb_secret_` xuất hiện chỉ trong mã *từ chối* khóa bí mật của supabase-js và của dự án).
- Backend (worker/lease/recovery, OCR, runtime, limiter, telemetry, extractions): **178/178**. Lần chạy đầu 37 lỗi do thiếu `PSModulePath` Windows (môi trường test spawn/ACL đã biết); chạy lại đúng môi trường đạt hết.
- `ruff` sạch, `pip check` sạch, `git diff --check` sạch, không secret trong tệp deploy.

## 6. Tệp đã sửa/tạo trong Cloud-5.1
`backend/deploy/start.sh` (viết lại), `backend/Dockerfile` (CMD bash), `backend/deploy/env.production.example`, `frontend/src/lib/api/client.ts` + `reviewApi.ts` (timeout mặc định 70 s), `docs/backend/CLOUD_5_1_RENDER_FREE.md`. (`Dockerfile`, `.dockerignore`, `vercel.json`, `env.production.example` tạo từ Cloud-5.)

## 7. Cấu hình cần nhập
**Render (Web Service, Docker, Free)**
| Mục | Giá trị |
|---|---|
| Source | GitHub repo của dự án, nhánh đã duyệt |
| Language | Docker |
| Root Directory | `backend` |
| Dockerfile Path | `./Dockerfile` (tính từ Root Directory; build context = `backend`) |
| Instance Type | Free |
| Health Check Path | `/health` |
| Auto-Deploy | **Off** (tránh redeploy giữa lúc review) |
| Số instance | 1 (Free không cho hơn) |
| Biến môi trường | toàn bộ trong `backend/deploy/env.production.example`. **Bí mật (nhập tay, "Secret"):** `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`. Không đặt `PORT` (Render tự đặt). `LEGAL_RAG_NAMESPACE_MANIFEST_JSON` = nội dung manifest namespace đã duyệt (JSON một dòng). `CORS_ORIGINS` = đúng domain Vercel. `APP_ENV=production` (bắt buộc `GEMINI_API_KEY` và `GEMINI_MODEL` ngay trong API). |
**Vercel (Hobby)**: Root Directory `frontend`; Framework Vite; `VITE_API_BASE_URL=https://<dịch-vụ>.onrender.com`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `VITE_ENABLE_FRONTEND_PREVIEW=false`. **Chỉ giá trị công khai**; không đặt service-role/Gemini key.
**Supabase (Dashboard → Authentication → URL Configuration):** Site URL và Redirect URLs gồm domain Vercel; giữ nguyên project hiện có.

## 8. Checklist điền secret thủ công (Render Dashboard → Environment)
- [ ] `SUPABASE_URL` (công khai) · [ ] `SUPABASE_ANON_KEY` (công khai) · [ ] `SUPABASE_SERVICE_ROLE_KEY` **(secret)** · [ ] `GEMINI_API_KEY` **(secret)**
- [ ] `CORS_ORIGINS` đúng một domain Vercel, không `*` · [ ] `LEGAL_RAG_NAMESPACE_MANIFEST_JSON` · [ ] các giá trị đã xác minh (RPM 15, TPM 50.000, countTokens 60, embedding 100/30.000, OCR 2, review 1, embedding 1, screening 24)
- [ ] Không dán khóa vào chat, issue, commit hay Vercel. Kiểm tra Vercel chỉ có biến `VITE_*`.

## 9. Hướng dẫn từng bước (chưa thực hiện — cần phê duyệt riêng)
1. Quyết định commit theo mục 10 và đẩy nhánh lên GitHub.
2. Render → New → Web Service → kết nối GitHub → chọn repo/nhánh.
3. Language Docker, Root Directory `backend`, Dockerfile `./Dockerfile`, Free, Health Check `/health`, Auto-Deploy Off.
4. Nhập biến môi trường (mục 7–8) → Create. Chờ build (~5–10 phút) và log `Uvicorn running`.
5. Mở `https://<dịch-vụ>.onrender.com/health` → `{"status":"ok"}`; xem log không có lỗi cấu hình của worker.
6. Vercel → Import project → Root `frontend` → nhập biến `VITE_*` → Deploy.
7. Cập nhật `CORS_ORIGINS` trên Render thành domain Vercel thật (redeploy) và Redirect URLs trên Supabase.
8. Kiểm tra: đăng nhập, `/contracts` (lịch sử), mở báo cáo `a6f4219d-…`, refresh trang `/ai-review?review=…` (SPA rewrite).
9. Kiểm khôi phục worker: Render → Manual Deploy/Restart **khi không có review đang chạy**, xác nhận `/health` và log worker khởi động lại.
10. Một review AI trên môi trường deploy **chỉ khi bạn duyệt chi phí** (~46 request Gemini, không trần chi phí cứng), dùng hợp đồng tổng hợp/đã che.

## 10. Git (không tự thực hiện)
Nhánh hiện tại `integration/frontend` = `dev` + 42 commit, còn **40 tệp sửa + 54 tệp mới chưa commit**. AGENTS.md: dùng nhánh riêng tạo từ `dev`, PR vào `dev` theo `.github/pull_request_template.md`, không commit trực tiếp lên `dev`/`main`, không force push, không tự merge.
- **Không stage:** `.claude/`, `.mcp.json`, `graphify-out/`, `.gitignore` (thay đổi không thuộc nhiệm vụ; `.gitignore` chỉ thêm `.playwright-cli/` — chủ dự án quyết).
- **Nên stage theo nhóm** (rà `git diff --staged` từng nhóm, loại cache/secret): `backend/app/**` (integrations, services, schemas, repositories, workers, tests), `backend/scripts/risk_heldout_v2.py`, `backend/.env.example`, `backend/Dockerfile`, `backend/.dockerignore`, `backend/deploy/`, `frontend/src/**`, `frontend/tests/**`, `frontend/vercel.json`, `docs/api/**`, `docs/ai/schemas/contract_review-1.1.json`, `docs/backend/CLOUD_*.md`.
- Gợi ý: một nhánh mới từ `integration/frontend` HEAD (`git switch -c feature/cloud-5-demo-release`) giữ nguyên thay đổi chưa commit, chia 3–4 commit (AI backend; frontend; deploy; docs), rồi PR vào `dev`.

## 11. Blocker còn lại
Không có blocker kỹ thuật không khắc phục được. Chưa xác minh: RAM thực tế của Render Free khi chạy một review thật; hành vi Render (SIGTERM, health check). Cần phê duyệt của chủ dự án cho các bước tạo dịch vụ, nhập secret, commit/push và review trả phí.
