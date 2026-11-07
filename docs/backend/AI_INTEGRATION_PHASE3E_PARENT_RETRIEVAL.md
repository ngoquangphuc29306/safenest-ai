# AI × Backend — Phase III-E: nối truy xuất của parent vào ContractWorker + timeout có giới hạn

Ngày: 2026-11-04. Nền `9908543` + thay đổi chưa commit của III-A/B/C/D (giữ nguyên). Chưa commit/push.
Không Gemini/Supabase live (socket bị chặn trong module test), không apply SQL, không sửa AI core / report contract / migration 0014–0017 / `ai_child_entrypoint.py`, không xóa Trusted Legal Resolver, không bật flag, không có `RealLegalRagAIAdapter`.

## 1. Files changed (chưa commit)
| File | |
|---|---|
| `backend/app/integrations/ai/legal_rag_parent.py` | **mới**: timeout DB, settings opt-in, nạp namespace đã duyệt, factory broker |
| `backend/app/workers/contracts.py` | +6 dòng: tham số `retrieval_factory=None` → `BoundedAdapter(adapter, retrieval=…)`; `ValueError` nếu bật mà `bounded=False` |
| `backend/scripts/run_contract_worker.py` | +7 dòng: `retrieval_wiring_from_env(os.environ)`; truyền cả `retrieval_factory` và `retrieval_timeout_seconds` (cả hai None khi tắt) |
| `backend/.env.example` | +15 dòng: `LEGAL_RAG_RETRIEVAL_ENABLED=false` + biến khác ở dạng comment; không giá trị thật, không namespace id |
| `backend/app/workers/bounded_ai.py` | +`begin_child()` (sửa lỗi id khi regeneration, xem mục 6) |
| `backend/app/tests/test_parent_retrieval.py` | **mới**: 55 test |
| `backend/app/tests/test_retrieval_ipc.py` | +1 test (63 tổng), `ProbeAdapter` có thêm tùy chọn `quiet`, `invalid_first` |
`.mcp.json` (untracked, không phải của tôi) vẫn không đọc/không stage/không commit.

## 2. Task 1 — Timeout hữu hạn: kết quả điều tra và cấu hình
Đọc code thực tế (supabase 2.33.0, postgrest 2.33.0, httpx 0.28.1):
1. **HTTP timeout hiện có:** `get_supabase_client()` của ứng dụng gọi `create_client(url, key)` ⇒ `postgrest_client_timeout` mặc định **120 s** (httpx áp 120 s cho *từng* pha connect/read/write/pool). Script worker đặt `postgrest_client_timeout=10` cho client riêng của nó. Runner phase3 đặt `DB_TIMEOUT_SECONDS`. **Client Legal RAG chưa tồn tại** trong parent (không có chỗ nào dựng `SupabaseLegalVectorRepository` cho worker).
2. **Retry:** `SupabaseLegalVectorRepository._rpc` thử tối đa `max_attempts` ≤ 5 (mặc định 3) với backoff `min(4, 0.5·2^n)·(0.5+rand)`; chỉ thử lại lỗi timeout/kết nối/429/5xx/40001/40P01. Trường hợp xấu nhất với client mặc định (3 lần thử × 4 pha × 120 s + backoff) ≈ **24 phút** cho một lần đọc; một lần treo ở pha read thông thường ≈ 3 × 120 s = **6 phút** — vượt xa lease 180 s và deadline 60 s.
3. **Timeout thực thi RPC của Supabase / `statement_timeout`:** *không thể xác minh từ repo/không truy cập DB*. Migration 0015/0016 **không** đặt `statement_timeout` (không có `SET`/`ALTER ROLE`). Giá trị mặc định của dự án Supabase Cloud là **UNKNOWN**. Tôi không sửa cấu hình Cloud.
4. **ReviewDeadline:** `bounded_ai._RetrievalSession` giới hạn mỗi lần chờ bằng `min(retrieval_timeout_seconds, thời gian attempt còn lại, ReviewDeadline.remaining())`.
5. **RPC có thể chạy tiếp sau khi parent ngừng chờ?** **Có.** Thread không hủy được và terminate child không hủy RPC; httpx chỉ ngắt khi một pha vượt timeout; PostgreSQL có thể tiếp tục thực thi truy vấn đã gửi đến khi xong hoặc bị `statement_timeout` (nếu có).

