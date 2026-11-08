# Pre-PR audit fixes — kiểm chứng và giới hạn

Ngày 2026-10-29, nhánh `feat/backend-mvp-completion-dev`, nền `4019ddb`.
Không commit/push/PR, không gọi cloud, không sửa migration 0001–0009 hoặc ba tài liệu local bảo vệ.
Bản này thay thế các kết luận High/Medium của snapshot 128 file trước sửa; lịch sử kết quả
548 pytest / 70 local assertions được giữ ở tài liệu cũ, không phải kết quả cuối của lượt này.

| Phát hiện | Cách sửa | Bằng chứng |
| --- | --- | --- |
| HIGH: upload scratch bị bỏ sau crash | Journal UUID trước byte đầu, OS parent/child locks, root private, recovery chỉ nhận manifest/host hợp lệ; multipart spool và validator dùng cùng workspace | Test process `os._exit` trước DB/trong Storage/sau ready, parser cancel/disconnect, orphan recovery idempotent, lỗi FS/ACK và manifest/host sai |
| HIGH: worker tạo scratch muộn sau deletion | Migration 0010: execution đăng ký trước download; active execution chặn reclaim/deletion kể cả lease hết hạn; cleanup byte + join child rồi mới ACK; old claim v1 bị thu hồi | 23 SQL files đạt trên DB disposable; HTTP local pause trước/trong/sau download, hết lease + cancellation rồi resume; kill thật trong download + restart recovery |
| MEDIUM: mất media ID khi reload | Migration 0011: owner `ManagedImage` giữ snapshot `id`, thêm `media_id` nullable; GET owner media có phân trang để lấy cả ảnh chưa attach | SQL reload/reattach tạo snapshot mới cùng media ID, cross-owner denied; HTTP owner reload và private preview; DTO/OpenAPI cập nhật |
| MEDIUM: real mode nhận mock | `demo=False` từ chối MockAIAdapter ở mọi environment, không fallback provider lỗi | Regression environment development/test/production, explicit demo gate, provider exception propagation an toàn |
| MEDIUM: thứ tự commit sai | Kế hoạch đặt 0007 trước 0008, tiếp theo 0009 → 0010 → 0011 | Danh sách theo dependency; chưa dựng/test từng commit trung gian |

## Giao thức worker v2 và rollout có ảnh hưởng tương thích

**Phải dừng và drain toàn bộ worker v1 trước khi áp dụng 0010.** Kiểm tra không còn process
v1 đang download/giữ RAM/scratch; `status != running` hay lease hết hạn KHÔNG đủ làm bằng chứng.
Migration khóa bảng jobs và từ chối khi còn `running`, nhưng điều kiện đó chỉ là lớp bảo vệ
bổ sung. Worker v1 không còn public claim RPC; worker v2 yêu cầu schema 0010.
Không áp dụng online bằng cách để cả hai binary tiếp tục nhận việc. Chỉ bật workers sau migration,
triển khai code mới và xác minh root workspace được bảo vệ. 0011 là bổ sung DTO/RPC owner media.

Thứ tự DB: 0001 → 0002 → 0003_contract_extractions → 0004 → 0005 → 0006 → 0007 → 0008 →
0009 → 0010_review_execution_barrier → 0011_owner_media_identifiers. Vector draft là nhánh riêng.
Không chạy lại migration đã áp dụng. Chưa có phép triển khai cloud trong tác vụ này.

Active execution không có TTL tự động: chỉ process đang giữ OS locks hoặc recovery của đúng
root/host sau khi lấy được cả hai locks mới xóa byte rồi ACK qua service-only RPC. Host chưa
truy cập được, journal hỏng/mất, child còn sống, filesystem lỗi hoặc DB lỗi => deletion tiếp tục
pending; không tự suy ra process đã chết từ PID, tuổi file hay lease. Release tombstone cũng chặn activation tới muộn sau timeout; ACK tới sau parent đã xóa
không tái tạo metadata. Journal giữ lại khi ACK lỗi,
kể cả byte đã được dọn, để retry sau restart. Root và `.host` phải là ổ private bền qua restart,
không dùng ephemeral shared temp để tuyên bố recovery nhiều host. Không copy marker sang host
khác để giả xác nhận. Chưa có điều phối recovery đa host hoặc quy trình khôi phục root bị mất.

Giới hạn rõ: worker còn sống có thể vẫn giữ byte trong RAM hoặc đang hoàn tất network call;
không hứa xóa tức thời RAM. Deletion chưa được xác nhận khi execution chưa quiescent. Sau ACK,
không còn source/scratch trong workspace và child đã kết thúc; metadata journal có thể còn lại
nếu crash trước bước xóa directory. OS administrator/runtime identity vẫn là trusted boundary.

