# Cloud-5.4 — Hướng dẫn triển khai thử (Render Free + Vercel Hobby, nhánh `dev`)

Chưa có dịch vụ nào được tạo; tài liệu này là hướng dẫn thao tác. Không thay đổi `main`, migration, RLS hay Storage policies. Không dán khóa vào chat/issue/commit.

## 0. Điều kiện bắt buộc trước khi tạo Render
PR #9 (`c62060b`) đã vào `dev`, nhưng `backend/Dockerfile` trong đó đặt tên thư mục workspace sai: backend yêu cầu `AI_WORKSPACE_ROOT` kết thúc bằng `safenest-ai-workspaces`, nên **worker lỗi ngay khi khởi động** (`phase=workspace_recovery`) và khởi động lại mỗi 15 giây mà không bao giờ nhận job, trong khi API vẫn trả `/health` 200. Bản sửa đã commit trên nhánh `fix/docker-workspace-roots` (một commit, chỉ `backend/Dockerfile`) và đã kiểm chứng trong container với đủ biến production + khóa giả. **Render phải build từ `dev` sau khi bản sửa này được merge**; nếu không, đừng deploy.

## 1. Render Free (Web Service)
1. Render Dashboard → **New +** → **Web Service** → kết nối GitHub (cho phép Render đọc repo `safenest-ai`).
2. Chọn repo `ngoquangphuc29306/safenest-ai`.
3. Điền: **Branch** `dev` · **Language/Runtime** Docker · **Root Directory** `backend` · **Dockerfile Path** `./Dockerfile` (tính từ Root Directory; build context là `backend`) · **Instance Type** Free · **Region** gần Supabase project của bạn (xem Supabase → Project Settings).
4. **Health Check Path** `/health`. **Auto-Deploy**: tắt (Off/No). Số instance: 1 (gói Free không cho nhiều hơn).
5. Ở phần Environment, nhập các biến ở mục 2 **trước khi** bấm Create (tránh build rồi thiếu cấu hình). Không đặt `PORT`.
6. Create → chờ build (vài phút) → log có `Uvicorn running on http://0.0.0.0:10000`. Ghi lại URL `https://<tên>.onrender.com`.
(Nhãn nút trong giao diện Render có thể khác chút; nếu khác, làm theo ý nghĩa của từng mục.)

## 2. Biến môi trường Render
Nguồn: `backend/deploy/env.production.example`. Đã kiểm trong container: với đúng bộ này (khóa giả) API khởi động ở `APP_ENV=production`, `/health` 200, `/reviews` không token trả 401, preflight CORS chỉ cho phép đúng origin đã cấu hình; worker qua cấu hình, workspace, retrieval và khởi tạo SDK.
| Nhóm | Biến = giá trị | Ghi chú / phụ thuộc |
|---|---|---|
| Chung | `APP_ENV=production` | **Bắt buộc có `GEMINI_API_KEY` và `GEMINI_MODEL`** ngay trong API, nếu không API không khởi động |
| CORS | `CORS_ORIGINS=https://<vercel>.vercel.app` | đúng một origin: `https`, không dấu `/` cuối, không đường dẫn, không `*`. Chưa có URL Vercel thì tạm `http://localhost:5173`, sửa ở bước 5 |
| Supabase | `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_PRIVATE_BUCKET=contracts` | URL/anon lấy ở Supabase → Project Settings → API |
| **Secret** | `SUPABASE_SERVICE_ROLE_KEY` | **bạn tự nhập trong Render**; chỉ backend |
| Review | `MVP_REVIEW_API_ENABLED=true`, `REVIEW_SCHEMA_VERSION=1.1`, `REVIEW_CORPUS_VERSION=dev-legal-rag-cloud`, `REVIEW_MAX_ATTEMPTS=1`, `REVIEW_AI_TIMEOUT_SECONDS=600`, `REVIEW_LEASE_SECONDS=1300`, `REVIEW_IP_REQUESTS=60`, `REVIEW_IP_WINDOW_SECONDS=60`, `REVIEW_USER_REQUESTS=10`, `REVIEW_USER_WINDOW_SECONDS=60` | `REVIEW_LEASE_SECONDS` phải > 2×`REVIEW_AI_TIMEOUT_SECONDS`+10 (1300 > 1210) |
| AI/RAG | `AI_ADAPTER_FACTORY=app.integrations.ai.real_legal_rag_adapter:create_real_legal_rag_adapter`, `REAL_LEGAL_RAG_AI_ENABLED=true`, `LEGAL_RAG_RETRIEVAL_ENABLED=true`, `LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS=20`, `LEGAL_RAG_CORPUS_VERSION=dev-legal-rag-cloud`, `LEGAL_RAG_NAMESPACE_ID=57c0396b…cdcfe22` (đủ 64 ký tự trong file mẫu) | `LEGAL_RAG_NAMESPACE_ID` phải khớp manifest bên dưới |
| Manifest | `LEGAL_RAG_NAMESPACE_MANIFEST_JSON={…}` | JSON **một dòng**, nội dung manifest namespace đã duyệt (tệp `cloud4-namespace-manifest.json` bạn đã dùng ở các lần live; không bí mật). `start.sh` ghi nó ra tệp quyền 0600 |
| Gemini | `GEMINI_MODEL=gemini-3.1-flash-lite`, `GEMINI_LEGAL_QUERY_MODEL=gemini-3.1-flash-lite`, `GEMINI_LEGAL_REASONING_MODEL=gemini-3.5-flash-lite`, `GEMINI_EMBEDDING_MODEL=gemini-embedding-2`, `GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED=true` | không đổi model |
| **Secret** | `GEMINI_API_KEY` | **bạn tự nhập trong Render** |
| Giới hạn | `GEMINI_OCR_MAX_ATTEMPTS=2`, `GEMINI_EMBEDDING_MAX_ATTEMPTS=1`, `SAFENEST_SCREENING_MAX_REQUESTS=24`, `GEMINI_RUNTIME_DEFAULT_RPM=15`, `GEMINI_RUNTIME_DEFAULT_TPM=50000`, `GEMINI_RUNTIME_MAX_CONCURRENCY=2`, `GEMINI_RUNTIME_COUNT_TOKENS_RPM=60`, `GEMINI_RUNTIME_MODEL_LIMITS_JSON={"gemini-embedding-2":{"rpm":100,"tpm":30000}}` | JSON hợp lệ, một dòng, không bọc thêm dấu nháy; sai giá trị thì worker **từ chối chạy** (fail closed) |
| Telemetry | `SAFENEST_AI_TELEMETRY_RETENTION_DAYS=7`; **không đặt** `SAFENEST_AI_TELEMETRY_DIR` | để trống = tắt telemetry (đĩa Render là tạm thời) |
Không đặt: `PORT`, bất kỳ `VITE_*`, `MVP_VERIFICATION_*`/`MVP_LISTING_*` (ngoài phạm vi).

