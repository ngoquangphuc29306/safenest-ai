# AI provenance ledger — giao thức nội bộ v1

Trạng thái: implementation local trên nền `822ce650`, chưa triển khai cloud.
Không thay đổi HTTP/OpenAPI, D-15, candidate schema hoặc report version `1.0`.
Đọc cùng [AI trust boundary](AI_TRUST_BOUNDARY_FIXES.md),
[AI contract](../ai/AI_INTERFACE_CONTRACT.md) và [retention policy](../security/DATA_RETENTION.md).

## Phạm vi và quan hệ

Migration mới `0014_review_provenance.sql`, sau 0013; không thay migration cũ hoặc vector draft.

- `review_runs`: một hàng cho mỗi claim job; unique `(job_id, job_attempt)`;
  FK cùng job/review/contract; execution được gắn sau activation. Corpus được chọn
  được giữ cố định. Không suy ra retrieval đã chạy từ giá trị này.
- `review_component_calls`: từng operation/provider attempt, stage, generation,
  metadata kỹ thuật, start/finish receipt và cache-reuse reference cùng run.
- `review_report_provenance`: một liên kết report được chấp nhận tới run,
  candidate call và backend-validation call. FK ngăn tham chiếu chéo run/review.

`review_executions` tiếp tục bảo vệ liveness/cleanup. Release không đồng nghĩa
AI thành công. Ledger không thay OS locks, lease, journal hay deletion tombstone.

## Metadata và ranh giới tin cậy

`ComponentMetadata`/`MetadataEvent` có `extra="forbid"`. SQL kiểm tra lại keys,
định dạng và độ dài. Chỉ integration code lấy cấu hình/provider transport metadata;
không lấy danh tính model từ candidate hoặc HTTP client.

| Stage | Danh tính |
| --- | --- |
| PDF extraction | PyMuPDF, software version, extraction pipeline; không giả làm model |
| OCR | Gemini requested model, provider-reported model nếu có, prompt/pipeline version |
| Embedding | BKAI, revision 40 hex, 768 chiều, corpus/preprocessing/segmenter versions |
| Retrieval | Resolver dispatch/corpus; pipeline thật phải tự instrument các operation của nó |
| LLM generation | Provider, requested model/revision, prompt/pipeline và generation |
| Backend validation | Backend pipeline version và digest report đã validate |
| MOCK | Stage `mock`, provider `mock`, không có model pháp lý thật |

Revision provider không trả phải NULL với `not_reported`; thành phần không có model
dùng `not_applicable`. `reported_model` không được coi là immutable model revision.
Không suy ra revision từ alias. Chưa tự chọn revision BKAI, segmenter, LLM hay fallback.

Metadata không chứa source/OCR text, rendered prompt, candidate, vectors riêng tư,
credentials, headers, email hoặc Storage path. Digest chỉ áp dụng report đã validate,
không hash môi trường/secrets hoặc lưu prompt hợp đồng. Provider request ID chưa được lưu.
Các số giới hạn kỹ thuật event 8 KiB/identifier 200 ký tự là guard transport nội bộ,
không phải quota hay giới hạn output AI mới.

## Thực thi, ACK và atomicity

1. `claim_review_job_v2` claim và tạo run cùng transaction; response nội bộ thêm `run_id`.
2. `activate_review_execution` gắn execution vào run đã kiểm tra.
3. Bounded child gửi typed start event; parent gọi `record_review_component_event`.
   Child chỉ bắt đầu operation sau ACK đúng `(call_id, kind)`.
4. Provider chạy ngoài database transaction. Finish receipt tách requested và reported identity.
5. Parent thực hiện backend validation; child không được tự gửi validation receipt.
6. `finish_review_job` xác nhận current execution/lease/parent, candidate thành công,
   validation thành công và digest đúng payload; report và accepted provenance commit cùng nhau.

Event identity ổn định là `(call_id, kind)`. Exact replay được ACK; payload xung đột bị
từ chối trong khi execution/lease còn hợp lệ. Receipt đến muộn sau release/deletion
không được cấp ACK để bắt đầu operation mới. `call_seq` được cấp dưới run lock trong
transaction, không dùng sequence có trạng thái tăng ngoài rollback.
IPC không tự retry provider khi mất ACK. Timeout/lost ACK/store failure không
được biến thành thành công. Có thể dùng lại cùng event qua RPC nếu caller biết identity;
không tạo call ID mới để che một receipt xung đột.