Triển khai (`legal_rag_parent.py`):
- `LegalRagDatabaseSettings` (frozen, kiểm tra): `connect=2 s`, `write=2 s`, `read=5 s`, `pool=1 s`, `max_attempts=2`, `max_total=30 s`. Mỗi giá trị hữu hạn, `0 < x ≤ 60`; attempts ∈ [1,3]; **khởi tạo thất bại nếu `worst_case_seconds > max_total_seconds`**. Cấu hình qua `LEGAL_RAG_DB_*`; giá trị sai ⇒ `ValueError` không in lại giá trị.
- `phase_timeout_bound_seconds = attempts × per_attempt_seconds + Σ min(4, 0.5·2^i)·1.5` — mặc định **20.75 s** (2×10 + 0.75); đã đổi tên từ `phase_timeout_bound_seconds` (xem mục 12: tên cũ ngụ ý một giới hạn cứng mà httpx không đưa ra được).
- `build_bounded_client(url, key, db)`: `create_client(..., ClientOptions(auto_refresh_token=False, persist_session=False, postgrest_client_timeout=httpx.Timeout(connect, read, write, pool)))`. Dựng client **không thực hiện I/O** (test với socket bị chặn).
- Repository dùng `max_attempts` từ cùng cấu hình (`default_repository`).
- Parent giữ `retrieval_timeout_seconds` (mặc định 10 s, ≤ 60 s) cho mỗi lần đọc; `MAX_HUNG_RETRIEVALS=4` thread bị bỏ rơi toàn tiến trình (III-D).

**Bảo đảm (đã test):** cấu hình sai bị từ chối; tổng giới hạn theo pha của repository được kiểm tra khi khởi tạo; phiên chờ của parent luôn có hạn; DB treo bị bỏ rơi đúng hạn trong test worker (`legal.count==1`, worker xong < 30 s); kết quả muộn bị loại.
**KHÔNG bảo đảm / giới hạn:** (a) *không* có hủy thật: một RPC đã gửi có thể chạy tiếp ở PostgreSQL; (b) httpx timeout là theo *pha*, một phản hồi nhỏ giọt có thể kéo dài hơn `phase_timeout_bound_seconds`; (c) thread bị bỏ rơi tồn tại tối đa ≈ `phase_timeout_bound_seconds` trong điều kiện bình thường; (d) `statement_timeout` cho `service_role` là **quyết định của DB owner, chưa cấu hình** ⇒ ghi trong mục 9. Tôi không tuyên bố hard cancellation.

