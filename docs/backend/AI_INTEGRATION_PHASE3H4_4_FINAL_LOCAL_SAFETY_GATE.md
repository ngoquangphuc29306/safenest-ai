# Phase III-H4.4: Final local database safety gate (migration 0018)

Phạm vi: **DB, PostgREST và Kong local** (Supabase CLI). Không truy cập Supabase Cloud, không gọi Gemini, không bật HNSW, không sửa
migration 0014–0017, AI core hay `.mcp.json`. Dữ liệu thử nghiệm là synthetic và đã được xóa. Nhãn: **PASS / FAIL / BLOCKED**;
**[HTTP]** = đo qua HTTP thật tới PostgREST local; **[SQL]** = chạy bằng `psql` trên DB local; **[TEST]** = test offline.

## Kết luận ngắn

- Migration `0018` (`statement_timeout='3s'` cho ba RPC đọc Legal RAG) **PASS** trên PostgreSQL local: áp dụng, chạy lại (idempotent), rollback, áp dụng lại.
- **Bằng chứng HTTP thật:** khi một RPC thật bị chặn bởi khóa, nó bị **hủy ở 3,00–3,06 s với SQLSTATE 57014** (trước 0018: 8,0 s — mặc định của nền tảng; sau rollback: lại 8,0 s).
- Rollback trả catalog về **đúng nguyên trạng** (băm snapshot trùng khớp với bản gốc).
- ACL, RLS, cách ly namespace, các RPC khác, rò rỉ timeout: **không đổi** (PASS).
- Còn **BLOCKED** ở mức Cloud (mục 9). Trạng thái cuối DB local: **0018 đang được áp dụng**.

## 1. Danh tính môi trường local (PASS)

| Mục | Giá trị |
|---|---|
| Docker / Supabase CLI | 29.9.2 / 3.0.0 |
| Dịch vụ | `supabase_db` (PostgreSQL 17.11, pgvector 0.8.2), `supabase_rest` (PostgREST 16.5), `supabase_kong` (`127.0.0.1:54321`) |
| Danh tính | project `safenest-db-local-test`, container cục bộ; `auth.users` = 0, `storage.objects` = 0, `legal_rag_*` = 0 hàng, 31 bảng `public` (đúng migration 0001–0017), không có đối tượng `h4x` còn sót |
| `authenticator` | `statement_timeout=8s`, `lock_timeout=8s`, **không có** `pgrst.db_pre_request` |
| Ba RPC trước 0018 | `proconfig = {search_path=""}` mỗi hàm |
| Kiểm tra an toàn trước SQL ghi | script xác minh từ chối chạy nếu DB có user/Storage object hoặc container không phải `supabase_db_*`, và chỉ nói chuyện với loopback |

Lưu ý: container publish `0.0.0.0:54322/54321` (mặc định CLI); chỉ chứa dữ liệu synthetic.

## 2. Migration 0018

`backend/migrations/0018_legal_rag_read_statement_timeout.sql`:

- Chỉ ba `ALTER FUNCTION ... SET statement_timeout='3s'` với **đúng chữ ký thật** (test tĩnh so với 0015/0016):
  `legal_rag_search(text,jsonb,double precision[],integer,text,text,boolean)`, `legal_rag_lexical_search(text,jsonb,text,integer,text,text)`,
  `legal_rag_exact_lookup(text,jsonb,text,text,text,text,integer)`.
- Không `ALTER ROLE/DATABASE/SYSTEM`, không `CREATE/REPLACE/DROP`, không `GRANT/REVOKE`, không DML.
- Trong cùng giao dịch: kiểm trước (đủ 3 hàm), rồi kiểm sau — băm thân hàm (`md5(prosrc)`), ACL, `SECURITY INVOKER` không đổi và `search_path` còn nguyên; sai thì `RAISE` và rollback.
- `SET LOCAL lock_timeout='5s'`. Rollback: `rollbacks/0018_..._rollback.sql` (chỉ `RESET statement_timeout`, kiểm `search_path` còn). Smoke: `tests/0018_..._smoke.sql` (chỉ đọc).
- Bản nháp `drafts/0018_..._PROPOSAL.sql` được đánh dấu **SUPERSEDED**.
- Cơ chế (đo ở H4.3/H4.4): PostgREST đặt cài đặt của hàm trong câu lệnh prelude của mỗi request; **phiên SQL trực tiếp không bị giới hạn**. Một `CREATE OR REPLACE` sau này làm mất setting nếu không lặp lại mệnh đề `SET`.

Thực thi [SQL]: áp dụng exit 0 (0,30 s); chạy lại 0018 exit 0 (idempotent); smoke 0018 exit 0; rollback exit 0 (0,27 s), rollback lần 2 exit 0; áp dụng lại exit 0.

## 3. RPC thật qua PostgREST [HTTP] (script `scripts/h44_real_rpc_timeout_verification.py`)

