# Phase III-H4.1: Database safety & Exact-vs-HNSW benchmark preparation

Phạm vi: **chuẩn bị**. Không SQL nào được chạy (không có `psql`/`psycopg` trong môi trường), không apply migration, không
gọi Gemini/Supabase, không bật HNSW. Nhãn: **[CODE]** đọc code/SQL, **[TEST]** test offline (tĩnh hoặc fake),
**[LIVE]** cần DB thật/DB local có pgvector. Mọi SQL/script mới ở mục 3, 5 là **chưa từng được thực thi**.

## 1. Thay đổi an toàn database

| Hạng mục | Kết quả |
|---|---|
| Kiểm lại 0014–0017 | [TEST] không trùng phiên bản, liên tục 0001–0017 (H4); 0016 chỉ thêm vào đối tượng của 0015; 0017 thay hàm của 0014. Không sửa file nào trong 0014–0017. |
| Smoke SQL cho 0016 | Mới: `migrations/tests/0016_legal_rag_lexical_search_smoke.sql` (mục 3). **Chưa chạy.** |
| README migrations | Đã sửa: 0017 "now exists"; bỏ câu "No 0017 file exists yet"; ghi 0016 smoke và proposal. Mốc kiểm số thứ tự cũ được ghi là lịch sử. |
| Thiết kế `statement_timeout` | Bản đề xuất `migrations/drafts/0018_legal_rag_read_statement_timeout_PROPOSAL.sql` + probe `drafts/tests/0018_statement_timeout_probe.sql`. **Không** nằm trong chuỗi migration, **không** apply. |

## 2. Thiết kế `statement_timeout`

**Phạm vi:** chỉ ba RPC đọc (`legal_rag_search`, `legal_rag_lexical_search`, `legal_rag_exact_lookup`) bằng
`ALTER FUNCTION ... SET statement_timeout='8s'`; không `ALTER ROLE`, không `ALTER DATABASE`, không đụng toàn cục
`service_role` (worker và ingestion dùng chung role). 8 s là **giá trị thử nghiệm**, không phải default production.
Evidence loading là đọc bảng qua PostgREST (khóa chính, <= 120 id), **không** thuộc phạm vi này.

**Cảnh báo quan trọng (chưa chứng minh được):** `SET` ở mức hàm có thể **không** re-arm bộ đếm của câu lệnh đang chạy
(bản thân lệnh gọi RPC), vì PostgreSQL arm `statement_timeout` ở đầu mỗi lệnh cấp cao nhất. Tôi không thể khẳng định hay phủ
định điều này chỉ bằng đọc code nên đã thêm **probe** (`pg_sleep(3)` trong hàm `SET statement_timeout='1s'`, rollback) in ra
`EFFECTIVE`/`NOT EFFECTIVE` — phải chạy trên DB local rồi **lặp lại qua đường PostgREST thật** trước khi tin 0018. Nếu không
hiệu lực, các hướng thay thế (cần owner duyệt vì đổi mô hình credential): role đọc riêng có `ALTER ROLE ... SET
statement_timeout` và JWT riêng cho client Legal RAG. [LIVE]

**Tương thích với timeout hiện tại** [TEST] (`test_an_8_second_statement_timeout_needs_the_client_timeouts_to_change_with_it`):

| | Mặc định | Với DB 8 s |
|---|---|---|
| httpx read | 5 s | **client bỏ cuộc trước DB**: truy vấn mồ côi tối đa 3 s, và lần thử thứ 2 có thể chạy đồng thời đuôi lần 1 |
| 1 attempt DB (connect+write+read+pool) | 10 s | phải nâng read lên >= 9 s -> 14 s |
| Retrieval timeout | 10 s | phải >= 14 s và <= phase bound (28.75 s) và < AI timeout (200 s) |
| Tổng DB (`max_total_seconds`) | 30 s | 28.75 s, vẫn vừa |

Kết luận: nếu dùng 8 s thì phải đổi **cùng lúc** `LEGAL_RAG_DB_READ_TIMEOUT_SECONDS=9` và
`LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS=14` (test chứng minh mặc định 10 s bị `LegalRagRetrievalSettings` từ chối với DB read 9 s).
Phương án ít đổi hơn: statement_timeout **<= 5 s** (bằng read timeout) thì không có truy vấn mồ côi, giữ nguyên cấu hình
client. Mã lỗi `57014` đã được repository coi là timeout và thử lại (H4) nên khi DB tự hủy, lần thử lại là hợp lệ, nhưng với
exact scan chậm thì thử lại lần 2 cũng chậm; ngân sách đọc vẫn bị tính cho mỗi lần broker, không phải mỗi lần thử DB.

