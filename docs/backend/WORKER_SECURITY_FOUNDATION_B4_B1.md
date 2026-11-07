# B4-B1 — Worker Security Foundation

Phạm vi: nền tảng isolation, deadline và metadata ACK cho kiểm thử local. Baseline:
`71d8be2efdc34202d9ccd834c0b10a5d71c9fde5`, nhánh `feat/backend-mvp-completion-dev`.
B4-B2, B5 và rollout production chưa được phê duyệt. Không thay HTTP/report `1.0`,
migrations 0001–0014, SQL drafts, policy pháp lý hoặc cấu hình lease production.

## 1. Root cause và phần đã xử lý

| Finding B4-A | Nguyên nhân | Thay đổi B4-B1 | Giới hạn |
| --- | --- | --- | --- |
| H-02 — child authority | `multiprocessing` spawn kế thừa environment trước import; app config có `load_dotenv` | Launcher riêng truyền allowlist vào `subprocess.Popen` trước interpreter/import; child luôn tắt dotenv | Bảo vệ environment; không phải OS sandbox chống mã Python độc hại chạy cùng user |
| H-01 — ACK/deadline | Timer bắt đầu sau spawn, reset mỗi generation; sink đồng bộ có thể block trước kiểm tra deadline | Deadline monotonic dùng chung giữa hai generation; opt-in local ACK client hủy async HTTP I/O và giữ unknown event identity | Production worker v2 chưa dùng ACK client mới hoặc deadline từ trước claim; chưa chứng minh total-job bound cho production |
| H-03 — local admission | URL loopback hoặc APP_ENV riêng lẻ không chứng minh đích disposable | Gate kết hợp ownership Docker, network/container membership, endpoint, database/GUC/nonce và SQL timeout qua PostgREST thực | Gate chỉ cấp capability cho helper local; không nối claim v3 hay production worker |

## 2. Child isolation

`ai_child_entrypoint.py` giữ `multiprocessing.Process/Pipe` và JSON application IPC hiện có.
Bootstrap riêng dùng CPython 3.12 spawn internals; runtime khác bị từ chối. Adapter và
bootstrap pickle là code/object do Backend tin cậy, tuyệt đối không unpickle dữ liệu LLM/client.

- Environment được tạo riêng cho từng child, không tạm sửa `os.environ` của parent.
- Chỉ giữ biến hệ thống cần thiết, PATH hệ thống tối thiểu, thư mục tạm private và các
  cờ Python cố định. Không copy Supabase/DB/JWT/cloud/provider/proxy credentials từ ambient env.
- `-I -B`, tắt user site, `PYTHON_DOTENV_DISABLED=1`; stdout/stderr tới DEVNULL ngay từ bootstrap.
- Không đưa key, source bytes hoặc adapter settings lên command line/file bootstrap.
- Nếu adapter cần credential OCR/provider, chỉ truyền settings cần thiết qua adapter được
  operator lựa chọn; không truyền service client, registry snapshot hoặc DB authority.
- Giữ OS parent sentinel/orphan watcher, workspace locks và execution fencing hiện có.
  Startup thất bại hoặc timeout phải dừng direct child và thu hồi tài nguyên.
- Bootstrap dùng deadline tuyệt đối: thời gian chuẩn bị/serialize bị trừ trước khi tạo
  process và chờ ghi stdin; không bắt đầu một timeout mới sau serialize. CPU/OS calls
  không preempt được vẫn không phải hard real-time bound.

Đã chạy actual spawn tests trên Windows/Python 3.12. Nhánh POSIX có implementation nhưng
chưa được chạy trong B4-B1 này; cần Linux spawn regression trước rollout. Pin CPython và
private API là chi phí bảo trì cần review khi nâng Python. Không khẳng định containment
filesystem/network, process descendants hoặc mã adapter độc hại đã được giải quyết.

## 3. Bounded metadata ACK và outcome chưa xác định

`BoundedMetadataRepository` chỉ nhận `record_review_component_event`, không nhận claim,
finish, report payload hoặc citation persistence RPC. Nó chỉ dùng target được gate local cấp.
Production `ReviewRepository`, worker và CLI chưa được thay wiring.

