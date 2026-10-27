# Nội dung PR Backend Week 1

Base: `dev`. Head: `feat/backend-db-storage`. Cập nhật [PR #1 hiện có](https://github.com/ngoquangphuc29306/safenest-ai/pull/1), không tạo PR mới.
Tiêu đề: `feat(backend): Week 1 foundation, contract upload and draft legal vector storage`

Nội dung dưới đây theo `.github/pull_request_template.md`; PR hiện open và không ở chế độ draft.
Tên file được giữ để không làm hỏng liên kết bàn giao. Không tự đổi trạng thái hoặc merge PR.

## 📌 Tóm tắt thay đổi (Summary)

Backend có FastAPI/health, cấu hình Supabase, API đọc phòng công khai, upload hợp đồng private
với verified owner và xử lý upload dở dang, cùng rate limit bộ nhớ cho dev một process.
Backend CI nhận PR vào dev/main, truyền lỗi pytest thành lỗi job và bổ sung Ruff.
Sửa xung đột dependency bằng `websockets==15.0.1`, giữ Supabase/realtime/storage3 `2.33.0`.

Chuẩn bị legal vector corpus với BKAI `bkai-foundation-models/vietnamese-bi-encoder`, 768 chiều,
PostgreSQL + pgvector. Migration 0003 vẫn **DRAFT, chỉ đã kiểm thử scratch local, chưa được phê duyệt
hoặc triển khai lên Supabase cloud**. Không chạy migration khi startup.

API review/status/report và artifact Pydantic còn chờ Backend/AI/Frontend thống nhất.
Không triển khai endpoint review, OCR, LLM, RAG hoặc worker trong phần bàn giao này.

## 🏷️ Loại thay đổi (Type of Change)

- [x] ✨ Feature: nền tảng, rooms, private contract upload, rate limiting.
- [x] 🐛 Bug fix: kiểm tra Supabase và truyền lỗi pytest.
- [ ] ♻️ Refactor.
- [x] 📝 Docs: kiến trúc, model, bàn giao và proposal chưa duyệt.
- [x] 🧪 Test: backend và smoke SQL local.
- [x] 🔧 Chore / Config: Backend CI.

## 🔗 Liên kết Task / Issue

- Chưa có Issue ID được cung cấp.
- [Week 1 handoff](WEEK1_STATUS.md), [review API proposal](../api/REVIEW_API_PROPOSAL.md),
  [vector design](LEGAL_VECTOR_STORAGE.md), [Decision Log D-16](../architecture/DECISION_LOG.md#d-16--vietnamese-legal-embeddings).

## 🧪 Cách kiểm thử thay đổi (How to Test)

Agent tạo môi trường Python **3.12.10 sạch**, cài cả requirements và requirements-dev thành công.
Chạy từ backend với `PYTHON_DOTENV_DISABLED=1`, tắt bytecode/cache và dùng thư mục pytest tạm riêng:
**240 pytest passed**, Ruff gồm app/scripts/chẩn đoán đạt, pip check đạt; một cảnh báo Starlette deprecation.
GitHub Backend CI đã thành công ở `734e872`:
[run 40449683846](https://github.com/ngoquangphuc29306/safenest-ai/actions/runs/40449683846).
Bước Ruff mới đã thành công cùng toàn job tại `40c79d4`:
[run 40451128092](https://github.com/ngoquangphuc29306/safenest-ai/actions/runs/40451128092).
Cài dependency, pip check, Ruff, import và pytest đều success; theo dõi lại nếu head thay đổi.

Người dùng xác nhận scratch PostgreSQL **17.11** + pgvector **0.8.2**: 0001/0002/draft 0003
và vector smoke test mới nhất đạt cosine/thứ tự, FK, UNIQUE, ACL **25 cột**, RLS, verified_active,
rollback sạch. Agent không chạy lại SQL. Chỉ kiểm thử trên database local dùng thử, không cloud.

Người dùng đã báo dev: rooms trả dữ liệu công khai đúng; upload JPEG 201, thiếu token 401,
fake.pdf văn bản 415; rate limit HTTP local 401 → 401 → 429.
Không suy ra owner_id, không còn dữ liệu dở dang, PDF/PNG thực tế hoặc toàn bộ grants/RLS cloud đã đạt.

## Giới hạn và quyết định cần review

- Nhóm AI: revision, segmenter/version, chunking/token budget, normalization và retrieval tuning.
- Nhóm trưởng: schema/quyền ingest, reviewer/corpus, snapshot lifecycle và phê duyệt riêng trước cloud.
- Backend/AI/Frontend: các mục P và artifact Pydantic trong proposal; chưa đánh dấu đã duyệt.
- Chưa xác minh upload/download đầy đủ, race publication, hiệu năng retrieval hoặc production.
- Rate limiter không dùng chung nhiều process/instance; restart reset quota. Frontend CI vẫn chỉ nhắm main.
- Frontend còn scaffold và đường dẫn import chưa khớp (`src/main.tsx` trỏ `./App.tsx` không tồn tại);
  chưa chạy build hoặc nghiệm thu UI. Nhóm Frontend cần xử lý riêng, không coi toàn dự án Tuần 1 đã đóng.
- Ba file local BACKEND_GUIDE.md, ROOMS_API.md, TEST_ACCOUNT_LOGIN.md được giữ ngoài commit bàn giao.
- Supabase MCP chưa cấu hình trong các cấu hình Codex đã khảo sát; không kết nối cloud trong lượt này.
- Chưa có login reviewer được chỉ định; không tự chọn tài khoản từ URL PR.

## ✅ Checklist trước khi yêu cầu Review

- [x] Đã rà soát code và ranh giới thay đổi theo cấu trúc dự án.
- [ ] Linter và type check cùng hoàn tất: Ruff đạt; chưa có bằng chứng type check riêng.
- [x] Rà soát staged để loại secrets, .env thật, cache, dữ liệu cá nhân và file được bảo vệ.
- [x] Đã có/cập nhật kiểm thử hành vi và phân biệt mock với local PostgreSQL.
- [x] Backend CI thực tế đã thành công tại `40c79d4`, bao gồm bước Ruff mới (link ở trên).
- [x] Đã cập nhật tài liệu API/database và các giới hạn còn lại.
