# Phase III-H5-B.0: Migration deployment readiness và kế hoạch an toàn (chỉ lập kế hoạch)

**Trạng thái: H5-B.0 hoàn tất phần lập kế hoạch. Không có thay đổi nào trên Cloud, không áp dụng migration, không sửa lịch sử migration, không backup/export.**
Nhãn: **VERIFIED_CLOUD_RO** (đọc trực tiếp qua MCP `supabase-readonly`, 2026-11-05), **VERIFIED_REPO** (đọc file/Git/test offline), **UNKNOWN** (không kiểm chứng được bằng kênh được phép), **PROPOSAL** (đề xuất, chưa được nhóm/owner duyệt — không phải quyết định).
Điểm lệch tài liệu/nguồn được nêu rõ ở các mục liên quan; không sửa API contract, schema hay migration nào.

## 1. Executive summary

- Cloud `DevelopmentRAG` hiện chỉ chứa **Legal RAG** (0015+0016) với corpus nguyên vẹn; **chưa có schema backend** (0001–0014, 0017) và **chưa có 0018**.
- **Lệch lịch sử là lệch tên, không phải lệch schema:** nội dung SQL lưu trong `supabase_migrations` cho `0004_legal_rag_storage` / `0005_legal_rag_lexical_search` **trùng từng byte** với `0015_legal_rag_storage.sql` / `0016_legal_rag_lexical_search.sql` trong repo (md5 khớp, xem 5.2). Hai file 0015/0016 **không bao giờ được chạy lại**.
- Đề xuất chia H5-B.1 làm hai nhánh độc lập: **B.1a — chỉ 0018** (cộng xác minh; rủi ro thấp, có rollback `RESET`), và **B.1b — baseline backend 0001→0014 rồi 0017** (cộng thêm 24 bảng, **không có rollback**, cần owner quyết định có đặt schema backend vào project được bảo vệ này hay không).
- Backup: WAL archiving đang hoạt động (**VERIFIED_CLOUD_RO**) nhưng **PITR/backup có bật theo gói hay không là UNKNOWN** (SQL không thấy được). DB nhỏ (~113 MB) nên sao lưu logic của `legal_rag_*` rất rẻ; đề xuất owner thực hiện trước mọi DDL.
- **Khuyến nghị:** CONDITIONAL GO cho H5-B.1a; **NO-GO cho H5-B.1b** cho đến khi owner trả lời mục 10 (A1–A3).

## 2. Project identity

| Mục | Giá trị | Nguồn |
|---|---|---|
| Project | DevelopmentRAG, `fntbymywgrjrdghqmixp`, host `db.fntbymywgrjrdghqmixp.supabase.co`, vùng `ap-southeast-1` | owner xác nhận + H5-A.1 `get_project` |
| Phân loại | Development/integration, **được bảo vệ, không dùng một lần** | owner |
| Kênh dùng trong H5-B.0 | MCP `supabase-readonly`; `session=supabase_read_only_user`, `transaction_read_only=on` | **VERIFIED_CLOUD_RO** (lặp lại ở cuối phase: bước invariants) |
| Giới hạn | SQL không tiết lộ project ref; ref dựa vào cấu hình MCP (không đọc `.mcp.json`) và khớp số liệu corpus (5.548/5.548, 1 namespace, 20 documents) | — |
| Không dùng | `plugin:supabase:supabase` để chạy SQL, SQL Editor, CLI `link/db push/reset/migration repair` | tuân thủ |
| Dữ liệu người dùng | `auth.users`=0, `storage.buckets`=0, `storage.objects`=0; 1 phiên hoạt động (chính phiên đọc) | **VERIFIED_CLOUD_RO** |

Repo: nhánh `feat/ai-legal-rag-integration`, HEAD `9908543`, 78 mục thay đổi chưa commit (đã có từ trước, giữ nguyên; không checkout/stash/reset). 18 migration file có SHA-256 được ghim trong test (mục 11). `BACKEND_GUIDE.md` không bị đụng.

## 3. Baseline Cloud hiện tại (VERIFIED_CLOUD_RO)

| Nhóm | Giá trị |
|---|---|
| Phiên bản | PostgreSQL 17.11; pgvector 0.8.2 (schema `extensions`); `vector(768)`; data_checksums=on |
| Schema | `auth, extensions, graphql, graphql_public, pgbouncer, public, realtime, storage, supabase_migrations, vault`; **không có `safenest_private`** |
| Bảng `public` | đúng 7 bảng `legal_rag_*` (113 MB tổng: chunks 46,8 MB, embeddings 49,1 MB, items 8,2 MB, contexts 5,1 MB, runs 2,3 MB, documents 1,6 MB, namespaces 0,07 MB); không enum, **không trigger** `public` |
| Hàm `public` | 10 hàm `legal_rag_*` (kể cả `legal_rag_storage_info`), tổng 11 hàm kể cả `rls_auto_enable` (hàm nền tảng của event trigger `ensure_rls`) |
| Event trigger | `ensure_rls` (ddl_command_end, `rls_auto_enable`), `pgrst_ddl_watch`, `pgrst_drop_watch`, pg_graphql/pg_cron/pg_net grants, `issue_graphql_placeholder`; đều bật |
| Corpus | ns=1 (`57c0396b…`, `gemini-embedding-2`, 768), docs=20, ctx=1.688, chunks=5.548, embeddings=5.548, items=5.664, runs=3 (cả ba `completed`); `bad_dim`=0, embedding mồ côi=0, chunk thiếu embedding=0 |
| Legal RAG | 7/7 bảng RLS bật, 0 policy, anon/authenticated không SELECT; 10/10 hàm `legal_rag_*` `MATCH` dấu vân tay (4 hàm review `MISSING`; con số "12/12" ở H5-A.1/prompt là sai, đúng là 10/10 legal + 4 review = 14), SECURITY INVOKER, `search_path=""`, anon/auth không EXECUTE; 18 index; HNSW + GIN + exact index đủ |
| 0018 | **chưa áp dụng**: ba RPC đọc chỉ có `search_path=""` |
| Review/backend | `claim_review_job_v2`, `finish_review_job`, `record_review_component_event`, `review_execution_is_current` **MISSING**; `review_jobs` không tồn tại |
| Role timeout | anon 3s, authenticated 8s, authenticator 8s+lock 8s, service_role không đặt; không có `pgrst.*` pre-request hook |
| Lịch sử migration | `20261030125815 0004_legal_rag_storage` (1 statement, 24.522 ký tự), `20261031131206 0005_legal_rag_lexical_search` (1 statement, 4.343 ký tự) |

