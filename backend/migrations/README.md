# Database migrations

## Legal RAG 0004 — Phase 3C, applied to development

`0004_legal_rag_storage.sql` implements Gemini Embedding 2 storage (`vector(768)`),
versioned namespaces, source/context records, ingestion checkpoints and backend-only search RPCs.
It was applied to the owner-approved development project `fntbymywgrjrdghqmixp` after a
read-only preflight. The migration was verified there with the synthetic transactional smoke
test. Do not apply it to another project without its own preflight and explicit authorization.

The old BKAI draft is not a prerequisite and must not be applied for Phase 3C. Migration 0004
uses `legal_rag_*` names, pgvector >= 0.8.0 in `extensions`, existing Supabase roles, and no
foreign keys into unrelated application tables. It does not rerun or alter 0001–0003.
The full-corpus ingestion worker is resumable and uses this schema. See
[Phase 3C handoff](../../docs/ai/LEGAL_INGESTION_PHASE3C.md) for commands, manifests and limits.

## Contract extractions 0003 — implementation nội bộ, chưa áp dụng shared database

`0003_contract_extractions.sql` là migration tuần tự hiện tại, áp dụng sau 0002 khi được
duyệt bởi database owner. Migration tạo `contract_extractions` để lưu metadata extraction và
đường dẫn private đến page/block text; không tạo endpoint, worker review hay pipeline RAG.
Migration chưa được chạy trên `safenest-ai-dev` hoặc cloud trong phạm vi implementation OCR.

## Legacy BKAI vector schema draft — chỉ đã kiểm thử scratch local

BKAI `bkai-foundation-models/vietnamese-bi-encoder`, 768 chiều, PostgreSQL + pgvector là
đề xuất chưa có Decision Log phê duyệt riêng. Schema/quyền/pipeline chi tiết vẫn chờ duyệt.
File [drafts/0003_legal_vector_corpus.sql](drafts/0003_legal_vector_corpus.sql) được giữ riêng
khỏi migration đã áp dụng; số `0003` trong tên draft là lịch sử, không phải migration tuần tự
hiện hành. **Không chạy tự động hoặc chạy trên cloud lúc này**.
Người dùng xác nhận đã áp dụng 0001 → 0002 → draft 0003 trong scratch local,
PostgreSQL 17.11 + pgvector 0.8.2, và smoke test vector mới nhất đạt: cosine, FK/UNIQUE,
ACL 25 cột, RLS, verified_active và rollback. Đây là bằng chứng người dùng báo lại;
agent không chạy lại SQL. Draft vector vẫn chưa được phê duyệt hoặc triển khai cloud.
Không sửa/chạy lại 0001/0002. Sau khi được duyệt, gán một số migration mới chưa sử dụng,
đưa bản đã duyệt ra thư mục migrations và áp dụng một lần bằng database owner.

Draft tạo `legal_documents`, `legal_chunks`, `legal_chunk_embeddings`, view backend chỉ đọc,
constraints/index và guard snapshot; không tạo dữ liệu, không đụng bảng contracts/listings.
Nếu vector extension đã nằm ngoài schema `extensions` hoặc đã có đối tượng legal trùng tên,
script dừng để đối chiếu; không tự di chuyển extension hoặc xóa dữ liệu.

[Smoke test 0003](tests/0003_legal_vector_corpus_smoke.sql) chỉ dành cho Supabase/PostgreSQL
**local dùng thử** sau khi áp dụng cả ba migration; có danh tính Auth giả và `ROLLBACK`.
Không chạy smoke test này trên hosted dev. Xem thiết kế, giới hạn xác minh và checklist rollout tại
[LEGAL_VECTOR_STORAGE.md](../../docs/backend/LEGAL_VECTOR_STORAGE.md).

## Migration 0002 cho upload hợp đồng — người dùng đã áp dụng trên dev

