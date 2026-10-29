# Đề xuất lưu corpus pháp luật và embeddings

Ngày rà soát: 2026-10-27. Thiết kế/migration vẫn DRAFT, chỉ đã kiểm thử trên scratch local;
chưa được phê duyệt hoặc triển khai lên Supabase cloud.

Checkpoint 2026-10-29: [MVP implementation](MVP_IMPLEMENTATION.md) đã có interface đọc exact
cosine từ view verified-active, SDK mock/vector tổng hợp tests và chạy lại draft/smoke
nguyên bản trên validation PostgreSQL 17.11 + pgvector 0.8.2 local. Chưa có encoder,
ingest/hybrid/RAG hoặc cloud rollout. Không sửa draft để phù hợp interface/test.

## Trạng thái đề xuất

Người dùng đã chốt `bkai-foundation-models/vietnamese-bi-encoder`, 768 chiều, PostgreSQL +
pgvector cho semantic retrieval luật tiếng Việt. Dev hiện dùng D-16 cho Gemini Vision OCR,
khác lịch sử D-16 embedding và AGENTS; cần trưởng nhóm cấp decision ID riêng. Không tự
xóa quyết định OCR hoặc xem baseline cũ `dangvantuan/vietnamese-embedding` là alias.
Tên `dek21` trong README cũ chưa truy được model/revision gốc; không coi là alias của BKAI.

Revision cụ thể, segmenter, corpus/chunking, schema dưới đây và quyền ingest **chưa được duyệt**.
Migration [0003 nháp](../../backend/migrations/drafts/0003_legal_vector_corpus.sql) nằm trong `drafts`.
Checkpoint thiết kế gốc không triển khai runtime. Interface retrieval prototype 2026-10-29
được ghi riêng ở trên; không có embedding dependency/encoder hoặc legal HTTP endpoint mới.

## Pipeline thống nhất cho corpus và query — đề xuất

