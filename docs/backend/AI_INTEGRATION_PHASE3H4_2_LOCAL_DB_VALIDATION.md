# Phase III-H4.2: Local database validation

Phạm vi: **thực thi trên PostgreSQL local dùng một lần** (Supabase CLI + Docker). Không truy cập Supabase Cloud, không gọi
Gemini, không ingest corpus thật, không xử lý hợp đồng thật, không apply 0018, không đổi cấu hình production. Nhãn:
**PASS / FAIL / BLOCKED**, và **[LOCAL-EXEC]** = đã chạy thật trên DB local, **[TEST]** = test offline, **[LIVE]** = chưa làm
(DB cloud/corpus thật).

## 1. Danh tính môi trường local

| Mục | Giá trị |
|---|---|
| Docker Engine | 29.9.2 (Docker Desktop) |
| Supabase CLI | 3.0.0 |
| `psql` trên máy chủ | **không có**; dùng `psql` bên trong container |
| Dự án | `E:\project\safenest-db-local-test` (`project_id = safenest-db-local-test`), thư mục `supabase/` chỉ có `config.toml`, **không có migration/seed** |
| Container | `supabase_db_safenest-db-local-test`, image `public.ecr.aws/supabase/postgres:17.11.0.011` (image đã có sẵn, không tải thêm) |
| Cách khởi động | `supabase start -x gotrue,realtime,storage-api,imgproxy,kong,mailpit,postgrest,postgres-meta,studio,edge-runtime,logflare,vector,supavisor` (chỉ DB, 14 s). **Không** dùng `supabase db reset`. |
| Kết nối | `docker exec ... psql -U postgres`; cổng DB `54322` map ra host. Không có chuỗi kết nối tới `*.supabase.co` được dùng ở bất kỳ bước nào. |
| Trạng thái ban đầu | DB 11 MB, schema `public` **rỗng**, không có bảng `supabase_migrations.schema_migrations`; chỉ có schema mặc định của Supabase (`auth` 27 bảng, `storage` 12 bảng, ...). CLI in "Starting database from backup..." nên đã kiểm trước khi chạy SQL ghi: không có dữ liệu người dùng. |
| Kết luận danh tính | **LOCAL, disposable** (container cục bộ, public rỗng) -> PASS để chạy SQL. |

Lưu ý bảo mật: container publish `0.0.0.0:54322` với mật khẩu mặc định `postgres` (mặc định của Supabase CLI). Dữ liệu chỉ là
synthetic, nhưng nên `supabase stop` khi không dùng. Tôi chưa dừng container (để owner dùng tiếp).

## 2. Phiên bản và role

PostgreSQL **17.11**; extension `vector` **0.8.2** trong schema `extensions` (cũng có `pgcrypto`, `uuid-ossp`,
`pg_stat_statements`, `supabase_vault`). Role: `service_role` (NOLOGIN, BYPASSRLS), `anon`, `authenticated` (NOLOGIN, không bypass),
`authenticator`, `postgres` (không superuser, BYPASSRLS), `supabase_admin`. [LOCAL-EXEC] **PASS.** pgvector >= 0.8 nên GUC
`hnsw.iterative_scan` có tồn tại (nhánh approximate không lỗi).

## 3. Thực thi migration (PASS)

Áp dụng bằng `psql -v ON_ERROR_STOP=1 -f` dưới role `postgres`, đúng thứ tự, mỗi file một lệnh, chép file vào `/tmp` của container:

`0001 ... 0017`: **17/17 exit code 0**, mỗi file 138–464 ms. Không có lỗi/SQLSTATE nào, không phải sửa migration (0014–0017 nguyên vẹn).

Kiểm catalog sau khi áp dụng [LOCAL-EXEC] **PASS**:

- 7 bảng `legal_rag_*`, tất cả bật RLS; `embedding` là `vector(768)`; storage_info trả `dimensions 768`, `vector_version 0.8.2`.
- Index `legal_rag_embeddings_cosine_hnsw ... USING hnsw (embedding vector_cosine_ops)` tồn tại; 3 index của 0016 tồn tại.
- 3 RPC đọc + `legal_rag_storage_info`: `SECURITY INVOKER`, `search_path=''`; `anon/authenticated/public` **không** có EXECUTE, `service_role` có.
- `anon` không SELECT được `legal_rag_chunks`/`embeddings`; `service_role` có.
- Lịch sử migration: **không có** `supabase_migrations.schema_migrations` vì không dùng CLI để áp dụng (DB local này không ghi nhận phiên bản qua CLI). Không ảnh hưởng gì vì DB dùng một lần; nếu sau này dùng `supabase db` thì CLI sẽ không biết các migration này.
- `0015_legal_rag_preflight.sql` và `0015_legal_rag_smoke.sql` (sẵn có từ trước) cũng chạy **exit 0**.

