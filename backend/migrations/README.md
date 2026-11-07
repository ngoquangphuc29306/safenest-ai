# Database migrations

> Ledger 0014 bổ sung sau checkpoint 0013 bên dưới. Harness hiện bao gồm 29 file SQL
> và upgrade probes riêng; kết quả thực chạy được báo riêng, không suy từ số file.

## 0013 — validation tọa độ trong transaction (được duyệt chuẩn bị/test local)

Áp dụng **sau 0012**, bằng database owner, chỉ khi đã review catalog/history và đúng
môi trường. Không chạy lại 0001–0012 đã áp dụng. Migration mới không sửa dữ liệu/RPC,
không thay RLS hoặc quyền trên bảng; trigger function mới không cấp EXECUTE trực tiếp
cho PUBLIC/anon/authenticated/service_role. Chuỗi deploy thêm
`0013_listing_coordinate_validation.sql`; vector draft vẫn riêng.

Trigger kiểm tra **NEW đã merge** trong cùng transaction của INSERT/UPDATE. RPC hiện
có khóa listing/version nên không thêm bước đọc snapshot riêng ở Python. Một tọa độ
được gửi riêng vẫn hợp lệ nếu counterpart đã tồn tại; bỏ field giữ nguyên, explicit
null khác với bỏ field, gửi cả hai null cho phép xóa cặp. Trạng thái cuối thiếu một
tọa độ báo SQLSTATE **22023**, được error mapper hiện có trả **422 VALIDATION_ERROR**.
CHECK nguyên bản tiếp tục bảo vệ; guard snapshot immutable chạy trước trigger mới,
giữ lỗi trạng thái 23514/409 cho nội dung đã submit/approved. Không bắt mọi 23514 thành 422.

DDL giữ lock đến COMMIT, `lock_timeout=5s`; chọn maintenance window, runner phải dùng
ON_ERROR_STOP và ROLLBACK/đóng session nếu lỗi. Không có rewrite/backfill. Lỗi trước
COMMIT rollback toàn bộ; đảo sau COMMIT cần forward migration riêng được duyệt để drop
trigger/function mới, CHECK cũ vẫn giữ nhưng HTTP validation lại trở về hành vi cũ.
Chưa chạy cloud. Approval local/test không phải approval deploy.

[Smoke 0013](tests/0013_listing_coordinate_validation_smoke.sql) dùng fixture LOCAL mới,
disposable_local và owner post-check: create/patch/direct UPDATE, omitted/null/pair,
immutable snapshot và rollback. Harness nay có **27 file SQL**: bootstrap + 13 migration
+ 11 smoke + vector draft/smoke riêng; SQL 0012 và các migration cũ không đổi. Kiểm thử
HTTP local còn kiểm các writer tọa độ đồng thời; kết quả phải lấy từ báo cáo chạy thực,
không suy ra PASS từ nội dung test.

Kết quả local của lượt sửa Copilot: PostgreSQL **17.11**, đủ **27 file SQL** và
**103 assertion local** (có checkpoint SQL, không phải 103 endpoint) đã đạt; các DB/stack
mới do harness tạo đã được dọn. HTTP xác nhận một tọa độ thiếu counterpart trả 422,
cập nhật từng tọa độ khi đã có cặp, omitted/null, writer đồng thời và clear-vs-patch.
Full pytest đạt **675 passed, 1 cảnh báo deprecation Starlette/httpx**; Ruff, pip check,
compile/import và OpenAPI đạt. Không chứng minh cloud hoặc production-ready; chưa deploy,
stage, commit/push. Migrations 0001–0012 và bộ smoke cũ giữ nguyên.

## 0012 — giới hạn amenities ở database (chuẩn bị local, chưa triển khai cloud)

Chuỗi hiện tại: **0001 → 0002 → 0003_contract_extractions → 0004 → 0005 → 0006 →
0007 → 0008 → 0009 → 0010 → 0011 → 0012_listing_amenities_limit**. Các checkpoint
theo ngày bên dưới giữ nguyên như lịch sử. Vector draft vẫn tách khỏi chuỗi deploy.

0012 chỉ thêm CHECK `listing_versions_amenities_max_20`:
`cardinality(amenities) <= 20`. Cột thực tế là `text[] NOT NULL DEFAULT '{}'`; NULL toàn
mảng tiếp tục bị NOT NULL từ chối. Mảng rỗng có cardinality 0. Hàm cardinality đếm tổng
phần tử ở mọi chiều/bounds, kể cả phần tử NULL; không chỉ đếm chiều đầu tiên. Constraint
này không bổ sung taxonomy, kiểm nội dung từng tiện ích hoặc một chính sách mới cho mảng
nhiều chiều; Pydantic tiếp tục kiểm input API. Không thay RLS, ACL, trigger hoặc RPC.

Trước triển khai được duyệt, đối chiếu catalog/migration history; chỉ áp dụng migration
còn thiếu, không chạy lại 0001–0011 đã áp dụng. Có thể khảo sát chỉ đọc:

```sql
SELECT status, count(*) AS oversized_versions
FROM public.listing_versions
WHERE cardinality(amenities) > 20
GROUP BY status;
```

