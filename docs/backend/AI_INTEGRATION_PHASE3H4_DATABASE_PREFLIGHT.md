# Phase III-H4: Database preflight & integration readiness (offline)

Phạm vi: chỉ đọc code/migration và chạy test offline. **Không** gọi Gemini/Supabase, **không** chạy SQL hay migration,
**không** biết migration nào đã áp dụng trên Supabase. Nhãn dùng trong báo cáo:

- **[CODE]** xác minh bằng đọc code/SQL.
- **[TEST]** xác minh bằng test offline (fake DB/provider; test tĩnh chỉ đọc file SQL, không thực thi).
- **[LIVE]** cần xác minh trên database thật.

Kết luận ngắn: **chưa sẵn sàng bật Controlled Live E2E cho đến khi owner xử lý các mục [LIVE] và quyết định ở mục 10.**
Offline không phát hiện P0. Phát hiện 3 lỗi P1/P2 về cấu hình và nhãn lỗi, đã sửa tối thiểu (mục 6).

## 1. Migration readiness

| Mục | Kết quả |
|---|---|
| Phiên bản 0001–0017 duy nhất, liên tục | [TEST] `test_the_migration_chain_has_unique_contiguous_versions...` |
| Phụ thuộc | [CODE]/[TEST] 0016 chỉ thêm index + hàm trên bảng của 0015 (không tạo lại bảng); 0017 `CREATE OR REPLACE` hàm tạo ở 0014 (chữ ký khớp: test sẵn có `test_gemini_provenance_sql_contract`). 0015 độc lập với 0004–0014 (theo README). |
| 0015 cần extension `vector` trong schema `extensions` | [CODE] `CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions` — [LIVE] phiên bản pgvector trên project. |
| Đã áp dụng trên Supabase? | **Không biết.** [LIVE] đối chiếu `supabase_migrations`/catalog trước. Không suy đoán. |
| Smoke SQL | 0014, 0015 (preflight + smoke), 0017 có file smoke; **0016 (lexical + exact lookup) không có smoke SQL nào** — hành vi lexical search tiếng Việt (`to_tsvector('simple')`, `plainto_tsquery`) chưa từng được chạy trên DB ở repo này. [LIVE]/[LOCAL DB] |
| Tài liệu | `migrations/README.md` còn ghi "0017 reserved ... No 0017 file exists yet" (dòng ~165) nhưng 0017 đã tồn tại. Chỉ là tài liệu sai; **chưa sửa** (ngoài phạm vi, owner quyết định). |
| Kỷ luật | Không sửa migration 0014–0017 trong H4. `lock_timeout='5s'` có ở 0014/0017; 0015/0016 dùng DDL thường (index trên bảng rỗng/nhỏ). |

## 2. Tương thích schema / RPC

[TEST] `test_every_rpc_the_repository_calls_matches_a_sql_signature`: đọc chữ ký `CREATE FUNCTION` trong 0015/0016 và đối
chiếu tham số mà repository gửi (`legal_rag_search`, `legal_rag_lexical_search`, `legal_rag_exact_lookup`): không tham
số lạ, không thiếu tham số bắt buộc. [TEST] các cột mà `load_evidence` chọn tồn tại trong bảng `legal_rag_chunks/
documents/contexts` của 0015.

| Thành phần | Trạng thái |
|---|---|
| Dense search (`legal_rag_search`) | [CODE] cosine distance (`<=>`), `vector(768)`, kiểm namespace + chiều 768 + `p_limit` 1–100. [LIVE] hành vi/độ trễ. |
| Lexical search | [CODE] GIN index trên `to_tsvector('simple', source_text)`, `p_limit` 1–40. [LIVE] chưa có smoke. |
| Evidence loading | [CODE] **không phải RPC**: đọc bảng qua PostgREST (`.table().select().in_()`), tối đa 120 id/lô. Phụ thuộc quyền SELECT của `service_role`. [LIVE] |
| HNSW | [CODE] có index `vector_cosine_ops`. **Phát hiện:** luồng AI luôn gọi `approximate=False` và broker từ chối `approximate=True` -> tìm kiếm là **quét chính xác trong namespace**, HNSW không được dùng. Đúng về độ chính xác nhưng thời gian tăng theo kích thước corpus. [LIVE] đo độ trễ với corpus thật; `hnsw.iterative_scan` (nhánh approximate) cần pgvector >= 0.8, nhánh này không dùng. |
| Chiều vector | [TEST] SQL `dimensions=768`, `vector(768)`; `GeminiEmbeddingSettings` mặc định 768. |

## 3. Xác thực namespace / corpus

- [TEST] Manifest được duyệt phải băm ra đúng `LEGAL_RAG_NAMESPACE_ID` và khớp cấu hình embedding Gemini
  (model, revision, chiều, input policy, token) hoặc `load_approved_namespace` ném lỗi (test sẵn có, `test_parent_retrieval`).
- [TEST] Mỗi RPC kiểm `payload` của namespace trong DB **bằng** namespace gửi lên (`IS DISTINCT FROM` -> exception).
  Khớp phía SQL với DB thật: [LIVE] (namespace phải đã được ingest đúng; preflight/ingestion chưa chạy ở đây).
