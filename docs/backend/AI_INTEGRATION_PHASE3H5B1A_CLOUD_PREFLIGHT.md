# Phase III-H5-B.1a — Cloud pre-flight cho migration 0018 (READ-ONLY)

Ngày: 2026-11-06 · Nhánh `feat/ai-legal-rag-integration` · HEAD `9908543` (mọi thay đổi vẫn chưa commit) · Dự án DevelopmentRAG `fntbymywgrjrdghqmixp` (PROTECTED).

**Không có DDL/DML/migration/rollback/repair/lock/Gemini/worker nào được chạy trên Cloud.** Kênh duy nhất dùng: MCP `supabase-readonly` (project-scoped). Không dùng `plugin:supabase:supabase`, SQL Editor, `db push`.

Nhãn bằng chứng: `VERIFIED_CLOUD_READ_ONLY` (VCR), `VERIFIED_LOCAL` (VL), `OWNER_CONFIRMATION_REQUIRED` (OCR), `NOT_TESTED` (NT), `BLOCKED` (BL).

## 1. Kết quả theo task

| Task | Kết quả |
|---|---|
| A. Identity & security | **PASS** (một mục OCR: project ref) |
| B. Snapshot baseline | **PASS**, không drift |
| C. Hiệu năng Cloud | **PARTIAL** — chỉ SQL-proxy (VCR); RPC/HTTP **BLOCKED** |
| D. Worker/CI | **PASS cục bộ**; dịch vụ từ xa **OCR** |
| E. Backup | **PASS** (còn dùng được), PITR **UNKNOWN** |
| F. Migration history | Khuyến nghị **R-A** |
| G. Runbook | Đã soạn, **chưa chạy** |
| Security review `rls_auto_enable()` | Xong, rủi ro thấp, tách riêng |

## 2. Task A — danh tính và bảo mật (VCR)

- Role hiệu lực `supabase_read_only_user` (`current_user = session_user`), `transaction_read_only = on`, không superuser/createrole/createdb. `search_path` của phiên = `"$user", public` (đúng pin của baseline). Role này **không** có EXECUTE trên 3 RPC và không thuộc `service_role`.
- PostgreSQL 17.11, pgvector 0.8.2, DB `postgres`.
- Project ref: MCP read-only không có công cụ trả ref. Bằng chứng gián tiếp: namespace_id `57c0396b…1cdcfe22` duy nhất, 5.548 embedding, migration history `0004/0005` đúng Cloud. **Ref `fntbymywgrjrdghqmixp` do cấu hình MCP project-scoped xác định → OCR: owner xác nhận URL MCP có `project_ref=fntbymywgrjrdghqmixp&read_only=true`.**
- 3 RPC (đều `SECURITY INVOKER`, owner `postgres`, `proconfig = {search_path=""}` **duy nhất**, ACL `postgres, service_role`; anon/authenticated/PUBLIC = false):
  - `legal_rag_search(p_namespace_id text, p_namespace jsonb, p_query double precision[], p_limit int, p_document_id text, p_scope_category text, p_approximate boolean)`
  - `legal_rag_lexical_search(text, jsonb, text, int, text, text)`
  - `legal_rag_exact_lookup(text, jsonb, text, text, text, text, int)`
- **0018 chưa được áp dụng** (không có `statement_timeout` trong proconfig). Lịch sử migration không đổi: `20261030125815 0004_legal_rag_storage`, `20261031131206 0005_legal_rag_lexical_search` (md5 = repo 0015/0016; chỉ khác tên file).
- 7 bảng `legal_rag_*` RLS bật, 0 policy; schema public: 11 hàm, 18 index, 39 constraint, 0 trigger, 0 view.
- Cấu hình role: `authenticator` `statement_timeout=8s, lock_timeout=8s`; `authenticated` 8s; `anon` 3s; `service_role` không đặt (kế thừa). Lưu ý `lock_timeout=8s` mới được ghi nhận ở lần này.

