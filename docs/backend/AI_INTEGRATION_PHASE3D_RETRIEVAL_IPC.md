# AI × Backend — Phase III-D: truy xuất Legal RAG qua IPC có giới hạn + test spawn thật

Ngày: 2026-11-04. Nền `9908543` + thay đổi chưa commit của III-A/B/C (giữ nguyên). Chưa commit/push.
Không Gemini/Supabase live, không apply SQL, không sửa AI core/`ai_child_entrypoint.py`/report contract/migration, không bật API/worker, không có Real Adapter.

## 1. State machine IPC
Pipe `multiprocessing.Pipe(duplex=True)` giữa parent (`BoundedAdapter._analyze`) và child (`_child`). JSON UTF-8, mỗi message một frame.

Trước (legacy, giữ nguyên ngữ nghĩa):
```
child ──{"event": MetadataEvent}──► parent ── sink(event) [ghi sổ + ACK DB] ──► {"ack": call_id, "kind"} ──► child
child ──{"candidate","evidence"} | {"error"}──► parent   (final; parent dừng đọc, terminate/join child)
```
Thêm (III-D), cùng một pipe, đồng bộ từng yêu cầu:
```
child ──{"retrieval_request": {"id": n, "request": {...}}}──► parent
parent: classify → validate id (n == kỳ vọng, tăng dần từ 1) → broker.handle (daemon thread, có hạn) →
parent ──{"retrieval_response": {"id": n, "response": {"ok": …} | {"error": CODE}}}──► child
```
Parser `classify_child_message` (child→parent) **đóng**: `{event}` | `{retrieval_request}` | `{candidate,evidence}` | `{error}`; mọi hình dạng khác (kể cả thêm khóa, `retrieval_response`, `ack`, `backend_validation`) ⇒ `ProvenanceError`. Phía child `validate_retrieval_reply` chỉ nhận đúng một `retrieval_response` có `id` khớp, `response` là dict; khác ⇒ fail closed.

| Trạng thái | Sự kiện | Chuyển |
|---|---|---|
| ĐỢI | `event` | validate (không `backend_validation`, call mới/đã start) → `sink` → ACK → ĐỢI |
| ĐỢI | `retrieval_request` | ≤1 MiB; id đúng thứ tự → `serve` → response → ĐỢI |
| ĐỢI | final (`candidate+evidence` / `error`) | thoát vòng; xử lý kết quả; child bị terminate/join ở `finally` |
| ĐỢI | quá hạn attempt / job | `TimeoutError` → terminate child, `finally` dọn |
| bất kỳ | message sai hình dạng / id sai / ACK sai | `ProvenanceError` → terminate child |
Một final duy nhất: parent ngừng đọc sau final; mọi message sau đó bị bỏ cùng child. Không có ACK ngoài thứ tự: ACK là parent→child, child kiểm `call_id`/`kind`. Một child, một pipe riêng cho mỗi review session ⇒ không có message chéo review.
Giới hạn kích thước: `recv_bytes(16 MiB)` (như cũ) rồi kiểm theo loại: request ≤ 1 MiB; response child nhận ≤ 8 MiB (broker ép ≤ 4 MiB); ACK ≤ 1 KiB (như cũ).
Child: một `Lock` bảo vệ mỗi cặp (gửi → chờ trả lời) để event và retrieval từ các thread khác nhau không xen kẽ làm lệch thứ tự trả lời; chờ trả lời bằng `poll(remaining)` theo `timeout_seconds` của context.

## 2. Files changed (chưa commit)
| File | |
|---|---|
| `backend/app/workers/bounded_ai.py` | sửa: message mới, `classify_child_message`, `validate_retrieval_reply`, `_RetrievalSession`, tham số `retrieval=`/`retrieval_timeout_seconds=` (+≈200 dòng); legacy giữ nguyên |
| `backend/app/integrations/ai/retrieval_channel.py` | mới (stdlib): nơi child cài transport |
| `backend/app/integrations/ai/legal_rag_boundary.py` | sửa (đã có từ III-C): bằng chứng namespace theo payload, ngân sách tổng, `for_mvp_review`, `close()`, `current_retrieval_repository()` |
| `backend/app/tests/test_retrieval_ipc.py` | mới: 62 test (spawn thật + đơn vị phiên parent) |
| `backend/app/tests/test_legal_rag_retrieval_boundary.py` | +6 test (47 tổng) |
Không đổi: AI core, `ai_child_entrypoint.py` (không cần: transport cài ở `_child`, không đụng env/isolation), `review_deadlines.py`, `contracts.py`, migration, resolver, API, report contract.
Có sẵn trong worktree nhưng **không phải của tôi**: `.mcp.json` (untracked, cấu hình MCP `supabase-test`; không đọc giá trị, không stage, **không được commit**).