`0002_contract_upload.sql` chạy sau 0001 khi được duyệt: tạo contracts, metadata owner,
upload_status theo dõi ghi dở dang, constraints/index/trigger và quyền backend có giới hạn.
Không sửa 0001, không tạo user/bucket hoặc mở quyền đọc hợp đồng cho client. Người dùng
đã chạy 0002 trên `safenest-ai-dev`, SQL Editor báo **Success. No rows returned**.
Không chạy lại 0002 trên project này. Người dùng đã thử đăng nhập/chép access token,
upload JPEG **HTTP 201**, kiểm tra metadata `upload_status=ready` và thấy `source.jpg`
trong Storage; thiếu token **HTTP 401 / AUTHENTICATION_REQUIRED**; văn bản tên `fake.pdf`
**HTTP 415 / UNSUPPORTED_MEDIA_TYPE**. Chưa xác minh `owner_id`, không phát sinh dữ liệu
sau lượt thất bại, PDF/PNG hợp lệ, file rỗng/quá dung lượng hoặc toàn bộ grants/RLS.
Agent chưa chạy SQL ở local hay từ xa. Chi tiết đề xuất schema/recovery và hướng dẫn thử tại
[CONTRACT_UPLOAD.md](../../docs/backend/CONTRACT_UPLOAD.md). Hướng dẫn 0001 bên dưới
chỉ áp dụng cho môi trường chưa chạy 0001, không chạy lại trên dev đã hoàn tất.

## Trạng thái triển khai được người dùng xác nhận — 2026-10-25

Người dùng đã áp dụng `0001_listing_foundation.sql` lên `safenest-ai-dev`, sau đó tự
chạy kiểm tra thật: đọc bảng `listings` **OK, 0 dòng**, bucket `contracts` **tồn tại,
private=True**. Không chạy lại migration trên project này. Đây là kết quả người dùng
báo lại; agent không kết nối hoặc chạy SQL từ xa trong bước hoàn tất mốc.

**Chưa xác minh:** SQL smoke test, các luồng ghi/kiểm duyệt và hành vi grants/RLS,
upload/download file. Đọc bảng rỗng và metadata bucket thành công không chứng minh
các luồng này hoạt động. Hướng dẫn áp dụng bên dưới dành cho môi trường chưa áp dụng.

## Phạm vi và thứ tự

1. Áp dụng **`0001_listing_foundation.sql`**, một lần, bằng database owner trên Supabase.
2. Áp dụng **`0002_contract_upload.sql`** sau 0001 khi phạm vi upload đã được duyệt.
3. Áp dụng **`0003_contract_extractions.sql`** sau 0002 khi phạm vi Stage 1 OCR đã được duyệt.
4. **Chỉ ở Supabase local dùng thử**, chạy `tests/0001_listing_foundation_smoke.sql` sau migration.
   Đây là bộ kiểm thử với dữ liệu giả và `ROLLBACK`, không phải migration triển khai.

0001 là migration đầu tiên; 0002 bổ sung upload và 0003 bổ sung extraction metadata như ghi ở đầu tài liệu. Không dùng
`IF NOT EXISTS` để che giấu schema lệch thiết kế. Nếu project đã có bảng/type/view/function
cùng tên hoặc schema `safenest_private`, dừng và đối chiếu trước; không xóa đối tượng đang có.
Migration có `BEGIN`/`COMMIT`; lỗi phải hủy toàn bộ transaction, không chạy tiếp từng đoạn.

Nguồn: `docs/architecture/DATABASE.md` v1.4, `DECISION_LOG.md` D-01/02/06/09/16,
`SYSTEM_ARCHITECTURE.md`, `docs/api/API_CONTRACT.md` v1.3,
`docs/backend/BACKEND_GUIDE.md`, `docs/product/BUSINESS_RULES.md`.

## Những phần tài liệu chưa chốt và lựa chọn triển khai

Đây là cách cụ thể hóa schema logic, chưa phải hợp đồng request/response HTTP đã được nhóm duyệt:

- Địa chỉ: `address_line`, `province` bắt buộc; `district`, `ward` tùy chọn dạng text.
  Không khóa vào mã hành chính hoặc riêng Đà Nẵng. Vĩ độ/kinh độ kiểu numeric, có kiểm tra
  phạm vi và phải cùng có hoặc cùng vắng. Chưa quyết định mức chính xác địa chỉ được công khai;
  backend phải lọc trường theo quyết định sản phẩm trước khi mở API công khai.