Migration dùng database owner, yêu cầu các đối tượng 0010/0011 đã có. Nó lấy **ACCESS
EXCLUSIVE** trên listing_versions trước khi kiểm dữ liệu, giữ đến COMMIT để không có
writer chen giữa preflight và thêm CHECK. Thời gian chờ lấy lock giới hạn 5 giây;
timeout hoặc bất kỳ SQL error nào phải dừng runner (psql `ON_ERROR_STOP=1`), đóng session/
ROLLBACK rồi điều tra. Không tự retry liên tục khi có traffic. Reads/writes tới bảng
có thể chờ; preflight và ADD CONSTRAINT quét dữ liệu hai lần dưới lock. Chọn maintenance
window theo kích thước bảng/transaction đang chạy; chưa có benchmark lock trên cloud.
Khảo sát trước không thay thế preflight được khóa trong migration.

Nếu có **bất kỳ** snapshot >20, kể cả approved/withdrawn/lịch sử, migration báo SQLSTATE
23514 với thông báo rõ và hủy toàn bộ transaction. Không truncate, delete, backfill hay
sửa snapshot. Tạo version mới hợp lệ không tự làm snapshot lịch sử quá dài biến mất;
phải dừng rollout để nhóm duyệt cách xử lý dữ liệu/policy trước khi thử lại. Không chạy
lại migration cũ hoặc bỏ trigger để vượt preflight. Constraint được validate ngay trong
ADD, không dùng NOT VALID và không để trạng thái chưa validate sau thành công.

Lỗi trước COMMIT rollback toàn bộ DDL/settings; dữ liệu không bị sửa. Sau COMMIT, chỉ
đảo bằng **forward migration riêng được duyệt** để drop constraint nếu thực sự cần;
điều này mở lại lỗ hổng và phải có maintenance/approval. Không sửa 0012 đã áp dụng hoặc
0001–0011 để rollback. Migration không tự chạy khi API khởi động.

[Smoke 0012](tests/0012_listing_amenities_limit_smoke.sql) dùng DB local mới, owner session,
opt-in disposable_local, 0/1/20/21, create/new-version/patch RPC, INSERT/UPDATE service_role,
NULL/array nhiều chiều và trạng thái không đổi khi thất bại. Fixtures/helpers/grants temp
rollback, có post-check READ ONLY bằng owner. SQLSTATE và tên CHECK được kiểm tra để
không nhầm một constraint khác là thành công.

`scripts.local_amenities_upgrade` chạy qua harness local: tạo hai DB validation mới,
kiểm thứ tự trước 0011, nâng cấp dữ liệu 0/1/20 (có approved/public) không đổi, từ chối
dữ liệu cũ 21 ở snapshot approved lịch sử, dù current public version có 20 phần tử,
với rollback DDL và hash dữ liệu/ACL/RLS không đổi.
Fixtures upgrade có commit để thử DDL thực; xóa đúng hai DB mới ở finally, không gọi
đó là rollback-only. Không dùng DB scratch hiện có làm nguồn ghi dữ liệu.

