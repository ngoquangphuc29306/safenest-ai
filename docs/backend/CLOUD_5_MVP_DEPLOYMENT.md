# Cloud-5 — Hoàn thiện MVP, tích hợp và chuẩn bị deploy (2026-11-10)

**Verdict: `CLOUD_5_MVP_READY_WITH_LIMITATIONS`.** Hành trình đăng nhập → upload → review → báo cáo → refresh → mở lại từ lịch sử đã chạy được trên Cloud thật ở mọi bước không tốn Gemini; hai bước phải tốn tiền (tạo review mới, theo dõi review đang chạy qua refresh) mới được kiểm chứng bằng test đơn vị chứ chưa bằng trình duyệt. Chưa chọn/duyệt hosting nên chưa deploy. Không migration/RLS, không đổi AI/prompt/schema/corpus/model, không gọi Gemini, không commit/push.

## 1. Chức năng MVP trước / sau
| Chức năng | Trước | Sau |
|---|---|---|
| Đăng nhập, upload, tạo review (Idempotency-Key), polling, báo cáo | có | có (không đổi) |
| Lịch sử hợp đồng | **luôn rỗng** với tài khoản thật (`records={previewActive ? savedContracts : []}`) | danh sách thật từ API, có trạng thái, thời điểm tạo, loading / rỗng / lỗi / thử lại / tải thêm |
| Mở lại báo cáo đã lưu | chỉ qua URL gõ tay | bấm "Xem kết quả/Xem tiến trình" trong lịch sử |
| URL khi có review | không đổi sau khi tạo | `?review=<id>` theo review đang mở; bỏ khi quay lại hoặc có lỗi |
| Refresh giữa chừng | chỉ khi gõ sẵn `?review=` | refresh giữ review; hiển thị "Đang mở báo cáo…" thay vì màn upload |
| Timeout từng request | không có | 30 s mặc định, upload 180 s; hết giờ → lỗi mạng `REQUEST_TIMEOUT` |
| `Retry-After` khi polling | bỏ qua | tôn trọng, chặn trên 60 s |
| Mở review không tồn tại / của người khác | thông báo chung | "Không tìm thấy báo cáo này…" (404) |

## 2. File đã thay đổi (Cloud-5)
**Frontend:** `src/lib/api/client.ts` (timeout), `pollReview.ts` (Retry-After), `reviewApi.ts` (timeout upload), `historyApi.ts` (mới), `src/features/contracts/{useContractHistory.ts, LiveContractsScreen.tsx}` (mới), `SavedContractsScreen.tsx`, `types.ts`, `src/features/contract-review/{ContractReviewFlow.tsx, useLiveReview.ts}`, `src/app/App.tsx`, `tests/lib/history-api.test.ts` (mới, 14 test), `tests/lib/api-client.test.ts` (một test sửa: xem mục 5).
**Deploy (mới, chưa build thử):** `backend/Dockerfile`, `backend/.dockerignore`, `backend/deploy/start.sh`, `backend/deploy/env.production.example`, `frontend/vercel.json`.
**Backend:** không sửa trong Cloud-5.

## 3. API đã kết nối (đều có sẵn, không tạo endpoint mới)
`GET /api/v1/contracts?limit=20&offset=N` · `GET /api/v1/contracts/{id}/reviews?limit=1` (sắp xếp mới nhất trước: `created_at DESC`) · `GET /api/v1/reviews/{id}` · `POST /api/v1/contracts` · `POST /api/v1/contracts/{id}/reviews`.
Lịch sử gọi 1 + N request (N ≤ 20, song song tối đa 4). Mỗi lần gọi `reviews?limit=1` kèm cả báo cáo đầy đủ của review đó — nặng hơn cần thiết nhưng không có endpoint tóm tắt.

