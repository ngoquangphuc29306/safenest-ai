# AI × Backend — Phase II: Migration, Line Endings, Gemini Provenance, Blockers

> **Cập nhật (cùng merge):** quyết định owner — hai migration AI đã được đổi tên thành `0015_legal_rag_storage.sql` / `0016_legal_rag_lexical_search.sql` (SQL không đổi byte; `0017` dành cho Phase III). Các đoạn dưới đây nói về "trùng số 0004/0005 chưa giải" là trạng thái trước khi đổi tên. DB EXECUTION HISTORY UNVERIFIED.

Ngày: 2026-11-04. Phân tích chỉ-đọc; không chạy SQL, không truy cập Supabase/Gemini, không sửa code. Merge vẫn `MERGE_HEAD=522f913`, chưa commit.
Mọi số migration dưới đây là **nhãn tương đối**, chưa cấp số thật (chưa có quy ước được duyệt).

Quyết định owner đã áp dụng: Gemini `gemini-embedding-2` 768 chiều; giữ AI core và namespace; backend thích nghi; giữ Trusted Resolver/BKAI prototype nhưng không dùng cho Legal RAG; `revision_status="not_reported"`; `.gitattributes` phạm vi hẹp; giữ backend 0004–0014, hai migration AI được cấp tên mới sau khi DB owner duyệt.

---

## 1. Kế hoạch hòa giải migration

### 1.1 Hiện trạng (từ cây merge)
| Tệp | Phụ thuộc | Ghi chú |
|---|---|---|
| Backend `0001`…`0014` (chuỗi liên tục, 15 tệp kể cả `0004_account_listing_api`/`0005_contract_review_lifecycle`) | tuần tự | `local_mvp_stack.py` giữ **danh sách tường minh** (dòng 20–30), không quét thư mục |
| AI `0004_legal_rag_storage.sql` | pgvector (schema `extensions`); không FK vào bảng ứng dụng | 7 bảng, 10 hàm gồm cả của 0005 (8 trong 0004), 5 chỉ mục; không idempotent |
| AI `0005_legal_rag_lexical_search.sql` | cần bảng của AI 0004 | 2 hàm (`legal_rag_lexical_search`, `legal_rag_exact_lookup`), 3 chỉ mục |
| `migrations/tests/0004_legal_rag_{preflight,smoke}.sql` | gắn tên 0004 | smoke riêng của AI |
| `drafts/*` | ngoài chuỗi | không đụng |

Tham chiếu tên cần cập nhật nếu đổi tên (đã grep): `app/tests/ai/legal_parser/test_legal_ingestion.py:804` (đọc `migrations/0004_legal_rag_storage.sql` — **đường dẫn cứng**) và dòng 812 (nhắc `0004_legal_rag_smoke.sql`); `migrations/README.md`; `docs/backend/{MVP_COMMIT_PLAN,MVP_LOCAL_VALIDATION,MVP_CHANGESET,MVP_FRONTEND_AI_HANDOFF,MVP_IMPLEMENTATION,AI_PROVENANCE}.md` (các tài liệu này nhắc tên backend 0004/0005/0014, **không** phải tên AI — cần rà để chắc không nhầm). `scripts/local_mvp_stack.py` và `local_provenance_upgrade.py` chỉ nhắc tên **backend** (0004_account…, 0005_contract_review…, 0014) — **không bị ảnh hưởng** khi đổi tên tệp AI. Lưu ý: backend 0005 dòng 1 ghi "Requires … 0004_account_listing_api" — hiện có hai tệp cùng tiền tố `0004_`, nên giữ nguyên tên backend để tránh mơ hồ.

