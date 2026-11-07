# Phase III-H5-B.1 Stage 0: Kiểm chứng backup và khôi phục thử (local)

**Kết quả: PASS** — backup toàn vẹn, khôi phục thử thành công vào một PostgreSQL local dùng một lần, **26/26 invariants khớp baseline H5-B.0**
(sau khi loại trừ một sai khác do `search_path` của phiên đo, xem mục 6; không phải sai khác dữ liệu).
Không có thao tác nào trên Cloud: không restore lên Cloud, không migration Cloud, không MCP ghi, không Gemini, không worker.
Nhãn: **[BACKUP]** kiểm file backup, **[LOCAL-EXEC]** chạy thật trên DB local mới, **[REPO]** test offline.

## 1. Backup (do owner chạy) — toàn vẹn [BACKUP]

Thư mục `E:\SafeNest-Backups\DevelopmentRAG\pre-H5B1`, project `fntbymywgrjrdghqmixp`, `manifest.created_utc 2026-11-06T00:25:52Z`.

| File | Kích thước | SHA-256 khớp `SHA256SUMS.txt` | Khớp `manifest.json` |
|---|---:|---|---|
| `roles.sql` | 5.900 | có | có |
| `schema.sql` | 50.710 | có | có |
| `data.sql` | 178.230.135 | có | có |
| `manifest.json` | 661 | (không tự liệt kê) `01e9fe60…87f0` | -- |
| `SHA256SUMS.txt` | 228 | (không tự liệt kê) `365ba1c8…40ec` | -- |

- Manifest: `mode=Cloud`, công cụ `supabase/postgres:17.11.0.011`, `baseline_observed=postgres|17.11|on|5548|5548|20|1`, `roles_dump_permitted=true`.
  **Phạm vi:** schema `public` + `supabase_migrations` (schema và dữ liệu) + roles. **Không có** `auth`, `storage`, `vault`, `realtime`, `extensions`, event trigger, cấu hình nền tảng.
- Không có mật khẩu trong `roles.sql` (0 lần xuất hiện từ khóa `password`). Không in nội dung backup trong phase này (chỉ đếm loại câu lệnh).
- **File gốc không bị sửa:** băm lại sau toàn bộ quá trình restore: cả 5 file khớp như trước; thư mục vẫn 5 file. Tôi chỉ `docker cp` bản sao vào container.

Cấu trúc (đếm loại câu lệnh): `schema.sql` có 2 `CREATE SCHEMA` (`public`, `supabase_migrations`), 8 `CREATE TABLE`, 8 `CREATE INDEX`, 11 `CREATE FUNCTION`, 24 `ALTER DEFAULT PRIVILEGES`, 24 `GRANT`, 10 `REVOKE`.
`data.sql` chỉ có 8 khối `COPY` (7 bảng `legal_rag_*` + `supabase_migrations.schema_migrations`), không `INSERT/UPDATE/DELETE/TRUNCATE`.
`roles.sql`: 15 `CREATE ROLE`, 30 `ALTER ROLE`, 22 `GRANT`, 3 `SET`.

## 2. Môi trường khôi phục (mới, riêng) [LOCAL-EXEC]

| Mục | Giá trị |
|---|---|
| Container | `h5b1-restore-db` (id `1f21a0eca948`), nhãn `purpose=h5b1-stage0-restore`, `disposable=true` |
| Image | `public.ecr.aws/supabase/postgres:17.11.0.011` (đã có sẵn; Cloud là `17.11.0.003`) |
| Volume riêng | `h5b1_restore_pgdata` (không dùng chung với bất kỳ volume nào khác) |
| Cổng | `127.0.0.1:54340 -> 5432` (chỉ loopback) |
| Mật khẩu | sinh ngẫu nhiên trong tiến trình, truyền qua biến môi trường tạm, **không lưu, không in**; mọi lệnh dùng `docker exec` qua socket nội bộ |
| Không đụng tới | container `supabase_db_safenest-db-local-test` (vẫn `Up … (healthy)`), các volume `supabase_*` (không xóa/sửa) |

Xác minh đích **trước khi restore**: PostgreSQL 17.11; database `postgres`; schema `public` **rỗng** (0 bảng, 0 hàm, 0 đối tượng `legal_rag_*`); `supabase_migrations` chưa có;
user DB duy nhất `postgres`; các role nền tảng (`anon`, `authenticated`, `service_role`, `supabase_admin`, `supabase_read_only_user`, …) có sẵn; extension `vector` chưa cài.

