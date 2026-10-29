# VS Code: PostgreSQL diagnostics và tài liệu local được bảo vệ

Ngày đối chiếu 2026-10-29. Worktree `backend-mvp-dev`, nhánh `feat/backend-mvp-completion-dev`.
**Người dùng đã xác nhận xử lý xong và VS Code hiện 0 Problems** trong yêu cầu bàn giao.
Agent không truy cập trực tiếp được danh sách Problems, không xác nhận riêng từng source/message
trong 13 SQL errors cũ. Phân tích dưới đây là lịch sử; không cần sửa SQL để xử lý lại.

## SQL bootstrap

`backend/migrations/tests/bootstrap_minimal_supabase.sql` dùng PostgreSQL: `DO $$`,
PL/pgSQL `IF ... THEN`, `RAISE EXCEPTION`, `current_setting`, regex `!~` và kiểu `uuid`.
Không chuyển những phần này thành T-SQL. Script có guard DB disposable/local và owner;
không chạy trên database đã có Auth schema hoặc trên hosted project.

File nguyên bản đã chạy thành công trên PostgreSQL 17.11 trong lượt trước; công cụ HTTP
local mới cũng chạy lại exact bootstrap trong database template0 riêng, sau đó chuỗi
0001–0008 và các smoke/vector regression. Không sửa bootstrap để làm editor hết lỗi.

Metadata extension đang cài được đọc từ package manifest:

- `ms-mssql.mssql` 1.47.0 đăng ký language ID `sql`, đuôi `.sql`, có IntelliSense/error checking.
- `cweijan.vscode-postgresql-client2` 9.0.2 cũng đăng ký `sql`, không tạo language riêng `postgres`.
- `mtxr.sqltools` 0.28.6 cũng nhận `sql`. Tên extension có PostgreSQL không tự đảm bảo file
  đang được phân tích bằng dialect PostgreSQL.

Kết hợp SQL đã thực thi được và các extension cùng nhận `.sql`, lỗi từ SQL Server parser là
chẩn đoán có cơ sở mạnh. Để xác nhận chính xác 13 thông báo, xem cột **Source** trong Problems:
chỉ phân loại là sai dialect nếu source là MSSQL/T-SQL và nội dung tương ứng cú pháp PostgreSQL.
Nếu source là PostgreSQL thì cần đối chiếu từng message, không tự bỏ qua.

## Workspace đề xuất, không tự cài extension hoặc kết nối database

File [SafeNest-PostgreSQL.code-workspace](../../SafeNest-PostgreSQL.code-workspace) là cấu hình
**tùy chọn, chưa tự mở/áp dụng**. Nó chỉ mở worktree hiện tại, gán migration SQL sang language
ID `postgres` và đề xuất `uniquevision.vscode-plpgsql-lsp`. ID và cấu hình tắt Execute Query
được đối chiếu với [README chính thức của extension](https://github.com/UniqueVision/plpgsql-lsp#vscode-settings-sample).
Không chứa connection string, mật khẩu hoặc key. Không tự cài phần mềm hoặc đổi user settings.

Các bước người dùng tự chọn:

1. Mở workspace đề xuất bằng **File → Open Workspace from File**.
2. Nếu muốn dùng extension được đề xuất, tự review/cài nó. Ở lần khảo sát trước chưa có language `postgres`;
   chỉ thêm files.associations khi chưa có extension hỗ trợ sẽ không tạo parser PostgreSQL.
3. Với file SQL, dùng **Change Language Mode** chọn PostgreSQL/Postgres do extension cung cấp.
   Nếu dùng extension khác, đối chiếu language ID của extension đó; không gán `pgsql` tùy ý.
4. Nếu diagnostics MSSQL cũ còn tồn tại, Reload Window; có thể Disable (Workspace) MSSQL
   cho workspace PostgreSQL này, không disable toàn máy. Không tắt PostgreSQL validation.
5. Language server cần database metadata thì chỉ cấu hình local disposable có chủ đích bằng
   cơ chế an toàn riêng. Không paste credentials vào workspace được commit, không chọn cloud
   và không bấm chạy migration trong editor để thử diagnostics.

Syntax highlighting/language mode không thay thế PostgreSQL smoke test và không chứng minh
FK, RLS hoặc GRANT hoạt động. Extension [SQL (PostgreSQL)](https://marketplace.visualstudio.com/items?itemName=shinichi-takii.sql-postgresql)
cũng có language mode riêng để tô màu PostgreSQL, nhưng chưa được cài hoặc chọn trong lượt này.

## Hai cảnh báo Markdown: chỉ báo cáo

Trong **bản local ở thư mục repo gốc**, kiểm tra cấu trúc file `docs/backend/BACKEND_GUIDE.md`
xác nhận dòng không rỗng đầu tiên ở dòng 1 không phải H1, và byte cuối không phải newline.
Bản cùng tên trong worktree là bản Git khác: heading ở dòng 3 sau dòng trống, có newline cuối.
Không nhầm hai bản, không copy/ghi đè bản gốc để làm hết Problems.

- **MD041**: đưa heading H1 `# BACKEND GUIDE — SAFENEST AI` lên vị trí mở đầu phù hợp;
  xem xét nội dung local đứng trước nó riêng, không tự xóa hoặc biến phần đó thành heading.
- **MD047**: thêm đúng một newline cuối file mà không sửa nội dung khác.

Agent không sửa cả hai bản BACKEND_GUIDE, không tắt markdownlint, không stage chúng.
Việc sửa file local vẫn do người dùng xử lý riêng; báo cáo 0 Problems không cấp quyền cho
agent ghi đè nội dung. Ba tài liệu local được bảo vệ vẫn phải
đối chiếu hash trước khi chuẩn bị commit/PR.
