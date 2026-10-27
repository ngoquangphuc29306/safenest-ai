# Hướng dẫn phát triển SafeNest AI

Áp dụng cho toàn repo. Đọc hướng dẫn trước khi sửa và giữ các thay đổi local đúng đang có.
Chỉ thay đổi phần thuộc nhiệm vụ; không refactor toàn bộ code để đáp ứng hướng dẫn này.

## Nguồn tham chiếu và xử lý điểm chưa thống nhất

- Đọc [README](README.md), [quyết định kiến trúc](docs/architecture/DECISION_LOG.md),
  [kiến trúc hệ thống](docs/architecture/SYSTEM_ARCHITECTURE.md) và tài liệu liên quan đến nhiệm vụ.
- Endpoint, schema HTTP và error envelope theo [API contract](docs/api/API_CONTRACT.md).
  Database theo [DATABASE](docs/architecture/DATABASE.md) và migration thực tế.
  Giao tiếp AI theo [AI contract](docs/ai/AI_INTERFACE_CONTRACT.md).
- Đọc [backend guide](docs/backend/BACKEND_GUIDE.md) và hướng dẫn tính năng tương ứng.
  Giữ nguyên thay đổi local ngoài phạm vi, đặc biệt `BACKEND_GUIDE.md`; không tự khôi phục,
  ghi đè hoặc đưa thay đổi đó vào commit của nhiệm vụ khác.
- `DECISION_LOG.md` là nguồn quyết định kiến trúc theo quy tắc hiện có. Nếu tài liệu thiếu
  hoặc khác nhau, nêu rõ và ghi lựa chọn là đề xuất; không âm thầm sửa hợp đồng API,
  schema hoặc coi đề xuất là quyết định đã được nhóm duyệt.

## Chất lượng code và phân chia trách nhiệm

- Viết code dễ đọc, đặt tên rõ nghĩa; mỗi hàm/module có trách nhiệm rõ ràng.
- Dùng OOP khi mô hình trạng thái, hành vi hoặc dependency cần đến nó; không ép mọi chức năng
  thành class. Hàm đơn giản vẫn phù hợp khi giải quyết đúng nhu cầu.
- Áp dụng SOLID và design pattern cho vấn đề cụ thể. Tránh abstraction, interface,
  lớp bọc hoặc tầng trung gian chưa có nhu cầu thực tế.
- Giữ cấu trúc router/schema/service/repository/integration đang có:
  - Router xử lý HTTP, nhận đầu vào, gọi dependency/service và trả response schema.
  - Schema khai báo, kiểm tra kiểu dữ liệu đầu vào/đầu ra và giới hạn trường được công khai.
  - Service xử lý nghiệp vụ, quyền sở hữu, trạng thái và phối hợp các thao tác.
  - Repository/integration xử lý truy cập database, Storage và dịch vụ ngoài.
- Tái sử dụng cấu hình, cơ chế xác thực và error envelope của dự án. Không tạo cơ chế song song
  chỉ cho một endpoint hoặc chuyển nghiệp vụ/truy vấn dữ liệu vào router.

## Danh tính, quyền sở hữu và dữ liệu nhạy cảm

- Xác minh danh tính bằng cơ chế backend hiện có; kiểm tra role, ownership và trạng thái
  tài nguyên cho từng thao tác được bảo vệ. Không tin `owner_id`, user ID hoặc role do client gửi.
- Lấy owner từ danh tính đã xác minh. Service-role key có thể bypass RLS, không thay thế
  kiểm tra quyền ở backend và không được dùng làm token đăng nhập người dùng.
- Không đăng nhập người dùng trên singleton service client. Giữ hợp đồng và file nhạy cảm
  trong Storage private; không tạo public URL hoặc cấp quyền ngoài phạm vi API đã thống nhất.
- Không lộ token, mật khẩu, khóa, nội dung hợp đồng hoặc dữ liệu hợp đồng riêng tư trong log,
  lỗi hay tài liệu. Dùng thông báo lỗi an toàn và các mã định danh vận hành cần thiết.
- Không đọc/in `.env` thật trong công việc của agent; dùng `.env.example` với placeholder
  khi hướng dẫn cấu hình. Không commit credentials, `.env` thật hoặc file thử cá nhân.
- Tuân thủ [chính sách dữ liệu](docs/security/DATA_RETENTION.md) cho cả file gốc và dữ liệu phái sinh.

## Database, Supabase và thao tác MCP

- Supabase cloud hiện có phục vụ backend: PostgreSQL, Auth và Storage. Không tự tạo lại
  project, bảng hoặc bucket đang có để vượt qua lỗi kiểm tra.
- Thay đổi database phải dùng migration mới theo thứ tự trong `backend/migrations`.
  Không sửa/chạy lại migration đã áp dụng; đối chiếu schema hiện tại trước khi đề xuất thay đổi.
- Trước thao tác MCP lên database, xác định rõ nhiệm vụ, môi trường, project ID/hostname
  mong đợi, đối tượng và thao tác cần thực hiện; kiểm tra đúng project bằng metadata không nhạy cảm.
  Không thực hiện truy vấn khi chưa xác định được project hoặc phạm vi.
- Ưu tiên thao tác đọc khi khảo sát. Ghi dữ liệu, chạy DDL/migration hoặc sửa quyền chỉ khi
  nằm trong phạm vi được yêu cầu; không tự xóa dữ liệu, đổi khóa hoặc đổi grants/RLS ngoài nhiệm vụ.
  Không tắt trigger/RLS hay mở rộng quyền để làm cho kiểm tra đạt.

## OCR MVP theo quyết định D-16