## 3. Quy trình khôi phục [LOCAL-EXEC]

| Bước | Hành động | Kết quả |
|---|---|---|
| 1 | `CREATE EXTENSION vector WITH SCHEMA extensions` (như Cloud; schema `extensions` không nằm trong backup) | pgvector **0.8.2** (= Cloud) |
| 2 | Sao chép `schema.sql`, `data.sql` vào container; băm trong container | khớp SHA-256 gốc |
| 3 | `DROP SCHEMA public;` (không CASCADE) — schema mặc định của image **rỗng**; cần vì `schema.sql` có `CREATE SCHEMA public;` | thành công |
| 4 | `schema.sql` bằng `supabase_admin`, `ON_ERROR_STOP=0`, stderr được thu lại | exit 0, **0 byte stderr, 0 lỗi** (0,3 s) |
| 5 | `data.sql`, `ON_ERROR_STOP=1` | exit 0, **0 lỗi** (12 s) |
| 6 | `ANALYZE` | -- |

- **`roles.sql` KHÔNG được áp dụng (không một dòng):** `schema.sql` chỉ tham chiếu các role `postgres`, `service_role`, `authenticated`, `anon`, `supabase_admin`, `public` — tất cả đã có trong image; `supabase_realtime_admin` (có trong `roles.sql`, không có local) không được `schema.sql` tham chiếu nên không cần.
- **Lỗi `ALTER DEFAULT PRIVILEGES`:** không phát sinh lỗi nào, nên **không có lỗi nào bị bỏ qua**. Chạy bằng superuser nên cả 24 câu lệnh áp dụng được (`pg_default_acl` = 24 hàng). Tôi đã chuẩn bị quy tắc "chỉ bỏ qua đúng lỗi dự kiến" nhưng không cần dùng.
- Ghi chú: ở lượt chạy này tôi chạy bằng superuser nên không tái hiện việc một role không phải superuser (như `postgres` trên Cloud) có thể bị từ chối ở các câu `ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin`. Đây là khác biệt về cách chạy, không ảnh hưởng đến trạng thái kết quả.

## 4. Kiểm kê corpus (đúng yêu cầu) [LOCAL-EXEC]

| Mục | Mong đợi | Thực tế |
|---|---:|---:|
| namespaces | 1 | **1** (`57c0396b…1cdcfe22`, `gemini-embedding-2`, 768 chiều) |
| documents | 20 | **20** |
| contexts | 1.688 | **1.688** |
| chunks | 5.548 | **5.548** |
| embeddings | 5.548 | **5.548** |
| ingestion items | 5.664 | **5.664** |
| ingestion runs | 3 `completed` | **3, `{completed: 3}`** |
| số chiều | 768 | **768 (bad_dim = 0)** |
| embedding mồ côi / chunk thiếu embedding | 0 / 0 | **0 / 0** |

Kiểm tra bổ sung: 5 phép anti-join cho mọi FK (contexts→documents, chunks→documents, chunks→contexts, embeddings→chunks kèm `input_sha256`, items→runs) đều **0 vi phạm**; 39 ràng buộc đều `convalidated`; 18 index đều `indisvalid`.

## 5. Toàn vẹn vector và truy vấn pgvector [LOCAL-EXEC]

- **Khớp từng bit văn bản với file backup:** `md5(chunk_id:embedding ::text)` sắp theo `chunk_id` — tính độc lập từ khối `COPY` của `data.sql` (Python, stream, chỉ in digest) và từ bảng đã khôi phục: **cùng `39048bf0c9d2730049d2a6efe0c994a8`**, cùng 5.548 hàng, mọi vector 768 chiều.
- Chuẩn vector: min = max = 1,0000 (vector đơn vị); 0 vector chuẩn 0, 0 NaN.
- Khoảng cách cosine (`<=>`): láng giềng gần nhất của một vector có sẵn là **chính nó, hạng 1, khoảng cách 0,000000**; láng giềng khác gần nhất 0,0718; top-5 trả đủ 5 hàng.
- RPC trên bản khôi phục: `legal_rag_search` exact 40 hàng, approximate 40 hàng, giao nhau 40/40 (một truy vấn, không đại diện); `legal_rag_lexical_search` 40 hàng; `legal_rag_exact_lookup(article=1)` 40 hàng; `legal_rag_storage_info` = `{dimensions 768, vector_version 0.8.2, legal-rag-storage-v1}`; namespace lạ bị từ chối (`query namespace or dimension mismatch`).