Từ `backend`, terminal riêng không nạp .env, chỉ với Docker LOCAL đã xác minh:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -B -m scripts.test_local_mvp_http --run
if ($LASTEXITCODE -ne 0) { throw 'Local validation failed' }
```

Harness tạo/dọn stack riêng; SQL gồm **25 files** (bootstrap + 12 migrations + 10 smokes
+ vector draft/smoke riêng), cộng upgrade probes. Nó còn chạy Auth/PostgREST/Storage,
worker/mock AI và regression HTTP amenities; không gọi Gemini hay Supabase cloud.
Main harness có bước xuất lại examples synthetic; nếu chỉ muốn kiểm toán không ghi
examples, gọi `LocalMvpStack`/`Validation` trực tiếp như tác vụ kiểm thử hiện tại.

Checkpoint local 2026-10-30: agent đã chạy PostgreSQL **17.11** trên stack mới, đủ 25
file SQL nêu trên và ba kịch bản upgrade (thiếu 0011 / dữ liệu hợp lệ / snapshot lịch sử
21 phần tử). CHECK được validated khi thành công; dữ liệu, ACL/RLS được so sánh không
đổi; upgrade thất bại không để CHECK dở dang. Smoke 0012 có post-check rollback fixture.
Hai DB upgrade và stack do lượt chạy tạo đã được dọn. Harness đạt **95 assertion local**,
bao gồm checkpoint SQL và năm assertion amenities mới; không phải 95 test HTTP riêng.
Pytest giả lập đạt **640 passed, 1 warning**; Ruff, pip check, compile/import và so khớp
OpenAPI đều đạt. Bằng chứng này chỉ dành cho local; chưa áp dụng 0012 hoặc đo thời gian
lock trên Supabase cloud, không xác nhận production-ready. Chưa commit/push.

## MVP continuation — checkpoint local 2026-10-29

Tiếp nối: [full HTTP validation](../../docs/backend/MVP_VALIDATION_STATUS.md) đã áp dụng
0001–0009 trên Supabase full Auth LOCAL mới, chạy lại exact bootstrap/smoke ở DB thứ hai
và đạt 70 assertion HTTP/services/recovery. Giữ nguyên SQL cũ, thêm migration 0009 mới;
không dùng SQL Server để sửa dialect PostgreSQL.

Chuỗi tuần tự hiện tại: **0001 → 0002 → 0003_contract_extractions → 0004 → 0005 →
0006 → 0007 → 0008 → 0009**. 0004–0009 là code prototype mới, chưa approved/deploy cloud:
account/listing RPCs; review/job/deletion lifecycle; verification; media/archive;
bounded listing reads. 0005 tái sử dụng extraction table của 0003, không tạo trùng.
Không chạy SQL ở application startup; database owner chỉ áp dụng phần thiếu sau review.

Agent đã thử chuỗi đầy đủ trên PostgreSQL 17.11 validation local r4 mới, cùng smoke
0001/0004/0005/0006/0007/0008 có rollback/post-check. Draft vector + smoke nguyên bản
cũng đạt trên DB validation đó với pgvector 0.8.2. Đây là bằng chứng local mới, khác
những lần chỉ người dùng tự xác nhận ở các checkpoint lịch sử bên dưới; không suy ra
grants/Auth/Storage trên cloud đã đạt. Bootstrap ID-only không phải Supabase Auth đầy đủ.

Chi tiết và hạn chế tại [MVP_IMPLEMENTATION](../../docs/backend/MVP_IMPLEMENTATION.md),
[handoff](../../docs/backend/MVP_FRONTEND_AI_HANDOFF.md). Không sửa 0001/0002/0003 hoặc
tự deploy `drafts/0003_legal_vector_corpus.sql`: số draft là lịch sử, không nằm chuỗi trên.
Các ghi chú “agent chưa chạy SQL local” phía dưới là checkpoint cũ, không phải trạng thái r4.

## Legal RAG migrations renumbered to 0015 / 0016 (Git rename only)

The AI branch's Legal RAG files were first published as `0004_legal_rag_storage.sql` and
`0005_legal_rag_lexical_search.sql`, which collided in number (not in SQL objects) with the Backend
`0004_account_listing_api` and `0005_contract_review_lifecycle`. Owner decision: keep the Backend chain
0001–0014 unchanged and renumber the Legal RAG files. This is a **file rename in Git only**; the SQL bytes
are identical (SHA-256 below).

| Old name | New name | SHA-256 (before = after) |
|---|---|---|
| `0004_legal_rag_storage.sql` | `0015_legal_rag_storage.sql` | `190968344959981a6900216adbfa01417cd6ce130ae5fdfe812adc0dbf42c04c` |
| `0005_legal_rag_lexical_search.sql` | `0016_legal_rag_lexical_search.sql` | `cba5dc6a42f4f750c74ff88c2e9fa38104ecd8de8e958c09510686c72036acf1` |
| `tests/0004_legal_rag_preflight.sql` | `tests/0015_legal_rag_preflight.sql` | `635c4a48b7a1bc4cf829578426b8fd20bd2a9d6c6c9469d4d2d6c155755a6b13` |
| `tests/0004_legal_rag_smoke.sql` | `tests/0015_legal_rag_smoke.sql` | `7db50ee700a5600ce99924fefb0d0edfae3e1ba8601a19a3b1b7d149948d3d82` |

Comments inside the two test SQL files still say "migration 0004"; they mean `0015_legal_rag_storage` (bytes were
deliberately not edited). Dependency order: 0015 before 0016; both are independent of Backend 0004–0014.
`0017_review_provenance_gemini_identity.sql` **now exists** (Phase III; replaces `record_review_component_event` for Gemini
embedding identity, depends on 0014; smoke: `tests/0017_review_provenance_gemini_identity_smoke.sql`). Its application to any
database is UNVERIFIED. Phase III-H4.1 added `tests/0016_legal_rag_lexical_search_smoke.sql` (prepared, NOT executed) and a
statement-timeout PROPOSAL in `drafts/` that is not part of the chain.

### 0018 — server-side time limit for the three Legal RAG read RPCs (Phase III-H4.4)

`0018_legal_rag_read_statement_timeout.sql` sets `statement_timeout='3s'` on `legal_rag_search`, `legal_rag_lexical_search` and
`legal_rag_exact_lookup` only (no role/database setting, no body/signature/ACL change, ingestion RPCs untouched). It limits a request
served by **PostgREST** (which applies a function's own settings in its per-request prelude); a plain SQL session is not limited.
Rollback: `rollbacks/0018_legal_rag_read_statement_timeout_rollback.sql` (RESET only). State check:
`tests/0018_legal_rag_read_statement_timeout_smoke.sql`. Verified on a disposable LOCAL Supabase stack (PostgreSQL 17.11, PostgREST
16.5) over HTTP; **applied to no hosted project, Cloud behaviour UNVERIFIED.** Needs 0015 and 0016 first.

Numbering evidence (historical, checked 2026-11-04, before 0017 was added): no migration numbered 0015 or higher existed in the working tree or on any of the
nine `origin` heads (`dev`, `main`, `feat/backend-db-storage`, `feat/backend-mvp-completion-dev`, `feature/RAG-Legal-System`,
`feature/ai-engine-clean-pr`, `feature/contract-ocr-gemini`, `feature/frontend`, `feature/frontend-page-A`). The only mentions of
0015/0016 are the Backend drafts saying they are "not migration 0015/0016". No script scans the directory
(`local_mvp_stack.py` uses an explicit list; CI does not reference migrations).

**DB EXECUTION HISTORY UNVERIFIED.** No database was queried. `origin/dev` already carries the old-named files with the
same blobs, and the AI notes below say the schema was applied to the development project `fntbymywgrjrdghqmixp`
("DevelopmentRAG"); that is documentation, not verified history. If that database records migration labels or checksums,
the DB owner must reconcile old label → new label by a read-only comparison (see
`docs/backend/AI_INTEGRATION_MIGRATION_RECONCILIATION.md`, section 2). **Do not re-run 0015/0016** against a database that
already has the `legal_rag_*` objects: the files are not idempotent. Nothing here applies SQL.

## Legal RAG (AI branch) — `0015_legal_rag_storage` / `0016_legal_rag_lexical_search`

`0015_legal_rag_storage.sql` (first published as 0004) implements Gemini Embedding 2 storage (`vector(768)`),
versioned namespaces, source/context records, ingestion checkpoints and backend-only search RPCs.
The AI branch documents that it was applied to the owner-approved development project `fntbymywgrjrdghqmixp` after a
read-only preflight. The migration was verified there with the synthetic transactional smoke
test. Do not apply it to another project without its own preflight and explicit authorization.

The old BKAI draft is not a prerequisite and must not be applied for Phase 3C. Migration 0015
uses `legal_rag_*` names, pgvector >= 0.8.0 in `extensions`, existing Supabase roles, and no
foreign keys into unrelated application tables. It does not rerun or alter 0001–0003.
The full-corpus ingestion worker is resumable and uses this schema. See
[Phase 3C handoff](../../docs/ai/LEGAL_INGESTION_PHASE3C.md) for commands, manifests and limits.

## Contract extractions 0003 — implementation nội bộ, chưa áp dụng shared database

`0003_contract_extractions.sql` là migration tuần tự hiện tại, áp dụng sau 0002 khi được
duyệt bởi database owner. Migration tạo `contract_extractions` để lưu metadata extraction và
đường dẫn private đến page/block text; không tạo endpoint, worker review hay pipeline RAG.
Migration chưa được chạy trên `safenest-ai-dev` hoặc cloud trong phạm vi implementation OCR.

## Legacy BKAI vector schema draft — chỉ đã kiểm thử scratch local

BKAI `bkai-foundation-models/vietnamese-bi-encoder`, 768 chiều, PostgreSQL + pgvector đã được
người dùng chốt; decision ID riêng cần đồng bộ vì D-16 trên dev hiện dành OCR. Schema/quyền/
pipeline chi tiết vẫn DRAFT và chờ duyệt; model được chốt không tự phê duyệt schema/cloud rollout.
File [drafts/0003_legal_vector_corpus.sql](drafts/0003_legal_vector_corpus.sql) được giữ riêng
khỏi migration đã áp dụng; số `0003` trong tên draft là lịch sử, không phải migration tuần tự
hiện hành. **Không chạy tự động hoặc chạy trên cloud lúc này**.
Người dùng xác nhận đã áp dụng 0001 → 0002 → draft 0003 trong scratch local,
PostgreSQL 17.11 + pgvector 0.8.2, và smoke test vector mới nhất đạt: cosine, FK/UNIQUE,
ACL 25 cột, RLS, verified_active và rollback. Đây là bằng chứng người dùng báo lại;
agent không chạy lại SQL. Draft vector vẫn chưa được phê duyệt hoặc triển khai cloud.
Không sửa/chạy lại 0001/0002. Sau khi được duyệt, gán một số migration mới chưa sử dụng,
đưa bản đã duyệt ra thư mục migrations và áp dụng một lần bằng database owner.

Draft tạo `legal_documents`, `legal_chunks`, `legal_chunk_embeddings`, view backend chỉ đọc,
constraints/index và guard snapshot; không tạo dữ liệu, không đụng bảng contracts/listings.
Nếu vector extension đã nằm ngoài schema `extensions` hoặc đã có đối tượng legal trùng tên,
script dừng để đối chiếu; không tự di chuyển extension hoặc xóa dữ liệu.

[Smoke test 0003](tests/0003_legal_vector_corpus_smoke.sql) chỉ dành cho Supabase/PostgreSQL
**local dùng thử** sau khi áp dụng cả ba migration; có danh tính Auth giả và `ROLLBACK`.
Không chạy smoke test này trên hosted dev. Xem thiết kế, giới hạn xác minh và checklist rollout tại
[LEGAL_VECTOR_STORAGE.md](../../docs/backend/LEGAL_VECTOR_STORAGE.md).

## Migration 0002 cho upload hợp đồng — người dùng đã áp dụng trên dev

`0002_contract_upload.sql` chạy sau 0001 khi được duyệt: tạo contracts, metadata owner,
upload_status theo dõi ghi dở dang, constraints/index/trigger và quyền backend có giới hạn.
Không sửa 0001, không tạo user/bucket hoặc mở quyền đọc hợp đồng cho client. Người dùng
đã chạy 0002 trên `safenest-ai-dev`, SQL Editor báo **Success. No rows returned**.
Không chạy lại 0002 trên project này. Người dùng đã thử đăng nhập/chép access token,
upload JPEG **HTTP 201**, kiểm tra metadata `upload_status=ready` và thấy `source.jpg`
trong Storage; thiếu token **HTTP 401 / AUTHENTICATION_REQUIRED**; văn bản tên `fake.pdf`
**HTTP 415 / UNSUPPORTED_MEDIA_TYPE**. Chưa xác minh `owner_id`, không phát sinh dữ liệu
sau lượt thất bại, PDF/PNG hợp lệ, file rỗng/quá dung lượng hoặc toàn bộ grants/RLS.
Agent chưa chạy SQL ở local hay từ xa. Chi tiết đề xuất schema/recovery và hướng dẫn thử tại
[CONTRACT_UPLOAD.md](../../docs/backend/CONTRACT_UPLOAD.md). Hướng dẫn 0001 bên dưới
chỉ áp dụng cho môi trường chưa chạy 0001, không chạy lại trên dev đã hoàn tất.

## Trạng thái triển khai được người dùng xác nhận — 2026-10-25

Người dùng đã áp dụng `0001_listing_foundation.sql` lên `safenest-ai-dev`, sau đó tự
chạy kiểm tra thật: đọc bảng `listings` **OK, 0 dòng**, bucket `contracts` **tồn tại,
private=True**. Không chạy lại migration trên project này. Đây là kết quả người dùng
báo lại; agent không kết nối hoặc chạy SQL từ xa trong bước hoàn tất mốc.

**Chưa xác minh:** SQL smoke test, các luồng ghi/kiểm duyệt và hành vi grants/RLS,
upload/download file. Đọc bảng rỗng và metadata bucket thành công không chứng minh
các luồng này hoạt động. Hướng dẫn áp dụng bên dưới dành cho môi trường chưa áp dụng.

## Phạm vi và thứ tự

1. Áp dụng **`0001_listing_foundation.sql`**, một lần, bằng database owner trên Supabase.
2. Áp dụng **`0002_contract_upload.sql`** sau 0001 khi phạm vi upload đã được duyệt.
3. Áp dụng **`0003_contract_extractions.sql`** sau 0002 khi phạm vi Stage 1 OCR đã được duyệt.
4. **Chỉ ở Supabase local dùng thử**, chạy `tests/0001_listing_foundation_smoke.sql` sau migration.
   Đây là bộ kiểm thử với dữ liệu giả và `ROLLBACK`, không phải migration triển khai.

0001 là migration đầu tiên; 0002 bổ sung upload và 0003 bổ sung extraction metadata như ghi ở đầu tài liệu. Không dùng
`IF NOT EXISTS` để che giấu schema lệch thiết kế. Nếu project đã có bảng/type/view/function
cùng tên hoặc schema `safenest_private`, dừng và đối chiếu trước; không xóa đối tượng đang có.
Migration có `BEGIN`/`COMMIT`; lỗi phải hủy toàn bộ transaction, không chạy tiếp từng đoạn.

Nguồn: `docs/architecture/DATABASE.md` v1.4, `DECISION_LOG.md` D-01/02/06/09/16,
`SYSTEM_ARCHITECTURE.md`, `docs/api/API_CONTRACT.md` v1.3,
`docs/backend/BACKEND_GUIDE.md`, `docs/product/BUSINESS_RULES.md`.

## Những phần tài liệu chưa chốt và lựa chọn triển khai

Đây là cách cụ thể hóa schema logic, chưa phải hợp đồng request/response HTTP đã được nhóm duyệt:

- Địa chỉ: `address_line`, `province` bắt buộc; `district`, `ward` tùy chọn dạng text.
  Không khóa vào mã hành chính hoặc riêng Đà Nẵng. Vĩ độ/kinh độ kiểu numeric, có kiểm tra
  phạm vi và phải cùng có hoặc cùng vắng. Chưa quyết định mức chính xác địa chỉ được công khai;
  backend phải lọc trường theo quyết định sản phẩm trước khi mở API công khai.
- Tiền: `rent_vnd`, `deposit_vnd`, `amount_vnd` là bigint VND nguyên, không âm.
  Tiền thuê là giá cơ bản theo tháng, không cộng phụ phí. Cọc `NULL` nghĩa là chưa biết,
  không được đổi thành 0 khi lọc/hiển thị; 0 chỉ khi đã xác nhận không thu cọc.
  Draft phải có tiêu đề, địa chỉ, giá thuê, diện tích và availability hợp lệ.
- `area_m2` là numeric(10,2), phải dương. `availability` là text không rỗng,
  `available_from` là date tùy chọn; chưa tự đặt enum mà tài liệu chưa quy định.
  `amenities` là text[] để hỗ trợ truy vấn containment; danh mục chuẩn cần nhóm chốt.
- `cost_type` và `billing_period` chưa có danh mục: giữ text; mỗi loại phí chỉ có
  một dòng trên một phiên bản. `specified` bắt buộc amount; `unknown`/`not_applicable`
  bắt buộc amount NULL. Rent và deposit nằm trên phiên bản, không lặp vào phụ phí.
  Các giới hạn độ dài nội dung/số ảnh chưa được tài liệu quy định, chưa tự đặt.
- API moderation có `needs_more_info`, nhưng enum phiên bản database không có trạng thái đó.
  Giữ đúng enum database; RPC chỉ xử lý approved/rejected. Cần nhóm quyết định mapping/
  bổ sung trạng thái bằng migration khác trước khi triển khai API needs_more_info.
- Không có ma trận RLS cụ thể. Theo kiến trúc frontend -> FastAPI -> Supabase,
  migration chọn **không cho client truy cập trực tiếp bảng hoặc RPC**. Không tự mở
  quyền đọc toàn bộ phiên bản vì có ghi chú kiểm duyệt riêng tư.
- Chưa triển khai verification cases, badges, review worker/RAG hoặc pgvector runtime: chúng
  không phải phụ thuộc FK của phần đọc danh sách/chi tiết. Contract upload và Stage 1 extraction
  tồn tại nhưng chưa tự tạo review. Không suy ra verified từ approved.
- Phê duyệt đổi pointer ngay cả khi tin đang hidden/admin-blocked; bộ lọc công khai vẫn
  loại tin đó. Không có đường phê duyệt nào tự xóa block hoặc bật landlord visibility.

## Các đối tượng chính

| Bảng | Mục đích |
| --- | --- |
| profiles | Hồ sơ và consent chia sẻ số điện thoại, tách khỏi dữ liệu phòng công khai |
| user_roles | Vai trò tenant/landlord/admin; một người có thể có nhiều vai trò |
| listings | Chủ tin, visibility, admin block và pointer phiên bản công khai |
| listing_versions | Snapshot nội dung phòng, vị trí, giá, cọc, diện tích, trạng thái kiểm duyệt |
| listing_images | Đường dẫn ảnh và thứ tự theo phiên bản; không tạo hay sửa bucket |
| listing_costs | Phụ phí và mức độ công bố thông tin theo phiên bản |
| listing_moderation_logs | Audit việc gửi duyệt, duyệt/từ chối, rút tin và ẩn/bỏ ẩn khẩn cấp |

View `public_room_versions` dành cho backend: chỉ trả phiên bản hiện tại approved,
visibility visible và không admin-block; không có số điện thoại, reviewer hay lý do kiểm duyệt.
Ảnh và phí được backend lấy bằng `listing_version_id` đã lấy từ view, không bằng version
ID do người dùng tự gửi. View không chứa ảnh/phí dạng JSON hoặc triển khai pagination HTTP.
Sort theo lần duyệt dùng `published_at`. Index là ứng viên theo bộ lọc; chưa có EXPLAIN/
đo hiệu năng. Foreign key user trỏ `auth.users`; không tự tạo user/profile/role mặc định.
Các quan hệ không cascade xóa tin/snapshot/audit để tránh mất lịch sử ngoài ý muốn.

## Quyền, bất biến và giao dịch

- Bật RLS cả 7 bảng, không tạo policy allow cho anon/authenticated: mặc định từ chối.
  Đồng thời revoke mọi quyền bảng/view/RPC liên quan từ PUBLIC, anon, authenticated.
- `service_role` bypass RLS theo Supabase, được SELECT các bảng/view và ghi có giới hạn
  từng cột. Backend vẫn phải kiểm tra JWT, role, ownership, consent và rate limit.
  RLS không bảo vệ dữ liệu khỏi một service key bị lộ hoặc backend thiếu kiểm tra quyền.
- Không cho service_role ghi `user_roles`: việc cấp vai trò (đặc biệt admin) phải qua
  quy trình quản trị server có kiểm soát bằng database owner, ngoài migration này.
- Không cho service_role ghi trực tiếp pointer, status kiểm duyệt, admin block hay audit.
  Các RPC `submit_listing_version`, `moderate_listing_version`, `set_listing_admin_block`,
  `withdraw_listing_version` chỉ service_role được execute; dùng SECURITY DEFINER,
  search_path rỗng và tên bảng có schema rõ ràng.
- RPC nhận `p_actor_id` từ **JWT đã được backend xác minh**, tuyệt đối không lấy từ body.
  RPC kiểm tra role lưu trong DB/ownership; caller service_role vẫn là ranh giới tin cậy,
  không có khả năng tự chứng minh UUID được truyền là danh tính người gọi.
- Duyệt + pointer + audit cùng transaction. Block/unblock + audit cùng transaction.
  Landlord show chỉ cập nhật visibility, không thể bỏ admin block.
- Composite FK bảo đảm public pointer thuộc chính listing; trigger yêu cầu approved.
  Snapshot đã submit không sửa nội dung/ảnh/phí được; child edits khóa phiên bản để
  tuần tự hóa với submit. Rút tin xóa pointer rõ ràng rồi chuyển withdrawn cùng transaction.
- Backend không được DELETE listing/version/log. Chưa triển khai lifecycle xóa/archival
  tin; admin SQL owner có đặc quyền và phải được kiểm soát riêng.

## Cách áp dụng trên Supabase (người vận hành tự chạy)

1. Xác nhận đúng project, review các lựa chọn còn mở bên trên; ưu tiên project thử nghiệm.
   Kiểm tra không có schema trùng và có bản sao lưu phù hợp nếu project đã chứa dữ liệu.
2. Dashboard -> SQL Editor -> New query. Dán **toàn bộ** `0001_listing_foundation.sql`,
   chạy bằng database owner. Không dán file smoke test lên project thật.
3. Kiểm tra cả 7 bảng, FK, index, trigger, grants và RLS trong Dashboard; ghi nhận migration
   này trong quy trình triển khai của nhóm. Đây là migration SQL thủ công, chưa có CLI
   migration runner/history tự động trong repo. Không chạy lại file sau khi đã thành công.
4. Migration gửi NOTIFY để PostgREST reload schema. Sau khi schema cache cập nhật,
   tự chạy từ `backend`: `.\.venv\Scripts\python.exe .\check_supabase_connection.py`.
   Bảng rỗng đọc thành công là hợp lệ; không cần seed để vượt qua kiểm tra kết nối.
   Nếu PGRST205 còn xuất hiện, kiểm tra project/schema được expose và schema cache.
5. Không mở grants/policies rộng chỉ để hết lỗi kết nối. Không thay đổi Storage.

## Kiểm tra local và mức xác minh hiện tại

Review 0001 ban đầu chỉ có bằng chứng tĩnh. Hiện người dùng xác nhận cả ba migration và
smoke test **vector** đã đạt trên scratch local như ghi ở đầu tài liệu. Chưa có xác nhận
SQL smoke test **0001 cho luồng phòng/kiểm duyệt** đã chạy; không suy rộng vector smoke
sang toàn bộ grants/RLS. Agent không chạy lại SQL hoặc kết nối Supabase cloud.
Unit test Python không chứng minh RLS/giao dịch đúng trên Supabase.

Khi có Supabase local dùng thử (đã có auth.users, anon, authenticated, service_role),
chạy từ `backend`, thay `<LOCAL_CONNECTION_STRING>` bằng kết nối local; không dùng
credential/project thật và không commit connection string:

```powershell
psql "<LOCAL_CONNECTION_STRING>" -v ON_ERROR_STOP=1 -f .\migrations\0001_listing_foundation.sql
psql "<LOCAL_CONNECTION_STRING>" -v ON_ERROR_STOP=1 -f .\migrations\tests\0001_listing_foundation_smoke.sql
```

Smoke test dùng dữ liệu giả để kiểm tra quyền, role/ownership RPC, snapshot bất biến,
phí unknown không thể bằng 0, pointer sai listing/non-approved, visibility/admin block,
audit và withdrawal; ROLLBACK toàn bộ dữ liệu test. Nếu lỗi, psql phải thoát khác 0.
Chưa có kiểm thử cạnh tranh nhiều session, EXPLAIN, PostgREST RPC tích hợp hay API
authorization thực tế. 0001 là nền tảng database cho GET /rooms và GET /rooms/{id},
đã được triển khai sau đó; xem [ROOMS_API.md](../../docs/backend/ROOMS_API.md).

### Bổ sung review: luồng ghi bằng service_role và quyền trigger

Smoke test có thêm một khối chạy dưới `SET LOCAL ROLE service_role`, kiểm tra
`current_user` để không vô tình chạy bằng owner. Khối này tự tạo listing và draft
bằng đúng các cột được cấp INSERT, lấy UUID do database sinh bằng RETURNING;
sửa draft; thêm/sửa/xóa ảnh và phí; giữ lại ảnh/phí rồi submit. Sau submit, cả sửa
nội dung lẫn INSERT/UPDATE/DELETE ảnh/phí đều phải báo SQLSTATE 23514, dữ liệu vẫn
giữ nguyên. Khối này nằm sau kiểm tra số audit của fixture cũ, không thay đổi kỳ vọng cũ.

Trigger functions hiện là SECURITY INVOKER (mặc định), không đổi thành DEFINER.
Khi DML trực tiếp từ service_role, các truy vấn trong trigger dùng quyền service_role;
khi DML từ RPC SECURITY DEFINER, chúng dùng ngữ cảnh owner của RPC.
`guard_snapshot_child` dùng SELECT ... FOR UPDATE, `guard_public_pointer` dùng
SELECT ... FOR SHARE trên `listing_versions`. Theo
[tài liệu PostgreSQL SELECT](https://www.postgresql.org/docs/current/sql-select.html),
khóa hàng cần SELECT trên các cột được đọc và UPDATE trên ít nhất một cột của bảng.
Migration hiện đã cấp SELECT cả bảng và UPDATE các cột nội dung cho service_role;
không cần suy ra phải cấp UPDATE cho status/id hay toàn bảng. Đây là kết luận review
tĩnh, chưa phải bằng chứng thực thi trên PostgreSQL của project.

Luồng mới kích hoạt khóa FOR UPDATE khi sửa ảnh/phí draft. Sau phê duyệt bằng RPC,
test cập nhật visibility trực tiếp bằng service_role với pointer approved khác NULL,
để thực sự chạy nhánh FOR SHARE; tạo listing với pointer NULL không kiểm tra được nhánh này.
Không mở thêm GRANT, không sửa migration chính khi chưa có lỗi thực tế chứng minh.
Tham khảo thêm ngữ cảnh quyền mặc định trong
[PostgreSQL CREATE FUNCTION](https://www.postgresql.org/docs/current/sql-createfunction.html).

### Gửi file nguyên bản để review

Trong VS Code Explorer, nhấp phải file SQL -> Reveal in File Explorer, rồi đính kèm
file `.sql` trực tiếp vào công cụ review. Gửi migration chính và smoke test thành hai
file riêng; có thể gửi kèm README để reviewer biết thứ tự và giới hạn chạy.
Không lấy SQL từ bản render chat/Markdown, không đổi đuôi thành `.md`, không thêm
code fence hoặc escape ký tự SQL. File SQL trong repo đã được quét các dấu hiệu
Markdown như code fence, `*text*`, backslash trước dấu chấm/dấu sao/comment; không thấy.
Việc quét ký tự không thay thế parser hoặc kiểm thử PostgreSQL.

Có thể đối chiếu SHA256 của file gửi và file gốc bằng lệnh PowerShell từ repo root:

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\backend\migrations\0001_listing_foundation.sql
Get-FileHash -Algorithm SHA256 -LiteralPath .\backend\migrations\tests\0001_listing_foundation_smoke.sql
```
## Tiếp nối local: recovery upload 0009

