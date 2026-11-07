# Phase III-H5-A: Supabase TEST preflight (read-only)

**Trạng thái H5-A (ban đầu): `BLOCKED_PROJECT_IDENTITY`. Cập nhật H5-A.1: danh tính project đã xác minh bằng metadata, nhưng kênh SQL qua MCP KHÔNG chỉ đọc -> `BLOCKED_READ_ONLY_ACCESS` (xem phần cuối tài liệu).** Owner chưa chỉ định project TEST và kênh truy cập chỉ đọc cho nhiệm vụ này, và repository
không đủ bằng chứng để chứng minh một project là TEST/STAGING không có dữ liệu người dùng thật. Theo ràng buộc của phase, **không có
truy cập Cloud nào được thực hiện** (không MCP, không API, không `supabase link`, không đọc `.env`, `.mcp.json` hay biến môi trường).
Phần còn lại là audit offline + chuẩn bị. Nhãn: **VERIFIED_LOCAL** (đã chạy trên stack local dùng một lần), **VERIFIED_CLOUD_READ_ONLY**
(không có mục nào), **BLOCKED**, **NOT_TESTED**.

## 1. Project identity và bằng chứng TEST

| Câu hỏi | Kết quả |
|---|---|
| Owner có chỉ định project TEST trong phase này? | **Không.** Không có project ref/hostname, không có kênh truy cập được chỉ định |
| Project được nhắc trong repo | `fntbymywgrjrdghqmixp.supabase.co`: docs (`PHASE_3_SURVEY_AND_PLAN.md`, `PHASE_3_HYBRID_LITE_EVALUATION.md`, `MULTIPAGE_AI_ENGINE_E2E_REPORT.md`, `migrations/README.md`) gọi là *"owner-approved development project"* của nhánh AI; các script live (`phase3_live.py`, `run_ai_engine_live_mvp.py`, `run_legal_canary.py`) ghim cứng host này làm `EXPECTED_HOST` và từ chối host khác (`supabase_project_configuration_mismatch`); manifest ghi `environment: development` |
| Vì sao vẫn không đủ | Đó là tài liệu lịch sử, không phải xác nhận của owner cho H5-A. Không chứng minh được: (a) project có dữ liệu người dùng thật hay không; (b) có phải project mà backend/app đang dùng như môi trường chính hay không (AGENTS.md chỉ nói "Supabase cloud hiện có phục vụ backend: PostgreSQL, Auth, Storage"); (c) corpus Legal RAG đã ingest (docs ghi 5.548 mục) có cần giữ nguyên không |
| Project cần tránh | `tyfjsqncqgkbqsqqhsyt` chỉ xuất hiện trong test như một host sai phải bị từ chối ("former project", `test_legal_ingestion.py`). Không được dùng |
| Liên kết CLI | `E:\project\safenest-db-local-test\supabase\.temp` **không có `project-ref`** -> chưa `supabase link`; `local_mvp_stack.py` còn từ chối chạy nếu có link |
| Cấu hình trong repo | `backend/.env.example` chỉ có tên biến (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_PRIVATE_BUCKET`), không có giá trị. **Không đọc** file `.env` thật, `.mcp.json`, hay giá trị biến môi trường |
| Công cụ Supabase MCP trong phiên | có sẵn, nhưng dùng chúng đồng nghĩa phải *chọn* một project từ danh sách, điều bị cấm; `WEEK1_STATUS.md` cũng khuyến nghị đăng ký MCP với `project_ref` cụ thể và `read_only=true` |

**Owner cần cung cấp để mở khóa H5-A (Cloud):**
1. Project ref/hostname của project TEST (hoặc xác nhận rõ `fntbymywgrjrdghqmixp`) và xác nhận bằng văn bản: là TEST/STAGING, **không** có người dùng/Storage thật, không phải môi trường production của app.
2. Kênh truy cập chỉ đọc được duyệt: MCP chỉ đọc gắn đúng `project_ref` (`read_only=true`), hoặc một role DB chỉ đọc kèm tên biến môi trường được phép dùng.
3. Có backup/PITR ở gói hiện tại không; có được dùng `pg_dump --schema-only` không.
4. Corpus Legal RAG đã có trong project đó có giữ nguyên không (có tính vào kế hoạch ingestion H5-C).

## 2. Tương thích PostgreSQL / pgvector

| Hạng mục | Local (VERIFIED_LOCAL) | Cloud |
|---|---|---|
| PostgreSQL | 17.11 (`supabase/postgres:17.11.0.011`) | **NOT_TESTED** |
| pgvector | 0.8.2, schema `extensions` | **NOT_TESTED** (cần >= 0.8.0 nếu sau này dùng `iterative_scan`; luồng MVP dùng exact scan) |
| PostgREST | 16.5 | **NOT_TESTED** (phiên bản quyết định việc áp dụng function-level setting, xem mục 6) |
| `embedding` | `vector(768)` | **NOT_TESTED** |

## 3. So sánh lịch sử migration (0001–0018)

Không đọc được lịch sử Cloud (BLOCKED). Bảng dưới là ma trận chuẩn bị: SHA-256 (16 ký tự đầu) của file trong repo, phụ thuộc, trạng thái local và
những gì tài liệu *tuyên bố* (không phải bằng chứng). Trạng thái Cloud **không được suy ra** từ local hay từ tài liệu.

| # | File (sha256) | Phụ thuộc / lưu ý | Local | Cloud |
|---|---|---|---|---|
| 0001 | `5b60bdad…` listing_foundation | nền | VERIFIED_LOCAL | NOT_TESTED |
| 0002 | `8fc272b0…` contract_upload | 0001 | VERIFIED_LOCAL | NOT_TESTED |
| 0003 | `47337a1c…` contract_extractions | 0002 | VERIFIED_LOCAL | NOT_TESTED |
| 0004 | `48b28d8b…` account_listing_api | 0002 | VERIFIED_LOCAL | NOT_TESTED |
| 0005 | `cb4e3e7f…` contract_review_lifecycle | 0003, 0004 | VERIFIED_LOCAL | NOT_TESTED |
| 0006–0013 | `3a7068d2…` … `ec92f088…` | tuần tự (0010: dừng/drain worker v1 trước khi áp dụng) | VERIFIED_LOCAL | NOT_TESTED |
| 0014 | `270cde4c…` review_provenance | sau 0013; **drain mọi worker review** | VERIFIED_LOCAL | NOT_TESTED |
| 0015 | `19096834…` legal_rag_storage | cần extension `vector`; độc lập 0004–0014; README: "đã áp dụng lên project dev" (**chưa kiểm chứng**) | VERIFIED_LOCAL | NOT_TESTED |
| 0016 | `cba5dc6a…` legal_rag_lexical_search | sau 0015 | VERIFIED_LOCAL (+ smoke 0016) | NOT_TESTED |
| 0017 | `1001ae7b…` provenance_gemini_identity | sau 0014; drain worker; file ghi "NOT applied to any shared database" | VERIFIED_LOCAL | NOT_TESTED |
| 0018 | `b3c256f0…` read_statement_timeout | sau 0015, 0016; chỉ ALTER FUNCTION; có rollback | VERIFIED_LOCAL (áp dụng, rollback, áp dụng lại; HTTP) | NOT_TESTED |

Phân loại khi đọc được lịch sử Cloud: *Already applied* (có trong lịch sử **và** dấu vân tay hàm khớp), *Missing*, *Divergent* (có nhưng
khác dấu vân tay/thứ tự), *Unknown* (không đủ bằng chứng). **Không** coi migration là đã áp dụng chỉ vì thấy bảng/RPC.

Rủi ro drift đã biết: 0015/0016 trước đây có tên `0004_legal_rag_storage`/`0005_legal_rag_lexical_search` (đổi tên trong Git, byte giữ nguyên:
SHA 0015 `190968…`, 0016 `cba5dc…` khớp README). Nếu lịch sử Cloud ghi tên cũ, bảng `supabase_migrations` sẽ **không khớp tên** dù schema đúng, và số 0004/0005
va chạm với migration backend. Chỉ báo cáo, đề xuất xử lý; **không** chạy `migration repair`.

Dấu vân tay để phát hiện drift không cần đọc lịch sử (đo trên local, `md5(prosrc)`, chạy bằng `h5a_cloud_readonly_preflight.sql`):

| Hàm | md5(prosrc) |
|---|---|
| legal_rag_search | `aebd6bc3029802698c5b38a120ae122d` |
| legal_rag_lexical_search | `bff9968b4c8f5cacfc3b52b231e6862f` |
| legal_rag_exact_lookup | `b54302aec374739894c947161acc3dce` |
| legal_rag_storage_info | `9ef1fe09828359de377f3c0d109cfb69` |
| legal_rag_begin_run / stage_batch / record_progress / complete_item / finish_run / assert_lease | `d514e572…` / `9498968c…` / `4a6e452c…` / `0416def0…` / `388c63e2…` / `0868fff3…` |
| record_review_component_event (0017) | `51f03fda8b90df3b2ee731af9e4595c7` |
| claim_review_job_v2 / finish_review_job / review_execution_is_current | `62672cbe…` / `38e743af…` / `0fd354ef…` |

## 4. Sẵn sàng schema / RPC / index (VERIFIED_LOCAL; Cloud NOT_TESTED)

- 7 bảng `legal_rag_*` (namespaces, documents, contexts, chunks, embeddings, ingestion_runs, ingestion_items), RLS bật, `embedding vector(768)`.
- Index: `legal_rag_embeddings_cosine_hnsw` (HNSW cosine, **không được dùng bởi luồng MVP**), `legal_rag_chunks_source_fts_idx` (GIN), `legal_rag_chunks_exact_idx`,
  `legal_rag_documents_number_idx`, `legal_rag_chunks_filter_idx`, `legal_rag_chunks_parent_idx`, `legal_rag_items_chunk_idx`, `legal_rag_runs_namespace_idx`.
- RPC đọc: `legal_rag_search(text,jsonb,double precision[],integer,text,text,boolean)`, `legal_rag_lexical_search(text,jsonb,text,integer,text,text)`,
  `legal_rag_exact_lookup(text,jsonb,text,text,text,text,integer)`; đều `SECURITY INVOKER`, `search_path=""`.
- Khả năng nhìn thấy RPC qua PostgREST (schema cache): **NOT_TESTED** trên Cloud (không gọi API). Kiểm bằng gói chỉ đọc + một lệnh gọi RPC với namespace không tồn tại (kỳ vọng lỗi `P0001`, không trả dữ liệu) ở H5-B.

## 5. Đánh giá RLS / ACL (VERIFIED_LOCAL; Cloud NOT_TESTED)

Local: `anon`/`authenticated` không có EXECUTE trên mọi RPC `legal_rag_*` và không SELECT bảng; `service_role` có; HTTP: `anon` 401, `authenticated` 403 (42501), `service_role` 200.
Cloud: cần chạy mục 6 và 8 của gói chỉ đọc. Không thử bypass RLS, không đọc dữ liệu thật.

## 6. Cấu hình statement timeout

| Lớp | Local | Cloud |
|---|---|---|
| `authenticator` | `statement_timeout=8s`, `lock_timeout=8s` | **NOT_TESTED** (gói chỉ đọc mục 3) |
| `anon` / `authenticated` / `service_role` | 3 s / 8 s / không đặt (kế thừa 8 s qua authenticator) | **NOT_TESTED** |
| Ba RPC đọc | sau 0018: `search_path` + `statement_timeout=3s`; trước 0018: chỉ `search_path` | **NOT_TESTED**; 0018 **chưa áp dụng** và sẽ không được áp dụng ở H5-A |
| Cơ chế hiệu lực | PostgREST 16.5 đặt cài đặt hàm trong câu lệnh prelude -> hủy RPC ở 3,0 s, SQLSTATE 57014 (H4.4, HTTP) | cần PostgREST Cloud hỗ trợ giống vậy: **NOT_TESTED** |
| Đối chiếu client | read timeout 5 s, retrieval timeout 10 s, `max_attempts=2`: 3 s < 5 s, 2 x 3 s = 6 s < 10 s | giữ nguyên |

Không dùng `pg_sleep` hay truy vấn gây timeout có chủ đích trên Cloud trong H5-A.

## 7. Kế hoạch triển khai H5-B (chỉ lập kế hoạch, không thực thi)

**Điều kiện vào:** các mục owner ở mục 1 đã đủ; owner duyệt bằng văn bản kế hoạch này.

1. **Xác minh danh tính (đầu tiên).** Chạy lại mục 1 của gói chỉ đọc: tên DB, host/ref khớp, ước lượng hàng của `auth.users`/`storage.objects`/bảng nghiệp vụ. Nếu có dấu hiệu dữ liệu thật -> **STOP**.
2. **Chụp trạng thái trước.** Chạy toàn bộ `h5a_cloud_readonly_preflight.sql` (chỉ đọc, `BEGIN READ ONLY`, timeout 5 s), lưu kết quả; sao lưu: PITR/snapshot nếu có, nếu không `pg_dump --schema-only` qua kênh được duyệt (không dump dữ liệu).
3. **Phân loại migration** theo mục 3 (Already applied / Missing / Divergent / Unknown). Chỉ **Missing** được áp dụng; **Divergent/Unknown** -> dừng và hỏi owner.
4. **Áp dụng theo thứ tự**, mỗi file một giao dịch, dừng khi có lỗi đầu tiên (ghi SQLSTATE, không retry mù): thứ tự `0001…0013`, rồi `0014` (drain worker), `0015`, `0016`, `0017` (sau 0014, drain worker), `0018`. Không `db reset`, không `migration repair`, không `db push` tự động nếu chưa `link` được duyệt.
5. **Sau mỗi migration:** chạy lại phần liên quan của gói chỉ đọc (dấu vân tay hàm phải `MATCH`); với 0018 chạy thêm `tests/0018_legal_rag_read_statement_timeout_smoke.sql` (chỉ đọc). Các smoke ghi (0015/0016) tạo dữ liệu synthetic rồi `ROLLBACK`: chỉ chạy nếu owner đồng ý riêng.
6. **Kiểm tra PostgREST nhận cấu hình mới:** sau 0018, gọi RPC bằng HTTP và đối chiếu thời điểm hủy (xem bước 8). Nếu PostgREST không thấy setting mới, `NOTIFY pgrst, 'reload schema'` (cần duyệt); local đã tự reload nhờ event trigger DDL, Cloud chưa kiểm.
7. **Rollback riêng cho 0018:** `rollbacks/0018_legal_rag_read_statement_timeout_rollback.sql` (chỉ `RESET statement_timeout`, đã kiểm trên local: catalog trở lại giống hệt). **Không có rollback** cho 0014–0017 (chỉ tiến); hoàn tác 0015/0016 là thao tác xóa bảng -> cần kế hoạch và phê duyệt riêng, không nằm trong H5-B.
8. **Kiểm timeout 3 s trên corpus thật** (chỉ sau khi có corpus ở H5-C, và có Gemini được duyệt cho embedding truy vấn):
   - Phương án A (ưu tiên, không gây rủi ro): đo độ trễ tự nhiên p50/p95 của ba RPC với >= 30 truy vấn đại diện; kỳ vọng p95 << 3 s, không có 57014.
   - Phương án B (chủ động, chỉ khi owner đồng ý và project không có người dùng): giữ khóa bảng có giới hạn như `h44_real_rpc_timeout_verification.py` để thấy hủy ở ~3 s; cần mở rộng guard của script (hiện chỉ loopback) và chỉ trên TEST.
9. **Smoke sau triển khai:** gói chỉ đọc sạch; `legal_rag_storage_info` (HTTP, `service_role`) trả `dimensions 768`; RPC với namespace không tồn tại trả lỗi, không trả dữ liệu; `anon`/`authenticated` bị 401/403.

**Điều kiện STOP (bất kỳ điều nào):** không khớp danh tính/ref; có dữ liệu người dùng/Storage thật; pgvector < 0.8.0 (nếu cần) hoặc không có `vector`; PostgreSQL major khác kỳ vọng; migration `Divergent`/`Unknown`; dấu vân tay hàm `DIVERGENT`;
`anon`/`authenticated` có EXECUTE hoặc SELECT trên `legal_rag_*`; một giao dịch migration lỗi; worker review còn chạy khi áp dụng 0014/0017; có pre-request hook không rõ nguồn; quota/chi phí vượt ngưỡng đã duyệt.

**Phê duyệt bắt buộc của owner:** (1) danh tính + kênh truy cập chỉ đọc; (2) kế hoạch backup; (3) áp dụng từng nhóm migration thiếu (đặc biệt 0014/0017 cần drain worker); (4) áp dụng 0018 và ngưỡng 3 s; (5) chạy smoke ghi nếu muốn; (6) phương án A/B ở bước 8; (7) việc xử lý drift lịch sử nếu có.

## 8. Rủi ro và blocker

| Mã | Mô tả |
|---|---|
| B1 | `BLOCKED_PROJECT_IDENTITY`: chưa có project TEST được owner chỉ định |
| B2 | Chưa có kênh truy cập chỉ đọc được duyệt; chưa đọc được lịch sử migration, schema, ACL, timeout trên Cloud |
| R1 | Project `fntbymywgrjrdghqmixp` được ghi là "development" nhưng có thể chứa corpus đã ingest và dữ liệu backend; không được coi là TEST rỗng |
| R2 | Drift lịch sử do đổi tên 0004/0005 -> 0015/0016 |
| R3 | 0014 và 0017 yêu cầu drain worker; chưa có thông tin worker nào đang chạy |
| R4 | Function-level timeout phụ thuộc phiên bản PostgREST của Cloud; mặc định 8 s của authenticator trên Cloud chưa xác nhận |
| R5 | Không có rollback cho 0014–0017 |
| R6 | Script xác minh hiện chỉ chạy với loopback (cố ý); dùng cho Cloud cần thay đổi có duyệt |
| R7 | Kết quả "14/14 MATCH" của gói chỉ đọc chỉ chứng minh gói đúng trên local, không chứng minh gì về Cloud |

## 9. Kết quả kiểm thử

| Nội dung | Hình thức | Kết quả |
|---|---|---|
| Gói chỉ đọc `h5a_cloud_readonly_preflight.sql` trên **DB local** | `psql -v ON_ERROR_STOP=1 -f` (container local `supabase_db_*`) | exit 0, 0,31 s, 14/14 hàm `MATCH`, `ROLLBACK` |
| Test tĩnh gói chỉ đọc (read-only, không ghi/DDL/probe/benchmark, chỉ metadata, 14 dấu vân tay hợp lệ, cảnh báo owner) | pytest, ACL hardened | 5 test |
| Cùng nhóm với `test_migration_0018_statement_timeout`, `test_legal_rag_database_safety` | pytest | **37 passed**, exit 0, 1,4 s |
| Ruff | `ruff check app scripts` | sạch |

Không chạy full pytest, HNSW benchmark, Gemini, worker, hay bất kỳ truy cập Cloud. Không tuyên bố regression-free toàn bộ.
Container local (db) đang chạy với 0018 đã áp dụng (3 s) như cuối H4.4.

## 10. Khuyến nghị GO / NO-GO

- **NO-GO cho H5-B** cho đến khi owner giải quyết B1 và B2 (mục 1).
- **GO** cho phần offline: gói chỉ đọc đã được kiểm trên local, ma trận migration, dấu vân tay hàm và kế hoạch H5-B đã sẵn sàng; owner chỉ cần chỉ định project/kênh và duyệt kế hoạch.
- Không có thay đổi nào trên Cloud.

Dừng tại checkpoint; chờ owner chỉ định project TEST và phê duyệt H5-B. Chưa bắt đầu H5-B/H5-C.


---

# Phase III-H5-A.1 — DevelopmentRAG Cloud Verification

**Kết quả: danh tính project PASS (metadata); truy cập SQL chỉ đọc `BLOCKED_READ_ONLY_ACCESS`. Dừng trước mọi truy vấn catalog/corpus.**
Tổng số lời gọi Cloud: **2**, đều chỉ đọc và không chạm bảng nào: `get_project` (metadata) và một `SELECT` đơn lẻ về thuộc tính phiên. Không ghi, không migration, không `pg_sleep`, không khóa.

## A1. Công cụ MCP và quyền thực tế

- MCP `plugin:supabase:supabase` là loại **cấp tài khoản**: mọi công cụ đều bắt buộc tham số `project_id` rõ ràng (tôi chỉ truyền `fntbymywgrjrdghqmixp`; không gọi `list_projects`, không chọn project khác). Mô tả công cụ **không** có tham số hay cam kết `read_only`; `execute_sql` chỉ nói "destructive statements may require the user to confirm".
- Công cụ ghi/đổi cấu hình có trong bộ (apply_migration, create/merge/reset/rebase/delete_branch, deploy_edge_function, create_edge_function_secret, pause/restore_project, ...): **không dùng**.
- Không đọc `.mcp.json` hay chỉnh cấu hình MCP.

## A2. Danh tính project — VERIFIED (metadata)

| Trường (từ `get_project`) | Giá trị | Đối chiếu |
|---|---|---|
| id / ref | `fntbymywgrjrdghqmixp` | khớp project owner chỉ định và tài liệu repo |
| name | `DevelopmentRAG` | khớp |
| database host | `db.fntbymywgrjrdghqmixp.supabase.co` | khớp `fntbymywgrjrdghqmixp.supabase.co` |
| region / status | `ap-southeast-1` / `ACTIVE_HEALTHY` | -- |
| PostgreSQL | engine 17, image `17.11.0.003` (local: `17.11.0.011`; cùng PostgreSQL 17, khác bản build image nền tảng) | pgvector Cloud: **NOT_TESTED** |
| created | 2026-10-30 | -- |

Owner đã xác nhận (chưa được tôi kiểm chứng độc lập): môi trường phát triển/tích hợp, không có Auth user hay Storage cần giữ, 5.548 bản ghi `legal_rag_embeddings` cần bảo toàn. Nhãn **PRODUCTION** của nhánh `main` trên dashboard không được coi là bằng chứng "dùng một lần", nên project được đối xử như môi trường **được bảo vệ**.

## A3. Cổng truy cập chỉ đọc — FAIL -> `BLOCKED_READ_ONLY_ACCESS`

Lệnh thăm dò duy nhất (xem `drafts/tests/h5a1_readonly_access_gate_probe.sql`, không đụng bảng) trả:

| Thuộc tính phiên | Giá trị |
|---|---|
| `current_user` / `session_user` | `postgres` / `postgres` |
| `transaction_read_only` / `default_transaction_read_only` | **`off`** / **`off`** |
| siêu người dùng / có quyền tạo DB hoặc role | không / **có** |

Kênh MCP đang chạy bằng role **`postgres` có quyền ghi và DDL**, không phải role chỉ đọc. Theo yêu cầu của owner (không giả định read-only; không chuyển sang `postgres` có quyền ghi thay thế; dừng nếu không có giới hạn read-only đáng tin cậy), tôi **dừng ở đây**. Tôi không dựa vào việc tự bọc `BEGIN READ ONLY` mỗi lần gọi vì đó là kỷ luật của chính tôi chứ không phải giới hạn của kênh, và hành vi tách câu lệnh của công cụ chưa được kiểm chứng.

Do đó **không** chạy: gói `h5a_cloud_readonly_preflight.sql`, kiểm kê corpus, đối chiếu lịch sử migration/dấu vân tay hàm, kiểm timeout/ACL/RLS trên Cloud. Tất cả: **BLOCKED** (không phải PASS, không phải DIVERGENT).

### Owner cần làm để mở khóa (chính xác)

1. **Đăng ký lại MCP ở chế độ chỉ đọc gắn đúng project** (owner thực hiện, tôi không sửa cấu hình MCP): URL dạng `https://mcp.supabase.com/mcp?project_ref=fntbymywgrjrdghqmixp&read_only=true` (đúng như `docs/backend/WEEK1_STATUS.md` đã khuyến nghị), rồi `/mcp reconnect`. Chế độ này làm công cụ chạy bằng role chỉ đọc của nền tảng và ẩn các công cụ ghi.
2. **Tiêu chí PASS của cổng:** chạy lại đúng một `SELECT` của `h5a1_readonly_access_gate_probe.sql`; yêu cầu `role_used` là role chỉ đọc (với chế độ chỉ đọc của Supabase là `supabase_read_only_user`) **và** `transaction_read_only = on`. Nếu vẫn là `postgres` / `off` thì vẫn BLOCKED.
3. **Lưu ý về RLS:** các bảng `legal_rag_*` bật RLS và không có policy cho `anon`/`authenticated`. Một role chỉ đọc *không* bypass RLS sẽ thấy **0 hàng** và làm số kiểm kê sai (5.548 sẽ hiện thành 0). Role chỉ đọc của nền tảng được thiết kế để đọc được dữ liệu; nếu owner dùng role tự tạo thì phải có `BYPASSRLS` (không tạo được từ role `postgres` của Cloud). Khi chạy phải đối chiếu `estimated_rows` và `count(*)` với 5.548 và nghi ngờ nếu ra 0.
4. Phương án không dùng MCP: owner gửi bản xuất kết quả của gói chỉ đọc (chạy trong SQL Editor ở chế độ chỉ đọc) để tôi phân tích; không cần chia sẻ khóa.

(Điểm 1 và 3 là hiểu biết của tôi về hành vi của Supabase MCP và role chỉ đọc; tôi chưa kiểm chứng chúng trong phiên này.)

## A4. Những gì vẫn chưa biết (BLOCKED / NOT_TESTED)

Phiên bản pgvector; extension; 7 bảng `legal_rag_*`; chỉ mục HNSW/GIN; chữ ký và dấu vân tay 14 hàm; `proconfig` và `statement_timeout` (0018 đã áp dụng hay chưa); ACL/RLS; lịch sử migration (`supabase_migrations`), drift do đổi tên 0004/0005 -> 0015/0016; kiểm kê corpus (chunks, documents, namespaces, trạng thái ingestion run, run còn dang dở); đối chiếu con số 5.548. Không có mục nào được suy từ kết quả local.

## A5. Kế hoạch H5-B có điều kiện (chưa thực thi; sẽ chốt sau khi chạy được gói chỉ đọc)

Nguyên tắc: **bảo toàn corpus 5.548 embedding; không ingest lại; chỉ thêm, không tạo lại.**

1. **Cổng vào:** A3 PASS; gói chỉ đọc chạy xong; owner duyệt bản phân loại migration.
2. **Sao lưu bắt buộc trước bất kỳ DDL:** (a) xác nhận bản sao lưu/PITR của gói hiện tại; (b) bản xuất dữ liệu `legal_rag_*` (quy mô ước tính nhỏ: 5.548 vector x 768 chiều, vài chục MB) và `pg_dump --schema-only` của `public` qua kênh được duyệt, lưu ngoài repo; (c) lưu kết quả gói chỉ đọc "trước" làm đường cơ sở và tổng kiểm các bảng corpus (đếm + băm theo `namespace_id`).
3. **Quy tắc chọn việc theo trạng thái (không giả định):**
   - Nếu 0015 đã tồn tại và dấu vân tay hàm `MATCH`: **không** chạy lại 0015/0016 (không `CREATE TABLE`); chỉ ghi nhận drift tên lịch sử; không `repair` khi chưa duyệt.
   - Nếu 0016 thiếu: áp dụng 0016 (chỉ thêm index và hàm, không đụng dữ liệu).
   - Nếu 0014/0017 thiếu: dừng mọi review worker (owner xác nhận không có worker/user), áp dụng 0014 rồi 0017; kiểm hàm `record_review_component_event` khớp `51f03fda…`.
   - 0018 (nếu thiếu hoặc `proconfig` khác): áp dụng sau 0015 và 0016; kiểm bằng `tests/0018_..._smoke.sql` (chỉ đọc), rồi thử một RPC không tải lớn.
4. **Kiểm chứng 0018:** (i) smoke chỉ đọc; (ii) gọi ba RPC bằng HTTP với namespace không tồn tại (kỳ vọng lỗi `P0001`, không dữ liệu); (iii) đo độ trễ tự nhiên p50/p95 trên **corpus hiện có** với truy vấn đại diện (cần embedding truy vấn: Gemini cần duyệt riêng) và kiểm không xuất hiện 57014; (iv) **không** khóa bảng hay `pg_sleep` trên corpus thật trừ khi owner duyệt phương án B.
5. **Rollback 0018:** `rollbacks/0018_legal_rag_read_statement_timeout_rollback.sql` (chỉ `RESET statement_timeout`; đã kiểm trên local: catalog trở lại giống hệt). 0014–0017 không có rollback; hoàn tác 0015/0016 sẽ xóa bảng/corpus nên **cấm** nếu chưa có kế hoạch riêng.
6. **Test synthetic không chạm dữ liệu hiện có:** dùng namespace synthetic riêng (id khác mọi namespace thật), `dataset_kind='synthetic'`, tài liệu `H5B-SYNTH`, trong giao dịch `ROLLBACK` hoặc xóa chính xác theo khóa; không truy vấn chéo namespace thật; không `TRUNCATE`/xóa theo điều kiện rộng.
7. **Dừng review worker (nếu áp dụng 0014/0017):** xác nhận không có `ContractWorker` chạy (kể cả local/CI), kiểm `review_jobs`/`review_executions` không có job `running`, dừng claim; chỉ nối lại sau khi dấu vân tay `MATCH`.
8. **Điều kiện STOP:** danh tính/ref/host lệch; kênh không còn chỉ đọc ở bước đọc; bảng corpus giảm hoặc đổi tổng kiểm; phát hiện ingestion run đang chạy; `anon`/`authenticated` có EXECUTE hoặc SELECT trên `legal_rag_*`; dấu vân tay `DIVERGENT` ở hàm Legal RAG; một migration lỗi (ghi SQLSTATE rồi dừng); pgvector < 0.8.0 nếu cần `iterative_scan` (MVP không cần); có pre-request hook lạ.
9. **Cần owner duyệt riêng:** kênh chỉ đọc (A3); kế hoạch sao lưu; từng nhóm migration thiếu; áp dụng 0018 và ngưỡng 3 s; phương án kiểm timeout trên corpus thật; mọi xử lý drift lịch sử; việc dùng Gemini cho embedding truy vấn.
10. **Tiêu chí GO/NO-GO H5-B:** GO khi (1) cổng chỉ đọc PASS, (2) kiểm kê Cloud khớp 5.548 (hoặc owner giải thích chênh lệch), (3) không có ingestion run dở, (4) sao lưu đã xác nhận, (5) phân loại migration không có `Divergent/Unknown` chưa giải quyết, (6) owner duyệt bằng văn bản. NO-GO nếu thiếu bất kỳ điều nào.

## A6. Rủi ro và blocker

| Mã | Mô tả |
|---|---|
| B3 | **`BLOCKED_READ_ONLY_ACCESS`**: kênh MCP hiện chạy bằng `postgres` có quyền ghi, `transaction_read_only=off` |
| R8 | Nhãn PRODUCTION trên `main` và corpus 5.548 embedding: coi là môi trường được bảo vệ, mọi DDL phải qua sao lưu |
| R9 | RLS làm kiểm kê sai nếu dùng role không bypass RLS (xem A3.3) |
| R10 | MCP cấp tài khoản chứa công cụ ghi/xóa/reset; chỉ an toàn nếu owner đăng ký chế độ `read_only=true` |
| R11 | Khác biệt bản build image nền tảng (17.11.0.003 so với local 17.11.0.011) có thể kéo theo khác biệt PostgREST/pgvector; chưa đo |

## A7. Kiểm thử và thay đổi trong H5-A.1

- Thêm `backend/migrations/drafts/tests/h5a1_readonly_access_gate_probe.sql` (một `SELECT` duy nhất, tiêu chí PASS/BLOCKED ghi trong file) và 1 test tĩnh trong `test_h5a_cloud_readonly_preflight.py`.
- Test targeted và Ruff: xem kết quả cuối phase trong phần tóm tắt. Không chạy full pytest, HNSW, Gemini, worker.
- Không thay đổi trên Cloud ngoài hai lời gọi chỉ đọc đã nêu.

## A8. Khuyến nghị

**NO-GO cho H5-B.** Bước kế tiếp thuộc về owner: đăng ký lại MCP chỉ đọc cho `fntbymywgrjrdghqmixp` (A3.1) hoặc cung cấp bản xuất kết quả gói chỉ đọc (A3.4). Sau đó tôi sẽ chạy cổng, rồi gói chỉ đọc và hoàn tất phần đối chiếu migration/corpus. Dừng tại checkpoint.


---

# H5-A.1 — Tiếp tục sau cổng chỉ đọc (2026-11-05, MCP `supabase-readonly`)

**Cổng truy cập: PASS.** `role_used=supabase_read_only_user`, `transaction_read_only=on`, `default_read_only=on`, không superuser, không quyền tạo. Chỉ dùng MCP `supabase-readonly`; chỉ SELECT/catalog + `count(*)` theo namespace; không ghi, không DDL, không Gemini.
Giới hạn danh tính: SQL không cho biết project ref; ref `fntbymywgrjrdghqmixp` dựa vào cấu hình MCP (không đọc `.mcp.json`) và khớp dữ liệu (5.548 embedding) — chưa đối chiếu độc lập bằng `get_project`.

| Hạng mục | Kết quả Cloud (VERIFIED_CLOUD_READ_ONLY) |
|---|---|
| PostgreSQL / pgvector | 17.11 / 0.8.2 (schema `extensions`); `embedding` = `vector(768)` |
| Dữ liệu | `auth.users`=0, `storage.objects/buckets`=0 (ước lượng) |
| Corpus | 1 namespace `57c0396b…`, `dataset_kind=corpus`, `gemini-embedding-2`, 768; chunks=5.548, embeddings=5.548 (**khớp 5.548**); 20 documents, 1.688 contexts, 5.664 items; 3 ingestion run, tất cả `completed` |
| Bảng `legal_rag_*` | 7/7, RLS bật, anon/authenticated không SELECT, service_role SELECT+INSERT |
| Index | đủ 11 index (HNSW cosine, GIN source_fts, exact/filter/parent…) |
| Hàm Legal RAG (12) | 12/12 `MATCH` dấu vân tay, SECURITY INVOKER, `search_path=""`, anon/auth không EXECUTE, service có |
| 0018 | **CHƯA áp dụng**: `proconfig` chỉ có `search_path`, không `statement_timeout=3s` |
| Hàm review (0014/0017) | `claim_review_job_v2`, `finish_review_job`, `record_review_component_event`, `review_execution_is_current` **MISSING**; `public.review_jobs` không tồn tại → migration backend 0001–0014 và 0017 **chưa có** trên Cloud |
| Lịch sử migration | chỉ 2 bản ghi: `20261030125815 0004_legal_rag_storage`, `20261031131206 0005_legal_rag_lexical_search` → xác nhận drift tên (R2); schema khớp 0015/0016 dù tên lịch sử cũ |
| Timeout vai trò | anon 3s, authenticated 8s, authenticator 8s+lock 8s, service_role không đặt (khớp local) |
| Pre-request hook `pgrst.*` | không có |

Kết luận: Cloud là project chỉ chứa Legal RAG (0015+0016 áp dụng, corpus nguyên vẹn), chưa có schema backend. Cần owner quyết định trước H5-B: (a) áp dụng 0001–0014/0017 có nhu cầu không, (b) áp dụng 0018 (an toàn, có rollback), (c) xử lý drift tên lịch sử (không `repair` khi chưa duyệt). Chưa thực hiện H5-B; không thay đổi Cloud.