## 3. Task B — snapshot baseline và drift (VCR)

- Invariants H5-B.0 (26 key) chạy qua MCP, so bằng `h5b1_compare_invariants`: **27/27 PASS, 5 trong đó là PARTIAL MATCH (prefix 8)** (`legal_rls_acl_fp`, `legal_func_fp`, `legal_other_func_proconfig_fp`, `role_cfg_fp`, md5 migration). Còn lại là **exact**: toàn bộ counts (1/20/1688/5548/5548/5664/3 completed), bad_dim 0, orphan 0, namespace id, `emb_key_fp`, `doc_fp`, `run_fp`, `legal_idx_fp`, `legal_cols_fp`, `legal_constraints_fp`, `vector_ext`.
- Catalog snapshot (`h5b1a_catalog_snapshot_readonly.sql`, chạy qua MCP) so với snapshot **local restore trước 0018** — so **full hash**: giống hệt ở `columns_fp, constraints_fp, indexes_fp, tables_fp, functions_structure_fp, functions_proconfig_except_read_rpcs_fp, extensions, public_counts, invalid_indexes, legal_read_rpc_access, rows_fp (5 bảng), vector_fp`. Nghĩa là **toàn bộ nội dung vector và chunk trên Cloud trùng khớp byte-level với bản restore** của backup.
- Khác biệt duy nhất: `public_schema_acl_fp` (ACL của schema `public` do nền tảng đặt, restore dump không mang theo) — giải thích được, không phải drift corpus.
- **Corpus drift: KHÔNG.** (Không lấy text chunk hay vector thô.)

## 4. Task C — hiệu năng (giới hạn nghiêm ngặt)

- Gọi RPC/HTTP: **BLOCKED**. User read-only không có EXECUTE; kênh HTTP cần token `service_role`, chưa được ủy quyền. Không đọc `.env`. → cần ủy quyền riêng.
- Chỉ đo được **SQL-proxy** bằng `EXPLAIN ANALYZE` (SELECT thuần, LIMIT 40, tuần tự, 1 mẫu mỗi loại; Cloud không có session khác đang hoạt động):

| Proxy | Execution Time | Ghi chú |
|---|---|---|
| Dense (cosine, top 40) | 342 ms | planner dùng **HNSW**, còn RPC thật dùng exact scan (`approximate=false`) → **không tương đương** |
| Lexical (GIN fts, top 40) | 422 ms | |
| Exact lookup (article) | 542 ms | seq scan 5.548 dòng; RPC có thể dùng index khác |

- Mỗi loại **n = 1** nên không có p50/p95. Tất cả < 1,5 s nhưng đây **không phải** latency RPC/HTTP và không chứng minh p95 ≤ 1,5 s. Local restore p95 ≤ 256 ms (VL) → Cloud chậm khoảng 1,5–2× ở các proxy. Với `statement_timeout=3s` biên an toàn có vẻ đủ nhưng **chưa xác nhận** cho exact-scan dense.
- Gate p95 ≤ 1,5 s: **NOT ESTABLISHED** → phải đo HTTP trước *và* sau khi triển khai (xem runbook).

## 5. Task D — worker/CI (kiểm tra cục bộ không chứng minh được dịch vụ từ xa)