## 3. Sửa hợp đồng Phase III-C (Task 2)
**Namespace.** Đọc SQL 0015/0016: `legal_rag_search`, `legal_rag_lexical_search`, `legal_rag_exact_lookup` **không trả cột `namespace_id`** (chỉ `chunk_id, document_id, scope_id, [distance|score], payload`); chúng lọc `WHERE namespace_id = p_namespace_id` và kiểm `p_namespace` khớp payload namespace ở DB. `load_evidence` đọc bảng với `.eq("namespace_id", …)` và các dòng **có** `namespace_id`. Trước đây broker mặc định tin dòng thiếu `namespace_id` (`row.get(..., ns)`). Sửa: parent không tin trường child; (a) tham số RPC do parent dựng từ namespace đã duyệt (child chỉ gửi namespace để so khớp, không để chọn); (b) mỗi dòng RPC phải có `payload.request` + `activation_decision` mang đúng `model_id`, `model_revision`, `output_dimensionality`, `input_policy_version`, `eligibility_policy_version`, `approval_sha256` của namespace — thiếu ⇒ `RETRIEVAL_RESPONSE_INVALID`, sai ⇒ `RETRIEVAL_NAMESPACE_DENIED`; (c) nếu dòng có `namespace_id` thì phải bằng; (d) dòng evidence thiếu/sai `namespace_id` ⇒ từ chối. Giới hạn trung thực: đây là bằng chứng *nhất quán danh tính* (payload do DB lưu), không phải chứng minh mật mã rằng hàng thuộc namespace; chống đúng loại lỗi cấu hình/trộn namespace.
**Ngân sách.** Luồng AI: `MAX_QUERIES_TOTAL=30` truy vấn; mỗi truy vấn tối đa 1 lần `retrieve` + 1 lần `expand`, thêm tối đa 1 lần rewrite (`MAX_RETRIEVAL_REWRITES_PER_QUERY=1`) ⇒ ≤60 `retrieve` (mỗi cái 1 dense + 1 lexical; `exact` chỉ khi có định danh, luồng MVP không dùng) và ≤60 `expand` (1 `load_evidence`). `RetrievalPolicy.for_mvp_review`: search = lexical = evidence = exact(dự phòng) = 60, **tổng = 180** (3×60; exact nếu có dùng sẽ trừ vào tổng). Test khẳng định các hằng này bằng chính hằng của AI core. Phân biệt: ngân sách theo nhánh, ngân sách tổng, `max_queries` của Query Gate (ở AI core, không đổi), và chi phí thử lại DB (nằm trong `SupabaseLegalVectorRepository` của parent, tối đa 3 lần, **không** trừ ngân sách broker nhưng nằm trong thời hạn mỗi lần gọi). Lần đọc lỗi vẫn bị tính. Sinh lại (regeneration) dùng chung phiên ⇒ chung ngân sách.

