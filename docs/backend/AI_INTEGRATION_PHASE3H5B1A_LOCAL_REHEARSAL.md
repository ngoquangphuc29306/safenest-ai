# Phase III-H5-B.1a: Diễn tập triển khai migration 0018 trên bản restore local

Nhãn: **VERIFIED_LOCAL_SQL** (chạy bằng `psql` trên bản restore), **VERIFIED_LOCAL_HTTP** (qua PostgREST local), **VERIFIED_CLOUD_READ_ONLY** (không có mục nào trong phase này),
**NOT_TESTED_CLOUD**, **BLOCKED**. Kết quả local **không** được dùng để tuyên bố Cloud PASS.

## 1. Tóm tắt điều hành

**Diễn tập PASS (A–I).** Chuỗi APPLY -> VERIFY -> ROLLBACK -> REAPPLY chạy đúng trên bản restore của DevelopmentRAG:

- 0018 áp dụng `exit 0` trong 0,31 s; smoke đạt; **chỉ** `proconfig` của ba RPC đọc đổi (thêm `statement_timeout=3s`); 25/26 invariants và 22/23 khóa catalog **trùng từng ký tự (full hash)** với trước migration.
- Qua HTTP PostgREST local: truy vấn bị chặn bởi khóa **bị hủy ở 3,01–3,03 s với SQLSTATE 57014** (trước 0018 và sau rollback: 8,01–8,03 s); độ trễ tự nhiên p95 <= 256 ms trên corpus thật.
- Rollback đưa catalog và dữ liệu về **trạng thái trước migration giống hệt** (0 khác biệt trên cả hai snapshot, kể cả `proconfig`); áp dụng lại cho kết quả giống lần đầu.
- Corpus 5.548 embedding không đổi; lịch sử migration không đổi (2 bản ghi); không chạy 0015/0016/0001–0014/0017.
- Không truy cập Cloud, không MCP, không Gemini, không worker, không bật HNSW. Cloud vẫn **NOT_TESTED_CLOUD**.

Trạng thái cuối bản restore: **0018 ĐANG ÁP DỤNG (3 s)**; PostgREST và schema/role tạm đã gỡ.

## 2. Danh tính bản restore local (Task A) — PASS

| Kiểm tra | Bằng chứng |
|---|---|
| Git | nhánh `feat/ai-legal-rag-integration`, HEAD `9908543`, 82 mục chưa commit (giữ nguyên) |
| Docker Engine | 29.9.2 |
| Container | `h5b1-restore-db`, `running/healthy`, image `supabase/postgres:17.11.0.011`, nhãn `purpose=h5b1-stage0-restore`, `disposable=true` (docker inspect) |
| Volume | mount duy nhất `h5b1_restore_pgdata -> /var/lib/postgresql/data` |
| Cổng | `127.0.0.1:54340 -> 5432` (chỉ loopback) |
| Catalog | database `postgres`, PostgreSQL 17.11, pgvector 0.8.2, `data_directory=/var/lib/postgresql/data` |
| Dữ liệu | corpus `1/20/1688/5548/5548/5664/3`; namespace `57c0396b…`; `vector_fp = 39048bf0c9d2…` (= Stage 0, khớp file backup); lịch sử migration 2 bản ghi (`…_0004_legal_rag_storage`, `…_0005_legal_rag_lexical_search`) |
| 0018 chưa áp dụng | ba RPC chỉ có `search_path=""` |
| Không có đường tới Cloud | tên biến môi trường container chỉ `POSTGRES_*`/`PGDATA` (không có URL/DSN); `pg_stat_activity` chỉ có phiên socket nội bộ; 0 foreign server, 0 `dblink`/`postgres_fdw`; không dùng MCP, SQL Editor hay CLI Cloud |
| Container bảo vệ | `supabase_db_safenest-db-local-test` không bị đụng (vẫn healthy) |

Không dùng tên container làm bằng chứng duy nhất: đối chiếu mount, cổng, catalog và dấu vân tay dữ liệu.

## 3. Củng cố so sánh invariants (Task B)