### 1.2 Thứ tự phụ thuộc bắt buộc
```
backend 0014  ─►  M3 (nới danh tính provenance cho Gemini)       # sau 0014, vì thay hàm do 0014 tạo
M1 (legal_rag_storage) ─► M2 (legal_rag_lexical_search)          # M2 cần bảng của M1
M1/M2 và M3 độc lập với nhau về SQL (không tham chiếu chéo)
```
| Nhãn | Nội dung | Tên đề xuất (chưa số) | Số |
|---|---|---|---|
| M1 | AI storage | `<N>_legal_rag_storage.sql` | **CHƯA CẤP** |
| M2 | AI lexical | `<N+1>_legal_rag_lexical_search.sql` | **CHƯA CẤP** |
| M3 | Gemini provenance identity | `<N+2>_review_provenance_gemini_identity.sql` | **CHƯA CẤP** |

- `N` = số đầu tiên lớn hơn mọi số đã dành/đã dùng (≥ 0015); DB owner xác nhận không trùng số đã dành (các draft backend ghi "not migration 0015/0016", nên có thể đã dành).
- Giữ **nội dung** M1/M2 nguyên văn; chỉ đổi tên tệp (+ test path, README). Không đụng 0001–0014.
- M3 dùng `CREATE OR REPLACE FUNCTION public.record_review_component_event(...)`, **cùng chữ ký** với 0014; không sửa 0014.
- Sau khi áp dụng M3 phải kiểm lại ACL của hàm (xem 2, Q8) vì quyền là một phần hợp đồng của 0014.

### 1.3 Hai kịch bản theo kết quả kiểm tra của DB owner
1. **Dev chưa ghi nhãn AI nào (hoặc không có bảng lịch sử):** đổi tên M1/M2 theo dải được cấp; cập nhật test path/README; không chạy lại trên dev (đối tượng đã có).
2. **Dev đã ghi lịch sử dưới nhãn `0004_legal_rag_storage`/`0005_legal_rag_lexical_search`:** giữ nguyên nội dung, thêm bảng ánh xạ nhãn cũ → mới trong README; DB owner quyết định cập nhật bảng lịch sử hay chỉ ghi chú. Không chạy lại.
Cả hai: không apply từ checkout này.

---

## 2. Danh sách kiểm tra chỉ-đọc cho DB owner (không tự thực thi)
Điều kiện trước: xác nhận đúng project/host mong đợi bằng metadata không nhạy cảm (ví dụ tên project + host trong dashboard), dùng vai trò **chỉ-đọc**, không dán kết quả chứa dữ liệu hợp đồng.

Checklist:
- [ ] Đúng project/môi trường (development), đúng host đã được duyệt.
- [ ] Có bảng lịch sử migration không? Nhãn/version/checksum từng migration đã chạy.
- [ ] Đối tượng `legal_rag_*` tồn tại; so khớp định nghĩa hàm với `0004`/`0005` trong repo (checksum).
- [ ] Backend 0001–0014: tệp nào đã áp dụng ở môi trường nào.
- [ ] Có số nào ≥ 0015 đã dành/đang dùng ở nhánh/môi trường khác.
- [ ] Dải số được cấp cho M1, M2, M3 (+ quy ước đặt tên).
- [ ] 0014 đã áp dụng ở đâu → quyết định thêm M3 (mặc định) hay sửa trực tiếp 0014 (chỉ khi chưa môi trường nào dùng).