Dấu vân tay baseline đầy đủ (một dòng jsonb) nằm trong `backend/migrations/drafts/tests/h5b0_corpus_invariants_readonly.sql`; giá trị đã đo ghi ở mục 6.

## 4. Ma trận phụ thuộc migration

Cột chung: mọi file bọc `BEGIN…COMMIT` một giao dịch; **không file nào có `DELETE/TRUNCATE/CASCADE` ở mức câu lệnh DDL** (chỉ `ON DELETE CASCADE` của FK trong 0003 và DML nằm trong thân hàm chạy ở runtime). Không file 0001–0014 nhắc `legal_rag` hay cấp/thu hồi quyền trên cả schema `public` (chỉ `REVOKE … ON ALL FUNCTIONS IN SCHEMA safenest_private`), nên **không thể chạm Legal RAG ACL**. "Idempotent" = chạy lại không gây hại; ở đây hầu hết là **fail-closed** (dùng `CREATE` thường nên chạy lại báo lỗi và rollback toàn bộ).

| # | File (sha256 16 ký tự đầu) | Tạo/sửa chính | Tiên quyết | Khóa / bất thường | Rollback | Trạng thái Cloud | Phân loại |
|---|---|---|---|---|---|---|---|
| 0001 | `5b60bdad…` listing_foundation | schema `safenest_private`; 7 bảng (profiles, user_roles, listings, listing_versions, listing_images, listing_costs, moderation_logs), 3 enum, RLS, RPC | `auth.users`, `gen_random_uuid` (có) | tạo mới; không đụng bảng sẵn | không | chưa có (`safenest_private` không tồn tại) | REQUIRES_REVIEW (B.1b) |
| 0002 | `8fc272b0…` contract_upload | `contracts` + RLS | 0001 | — | không | chưa có | REQUIRES_REVIEW |
| 0003 | `47337a1c…` contract_extractions | `contract_extractions` | 0002 | FK `ON DELETE CASCADE` trên bảng mới rỗng | không | chưa có | REQUIRES_REVIEW |
| 0004 | `48b28d8b…` account_listing_api | `listing_media`, RPC tài khoản/listing; `DROP CONSTRAINT`+`ADD` action_check trên bảng 0001 rỗng | 0002 | số "0004" **trùng số** với tên lịch sử Cloud `0004_legal_rag_storage` (khác nội dung) | không | chưa có | REQUIRES_REVIEW |
| 0005 | `cb4e3e7f…` contract_review_lifecycle | `contract_reviews`, `review_jobs`, `idempotency_keys`, `data_deletion_requests`, `audit_logs`; thay FK `contract_extractions` | 0003, 0004 | số "0005" trùng tên lịch sử Cloud | không | chưa có | REQUIRES_REVIEW |
| 0006 | `3a7068d2…` landlord_verification | 4 bảng verification | 0005 | — | không | chưa có | REQUIRES_REVIEW |
| 0007 | `d41800d5…` listing_media_archive | hàm/RPC (không bảng) | 0006 | — | không | chưa có | REQUIRES_REVIEW |
| 0008 | `3698a4f7…` bounded_listing_reads | hàm | 0007 | — | không | chưa có | REQUIRES_REVIEW |
| 0009 | `4b481ab1…` upload_recovery | `upload_recovery_jobs` | 0008 | — | không | chưa có | REQUIRES_REVIEW |
| 0010 | `18f89833…` review_execution_barrier | `review_executions`; **`LOCK review_jobs ACCESS EXCLUSIVE`**; đổi tên/`SET SCHEMA` các RPC job sang `safenest_private` | 0009; không job `running` | khóa nặng, nhưng bảng rỗng; đổi RPC làm worker cũ hỏng | không | chưa có | REQUIRES_REVIEW (drain worker) |
| 0011 | `3ad715d9…` owner_media_identifiers | hàm | 0010 | — | không | chưa có | REQUIRES_REVIEW |
| 0012 | `92156469…` amenities_limit | CHECK `cardinality(amenities)<=20`; `lock_timeout 5s`, `ACCESS EXCLUSIVE listing_versions` | 0011 | tự kiểm dữ liệu cũ; bảng rỗng | không | chưa có | REQUIRES_REVIEW |
| 0013 | `ec92f088…` coordinate_validation | trigger `listing_versions_validate_coordinates` | 0012 | `lock_timeout 5s` | không | chưa có | REQUIRES_REVIEW |
| 0014 | `270cde4c…` review_provenance | 3 bảng (`review_runs`, `review_component_calls`, `review_report_provenance`), 3 trigger bất biến, trigger trên `review_jobs`, rename/`SET SCHEMA` 7 RPC, `record_review_component_event`; `LOCK review_jobs ACCESS EXCLUSIVE`, `lock_timeout 5s` | 0013 (kiểm tên trigger), không job `running`, không execution mở | **bắt buộc drain worker** (tự RAISE 55000 nếu còn); không backfill: bảng mới rỗng | không | chưa có | REQUIRES_REVIEW |
| 0015 | `19096834…` legal_rag_storage | 7 bảng `legal_rag_*`, 9 hàm, HNSW | `vector ≥0.8.0` ở schema `extensions` | **tự RAISE nếu đã có đối tượng `legal_rag_*`** | không | **ALREADY_PRESENT** (khớp byte) | ALREADY_PRESENT — **không chạy lại** |
| 0016 | `cba5dc6a…` lexical_search | 3 index (GIN/exact/doc-number), 2 hàm đọc (`CREATE FUNCTION` thường) | 0015 | chạy lại sẽ lỗi `already exists` và rollback | không | **ALREADY_PRESENT** (khớp byte) | ALREADY_PRESENT — **không chạy lại** |
| 0017 | `1001ae7b…` gemini_identity | `CREATE OR REPLACE` **một hàm** `record_review_component_event`; không bảng/constraint/backfill | 0014 (tự kiểm bảng+hàm) | `lock_timeout 5s` | không (chỉ tiến; có thể khôi phục thân hàm 0014 bằng migration mới) | chưa có | REQUIRES_REVIEW (B.1b, sau 0014) |
| 0018 | `b3c256f0…` read_statement_timeout | **3 `ALTER FUNCTION … SET statement_timeout='3s'`** đúng chữ ký thật; kiểm trước (đủ 3 hàm) và sau (thân/ACL/`prosecdef` không đổi) trong cùng giao dịch | 0015, 0016 | `lock_timeout 5s`; chỉ khóa dòng catalog hàm | **có**: `rollbacks/0018_…_rollback.sql` (`RESET` only) | chưa áp dụng (`proconfig` chỉ `search_path`) | **SAFE_TO_PREPARE** |