**Nguyên nhân** (đã tái hiện ở Stage 0): `legal_idx_fp` và `legal_constraints_fp` băm `pg_get_indexdef`/`pg_get_constraintdef`; khi `extensions` nằm trong `search_path`, `vector_cosine_ops` và `vector_norm` hiện không có tiền tố -> băm khác dù không có thay đổi nào. Với `"$user", public` cả hai bằng đúng baseline.

**Công cụ mới** (không đổi baseline, không đổi SQL gốc):
- `scripts/h5b1_run_snapshot.py`: chạy một file SQL chỉ đọc trong container restore với phiên được **ghim và kiểm**: `SET ROLE supabase_read_only_user`, `SET search_path TO "$user", public`, `default_transaction_read_only=on`, rồi `SHOW search_path`; **từ chối ghi kết quả** nếu server không xác nhận đúng đường dẫn đó. Chỉ chấp nhận container `h5b1-restore-db`.
- `scripts/h5b1_compare_invariants.py`: (a) so với baseline Cloud H5-B.0 với nhãn **`exact`** hay **`PARTIAL MATCH (prefix 8)`**; (b) chế độ `--diff before after [--allow …]` so **toàn bộ giá trị** hai snapshot cùng môi trường.
- `migrations/drafts/tests/h5b1a_catalog_snapshot_readonly.sql`: một `SELECT` jsonb (23 khóa) về catalog + dấu vân tay dữ liệu, chỉ băm (không xuất text hay vector).

**Mức bằng chứng** (phải đọc kèm):

| Loại so sánh | Khóa | Mức |
|---|---|---|
| Baseline Cloud, khớp đủ | 12 đếm/trạng thái, `emb_key_fp`, `doc_fp`, `run_fp`, `legal_idx_fp`, `legal_cols_fp`, `legal_constraints_fp`, `vector_ext`, `legal_read_rpc_proconfig` | **FULL** |
| Baseline Cloud, chỉ tiền tố | `legal_rls_acl_fp`, `legal_func_fp`, `legal_other_func_proconfig_fp`, `role_cfg_fp` (8 hex) và md5 của 2 bản ghi lịch sử (8 hex) | **PARTIAL MATCH** — không phải khớp full-hash |
| Giữa các snapshot local (trước/sau) | toàn bộ 26 khóa + 23 khóa catalog | **FULL** (cùng môi trường, giá trị đầy đủ) |

Hai phiên đo liên tiếp cho kết quả giống nhau (`--diff` = 0 khác biệt) nên công cụ có tính xác định.

## 4. Snapshot trước migration (Task C) — PASS

26 invariants qua runner ghim: **27/27** (26 khóa + kiểm khóa lạ) so với baseline H5-B.0, trong đó 5 là PARTIAL MATCH; `legal_idx_fp = 8e2f1507a4d2…` và `legal_constraints_fp = da36fe113fa6…` khớp **đủ**.
Snapshot catalog trước migration (đã lưu để diff): đối tượng `public` = 7 bảng, 11 hàm, 18 index, 39 ràng buộc, 0 trigger/policy/view; cấu trúc mọi hàm (thân, chữ ký, owner, ACL, SECURITY, volatility), `proconfig` các hàm còn lại, quyền EXECUTE ba RPC (anon/authenticated không; service_role có; `SECURITY INVOKER`), bảng/RLS/ACL, cột, ràng buộc, index (0 không hợp lệ), default ACL (24), tất cả role + membership, event trigger, extension, lịch sử migration, đếm corpus, băm hàng (namespaces/documents/contexts/chunks/runs), `vector_fp`.

## 5. Áp dụng 0018 (Task D) — PASS [VERIFIED_LOCAL_SQL]

- File trong container **trùng SHA-256** với repo (`0018 = b3c256f0…`, rollback `07de1942…`, smoke `cc5dd8d4…`).
- Chạy bằng `psql -U postgres -v ON_ERROR_STOP=1` (chủ sở hữu hàm, như Cloud): `BEGIN … COMMIT`, **exit 0, 0,314 s, không SQLSTATE**; bước tự kiểm trong giao dịch (md5 thân, ACL, SECURITY) không báo lỗi.
- Không chạy 0001–0017 nào; lịch sử migration không đổi (2 bản ghi); corpus không đổi.