Truy vấn chỉ-đọc (SELECT trên catalog; không đọc nội dung hợp đồng):
```sql
-- Q1 danh tính môi trường (không nhạy cảm)
select current_database() as db, current_setting('server_version') as pg_version;

-- Q2 có bảng lịch sử migration không
select to_regclass('supabase_migrations.schema_migrations') as history_table;
-- Q3 (chỉ khi Q2 không NULL) nhãn + checksum có thể so với tệp
select version, name, md5(array_to_string(statements, E'\n')) as stmt_md5
from supabase_migrations.schema_migrations order by version;

-- Q4 bảng legal_rag_* (ước lượng, không quét bảng)
select c.relname, c.reltuples::bigint as est_rows
from pg_class c where c.relnamespace='public'::regnamespace and c.relkind='r' and c.relname like 'legal_rag\_%' order by 1;

-- Q5 hàm legal_rag_* và dấu vết định nghĩa
select p.proname, p.prosecdef as security_definer, md5(pg_get_functiondef(p.oid)) as def_md5
from pg_proc p where p.pronamespace='public'::regnamespace and p.proname like 'legal_rag\_%' order by 1;

-- Q6 chỉ mục legal_rag_*
select indexname from pg_indexes where schemaname='public' and indexname like 'legal_rag\_%' order by 1;

-- Q7 backend 0014 đã áp dụng chưa
select to_regclass('public.review_runs') as review_runs,
       to_regclass('public.review_component_calls') as review_component_calls,
       to_regclass('public.review_report_provenance') as review_report_provenance,
       to_regprocedure('public.record_review_component_event(uuid,uuid,jsonb)') as event_fn;  -- chữ ký: DB owner đối chiếu với 0014

-- Q8 ACL của hàm provenance (để so sau khi áp dụng M3)
select p.proname, p.proacl from pg_proc p
where p.pronamespace='public'::regnamespace and p.proname='record_review_component_event';

-- Q9 phiên bản pgvector và schema
select e.extname, e.extversion, n.nspname from pg_extension e join pg_namespace n on n.oid=e.extnamespace where e.extname='vector';
```
Hạn chế: chữ ký ở Q7 là **suy từ thân hàm trong 0014 (tham số `p_job_id`, `p_lease_token`, `p_event`)** — DB owner nên tra chữ ký thật trong 0014 (`pg_get_function_identity_arguments`) thay vì tin chuỗi trên; checksum `md5(pg_get_functiondef)` chỉ so được với bản chạy trên chính DB đó, không bằng `md5` của tệp.

---

## 3. Đề xuất `.gitattributes` tối thiểu
```
# Phạm vi hẹp: chỉ tệp được băm/ghim theo byte thô. Không chuẩn hóa toàn repo.
backend/app/tests/ai/test_legal_reasoning_risk_heldout.py text eol=lf
backend/migrations/**/*.sql text eol=lf
backend/app/tests/ai/fixtures/risk_heldout_v2/cases.jsonl text eol=lf
data/legal-corpus/** text eol=lf
```
Đã kiểm tra chỉ-đọc bằng tệp thuộc tính tạm (`core.attributesFile`): mẫu khớp **41 tệp tracked** (40 SQL + 1 test) và **tất cả đã `i/lf` trong index** ⇒ thêm tệp này **không làm đổi nội dung đã commit**, chỉ đổi cách checkout.

| Đối tượng | Nhạy EOL? | Bằng chứng | Xử lý |
|---|---|---|---|
| `test_legal_reasoning_risk_heldout.py` (ghim SHA-256 byte thô) | **Có** | lỗi quan sát ở Phase II; LF→khớp `d0c6f5b4…` | dòng 1 |
| SQL migration (checksum) | Có, nếu DB owner/công cụ băm tệp | repo không chứa công cụ checksum (grep trống); bảng lịch sử của DB owner **UNKNOWN** | dòng 2 |
| Manifest/namespace (`APPROVED_MANIFEST_SHA256`, `APPROVED_NAMESPACE_ID`) | **Không** | băm bằng `payload_hash` = JSON chuẩn tắc (`sort_keys`, separators) trên dữ liệu đã parse | không cần |
| Fixture JSON (`legal_gold_review_v02.json`, `markdown_gold_draft.json`, `cases.json`) | **Không** | được `json.load`, không băm byte thô | không cần |
| Nguồn corpus markdown (`source_sha256`, `legal_corpus_activation.py:68`, `test_legal_markdown_parser.py:115`) | **Có** | băm `read_bytes()` | corpus nằm ở `data/legal-corpus` **ngoài repo**; test này bị skip trong môi trường hiện tại; dòng 4 phòng xa, nhưng owner corpus phải bảo đảm LF khi tạo |
| `risk_heldout_v2/cases.jsonl` (`FROZEN_SHA256`) | **Có** | `scripts/risk_heldout_v2.py:272` | dòng 3 (hiện **chưa tracked**, nhánh AI để untracked) |
| Checkout Windows hiện tại | — | working tree 488 tệp `w/crlf` do `core.autocrlf=true` cấp system | chỉ các tệp khớp mẫu được ép LF; còn lại giữ nguyên hành vi hiện tại |