Kiểm tra trọng yếu:
- **0014 có phụ thuộc dữ liệu Review Jobs?** Chỉ kiểm tra *trạng thái* (không `running`, không execution mở), không đọc/ghi dữ liệu; trên Cloud hiện tại `review_jobs` chưa có nên 0014 chỉ chạy được sau 0005–0013.
- **0017 backfill/constraint?** Không. Chỉ thay thân một hàm (VERIFIED_REPO, test `test_0017_needs_0014…`).
- **0015/0016 tạo lại đối tượng?** 0015 từ chối chạy; 0016 thất bại ở `CREATE INDEX` đầu tiên. Cả hai fail-closed, nhưng **không được dùng làm cơ chế bảo vệ**: phải loại khỏi danh sách áp dụng.
- **0018 đúng chữ ký?** Ba chữ ký khớp `pg_get_function_identity_arguments` trên Cloud (mục 3, truy vấn H5-A.1) và test tĩnh.
- **DROP/TRUNCATE/CASCADE/DELETE/UPDATE ở mức DDL:** chỉ `DROP CONSTRAINT`+`ADD` ở 0004/0005 trên bảng backend vừa tạo (rỗng) và `ALTER FUNCTION … RENAME/SET SCHEMA` ở 0010/0014. Không đụng `legal_rag_*`.
- **Khóa lớn/gián đoạn PostgREST:** mọi `ACCESS EXCLUSIVE` nằm trên bảng backend **mới và rỗng**; mỗi file kết thúc bằng `NOTIFY pgrst,'reload schema'` (reload cache, không gián đoạn); event trigger `ensure_rls` và `pgrst_ddl_watch` chạy sau mỗi DDL (cộng thêm, không phá). Chưa có phép đo thời gian thật trên Cloud (UNKNOWN).
- **Không đánh dấu SAFE chỉ vì chạy được ở local.** Chỉ 0018 được xếp SAFE_TO_PREPARE vì: phạm vi catalog hẹp, tự kiểm sau thay đổi, có rollback đã đo đảo ngược, đã đối chiếu chữ ký thật với Cloud; hiệu lực thật của timeout trên PostgREST Cloud vẫn **UNVERIFIED**.
- **Hiệu ứng ngoài migration:** backend cần private bucket Storage (`SUPABASE_PRIVATE_BUCKET`) và Auth user; hiện `buckets`=0. Đây không phải việc của migration và không nằm trong H5-B.1a.

## 5. Đối soát lịch sử migration cũ

### 5.1 Hiện trạng
Repo đã đổi tên Git `0004_legal_rag_storage`→`0015_…`, `0005_legal_rag_lexical_search`→`0016_…` (README: "byte giữ nguyên"). Cloud giữ tên cũ và phiên bản dạng timestamp.