## 6. Smoke và so sánh invariants sau migration (Task E) — PASS

- `0018_legal_rag_read_statement_timeout_smoke.sql`: exit 0.
- 26 invariants với `--allow-0018`: **27/27** PASS; **không** có `--allow-0018` thì **đúng một** khóa FAIL (`legal_read_rpc_proconfig`) — cờ hoạt động đúng.
- Diff full-hash trước -> sau: invariants **1 thay đổi được phép** (`legal_read_rpc_proconfig`), **0 bất thường**; catalog **1 được phép, 0 bất thường**. Quyền EXECUTE, SECURITY INVOKER, cấu trúc hàm, RLS, role, default ACL, index, ràng buộc, băm hàng, `vector_fp` đều **trùng**.
- `proconfig` trước: `{search_path=""}`; sau: `{search_path="", statement_timeout=3s}` cho đúng 3 hàm.

## 7. HTTP PostgREST (Task F) — PASS [VERIFIED_LOCAL_HTTP]

**Môi trường:** PostgREST 16.5 (`postgrest:v16.5`) container riêng `h5b1-restore-postgrest`, cổng `127.0.0.1:54341`, kết nối tới **chỉ** `host.docker.internal:54340` (bản restore); đã xác nhận qua HTTP: 5.548 embedding. Secret/mật khẩu sinh ngẫu nhiên, không in. Mật khẩu `authenticator` (NULL trước đó) được đặt tạm và **đặt lại NULL** khi dọn dẹp. Schema tạm `h5b1_tmp` (hai RPC không thuộc Legal RAG: `sleep`, `probe`) đã bị xóa. Không dùng `safenest-db-local-test`.

Truy vấn chậm tạo bằng giữ `ACCESS EXCLUSIVE` có giới hạn trên các bảng của **bản restore** rồi `ROLLBACK` (không dữ liệu nào đổi, 0 khóa còn sót).

| Trạng thái | Search / lexical / exact bị chặn bởi khóa | Repository (khóa, 2 lần thử) | Rò rỉ timeout |
|---|---|---|---|
| Trước 0018 | 8,02 / 8,02 / 8,02 s, 57014 | `DATABASE_RETRY_EXHAUSTED`, 2 lần, **10,06 s** (client bỏ cuộc ở 5 s, truy vấn mồ côi đến 8 s) | luôn `8s` |
| **Sau 0018** | **3,03 / 3,02 / 3,01 s, 57014** | `DATABASE_RETRY_EXHAUSTED`, 2 lần, **6,05 s** | luôn `8s` |
| Sau rollback | 8,03 / 8,02 / 8,02 s, 57014 | 2 lần, 10,05 s | luôn `8s` |
| Áp dụng lại | **3,02 / 3,03 / 3,02 s, 57014** | 2 lần, 6,05 s | luôn `8s` |

- **Độ trễ tự nhiên trên corpus thật** (30 truy vấn mỗi RPC, vector là embedding đã lưu; không gọi Gemini): sau 0018 `search` p50 84 / p95 139 ms; `lexical` p50 136 / p95 245 ms; `exact_lookup` p50 12 / p95 80 ms; max 255 ms; 90/90 HTTP 200, **không có 57014 ở truy vấn thường**. Trước và sau rollback tương đương (p95 <= 256 ms) -> đệm lớn so với 3 s (ngưỡng STOP của H5-B.0 là p95 > 1,5 s).
- **RPC khác không bị giới hạn 3 s:** `h5b1_tmp.sleep(5s)` hoàn tất HTTP 200 sau 5,04 s (cả khi 3 RPC kia bị giữ khóa); `legal_rag_storage_info` 200 trong 9 ms.
- **Không rò rỉ giữa request:** sau các request bị hủy, request kế tiếp luôn thấy `statement_timeout = 8s` (mặc định của `authenticator`).
- **ACL (HTTP):** `anon` 401 và `authenticated` 403 (42501) trên cả ba RPC và trên đọc bảng `legal_rag_chunks`; `service_role` 200.
- **Bảo vệ namespace:** payload namespace sai và namespace không tồn tại -> HTTP 400 `P0001`.
- Lưu ý đo: cancel ở 3 s xảy ra khi RPC **chờ khóa**; đây là mô phỏng truy vấn quá chậm, không phải đo truy vấn chậm tự nhiên.