## Upload workspace: vận hành an toàn

Đặt `UPLOAD_WORKSPACE_ROOT` / `EXECUTION_WORKSPACE_ROOT` thành đường dẫn tuyệt đối kết thúc
bằng `safenest-upload-workspaces` / `safenest-execution-workspaces`; mặc định là sibling của
AI_WORKSPACE_ROOT hoặc thư mục riêng dưới OS temp. Python tạo directory 0700; Windows kiểm
tra ACL owner/runtime + SYSTEM/admin/OWNER RIGHTS, POSIX kiểm owner/mode. Root có ACL rộng
bị từ chối, không tự sửa ACL. Bảo vệ cả parent directories, giới hạn quyền OS của runtime;
kiểm tra Windows ACL được cache trong process, thay ACL phải restart/drain để kiểm tra lại.

Từ `backend`, terminal riêng không nạp .env:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -B -m scripts.recover_upload_workspaces
.\.venv\Scripts\python.exe -B -m scripts.recover_upload_workspaces --apply
```

Dry-run mặc định; apply chỉ dọn workspace cùng host, UUID/manifest đúng và cả hai locks rảnh.
Không quét các prefix tempfile cũ hoặc thư mục không nhận diện; không có tuổi/retention mới.
Journal/FS hỏng được giữ để xử lý; công cụ trả exit 1 nếu failed/unrecognized. Không in ID,
path, source hoặc token. Đây chỉ là cleanup local, **không xác nhận DB/Storage thành công**.
Đối soát pending DB/object tiếp tục theo 0009 và runbook offline, drain writers trước apply;
không promote ready hoặc xóa object chỉ vì thấy local journal. 409/unknown conflicts giữ nguyên.

## Owner media cho Frontend

1. POST `/api/v1/landlord/listings/{listing_id}/media` nhận `file_id` ổn định.
2. Reload: GET cùng path `?limit=20&offset=0` nhận `listing_id,items,limit,offset,has_more`.
   Chỉ ready assets của owner/listing hiện tại; trả 404 cho chủ khác, 422 cho UUID/pagination sai.
3. Dùng `items[].file_id` làm request `images[].media_id` khi patch/create version.
4. Owner listing/version response có snapshot `images[].id` và asset `images[].media_id`;
   hai ID có mục đích khác nhau. Legacy seed chỉ có metadata có thể trả `media_id=null`:
   không dùng snapshot ID thay asset ID, phải upload asset quản lý trước khi attach lại.
5. Không trả Storage path/owner ID ở media page; public image DTO không có media_id mới.

Mọi DTO mới vẫn là lựa chọn prototype cần Frontend/nhóm trưởng duyệt; không tự biến thành
quyết định kiến trúc. Không sửa thuật toán/prompt/model/retry Gemini hoặc hợp đồng OCR nhóm AI.

## Kết quả và điều kiện còn lại

- Lượt integration mới nhất: **90 assertion đạt**, exit 0; Auth/PostgREST/Storage thật trên
  stack mới dùng dữ liệu giả, mock analysis được ghi rõ. Hai process OCR cạnh tranh cùng job;
  pause/resume/crash dùng process worker thật và DB execution fence, không chỉ in-memory lock.
- **23 SQL files**: bootstrap + 11 migrations + 9 smokes + vector draft/smoke. Historical smoke
  chạy ngay sau migration tương ứng, trước thay đổi protocol 0010; không sửa test cũ để vượt lỗi.
  Fixture SQL rollback và post-check đạt; HTTP fixture commit để service đọc rồi xóa toàn stack.
- Kiểm tra cuối: **586 pytest PASS** (tăng 38 từ 548), 1 deprecation đã có; **Ruff/pip check PASS**.
  Chi tiết kết quả và staged snapshot: [MVP_VALIDATION_STATUS](MVP_VALIDATION_STATUS.md).
- Chưa production-ready: rollout v1→v2, multi-host recovery/volume loss, shared rate counter,
  thực tế Gemini/RAG/LLM, retention/quota/policy và các quyết định P vẫn cần trưởng nhóm/AI/Frontend.
- Không có cloud integration, không chứng nhận secure erase ổ đĩa/pagefile, không cam kết
  exactly-once provider billing, không tự áp retention cho execution records.

Bằng chứng crash ở đây là process exit/kill, không phải mô phỏng mất điện hoặc hỏng ổ đĩa.
File journal được flush/fsync trước source; không chứng nhận durability của mọi filesystem,
secure erase, volume loss hay disaster recovery đa host.
