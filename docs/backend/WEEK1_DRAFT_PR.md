# Draft PR Backend Week 1

Base: `dev`. Head: `feat/backend-db-storage`. Tạo ở chế độ **Draft** và kiểm tra PR trùng trước.
Tiêu đề: `feat(backend): Week 1 foundation, contract upload and draft legal vector storage`

Nội dung dưới đây theo `.github/pull_request_template.md`, dùng sau khi push được xác nhận.
Không có gh trong PATH ở môi trường bàn giao; file này không phải bằng chứng PR đã được tạo.

## 📌 Tóm tắt thay đổi (Summary)

Backend có FastAPI/health, cấu hình Supabase, API đọc phòng công khai, upload hợp đồng private
với verified owner và xử lý upload dở dang, cùng rate limit bộ nhớ cho dev một process.
Backend CI nhận PR vào dev/main và truyền lỗi pytest thành lỗi job.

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

Agent chạy mới từ backend bằng .venv, `PYTHON_DOTENV_DISABLED=1`, tắt bytecode/cache:
**240 pytest passed**, Ruff gồm app/scripts/chẩn đoán đạt, pip check đạt; một cảnh báo Starlette deprecation.
YAML và kiểm tra truyền mã lỗi CI được xác minh local; chưa quan sát GitHub Actions runner thực tế.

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
- Ba file local BACKEND_GUIDE.md, ROOMS_API.md, TEST_ACCOUNT_LOGIN.md được giữ ngoài commit bàn giao.

## ✅ Checklist trước khi yêu cầu Review

- [x] Đã rà soát code và ranh giới thay đổi theo cấu trúc dự án.
- [ ] Linter và type check cùng hoàn tất: Ruff đạt; chưa có bằng chứng type check riêng.
- [x] Rà soát staged để loại secrets, .env thật, cache, dữ liệu cá nhân và file được bảo vệ.
- [x] Đã có/cập nhật kiểm thử hành vi và phân biệt mock với local PostgreSQL.
- [ ] Các kịch bản GitHub Actions CI chạy thành công — chờ kết quả runner thực tế.
- [x] Đã cập nhật tài liệu API/database và các giới hạn còn lại.