## 3. Vercel Hobby
1. Vercel → **Add New… → Project** → import `safenest-ai` từ GitHub.
2. **Root Directory** `frontend` · **Framework Preset** Vite · **Build Command** `npm run build` · **Output Directory** `dist` (khớp `frontend/vercel.json`, đã có SPA rewrite và header bảo mật).
3. Environment Variables (chỉ giá trị công khai, áp dụng cho Production): `VITE_API_BASE_URL=https://<tên>.onrender.com` (không dấu `/` cuối), `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `VITE_ENABLE_FRONTEND_PREVIEW=false`. **Không** đưa service-role key hay khóa Gemini vào Vercel.
4. Deploy. Sau đó **Settings → Git → Production Branch = `dev`**, rồi Redeploy nếu lần đầu build ra từ nhánh khác. Chỉ domain Production dùng cho demo; domain Preview không nằm trong CORS/Redirect URLs.
5. Biến `VITE_*` được nhúng vào bundle lúc build: đổi giá trị thì phải Redeploy. Gói Hobby có điều khoản dùng phi thương mại và giới hạn cộng tác viên; kiểm tra điều khoản hiện hành.

### Thông báo xử lý dữ liệu (G-PRIV) khi build
Quyết định của owner ngày 2026-11-18: **gỡ cổng build `safenest-notice-gate`**. PR #34 đưa cổng này vào, và nó đã chặn build Vercel Production của `73f6114`. Lý do gỡ: hiện chưa cần chính sách chính thức. Build không còn kiểm tra `DATA_NOTICE`.
- Thông báo ngắn trong `dataNotice.ts` vẫn giữ `status: 'demo'` và `policyUrl: null`. Đây **không** phải chính sách đã duyệt, G-PRIV vẫn chưa được duyệt.
- Không được đổi sang `approved` hay điền URL giả. Biến `SAFENEST_REQUIRE_APPROVED_NOTICE` không còn tác dụng, không cần đặt.
- Muốn bật lại cổng thì `git revert` commit gỡ cổng, và chỉ làm sau khi đã có nội dung được duyệt cùng URL chính sách thật.

## 4. Supabase (chỉ cấu hình Auth, không đụng schema/RLS/Storage)
1. Authentication → **URL Configuration**: **Site URL** = `https://<vercel>.vercel.app`.
2. **Redirect URLs** thêm `https://<vercel>.vercel.app/**` (giữ `http://localhost:5173/**` để dev).
3. Quay lại Render, sửa `CORS_ORIGINS` = `https://<vercel>.vercel.app` (thay giá trị tạm) → Save (Render redeploy; **làm khi không có review đang chạy**).
Thứ tự tránh vòng tròn: Render (CORS tạm) → Vercel (cần URL Render) → sửa CORS Render → Supabase.

## 5. Smoke test (không tạo review, không gọi Gemini)
| # | Kiểm tra | Cách | Đạt khi |
|---|---|---|---|
| 1 | Render sống | mở `https://<render>/health` (có thể mất ~80–90 s nếu đang ngủ) | `{"status":"ok"}` |
| 2 | Khởi động | Render → Logs | có `Uvicorn running`; **không** lặp `Worker failed… restarting` (nếu lặp: dừng) |
| 3 | Một API | Logs | một dòng `Started server process`; không thấy hai tiến trình |
| 4 | Frontend | mở URL Vercel, tải lại đường dẫn sâu (ví dụ `/contracts`) | trang hiện, không 404 |
| 5 | CORS | DevTools → Network khi đăng nhập | không có lỗi CORS |
| 6 | Đăng nhập | tài khoản thật đã có | vào được, `GET /api/v1/me` 200 |
| 7 | Lịch sử | `/contracts` | hiện danh sách thật |
| 8 | Báo cáo đã lưu | mở review `a6f4219d-8e27-4a42-921f-905275d06b3e` | 8 điều khoản, 2 incomplete, 7 đoạn tham khảo "Chưa xác minh tính áp dụng" |
| 9 | Refresh | F5 trên `/ai-review?review=…` | giữ đúng review, không POST |
| 10 | Log sạch | Render → Logs | không có khóa/nội dung hợp đồng |
Bài kiểm tra review mới (tốn Gemini) chỉ làm khi bạn duyệt chi phí riêng.

## 6. Điểm dừng cần bạn thao tác
Đăng nhập/cấp quyền GitHub cho Render và Vercel · tạo hai dịch vụ · nhập `SUPABASE_SERVICE_ROLE_KEY` và `GEMINI_API_KEY` · sửa Supabase URL Configuration · duyệt review live có chi phí.