### 5.2 Bằng chứng (VERIFIED)
| Lớp | Kết quả |
|---|---|
| Nội dung lưu trong lịch sử | `md5(statements)` Cloud = `9770d01c…` (0004_legal_rag_storage) và `80751e9d…` (0005_legal_rag_lexical_search). **Bằng đúng** md5 của file repo 0015/0016 sau chuẩn hóa LF và thêm `\r\n` cuối (độ dài 24.520+2 = 24.522; 4.341+2 = 4.343). Test `test_cloud_history_for_0015_and_0016…` ghim điều này |
| Dấu vân tay hàm | 10/10 `legal_rag_*` `MATCH` md5(prosrc) |
| Bảng/index/constraint | 7 bảng, 18 index, 39 ràng buộc (toàn schema `public` — chỉ Legal RAG), RLS 7/7, 0 policy: khớp H5-A.1 |
| Đã thực thi migration nào? | **0015 và 0016: đã thực thi** (nội dung + đối tượng khớp). **0017/0018/0001–0014: chưa** |
| Kết luận | **filename/version drift, KHÔNG phải schema drift.** Phần nội dung 0015/0016 là `ALREADY_PRESENT`. Giới hạn: không đối chiếu được từng lệnh con vì lịch sử lưu 1 statement duy nhất; md5 nguyên khối đã đủ chứng minh đồng nhất |

### 5.3 Rủi ro trùng version/tên khi triển khai
1. Công cụ nhận diện theo số ("0004 đã áp dụng") sẽ hiểu sai: Cloud "0004" là Legal RAG, repo "0004" là `account_listing_api`. Phân loại phải theo **dấu vân tay**, không theo số.
2. `supabase db push` so khớp theo version: repo dùng `0001…0018`, Cloud dùng timestamp 14 chữ số → CLI sẽ coi toàn bộ 18 file là "chưa áp dụng" và có thể cố chạy 0001→0014 (và 0015 sẽ tự dừng). **Cấm `db push` cho đến khi có quyết định reconciliation.** Test `test_the_cloud_history_names_cannot_collide…` ghi nhận kiểu version.
3. Hai bản ghi cũ không được xóa/sửa trong H5-B.0/B.1.

### 5.4 Cơ chế reconciliation đề xuất (PROPOSAL — owner chọn)
- **R-A (khuyến nghị, không đụng lịch sử):** áp dụng migration bằng runner SQL có kiểm soát (`psql -v ON_ERROR_STOP=1`, một file một giao dịch, kênh được duyệt), **không** ghi vào `supabase_migrations`. Ghi sổ ánh xạ ngoài DB (mục "Ledger" trong báo cáo H5-B.1) gồm: tên repo ↔ tên Cloud ↔ md5 ↔ thời điểm ↔ người duyệt. Ưu: không rủi ro; nhược: `supabase migration list` không phản ánh.
- **R-B:** sau khi mọi thứ ổn định, owner chạy `migration repair` có phê duyệt bằng văn bản và sau backup để đưa lịch sử về tên repo. **Không** nằm trong H5-B.0/B.1a; cần kế hoạch riêng.
- **Không đề xuất:** INSERT tay vào bảng lịch sử, xóa hai bản ghi cũ, hoặc chạy lại 0015/0016.

## 6. Kế hoạch bảo toàn corpus

### 6.1 Bất biến (baseline đo 2026-11-05, kênh chỉ đọc)
| Khóa | Giá trị | Được phép đổi? |
|---|---|---|
| `ns`/`docs`/`ctx`/`chunks`/`emb`/`items`/`runs` | 1 / 20 / 1.688 / 5.548 / 5.548 / 5.664 / 3 | **Không** ở mọi stage |
| `run_status` | `{completed:3}` | Không |
| `namespace_ids` | `["57c0396bfaa7d59abff73e84b605d262ba443232fe4d582cd3b1176e1cdcfe22"]` | Không |
| `bad_dim`, `orphan_emb`, `chunks_without_emb` | 0 / 0 / 0 | Không |
| `emb_key_fp` (md5 `chunk_id:input_sha256`) | `bb5c960d30a6ea3897319811ef73b877` | Không |
| `doc_fp` | `aa4d96ac164c15b969e88123ac0aa085` | Không |
| `run_fp` | `f1c36bb71d0a3b439add2f3a0c6e2b56` | Không |
| `legal_idx_fp` / `legal_cols_fp` / `legal_constraints_fp` | `8e2f1507…` / `59aaf9d6…` / `da36fe11…` | Không |
| `legal_rls_acl_fp` | `e2ba7c08…` | Không |
| `legal_func_fp` (tên+chữ ký+md5 thân+ACL+secdef, 10 hàm legal) | `eaa822fe…` | Không |
| `legal_other_func_proconfig_fp` (7 hàm legal khác) | `32c19039…` | Không (kể cả B.1a) |
| `role_cfg_fp` | `5bd8ab92…` | Không |
| `legal_read_rpc_proconfig` | ba hàm đều `["search_path=\"\""]` | **Chỉ đổi ở Stage 4**: thêm `statement_timeout=3s` |
| `migration_history` | 2 bản ghi, md5 như mục 5.2 | Không (trừ khi owner chọn R-B) |
| `vector_ext` | `0.8.2` | Không |

Các fingerprint "toàn `public`" (số cột/ràng buộc/index tổng) **sẽ đổi hợp lệ** sau B.1b vì bảng backend được thêm; vì vậy script mới chỉ băm đối tượng `legal_rag_*`. Script: `backend/migrations/drafts/tests/h5b0_corpus_invariants_readonly.sql` (một `SELECT`, chỉ đọc, không đọc text chunk hay vector; đã chạy một lần qua kênh chỉ đọc để lấy baseline).