## 3. Task 2 — Ánh xạ corpus_version → namespace Gemini được duyệt
Thiết kế (khớp ràng buộc đề bài):
- `LEGAL_RAG_NAMESPACE_ID` (64 hex thường) là **mã băm đã được owner duyệt, được "ghim"** trong cấu hình; `LEGAL_RAG_CORPUS_VERSION` (≤50 ký tự, nhãn của backend) là phép *ràng buộc phạm vi*: review chỉ được phục vụ nếu `context.corpus_version` bằng đúng nhãn đó. Nhãn **không** thay thế và không suy ra hash.
- Nội dung namespace (cần cho tham số `p_namespace` của RPC) đọc từ `LEGAL_RAG_NAMESPACE_MANIFEST` (JSON do owner duyệt, dạng `{"namespace": {...}}` hoặc chính payload). `load_approved_namespace` yêu cầu: parse hợp lệ bằng `VectorNamespace`; **`namespace.namespace_id == pinned id`** (băm JSON chuẩn tắc, nên manifest bị sửa thì lệch); và `model_id`, `model_revision`, `output_dimensionality`, `input_policy_version`, `usable_input_tokens` **bằng `GeminiEmbeddingSettings`** (cùng điều kiện `HybridRetrievalService` kiểm ở child). Lỗi ⇒ `ValueError` không chứa nội dung manifest.
- Không có namespace id giả/cứng trong code hay `.env.example`; không phụ thuộc tên project/host Supabase.
- Xác minh **khi khởi động worker** (fail closed trước khi nhận job), không đợi review.
- Nhất quán xuyên review: `RetrievalPolicy.namespace` và `retrieval_metadata` (ghi `embedding_namespace_id` vào provenance) cùng lấy từ đối tượng namespace đã nạp; broker mỗi review dùng đúng một namespace; `BoundedAdapter` dùng chung một phiên (nên một broker, một ngân sách) cho lần chạy đầu và regeneration.
- Review có `corpus_version` khác ⇒ factory ném `RETRIEVAL_CORPUS_MISMATCH` **trước khi tạo client**; broker không được tạo, child nhận `RETRIEVAL_UNAVAILABLE`.
**Chưa kiểm chứng (cần DB, không làm trong lượt này):** rằng namespace thực sự tồn tại trong `legal_rag_namespaces` và khớp payload — việc `legal_rag_storage_info` / so khớp `p_namespace` ở DB sẽ xảy ra ở lần đọc đầu; một preflight chủ động ở parent là việc kế tiếp.

## 4. Task 3 — Nối vào ContractWorker
- Mặc định OFF: `LegalRagRetrievalSettings.from_env({})` ⇒ `enabled=False`; `build_retrieval_factory` trả `None` mà **không đọc manifest, không tạo client**. Chỉ giá trị **chính xác** `true` bật; `false`/rỗng tắt; mọi giá trị khác (`True`, `yes`, `1`, …) ⇒ `ValueError` lúc khởi động. Đã bật mà thiếu biến ⇒ `ValueError` nêu *tên* biến thiếu.
- `ContractWorker(..., retrieval_factory=None)`: giữ `BoundedAdapter(adapter)` y hệt khi không truyền; truyền factory mà `bounded=False` ⇒ `ValueError`. Worker script gọi `retrieval_factory_from_env(os.environ)` ở phase `retrieval_configuration`; lỗi cấu hình dừng worker với thông báo chung (không in giá trị).
- Parent sở hữu repository + broker (tạo trong `factory(context)` ở parent, **lười**: chỉ khi child thật sự gửi `retrieval_request`); client service-role tạo lười một lần/tiến trình qua `get_supabase_settings()`; `BoundedAdapter`/factory/closure **không bị pickle** sang child (chỉ adapter tin cậy). Child chỉ có `BrokeredLegalRetrievalRepository`.
- ACK/ownership/fencing không đổi: mỗi lần đọc bọc `operation()` ở parent; nếu DB từ chối biên nhận (lease/execution không còn hiện hành) ⇒ lần đọc **không xảy ra** (test worker: `record_review_component_event → False` ⇒ `legal.calls == []`, không có report).
- Không đổi API/report schema/legacy adapter. Không có route mới.

