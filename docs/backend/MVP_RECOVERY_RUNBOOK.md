# MVP: recovery upload, deletion và backup — local prototype

> Cập nhật sau audit: [MVP_AUDIT_FIXES](MVP_AUDIT_FIXES.md) mô tả protocol v2,
> scratch recovery và media ID; các số 548/70 và 0001–0009 bên dưới là checkpoint lịch sử.

Ngày 2026-10-29. Không phải quy trình đã nghiệm thu production. Không dùng tài liệu này để
kết nối cloud hoặc xóa dữ liệu đang phục vụ. Baseline: [DATA_RETENTION](../security/DATA_RETENTION.md),
[D-10/D-15](../architecture/DECISION_LOG.md), [handoff](MVP_FRONTEND_AI_HANDOFF.md).

## Upload journal bị bỏ dở

Migration mới `0009_upload_recovery.sql` nối sau 0008, không sửa migration cũ. Bảng
`upload_recovery_jobs` chỉ giữ UUID file/job, loại tài nguyên, state/attempt, token/lease và
timestamp; không lưu filename, nội dung, đường dẫn Storage, email hoặc token người dùng.
RLS default-deny, không cấp quyền base table/column cho anon/authenticated/service_role.
Ba RPC chỉ service_role thực thi; helper private bị revoke. Không có endpoint HTTP recovery.

Prototype này là **offline maintenance**, không phải cron cleanup chạy cùng upload:

1. Chọn đúng project LOCAL tách biệt, kiểm tra hostname/port và schema 0001–0009. Công cụ
   từ chối cloud, HTTPS, URL chứa userinfo/query/path, port khác `--expected-port`.
2. Dừng admission/API upload, worker và các script ghi file. Đợi các request Storage đang
   chạy kết thúc hoặc hủy và xác nhận không còn uploader cũ. Không chỉ dựa vào tuổi bản ghi;
   một upload đang chạy có thể ghi object sau khi cleaner xóa. Cờ xác nhận là lời cam kết
   operator, **không phải công cụ tự chứng minh hệ thống đã quiescent**.
3. Cấu hình biến môi trường local trong terminal riêng bằng cơ chế an toàn, không in/lưu key
   vào lệnh, tài liệu hoặc log. Công cụ không gọi dotenv. Cần `PYTHON_DOTENV_DISABLED=1`,
   `APP_ENV=development`/`test`, URL/key local và ba private bucket khác nhau. Không dùng key cloud.
4. Chạy dry-run từ `backend` (port dưới đây là stack thử mới của harness, không phải scratch cũ):

   ```powershell
   .\.venv\Scripts\python.exe -B -m scripts.recover_pending_uploads --expected-port 55321 --limit 20
   if ($LASTEXITCODE -ne 0) { throw 'Recovery preview failed' }
   ```

5. Chỉ sau xác nhận writers đã dừng và drain xong, áp dụng trên đúng local đã chọn:

   ```powershell
   .\.venv\Scripts\python.exe -B -m scripts.recover_pending_uploads --expected-port 55321 --limit 20 --apply --confirm-writers-stopped
   if ($LASTEXITCODE -ne 0) { throw 'Recovery incomplete; keep maintenance mode and inspect journal' }
   ```

Không chạy các lệnh trên sau khi harness đã dọn stack. Để tái lập kiểm thử có đủ local keys
trong RAM và lifecycle tự quản lý, dùng `python -B -m scripts.test_local_mvp_http --run`.

Ngữ nghĩa đã triển khai:

- Preview giới hạn 1–100, mặc định 20; chỉ ID/loại từ database, terminal chỉ in số lượng.
  Claim recheck điều kiện dưới row lock; preview không khẳng định mọi candidate đều đủ điều kiện.
- Chỉ nhận **pending ít nhất 2 giờ**. Đây là safety threshold prototype cần review, không phải
  retention policy. Ready, upload mới, contract đang xóa/có review/extraction, media đã được
  tham chiếu hoặc evidence đã nộp không bị nhận để xóa.