- [TEST] Review với `corpus_version` khác corpus đã duyệt bị từ chối trước khi tạo client (sẵn có).
- **Đã sửa (P1):** trước đây `REVIEW_CORPUS_VERSION` khác `LEGAL_RAG_CORPUS_VERSION` chỉ lộ ra **từng review** dưới dạng
  `RETRIEVAL_CORPUS_MISMATCH` (mọi review mất retrieval, kết quả `needs_attention`). Nay `ContractWorker` từ chối khởi
  động nếu hai nhãn khác nhau.

## 4. Bảo mật / RLS

- [TEST] 0015: bật RLS trên mọi bảng `legal_rag_*`, `REVOKE ALL ... FROM PUBLIC, anon, authenticated`, chỉ `service_role`
  có DML; hàm `SECURITY INVOKER`, `search_path=''`, không có `SECURITY DEFINER`.
- [TEST] 0016: `REVOKE` khỏi PUBLIC/anon/authenticated, `GRANT EXECUTE` cho `service_role` với hai hàm.
- [TEST] (H2/H3, sẵn có) child không nhận credential Supabase; mọi đọc đi qua broker của parent; `require_fence`;
  token lease nhất quán trên mọi RPC.
- [LIVE] Quyền thực tế (grants/RLS trên project), service-role có bypass RLS hay không, và việc key không lộ ra log:
  chỉ chứng minh được trên DB thật. Unit test không chứng minh grants/RLS hoạt động.
- Lưu ý đã biết: service-role key vẫn nằm trong process parent của worker (không trong child).

## 5. Timeout / retry

| Lớp | Giá trị | Trạng thái |
|---|---|---|
| httpx connect/write/read/pool | 2 / 2 / 5 / 1 s, tối đa 2 lần thử, tổng <= 30 s | [CODE] không phải giới hạn cứng với server "nhỏ giọt" (ghi trong docstring) |
| Retrieval timeout (parent chờ) | 10 s, phải nằm giữa 1 attempt DB (10 s) và phase bound (~20.75 s) và < AI timeout | [TEST] |
| `statement_timeout` của role `service_role` | **không cấu hình ở đâu trong code/migration** | [LIVE] + quyết định owner. Truy vấn chậm chạy tiếp trong PostgreSQL dù parent đã bỏ chờ. |
| Retry repository | thử lại: timeout, kết nối, 429, 5xx, deadlock/serialization; không thử lại: 42501, PGRST202, lỗi khác | [TEST] mới (5 case) |
| AI timeout / lease thử nghiệm | 200 s / 600 s (>= 460 theo ràng buộc) | [TEST] H3; mặc định production 60/180 **không đổi** |

[TEST] mới: lỗi DB thành mã an toàn, đúng số lần thử, không lộ chi tiết server/URL/key/nội dung truy vấn trong log.
**Đã sửa (P2):** `PGRST202` (RPC không tồn tại / schema cache cũ) bị bỏ qua bởi regex `_SQLSTATE` (chỉ nhận 5 ký tự), nên
mã `DATABASE_SCHEMA_NOT_READY` không bao giờ phát ra (ra `DATABASE_REQUEST_REJECTED`). Regex nay nhận thêm `PGRST` + 3 chữ số.

## 6. Thay đổi code trong H4

| File | Thay đổi | Lý do |
|---|---|---|
| `workers/contracts.py` | Từ chối khởi động nếu corpus review != corpus retrieval (chỉ khi cả hai được khai báo) | P1 |
| `integrations/ai/legal_rag_parent.py` | `factory.corpus_version` để worker đối chiếu | P1 |
| `integrations/ai/real_legal_rag_adapter.py` | `create_real_legal_rag_adapter` gọi `embedding.require_live_configuration()` ở parent | P1: thiếu cờ live chỉ làm hỏng từng review trong child |
| `repositories/legal_vectors.py` | Regex mã lỗi nhận `PGRSTnnn` | P2 |
| `tests/test_real_legal_rag_preflight.py` (mới) | 18 test | |
| `tests/test_real_legal_rag_performance.py` | harness: `database_error` | |

Không đổi: migration, public schema, AI core, `AI_PIPELINE.md`, mặc định production (`ReviewSettings`, budgets, timeout).
Thiếu API key hoặc model Gemini đã fail closed sẵn từ `GeminiLegalQuerySettings/ReasoningSettings` (ValueError), nên không thêm.

## 7. Bằng chứng offline

- RED (trước sửa): 3 failed / 12 passed (PGRST202 sai nhãn; worker nhận corpus lệch; factory không kiểm cờ live).
- GREEN: 18 passed. Mức spawn: DB `SCHEMA_NOT_READY` / `PERMISSION_DENIED` / `RETRY_EXHAUSTED` -> 1 child,
  `needs_attention`, report còn tồn tại, lease token nhất quán, không bao giờ `completed`.
