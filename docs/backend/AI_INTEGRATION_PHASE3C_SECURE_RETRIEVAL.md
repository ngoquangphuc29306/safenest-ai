# AI × Backend — Phase III-C: ranh giới truy xuất Legal RAG an toàn

Ngày: 2026-11-04. Nền `9908543` + thay đổi chưa commit của III-A/III-B (giữ nguyên). Chưa commit/push.
Không Gemini/Supabase live, không apply 0015/0016/0017, không sửa AI core/worker/API/resolver/report contract, không bật flag, không nối Real AI Adapter.

## 1. Call graph thực tế (đọc code)
```
ContractWorker.review_once (workers/contracts.py)      PARENT: giữ Supabase service-role (RPC job/lease), Storage
  └─ BoundedAdapter.session()/_analyze (workers/bounded_ai.py)
       ├─ spawn Process(_child, adapter, context)  ── isolate_process: env allowlist, PYTHON_DOTENV_DISABLED=1, CPython 3.12
       └─ vòng đọc pipe JSON: chỉ có {"event": MetadataEvent} → parent sink → gửi {"ack"} ; kết thúc bằng {candidate, evidence}
CHILD (_child): tracing(send_event) ; adapter.analyze(context)   # adapter được pickle kèm settings
  └─ [hiện tại] ExtractionReviewAdapter (integrations/ai/extraction_adapter.py): OCR → CandidateGenerator (mock/LLM) → candidate
  └─ [tương lai] RealLegalRagAIAdapter → ContractLegalRetrievalPipeline (AI core)
        ├─ GeminiLegalQueryPlanner / GeminiRuntime        (key Gemini nằm trong settings của adapter)
        └─ HybridRetrievalService(namespace, QueryEmbeddingProvider, repository: LegalRetrievalRepository)
              • provider.embed_query(query)               → Gemini embedding (child, qua GeminiRuntime)
              • repository.search / lexical_search / exact_lookup / load_evidence   ← điểm nối duy nhất tới DB
                     └─ SupabaseLegalVectorRepository → RPC legal_rag_search/_lexical_search/_exact_lookup
                                                         + đọc bảng legal_rag_chunks/documents/contexts (load_evidence)
```
Trả lời Task 1:
1. **Child nhận gì từ parent:** `AnalysisContext` (id, loại nội dung, bytes hợp đồng/đường dẫn, timeout, work_dir, corpus_version) và adapter đã pickle cùng settings. Env sạch (không `SUPABASE_*`).
2. **Child cần đọc:** dữ liệu *pháp luật công khai* của đúng một namespace (chunks/documents/contexts) + kết quả tìm kiếm; không cần dữ liệu hợp đồng của người khác.
3. **RPC/đọc child sẽ gọi (qua `LegalRetrievalRepository`):** `legal_rag_search`, `legal_rag_lexical_search`, `legal_rag_exact_lookup`, và 3 truy vấn bảng trong `load_evidence`. Không cần `begin/stage/complete/finish/progress/preflight`.
4. **Cần service-role?** **Cả bốn** — xem mục 2: 0015/0016 `REVOKE ... FROM PUBLIC,anon,authenticated`, bật RLS không có policy, và chỉ `GRANT ... TO service_role` (bảng: SELECT/INSERT/UPDATE/DELETE; hàm: EXECUTE).
5. **Giữ nguyên AI core:** toàn bộ. AI core đã khai báo Protocol `LegalRetrievalRepository` (legal_retrieval.py:41) với đúng 4 phương thức; `HybridRetrievalService` nhận repository bất kỳ ⇒ không sửa thuật toán, Query Gate, Dense/Lexical/RRF, ranking, `POOL_SIZE=40`, `RRF_K=60`.
6. **Vị trí trust boundary:** **chính Protocol đó.** Child dùng một bản cài đặt Protocol không có DB client; parent giữ repository thật.

## 2. Quyền DB hiện có (0015/0016) — căn cứ chọn thiết kế
- Mọi bảng `legal_rag_*`: `ENABLE ROW LEVEL SECURITY`, **không có policy**; `REVOKE ALL FROM PUBLIC,anon,authenticated`; `GRANT SELECT,INSERT,UPDATE,DELETE TO service_role` (0015:389–391).
- Mọi hàm: `SECURITY INVOKER`, `REVOKE ALL ... FROM PUBLIC,anon,authenticated`, `GRANT EXECUTE ... TO service_role` (0015:395–396; 0016:69–75).
- Hệ quả: **anon/publishable/authenticated key không đọc được gì** (không giả định ngược lại). Vì hàm là `SECURITY INVOKER`, một vai trò chỉ-đọc cần thêm **SELECT trên 3 bảng + EXECUTE 3 hàm + RLS policy** (RLS đang deny-all), và `load_evidence` đọc bảng trực tiếp chứ không qua RPC. Tất cả đều là thay đổi DB chưa tồn tại.