## 4. Smoke SQL 0016: PASS [LOCAL-EXEC]

`migrations/tests/0016_legal_rag_lexical_search_smoke.sql` chạy lần đầu **exit 0, 175 ms**, không sửa file. Kiểm chứng thực tế: lexical search
(có kết quả, score > 0, lọc eligibility, document/scope), exact lookup, cô lập namespace (hai namespace cùng văn bản), kết quả
rỗng, input sai (limit 0/41, trống/NULL/quá dài, namespace lạ, payload sai model, selector rỗng/quá dài), ACL của
`anon`/`authenticated`, ROLLBACK và dọn dẹp (đếm lại namespace/chunk/embedding = 0/0/0).

Kiểm chứng rằng smoke **có thể fail** (mutation, đều trên DB local):

- Đổi kỳ vọng chunk -> `ERROR: lexical search must return only the eligible chunk...`, exit 3.
- Cấp EXECUTE cho `anon` trong một transaction -> `ERROR: ACL mismatch for legal_rag_lexical_search`; transaction đã rollback, `anon` không còn quyền.

Ghi chú: smoke sinh hai `NOTICE` (`text-search query doesn't contain lexemes`) cho truy vấn `'!!! ???'` — đúng ý đồ (rỗng, không lỗi), không phải lỗi.
Chưa kiểm: kế hoạch GIN trên dữ liệu lớn và chất lượng `simple` cho tiếng Việt.

## 5. Probe `statement_timeout`: function-level KHÔNG hiệu lực [LOCAL-EXEC]

`drafts/tests/0018_statement_timeout_probe.sql` chạy 3 lần: cả 3 in **`NOT EFFECTIVE`** (hàm ngủ đủ 3,00 s, exit 0, không có 57014).

Biến thể đối chứng (mỗi biến thể một phiên psql riêng, sleep 3 s, giới hạn 1 s; `drafts/tests/h42_statement_timeout_variants.sql`):

| Cơ chế | Kết quả |
|---|---|
| V1 hàm plpgsql `SET statement_timeout='1s'`, gọi trong `DO` | **không hủy** (3,1 s) |
| V2 như V1 nhưng `SELECT` cấp cao nhất | **không hủy** |
| V3 hàm tự gọi `set_config('statement_timeout','1s',true)` rồi ngủ | **không hủy** |
| V6 hàm `language sql` có `SET statement_timeout` | **không hủy** |
| V4 `SET LOCAL statement_timeout` ở lệnh trước, rồi `pg_sleep(3)` | **hủy, SQLSTATE 57014** (1,1 s) |
| V5 `set_config()` ở một lệnh, `pg_sleep(3)` ở lệnh kế | **hủy, SQLSTATE 57014** (1,1 s) |

Kết luận: `statement_timeout` chỉ có hiệu lực khi được đặt **trước** lệnh cần giới hạn (bộ đếm được arm ở đầu mỗi lệnh cấp cao nhất).
**KHÔNG apply migration 0018**; bản đề xuất đã được đánh dấu "DO NOT APPLY" kèm kết quả. Một RPC gọi qua PostgREST là một lệnh cấp
cao nhất nên cơ chế `ALTER FUNCTION ... SET` sẽ không bảo vệ nó (suy ra từ V2; chưa chạy qua PostgREST thật vì không khởi động container PostgREST).

> **CORRECTION (Phase III-H4.3).** Câu "Một RPC gọi qua PostgREST ... function-level SET sẽ không bảo vệ nó (suy ra từ V2)" bên dưới là suy luận SAI.
> Kiểm chứng qua HTTP thật trên PostgREST local: `SET statement_timeout` ở mức hàm **có** hủy RPC (hàm synthetic bị hủy ở 1,02 s, 57014),
> vì PostgREST đưa cài đặt của hàm vào câu lệnh prelude của mỗi request. Kết quả psql (V1-V6) vẫn đúng cho phiên SQL trực tiếp. Xem
> `AI_INTEGRATION_PHASE3H4_3_POSTGREST_TIMEOUT.md`. Migration 0018 vẫn chưa được duyệt và chưa apply.

Phân biệt timeout PostgreSQL với timeout client: PostgreSQL hủy trả `SQLSTATE 57014` (có mã); timeout client (httpx `ReadTimeout`) không có mã.
`SupabaseLegalVectorRepository` đã coi cả hai là "timeout" và thử lại (test H4). Khi client bỏ cuộc mà server không có timeout, truy vấn vẫn chạy tiếp (không đo lại ở đây).