Quy trình áp dụng (cần phê duyệt, chưa làm): (1) thêm tệp `.gitattributes`; (2) xác nhận `git diff` rỗng với tệp test (chỉ khác EOL) trước khi làm mới; (3) làm mới working copy **của riêng tệp đó** bằng checkout theo từng tệp; (4) chạy lại `test_legacy_evidence_integrity`. **Không** `git add --renormalize .`, **không** sửa test để bỏ kiểm tra toàn vẹn.

Chưa kiểm chứng: hành vi thực tế sau checkout lại (chưa chạy); bên ngoài repo công cụ checksum của DB owner.

---

## 4. Hợp đồng provenance Gemini (từ code thật)

### 4.1 Giá trị lấy từ code
| Mục | Nguồn thật | Giá trị |
|---|---|---|
| Model | `core/config.py:154` `model` (env `GEMINI_EMBEDDING_MODEL`) | `gemini-embedding-2` |
| Chiều | `config.py:156` `output_dimensionality`; `VectorNamespace.output_dimensionality: Literal[768]`; SQL `dimensions=768` | 768 |
| Input policy | `config.py:157` | `gemini-embedding-2-retrieval-v1` |
| Revision | `config.py:201` `model_revision` (env `GEMINI_EMBEDDING_MODEL_REVISION`, mặc định `None`) | không có ⇒ `not_reported` |
| Namespace ID | `VectorNamespace.namespace_id` = `payload_hash(namespace)` (SHA-256 JSON chuẩn tắc, 64 hex) | giá trị dev đã duyệt: `57c0396b…e22` (`scripts/phase3_live.py:68`) |
| Storage identity | `VectorNamespace.storage_version` | `legal-rag-storage-v1` |
| Trường định danh khác trong namespace | `embedding_generation`, `eligibility_policy_version`, `corpus_snapshot_sha256`, `input_set_sha256`, `approval_sha256`, `usable_input_tokens` | đều có sẵn |
| Corpus version (backend) | `REVIEW_CORPUS_VERSION`, tối đa 50 ký tự, `review_runs.corpus_version` | nhãn do backend đặt; SQL ép `metadata.corpus_version == run.corpus_version` ("Wrong corpus") |

Tôi **không** bịa: revision, segmenter, tên pipeline mới. Không dùng `embedding_pipeline`. `pipeline_version` (đã bắt buộc) lấy giá trị thật `legal-rag-storage-v1`. `namespace_id` 64 hex **không vừa** `corpus_version` (≤50), nên là trường riêng.

### 4.2 `ComponentMetadata` ≠ `MetadataEvent`
- `ComponentMetadata` = danh tính **tĩnh, khai trước khi gọi nhà cung cấp** (nằm trong event `start`, được parent ACK): stage, provider, pipeline_version, requested_model, dimension, corpus_version, input_policy_version, embedding_namespace_id.
- `MetadataEvent` = **vòng đời + kết quả**: `kind`, `operation_id`, `provider_attempt`, `outcome`, `reported_model`, `reported_revision`, `revision_status`, `artifact_digest`. Nhà cung cấp khai gì thì mới điền.
- Gemini finish: `reported_revision=None`; `provenance.py` hiện đã đặt `revision_status="not_reported"` khi có `requested_model` — **đã đúng quyết định owner, không cần đổi**. SQL đã bắt `revision_status='reported'` ⇔ có `reported_revision`.