### 6.2 Quy trình
1. **Pre-snapshot:** chạy script, lưu jsonb (ngoài repo hoặc phụ lục), tính sha256 của kết quả.
2. **Post-comparison sau từng stage:** chạy lại, so từng khóa với bảng trên (trường "Được phép đổi?").
3. **STOP:** bất kỳ khóa "Không" lệch; `session.read_only` ≠ `on`; số lỗi `orphan_emb`/`bad_dim` >0; xuất hiện ingestion run `running`; hàm hoặc ACL legal đổi; lịch sử migration thêm/bớt ngoài kế hoạch.
4. Số liệu đối chiếu ở mức hàng/khóa; **không** so từng vector (nặng, và hàng không bị DDL đụng tới). Giới hạn: fingerprint không bắt được sửa nội dung vector tại chỗ — khả năng này chỉ xảy ra qua RPC ghi, vốn không được gọi trong các stage.

## 7. Backup / PITR readiness

| Quan sát (VERIFIED_CLOUD_RO) | Giá trị |
|---|---|
| `archive_mode` / `wal_level` | `on` / `logical` |
| `archive_command` | `admin-mgr wal-push` (WAL-G của nền tảng) |
| `pg_stat_archiver` | 418 WAL đã lưu, **0 lỗi**, lần cuối 2026-11-05 16:24 UTC |
| Kích thước | 7 bảng ≈ 113 MB (chunks+embeddings ≈ 96 MB); `data_checksums=on` |

- **PITR có bật không: UNKNOWN.** WAL archiving chứng minh nền tảng đang lưu WAL, nhưng đó cũng là hạ tầng nền cho backup hằng ngày; việc gói có PITR add-on, điểm khôi phục sớm nhất và các bản backup hằng ngày chỉ thấy được ở Dashboard → Database → Backups hoặc Management API (ngoài phạm vi chỉ đọc SQL). **Không giả định backup tồn tại.**
- Khôi phục từ backup nền tảng là khôi phục **toàn bộ DB** về một thời điểm; mọi thứ ghi sau đó bị mất. Không phải công cụ rollback tinh gọn.
- **PROPOSAL (owner thực hiện, ngoài MCP, chưa làm trong H5-B.0):**
  1. Owner xác nhận bằng ảnh chụp/ghi chú: PITR đang bật + điểm khôi phục sớm nhất, hoặc danh sách backup hằng ngày gần nhất.
  2. Dump logic độc lập (kể cả khi có PITR): `pg_dump --schema-only` (schema `public`) và `pg_dump --data-only -t 'public.legal_rag_*'` định dạng custom, kết nối bằng chuỗi đọc được duyệt, lưu **ngoài repo**, mã hóa, ghi sha256. Ước lượng < 200 MB. Trước đó cần xác nhận quyền đọc của role dump và dữ liệu corpus không thuộc giới hạn lưu giữ trong `DATA_RETENTION.md` (corpus là văn bản pháp luật, không phải hợp đồng người dùng — owner xác nhận).
  3. Khôi phục thử dump vào một DB scratch **riêng** (local Supabase), chạy script invariants, đối chiếu baseline. Không khôi phục đè lên project này.
- Nếu không có PITR và không dump được: **NO-GO cho bất kỳ DDL** nào (kể cả 0018, dù rủi ro thấp).
- **Rollback 0018 không phải phương án phục hồi cho 0001–0017.** 0001–0017 không có script ngược; xem Stage 1 về hướng dọn dẹp có kiểm soát.

## 8. Runbook H5-B.1 (kế hoạch, chưa thực thi)

Nguyên tắc: mỗi file một giao dịch; `psql -v ON_ERROR_STOP=1`; dừng ở lỗi đầu tiên và ghi SQLSTATE (không retry mù); sau mỗi bước chạy script invariants; mọi bước cần phê duyệt trước khi thực hiện. Kênh ghi (owner-duyệt) là kênh **riêng**, tách khỏi MCP chỉ đọc; kênh chỉ đọc dùng để kiểm chứng.

### Stage 0 — Cổng an toàn (bắt buộc, cho cả B.1a và B.1b)
| # | Kiểm tra | Điều kiện đạt |
|---|---|---|
| 0.1 | Danh tính | owner xác nhận ref + host; script invariants chạy bằng `supabase_read_only_user`/`read_only=on`; số liệu corpus khớp mục 6.1 |
| 0.2 | Kiểm soát truy cập | kênh ghi được duyệt riêng; không dùng `plugin:supabase:supabase`; không `.mcp.json` |
| 0.3 | Backup | mục 7.1–7.3 hoàn tất, có sha256 dump + ghi nhận PITR; ngược lại NO-GO |
| 0.4 | Worker | owner xác nhận **không** `ContractWorker`/CI/local worker nào trỏ vào project này; Cloud chưa có `review_jobs` (nên 0010/0014 không có job để drain), `pg_stat_activity` chỉ có phiên của runner |
| 0.5 | Tương thích | PostgreSQL 17 và pgvector ≥0.8.0 (đạt); hàm legal `MATCH` (đạt); không `pgrst.db_pre_request` (đạt); migration cần chạy đã ghim sha256 (test mục 11) |
| 0.6 | Snapshot | chạy script invariants, lưu kết quả (mục 6.2) |
| 0.7 | Phê duyệt | mục 10 hoàn tất cho nhánh sẽ chạy |