Migration mới `0009_upload_recovery.sql` nối **sau 0008**, giữ nguyên SQL 0001–0008.
Thêm journal tối thiểu và service-only RPC claim/finish pending uploads; không cấp app DML,
không mở RLS, không có API recovery công khai. Smoke:
`tests/0009_upload_recovery_smoke.sql`, chỉ fresh named disposable local, fixture/role rollback.

Công cụ recovery chỉ offline LOCAL, dry-run mặc định, requires writers stopped/drained
trước apply. Không tự nhận cleanup_required không có recovery journal (có thể là conflict409).
Đọc [runbook](../../docs/backend/MVP_RECOVERY_RUNBOOK.md) trước khi dùng; không chạy cloud
hoặc tự thêm migration vào môi trường đã có mà chưa đối chiếu catalog/phê duyệt.
Kết quả thực thi mới nhất: [MVP_VALIDATION_STATUS](../../docs/backend/MVP_VALIDATION_STATUS.md).

## Pre-PR fixes: 0010 và 0011 (local, chưa cloud)

Sau 0009: `0010_review_execution_barrier.sql` rồi `0011_owner_media_identifiers.sql`.
**Dừng/drain toàn bộ worker v1 trước 0010**, không dùng lease hết hạn làm bằng chứng process chết.
0010 thu hồi public claim v1; worker mới cần claim v2 + activation trước download + cleanup ACK.
0011 thêm owner media mapping/RPC, không đổi public room DTO. Smoke cùng tên nằm trong tests.
Harness local chạy historical smoke ở đúng schema version, sau đó 0010/0011 và smoke mới.
Chi tiết quyền, tương thích và kết quả: [MVP_AUDIT_FIXES](../../docs/backend/MVP_AUDIT_FIXES.md).
Không tự chạy cloud hoặc sửa migration cũ để triển khai.
## Migration 0014 — review provenance ledger