- Mã: `ContractWorker` chạy trong tiến trình backend (lifespan FastAPI) — chỉ ghi `review_jobs`, chỉ đọc Legal RAG. Script ghi corpus: `backend/scripts/ingest_legal_embeddings.py` (chạy thủ công, cần cấu hình Supabase, có chế độ dry-run). Không thấy cron/scheduler trong repo.
- CI: `.github/workflows/backend-ci.yml`, `frontend-ci.yml` (push/pull_request); không tham chiếu secret Supabase → CI không nhắm vào DevelopmentRAG.
- Tiến trình local: không có uvicorn/python backend đang chạy. Docker Desktop đang chạy; `supabase_db_safenest-db-local-test` up. **Container `h5b1-restore-db` đang `Exited (255)`** (volume `h5b1_restore_pgdata` còn) — có vẻ Docker/máy khởi động lại; tôi không khởi động lại nó (không cần cho preflight).
- **OCR — checklist owner:**
  1. Backend triển khai ở đâu đó (Render/Fly/VM…) có đang trỏ `SUPABASE_URL` vào DevelopmentRAG không? Nếu có, tạm dừng hoặc xác nhận không có review job.
  2. Không có `ingest_legal_embeddings.py` / `run_legal_canary.py` nào đang chạy trên máy nào.
  3. Supabase dashboard: Edge Functions, pg_cron, Database Webhooks, Realtime/Integrations của dự án — không có job đụng bảng `legal_rag_*`.
  4. Không có người khác đang dùng SQL Editor / branch / pause-restore trên dự án.
  5. Thành viên nhóm AI không chạy ingest/eval với service key này trong cửa sổ triển khai.
  6. Thời điểm triển khai không trùng giờ demo/review.

## 6. Task E — backup

`E:\SafeNest-Backups\DevelopmentRAG\pre-H5B1`: `roles.sql` 5.900 B, `schema.sql` 50.710 B, `data.sql` 178.230.135 B, `manifest.json`, `SHA256SUMS.txt` (VL).
- `sha256sum -c`: **3/3 OK** (tính lại hôm nay). Manifest: Cloud, ref đúng, tạo 2026-11-06 00:25 UTC, phạm vi *public + supabase_migrations + roles*; **không có** auth, storage, vault, realtime, event triggers, cấu hình nền tảng.
- Báo cáo restore Stage 0 thành công (26/26) (VL); hôm nay snapshot Cloud trùng full-hash với bản restore → backup **vẫn đủ** cho corpus hiện tại, **không cần backup mới** nếu pre-snapshot ngay trước khi triển khai vẫn trùng. Nếu bất kỳ hash nào lệch → backup mới bắt buộc.
- Quyền thư mục: file đọc được bởi user hiện tại; **không mã hóa** và cùng ổ với dự án, nên nên sao chép thêm một bản ngoài máy (OCR).
- Free plan: không có PITR đã xác minh → **UNKNOWN**; backup logic này là đường lui duy nhất cho dữ liệu. 0018 chỉ đổi `proconfig` nên rollback bằng SQL là đủ, không cần restore dữ liệu.
- Không sửa backup gốc.

## 7. Task F — theo dõi migration 0018

| | R-A: sổ triển khai ngoài DB | R-B: sửa lịch sử Supabase |
|---|---|---|
| Cơ chế | Tệp ledger trong repo/hồ sơ: số phiên bản, sha256 `b3c256f0e7913f23…`, người duyệt, thời điểm, hash trước/sau | `supabase migration repair` / insert vào `supabase_migrations.schema_migrations` |
| Rủi ro | Không có thay đổi trên DB | Ghi vào bảng lịch sử; lệch tên 0004/0005 ↔ 0015/0016 có thể khiến CLI muốn áp lại 0015/0016 |
| Cần kênh ghi | Không thêm | Có |

**Khuyến nghị R-A.** Cloud dùng version dạng timestamp và tên cũ, nên bản "chuẩn" cần dọn tên trước khi dùng R-B. Cách theo dõi 0018: áp dụng đúng file 0018 (qua kênh ghi được duyệt), **không** chạy lại 0015/0016, ghi vào `docs/backend/` ledger: sha256 của 0018/rollback/smoke, hash catalog trước/sau (chỉ `legal_read_rpc_proconfig` đổi), người duyệt, giờ. Ghi chú: sau khi áp bằng SQL thuần, `schema_migrations` Cloud sẽ **không** có dòng 0018 — chấp nhận và ghi trong ledger; baseline kế tiếp phải coi đó là khác biệt dự kiến.