## 5. Task 4 — Danh sách test (55 test mới + 1) và kết quả theo yêu cầu
| # | Yêu cầu | Test |
|---|---|---|
| 1 | Tắt ⇒ legacy như cũ | `test_everything_is_off_by_default…`, `test_unset_or_false…`, `test_worker_default_has_no_retrieval…`, `test_disabled_feature_worker_runs_the_legacy_pipeline…` |
| 2 | Bật ⇒ factory dựng broker ở parent | `test_the_broker_is_bound_to_the_pinned_namespace…`, `test_worker_review_reads_through_the_parent_broker…` (spawn thật) |
| 3 | Child không nhận service-role | III-D (`test_child_has_no_database_credentials…`) + factory/closure không pickle (worker test với lambda) |
| 4 | Mismatch corpus/namespace bị từ chối | `…another_corpus_version_is_refused_before_any_client…`, `…does_not_match_the_pinned_id`, `…disagrees_with_the_gemini_settings`, `…manifests_fail_closed…`, `test_worker_review_with_another_corpus_never_reaches_the_database` |
| 5 | Ngân sách cho toàn review | `test_regeneration_shares_one_review_budget` |
| 6 | ACK trước DB I/O | III-D + `test_lost_lease_at_the_acknowledgement_blocks_the_database_read` |
| 7 | Timeout repository | `test_database_timeouts_*`, `test_the_bounded_client_uses_explicit_httpx_phase_timeouts…`, `test_repository_retry_count_comes_from_the_same_settings` |
| 8 | RPC chậm không giữ parent vô hạn | `test_a_hung_database_read_does_not_hold_the_worker_past_its_call_deadline` (+ III-D) |
| 9 | Fencing khi mất lease | `test_lost_lease_at_the_acknowledgement…` |
| 10 | Regeneration không reset ngân sách | `test_regeneration_shares_one_review_budget`, `test_request_ids_restart_for_each_child…` |
| 11 | Lỗi factory không lộ secret | `test_factory_failures_never_leak_secrets` (+ lỗi manifest không in nội dung) |
| 12 | Child termination, dọn workspace | III-D (`…never_finishes…`, worker xong và journal dọn) |
| 13 | Không truy cập network thật | fixture `no_network` chặn `socket.connect` cả module; test dựng client thật không I/O |
| 14 | Worker test hiện có | xem mục 8 |

## 6. RED/GREEN và lỗi thật được test tìm ra
- **RED:** `ImportError cannot import name 'legal_rag_parent'` (module chưa có).
- **GREEN:** 54/55 ngay lần đầu; 1 fail là **lỗi thật trong Phase III-D**: khi regeneration spawn child thứ hai, id yêu cầu của child bắt đầu lại từ 1 nhưng `_RetrievalSession.expected_id` của review vẫn tiếp tục ⇒ `ProvenanceError("Invalid retrieval request")` ⇒ review `failed/PIPELINE_ERROR` thay vì chạy regeneration. Sửa: `begin_child()` đặt lại id mỗi lần `_analyze` (broker và ngân sách vẫn dùng chung). Thêm test đơn vị `test_request_ids_restart_for_each_child…` (id lặp trong *cùng* child vẫn bị từ chối). Sau sửa: 55/55 + IPC 63/63.
- **Mutation check** (tắt từng kiểm soát ⇒ test phải fail, khôi phục byte-for-byte): kiểm tra nhãn corpus (1 fail), ghim namespace id (2), kiểm giới hạn theo pha (1), `from None` cho lỗi factory (1), truyền factory vào `BoundedAdapter` (1), yêu cầu `bounded` (1), đổi mặc định attempts (13). (Một mutant "flag-strict" tôi viết là tương đương không làm đổi hành vi nên không tính.)

## 7. Kết quả test spawn/worker thật
Môi trường siết ACL như III-D (fixture `root` tự tạo thư mục riêng, đặt `PSModulePath`, chạy kiểm tra ACL production; không đạt ⇒ SKIP). Các test worker chạy `ContractWorker.review_once()` thật với child spawn thật, `WorkerRepository` giả và `FakeRepository` giả: đạt, **không skip**.

## 8. Regression
Python 3.12 offline; không dịch vụ ngoài. Ruff, compile, `pip check`, `git diff --check`: sạch.

| Chạy (môi trường đã siết ACL, như III-D) | Kết quả |
|---|---|
| HEAD `9908543` nguyên bản (mốc ban đầu) | 3 failed, 2632 passed, 20 skipped |
| Cây sau Phase III-D (mốc đề bài) | 3 failed, 2804 passed, 20 skipped |
| **Cây sau Phase III-E** | **3 failed, 2860 passed, 20 skipped** |
| Chênh lệch III-E − III-D | **+56 passed** = 55 (`test_parent_retrieval.py`) + 1 (`test_retrieval_ipc.py`, id theo từng child); cùng 3 lỗi, cùng 20 skip |