## 6. So sánh 26 invariants với baseline H5-B.0 [LOCAL-EXEC]

Chạy `h5b0_corpus_invariants_readonly.sql` (nguyên bản, không sửa) bằng `supabase_read_only_user` với `default_transaction_read_only=on`; trả 26 khóa. So sánh bằng `scripts/h5b1_compare_invariants.py`: **26/26 PASS** (27/27 kể cả kiểm khóa lạ).

| Nhóm | Khóa | Kết quả |
|---|---|---|
| Đếm | `ns, docs, ctx, chunks, emb, items, runs, run_status, bad_dim, orphan_emb, chunks_without_emb, namespace_ids` | PASS (khớp chính xác) |
| Dấu vân tay dữ liệu | `emb_key_fp, doc_fp, run_fp` | PASS (khớp đủ 32 ký tự) |
| Schema (đủ 32 ký tự) | `legal_idx_fp, legal_cols_fp, legal_constraints_fp` | PASS |
| Schema (chỉ so **tiền tố 8 ký tự** vì báo cáo H5-B.0 chỉ ghi tiền tố) | `legal_rls_acl_fp, legal_func_fp, legal_other_func_proconfig_fp, role_cfg_fp` | PASS — bằng chứng yếu hơn khớp đủ |
| Cấu hình | `legal_read_rpc_proconfig` (ba hàm chỉ có `search_path=""`), `vector_ext 0.8.2` | PASS |
| Lịch sử migration | 2 bản ghi `20261030125815 0004_legal_rag_storage` (md5 `9770d01c…`), `20261031131206 0005_legal_rag_lexical_search` (`80751e9d…`) | PASS |
| Môi trường | `session` = `supabase_read_only_user`, `read_only=on` | PASS |

**Một sai khác đã xử lý, không che giấu.** Lượt chạy đầu cho **24/26**: `legal_idx_fp` (`c785553e…`) và `legal_constraints_fp` (`6de66e6e…`) khác baseline. Nguyên nhân: script băm `pg_get_indexdef`/`pg_get_constraintdef`,
mà văn bản này phụ thuộc `search_path` của phiên; tôi chạy qua `SET ROLE` trong phiên `supabase_admin` có `extensions` trong `search_path` nên `vector_cosine_ops` và `vector_norm` hiện không có tiền tố.
Kiểm chứng: quét 11 giá trị `search_path`; với `"$user", public` (cũng `public`, `pg_catalog, public`) cả hai dấu vân tay bằng **đúng baseline** (`8e2f1507…`, `da36fe11…`), với `extensions` trong đường dẫn thì ra giá trị lệch.
Role chỉ đọc không có cấu hình `search_path` (cả trong `roles.sql` của Cloud lẫn local), nên phiên đăng nhập thật của nó dùng `"$user", public` — là điều kiện của lượt đo baseline. Lượt chạy chính thức dùng đúng đường dẫn này (`SET search_path TO "$user", public`) và cho 26/26.
**Hệ quả:** script invariants nhạy cảm với `search_path`; mọi lần so sánh sau này (nhất là Stage trên Cloud) phải chạy ở phiên có `search_path` mặc định, hoặc script cần ghim `search_path` (chưa sửa script H5-B.0 vì thuộc phase trước và đã được test ghim).

## 7. Schema, hàm, RLS, ACL, index, ràng buộc [LOCAL-EXEC]

- 7 bảng `legal_rag_*` + `supabase_migrations.schema_migrations` (2 hàng), chủ sở hữu `postgres`; RLS **bật 7/7**, **0 policy**; `anon`/`authenticated` không SELECT, `service_role` có.
- 10 hàm `legal_rag_*`: `SECURITY INVOKER`, `search_path=""`, `anon`/`authenticated` không EXECUTE, `service_role` có; dấu vân tay hàm khớp tiền tố baseline. HNSW (`legal_rag_embeddings_cosine_hnsw`) và GIN (`legal_rag_chunks_source_fts_idx`) tồn tại và hợp lệ. 18 index, 39 ràng buộc.
- 0018 **chưa áp dụng** trên bản khôi phục (ba RPC chỉ có `search_path`), đúng với baseline Cloud.
- **Phát hiện phụ (thông tin, có sẵn trong Cloud):** hàm nền tảng `public.rls_auto_enable()` là `SECURITY DEFINER` (`search_path=pg_catalog`) và `anon`/`authenticated`/`service_role` đều có EXECUTE. Gọi bằng `anon` ngoài event trigger không báo lỗi. Hàm không thuộc Legal RAG và đến từ nền tảng (event trigger `ensure_rls`);
  tôi **chưa đọc thân hàm** nên chưa đánh giá tác động. Đề nghị owner xem lại (quyết định riêng, không nằm trong Stage 0).