[Model card của BKAI](https://huggingface.co/bkai-foundation-models/vietnamese-bi-encoder) yêu cầu
word segmentation trước khi dùng trực tiếp Sentence-Transformers. Model card ghi 768 chiều, mean pooling,
`max_seq_length=256`; widget của nhà cung cấp có bước tách từ riêng, không được suy ra SDK trực tiếp cũng có.

Đề xuất một hàm tiền xử lý dùng chung ở phía AI, có test và version rõ ràng:

1. Giữ nguyên nguồn luật và `chunk_text` để trích dẫn; hash SHA-256 của chunk tính từ UTF-8 nguyên bản.
2. Tạo bản dùng để encode: Unicode NFC, chuẩn hóa khoảng trắng; giữ dấu tiếng Việt, số điều/khoản,
   phủ định và ký hiệu có ý nghĩa. Không tự lowercase hoặc bỏ dấu.
3. Word segmentation bằng **cùng một segmenter và phiên bản** cho ingestion/query. Đề xuất đánh giá PyVi
   trước, đối chiếu underthesea/RDRSegment trên văn bản luật; chưa cài hoặc tự chốt thư viện.
4. Tokenize bằng tokenizer của revision BKAI đã pin. Chunk theo điều/khoản, chia tiếp nếu vượt 256 token
   **kể cả special tokens**; không dựa vào số ký tự/từ hoặc âm thầm truncate. Query dài cần chính sách
   từ chối/chia query do nhóm AI thống nhất. Lưu `input_token_count` cho chunk.
5. Mean pooling theo model, đề xuất L2 normalize cả corpus và query; kiểm tra 768 số hữu hạn,
   norm khác 0 và xấp xỉ 1. SQL nháp dùng tolerance 0.001, cần nhóm xác nhận.
6. Ghi full Git commit SHA 40 ký tự vào `model_revision`, không dùng `main`/tag thay đổi được.
   Chưa chọn SHA mặc định. `preprocessing_version` ràng buộc cấu hình normalization, segmenter/version,
   tokenizer/Sentence-Transformers/runtime, pooling, chunking/overlap. Không tái sử dụng version khi đổi pipeline.
7. Query luôn pin `corpus_version`, model ID/revision, preprocessing và segmenter/version khớp dữ liệu.
   Thay pipeline hoặc nội dung phải re-embed snapshot ở corpus version mới; không trộn không gian vector.

Đây là hợp đồng xử lý được đề xuất, chưa có bằng chứng chất lượng retrieval trên dữ liệu SafeNest.
Schema kiểm tra kiểu/hash/liên kết; không chứng minh vector thật sự do model tạo, nguồn chính thống,
token count chính xác hay đã được người có chuyên môn pháp lý duyệt.

## Ba bảng và quan hệ

| Bảng | Nội dung và ràng buộc chính |
| --- | --- |
| `legal_documents` | UUID PK; số/tên/cơ quan/URL nguồn HTTPS; SHA-256 nguồn; ngày ban hành/hiệu lực; corpus version; trạng thái pháp lý; reviewer UUID FK Auth và thời điểm duyệt; unique số văn bản + cơ quan + corpus version. |
| `legal_chunks` | UUID PK; FK kép document ID + corpus version; điều/khoản, thứ tự >=0, văn bản nguyên gốc, metadata object; hash tự tính; unique document + thứ tự; FTS `simple` generated. |
| `legal_chunk_embeddings` | UUID PK; FK kép mở rộng chunk ID + corpus version + hash; `extensions.vector(768)`; model cố định; revision SHA; preprocessing/segmenter/version; token count 1–256; unique chunk + revision + preprocessing. |

Chi tiết trường tại [DATABASE §6](../architecture/DATABASE.md#6-legal-corpus-and-vector-search).
Không có FK đến contracts hay owner hợp đồng. Reviewer FK chỉ ghi người chịu trách nhiệm corpus.
Không dùng `ON DELETE CASCADE`; hạn chế xóa để bảo vệ trích dẫn và provenance.

Mỗi nguồn là snapshot: bắt đầu `draft`, nguồn/metadata bất biến, chỉ status/verification được cập nhật.
Muốn sửa nguồn hoặc tái chunk phải tạo corpus snapshot mới. Chunk/vector không UPDATE; có thể xóa/thêm
trong draft, xóa vector trước chunk vì FK. Rời draft không quay lại draft; guard khóa hàng document
để tuần tự hóa ghi child với publish. Sau xác minh không thêm/sửa/xóa child, kể cả khi đổi sang repealed.
Muốn bổ sung revision embedding cho snapshot đã đóng cũng cần corpus version mới trong thiết kế này.
Chính sách bất biến này là **đề xuất cần duyệt**, không phải nghiệp vụ đã triển khai.

Nguồn phải được đối chiếu theo [D-12](../architecture/DECISION_LOG.md) trước `verified_active`.
URL HTTPS/hash/verified_by không thay việc kiểm tra hiệu lực, sửa đổi, nguồn chính thức và tư cách reviewer.
Chưa có allowlist hostname nguồn, corpus khởi đầu hoặc tài khoản ingest/reviewer được phê duyệt.

## Index và truy xuất — chưa triển khai RAG

- B-tree corpus/status, reviewer FK, document/điều/khoản và corpus/revision/preprocessing.
  Unique indexes đồng thời hỗ trợ FK từ chunk và embedding.
- GIN `search_vector` dùng PostgreSQL `simple`: tạo candidate keyword, không phải BM25 hoặc bộ tách từ
  tiếng Việt. Query keyword phải dùng cùng text-search config; số điều/khoản có trường riêng.
- Đề xuất prototype dùng cosine `<=>` và **exact nearest-neighbor** sau filter corpus/pipeline.
  Dùng schema-qualified operator khi search_path không chứa extensions. Chưa tạo hàm retrieval/RPC.
- Chưa tạo HNSW/IVFFlat: cần benchmark dữ liệu, top-k, recall/latency và kế hoạch chia pipeline trước.
  Có thể bổ sung migration HNSW với `vector_cosine_ops`, partial index theo pipeline đã chốt; ANN có
  đánh đổi recall và filter cần đo thực tế. Không lập một index chung cho vector không tương thích.

[pgvector upstream](https://github.com/pgvector/pgvector) hỗ trợ exact/cosine và ANN; 768 chiều tương thích
với vector. Chưa kiểm tra extension/version đang cài trên project cloud hoặc đo RAM/latency thực tế.
Hybrid fusion/ranking, ngưỡng điểm, active corpus và chính sách luật có hiệu lực theo ngày hợp đồng còn chờ chốt.

## Quyền truy cập và ranh giới dữ liệu

- Bật RLS ở cả ba bảng; không tạo policy client; revoke mọi quyền bảng của PUBLIC, anon,
  authenticated và service_role. Owner thực hiện curation tạm thời; chưa cấp quyền ghi cho backend.
- Backend service_role chỉ SELECT `legal_retrieval_embeddings`: owner-access view với `security_barrier`,
  lọc `legal_status='verified_active'`, không đưa reviewer ID/thời gian hoặc arbitrary JSON metadata ra view.
  View join đúng corpus/hash. Có thể trả nhiều corpus/pipeline; backend tương lai phải filter rõ phiên bản.
- View cố ý dùng quyền owner, không đặt `security_invoker=true`: caller không có quyền bảng nền.
  RLS không ngăn owner/service role có BYPASSRLS; ACL và view là ranh giới cho role ứng dụng ở thiết kế này.
  Kiểm tra lại default privileges/role memberships thực tế trước áp dụng. Browser không được SELECT view.
- `verified_active` không tự giải quyết phạm vi hiệu lực theo thời điểm: trả ngày hiệu lực để pipeline tương lai
  áp chính sách đã duyệt. Không tự gọi luật hết hiệu lực theo contract date là còn áp dụng.
- Chỉ ingest văn bản pháp luật công khai đã biên tập/kiểm duyệt, không đưa PII vào metadata.
  `public` là tên schema PostgreSQL, không có nghĩa cấp quyền công khai cho mọi người.
- Hợp đồng, OCR, báo cáo và embeddings từ hợp đồng riêng tư phải dùng cấu trúc riêng có verified owner,
  kiểm tra ownership/deletion; không tạo ở 0003. Xóa hợp đồng phải xóa dữ liệu phái sinh của hợp đồng,
  không xóa corpus luật dùng chung. Không log query chứa nội dung hợp đồng hoặc vectors của hợp đồng.

## Kiểm tra và giới hạn

0001/0002 trong repo chưa có ba bảng legal hoặc extension vector; không sửa hai migration này.
Draft dừng nếu tên bảng/view trùng hoặc vector extension đang nằm ngoài schema `extensions`;
không nâng cấp/di chuyển extension hoặc dùng `IF NOT EXISTS` cho bảng để che lệch schema.
DDL chạy trong transaction, không có seed và không thay đổi Auth, Storage, grants/RLS của bảng cũ.

[Smoke test](../../backend/migrations/tests/0003_legal_vector_corpus_smoke.sql) chuẩn bị cho database local
dùng thử: SHA chunk, FK corpus/hash, unique chunk, sai dimension/zero vector, publication cần reviewer,
guard bất biến, exact cosine và view/grants với service_role/anon/authenticated; toàn bộ fixture rollback.
Các phần bảo vệ được kiểm tra riêng:

- **ACL:** kiểm tra quyền bảng/cột, quyền PUBLIC và view; các role ứng dụng đọc bảng nền phải bị
  từ chối với SQLSTATE 42501, không coi lỗi này là bằng chứng lọc hàng của RLS.
  Duyệt đủ 25 cột của view: phát hiện grant SELECT trực tiếp/PUBLIC/kế thừa và quyền toàn view;
  service_role đọc từng cột, anon/authenticated đọc từng cột phải bị từ chối.
- **View:** draft/repealed không xuất hiện; chỉ năm chunk của nguồn `verified_active` được đọc,
  không có trường reviewer hoặc metadata nội bộ trong response của view.
- **RLS:** tạo role probe NOLOGIN/NOSUPERUSER/NOBYPASSRLS/NOINHERIT trong transaction test,
  cấp SELECT chỉ cho role probe, xác nhận `row_security_active` và kết quả 0 hàng trên cả ba bảng
  dù fixture verified/draft tồn tại. Không đổi grants của role ứng dụng, không thêm policy cho phép.
- **Cosine:** vector tổng hợp 768 chiều cho similarity 1, 0.8, 0, -1 (distance 0, 0.2, 1, 2),
  sai số tối đa 0.000001; kiểm tra toàn bộ thứ tự và tie-break theo chunk index/UUID qua view backend.
  Dùng sequential scan cho exact search; đây không phải đánh giá chất lượng model BKAI.
- **Rollback:** sau `ROLLBACK`, mở transaction READ ONLY và kiểm tra bằng owner không bị RLS lọc:
  không còn hàng legal, fixture Auth hoặc role probe. Không dùng DELETE để làm sạch cho test đạt.

Test yêu cầu database thử nghiệm mới với Auth/listings/contracts/legal trống, không chạy song song,
owner có CREATEROLE, và opt-in `safenest.test_environment=disposable_local` trước khi tạo fixture.
Opt-in chỉ là xác nhận của người chạy, không tự phát hiện server local/cloud; phải kiểm tra kết nối trước.
Không chạy file này trên hosted dev: nó chèn Auth UUID giả chỉ dành cho database local bỏ được.

**Bằng chứng PostgreSQL local do người dùng xác nhận ngày 2026-10-27:** 0001 → 0002 → draft 0003
đã chạy trên PostgreSQL **17.11**, pgvector **0.8.2**, scratch project
`safenest-vector-scratch`. Smoke test mới nhất đạt cosine similarity/thứ tự, FK, UNIQUE,
ACL 25 cột, RLS, lọc verified_active và rollback sạch. Fixture wrong-corpus dùng index 99
để tránh UNIQUE che FK 23503. Helper giữ EXECUTE và bỏ GRANT USAGE thừa trên pg_temp;
cơ chế USAGE của cùng phiên và các assertion quyền helper vẫn được kiểm tra.
Đây là kết quả người dùng báo lại, không phải agent chạy lại PostgreSQL hoặc xác nhận cloud.

Kiểm tra tĩnh gần nhất: pglast 7.21 phân tích SQL draft (27 câu lệnh, 3 khối PL/pgSQL),
smoke test (67 câu lệnh, 14 khối PL/pgSQL) và 22 chuỗi SQL kiểm tra lỗi bên trong test.
Dùng parser đã có trong thư mục tạm, không thêm dependency vào dự án.
Các biểu thức vector tổng hợp cũng được đối chiếu dimension/norm/similarity/thứ tự bằng Python,
không thực thi SQL. File test và tài liệu không có lỗi whitespace trong diff.

Kiểm tra bàn giao ngày 2026-10-27: **240 test backend giả lập đạt**, Ruff/pip check đạt;
pytest tắt cache và dotenv thật, còn một cảnh báo deprecation TestClient. Chi tiết tại
[WEEK1_STATUS.md](WEEK1_STATUS.md). Không chạy lại SQL/migration trong đợt bàn giao.

Docker/Supabase CLI hiện có trên máy theo thông tin người dùng; sandbox agent từng không có quyền
truy cập Docker local. Kết quả local của người dùng không chứng minh grants/RLS trên cloud,
race publication, kế hoạch truy vấn, chất lượng model hoặc retrieval production. Không có vector BKAI
thật được tạo ở smoke test; chỉ dùng vector tổng hợp. 0003 vẫn cần duyệt schema/quyền/pipeline.

## Triển khai an toàn sau khi được duyệt

1. Nhóm AI/nhóm trưởng duyệt revision, segmenter/pipeline, chunk/token budget, normalization/cosine,
   corpus/version, nguồn chính thức/reviewer, quyền ingest, snapshot lifecycle và chính sách hiệu lực.
2. Review SQL/security; kiểm tra metadata schema hiện tại, PostgreSQL/pgvector version và schema extension
   trên đúng môi trường đã cho phép. Dừng nếu object trùng; không chạy lại 0001/0002 đã áp dụng.
3. Trên Supabase local mới, bỏ được, áp dụng 0001 → 0002 → bản nháp 0003 bằng owner có CREATEROLE,
   kiểm tra đúng kết nối local và các bảng trống, sau đó chạy toàn bộ file trong một phiên psql mới:

   ```powershell
   psql -X --dbname '<LOCAL_DATABASE_CONNECTION>' --set ON_ERROR_STOP=1 --command "SET safenest.test_environment = 'disposable_local';" --file .\migrations\tests\0003_legal_vector_corpus_smoke.sql
   ```

   Chạy từ `backend`; dùng kết nối local của người thực hiện, không lưu mật khẩu vào file/repo.
   Không thêm `--single-transaction` và không chỉ chạy phần fixture: cần thực hiện cả kiểm tra sau rollback.
   Role probe và grants của nó cùng rollback; không cần mở quyền cho các role ứng dụng để chạy test.
   Test hai phiên đồng thời cho publication/child writes và đo query plan riêng trước khi duyệt rollout.
4. Khi được phê duyệt, kiểm tra số 0003 chưa bị dùng, chuyển SQL đã duyệt từ `drafts` ra migrations,
   lấy file `.sql` nguyên bản. Backup theo quy trình nhóm, kiểm tra đúng hostname/project dev bằng metadata.
5. Chỉ người được phép áp dụng 0003 một lần trên dev qua SQL Editor hoặc psql. Dùng cả file transaction,
   không dán SQL đã qua định dạng Markdown. Kiểm tra các bảng/view/RLS/ACL và schema-cache reload.
   Nếu lỗi, dừng/rollback và điều tra; không drop bảng hoặc nới quyền để bỏ lỗi.
6. Chưa ingest thật ở migration. Sau phê duyệt riêng mới nạp corpus pháp luật, xác minh nguồn và quyền
   truy cập, benchmark retrieval, rồi quyết định ANN/pipeline ở tác vụ sau. Không tạo hợp đồng/tài khoản từ SQL này.