- 3 lỗi: `test_legal_reasoning_risk_heldout.py::test_heldout_unfaithful_proposals_are_rejected` (3 tham số) — legacy AI đã biết, không sửa.
- 20 skip: "requires legal corpus … excluded from clean MVP PR", giống hệt các lượt trước. Không test III-E nào bị skip.
- Bộ test liên quan đã nằm trong lượt đầy đủ trên: IPC (63), boundary (47), provenance Gemini (54+9), `test_review_provenance`, `test_worker_ack`, `test_child_authority`, `test_contract_worker`… không đổi trạng thái.
- Lượt này không chạy lại môi trường mặc định (PowerShell 7 làm hỏng kiểm tra ACL: 141 lỗi môi trường đã được phân tích ở III-D).

## 9. Hash AI core
20 tệp được bảo vệ (AI core, `ai_child_entrypoint.py`, `review_deadlines.py`, `adapter.py`, `schemas/reviews.py` (report), `core/config.py`, migration 0014/0015/0016, `legal_vectors.py`, `AI_PIPELINE.md`…) **giống hệt HEAD**; 8 tệp lõi AI giống hệt checkpoint `522f913`; `0017` giống hệt bản III-B (so với bản lưu). Đã sửa (có chủ đích, ngoài AI core): `bounded_ai.py`, `contracts.py`, `run_contract_worker.py`, `.env.example`.

## 10. Blocker còn lại cho Report Bridge / Real AI Adapter
1. **DB owner:** đặt `statement_timeout` có giới hạn cho vai trò dùng để truy xuất (hoặc chấp nhận rủi ro RPC chạy tiếp); xác nhận timeout mặc định của Supabase Cloud; áp dụng + chạy smoke 0017 trên Postgres local; duyệt số 0017; lịch sử thực thi DevelopmentRAG UNVERIFIED.
2. **Owner:** cung cấp manifest namespace đã duyệt và `LEGAL_RAG_NAMESPACE_ID` thật (không có trong repo); xác nhận nhãn `LEGAL_RAG_CORPUS_VERSION` ↔ `REVIEW_CORPUS_VERSION`.
3. Preflight chủ động ở parent (`legal_rag_storage_info` + so khớp namespace trong DB) trước khi nhận job — chưa làm vì cần DB.
4. `RealLegalRagAIAdapter`: dùng `current_retrieval_repository()` trong child cho `HybridRetrievalService`; phát provenance embedding Gemini từ settings; khóa Gemini nằm trong settings child (rủi ro đã nêu).
5. Report bridge (severity, tóm tắt, rủi ro tổng, >30 finding, category, quote kèm tiêu đề) và chính sách nguồn chưa xác minh (hợp đồng riêng, phương án A).
6. Deadline 60 s so với RAG 23–64 s chưa tính OCR + IPC; lease 180 s; `retrieval_timeout_seconds` mặc định 10 s phải hài hòa với `phase_timeout_bound_seconds` 20.75 s (đã được ràng buộc khi cấu hình, mục 12).
7. Chạy toàn bộ suite worker/child trong CI với ACL đúng (shell PowerShell 7 làm hỏng kiểm tra ACL — xem III-D).

## 11. Nhiệm vụ kế tiếp (chưa làm)
Phase III-F: Report Bridge độc lập (ánh xạ `MvpContractRiskReport` → candidate của backend, không suy ra severity/overall risk/citation đã xác minh), test từng trường bằng fixture AI thật; hoặc, nếu ưu tiên bật retrieval trước: preflight namespace ở parent + `statement_timeout` do DB owner duyệt.