## 8. Rollback (Task G) — PASS

- `rollbacks/0018_…_rollback.sql` (`RESET statement_timeout` x3, kiểm trong giao dịch) bằng `postgres`, `ON_ERROR_STOP=1`: exit 0, 0,32 s; chạy lần 2 cũng exit 0 (idempotent).
- Diff full-hash **trước migration -> sau rollback: 0 khác biệt** ở cả 26 invariants và 23 khóa catalog (kể cả `proconfig`, `functions_structure_fp`, quyền, role, default ACL, `vector_fp`, băm hàng).
- So với baseline Cloud (không `--allow-0018`): 27/27 PASS. Lịch sử migration vẫn 2 bản ghi. HTTP sau rollback: hủy ở 8 s như ban đầu, ba RPC vẫn chạy bình thường (p95 <= 256 ms).

## 9. Áp dụng lại cuối cùng (Task H) — PASS

0018 áp dụng lại: exit 0 (0,33 s); smoke exit 0; 27/27 với `--allow-0018`; diff full-hash với lần áp dụng đầu: **0 khác biệt**; HTTP: hủy ở 3,02–3,03 s, repository 6,05 s, ba hàm có `statement_timeout=3s`. Không migration nào khác.

**Dọn dẹp:** container PostgREST đã xóa, schema `h5b1_tmp` đã drop, mật khẩu `authenticator` về NULL, 0 khóa, 0 phiên client. Diff cuối so với trước migration: **chỉ** `legal_read_rpc_proconfig` (được phép) khác -> phần còn lại của catalog trở lại **đúng** như ban đầu (kể cả role).

## 10. Kiểm tra bảo mật

`SECURITY INVOKER` và `search_path=""` giữ nguyên; `anon`/`authenticated` không EXECUTE ba RPC và không SELECT bảng Legal RAG (SQL + HTTP); RLS 7/7, 0 policy; role, membership, default ACL không đổi; không dùng MCP hay Cloud; không secret trong log/báo cáo; thư mục backup không bị đụng. Phát hiện cũ vẫn còn (từ Stage 0, có sẵn trên Cloud): hàm nền tảng `rls_auto_enable()` là `SECURITY DEFINER` mà `anon`/`authenticated` có EXECUTE — chưa đánh giá thân hàm, chờ owner.

## 11. Thay đổi file

| File | Loại |
|---|---|
| `backend/scripts/h5b1_run_snapshot.py` | mới (runner ghim phiên, chỉ container restore) |
| `backend/scripts/h5b1_compare_invariants.py` | sửa (nhãn PARTIAL MATCH, chế độ `--diff`) |
| `backend/scripts/h5b1a_local_http_verification.py` | mới (HTTP trên corpus restore; guard) |
| `backend/scripts/h44_real_rpc_timeout_verification.py` | sửa nhỏ (cho phép container `h5b1-restore-db`) |
| `backend/migrations/drafts/tests/h5b1a_catalog_snapshot_readonly.sql` | mới (snapshot chỉ đọc) |
| `backend/app/tests/test_h5b1a_local_rehearsal_tools.py` | mới (8 test) |
| `backend/app/tests/test_h5b1_compare_invariants.py` | sửa (+2 test: nhãn PARTIAL, diff) |
| `docs/backend/AI_INTEGRATION_PHASE3H5B1A_LOCAL_REHEARSAL.md` | mới |

Không đổi: migration 0014–0018 và rollback/smoke của chúng, `h5b0_corpus_invariants_readonly.sql`, code ứng dụng, AI core, `AI_PIPELINE.md`, `.mcp.json`, backup gốc.

## 12. Kiểm thử targeted