Mỗi request dùng `min(remaining_work_budget, request_cap)`, async HTTPX với total cancellation,
timeout I/O, không dùng ambient proxies/redirects và không bọc DB call trong writer thread.
SQL timeout phải được đo qua session PostgREST thực và nhỏ hơn remaining I/O budget.
HTTP timeout **không chứng minh** PostgreSQL đã rollback hoặc chưa commit.

| Kết quả | Hành vi |
| --- | --- |
| JSON boolean `true` trong budget | ACK được xác nhận; recorder cũ tiếp tục kiểm tra event/receipt identity |
| JSON boolean `false` | Từ chối rõ ràng; không tạo receipt thành công |
| Timeout, transport, HTTP lỗi hoặc body sai kiểu | `UnknownAckOutcome`; không gửi ACK thành công cho child |
| Response tới sau work deadline | Unknown; không nâng thành accepted receipt |
| Còn event unknown và còn original deadline | Caller có thể đối soát tường minh bằng đúng job/lease/call/kind/payload; không tự retry hoặc đổi call ID |
| Deadline hết | Từ chối trước HTTP; không phát sinh write từ một reconciliation muộn |

Exact replay vẫn gọi SQL để kiểm tra live execution/deletion fence, không trả cached `true`.
Conflicting payload và đổi job/lease bị chặn trước I/O. Không đổi RPC behavior hoặc regeneration
budget. Pending identity chỉ nằm trong RAM; durable crash reconciliation thuộc phạm vi sau.
Server transaction vẫn có thể hoàn tất sau client cancellation trong cửa sổ SQL còn lại;
không coi việc hủy HTTP là bằng chứng quiescence hoặc cho phép release execution sớm.

## 4. Deadline và tính khả thi của lease 180 giây

`ReviewDeadline` không renew lease. Caller tạo deadline trước claim và truyền cùng instance
cho các operation; generation 1 chỉ nhận phần còn lại. Đây là admission budget bảo thủ;
SQL lease/deletion fence vẫn là authority khi persistence.

Ví dụ giả lập, **không phải production defaults hoặc số đo hiệu năng**:

B4-A từng dự trù tổng 270 s, gồm finalization 20 s, cleanup 30 s và safety 10 s.
Ví dụ arithmetic regression dưới đây dùng reserves thấp hơn để thử cách truyền remaining
budget; ngay cả tổng lạc quan 240 s này vẫn vượt lease. Nó không thay thế dự trù B4-A
hoặc chứng minh cleanup hai child có thể hoàn tất trong reserve 15 s.

| Thành phần | Budget giả định |
| --- | ---: |
| Claim + activation | 20 s |
| Storage/source | 25 s |
| Registry | 10 s |
| Hai candidate, gồm OCR/provider retries và ACK bên trong child | 120 s |
| Parent validation | 25 s |
| Citation ACK | 10 s |
| Finalization reserve | 10 s |
| Cleanup reserve | 15 s |
| Safety margin | 5 s |
| Tổng full-cap path | **240 s** |

Với lease 180, work deadline trong ví dụ là `t0 + 150`, finalization deadline `t0 + 160`,
cleanup deadline `t0 + 175`. Mỗi child cap `min(60, remaining_work)`; ACK cap cấu hình local
phải bao phủ measured SQL timeout. Child stop vẫn có terminate/join 5 s + kill/join 5 s;
filesystem/ACL/OS scheduling có thể tốn thêm. Không tuyên bố hard wall-clock cleanup bound.

**BLOCKED đối với bảo đảm chạy đủ mọi cap của worker v3 trong lease 180.** B4-B2 cần duyệt
admission/operation caps và timeout/finalization/recovery semantics hoặc phương án lease riêng.
Không tự tăng lease lên 300. Default legacy adapter chỉ có shared analysis-session deadline;
download, registry, parent assembly và lifecycle v2 chưa được gộp vào deadline toàn job.

## 5. Local gate và kiểm thử Docker

Gate chỉ nhận concrete owned `LocalCitationStack`; xác minh Docker Desktop local named pipe,
internal network membership, ownership/running state của bốn service, DB connection target,
gateway loopback, exact database identity, `safenest.test_environment=disposable_local`, nonce
và actual PostgREST `statement_timeout`. APP_ENV/allow flag không thể thay các chứng cứ này.
Gate không chạy SQL ghi; admin bootstrap của helper chỉ cài readiness fixture trên stack mới.
Application fixture/claim chỉ được tạo sau admission. Không dùng cloud hoặc stack có sẵn.