- Tiền: `rent_vnd`, `deposit_vnd`, `amount_vnd` là bigint VND nguyên, không âm.
  Tiền thuê là giá cơ bản theo tháng, không cộng phụ phí. Cọc `NULL` nghĩa là chưa biết,
  không được đổi thành 0 khi lọc/hiển thị; 0 chỉ khi đã xác nhận không thu cọc.
  Draft phải có tiêu đề, địa chỉ, giá thuê, diện tích và availability hợp lệ.
- `area_m2` là numeric(10,2), phải dương. `availability` là text không rỗng,
  `available_from` là date tùy chọn; chưa tự đặt enum mà tài liệu chưa quy định.
  `amenities` là text[] để hỗ trợ truy vấn containment; danh mục chuẩn cần nhóm chốt.
- `cost_type` và `billing_period` chưa có danh mục: giữ text; mỗi loại phí chỉ có
  một dòng trên một phiên bản. `specified` bắt buộc amount; `unknown`/`not_applicable`
  bắt buộc amount NULL. Rent và deposit nằm trên phiên bản, không lặp vào phụ phí.
  Các giới hạn độ dài nội dung/số ảnh chưa được tài liệu quy định, chưa tự đặt.
- API moderation có `needs_more_info`, nhưng enum phiên bản database không có trạng thái đó.
  Giữ đúng enum database; RPC chỉ xử lý approved/rejected. Cần nhóm quyết định mapping/
  bổ sung trạng thái bằng migration khác trước khi triển khai API needs_more_info.
- Không có ma trận RLS cụ thể. Theo kiến trúc frontend -> FastAPI -> Supabase,
  migration chọn **không cho client truy cập trực tiếp bảng hoặc RPC**. Không tự mở
  quyền đọc toàn bộ phiên bản vì có ghi chú kiểm duyệt riêng tư.
- Chưa triển khai verification cases, badges, review worker/RAG hoặc pgvector runtime: chúng
  không phải phụ thuộc FK của phần đọc danh sách/chi tiết. Contract upload và Stage 1 extraction
  tồn tại nhưng chưa tự tạo review. Không suy ra verified từ approved.
- Phê duyệt đổi pointer ngay cả khi tin đang hidden/admin-blocked; bộ lọc công khai vẫn
  loại tin đó. Không có đường phê duyệt nào tự xóa block hoặc bật landlord visibility.

## Các đối tượng chính

| Bảng | Mục đích |
| --- | --- |
| profiles | Hồ sơ và consent chia sẻ số điện thoại, tách khỏi dữ liệu phòng công khai |
| user_roles | Vai trò tenant/landlord/admin; một người có thể có nhiều vai trò |
| listings | Chủ tin, visibility, admin block và pointer phiên bản công khai |
| listing_versions | Snapshot nội dung phòng, vị trí, giá, cọc, diện tích, trạng thái kiểm duyệt |
| listing_images | Đường dẫn ảnh và thứ tự theo phiên bản; không tạo hay sửa bucket |
| listing_costs | Phụ phí và mức độ công bố thông tin theo phiên bản |
| listing_moderation_logs | Audit việc gửi duyệt, duyệt/từ chối, rút tin và ẩn/bỏ ẩn khẩn cấp |

View `public_room_versions` dành cho backend: chỉ trả phiên bản hiện tại approved,
visibility visible và không admin-block; không có số điện thoại, reviewer hay lý do kiểm duyệt.
Ảnh và phí được backend lấy bằng `listing_version_id` đã lấy từ view, không bằng version
ID do người dùng tự gửi. View không chứa ảnh/phí dạng JSON hoặc triển khai pagination HTTP.
Sort theo lần duyệt dùng `published_at`. Index là ứng viên theo bộ lọc; chưa có EXPLAIN/
đo hiệu năng. Foreign key user trỏ `auth.users`; không tự tạo user/profile/role mặc định.
Các quan hệ không cascade xóa tin/snapshot/audit để tránh mất lịch sử ngoài ý muốn.

## Quyền, bất biến và giao dịch

- Bật RLS cả 7 bảng, không tạo policy allow cho anon/authenticated: mặc định từ chối.
  Đồng thời revoke mọi quyền bảng/view/RPC liên quan từ PUBLIC, anon, authenticated.