## 3. Smoke SQL 0016 (đã chuẩn bị, chưa chạy)

Fixture tổng hợp, hai namespace với **cùng văn bản**, một chunk đủ điều kiện và một chunk bị loại mỗi namespace, chạy dưới
`SET LOCAL ROLE service_role`, `ROLLBACK` ở cuối, có kiểm dọn. Phủ:

- Lexical: có kết quả (score > 0), lọc eligibility, cô lập namespace, lọc document/scope, **kết quả rỗng** (không khớp, và truy
  vấn không có term tìm được `'!!! ???'` -> rỗng, không lỗi), input sai (limit 0/41, truy vấn trống/NULL/>1000 ký tự,
  namespace lạ, payload namespace sai model).
- Exact lookup: có kết quả, cô lập namespace, rỗng, input sai (không selector, selector trống, article > 30 ký tự, limit 41,
  namespace lạ).
- Chỉ mục 0016 tồn tại; ACL: không `SECURITY DEFINER`, `anon`/`authenticated`/`public` không có EXECUTE, `service_role` có;
  gọi thật dưới `anon` và `authenticated` phải bị `insufficient_privilege`.

[TEST] một test tĩnh kiểm cấu trúc smoke (rollback, không COMMIT, không định danh project, đủ các ca). **Không** kiểm hành vi
SQL. Hạn chế: không kiểm kế hoạch GIN (phụ thuộc kích thước dữ liệu); chất lượng lexical `simple` cho tiếng Việt chưa đánh giá.

## 4. Kiến trúc Exact vs HNSW hiện tại

Đường dẫn: `embed_query` (Gemini) -> `VectorSearchRequest(approximate=False, limit=POOL_SIZE=40)` -> `RetrievalBroker`
(từ chối `approximate=True`, `RETRIEVAL_REQUEST_INVALID`) -> `legal_rag_search` -> pgvector. [CODE]

| Câu hỏi | Trả lời |
|---|---|
| Vì sao `approximate=False` | Mặc định của schema (`legal_ingestion.py`) và của `HybridRetrievalService` (khóa cứng); SQL ghi lý do: *"exact search cannot lose candidates to ANN filtering"*; `LEGAL_VECTOR_STORAGE.md:83` ghi HNSW "cần benchmark dữ liệu, top-k, recall/latency". Quyết định thiên về đúng đắn, không phải lỗi. [TEST] test mới giữ `approximate is False` cho đường production. |
| Index HNSW hiện có | `legal_rag_embeddings_cosine_hnsw` trên **toàn bảng** (mọi namespace), `vector_cosine_ops`, tham số mặc định (m=16, ef_construction=64). Không có partial index theo namespace. |
| Namespace filtering | Exact: CTE `MATERIALIZED` lọc `namespace_id` + `retrieval_candidate_eligible` (+ document/scope) rồi sắp xếp theo khoảng cách, tie-break `chunk_id` (xác định). HNSW: **lọc sau khi quét index** -> có thể trả < K kết quả hợp lệ nếu namespace chiếm tỉ lệ nhỏ của bảng; `iterative_scan` (pgvector >= 0.8) giảm vấn đề nhưng giới hạn bởi `hnsw.max_scan_tuples`. |
| Phiên bản pgvector | Đường approximate gọi `set_config('hnsw.iterative_scan','strict_order')`; GUC này chỉ có từ pgvector 0.8.0 — nếu thấp hơn, đường approximate **lỗi**. [LIVE] |
| `ef_search` | Không được RPC đặt; dùng mặc định phiên (40). Với `LIMIT p_limit` = 40, `ef_search` < 40 cắt kết quả. Benchmark quét 40/100/200. |
| Ảnh hưởng RRF / provenance | Dense là một nhánh của RRF (`1/(60+rank)`): hạng của nhánh dense đổi khi HNSW bỏ sót hoặc đảo thứ tự -> điểm hợp nhất và thứ tự ứng viên đổi, kéo theo evidence mà AI core chọn. Nhánh approximate **không có tie-break `chunk_id`** nên hạng hòa không xác định, ảnh hưởng tái lập. Provenance/namespace: broker kiểm namespace và ghi metadata do parent chọn; đổi sang HNSW không đổi các kiểm soát đó, nhưng **tính tái lập kết quả** (cùng input -> cùng evidence) yếu đi. |
| Không đổi production | Giữ `approximate=False` và broker từ chối HNSW. Mọi thay đổi cần quyết định owner sau benchmark. |