Trong terminal riêng, từ `backend`, lệnh sau **tạo rồi dọn stack disposable mới**, cần Docker
và các image local đã có; không phải lệnh chỉ đọc:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'; $env:PYTHONDONTWRITEBYTECODE='1'; .\.venv\Scripts\python.exe -B -m scripts.local_worker_security --run; if ($LASTEXITCODE -ne 0) { throw 'Worker security local checks failed' }
```

Harness chỉ claim/activate/failed-null-finish v2, dùng tài khoản/file/corpus synthetic,
không chạy worker v3, không phát hành report hoặc accepted provenance. Cấu hình SQL timeout
1 s chỉ áp dụng database disposable. Không sửa bất kỳ migration/draft/ACK RPC hiện có.

Kết quả mới đã quan sát: **19 worker-security checks PASS**, stack cleanup PASS.
Row-lock SQL timeout thực trả về trong **1.406 s** (một lần đo, không phải SLA); kiểm tra DB
xác nhận event bị rollback. Fault injection làm mất HTTP response **sau real metadata commit**;
exact reconciliation chỉ có một metadata row. Không có report/accepted provenance được tạo.
Các fixture biến mất khi owned stack được dọn; không trình bày chúng là fixture rollback SQL.
Harness còn chạy B3 catalog/setup guards và HTTP upload/review admission; không thay thế
full B3 end-to-end suite hoặc production worker integration.

## 6. Regression và phạm vi chưa nghiệm thu

48 ca mới kiểm tra environment tại import, dotenv disabled, startup failure/cleanup,
sentinel secrecy, deadline/reserves/regeneration, ACK cancellation/unknown/replay/receipt
và gate mismatch. Targeted rộng: **190 PASS**, gồm 48 ca mới; không cộng hai tập này.

| Kiểm tra mới trên snapshot cuối | Kết quả |
| --- | --- |
| Full pytest trên Windows | **1167 PASS, 0 FAIL, 0 SKIP**, 1 Starlette/httpx warning; 1007.28 s |
| Targeted rộng | **190 PASS**; 235.89 s |
| Foundation cases | **48 PASS**; nằm trong targeted/full, không cộng riêng |
| Docker metadata ACK | **19 checks PASS**, owned cleanup PASS; không phải full worker/v3 E2E |
| Ruff / pip check | PASS / không có requirements bị hỏng |
| Compile/import | **185 Python files / 8 modules PASS**, không ghi bytecode |
| OpenAPI | Khớp artifact nguyên bản, **43 paths**, schema `1.0` không đổi |
| Diff, scope và protected artifacts | PASS; **22 hashes** được bảo toàn, index rỗng |

Artifacts/XML, log local và snapshot hashes lưu trong thư mục ignored
`backend/tmp/worker-security-b1/`. Lượt full 1166 trước sửa bootstrap đã được giữ thành
checkpoint riêng; kết quả cuối 1167 ở trên bao gồm regression deadline bootstrap mới.
Không gán checkpoint SQL/B3 cũ thành các test mới hoặc nghiệm thu cloud/provider.

Không thay quote/policy, OCR algorithms, HTTP/report schema `1.0`, production lifecycle v2,
SQL v3 hoặc policy MOCK: configured-policy + MOCK, kể cả zero findings, vẫn bị SQL từ chối.
Không fallback legacy finish, empty verified citations, MOCK provider hoặc thêm regeneration.
B1 Python vẫn có thể dựng MOCK report không có finding/reference, trong khi SQL v3 từ chối
report đó khi policy đã configured. Đây tiếp tục là compatibility blocker cho B4-B2;
không nới SQL hoặc đổi nhãn provider để vượt qua kiểm tra.

Trước B4-B2 cần phê duyệt wiring và failure dispatch v3; truyền deadline từ trước claim;
chứng minh cancellation/cleanup, unknown outcome và lease feasibility; Linux spawn regression;
parent-only registry/resolver/receipt và full-stack worker paths. B5 restore/cutover, multi-host,
corpus/AI thật, legal policy, retention và production rollout tiếp tục pending.