## 4. Deadline, hủy và dọn dẹp — bảo đảm và giới hạn
Bảo đảm (có test spawn thật):
- Vòng IPC của parent **không bao giờ chờ quá** `min(retrieval_timeout_seconds, thời gian còn lại của attempt, ReviewDeadline.remaining())`: lệnh đọc chạy trong **daemon thread** (không dùng `ThreadPoolExecutor`: executor join thread khi thoát tiến trình); parent `join(timeout)`.
- Hết hạn ⇒ broker bị `close()`, child nhận `RETRIEVAL_DEADLINE`, mọi lệnh sau nhận `RETRIEVAL_UNAVAILABLE` (không thêm thread); kết quả của lệnh bị bỏ rơi **không bao giờ** được gửi (đã test: thả `Event` sau đó, không có phản hồi nào).
- Kết quả đến sau hạn attempt/job bị loại (`TimeoutError`, không gửi).
- Mất lease ⇒ `guard()` ném ⇒ `RETRIEVAL_FENCED`; kiểm trước và sau lệnh đọc.
- Giới hạn số thread bị bỏ rơi còn sống toàn tiến trình (`MAX_HUNG_RETRIEVALS=4`) ⇒ vượt thì từ chối đọc tiếp.
- Child không hoàn thành ⇒ parent `TimeoutError`, terminate/kill/join, không còn child (so `active_children`), thư mục workspace được xóa (đã test).
- `ProvenanceError` do ACK bị từ chối trong lúc đọc ⇒ attempt bị hủy (không "giảm cấp").
**KHÔNG bảo đảm:** hủy được một RPC đang chạy trong parent. Python không hủy được thread; terminate child **không** hủy RPC. Thread bị bỏ rơi chạy đến khi HTTP client tự hết hạn (`httpx` timeout của client Supabase — **chưa kiểm chứng giá trị trên cấu hình thật**) rồi kết thúc, kết quả bị bỏ. Do đó "bounded wait" được bảo đảm, **"bounded cancellation" thì không**. Hệ quả: một DB treo có thể giữ tối đa `MAX_HUNG_RETRIEVALS` thread/kết nối trong parent đến hết timeout HTTP. **Blocker (mục 11):** đặt timeout HTTP/`statement_timeout` có giới hạn cho client repository chạy trong parent trước khi bật.
Ghi nhận: sự kiện provenance của lệnh đọc được ghi bởi thread bị bỏ rơi có thể đến muộn; sổ DB vẫn bảo vệ bằng fencing lease/execution (từ chối ghi sau khi mất lease).

## 5. Bằng chứng RED → GREEN
- RED 1: các test III-D (`test_retrieval_ipc.py`) chưa chạy được: `ImportError cannot import name 'current_retrieval_repository'`; 6 test hợp đồng mới ở `test_legal_rag_retrieval_boundary.py` ban đầu **6 failed, 41 passed**.
- GREEN: boundary **47 passed**; IPC **62** test (xem mục 6).
- Hai sửa test (không sửa code) trong lúc GREEN: thread `events` của child phải `copy_context()` (ContextVar của provenance không tự kế thừa sang thread — hành vi vốn có); thư mục gốc workspace còn `.recovery.lock` hợp lệ nên kiểm "không còn thư mục workspace" thay vì rỗng. Một test đơn vị (`attempt deadline`) từng flaky (cạnh tranh giữa `join` và đồng hồ): đã làm tất định, lặp 8 lần đạt.
- **Mutation check** (tắt từng kiểm soát ⇒ test tương ứng phải fail, rồi khôi phục byte-for-byte): thứ tự id phía parent, loại bỏ kết quả muộn theo job deadline, `close()` khi treo, lọc phản hồi an toàn, hủy attempt khi ACK bị từ chối, khớp id phía child, giới hạn thread treo — **mỗi mutant làm đúng 1 test fail**; và (từ III-C) namespace, ngân sách, allowlist, approximate, guard sau đọc, ACK trước đọc.