## 12. Hoàn thiện sau review (Phase III-E finalization)
### 12.1 Nguyên nhân gốc
1. **Timeout cấu hình không đến được worker.** `LegalRagRetrievalSettings.retrieval_timeout_seconds` được đọc và kiểm tra, nhưng `retrieval_factory_from_env()` chỉ trả factory; `ContractWorker` dựng `BoundedAdapter(adapter, retrieval=…)` không truyền giá trị này nên luôn dùng mặc định 10 s của `BoundedAdapter`. Cấu hình `LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS` vì vậy **không có tác dụng** — lỗi im lặng.
2. **Tên `worst_case_seconds` gây hiểu nhầm.** httpx đặt timeout theo từng pha; phản hồi gửi nhỏ giọt làm mới read timeout ở mỗi mảnh nên tổng thời gian có thể vượt con số đó. Đó không phải giới hạn cứng.
3. **Quan hệ giữa các giới hạn chưa được ràng buộc:** timeout mỗi lần đọc, thời gian một lần thử của repository, hạn attempt (`ai_timeout_seconds`) và hạn job không được kiểm tra với nhau.
4. **Lease fencing:** `RetrievalBroker` do factory dựng không có `guard`. Kiểm toán cho thấy đây **không phải khoảng trống ngữ nghĩa** (xem 12.4) nhưng có **một khoảng trống thật**: nếu không có recorder (không có `tracing()`), `operation()` không phát biên nhận nào và lần đọc DB diễn ra **không có fence**.

### 12.2 Thay đổi
| File | Thay đổi |
|---|---|
| `backend/app/workers/contracts.py` | tham số `retrieval_timeout_seconds=None`; kiểm tra: cần có factory; giá trị hữu hạn, `0 < t < ai_timeout_seconds` (kiểm cả giá trị mặc định khi không truyền); truyền vào `BoundedAdapter` chỉ khi được cấu hình (tương thích caller cũ) |
| `backend/app/workers/bounded_ai.py` | hằng `DEFAULT_RETRIEVAL_TIMEOUT_SECONDS = 10.0` (tên cho mặc định sẵn có, không đổi giá trị) |
| `backend/app/integrations/ai/legal_rag_parent.py` | `RetrievalWiring` + `retrieval_wiring_from_env` (thay `retrieval_factory_from_env`); `per_attempt_seconds`, `phase_timeout_bound_seconds` (đổi tên); ràng buộc `per_attempt ≤ retrieval_timeout ≤ phase_bound`; factory dựng broker với `require_fence=True`; tài liệu nói rõ giới hạn |
| `backend/app/integrations/ai/legal_rag_boundary.py` | `RetrievalBroker.require_fence`: từ chối `RETRIEVAL_FENCED` nếu không có recorder xác nhận (`event_sink()` rỗng) |
| `backend/scripts/run_contract_worker.py` | dùng `retrieval_wiring_from_env`; truyền `retrieval_factory` + `retrieval_timeout_seconds` |
| `backend/app/tests/test_parent_retrieval.py` | 75 test (trước: 55) |
| `backend/app/tests/test_retrieval_ipc.py` | `ProbeAdapter` có tùy chọn `marker` (bằng chứng child đã nhận kết quả) |
Không đổi: AI core, report schema, migration 0014–0017, `ai_child_entrypoint.py`, API.

### 12.3 Quan hệ các giới hạn thời gian (cấu hình mặc định)
| Giới hạn | Giá trị | Ràng buộc/được kiểm tra ở |
|---|---|---|
| 1 lần thử repository (connect+write+read+pool) | 10 s | `LegalRagDatabaseSettings` |
| Repository tối đa, theo pha, gồm backoff giữa 2 lần thử | 20.75 s (≤ `max_total` 30 s) | khởi tạo `LegalRagDatabaseSettings` |
| Chờ tối đa của parent cho 1 lần đọc | 10 s mặc định, cấu hình được | `per_attempt ≤ T ≤ phase_bound` (khi bật); `0 < T < ai_timeout_seconds` (60 s) (khi dựng worker) |
| Mỗi lần chờ thực tế | `min(T, thời gian attempt còn lại, ReviewDeadline.remaining())` | `_RetrievalSession.serve` (III-D) |
| Tổng số lần đọc | ≤180 theo `for_mvp_review` | tổng bị chặn bởi hạn attempt/job, không bởi cộng dồn T |
Lý do ràng buộc `T ≥ per_attempt`: nếu nhỏ hơn thì parent bỏ rơi cả những lần đọc mà repository vẫn hoàn thành đúng cấu hình. Lý do `T ≤ phase_bound`: chờ lâu hơn chính giới hạn theo pha của repository là không có căn cứ. Lý do `T < ai_timeout`: một lần đọc phải nằm gọn trong một lần thử AI. Cấu hình vi phạm ⇒ `ValueError` lúc khởi động (fail closed).