Lựa chọn còn lại (không tự làm vì cần quyết định và đổi mô hình credential/cấu hình): (a) role đọc riêng có `ALTER ROLE ... SET statement_timeout`;
(b) một lệnh "chuẩn bị" riêng đặt `statement_timeout` rồi mới gọi truy vấn (V5) — ví dụ pre-request function của PostgREST; (c) đặt giới hạn ở tầng
Supabase/PostgREST. Mỗi hướng cần thử nghiệm trên PostgREST, **chưa thực hiện**.

## 6. HNSW: index và kế hoạch truy vấn [LOCAL-EXEC, dữ liệu synthetic, đều rollback]

Dữ liệu là vector ngẫu nhiên (xấu nhất cho HNSW, **không đại diện embedding thật**): không có kết luận tốc độ hay recall cho corpus thật.

| Kiểm tra | Kết quả |
|---|---|
| Index HNSW tồn tại; pgvector hỗ trợ `iterative_scan` | PASS (0.8.2; cả ba chế độ chạy được) |
| Exact search đúng | PASS: namespace A 2.000 hàng (1.400 đủ điều kiện) trong bảng 32.000 hàng, trả đủ 40 kết quả, thứ tự xác định |
| Nhánh approximate chạy được | PASS: chạy không lỗi, trả 40 kết quả, recall 1.000 so với exact |
| Nhánh approximate **dùng HNSW?** | **KHÔNG** trong fixture: 0 lần quét index qua `pg_stat_get_xact_numscans` cho 5 truy vấn `approximate=true`, và `EXPLAIN` của dạng truy vấn tương đương cho kế hoạch **y hệt exact** (Hash Join + Sort, ngay cả khi `enable_seqscan=off`) |
| Kiểm chứng bộ đếm đúng | PASS: bảng scratch chỉ có index HNSW -> truy vấn không lọc dùng HNSW ("positive control"), có 10 lần quét |
| Trình lập kế hoạch tự chọn HNSW khi lọc namespace? | Không (bảng scratch, lọc namespace 10%: kế hoạch không dùng HNSW) |

Nguyên nhân (suy luận từ kế hoạch): nhánh approximate nối `legal_rag_embeddings` với `legal_rag_chunks` (lọc eligibility) rồi mới `ORDER BY ... LIMIT`; phép nối
và `Sort` nằm giữa nên HNSW không phục vụ được thứ tự, và có btree theo `namespace_id` rẻ hơn. Vì vậy `p_approximate=true` **hiện tại không bảo đảm dùng HNSW**.
Muốn HNSW thực sự được dùng phải thiết kế lại truy vấn/index (cần migration và owner duyệt) — việc này **chưa làm**.

Thiếu Top-K do lọc namespace (bảng scratch chỉ có index HNSW như production, namespace A = 10% hàng, ép dùng index, 10 truy vấn, mục tiêu 40 kết quả):

| `iterative_scan` | `ef_search` | kết quả trung bình / 40 | recall so với brute force |
|---|---:|---:|---:|
| off | 40 | **5,4** | 0,135 |
| strict_order | 40 | 40,0 | 0,565 |
| relaxed_order | 40 | 40,0 | 0,918 |
| off | 200 | **24,1** | 0,603 |
| strict_order | 200 | 40,0 | 0,810 |
| relaxed_order | 200 | 40,0 | 0,923 |

Vậy lọc namespace sau khi quét HNSW **làm thiếu Top-K nghiêm trọng** nếu không bật `iterative_scan` (5,4/40 kết quả), và ngay cả khi đủ 40 kết quả,
recall < 1 trên dữ liệu ngẫu nhiên. Đây là số của dữ liệu ngẫu nhiên, chỉ dùng để chứng minh **cơ chế rủi ro**, không để ước lượng recall thật.
Khác biệt chất lượng giữa `strict_order` và `relaxed_order` ở đây cũng không nên suy rộng.

Số đo phụ (không phải benchmark): exact 7,2 ms vs "approximate" 6,7 ms mỗi truy vấn trên bảng 32.000 hàng — hai nhánh cùng kế hoạch, chênh lệch là nhiễu.
Chèn 32.000 vector vào bảng có index HNSW mất **199 s** (≈ 6 ms/vector): cần tính khi ingest corpus lớn. Index HNSW 125 MB cho 32.000 vector.