### Stage B.1a — chỉ 0018 (độc lập, không cần schema backend)
1. (đọc) Đo độ trễ tự nhiên p50/p95 của ba RPC bằng HTTP/`service_role` qua kênh được duyệt, ≥30 truy vấn đại diện: `legal_rag_exact_lookup`, `legal_rag_lexical_search` (không cần embedding), `legal_rag_search` bằng **vector tổng hợp chuẩn hóa 768 chiều** (không gọi Gemini; kiểm giới hạn/ACL chứ không kiểm độ liên quan). **STOP nếu p95 > 1,5 s** (3 s không còn đệm) hoặc có 57014.
2. (đọc) HTTP: RPC với namespace không tồn tại → lỗi (kỳ vọng `P0001`, không trả dữ liệu); `anon` → 401, `authenticated` → 403.
3. (ghi) Áp dụng `0018_legal_rag_read_statement_timeout.sql` bằng runner; kỳ vọng exit 0 trong < 2 s; `lock_timeout` 5 s sẵn có.
4. (đọc) Script invariants: chỉ `legal_read_rpc_proconfig` đổi thành `["search_path=\"\"","statement_timeout=3s"]`; mọi khóa "Không" giữ nguyên.
5. (đọc) `tests/0018_legal_rag_read_statement_timeout_smoke.sql` (chỉ đọc): đạt.
6. (đọc) Lặp bước 1–2 sau thay đổi; so độ trễ; PostgREST có nhận hàm (nếu cần `NOTIFY pgrst,'reload schema'` thì xin duyệt riêng).
7. Căn chỉnh client: giữ read timeout 5 s, retrieval 10 s, `max_attempts=2` (3 s < 5 s; 2×3 s = 6 s < 10 s) — đã đo ở local (H4.4).
8. **Giới hạn:** việc huỷ ở đúng 3 s qua PostgREST Cloud chỉ chứng minh được bằng khóa/`pg_sleep` (phương án B của H5-A, đang bị cấm). Trong B.1a chỉ xác minh *cấu hình* + *độ trễ tự nhiên*; hiệu lực thực của timeout Cloud là **UNVERIFIED** cho đến khi owner duyệt kiểm thử riêng.
9. **Rollback 0018:** `rollbacks/0018_…_rollback.sql` (RESET only, đã đảo ngược sạch ở local). Điều kiện kích hoạt: 57014 xuất hiện ở truy vấn bình thường, hoặc bất kỳ khóa "Không" đổi.

### Stage B.1b — Baseline backend (chỉ nếu owner chọn; REQUIRES_REVIEW)
**Chọn migration:** `0001 → 0002 → 0003 → 0004 → 0005 → 0006 → 0007 → 0008 → 0009 → 0010 → 0011 → 0012 → 0013 → 0014 → 0017`, chỉ nếu mục tiêu là chạy review pipeline (ContractWorker, lưu kết quả AI, Report Bridge) trên Cloud. **Bỏ qua:** 0015, 0016 (đã có), 0018 (thuộc B.1a). Các migration cần thiết vì: 0005 (jobs/reviews), 0010/0014 (barrier + provenance), 0017 (danh tính Gemini). 0006/0007/0008/0009/0011/0012/0013 là phần của backend baseline liên kết bởi chuỗi tiên quyết (0014 tự kiểm 0013) — không bỏ được nếu chạy 0014.
1. Xác nhận lại Stage 0.4: không worker; Cloud không có `review_jobs`.
2. Áp dụng tuần tự từng file trong giao dịch riêng; sau **mỗi** file: script invariants (khóa legal "Không" phải giữ nguyên), kiểm bảng/hàm mới tồn tại, ACL (anon/authenticated không EXECUTE các RPC mới theo từng migration), RLS bật cho bảng mới (event trigger `ensure_rls` sẽ cộng thêm).
3. Sau 0014 và 0017: `claim_review_job_v2`, `finish_review_job`, `record_review_component_event`, `review_execution_is_current` hiện diện; `record_review_component_event` md5 thân khớp `51f03fda…` (0017); `smoke 0017` (read-only phần có thể).
4. **Không** nối worker lại/chạy worker trong B.1; việc nối do H5-C.
5. **Recovery:** không có script ngược. Hướng PROPOSAL (không tạo trong H5-B.0): ngay trước B.1b, soạn và review một script dọn dẹp chỉ chứa các đối tượng backend vừa tạo (schema `safenest_private`, 24 bảng, enum, hàm, trigger), có lọc loại trừ `legal_rag_*`, **chỉ hợp lệ khi các bảng đó vẫn rỗng**; sau khi có dữ liệu thật thì phục hồi chỉ bằng migration tiến hoặc PITR.
6. **Tách project (PROPOSAL):** nếu owner không muốn trộn schema backend với project chứa corpus được bảo vệ, tạo project riêng cho backend và giữ Legal RAG ở đây. Việc này đổi cấu hình `SUPABASE_URL` backend và đòi hỏi RPC retrieval chạy chéo project — ảnh hưởng kiến trúc, **cần nhóm AI/backend chốt**, ngoài phạm vi H5-B.0.

### Stage 3 — Schema Legal RAG hiện hữu
Giữ nguyên. **Không** chạy 0015/0016; không `CREATE OR REPLACE` hàm legal (sẽ làm mất `statement_timeout` của 0018). Không ingest lại.