Truy vấn chậm được tạo **không sửa thân hàm**: một phiên khác giữ `ACCESS EXCLUSIVE` trên các bảng synthetic trong thời gian giới hạn, RPC thật phải chờ khóa và bị `statement_timeout` hủy.

| Trạng thái | Truy vấn bình thường | RPC bị chặn bởi khóa (search / lexical / exact) |
|---|---|---|
| Trước 0018 | 200, 40 hàng cả ba | **8,05 / 8,01 / 8,01 s**, HTTP 500, 57014 (mặc định 8 s) |
| **Sau 0018** | 200, 40 hàng cả ba (50–67 ms) | **3,06 / 3,01 / 3,01 s**, HTTP 500, **57014** |
| Sau rollback | 200, 40 hàng | 8,06 / 8,01 / 8,01 s, 57014 (về như trước) |
| Áp dụng lại | 200, 40 hàng | **3,06 / 3,01 / 3,01 s**, 57014 |

Thời điểm hủy sát 3 s (trễ 0–60 ms). `proconfig` được đọc lại trong mỗi lần chạy khớp với trạng thái mong đợi, nhưng kết luận dựa trên thời điểm hủy qua HTTP, không chỉ trên catalog.

## 4. Xác minh timeout và phân loại lỗi

- Server timeout trả JSON `{"code":"57014"}`, khác với timeout phía client (httpx `ReadTimeout`, không có mã).
- Repository production (`SupabaseLegalVectorRepository`, client `build_bounded_client` 2/2/5/1 s, `max_attempts=2`) [HTTP]:
  - Bình thường: trả 40 hàng, 1 lần gọi (≈ 0,3 s).
  - Bị chặn, **sau 0018**: `LegalVectorStoreError(DATABASE_RETRY_EXHAUSTED)`, **2 lần gọi, 6,07 s** (2 x 3 s) — lỗi hiển thị, không bị nuốt thành kết quả rỗng/thành công.
  - Bị chặn, **trước 0018 / sau rollback**: cũng `DATABASE_RETRY_EXHAUSTED` nhưng sau ≈ 10 s: do **client bỏ cuộc ở 5 s trước khi server hủy ở 8 s** (truy vấn mồ côi). Đây là lý do 3 s (< 5 s) tốt hơn mặc định.
- Số học [TEST]: 3 s < read timeout 5 s; 2 x 3 s = 6 s < retrieval timeout 10 s; 2 lần < `max_total_seconds` 30 s.
- Hệ quả hạ nguồn (từ H2): lỗi retrieval -> cờ `RETRIEVAL_SERVICE_UNAVAILABLE` -> báo cáo `needs_attention`, không `completed`. Fail-closed, namespace, provenance, lease không đổi.

## 5. Rollback [SQL] + [HTTP]

Snapshot catalog (băm) trước 0018, sau 0018, sau rollback, sau áp dụng lại:

| Khóa | Trước | Sau 0018 | Sau rollback | Áp dụng lại |
|---|---|---|---|---|
| Cấu trúc mọi hàm `public` (tên, tham số, thân, ACL, owner, volatility) | `da379b…` | `da379b…` | `da379b…` | `da379b…` |
| `proconfig` của mọi hàm khác | `39e3c1…` | `39e3c1…` | `39e3c1…` | `39e3c1…` |
| `proconfig` của ba RPC | `{search_path}` | `{search_path, statement_timeout=3s}` | `{search_path}` | `{…, statement_timeout=3s}` |
| Cấu hình mọi role | `84a61a…` | giống | giống | giống |
| ACL + RLS các bảng `legal_rag_*` | `886e5c…` | giống | giống | giống |

Sau rollback `diff` với snapshot gốc: **IDENTICAL**; HTTP trở lại hành vi trước 0018. Không `DROP`, không đổi thân hàm, không xóa dữ liệu ngoài fixture. Áp dụng lại cho kết quả giống lần đầu.

## 6. ACL, RLS, cách ly namespace, RPC khác, rò rỉ [HTTP]

| Kiểm tra | Kết quả |
|---|---|
| `anon` gọi ba RPC | HTTP 401, 42501 (cả trước và sau 0018) |
| `authenticated` gọi ba RPC | HTTP 403, 42501 |
| `anon`/`authenticated` đọc bảng `legal_rag_chunks` | 401 / 403, 42501 |
| `service_role` đọc bảng và RPC | 200 |
| Cách ly namespace (lexical): A -> 40 hàng chỉ của A; B -> 40 hàng chỉ của B; giao nhau rỗng | PASS |
| Payload namespace sai | HTTP 400 `P0001` (lỗi, không phải dữ liệu) |
| RPC khác trong lúc khóa còn giữ: `legal_rag_storage_info` | 200 (4–5 ms) |
| RPC không thuộc Legal RAG chạy 5 s | 200 sau 5,06 s (**không** bị giới hạn 3 s) |
| Rò rỉ: sau các request bị hủy, `statement_timeout` mà request kế tiếp thấy | luôn `8s` (mặc định) |
| Các hàm `legal_rag_*` còn lại (`begin_run`, `stage_batch`, `complete_item`, `record_progress`, `finish_run`, `assert_lease`, `storage_info`) | chỉ `search_path`, **không** có statement_timeout |
| Cấu hình role / hook | không đổi; không có `pgrst.db_pre_request` |