### 12.4 Bằng chứng lease/fencing (đường thực tế)
`ContractWorker.review_once → tracing(ProvenanceRecorder(repository, task)) → BoundedAdapter._RetrievalSession → RetrievalBroker → operation() → repository`.
- **Trước khi đọc:** `operation()` gửi biên nhận *start* qua `ProvenanceRecorder`; recorder giữ danh tính đóng băng (`job_id`, `lease_token`, `review_id`, `run_id`, `contract_id`, `corpus_version`) và gọi RPC `record_review_component_event`. Hàm SQL (0014) từ chối (trả `false`) khi hợp đồng không còn `active/ready`, job không `running`, `lease_token` sai, `lease_expires_at` đã qua, hoặc `review_execution_is_current(execution_id, lease_token)` sai. Recorder biến `false` thành `ProvenanceError`. ⇒ **DB không được gọi**.
- **Trong/sau khi đọc:** biên nhận *finish* qua cùng đường. Nếu lease mất giữa chừng, finish bị từ chối ⇒ `ProvenanceError` ⇒ broker trả `RETRIEVAL_PROVENANCE_REJECTED` ⇒ phiên parent **hủy cả attempt**; kết quả không bao giờ đến child.
- **Deadline/hủy trong IPC:** `ReviewDeadline` + hạn attempt trước/sau mỗi lần đọc; kết quả muộn bị loại (III-D).
- **Vì sao không thêm `guard` kiểu `_current(execution)`:** nó gọi cùng RPC/điều kiện mà biên nhận đã kiểm, nhưng thêm ≥2 vòng DB mỗi lần đọc (tới 180 lần đọc); không thêm bảo đảm nào. Một guard "kiểm một biến bool" cũng bị cấm. Danh tính cần thiết (lease token, execution) vốn chỉ nằm trong recorder, và `AnalysisContext` hiện không chứa chúng (nên một guard dựng trong factory không có đủ danh tính; muốn có phải đổi giao diện `session`/factory).
- **Khoảng trống thật đã vá:** broker từ factory đặt `require_fence=True`: không có recorder hoạt động ⇒ `RETRIEVAL_FENCED`, DB không được gọi (test `…refuses_to_read_without_an_active_acknowledging_recorder`).
- **Test (chạy worker thật + child spawn thật, DB giả):** `lease_lost_before_the_read…` (DB không bị gọi, không báo cáo, child không nhận kết quả); `lease_lost_during_the_read…` (đọc đã xảy ra nhưng finish bị từ chối ⇒ child **không** nhận kết quả, không báo cáo); `with_both_receipts_accepted…` (đối chứng: nhận kết quả, có báo cáo). Hai test đầu **đã đạt trước khi sửa** — xác nhận fence tồn tại sẵn qua biên nhận; chỉ test `require_fence` là khoảng trống mới.
- **Giới hạn còn lại:** kiểm tra lease của SQL cho thấy tại thời điểm biên nhận, không phải liên tục; một lần đọc dài có thể kết thúc sau khi lease mất ⇒ kết quả bị bỏ (finish bị từ chối) nhưng *chi phí* đọc DB đã phát sinh.