Script: `drafts/tests/h42_hnsw_rpc_fixture_check.sql`, `h42_hnsw_rpc_index_use.sql`, `h42_hnsw_namespace_filter_starvation.sql` (chỉ chạy trên DB local dùng một lần; tự rollback).

## 7. Lỗi phát hiện và sửa tối thiểu

| # | Mô tả | Mức | Xử lý |
|---|---|---|---|
| 1 | Function-level `SET statement_timeout` (đề xuất 0018) không hiệu lực | thiết kế sai trong đề xuất | không apply; đánh dấu DO NOT APPLY trong file đề xuất; thêm test pin kết quả |
| 2 | Nhánh `approximate=true` không dùng HNSW trong fixture | phát hiện (không phải lỗi production vì HNSW không được bật) | ghi nhận; không đổi |
| 3 | Smoke 0016 chạy lần đầu không cần sửa | -- | -- |

Không phát hiện lỗi trong migration 0014–0017 hoặc 0016 smoke. Không sửa code ứng dụng trong H4.2.

## 8. Bằng chứng targeted

| Nhóm | Lệnh / hình thức | Exit | Thời gian |
|---|---|---:|---:|
| 17 migration | `psql -v ON_ERROR_STOP=1 -f` mỗi file (container) | 0 | 138-464 ms/file |
| 0015 preflight + smoke | `psql -f` | 0 | 146 / 184 ms |
| 0016 smoke | `psql -f` | 0 | 175 ms |
| 0016 mutation 1 / 2 | `psql -f` bản chỉnh | 3 / lỗi ACL (rollback) | -- |
| Probe 0018 x3 | `psql -f` | 0 (in NOT EFFECTIVE) | 3,16 s |
| Biến thể timeout V1-V6 | `psql` từng biến thể | 0,0,0,0 / 3,3 | 3,1 s / 1,1 s |
| HNSW fixture (32k) / index use (10k) / starvation (10k) | `psql -f` | 0 | 203 s / 55 s / 15 s |
| Python: `test_legal_rag_database_safety`, `test_real_legal_rag_preflight`, `test_gemini_provenance_sql_contract` (ACL hardened) | pytest | 0 | **49 passed**, 21,7 s |
| Ruff / compileall / pip check / `git diff --check` | | 0 / 0 / 0 / 0 | |

Full suite **không chạy**; không tuyên bố regression-free toàn bộ. H4.2 chỉ thêm file SQL/tài liệu/test, đổi một comment trong đề xuất 0018 và thêm 2 test; không đổi code ứng dụng.

## 9. Sẵn sàng benchmark Exact vs HNSW

- Có sẵn: DB local có đúng schema 0001-0017, pgvector 0.8.2, script benchmark (H4.1) và các script synthetic ở trên.
- **BLOCKED** cho mọi kết luận hiệu năng/recall thật: chưa có corpus thật, chưa có embedding truy vấn thật (cần Gemini), `psycopg` chưa cài, `PsycopgDb` chưa chạy.
- **Phát hiện làm đổi phạm vi benchmark:** vì nhánh `approximate=true` hiện tại không dùng HNSW, benchmark `rpc_hnsw` của H4.1 sẽ đo **cùng một kế hoạch** với exact và cho kết quả vô nghĩa
  (chênh lệch chỉ là nhiễu). Muốn so sánh HNSW thật phải thêm một đường truy vấn ứng viên (hoặc chỉ benchmark SQL trực tiếp trên bảng chỉ-embedding), đó là thay đổi cần owner duyệt.
- Mọi kết quả hiện có chỉ chứng minh **cơ chế rủi ro** (starvation, recall giảm), không chứng minh HNSW nhanh hơn.

## 10. Blocker và quyết định cần owner

1. `statement_timeout`: function-level không dùng được. Chọn hướng khác (role đọc riêng, pre-request/PostgREST, hoặc chấp nhận không có giới hạn phía DB và dựa vào exact scan nhỏ). Cần thử nghiệm trên container PostgREST (chưa làm).
2. Nhánh approximate: giữ HNSW tắt (khuyến nghị cho MVP) hay thiết kế lại truy vấn/index để HNSW thực sự dùng được (migration mới, có `iterative_scan`, kiểm recall trên corpus thật).
3. Cho phép tạo file truy vấn bằng embedding thật (Gemini live) và ingest corpus thật vào DB local để benchmark.
4. Điều chỉnh benchmark H4.1 để không so sánh hai nhánh cùng kế hoạch.
5. Dừng hay giữ container local (`supabase stop`); xác nhận không cần ghi lịch sử migration qua CLI.

Dừng tại checkpoint, chưa bắt đầu H5.