## 6. Kết quả test spawn thật
Môi trường Windows này chặn mọi test spawn dựa trên `ManagedAIWorkspace` (đây chính là nguồn của "141 lỗi ACL"). **Nguyên nhân gốc được xác định:** hai lớp độc lập
1. *Hạ tầng chạy test:* shell cha là PowerShell 7 ⇒ biến `PSModulePath` rò sang `powershell.exe` 5.1 mà `workspace_security._windows_private_root` gọi; 5.1 không nạp được module `Microsoft.PowerShell.Security` nên `Get-Acl` lỗi ⇒ exit≠0 ⇒ ngay cả thư mục ACL đúng cũng bị coi là sai ("Workspace root ACL must allow only…"). Đặt lại `PSModulePath` về thư mục module của Windows PowerShell làm kiểm tra chạy đúng (đã thử trên thư mục có ACL chỉ owner/SYSTEM/Administrators ⇒ OK).
2. *Dữ liệu môi trường:* thư mục `%TEMP%` mặc định có thêm ACE cho nhóm `CodexSandboxUsers` ⇒ bị từ chối đúng thiết kế (không phải lỗi mã).
Test III-D tự tạo gốc workspace riêng được siết ACL (`icacls`, chỉ owner/SYSTEM/Administrators), đặt lại `PSModulePath` trong tiến trình test, rồi chạy **chính** kiểm tra ACL production (`_check_private`); nếu vẫn không đạt ⇒ **SKIP có lý do**, không bao giờ tính là pass. Không sửa mã production để qua kiểm tra, không nới ACL.
Kết quả: **toàn bộ test spawn của III-D chạy thật và đạt** (không có skip trong lần chạy này). Các ca đã phủ: đọc qua pipe với đủ 4 thao tác (kết quả `retrieve`/`expand` bằng gọi trực tiếp); namespace lạ bị từ chối, repository không bị chạm; op ghi/lạ (`legal_rag_stage_batch`, `table`, `begin`, `legal_rag_finish_run`) bị từ chối; child không có biến `SUPABASE*/SERVICE*` dù parent đặt (và adapter pickle không chứa khóa); ACK đến trước lệnh đọc DB (thứ tự `start:retrieval → database → finish`); ACK bị từ chối ⇒ DB không được gọi và không còn child; ngân sách theo nhánh và tổng; xen kẽ event + retrieval từ hai thread không deadlock; child treo bị hủy trong hạn, workspace được xóa; DB treo bị bỏ rơi đúng hạn (`RETRIEVAL_DEADLINE`, sau đó `RETRIEVAL_UNAVAILABLE`); mất lease ⇒ `RETRIEVAL_FENCED`; child không giả mạo được `backend_validation`; không rò rỉ khóa/văn bản qua log và metadata; adapter legacy chạy không cần broker (factory không được gọi); không có broker ⇒ fail closed.
**Không kiểm chứng bằng spawn thật:** message sai id/hình dạng *từ child* (không có adapter nào để gửi byte thô) — được kiểm bằng test đơn vị trên `classify_child_message`, `_RetrievalSession.serve`, `validate_retrieval_reply`.

## 7. ACK / fencing / provenance
Lệnh đọc được bọc `operation(retrieval_metadata(namespace, corpus_version))` ở **parent**, trong thread con được `copy_context()` nên dùng đúng sink của parent ⇒ ACK start đến trước I/O. Metadata do parent chọn; child không đặt được `call_id/operation_id/stage` (khóa lạ bị từ chối; `backend_validation` từ child vẫn bị chặn). Fencing: `guard()` (lease/deadline) trước và sau mỗi lệnh đọc; ghi sổ vẫn được SQL fencing bảo vệ. Python metadata khớp SQL 0017 (chưa áp dụng).

## 8. Cô lập credential
Child chỉ có `BrokeredLegalRetrievalRepository` (`__slots__ = ("_transport",)`), không client/URL/khóa. `BoundedAdapter` (giữ factory và repository) **không bị pickle** sang child (chỉ adapter đáng tin được pickle) — test dùng factory dạng lambda không pickle được vẫn spawn thành công. Môi trường child vẫn allowlist (không sửa `ai_child_entrypoint.py`). **Còn lại:** khóa Gemini nằm trong settings adapter ở child (cần cho `GeminiRuntime`).

## 9. Tương thích adapter legacy
`BoundedAdapter(adapter, workspace_root=...)` không đổi hành vi khi không truyền `retrieval`; `_analyze` mặc định tạo phiên không-broker; factory chỉ chạy khi child thực sự gửi `retrieval_request`. Test hiện có (`test_review_provenance`, `test_worker_ack`, `test_child_authority`, `test_contract_worker`…) được chạy lại (mục 10).

## 10. Regression
Python 3.12 offline, không dịch vụ ngoài. Ruff, compile, `pip check`, `git diff --check`: sạch.

| Chạy | Kết quả |
|---|---|
| Cây hiện tại, môi trường mặc định (shell PowerShell 7, `%TEMP%` mặc định) | **144 failed, 2663 passed, 20 skipped** |
| — so với baseline 144 đã biết (141 ACL/môi trường + 3 legacy AI) | cùng tập id; **0 lỗi mới**; 3 test schema/OpenAPI vốn lỗi nay qua |
| Cây hiện tại, môi trường đã siết ACL (`PSModulePath` đặt lại; `AI_WORKSPACE_ROOT`, `TEMP`, `--basetemp` trong thư mục chỉ owner/SYSTEM/Administrators) | **3 failed, 2804 passed, 20 skipped** |
| HEAD `9908543` nguyên bản (git archive), cùng môi trường siết ACL | **3 failed, 2632 passed, 20 skipped** |
| Chênh lệch cây hiện tại − HEAD (siết ACL) | +172 passed = 54 + 9 + 47 + 62 test mới của III-A/B/C/D; **cùng 3 lỗi, cùng 20 skip**; không test cũ nào đổi trạng thái |