### 12.5 RED/GREEN
- **RED:** 18 failed, 57 passed (mỗi test về timeout/wiring/`phase_timeout_bound_seconds`/`require_fence` fail đúng lý do: thiếu tham số/tên/thuộc tính). Ba test lease (trước/trong/đối chứng) đã đạt — là bằng chứng fence có sẵn, không phải test sai.
- **GREEN:** 75/75.
- **Mutation check** (tắt từng kiểm soát ⇒ test phải fail; khôi phục byte-for-byte): `require_fence` (1 fail), truyền timeout vào `BoundedAdapter` (3), ràng buộc `per_attempt ≤ T ≤ phase_bound` (1), `T < ai_timeout` (2), timeout không có factory (1), biên nhận `operation()` (2 trong 3 test lease; test đối chứng vẫn đạt).
- Các mục của đề bài: (1) timeout cấu hình đến worker ✔; (2) mặc định & override ✔; (3) timeout/retry/attempt nhất quán ✔; (4) mất lease trước đọc ✔; (5) mất lease trong đọc ✔; (6) ACK bị từ chối ⇒ không gọi DB ✔ (cùng test với (4) và `…rejected_acknowledgement…` ở III-D); (7) regeneration không reset ngân sách ✔ (`test_regeneration_shares_one_review_budget`); (8) worker legacy không đổi ✔; (9) child không có khóa DB ✔ (`test_child_has_no_database_credentials…`, III-D).

### 12.6 Giới hạn timeout còn lại (trung thực)
- Hard limit duy nhất là **thời gian chờ của parent**. Thread DB bị bỏ rơi có thể sống lâu hơn `phase_timeout_bound_seconds` nếu máy chủ trả dữ liệu nhỏ giọt; không thể hủy; không có `statement_timeout` do DB owner đặt.
- Một RPC đã gửi có thể chạy tiếp ở PostgreSQL sau khi parent ngừng chờ.
- Tối đa `MAX_HUNG_RETRIEVALS=4` thread bị bỏ rơi cùng lúc trong tiến trình; vượt ⇒ từ chối đọc tiếp (không cộng dồn vô hạn).
- Giá trị mặc định (10 s / 20.75 s) là điểm khởi đầu bảo thủ chưa được đo trên DB thật; owner nên hiệu chỉnh sau khi có phép đo độ trễ RPC.

### 12.7 Regression delta (môi trường siết ACL)
Python 3.12 offline, môi trường siết ACL như III-D/III-E. Ruff, compile, `pip check`, `git diff --check`: sạch.

| Chạy | Kết quả |
|---|---|
| HEAD `9908543` nguyên bản | 3 failed, 2632 passed, 20 skipped |
| Mốc đề bài (cây III-E trước hoàn thiện) | 3 failed, 2860 passed, 20 skipped |
| **Cây sau hoàn thiện** | **3 failed, 2880 passed, 20 skipped** |
| Chênh lệch so với mốc | **+20 passed** = 20 test mới trong `test_parent_retrieval.py` (55 → 75); cùng 3 lỗi, cùng 20 skip |

- 3 lỗi: `test_legal_reasoning_risk_heldout.py::test_heldout_unfaithful_proposals_are_rejected` (3 tham số) — legacy AI đã biết, không sửa.
- 20 skip (15 nhóm): "requires legal corpus … excluded from clean MVP PR", giống hệt các lượt trước; không test mới nào bị skip.
- Lần chạy đầu của lượt này bị ngắt giữa chừng (phiên kết thúc) nên không có kết quả; đã chạy lại từ đầu, số liệu trên là của lần chạy lại hoàn chỉnh.
- Hash AI core: các tệp lõi AI giống hệt checkpoint `522f913`; migration 0014–0017, `ai_child_entrypoint.py`, `adapter.py`, `schemas/reviews.py` không đổi.

### 12.8 Blocker còn lại (trước Report Bridge / Real AI Adapter)
Không thay đổi so với mục 10, thêm: đo độ trễ RPC thật để hiệu chỉnh `T`, `per_attempt`; `statement_timeout` cho vai trò truy xuất (DB owner). Report Bridge **chưa bắt đầu**.