- `service_role` bypass RLS theo Supabase, được SELECT các bảng/view và ghi có giới hạn
  từng cột. Backend vẫn phải kiểm tra JWT, role, ownership, consent và rate limit.
  RLS không bảo vệ dữ liệu khỏi một service key bị lộ hoặc backend thiếu kiểm tra quyền.
- Không cho service_role ghi `user_roles`: việc cấp vai trò (đặc biệt admin) phải qua
  quy trình quản trị server có kiểm soát bằng database owner, ngoài migration này.
- Không cho service_role ghi trực tiếp pointer, status kiểm duyệt, admin block hay audit.
  Các RPC `submit_listing_version`, `moderate_listing_version`, `set_listing_admin_block`,
  `withdraw_listing_version` chỉ service_role được execute; dùng SECURITY DEFINER,
  search_path rỗng và tên bảng có schema rõ ràng.
- RPC nhận `p_actor_id` từ **JWT đã được backend xác minh**, tuyệt đối không lấy từ body.
  RPC kiểm tra role lưu trong DB/ownership; caller service_role vẫn là ranh giới tin cậy,
  không có khả năng tự chứng minh UUID được truyền là danh tính người gọi.
- Duyệt + pointer + audit cùng transaction. Block/unblock + audit cùng transaction.
  Landlord show chỉ cập nhật visibility, không thể bỏ admin block.
- Composite FK bảo đảm public pointer thuộc chính listing; trigger yêu cầu approved.
  Snapshot đã submit không sửa nội dung/ảnh/phí được; child edits khóa phiên bản để
  tuần tự hóa với submit. Rút tin xóa pointer rõ ràng rồi chuyển withdrawn cùng transaction.
- Backend không được DELETE listing/version/log. Chưa triển khai lifecycle xóa/archival
  tin; admin SQL owner có đặc quyền và phải được kiểm soát riêng.

## Cách áp dụng trên Supabase (người vận hành tự chạy)

1. Xác nhận đúng project, review các lựa chọn còn mở bên trên; ưu tiên project thử nghiệm.
   Kiểm tra không có schema trùng và có bản sao lưu phù hợp nếu project đã chứa dữ liệu.
2. Dashboard -> SQL Editor -> New query. Dán **toàn bộ** `0001_listing_foundation.sql`,
   chạy bằng database owner. Không dán file smoke test lên project thật.
3. Kiểm tra cả 7 bảng, FK, index, trigger, grants và RLS trong Dashboard; ghi nhận migration
   này trong quy trình triển khai của nhóm. Đây là migration SQL thủ công, chưa có CLI
   migration runner/history tự động trong repo. Không chạy lại file sau khi đã thành công.
4. Migration gửi NOTIFY để PostgREST reload schema. Sau khi schema cache cập nhật,
   tự chạy từ `backend`: `.\.venv\Scripts\python.exe .\check_supabase_connection.py`.
   Bảng rỗng đọc thành công là hợp lệ; không cần seed để vượt qua kiểm tra kết nối.
   Nếu PGRST205 còn xuất hiện, kiểm tra project/schema được expose và schema cache.
5. Không mở grants/policies rộng chỉ để hết lỗi kết nối. Không thay đổi Storage.

## Kiểm tra local và mức xác minh hiện tại

Review 0001 ban đầu chỉ có bằng chứng tĩnh. Hiện người dùng xác nhận cả ba migration và
smoke test **vector** đã đạt trên scratch local như ghi ở đầu tài liệu. Chưa có xác nhận
SQL smoke test **0001 cho luồng phòng/kiểm duyệt** đã chạy; không suy rộng vector smoke
sang toàn bộ grants/RLS. Agent không chạy lại SQL hoặc kết nối Supabase cloud.
Unit test Python không chứng minh RLS/giao dịch đúng trên Supabase.

Khi có Supabase local dùng thử (đã có auth.users, anon, authenticated, service_role),
chạy từ `backend`, thay `<LOCAL_CONNECTION_STRING>` bằng kết nối local; không dùng
credential/project thật và không commit connection string:

```powershell
psql "<LOCAL_CONNECTION_STRING>" -v ON_ERROR_STOP=1 -f .\migrations\0001_listing_foundation.sql
psql "<LOCAL_CONNECTION_STRING>" -v ON_ERROR_STOP=1 -f .\migrations\tests\0001_listing_foundation_smoke.sql
```