## 5. Phương pháp benchmark

`backend/scripts/benchmark_legal_rag_ann.py` (chưa chạy; adapter DB `PsycopgDb` **chưa được kiểm thử** vì không có `psycopg`/DB):

- **Cùng điều kiện:** cùng namespace (pin 64 hex, manifest được duyệt), cùng vector truy vấn, cùng Top-K, cùng bộ lọc, cho A
  (`legal_rag_search(..., false)`) và B (`..., true` ở `ef_search` 40/100/200) — gọi đúng RPC production.
- **Đo:** warm-up >= 1 (bỏ), >= 5 lần đo/truy vấn/biến thể; p50/p95 nearest-rank; Recall@K so với exact; số kết quả trả về
  (mean/min) để thấy mất kết quả sau lọc namespace; `EXPLAIN (ANALYZE, BUFFERS)` trên bản SQL trực tiếp tương đương
  (exact MATERIALIZED và HNSW) để xem có dùng index `legal_rag_embeddings_cosine_hnsw` không; quét `iterative_scan` off /
  strict_order / relaxed_order x `ef_search` (chỉ SQL trực tiếp vì RPC ghim strict_order); thống kê corpus (số hàng namespace/
  toàn bảng, độ chọn lọc), phiên bản PostgreSQL và pgvector.
- **Rủi ro bỏ sót evidence:** file truy vấn có thể kèm `expected_ids` (evidence đúng đã biết); báo cáo đếm
  `gold_evidence_lost` và `exact_ids_missed`.
- **Không kết luận giả:** nếu namespace < 1000 hàng -> `INCONCLUSIVE` (exact scan rẻ); < 30 truy vấn -> `INCONCLUSIVE`; nếu
  bất kỳ truy vấn nào mất evidence exact -> `DO NOT ADOPT HNSW as-is`; chỉ khi khớp hoàn toàn mới ghi "khớp", và vẫn là quyết
  định của owner. Hai ngưỡng này là tạm thời.
- **An toàn:** DSN chỉ qua `LEGAL_RAG_BENCHMARK_DSN` (không tham số, không in); phiên chỉ đọc; `--confirm-database` phải
  khớp `current_database()`; host không phải local cần `--confirm-host-label`; từ chối ghi đè báo cáo; báo cáo chỉ có id và
  số, không vector/văn bản; `psycopg` là phụ thuộc tùy chọn, không thêm vào dự án.
- **Cách chạy khi được duyệt:** (1) DB test có namespace đã duyệt và corpus thật; (2) tạo file truy vấn bằng embedding thật (cần
  Gemini, phê duyệt riêng) với >= 30 truy vấn đại diện, tốt nhất kèm `expected_ids`; (3) `pip install "psycopg[binary]"`;
  (4) đặt `LEGAL_RAG_BENCHMARK_DSN`; (5) `python -m scripts.benchmark_legal_rag_ann --namespace-manifest ... --queries ...
  --output report.json --confirm-database <tên>` (kèm `--confirm-host-label` nếu không local).

**Trạng thái: BLOCKED** cho mọi kết luận về tốc độ/recall: chưa có corpus thật, chưa có truy vấn thật, chưa có DB.

## 6. File thay đổi

| File | Loại |
|---|---|
| `backend/migrations/tests/0016_legal_rag_lexical_search_smoke.sql` | mới (smoke, chưa chạy) |
| `backend/migrations/drafts/0018_legal_rag_read_statement_timeout_PROPOSAL.sql` | mới (đề xuất, ngoài chuỗi) |
| `backend/migrations/drafts/tests/0018_statement_timeout_probe.sql` | mới (probe, chưa chạy) |
| `backend/migrations/README.md` | sửa tài liệu |
| `backend/scripts/benchmark_legal_rag_ann.py` | mới |
| `backend/app/tests/test_legal_rag_database_safety.py` | mới (20 test) |
| `docs/backend/AI_INTEGRATION_PHASE3H4_1_DATABASE_HNSW_PREPARATION.md` | mới |