## 8. File thay đổi trong repo

| File | Loại |
|---|---|
| `backend/scripts/h5b1_compare_invariants.py` | mới (bộ so sánh 26 khóa với baseline, `--allow-0018` cho Stage 4; JSON offline) |
| `backend/app/tests/test_h5b1_compare_invariants.py` | mới (chấp nhận baseline; từ chối lệch đếm, dấu vân tay, vector_ext, namespace, lịch sử, session, khóa lạ; cờ 0018) |
| `docs/backend/AI_INTEGRATION_PHASE3H5B1_STAGE0_BACKUP_RESTORE.md` | mới |

Không đổi: bất kỳ file backup, `h5b0_corpus_invariants_readonly.sql`, migration, code ứng dụng, AI core, `.mcp.json`.
Artifact ngoài repo (thư mục tạm của job): JSON kết quả invariants, script tính dấu vân tay vector. Không có artifact nào chứa nội dung backup hay mật khẩu.

## 9. Kiểm thử và lệnh

| Nội dung | Kết quả |
|---|---|
| SHA-256 5 file backup (trước và sau restore) | khớp / khớp |
| `schema.sql` restore | exit 0, 0 lỗi, 0,3 s |
| `data.sql` restore | exit 0, 0 lỗi, 12 s |
| Invariants (role chỉ đọc) | 26 khóa, 26/26 PASS (lượt 1: 24/26 do `search_path`, đã giải thích) |
| Vector fingerprint backup vs DB | khớp (`39048bf0…a994a8`) |
| pytest (ACL hardened): `test_h5b1_compare_invariants`, `test_h5b0_migration_readiness`, `test_migration_0018_statement_timeout` | **34 passed**, 0,95 s, exit 0 |
| Ruff / compileall | sạch / rc 0 |

Không chạy full pytest, Gemini, worker, HNSW benchmark. Không tuyên bố regression-free toàn bộ.

## 10. Hạn chế và những gì chưa chứng minh

1. Bản khôi phục được chạy bằng superuser local trên image `17.11.0.011` (Cloud `17.11.0.003`); không chứng minh khả năng khôi phục vào **chính project Cloud**, không thay thế backup nền tảng/PITR (vẫn UNKNOWN).
2. Backup **không** gồm `auth`, `storage`, `vault`, `realtime`, `extensions`, event trigger và cấu hình nền tảng; phục hồi đầy đủ project cần chúng (hiện `auth.users`=0, buckets=0 theo H5-B.0).
3. Bốn dấu vân tay chỉ có tiền tố trong baseline được so sánh bằng 8 ký tự hex (yếu hơn); `legal_idx_fp`/`legal_constraints_fp` phụ thuộc `search_path` (mục 6).
4. Truy vấn pgvector/RPC mới chạy với một vài truy vấn từ vector có sẵn; không phải benchmark, không đo độ trễ.
5. Backup chứa văn bản pháp luật công khai và vector; nằm ngoài repo tại `E:\SafeNest-Backups`. Owner cần giữ quyền truy cập thư mục này hạn chế (chứa toàn bộ corpus; `roles.sql` chứa cấu hình role).

## 11. Trạng thái cuối và bước tiếp theo

- Container `h5b1-restore-db` **đang chạy** (127.0.0.1:54340) với bản khôi phục; volume `h5b1_restore_pgdata`. Dừng: `docker stop h5b1-restore-db`; xóa hẳn (khi owner đồng ý): `docker rm -f h5b1-restore-db` rồi `docker volume rm h5b1_restore_pgdata` — **không** xóa bất kỳ volume nào khác.
- **Stage 0: PASS.** Điều kiện 0.3 (backup + khôi phục thử + invariants) của runbook H5-B.0 được đáp ứng ở mức local. PITR/backup nền tảng vẫn UNKNOWN.
- Có thể dùng bản khôi phục này để diễn tập B.1a (áp dụng 0018 và rollback) trước khi động tới Cloud — **chưa làm**, chờ owner. Dừng tại checkpoint; không bắt đầu B.1a hay B.1b.