### Stage 5 — Kiểm chứng cuối
- SQL smoke (chỉ đọc): `tests/0018_…_smoke.sql`; script invariants so với baseline; `h5a_cloud_readonly_preflight.sql` (10 hàm legal `MATCH`; 4 hàm review `MISSING` là kỳ vọng ở B.1a, `MATCH` sau B.1b).
- ACL/RLS: anon/authenticated không EXECUTE/SELECT trên `legal_rag_*`; hàm backend mới không cấp cho `anon/authenticated` ngoài thiết kế của từng migration.
- RPC smoke: ba RPC đọc (mục B.1a-1/2); `legal_rag_storage_info` (`service_role`) trả `dimensions 768`.
- GO/NO-GO sau mỗi stage: GO khi mọi khóa "Không" của mục 6.1 giữ nguyên và không có lỗi; NO-GO/rollback theo điều kiện từng stage.

## 9. Sổ rủi ro

Mức: S = nghiêm trọng, L = khả năng (Cao/Vừa/Thấp).

| # | Rủi ro | S | L | Phát hiện | Giảm thiểu | STOP | Owner quyết định |
|---|---|---|---|---|---|---|---|
| R1 | **Lệch version/tên lịch sử** gây hiểu nhầm hoặc `db push` chạy hàng loạt | Cao | Cao nếu dùng CLI | `migration list`, so md5 (mục 5) | Runner SQL, phân loại theo dấu vân tay, cấm `db push/repair` | CLI đề xuất chạy 0001+ | Chọn R-A hay R-B |
| R2 | Schema drift giữa Cloud và repo | Cao | Thấp | 10/10 legal `MATCH`, fingerprints | Chạy invariants trước/sau; không sửa tay | Bất kỳ hàm `DIVERGENT` | — |
| R3 | **Mất dữ liệu corpus** do thao tác sai (chạy lại 0015, DROP rộng) | Rất cao | Thấp | fingerprints mục 6 | Loại 0015/0016 khỏi danh sách; backup; cấm DDL rộng | Bất kỳ đếm/fingerprint lệch | Duyệt backup |
| R4 | DDL lock bất ngờ | Vừa | Thấp | `lock_timeout 5s`, lỗi 55P03 | Mọi `ACCESS EXCLUSIVE` ở bảng mới rỗng; maintenance window | Lock timeout | — |
| R5 | **Thiếu schema review** khiến worker/E2E lỗi | Vừa | Cao nếu bỏ B.1b | Hiện trạng Cloud | Quyết định rõ B.1b hoặc project backend riêng | — | Có đặt backend trên project này? |
| R6 | Sai thứ tự migration | Cao | Thấp | Mỗi file tự kiểm tiên quyết (0014, 0017, 0018, 0015) | Chuỗi cố định, dừng ở lỗi đầu | Lỗi tiên quyết | — |
| R7 | **Lộ RPC cho anon/authenticated** | Cao | Thấp | ACL qua `has_function_privilege`; HTTP 401/403 | Kiểm sau từng migration | anon/auth EXECUTE>0 | — |
| R8 | **Hồi quy RLS** | Cao | Thấp | `relrowsecurity`, policy count | `ensure_rls` + RLS tường minh của migration | RLS tắt hoặc policy ngoài ý | — |
| R9 | Ràng buộc provenance Gemini (0017) làm worker từ chối sự kiện | Vừa | Vừa | Smoke 0017, test hợp đồng | Áp 0017 ngay sau 0014 trong cùng cửa sổ; worker chưa chạy | Smoke lỗi | — |
| R10 | Worker còn chạy lúc áp 0010/0014/0017 | Cao | Vừa (chưa biết tiến trình ngoài) | migration tự RAISE 55000 nếu có job `running` (không thấy worker chưa kết nối) | Owner xác nhận tắt worker/CI/local trỏ vào project | Có worker | Xác nhận worker |
| R11 | **Giới hạn rollback**: 0001–0017 không có script ngược | Cao | — | — | Backup bắt buộc; script dọn dẹp review trước (khi bảng còn rỗng) | Thiếu backup | Chấp nhận giới hạn |
| R12 | **Backup không có** hoặc không dùng được | Rất cao | Chưa biết | Dashboard (ngoài tầm SQL) | Dump logic độc lập + restore thử vào scratch | Chưa có bằng chứng | Cung cấp bằng chứng backup |
| R13 | Khác biệt Cloud/PostgREST so với local (build image 17.11.0.003 vs 0.011) khiến function-level timeout không hiệu lực | Vừa | Vừa | HTTP sau 0018; chỉ chứng minh qua khóa (đang cấm) | Đo độ trễ tự nhiên; xin duyệt kiểm thử huỷ riêng; vẫn giữ timeout client 5 s | 57014 ở truy vấn thường | Có duyệt phương án B? |
| R14 | **Timeout Legal RAG khi tải thật** (p95 gần 3 s, quét tuần tự ~5,5k vector) | Vừa | Thấp | p50/p95 ở B.1a-1 | Ngưỡng STOP p95 > 1,5 s; không ép 3 s nếu thiếu đệm; không đổi HNSW trong phase này | p95 > 1,5 s | Chấp nhận ngưỡng |
| R15 | Trùng số "0004/0005" gây nhầm lẫn con người | Vừa | Cao | Review ledger | Sổ ánh xạ (R-A) | — | — |
| R16 | Tác dụng phụ của `rls_auto_enable`/event trigger nền tảng với bảng mới | Thấp | Thấp | RLS bảng mới sau mỗi migration | Cộng thêm, không gỡ | Policy/RLS lệch thiết kế | — |

## 10. Danh sách phê duyệt của owner