Smoke test dùng dữ liệu giả để kiểm tra quyền, role/ownership RPC, snapshot bất biến,
phí unknown không thể bằng 0, pointer sai listing/non-approved, visibility/admin block,
audit và withdrawal; ROLLBACK toàn bộ dữ liệu test. Nếu lỗi, psql phải thoát khác 0.
Chưa có kiểm thử cạnh tranh nhiều session, EXPLAIN, PostgREST RPC tích hợp hay API
authorization thực tế. 0001 là nền tảng database cho GET /rooms và GET /rooms/{id},
đã được triển khai sau đó; xem [ROOMS_API.md](../../docs/backend/ROOMS_API.md).

### Bổ sung review: luồng ghi bằng service_role và quyền trigger

Smoke test có thêm một khối chạy dưới `SET LOCAL ROLE service_role`, kiểm tra
`current_user` để không vô tình chạy bằng owner. Khối này tự tạo listing và draft
bằng đúng các cột được cấp INSERT, lấy UUID do database sinh bằng RETURNING;
sửa draft; thêm/sửa/xóa ảnh và phí; giữ lại ảnh/phí rồi submit. Sau submit, cả sửa
nội dung lẫn INSERT/UPDATE/DELETE ảnh/phí đều phải báo SQLSTATE 23514, dữ liệu vẫn
giữ nguyên. Khối này nằm sau kiểm tra số audit của fixture cũ, không thay đổi kỳ vọng cũ.

Trigger functions hiện là SECURITY INVOKER (mặc định), không đổi thành DEFINER.
Khi DML trực tiếp từ service_role, các truy vấn trong trigger dùng quyền service_role;
khi DML từ RPC SECURITY DEFINER, chúng dùng ngữ cảnh owner của RPC.
`guard_snapshot_child` dùng SELECT ... FOR UPDATE, `guard_public_pointer` dùng
SELECT ... FOR SHARE trên `listing_versions`. Theo
[tài liệu PostgreSQL SELECT](https://www.postgresql.org/docs/current/sql-select.html),
khóa hàng cần SELECT trên các cột được đọc và UPDATE trên ít nhất một cột của bảng.
Migration hiện đã cấp SELECT cả bảng và UPDATE các cột nội dung cho service_role;
không cần suy ra phải cấp UPDATE cho status/id hay toàn bảng. Đây là kết luận review
tĩnh, chưa phải bằng chứng thực thi trên PostgreSQL của project.

Luồng mới kích hoạt khóa FOR UPDATE khi sửa ảnh/phí draft. Sau phê duyệt bằng RPC,
test cập nhật visibility trực tiếp bằng service_role với pointer approved khác NULL,
để thực sự chạy nhánh FOR SHARE; tạo listing với pointer NULL không kiểm tra được nhánh này.
Không mở thêm GRANT, không sửa migration chính khi chưa có lỗi thực tế chứng minh.
Tham khảo thêm ngữ cảnh quyền mặc định trong
[PostgreSQL CREATE FUNCTION](https://www.postgresql.org/docs/current/sql-createfunction.html).

### Gửi file nguyên bản để review

Trong VS Code Explorer, nhấp phải file SQL -> Reveal in File Explorer, rồi đính kèm
file `.sql` trực tiếp vào công cụ review. Gửi migration chính và smoke test thành hai
file riêng; có thể gửi kèm README để reviewer biết thứ tự và giới hạn chạy.
Không lấy SQL từ bản render chat/Markdown, không đổi đuôi thành `.md`, không thêm
code fence hoặc escape ký tự SQL. File SQL trong repo đã được quét các dấu hiệu
Markdown như code fence, `*text*`, backslash trước dấu chấm/dấu sao/comment; không thấy.
Việc quét ký tự không thay thế parser hoặc kiểm thử PostgreSQL.

Có thể đối chiếu SHA256 của file gửi và file gốc bằng lệnh PowerShell từ repo root:

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\backend\migrations\0001_listing_foundation.sql
Get-FileHash -Algorithm SHA256 -LiteralPath .\backend\migrations\tests\0001_listing_foundation_smoke.sql
```