## 4. Bằng chứng history và resume (Chrome đã đăng nhập, backend + Supabase Cloud thật, 8/8)
Script `ui_history_resume.mjs`: (1) `/contracts` hiện 8 hợp đồng thật, không dữ liệu mẫu, trạng thái "Không thể hoàn tất" và "Báo cáo cần bạn xem kỹ"; (2) chỉ có GET (`/contracts?limit=20&offset=0`, `/contracts/:id/reviews?limit=1`), không POST/DELETE; (3) mở một review → URL `/ai-review?review=a6f4219d…`; (4) báo cáo mở ra với **Coverage Ledger 8 mục, 2 mục incomplete hiển thị** và **7 đoạn tham khảo, nhãn "Chưa xác minh tính áp dụng"**; (5) **refresh giữ nguyên review**, chỉ `GET /me` + `GET /reviews/:id`, **không POST**; (6) quay lại xóa `?review`, không tạo gì; (7) id lạ → `GET /reviews/:id 404` + thông báo an toàn; (8) không tràn ngang 390/360/768, không lỗi runtime.
**Có một báo cáo Cloud lưu sẵn để demo dự phòng:** review `a6f4219d-…` (`needs_attention`, 8 điều khoản, 7 đoạn tham khảo) nằm trong lịch sử của tài khoản.

## 5. Kết quả test
- Frontend: `tsc -b` sạch, `eslint` sạch, **142/142** test (14 mới), `npm run build` đạt.
- Phủ (test đơn vị với fetch giả): lịch sử có dữ liệu / rỗng / một review lỗi không che các hợp đồng khác / 401 dừng cả danh sách / hủy giữa chừng; review của hợp đồng khác bị từ chối; timeout ≠ hủy; timer không rò; `Retry-After` được tôn trọng và polling không tạo review; retry `createReview` dùng lại cùng `Idempotency-Key`; `needs_attention` không bị biến thành `completed` (báo cáo `degraded` bị từ chối nếu gắn `completed`); Ledger giữ `incomplete_clauses`; đoạn tham khảo nào tự nhận "verified" bị loại.
- **Một test cũ phải sửa:** `AbortSignal is passed to fetch…` khẳng định `init.signal === signal của người gọi`. Client giờ bọc signal để thêm timeout nên sai đẳng thức, còn hành vi đúng; tôi đổi sang kiểm tra "hủy của người gọi làm fetch bị hủy". Không làm yếu kiểm tra nào khác.
- Chưa có test render UI (không có thư viện test component trong dự án): các hành vi UI (Ledger 6/8, nhãn đoạn luật) dựa vào kiểm tra trình duyệt ở mục 4 và các lần 4G/4H.
- Backend: không đổi mã trong Cloud-5; `ruff` sạch, `git diff --check` sạch; toàn bộ backend đã chạy ở Cloud-4I (3.733 đạt, 3 lỗi baseline `risk_heldout`).
- **Chưa kiểm chứng:** (a) URL cập nhật ngay sau khi *tạo* review mới và refresh khi review còn `queued/processing` — cần một review trả phí (chỉ test đơn vị cho polling); (b) cô lập tài khoản bằng hai tài khoản thật (chỉ thử id không tồn tại; quyền sở hữu dựa vào backend/RLS đã có và test backend); (c) `Dockerfile`/`start.sh` chưa build vì Docker Desktop không chạy trên máy này.