**Bắt buộc cho mọi nhánh**
- [ ] O1. Xác nhận project ref/host và rằng đây là môi trường tích hợp, corpus 5.548 embedding phải giữ nguyên.
- [ ] O2. Cung cấp bằng chứng backup: PITR bật + điểm sớm nhất, hoặc backup hằng ngày; và/hoặc dump logic (mục 7) kèm sha256 và kết quả khôi phục thử vào scratch.
- [ ] O3. Chỉ định **kênh ghi** riêng (không phải MCP chỉ đọc) và người thực hiện; xác nhận không dùng `db push/reset/repair`.
- [ ] O4. Chọn cơ chế lịch sử: R-A (sổ ngoài DB, khuyến nghị) hay R-B (repair, kế hoạch riêng).
- [ ] O5. Xác nhận không có worker/CI/local process nào đang dùng project này.

**B.1a (0018)**
- [ ] A1a. Duyệt áp dụng 0018 (3 s) và rollback `RESET`.
- [ ] A1b. Duyệt ngưỡng STOP p95 > 1,5 s và việc dùng `service_role` cho đo độ trễ (qua kênh bạn kiểm soát); xác nhận **không** dùng Gemini (vector tổng hợp).
- [ ] A1c. Quyết định có duyệt kiểm thử huỷ-ở-3s riêng (khóa có giới hạn) hay chấp nhận hiệu lực timeout là UNVERIFIED trên Cloud.

**B.1b (backend 0001–0014, 0017)**
- [ ] A2. Quyết định: schema backend đặt trên project này, hay project backend riêng (R5 / mục 8).
- [ ] A3. Duyệt chuỗi `0001→0014→0017`, bỏ 0015/0016/0018; duyệt việc soạn script dọn dẹp review (chỉ khi bảng rỗng) trước khi chạy.
- [ ] A4. Tạo private Storage bucket và Auth user thử (nếu cần) là việc riêng, cần duyệt riêng.
- [ ] A5. Chấp nhận giới hạn: không có rollback cho 0001–0017 sau khi có dữ liệu.

## 11. Bằng chứng kiểm thử (offline)

| Nội dung | Hình thức | Kết quả |
|---|---|---|
| `app/tests/test_h5b0_migration_readiness.py` (9 test) | pytest: sha256 18 file ghim cứng; md5 lịch sử Cloud = file repo+CRLF; 0015 tự từ chối, 0016/0017/0018 không DROP/TRUNCATE/DELETE/CASCADE/CREATE TABLE; 0016 chỉ 3 index+2 hàm; 0017 chỉ thay 1 hàm và cần 0014; 0014 tiên quyết+khóa; 0018 và rollback đúng ba chữ ký; kiểu version Cloud khác repo; script invariants một `SELECT` chỉ đọc có baseline | **đạt** |
| Cùng nhóm: `test_h5a_cloud_readonly_preflight`, `test_migration_0018_statement_timeout`, `test_legal_rag_database_safety` | pytest | **47 passed** tổng (2,67 s → 1,54 s lần cuối), exit 0 |
| Ruff `app scripts check_supabase_connection.py diagnose_supabase_storage.py` | ruff | sạch |
| `compileall -q app scripts` | python | OK |
| `git diff --check` | git | exit 0 (chỉ cảnh báo LF/CRLF có sẵn, không lỗi khoảng trắng) |

Ghi chú môi trường: worktree này không có `.venv`; dùng interpreter của checkout anh em (`E:\project\safenest-ai\backend\.venv`) để chạy test với `PYTHON_DOTENV_DISABLED=1`, không đọc `.env`. Không chạy full pytest, Gemini, worker, benchmark HNSW. Test offline và truy vấn Cloud chỉ đọc **không** chứng minh việc áp dụng migration thật, thời gian khóa thật, hiệu lực timeout PostgREST Cloud hay backup.

Lời gọi Cloud trong H5-B.0 (tất cả chỉ đọc, `supabase-readonly`): gate, danh mục schema/bảng/hàm/enum/trigger, lịch sử migration (+ md5 `statements`), cấu hình `pg_settings`/`pg_stat_archiver`, kích thước bảng, event trigger, kiểm kê corpus, script invariants. Không ghi, không DDL, không `pg_sleep`, không khóa.

## 12. Khuyến nghị GO / NO-GO

**VERIFIED:** danh tính (theo giới hạn mục 2); baseline Cloud và corpus; 0015/0016 đã áp dụng và đồng nhất byte với repo (lệch tên thuần túy); 0018 chưa áp dụng và đúng chữ ký; backend chưa tồn tại; 18 file migration được ghim sha256; script invariants chỉ đọc có baseline.
**BLOCKED / UNKNOWN:** PITR/backup (UNKNOWN); hiệu lực thật của `statement_timeout` qua PostgREST Cloud (UNVERIFIED); thời gian khóa thật (UNKNOWN); worker ngoài (chưa biết); quyết định đặt schema backend (chờ owner).
**Đề xuất chạy:** chỉ **0018** (B.1a), sau Stage 0. **Đề xuất chưa chạy (chờ quyết định):** `0001→0014→0017` (B.1b). **Phải bỏ qua:** 0015, 0016 (đã có), mọi thao tác `migration repair`/`db push`.
**Hành động owner:** mục 10 (O1–O5, A1a–A1c, A2–A5).

- **H5-B.1a (chỉ 0018): CONDITIONAL GO** — khi O1–O5 và A1a–A1c hoàn tất, nhất là bằng chứng backup (O2).
- **H5-B.1b (baseline backend): NO-GO** cho đến khi có A2–A5 và script dọn dẹp đã duyệt.
- **H5-C:** chưa bắt đầu.

Dừng tại checkpoint; không triển khai.