- Claim đồng thời tạo recovery journal và chuyển upload sang cleanup_required, chặn finalize
  cũ. Lease 180 giây/token mới cho mỗi lần claim, tối đa ba lần. Parent được khóa trước child.
- Xác minh lại server-generated path, UUID/loại/size và bucket private trước khi xóa đúng
  **một object**, không xóa prefix/bucket. Sau Storage acknowledgement mới discard metadata
  và đánh dấu completed cùng transaction. Crash giữa hai bước có thể remove lại cùng object.
- Storage/DB lỗi giữ journal; lease hết hạn có thể claim lại. Token cũ không được finish.
  Hết retry thành failed, metadata vẫn cleanup_required và không được phục vụ; cần vận hành
  điều tra, không reset counter/token hoặc force state để làm test xanh.
- **cleanup_required không có recovery journal bị giữ nguyên**. Upload 409 chủ ý giữ object
  vì không chứng minh mình đã tạo nó. Không tự nhận các hàng này, không bulk-delete chúng.
  Chưa có auto recovery cho artifact của legacy `ContractExtractionService`; adapter mới chỉ
  dùng pure extraction, không gọi persistence helper đó.
- Nếu metadata/parent thay đổi trong maintenance, claim/finish có thể từ chối; dừng và điều tra.
  `skipped`/`obsolete` hoặc candidates=0 không chứng minh mọi orphan đã được dọn; jobs đang
  giữ lease/failed và unknown cleanup không có trong preview. Preview có thể bị chiếm bởi
  các candidate bị chặn; operator cần xem DB catalog riêng, không loop vô hạn để che lỗi.

## Theo dõi chỉ đọc trên database local đã xác minh

Database owner có thể dùng các query sau trong công cụ local riêng. Chúng chỉ in số lượng,
không đọc bytes, filenames, key hoặc đường dẫn. Không cấp thêm quyền cho app để chạy báo cáo.

```sql
SELECT kind, status, count(*) FROM public.upload_recovery_jobs GROUP BY kind,status;
SELECT 'contract' AS kind,upload_status,count(*) FROM public.contracts GROUP BY upload_status
UNION ALL SELECT 'media',upload_status,count(*) FROM public.listing_media GROUP BY upload_status
UNION ALL SELECT 'verification',upload_status,count(*) FROM public.verification_documents GROUP BY upload_status;
SELECT status,count(*) FROM public.data_deletion_requests GROUP BY status;
SELECT status,count(*) FROM public.review_jobs GROUP BY status;
```

Ba query sau theo dõi xóa hợp đồng; chỉ chọn id/trạng thái/thời điểm, không join contracts,
không in path, filename hay requester id:

```sql
-- failed và hết lượt thử
SELECT id,status,attempt_count,last_error_code,created_at,updated_at,lease_expires_at
FROM public.data_deletion_requests WHERE status='failed' AND attempt_count>=3;
-- processing bị kẹt (lease hết hạn hơn 1 giờ)
SELECT id,status,attempt_count,last_error_code,created_at,updated_at,lease_expires_at
FROM public.data_deletion_requests
WHERE status='processing' AND lease_expires_at < now() - interval '1 hour';
-- accepted lâu chưa được worker nhận
SELECT id,status,attempt_count,last_error_code,created_at,updated_at,lease_expires_at
FROM public.data_deletion_requests
WHERE status='accepted' AND created_at < now() - interval '1 day';
-- failed còn lượt thử nhưng lâu không được thử lại (ví dụ bị chặn bởi review_executions/quiescence)
SELECT id,status,attempt_count,last_error_code,created_at,updated_at,lease_expires_at
FROM public.data_deletion_requests
WHERE status='failed' AND attempt_count<3 AND updated_at < now() - interval '1 day';
```