## 7. File thay đổi

| File | Loại |
|---|---|
| `backend/migrations/0018_legal_rag_read_statement_timeout.sql` | mới (migration chính thức, chưa áp dụng lên hosted) |
| `backend/migrations/rollbacks/0018_legal_rag_read_statement_timeout_rollback.sql` | mới |
| `backend/migrations/tests/0018_legal_rag_read_statement_timeout_smoke.sql` | mới |
| `backend/migrations/drafts/tests/h44_legal_fixture_setup.sql`, `h44_legal_fixture_teardown.sql` | mới (fixture synthetic 1.500 + 400 chunk) |
| `backend/scripts/h44_real_rpc_timeout_verification.py` | mới (chỉ local; có guard) |
| `backend/app/tests/test_migration_0018_statement_timeout.py` | mới (10 test) |
| `backend/migrations/README.md`, `drafts/0018_..._PROPOSAL.sql` | sửa tài liệu/comment |
| `backend/app/tests/test_legal_rag_database_safety.py` | sửa 2 assertion (không còn "không có 0018") |
| `docs/backend/AI_INTEGRATION_PHASE3H4_4_FINAL_LOCAL_SAFETY_GATE.md` | mới |

Không đổi: code ứng dụng trong `app/` (trừ test), migration 0014–0017, AI core, `AI_PIPELINE.md`, `.mcp.json`, cấu hình production.

## 8. Test targeted

| Nhóm | Lệnh / hình thức | Exit | Thời gian |
|---|---|---:|---:|
| Áp dụng 0018 / chạy lại / smoke / rollback x2 / áp dụng lại | `psql -v ON_ERROR_STOP=1 -f` | 0 | ≈ 0,3 s mỗi lệnh |
| HTTP trước 0018 | `h44 ... rolled_back` | 0 | 43,0 s |
| HTTP sau 0018 | `h44 ... applied` | 0 | 27,9 s |
| HTTP sau rollback | `h44 ... rolled_back` | 0 | 63,4 s |
| HTTP sau áp dụng lại (kèm repository) | `h44 ... applied` | 0 | 38,4 s |
| Python (ACL hardened): `test_migration_0018_statement_timeout`, `test_legal_rag_database_safety`, `test_postgrest_timeout_experiment`, `test_real_legal_rag_preflight`, `test_gemini_provenance_sql_contract` | pytest | 0 | **73 passed**, 19,9 s |
| Ruff / compileall / pip check / `git diff --check` | | 0 | |

Full suite **không chạy**; không chạy HNSW benchmark; không gọi Gemini; không tạo corpus thật. Không tuyên bố regression-free toàn bộ.

## 9. Còn lại chỉ kiểm được trên Cloud (BLOCKED)

1. Phiên bản PostgREST của Supabase Cloud có áp dụng function settings trong prelude như PostgREST 16.5 local không.
2. Mặc định `statement_timeout` của `authenticator`/`service_role` trên Cloud (local: 8 s) và `lock_timeout`.
3. Việc áp dụng 0018 thật (quyền sở hữu hàm, lịch sử migration) và rollback trên project test; cần xác định project/hostname trước (AGENTS.md).
4. Thời gian thật của exact scan trên corpus thật so với 3 s (nếu vượt, retrieval lỗi -> `needs_attention`).
5. GoTrue/Storage chưa chạy để kiểm bằng HTTP (chỉ kiểm rolconfig của role của chúng).
6. Áp lực pool, Supavisor/pgbouncer chưa thử.

## 10. Khuyến nghị cho H5

- **GO** cho công việc local/offline tiếp theo (0018 đã được chứng minh trên PostgreSQL + PostgREST local, có rollback đã kiểm).
- **NO-GO** cho mọi thao tác trên Cloud cho đến khi owner: (a) xác định project test; (b) duyệt áp dụng 0018 ở đó và chạy lại `h44_real_rpc_timeout_verification.py` bằng URL của project (cần mở rộng guard; hiện cố ý chỉ loopback); (c) duyệt ngưỡng 3 s sau khi có số đo trên corpus thật.
- Trạng thái cuối cùng DB local: **0018 ĐANG ÁP DỤNG (3 s)**; fixture và đối tượng `h43`/`h44` đã gỡ; `authenticator` về cấu hình gốc; 3 container (db, rest, kong) đang chạy. Để về trạng thái trước 0018: chạy file rollback.

Dừng tại checkpoint, chưa bắt đầu H5.