Provider interruption/crash có thể để outcome `unknown`: request có thể đã đến provider.
Ledger không chứng minh exactly-once billing. Cleanup/recovery hoặc claim sau khi chưa
activate đóng các call/run còn bỏ ngỏ bằng trạng thái chưa xác định; không giả lập response.
Nhánh hết attempts sau crash trước activation cũng đóng run bằng trigger ledger riêng;
không thay đổi trạng thái nghiệp vụ hoặc chính sách retry của job.
DB client timeout vẫn áp dụng khi parent ghi receipt; ledger không tạo SLA mới cho provider.

Job retry tạo run mới. Regeneration vẫn tối đa một lần trong mỗi invocation hiện có,
generation `0/1`. Provider retry có `operation_id` chung và attempt riêng. Cache OCR chỉ
tái sử dụng call cùng run đã thành công, ghi outcome `reused`, không tính thành provider call mới.
Provider attempt ở đây là lời gọi SDK do adapter thực hiện. Không coi nó là bộ đếm mọi
HTTP retry nội bộ, billing request hoặc lời gọi của một adapter đa thread chưa được instrument.

Failed/unreadable không có report không cần accepted-provenance link. Invalid candidate
chỉ ghi verdict an toàn, không lưu nội dung. Candidate failure giữ `SCHEMA_VALIDATION_FAILED`;
trusted pipeline/provenance failure giữ mã hiện có, không tự tiêu regeneration budget.

Adapter cũ chưa instrument LLM có thể chạy các test riêng của nó, nhưng không thể publish
report mới qua ledger chỉ bằng một candidate không có nguồn. AI cần tích hợp `operation`
trên transport tin cậy. Không fallback sang MOCK. MOCK vẫn yêu cầu chế độ dev rõ ràng như trước.

## Quyền, deletion và report lịch sử

Ba bảng bật RLS, không có client policy; revoke table/column access mặc định.
Service role chỉ được gọi RPC, không được đọc/ghi trực tiếp ledger. Bản implementation
cũ của RPC được giữ private và revoke execute, không còn đường finish service-role bypass.
Admin ứng dụng không được cấp quyền đọc provenance hay hợp đồng mặc định.

Deletion chặn receipt/finish ngay khi được chấp nhận. Physical purge xóa accepted link,
component calls, runs trước các đối tượng cũ và execution. Nếu acknowledgement hết hạn,
transaction rollback; không mất ledger một phần. Late release không tạo lại metadata.
Retention đi theo contract; không đặt thời hạn mới hoặc giữ provenance vô hạn.

Migration không tạo run/call giả cho report lịch sử. Khi tra cứu nội bộ, LEFT JOIN không
có accepted link ở report lịch sử có nghĩa thiếu provenance, không phải lỗi dữ liệu cần
backfill bằng cấu hình hiện tại. API đọc report cũ không thay đổi.

## Rollout và backout

- Phối hợp migration số 0014 trước khi triển khai chung. Dừng/drain tất cả worker,
  xử lý active/unknown executions; migration từ chối nếu vẫn còn chạy.
- Migration lấy `ACCESS EXCLUSIVE` trên jobs khi cài; dùng maintenance window và
  timeout vận hành được Ops duyệt. Có xây unique index trên jobs hiện có;
  lock timeout trong migration là 5 giây. Không gọi provider khi giữ transaction lock.
- Triển khai worker có ledger cùng schema mới trước khi khởi động lại. Worker yêu cầu
  `run_id`; worker cũ không thể publish report qua finish mới nếu không có provenance.
- Backout: dừng worker; giữ schema/history; không drop ledger hoặc mở lại RPC bypass.
  Muốn tương thích writer cũ phải có kế hoạch riêng được duyệt.
- Restore phải quarantine và replay deletion tombstones trước khi mở traffic.
  Local restore drill bao gồm ledger trong app-schema dump, không backup Auth secrets.

## Kiểm thử và lệnh local

Chạy từ `backend`, terminal không nạp `.env` thật:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'; .\.venv\Scripts\python.exe -m pytest -q app/tests/test_review_provenance.py
```

Chỉ khi Docker Desktop local chạy và được phép tạo/xóa stack disposable của chính tool:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'; .\.venv\Scripts\python.exe -B -m scripts.validate_local_provenance --run
```