Không có công cụ tự động xóa object không có metadata hoặc phục hồi metadata chỉ từ bucket.
Đối chiếu inventory chỉ đọc trong phạm vi owner/resource được phép; object không rõ nguồn
gốc phải cách ly để điều tra. Giữ API/worker dừng cho đến khi các consistency checks đạt.

## Contract deletion và tombstone

DELETE acceptance chặn đọc/tạo review ngay; completed chỉ sau source, derived artifacts,
workspace và DB content được xử lý. Lease/token và quiescence fence ngăn worker cũ ghi lại.
`data_deletion_requests` giữ requester/resource UUID, timestamp/state; audit tối thiểu và
idempotency hash không chứa report. Không gọi acceptance 202 là đã xóa xong.

- 202 = đã nhận yêu cầu; `completed` = đã xóa vật lý.
- Mỗi lần thử thất bại, worker ghi log `contract_deletion_retry_required deletion_request_id=<uuid>`;
  dùng id này để đối chiếu với các query theo dõi ở trên.
- Mọi thao tác ghi để phục hồi (reset `attempt_count`, xóa object thủ công) cần owner duyệt
  từng trường hợp theo quy tắc Database/MCP trong AGENTS.md.
- Không gỡ read-block và không đổi `completed`.

`deletion_failed`/failed recovery cần retry/điều tra có kiểm soát. Không tự đổi completed,
gỡ read-block hoặc phục hồi nội dung. Chưa có API retention_exception, policy ngoại lệ,
thời hạn purge verification/media/archive/audit, hoặc công cụ expire ledger được duyệt.
Không tự gán 30 ngày thành bảo đảm xóa mọi backup; baseline chỉ nêu mục tiêu nội bộ.

## Backup/restore: kế hoạch cần nghiệm thu trước dữ liệu thật

Đã có app-only logical restore drill local: selected bytes, tombstone read-block/replay và
current-object ACL/RLS đạt, xem [integration audit](MVP_INTEGRATION_AUDIT.md). Chưa full
project/Auth/PITR restore hoặc independent ledger bền vững; chưa xác minh Supabase cloud.
Kế hoạch production vẫn cần nghiệm thu:

1. Ops/nhóm trưởng chốt RPO/RTO, retention, quyền truy cập và mã hóa backup DB/Storage;
   xác minh backup DB có/không bao gồm bytes Storage, provider retention và region. Không
   suy ra backup file đã có từ việc backup metadata database.
2. Có deletion ledger/tombstone độc lập, được bảo vệ và mới hơn recovery point để không
   mất yêu cầu xóa xảy ra sau backup. Chốt cách export/đồng bộ, kiểm chứng tính toàn vẹn,
   quyền đọc và thời hạn giữ tối thiểu. Hiện chưa có pipeline tự động này.
3. Restore vào project/local cô lập, API/Auth routes/worker/ingestion bị tắt. Đối chiếu
   schema version và Storage snapshot cùng epoch, không ghi đè môi trường đang phục vụ.
4. Replay mọi accepted tombstone sau backup **trước khi mở đọc**; fencing jobs cũ, chặn
   reads, xóa source/phái sinh/cache/workspace theo manifest đã xác minh và reconcile DB.
   Thiếu ledger hoặc không chứng minh đủ component thì không mở traffic.
5. Dùng hai tài khoản giả để test IDOR và original/derived reads, chạy lease/idempotency
   tests, xác nhận resource đã xóa không quay lại sau restart/worker replay. Lưu bằng chứng
   aggregate/audit an toàn, không đưa dữ liệu phục hồi vào log hoặc test artifact công khai.
6. Người có thẩm quyền sign-off trước phục vụ lại. Restore drill, retention exceptions,
   provider-side deletion và shared inventory nhiều máy vẫn là release blockers.

Không có lệnh cloud/backup destructive trong runbook; mỗi lần thực thi phải có phạm vi và
phê duyệt môi trường riêng. CI/unit/local happy path không thay thế kiểm chứng backup.