Không đổi: code ứng dụng (`app/`), migration 0014–0017, AI core, `AI_PIPELINE.md`, public schema, `.mcp.json`
(file đó đã là untracked từ trước, không đọc/sửa).

## 7. Kết quả test (targeted)

- `test_legal_rag_database_safety` (20): hợp đồng tĩnh smoke 0016, README, proposal chỉ ba hàm đúng chữ ký và không toàn cục,
  probe rollback, số học timeout, production giữ exact, validation benchmark (cấu hình, file truy vấn, percentile/recall,
  cùng truy vấn/Top-K/warm-up/lần lặp giữa các biến thể, không rò vector/văn bản, các cổng "không kết luận", adapter chỉ đọc
  và không in DSN).
- Chạy cùng nhóm liên quan (database safety, preflight H4, SQL contract provenance, retrieval boundary, legal ingestion):
  **145 passed, 0 failed**, exit code 0, ACL hardened.
- Ruff sạch, compileall rc 0, `pip check` sạch, `git diff --check` không lỗi.
- **Full suite KHÔNG chạy.** Lần full gần nhất (cuối H3): 4 failed (3 legacy + 1 đã sửa) / 3137 passed / 20 skipped. Không tuyên bố
  regression-free toàn bộ. Phase này không đổi code ứng dụng; các thay đổi H4 trước đó cũng chỉ được kiểm bằng targeted.

## 8. Điều kiện tiên quyết trên DB thật

1. Xác định project/hostname DB test (không truy vấn khi chưa rõ); đối chiếu lịch sử migration, không suy đoán.
2. Migration 0015 -> 0016 đã áp dụng (và 0014 -> 0017 cho provenance); `extensions.vector` có mặt; **pgvector >= 0.8.0** nếu
   muốn thử approximate.
3. Chạy `0015_legal_rag_preflight.sql`, smoke 0015 và **smoke 0016** trên DB **local dùng một lần** trước khi lên DB test.
4. Chạy probe `statement_timeout` (local, rồi qua PostgREST).
5. Namespace đã ingest, băm đúng ID đã ghim, corpus đủ lớn để benchmark có ý nghĩa.
6. Quyền: role đọc benchmark chỉ đọc; không dùng service-role key làm DSN nếu có thể.

## 9. Rủi ro và blocker

- B1: smoke 0016 và probe chưa từng được thực thi; có thể có lỗi cú pháp/ngữ nghĩa chỉ lộ ra khi chạy.
- B2: hiệu lực của function-level `statement_timeout` chưa biết (xem mục 2).
- B3: `PsycopgDb` chưa được kiểm thử trên DB; có thể cần chỉnh khi chạy lần đầu.
- B4: không có corpus/truy vấn thật -> không có kết luận hiệu năng.
- R1: exact scan tăng tuyến tính theo kích thước namespace; chưa có số đo.
- R2: nếu sau này dùng HNSW, thứ tự hòa không xác định và có thể trả < K kết quả; ảnh hưởng RRF và tái lập.
- R3: 8 s > read timeout 5 s -> truy vấn mồ côi nếu không đổi cấu hình client.

## 10. Quyết định owner trước H5

1. Giá trị `statement_timeout` thử nghiệm (8 s kèm đổi client timeout, hay <= 5 s giữ nguyên client) và việc có duyệt migration
   0018 sau khi probe đạt hay chọn hướng role đọc riêng.
2. Cho phép chạy smoke 0016 + probe trên DB local dùng một lần (cần PostgreSQL + pgvector local).
3. Cho phép tạo file truy vấn bằng embedding thật (Gemini live) và chỉ định DB test cho benchmark.
4. Ngưỡng tối thiểu (1000 hàng, 30 truy vấn) có phù hợp corpus MVP không.
5. Tiêu chí chấp nhận HNSW (đề xuất: Recall@40 = 1.0 trên tập truy vấn có `expected_ids`, không mất evidence, và lợi ích
   latency đủ lớn để bù mất tính xác định) — hoặc giữ exact vĩnh viễn cho MVP.

Dừng tại checkpoint; không bắt đầu H5.