- Đã có sẵn (không viết lại): namespace mismatch, timeout retrieval, retrieval rỗng, hết budget, mất lease/provenance,
  child không có credential (E2E, IPC, parent retrieval, H2/H3).
- Targeted + Ruff + compile + pip check: xem mục 11.

## 8. Chưa thể xác minh khi không có DB

Migration đã áp dụng chưa; phiên bản pgvector; grants/RLS thực tế; `statement_timeout`; hành vi và độ trễ của dense
(quét chính xác) / lexical / evidence trên corpus thật; chất lượng lexical `simple` cho tiếng Việt; namespace trong DB
khớp manifest; số hàng corpus; tốc độ download/`finish_review_job` (để chốt lease); Gemini thật (chi phí, tốc độ, quota).

## 9. Blockers

1. B1 [LIVE]: xác nhận migration 0014–0017 đã áp dụng đúng thứ tự và `extensions.vector` có mặt.
2. B2 [LIVE]: 0016 chưa có smoke; cần chạy kiểm tra lexical/exact trên DB local hoặc test trước khi dựa vào.
3. B3 (quyết định): `statement_timeout` cho `service_role` chưa có; không có nó, truy vấn quét chính xác có thể chạy
   lâu sau khi parent bỏ chờ.
4. B4 [LIVE]: namespace đã ingest phải băm đúng ID đã ghim; chưa được kiểm.
5. B5: README migrations ghi 0017 "chưa tồn tại" (chỉ tài liệu).

## 10. Quyết định cần owner phê duyệt

1. Có đặt `statement_timeout` cho `service_role` (hoặc theo RPC) không, giá trị bao nhiêu (migration mới -> cần duyệt).
2. Chấp nhận dense search quét chính xác (HNSW không dùng) cho corpus MVP, hay yêu cầu đường approximate sau này.
3. Có thêm smoke SQL cho 0016 (chỉ test, không đổi migration).
4. Sửa README migrations (dòng 0017) hay giữ nguyên.
5. Môi trường Supabase test nào, project ID nào được dùng cho Controlled Live E2E (chưa xác định, không truy vấn).
6. Giá trị chính thức `REVIEW_AI_TIMEOUT_SECONDS`/`REVIEW_LEASE_SECONDS` (đề xuất 200/600 sau khi đo).

## 11. Kết quả kiểm thử và kiểm tra

- Targeted (18 file: preflight, worker, parent retrieval, real adapter, E2E spawn, runtime config, retrieval safety, performance, retrieval IPC, retrieval boundary, legal ingestion, legal retrieval, resolver, resolver worker, deadlines, trust worker, provenance, child authority; ACL hardened): **502 passed, 3 skipped, 0 failed**, exit code 0, 726 s. 3 skip là test cũ cần snapshot phê duyệt corpus (`test_legal_retrieval.py` dòng 313/383/437), không phải test bảo mật/spawn/provenance/lease.
- Ruff sạch; compileall rc 0; `pip check` sạch; `git diff --check` không lỗi (chỉ cảnh báo LF/CRLF sẵn có).
- **Full suite KHÔNG chạy trong H4** (theo chính sách: thay đổi hẹp). Lần full gần nhất (cuối H3) là 4 failed (3 legacy + 1 đã sửa) / 3137 passed / 20 skipped; trạng thái hiện tại chưa được full-suite xác minh nên **không tuyên bố regression-free toàn bộ**. Nhóm bị ảnh hưởng trực tiếp đã chạy ở trên.

## 12. Checklist Controlled Live E2E (chưa thực hiện)

- [ ] Xác định project ID/hostname Supabase test; kiểm bằng metadata không nhạy cảm.
- [ ] Đối chiếu lịch sử migration; chỉ áp dụng phần thiếu qua quy trình đã duyệt (không chạy lại 0001–0013).
- [ ] Chạy `0015_legal_rag_preflight.sql`, smoke 0014/0015/0017 trên DB local trước.
- [ ] Viết/chạy kiểm tra lexical + exact (0016) trên DB local.
- [ ] Ingest corpus nhỏ với namespace đã duyệt; ghim `LEGAL_RAG_NAMESPACE_ID`; manifest khớp.
- [ ] Đặt: `REAL_LEGAL_RAG_AI_ENABLED=true`, `LEGAL_RAG_RETRIEVAL_ENABLED=true`, `LEGAL_RAG_CORPUS_VERSION` = `REVIEW_CORPUS_VERSION`,
      `GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED=true`, `GEMINI_API_KEY`, `REVIEW_AI_TIMEOUT_SECONDS=200`, `REVIEW_LEASE_SECONDS=600`.
- [ ] Quyết định `statement_timeout`; đo độ trễ dense/lexical/evidence với corpus thật.
- [ ] Một hợp đồng synthetic, một lượt chạy `run_contract_worker.py --allow-real-ai` (một chu kỳ, không `--loop`).
- [ ] Kiểm: trạng thái, số lần đọc theo loại, thời gian download/finish, log không chứa nội dung hợp đồng/secret.
- [ ] Xoá dữ liệu test theo chính sách retention.

Dừng tại checkpoint: chờ owner quyết định trước khi chạy live.