## 8. Kênh ghi cần owner duyệt (chưa dùng)

1. SQL Editor dashboard (người thật dán đúng file 0018, role `postgres`) — kiểm soát tốt nhất, thủ công.
2. MCP `plugin:supabase:supabase` (`postgres`, có ghi) — chỉ khi owner bật tạm thời, `apply_migration` sẽ **tự ghi lịch sử** với tên/version mới (tác dụng phụ của R-B; cần xem trước).
3. `psql` trực tiếp với chuỗi kết nối `postgres` do owner cung cấp ngoài kênh chat.
Đề xuất: (1) hoặc (3), không (2) vì ghi lịch sử không kiểm soát. Mọi kênh cần bằng chứng role + project trước khi chạy.

## 9. Rà soát `rls_auto_enable()` (VCR) — rủi ro tách riêng

- `SECURITY DEFINER`, owner `postgres`, `proconfig search_path=pg_catalog`, trả `event_trigger`; EXECUTE cho PUBLIC/anon/authenticated/service_role (ACL mặc định của nền tảng).
- Thân hàm: với mỗi `CREATE TABLE/CREATE TABLE AS/SELECT INTO` trong schema `public` thì `ALTER TABLE … ENABLE ROW LEVEL SECURITY` bằng `format('%I.%I')` (đã quote); mọi lỗi chỉ `RAISE LOG`. Gắn event trigger `ensure_rls` (`ddl_command_end`, bật).
- Đánh giá: hàm event-trigger không gọi trực tiếp được ngoài ngữ cảnh trigger (`pg_event_trigger_ddl_commands()` lỗi), không nhận tham số, chỉ bật RLS (thu hẹp quyền), không tạo/xóa bảng → không cho kẻ gọi vô đặc quyền ảnh hưởng RLS/bảng. **Rủi ro thấp, thuộc cấu hình nền tảng Supabase.** Không có khuyến nghị đổi grants trong 0018. Lưu ý vận hành: bảng mới ở `public` sẽ tự bật RLS (không policy) — có lợi cho backend baseline H5-B.1b.
- Không gọi hàm, không đổi grants.

## 10. Runbook triển khai/rollback (KHÔNG CHẠY)

**Điều kiện tiên quyết:** owner phê duyệt bằng văn bản (mục 12), cửa sổ không có worker/CI/người dùng khác (mục 5).

1. **Danh tính:** kênh ghi: `select current_user, current_database(), version()`; xác nhận project ref bằng URL/dashboard; namespace id + 5.548 embedding. STOP nếu sai project/role.
2. **Backup:** `sha256sum -c` 3/3; manifest ref đúng; sao chép ngoài máy. STOP nếu thiếu.
3. **Worker/CI:** owner xác nhận checklist mục 5.
4. **Pre-snapshot:** (read-only MCP) invariants 27/27 + catalog snapshot, lưu JSON; so với file hôm nay: không đổi. STOP nếu lệch (corpus count/hash, history, định nghĩa hàm, ACL).
5. **Pre-HTTP (nếu được duyệt token service_role):** 3 RPC × ≤30 yêu cầu **tuần tự**, đo p50/p95. STOP nếu p95 > 1,5 s.
6. **Áp dụng:** đúng `backend/migrations/0018_legal_rag_read_statement_timeout.sql` (sha256 khớp ledger), một lần, `ON_ERROR_STOP`. Không file khác. STOP nếu lỗi SQL.
7. **Smoke:** `backend/migrations/tests/0018_legal_rag_read_statement_timeout_smoke.sql`. STOP nếu fail.
8. **Post-snapshot (read-only):** invariants + catalog; `diff` full-hash với bước 4: **chỉ** `legal_read_rpc_proconfig` được đổi thành `{search_path="", statement_timeout=3s}` cho đúng 3 RPC. STOP nếu thay đổi khác (RLS/ACL/hàm/history/corpus).
9. **HTTP thật** (cần token được duyệt): RPC bình thường trả 200; p95 sau ≤ 1,5 s; không có 57014 với truy vấn tự nhiên. Không dùng khóa/`pg_sleep` trên Cloud (đã VL ở local: bị hủy ở 3,0 s).
10. **Quyết định rollback:** rollback nếu 57014 xuất hiện ở truy vấn bình thường, p95 > 1,5 s, smoke/diff lệch.
11. **Thực thi rollback** (chỉ khi tiêu chí trên đúng, theo quy trình được duyệt riêng): `backend/migrations/rollbacks/0018_legal_rag_read_statement_timeout_rollback.sql` (idempotent, đã diễn tập local, diff = 0).
12. **Kiểm tra sau rollback:** snapshot trùng bước 4 hoàn toàn.
13. **Ledger (R-A):** ghi kết quả, hash, thời điểm.