### 4.3 Thay đổi thêm (additive)
Python (`ComponentMetadata`): thêm đúng **hai** trường `input_policy_version: Identifier|None`, `embedding_namespace_id: str|None (^[a-f0-9]{64}$)`. Validator embedding rẽ nhánh:
```python
if self.stage == "embedding":
    if self.provider == "gemini":
        need = ("requested_model", "dimension", "corpus_version", "input_policy_version", "embedding_namespace_id")
        forbid = ("segmenter_id", "segmenter_version", "embedding_revision")   # không bịa
    else:  # BKAI/resolver: giữ nguyên
        need = ("requested_model","requested_revision","corpus_version","preprocessing_version","segmenter_id","segmenter_version","dimension")
        forbid = ()
```
SQL (M3), trong khối `kind='start'`:
- thêm `'input_policy_version','embedding_namespace_id'` vào danh sách khóa cho phép (đây là thay đổi bề mặt duy nhất của whitelist);
- kiểm định dạng `embedding_namespace_id ~ '^[a-f0-9]{64}$'`;
- khối "Incomplete embedding identity": `CASE WHEN m->>'provider'='gemini'` yêu cầu `dimension='768'`, `requested_model`, `corpus_version`, `input_policy_version`, `embedding_namespace_id` và **cấm** `segmenter_*`, `embedding_revision`; nhánh còn lại **giữ nguyên chữ** của 0014 (BKAI + 40 hex);
- khối "Incomplete retrieval index identity" (khi có `embedding_model`): tương tự rẽ nhánh theo `provider`;
- không hard-code `gemini-embedding-2` trong SQL (chỉ app kiểm danh sách model cho phép) để đổi model không cần migration.

### 4.4 Bất biến phải giữ (không thay đổi)
ACK của parent trước I/O nhà cung cấp; fencing (`review_execution_is_current`, lease token, `lease_expires_at`); trần 8192 byte/event; whitelist khóa (chỉ +2 khóa); chặn chuỗi giống credential (`eyJ|sk-|sb_secret_|sb_publishable_`) và pattern `Identifier`; `Wrong corpus`; `candidate_call_id` chỉ cho `backend_validation`; ràng buộc `dimension∈{null,768}`; retrieval của resolver backend (`review_reports.py:63`, không có danh tính embedding) vẫn hợp lệ. Ngân sách/retry thuộc `GeminiRuntime`, không đổi. **Source identity**: danh tính nguồn pháp lý nằm ở citation/quote verification của backend, không thuộc provenance embedding — không bị đụng.

### 4.5 Test cần có (Phase III, TDD)
BKAI cũ vẫn lỗi khi thiếu segmenter; Gemini hợp lệ khi không segmenter/revision; Gemini bị từ chối nếu có `segmenter_id`/`embedding_revision`; `embedding_namespace_id` sai định dạng; khóa lạ vẫn bị từ chối; credential-shaped bị từ chối; smoke SQL của 0014 vẫn qua sau M3.

---

## 5. Phân loại blocker
**A — bắt buộc trước merge commit**
1. Tên/số M1–M2 (và dải cho M3): DB owner duyệt (mục 2). *Hoặc* owner ghi nhận bằng văn bản chấp nhận commit cục bộ-không-đẩy với trùng số 0004/0005 còn nguyên (README đã ghi UNRESOLVED).
2. `.gitattributes` được duyệt và áp dụng (mục 3), kèm `test_legacy_evidence_integrity` qua.
3. Kết quả kiểm thử sau thay đổi không có lỗi **mới** so với baseline đã ghi (144 lỗi môi trường backend + 3 legacy AI).