`0014_review_provenance.sql` là migration mới sau 0013, chuẩn bị/kiểm thử local;
không thay đổi 0001–0013 hoặc vector draft. Dừng/drain tất cả review worker và giải quyết
active executions trước khi áp dụng; preflight từ chối bằng SQLSTATE 55000 nếu chưa an toàn.
Migration lấy ACCESS EXCLUSIVE lock trên `review_jobs` trong transaction cài đặt.

Tạo `review_runs`, `review_component_calls`, `review_report_provenance` với RLS/ACL mặc
định từ chối, typed-metadata RPC và atomic report/provenance finish. RPC cũ được giữ private,
revoke execute để không bypass ledger. Failed/unreadable không có report không cần accepted
link; report lịch sử không được backfill model/provider giả. HTTP/report schema vẫn 1.0.

Deletion purge ledger trước job/review/execution trong cùng transaction. Không drop ledger
để rollback vận hành: dừng worker, giữ lịch sử và lập kế hoạch tương thích riêng nếu cần.
Không tự áp migration này lên cloud. Chi tiết metadata, ACK, quyền, tests và rollout:
[AI_PROVENANCE.md](../../docs/backend/AI_PROVENANCE.md).

### 0019 — report schema v1.1 with a Coverage Ledger

`0019_review_report_schema_v1_1.sql` (forward-only, after 0014/0017): `contract_reviews.schema_version` accepts `1.0` and `1.1`; a 1.1
report must carry a `coverage` object; `create_contract_review` gains `p_schema_version text DEFAULT '1.0'` (the 6-argument
signature is dropped in the same transaction, so PostgREST sees one function and callers that omit the argument keep `1.0`);
`claim_review_job_v2` also returns the review's `schema_version`. `finish_review_job`, the `result_json` CHECK,
`canonical_review_json` and all provenance functions are unchanged. Smoke: `tests/0019_review_report_schema_v1_1_smoke.sql`.
Rollback: `rollbacks/0019_review_report_schema_v1_1_rollback.sql` refuses (55000) while any 1.1 review exists; stored 1.1 reports
are never downgraded. Order: compatible worker → 0019 → `REVIEW_SCHEMA_VERSION=1.1`. Not applied to any shared database here.