## 3. So sánh và thiết kế chọn
| | A. Credential DB chỉ-đọc cho child | B. Parent làm trung gian qua IPC giới hạn |
|---|---|---|
| Cần đổi DB | **Có**: vai trò mới + GRANT + RLS policy (+ hoặc RPC SECURITY DEFINER mới), cấp/rotate key riêng | **Không** |
| Bề mặt trong child | Token DB sống trong tiến trình xử lý nội dung hợp đồng/LLM; lộ ⇒ đọc toàn bộ corpus được cấp | Không có credential/URL/client |
| Giới hạn scope/namespace/budget | Do DB (khó biểu đạt budget, Top-K, số truy vấn) | Ép ở parent bằng code, kiểm thử được offline |
| Fencing/deadline/ACK | Child tự chạy, parent không chặn được giữa chừng | Mỗi lần đọc qua `guard()` (lease/deadline) và `operation()` (ACK trước I/O) |
| Chi phí | Thấp ở runtime | Thêm một loại message trên pipe + độ trễ IPC (≈ 3–4 lệnh/truy vấn) |
**Chọn B.** Lý do dựa trên code: không cần quyền DB mới; tái dùng nguyên Protocol AI; parent đã giữ service-role cho job/lease; pipe JSON + ACK + deadline đã tồn tại.

### Đã cài đặt (offline): `backend/app/integrations/ai/legal_rag_boundary.py`
- `RetrievalPolicy`: namespace được duyệt (duy nhất), ngân sách theo nhánh (search/lexical/exact/evidence), `max_pool ≤ POOL_SIZE(40)`, trần kích thước phản hồi (≤16 MB); khởi tạo từ `for_queries(namespace, n)`; số không hợp lệ ⇒ `ValueError`.
- `RetrievalBroker` (**parent**): `handle(dict) -> {"ok":…}|{"error": code}` không bao giờ ném. Allowlist đúng 4 op; khóa request đóng (khóa lạ, kể cả `service_role_key`, `metadata`, `call_id` ⇒ từ chối); namespace phải bằng namespace được duyệt; `approximate=True` bị cấm; `limit ∈ [1,40]`; evidence ≤120 và cùng namespace; `exact_lookup` cần ≥1 selector, độ dài ≤200; truy vấn ≤2000 ký tự; phản hồi: kiểu, số dòng ≤ limit, JSON hữu hạn, kích thước, **mọi dòng phải thuộc namespace**; ngân sách tính cả lần lỗi; `guard()` gọi trước và sau lệnh đọc (kết quả đến muộn bị bỏ); lỗi DB ⇒ mã cố định (`LegalVectorStoreError.code` hợp lệ hoặc `RETRIEVAL_FAILED`), không văn bản ngoại lệ.
- Provenance (tùy chọn `metadata`): `retrieval_metadata(namespace, corpus_version)` tạo danh tính index Gemini (model, 768, input policy, `embedding_namespace_id`; không revision/segmenter). Mỗi lần đọc bọc trong `operation(...)` của parent ⇒ **start được ACK trước khi đọc DB**; ACK bị từ chối ⇒ không đọc, mã `RETRIEVAL_PROVENANCE_REJECTED`. Metadata do parent chọn, child không thể đặt call_id/operation_id/stage (`backend_validation` bị chặn từ trước ở `bounded_ai`).
- `BrokeredLegalRetrievalRepository` (**child**): cài Protocol `LegalRetrievalRepository`; `__slots__=("_transport",)`, không `client/table/_rpc`, không phương thức ghi; không transport/phản hồi lạ ⇒ `LegalVectorStoreError("RETRIEVAL_UNAVAILABLE")` (fail closed); lỗi ném `from None`.
- **Chưa cài đặt:** transport thật trên pipe (xem mục 7).

## 4. Files changed (chưa commit)
| File | |
|---|---|
| `backend/app/integrations/ai/legal_rag_boundary.py` | mới |
| `backend/app/tests/test_legal_rag_retrieval_boundary.py` | mới, 41 test |
Không đổi thêm: AI core, `bounded_ai.py`, `ai_child_entrypoint.py`, worker, API, resolver, migration. (Các thay đổi III-A/III-B vẫn như cũ.)

## 5. Kiểm thử
- **RED:** trước khi có module: `ModuleNotFoundError` (collection error).
- **GREEN:** 41 passed (một ca đầu fail do chính test dùng `vars()` với `__slots__`, đã sửa test, không sửa module).
- **Mutation check** (tắt từng kiểm soát, test phải fail, rồi khôi phục): kiểm tra namespace (1 fail), ngân sách (2), allowlist (5), cấm approximate (1), guard sau lệnh đọc (1), ACK trước đọc (2). Khôi phục ⇒ 41 passed.
- Phủ theo yêu cầu: child không nhận service-role (client không có `client/table`, pickle không chứa khóa, `child_environment` không kế thừa `SUPABASE_*`); chỉ namespace được duyệt; op/RPC ngoài allowlist bị từ chối trước khi chạm repository; thiếu repository/transport ⇒ fail closed; `DATABASE_PERMISSION_DENIED` ⇒ mã an toàn; ngân sách/Top-K/pool/evidence; deadline & lease mất (trước và sau lệnh đọc); không rò rỉ văn bản hợp đồng/khóa qua lỗi, log (caplog), metadata, dây dẫn JSON; **`HybridRetrievalService` qua ranh giới cho kết quả `retrieve` và `expand` bằng đúng kết quả gọi trực tiếp** với cùng chuỗi lệnh repository; ACK trước đọc, ACK bị từ chối ⇒ không đọc; broker từ chối metadata không thuộc namespace.
- **Regression** (Python 3.12, offline): Ruff sạch; compile sạch; `pip check` sạch; `git diff --check` sạch. Toàn bộ: **144 failed, 2595 passed, 20 skipped** (trước 144/2554; +41). 144 = 141 lỗi môi trường backend (ACL Windows) + 3 legacy AI; **không lỗi mới**.