## 6. Kiến trúc deploy đề xuất
Ràng buộc từ code: API và worker phải **cùng chạy đúng 1 worker** (limiter theo process), worker cần chạy liên tục (lặp polling 2 s), một job tới ~600 s, Python 3.12, thư mục tạm riêng tư (tạm thời, không cần bền).
**Frontend: Vercel (Hobby, không cần thẻ)** — `frontend/vercel.json` đã có (SPA rewrite + header bảo mật). Đặt `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `VITE_ENABLE_FRONTEND_PREVIEW=false` (chỉ giá trị công khai). Vercel Functions **không** dùng cho worker.
**Backend + worker: một container** (`backend/Dockerfile`: `start.sh` chạy uvicorn + một vòng lặp worker tự khởi động lại), instance duy nhất.

| | Lựa chọn A: Render Starter (một Web Service Docker) | Lựa chọn B: Oracle Cloud Always Free VM (Docker/systemd) |
|---|---|---|
| Chi phí | **Trả phí**: Starter khoảng 7 USD/tháng (theo các bài tổng hợp, cần xác nhận trên trang giá chính thức) | **Miễn phí thật** nhưng **bắt buộc thẻ** tín dụng/ghi nợ khi đăng ký; hạn mức Ampere A1 có thể bị cắt từ 06/2026 (nguồn không thống nhất); dung lượng không bảo đảm |
| Idle | Gói free tắt sau 15 phút → **không dùng** (worker ngừng); Starter không tắt | VM chạy liên tục |
| Worker 600 s | được (tiến trình thường trực) | được |
| Công sức | thấp (deploy từ repo/Dockerfile) | cao (tự quản lý VM, HTTPS, cập nhật) |
Loại: Render Free (ngủ), Hugging Face Spaces free (Docker Space đòi gói trả phí theo tài liệu, ngủ sau 48 h, đĩa không bền), Railway/Fly.io (chỉ credit thử, không free ổn định). **Không có lựa chọn miễn phí không thẻ nào đủ điều kiện chạy worker ổn định.** Các số liệu giá lấy từ bài viết bên thứ ba (nguồn ở cuối), cần chủ dự án kiểm trên trang chính thức trước khi quyết.

## 7. Việc còn chặn deploy
1. Chủ dự án chọn và duyệt nhà cung cấp, chi phí, thẻ thanh toán (mục 9).
2. `Dockerfile` chưa build thử; cần một lần build + chạy `/health` với biến giả trước khi tin.
3. Thiếu URL thật: `CORS_ORIGINS` phải gồm domain Vercel; Supabase Auth → Redirect URLs phải gồm domain đó.
4. Sau proxy của nền tảng, bộ giới hạn IP trước xác thực thấy mọi người là một địa chỉ (đã cố ý giữ `--no-proxy-headers` để không bị giả mạo `X-Forwarded-For`): tải cao có thể bị 429 chung. Chấp nhận được cho demo.
5. Hợp đồng Windows-ACL của thư mục workspace chưa được kiểm trên Linux ngoài CI: cần một lần chạy worker trên môi trường đích với dữ liệu không nhạy cảm (và chi phí Gemini).

## 8. Checklist demo (19/11)
- [x] Đăng nhập (Supabase Auth, 4G/4H, phiên Chrome).
- [x] Upload + tạo review đúng một lần, worker trả báo cáo (4H.3b live; Idempotency-Key bảo vệ trùng).
- [x] Báo cáo có finding, trích đoạn, Coverage Ledger (6/8 hiển thị đúng 2 incomplete) và đoạn tham khảo chưa xác minh.
- [x] Refresh không mất review; mở lại từ lịch sử (mục 4).
- [x] Báo cáo Cloud lưu sẵn để dự phòng (`a6f4219d-…`).
- [x] Lỗi mạng có đường phục hồi (timeout, polling retry, thử lại danh sách) — kiểm bằng test đơn vị.
- [~] Không truy cập được tài nguyên người khác — 404 với id lạ; chưa thử hai tài khoản.
- [x] Không lộ credentials: không secret trong diff/tệp deploy; frontend chỉ biến `VITE_` công khai.
- [x] Frontend build + test đạt.
- [ ] Tạo review mới từ UI và refresh khi đang xử lý — chưa chạy (tốn Gemini).
- [ ] Deploy thật và smoke test — chờ phê duyệt.
**Chuẩn bị trước demo:** mỗi review ~46 request Gemini, ~2–3 phút, và Gemini có thể trả 5xx (đã gặp 503 hai lần trong ngày): nên chạy thử một review ngay trước buổi demo và dùng báo cáo lưu sẵn nếu cần.

## 9. Cần chủ dự án phê duyệt
1. Nhà cung cấp, dịch vụ, chi phí và việc dùng thẻ cho backend + worker (A hoặc B ở mục 6).
2. Việc đưa các secret (`SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`) vào cấu hình nền tảng.
3. Phạm vi truy cập công khai của backend và domain frontend.
4. Một lần chạy review Gemini trả phí để kiểm tạo-review/refresh trên môi trường deploy (không có trần chi phí cứng).
5. Quyết định commit: nhánh hiện tại là `integration/frontend`, AGENTS.md yêu cầu nhánh riêng từ `dev` + PR; loại `.claude/`, `.mcp.json`, `.gitignore` khỏi commit.

## Nguồn (bên thứ ba, cần đối chiếu trang chính thức)
[Render: nền tảng có free tier thật 2026](https://render.com/articles/platforms-with-a-real-free-tier-for-developers-in-2026) · [Render pricing 2026: workers](https://www.activepieces.com/blog/render-pricing-2026-free-tier-workers-total-cost) · [Hugging Face Spaces overview](https://huggingface.co/docs/hub/en/spaces-overview) · [Oracle Always Free 2026](https://space-node.net/blog/oracle-cloud-always-free-limits-2026) · [Oracle Cloud Free Tier](https://cloud.oracle.com/free)