Tool kiểm tra named pipe local, tạo project ngẫu nhiên/port riêng, không link cloud;
không dùng scratch có sẵn. Nó chạy 29 SQL files, upgrade probes có report lịch sử,
hồi quy Auth/PostgREST/Storage và fake-provider provenance qua Windows spawn.
Không ghi lại tài liệu ví dụ HTTP checked-in. Mọi dữ liệu là synthetic và stack được dọn.
Xem kết quả chạy thực tế ở báo cáo bàn giao; lệnh/test case tồn tại không phải bằng chứng PASS.

## Phần còn chờ nghiệm thu

- AI duyệt instrumentation của real generator/resolver, model revision, prompt/pipeline
  versioning, BKAI/segmenter/corpus identity và việc lấy metadata transport thật.
- Lead/Ops duyệt maintenance/backout, retention, quyền tra cứu nội bộ và provider data handling.
- Chưa nghiệm thu Gemini/RAG/LLM thật, multi-host recovery, cloud rollout hoặc production SLA.
- Truy nguyên kỹ thuật không chứng minh tính đúng pháp lý hoặc bảo đảm semantic validation hoàn hảo.

## Bằng chứng local của lượt triển khai

Trên nền HEAD `822ce650`, thay đổi còn local, chưa stage/commit:

- Full pytest: **814 passed, 0 failed, 0 skipped** (JUnit, 867.942 giây),
  gồm 31 test case mới trong `test_review_provenance.py`.
- Targeted provenance + OpenAPI/shared-schema: **36 passed**.
- Ruff, pip check, compile 156 Python files/import 7 modules và OpenAPI 43 paths: đạt.
- **29 SQL files** chạy trên database mới trong stack Supabase local disposable;
  bao gồm 0014/smoke, history-upgrade không backfill, drain preflight,
  crash trước activation ở attempt cuối, ACL/RLS, exact receipt replay,
  digest binding, retry/unreadable và rollback/purge.
- Lượt HTTP hồi quy: **102 assertions** đạt; cùng lượt đó có 7 kiểm tra ledger và
  1 kiểm tra số file SQL, tổng 110. Đây không phải 110 HTTP requests độc lập.
- Sau khi hoàn thiện ordering/crash guard của SQL, lượt local riêng đạt **13 checks**:
  1 kiểm tra số SQL files, 1 Auth identity và 11 kiểm tra ledger/Storage/PostgREST,
  gồm hai fake models, owner không được gọi metadata RPC và concurrent receipts.
  Có case chạy lại giữa các lượt; không cộng các số này thành số test độc lập.
- Stack disposable đã được dọn; không triển khai cloud hoặc gọi provider AI thật.

Trong quá trình chạy có một lượt HTTP ReadTimeout và một lỗi UUID của harness đã được
chẩn đoán/sửa; các lượt xác minh nêu trên được chạy lại thành công. Một lượt pytest khi
source còn thay đổi đã bị dừng; kết quả full ở trên là lượt chạy Python snapshot cố định.
Đây không phải benchmark hoặc cam kết latency/SLA production.

Kết quả 783 pytest, 27 SQL files và 103 HTTP assertions trước đây vẫn là checkpoint cũ,
không được coi là bằng chứng mới cho migration 0014. Evidence XML/manifest của lượt này
nằm trong thư mục ignored `backend/tmp/provenance-0014-validation/`, không đưa vào commit.

## Danh sách file thuộc thay đổi

| Nhóm | File trong repo |
| --- | --- |
| Metadata/adapter | `backend/app/integrations/ai/provenance.py`, `adapter.py`, `extraction_adapter.py`, `gemini_ocr.py` cùng thư mục |
| Worker | `backend/app/workers/provenance.py`, `bounded_ai.py`, `contracts.py` cùng thư mục |
| Service/repository | `backend/app/services/review_reports.py`, `backend/app/services/extractions.py`, `backend/app/repositories/legal_corpus.py` |
| Python tests | `backend/app/tests/test_review_provenance.py`, `backend/app/tests/test_contract_worker.py` |
| SQL | `backend/migrations/0014_review_provenance.sql`, `backend/migrations/tests/0014_review_provenance_smoke.sql`, `backend/migrations/README.md` |
| Local validation | `backend/scripts/local_provenance_upgrade.py`, `validate_local_provenance.py`, `local_mvp_stack.py`, `local_restore_drill.py`, `test_local_mvp_http.py` cùng thư mục |
| Tài liệu | `docs/backend/AI_PROVENANCE.md` |

Tổng 21 file thuộc tác vụ. Hai báo cáo audit untracked và ba tài liệu gốc được bảo vệ
không thuộc danh sách commit. Không sửa migrations 0001–0013 hoặc vector draft.