- Quyết định D-16 (2026-10-27) chọn Gemini Vision làm OCR provider cho MVP, giữ PyMuPDF
  để trích xuất embedded PDF text và không triển khai self-hosted OCR model trong MVP.
- Backend phải kiểm tra chất lượng extraction, không mặc định kết quả OCR là chính xác và
  lấy model Gemini từ environment variables thay vì hardcode. Chi tiết quyết định nằm tại
  [DECISION_LOG.md](docs/architecture/DECISION_LOG.md#d-16--gemini-vision-as-the-mvp-ocr-provider).

## Vector database: phải thống nhất với nhóm AI trước khi tạo schema

- `bkai-foundation-models/vietnamese-bi-encoder`, vector 768 chiều và PostgreSQL + pgvector
  trên Supabase hiện là thiết kế đề xuất cho semantic retrieval văn bản pháp luật tiếng Việt;
  đây không phải nội dung của D-16 và chưa phải quyết định kiến trúc đã được duyệt.
- Không suy ra schema/vector đã triển khai chỉ vì backend đang dùng Supabase cloud. Cần một
  quyết định kiến trúc riêng trước khi tạo schema hoặc triển khai vector database.
- Cùng nhóm AI chốt revision, segmenter/version và pipeline tách từ thống nhất cho corpus/query,
  chunking, metadata, cách kết hợp keyword/vector, phép đo tương đồng và quyền truy cập trước khi triển khai.
  Thiết kế/migration nháp tại [LEGAL_VECTOR_STORAGE.md](docs/backend/LEGAL_VECTOR_STORAGE.md).
- `dek21` là tên lịch sử chưa xác định nguồn; `dangvantuan/vietnamese-embedding` là baseline cũ,
  không phải alias của checkpoint BKAI đang được đề xuất. Khi đổi checkpoint/pipeline phải có
  kế hoạch version/re-embedding; không trộn vector không tương thích trong một index.

## Rate limit cho API

- API cần rate limit, đặc biệt upload và tạo review để bảo vệ Storage, database, worker
  và chi phí AI. Upload đã có limiter bộ nhớ cho dev một process; cấu hình, semantics và
  giới hạn được ghi tại [RATE_LIMIT.md](docs/backend/RATE_LIMIT.md). Không coi bộ đếm này
  là quota dùng chung cho nhiều worker/instance; restart/reload sẽ reset trạng thái.
- Giữ các giới hạn đã ghi cho endpoint cụ thể trong API contract; không tự áp ngưỡng upload
  cho review hoặc contact. Review chưa được triển khai và cần chính sách riêng.
- Với review hoặc triển khai nhiều instance, nhóm cần chốt phạm vi endpoint, quota/cửa sổ đếm,
  burst/concurrency, cách đếm request thất bại/retry và cơ chế lưu bộ đếm dùng chung.
  Khi triển khai, tuân thủ HTTP 429, error envelope và `Retry-After` khi phù hợp theo API contract.

## Kiểm thử và báo cáo bằng chứng

- Test hành vi quan trọng ở cả luồng thành công và thất bại: validation, xác thực,
  ownership, trạng thái tài nguyên, lỗi dịch vụ ngoài và xử lý dữ liệu dở dang khi liên quan.
  Không viết test chỉ lặp lại cách triển khai.
- Phân biệt test giả lập, kiểm thử local với database thật và kiểm thử tích hợp trên cloud.
  Unit test đạt không chứng minh kết nối thật, upload thật hoặc grants/RLS hoạt động đúng.
- Chạy kiểm tra phù hợp với thay đổi. Với code backend, chạy từ `backend` bằng Python `.venv`:

  ```powershell
  $env:PYTHON_DOTENV_DISABLED='1'
  .\.venv\Scripts\python.exe -m pytest -v
  .\.venv\Scripts\python.exe -m ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py
  .\.venv\Scripts\python.exe -m pip check
  git diff --check
  ```

  Dùng terminal test riêng để không nạp `.env` thật. Test giả lập không được gọi dịch vụ từ xa.
  Với thay đổi chỉ có tài liệu, kiểm tra nội dung, liên kết và diff; không cần chạy lại toàn bộ test code.
- Báo kết quả đã quan sát, nguồn bằng chứng và giới hạn chưa kiểm chứng; không tự suy rộng
  từ HTTP thành công sang ownership, không còn dữ liệu dở dang hoặc toàn bộ quyền truy cập.

## Git và Pull Request

- Kiểm tra `git status`, nhánh và diff trước khi sửa; đọc file mới liên quan chưa được Git theo dõi.
  Không dùng `git reset --hard`, `git clean` hoặc khôi phục file làm mất thay đổi chưa commit.
- Công việc mới dùng nhánh riêng tạo từ `dev`, theo quy ước đặt tên của repo.
  Với tác vụ đang dở, giữ nhánh đã được người dùng chỉ định; không tự checkout, chuyển hoặc
  gom thay đổi local sang nhánh khác. Không commit/push trực tiếp lên `dev` hoặc `main`.
- PR dùng [.github/pull_request_template.md](.github/pull_request_template.md), mô tả thay đổi,
  kiểm tra và giới hạn; tuân thủ yêu cầu review hiện có. Đích PR phát triển là `dev`,
  theo xác nhận của người dùng; không đổi sang code trực tiếp trên `dev` hoặc tự merge.
- Không tự merge hoặc force push. Chỉ commit/push khi nhiệm vụ cho phép, stage riêng các file
  thuộc phạm vi và rà soát nội dung staged để loại secrets, `.env` thật, cache và dữ liệu cá nhân.