**B — trước khi bật Real AI (Phase III)**
1. M3 + sửa `provenance.py` cho Gemini (mục 4).
2. Quyền DB của child: không dùng service-role; cần vai trò chỉ-đọc hoặc retrieval qua parent.
3. Truyền tường minh cấu hình vào child (env rỗng, `PYTHON_DOTENV_DISABLED=1`).
4. Bridge báo cáo (severity, tóm tắt, rủi ro tổng, >30 finding, category, quote kèm tiêu đề).
5. Deadline mặc định 60 s so với 23–64 s đo được của RAG chưa tính OCR; lease 180 s.
6. `REVIEW_CORPUS_VERSION` ánh xạ với namespace Gemini (nhãn ≤50 ký tự).
7. 144 lỗi môi trường Windows của backend (ACL workspace…) khiến vùng worker/child không thể xác minh cục bộ ⇒ cần môi trường chạy được trước khi tin test worker.

**C — chỉ production/legal readiness**
Rate limit dùng chung nhiều instance (chính sách review), chính sách retention dữ liệu phái sinh, quyết định khai tử Trusted Resolver/BKAI, rà soát pháp lý nội dung báo cáo, đánh giá chất lượng retrieval trên tập mở rộng, nguồn corpus ngoài repo.

---

## 6. Điều kiện chính xác để tạo merge commit
Chỉ tạo khi **đủ tất cả**:
1. `MERGE_HEAD=522f913aa0ec59dac39df784aca38b5c68c8ff17` còn nguyên, `git ls-files -u` rỗng, HEAD vẫn `c09a8d9…`.
2. Một trong hai: (a) DB owner duyệt tên/số M1–M2 và việc đổi tên đã làm trong cùng merge (kèm sửa `test_legal_ingestion.py:804/812`, README, các tệp `migrations/tests/0004_legal_rag_*`); hoặc (b) owner ghi bằng văn bản chấp nhận trùng số trong commit cục bộ-không-đẩy.
3. `.gitattributes` đã duyệt, đã thêm; `git diff` không có thay đổi nội dung ngoài EOL.
4. Chạy lại offline: compile, Ruff, `pip check`, `git diff --cached --check`, toàn bộ pytest; **không có lỗi mới** ngoài 144 baseline môi trường + 3 legacy AI (đã giải thích); `test_legacy_evidence_integrity` qua.
5. Bảo toàn AI core vẫn đúng (17 tệp được bảo vệ IDENTICAL, 199/204) và backend (203/208 + 5 tệp chia sẻ đã giải).
6. Quét secrets trên diff staged sạch; không `.env`, artifact, dữ liệu hợp đồng thật.
7. Không route mới, không bật review API/flag, không runner migration, không đổi dự án Supabase.
8. Hai tài liệu Phase II + tài liệu này được stage; thông điệp commit nêu rõ SHA hai cha, tình trạng migration, và kết thúc bằng dòng ghi công của hệ thống.
9. Không push, không PR cho đến khi owner/DB owner chốt mục A.1.

## 7. Nhiệm vụ triển khai đầu tiên của Phase III
**TDD cho `ComponentMetadata` Gemini (Python-only, chưa SQL):** viết test thất bại trong `app/tests/test_review_provenance.py` (hoặc tệp mới cạnh nó) cho các ca ở 4.5, rồi thêm `input_policy_version`, `embedding_namespace_id` và nhánh validator theo `provider` trong `provenance.py`. Không chạm AI core, không chạm SQL, không gọi dịch vụ ngoài. Lý do: nhỏ nhất, cô lập, chặn mọi bước sau, và không cần số migration. M3 (SQL) làm ngay sau khi DB owner cấp dải số.

## 8. Giới hạn
- Chưa chạy gì trên DB; các truy vấn ở mục 2 chưa được thực thi và chữ ký hàm ở Q7 cần đối chiếu.
- `.gitattributes` đã kiểm bằng tệp tạm, **chưa** thêm vào cây và chưa thử làm mới checkout.
- Đếm "10 hàm" gộp 8 (0004) + 2 (0005); đã liệt kê tên đủ ở Q5.
- Phần "tài liệu nhắc tên 0004/0005" chỉ đếm bằng grep; chưa đọc từng tài liệu để phân biệt tên AI/tên backend.