| Nội dung | Kết quả |
|---|---|
| pytest (ACL hardened): `test_h5b1_compare_invariants`, `test_h5b1a_local_rehearsal_tools`, `test_migration_0018_statement_timeout`, `test_legal_rag_database_safety`, `test_postgrest_timeout_experiment`, `test_h5b0_migration_readiness`, `test_real_legal_rag_preflight` (phân loại lỗi DB của repository), `test_h5a_cloud_readonly_preflight` | **104 passed**, 20,5 s, exit 0 |
| Ruff / compileall / `pip check` | sạch / rc 0 / sạch |
| Lệnh thực thi (exit, thời gian) | apply 0 (0,31 s) · smoke 0 · rollback 0 (0,32 s) · reapply 0 (0,33 s) · HTTP pre 70,4 s · applied 44,9 s · rolled_back 70,1 s · reapplied ≈ 45 s, đều exit 0 |

Không chạy full pytest, HNSW, Gemini, ContractWorker.

## 13. Còn lại ở Cloud (NOT_TESTED_CLOUD)

1. PostgREST và mặc định `authenticator` (8 s) **của Cloud** có áp dụng cài đặt hàm như PostgREST 16.5 local không; build image Cloud `17.11.0.003` khác local `17.11.0.011`.
2. Bản restore chạy bằng superuser local; chưa chứng minh áp dụng/rollback bằng `postgres` trên Cloud, thời gian khóa thật, hay `ensure_rls`/`pgrst_ddl_watch` phản ứng giống.
3. PITR/backup nền tảng vẫn UNKNOWN (backup logic ngoài chỉ gồm `public` + `supabase_migrations` + roles).
4. Độ trễ p95 đo trên bản restore local, không phải Cloud (mạng, tải, phần cứng khác).
5. Kênh ghi Cloud được duyệt (khác MCP chỉ đọc) và cơ chế ghi lịch sử migration (R-A hay R-B) chưa được chọn.
6. Chưa kiểm tại Cloud: worker/CI nào đang trỏ vào project; `rls_auto_enable()`.

## 14. Khuyến nghị GO / NO-GO cho H5-B.1a trên Cloud

- **Sai khác được phép:** chỉ `legal_read_rpc_proconfig` (thêm `statement_timeout=3s` cho `legal_rag_search`, `legal_rag_lexical_search`, `legal_rag_exact_lookup`).
- **Sai khác bất thường:** không có. (Một lần đầu ở Stage 0 là do `search_path` của phiên đo, đã xử lý bằng runner ghim.)
- **Khả năng rollback:** đã chứng minh trên local (RESET-only, idempotent, catalog về giống hệt); chưa chứng minh trên Cloud.
- **Khuyến nghị:** **CONDITIONAL GO** cho H5-B.1a trên Cloud, chỉ sau khi owner duyệt các điều kiện dưới đây; **chưa triển khai**.

Điều kiện owner phải duyệt trước khi áp dụng 0018 lên Cloud:
1. Kênh ghi riêng (không phải MCP chỉ đọc), người thực hiện, và cam kết không dùng `db push/reset/repair`.
2. Bằng chứng backup đủ dùng: PITR/backup nền tảng (hiện UNKNOWN) và giữ bản backup logic hiện có kèm quy trình khôi phục đã diễn tập.
3. Xác nhận không có worker/CI/process nào đang dùng project; cửa sổ thực hiện.
4. Cơ chế lịch sử migration (R-A sổ ngoài DB, hoặc R-B repair có kế hoạch riêng).
5. Ngưỡng 3 s (p95 local <= 256 ms; Cloud cần đo lại bằng kênh chỉ đọc/HTTP) và việc chấp nhận hiệu lực timeout Cloud chỉ được xác minh bằng độ trễ tự nhiên + cấu hình nếu không duyệt kiểm thử khóa.
6. Quy trình sau áp dụng: chạy lại 26 invariants bằng kênh chỉ đọc (với `search_path` mặc định, `--allow-0018`) và smoke 0018; điều kiện STOP/rollback theo runbook H5-B.0.
7. Quyết định riêng về `rls_auto_enable()` và việc B.1b (backend baseline) — không thuộc B.1a.

Dừng tại checkpoint. Không triển khai Cloud; không bắt đầu H5-B.1b hay H5-C.