## 6. Xác minh AI core
18 tệp (AI core: `mvp_contract_review`, `legal_retrieval`, `legal_lexical_query`, `contract_legal_retrieval`, `gemini_legal_queries`, `gemini_legal_reasoning`, `runtime`, `gemini_embedding`, `repositories/legal_vectors`, schemas ingestion/retrieval, `AI_PIPELINE.md`; cùng `bounded_ai`, `ai_child_entrypoint`, `workers/contracts`, migration 0014/0015/0016) — băm blob **giống hệt HEAD**.

## 7. Quyền / thay đổi cần phê duyệt
1. **Wire vào pipe** (chưa làm, cần duyệt vì đụng worker isolation): thêm loại message `{"retrieval": {...}}` trong `bounded_ai._child/_analyze` — parent nhận, gọi `RetrievalBroker.handle` (với `guard` = `ReviewDeadline.remaining` + kiểm tra lease), trả `{"retrieval_result": ...}`; child có transport gửi/nhận qua cùng pipe với thời hạn `poll(timeout)`; giới hạn kích thước message (`recv_bytes` hiện 1 KB cho ACK, 16 MB cho kết quả); không được cho `"retrieval"` tồn tại ngoài vòng lặp hiện tại.
2. Parent phải dựng `SupabaseLegalVectorRepository` bằng service-role **trong parent** (đã có sẵn trong worker); không đưa khóa vào settings của adapter.
3. Nếu sau này muốn phương án A: cần migration mới (vai trò chỉ-đọc, GRANT/policy trên 3 bảng + 3 hàm, hoặc hàm SECURITY DEFINER hẹp) — do DB owner duyệt; **không làm**.
4. Cho phép dòng log/giám sát hiện có (`legal_rag_rpc_error`) trong parent: chỉ chứa tên RPC, mã, số lần — không chứa truy vấn; đã kiểm tra bằng đọc code, không thay đổi.

## 8. Blocker còn lại cho Real AI Adapter
1. Phê duyệt & cài đặt wire pipe (mục 7.1) cùng test tích hợp có tiến trình spawn thật (hiện chỉ test bằng transport hàm).
2. **Khóa Gemini nằm trong child** (adapter + settings pickle, `GeminiRuntime` embed/query/reasoning): rủi ro còn lại có chủ đích; giảm thiểu: khóa có hạn mức, chỉ Gemini, không DB. Phương án thay thế (embedding ở parent) sẽ đổi luồng AI core — chưa đề xuất.
3. Truy vấn (suy ra từ nội dung hợp đồng) đi từ child sang parent: parent không được ghi log nội dung; đã có test.
4. Chạy smoke SQL 0017 trên Postgres local; DB owner duyệt `0017`, xác nhận 0014 & lịch sử thực thi DevelopmentRAG (UNVERIFIED).
5. Bridge báo cáo (severity, tóm tắt, rủi ro tổng, >30 finding, category, quote kèm tiêu đề) và chính sách hiển thị nguồn chưa xác minh (hợp đồng riêng, phương án A theo quyết định).
6. `REVIEW_CORPUS_VERSION` ↔ namespace; ngân sách truy vấn mỗi review (`max_queries`) phải đồng bộ với giới hạn truy vấn của AI core.
7. Deadline 60 s so với RAG 23–64 s; thêm độ trễ IPC; lease 180 s.
8. 141 lỗi ACL Windows: test worker/child chưa xác minh được cục bộ.
Giới hạn của chính bản này: `guard()` không ngắt được một lệnh RPC đang chạy (thời hạn thực tế do timeout httpx và 3 lần thử ≤ vài giây của repository); chỉ chặn trước/sau.

## 9. Nhiệm vụ triển khai kế tiếp (chưa làm)
Phase III-D: thiết kế & TDD wire pipe cho retrieval trong `bounded_ai.py` (đã được duyệt riêng), gồm: message `retrieval`/`retrieval_result`, `guard` gắn với `ReviewDeadline` và lease, tiến trình spawn thật dùng `FakeRepository` (không DB), kiểm tra không có biến môi trường/credential trong child, và bất biến ACK/fencing hiện có (`test_review_provenance`, `test_worker_ack`) không đổi.