**Điều kiện STOP tổng:** sai project; sai role; thiếu backup; lịch sử migration lạ; hàm lệch định nghĩa; lệch count/hash corpus; p95 > 1,5 s; RLS/ACL đổi; lỗi SQL migration; smoke fail; thay đổi catalog ngoài dự kiến.

## 11. Rủi ro còn lại

1. Chưa đo được RPC/HTTP trên Cloud (BL) → p95 chưa xác nhận; proxy SQL cho thấy Cloud chậm hơn local.
2. Dense exact scan trên Cloud chưa đo; nếu gần 3 s, timeout mới có thể gây lỗi thay vì chờ 8 s.
3. Cloud PostgREST/authenticator dùng image `17.11.0.003` khác local `…011` (NT); cơ chế prelude `statement_timeout` chỉ xác nhận ở local.
4. PITR không có/UNKNOWN; backup chưa mã hóa, cùng máy.
5. Kênh ghi chưa chọn; MCP có ghi sẽ tự thêm lịch sử migration.
6. Dịch vụ từ xa chưa xác minh (OCR). `h5b1-restore-db` local đang dừng (không ảnh hưởng Cloud).
7. `schema_migrations` Cloud sẽ không có 0018 (R-A).

## 12. Kết luận

**Corpus drift:** không (27/27 invariants; catalog + vector_fp full-hash trùng restore).
**GO/NO-GO:** **CONDITIONAL GO** cho một phiên triển khai có kiểm soát — *chưa* triển khai. Điều kiện: (a) owner duyệt bằng văn bản; (b) bước đo HTTP trước/sau với token service_role được cấp riêng và p95 ≤ 1,5 s; (c) kênh ghi được chọn (khuyến nghị SQL Editor hoặc `psql`, không dùng `apply_migration`); (d) checklist mục 5 hoàn tất; (e) bản backup sao ngoài máy.

### Checklist phê duyệt của owner
- [ ] Xác nhận MCP read-only trỏ `fntbymywgrjrdghqmixp`.
- [ ] Chọn kênh ghi (mục 8) và R-A.
- [ ] Cấp token đo HTTP riêng (service_role) hoặc chấp nhận bỏ gate HTTP (không khuyến nghị).
- [ ] Hoàn tất checklist worker/CI/dashboard (mục 5).
- [ ] Sao chép backup ngoài máy.
- [ ] Chọn cửa sổ triển khai.
- [ ] Phê duyệt rõ ràng "triển khai 0018" bằng tin nhắn mới.

## 13. Việc đã/không đã làm
Đã: 9 truy vấn read-only qua MCP (identity, invariants, catalog, hàm/ACL, `rls_auto_enable`, quyền, 3 `EXPLAIN ANALYZE`); kiểm tra checksum backup; đọc cấu hình repo/CI. Không đã: sửa file migration 0014–0018, AI core, `AI_PIPELINE.md`, `.mcp.json`, commit/push, đổi nhánh.