- 3 lỗi còn lại ở cả hai cây: `test_legal_reasoning_risk_heldout.py::test_heldout_unfaithful_proposals_are_rejected` (3 tham số) — lỗi legacy AI đã biết, không sửa.
- 20 skip (15 nhóm) giống hệt ở HEAD và cây hiện tại, đều là "requires legal corpus sources / approval snapshots / audit artifact, excluded from clean MVP PR" (corpus nằm ngoài repo). Fixture workspace của test III-D có thể skip nếu môi trường không đạt ACL; **trong các lượt chạy này không test III-D nào bị skip**. Skip không được tính là pass.
- **141 lỗi môi trường biến mất hoàn toàn** khi chạy ở môi trường siết ACL (141 id lỗi ở chạy mặc định, đều qua ở chạy siết ACL, cả ở HEAD) ⇒ xác nhận nguyên nhân là hạ tầng chạy test (mục 6), không phải mã. Điều này mở khóa việc xác minh cục bộ cho các test worker/child vốn "unrunnable": `test_contract_upload`, `test_contract_worker`, `test_journal_workspaces`, `test_review_provenance`, `test_legal_resolver_worker`, `test_workspace_security`, `test_listing_media`, `test_ai_workspaces`, `test_review_trust_worker`, `test_verifications`, `test_rate_limit`, `test_child_authority`… đều đạt trên cây hiện tại **sau thay đổi `bounded_ai.py`** (không có hồi quy cho ACK/fencing/deadline/workspace).
- Lưu ý: lượt HEAD mặc định ban đầu lỗi thu thập (snapshot thiếu tài liệu cấp repo); đã sửa runner, so sánh HEAD dùng lượt siết ACL.
- AI core: 19 tệp được bảo vệ (AI core, `ai_child_entrypoint.py`, `contracts.py`, `review_deadlines.py`, `adapter.py`, migration 0014/0015/0016) băm blob **giống hệt HEAD**; 8 tệp lõi AI cũng giống hệt checkpoint `522f913`.

## 11. Blocker còn lại cho Real AI Adapter
1. **Timeout HTTP/`statement_timeout` có giới hạn** cho client Supabase của repository trong parent (hiện chưa xác minh) — điều kiện để hạn chế thread bị bỏ rơi.
2. Phía parent: nơi dựng factory `retrieval=` trong `ContractWorker` (đang không có; worker/API không đổi) và `max`/`call_timeout` cấu hình; `REVIEW_CORPUS_VERSION` ↔ namespace.
3. SQL 0017: smoke chưa chạy (cần PostgreSQL local); DB owner duyệt số 0017; lịch sử thực thi DevelopmentRAG UNVERIFIED.
4. Adapter thật phải dùng `current_retrieval_repository()` cho `HybridRetrievalService` trong child, và provenance embedding (Gemini) từ giá trị settings/namespace.
5. Khóa Gemini trong child; quyết định chấp nhận hay chuyển embedding sang parent (đổi luồng AI core).
6. Bridge báo cáo (severity, tóm tắt, rủi ro tổng, >30 finding, category, quote kèm tiêu đề) và chính sách nguồn chưa xác minh (hợp đồng riêng).
7. Deadline 60 s so với RAG 23–64 s chưa tính OCR + độ trễ IPC; lease 180 s.
8. Chạy suite worker/child trên môi trường có ACL đúng (xem mục 6) trong CI thay vì shell PowerShell 7 hiện tại.

## 12. Nhiệm vụ kế tiếp (chưa làm)
Phase III-E: đặt timeout HTTP/`statement_timeout` có giới hạn cho repository của parent (cấu hình, có test), rồi nối factory `retrieval=` vào `ContractWorker` sau cờ cấu hình mặc định tắt, với test worker dùng broker giả; không bật API/flag.
