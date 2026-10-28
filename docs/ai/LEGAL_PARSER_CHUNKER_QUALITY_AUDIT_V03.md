# Legal Parser & Chunker Quality Audit v0.3

**Ngày chạy:** 2026-10-28. **Phạm vi:** 1.000 content rows đầu tiên của
`th1nhng0/vietnamese-legal-documents` tại commit
`8977887f17be2defae4c5171d55562e1cde7d695`. Đây là audit kỹ thuật trên
mẫu có giới hạn, không phải ground truth, xác nhận hiệu lực pháp luật hay benchmark toàn dataset.

## Bằng chứng và cách đọc số liệu

- Baseline: `backend/.tmp-legal-corpus-v02-final/` (Pipeline/Chunker v0.2.1, Parser v0.4).
- Sau sửa: `backend/.tmp-legal-corpus-v03-final/` (Pipeline/Chunker v0.3, Parser v0.4.1).
- HTML nguồn: `backend/.tmp-legal-corpus-v02-final/source_snapshots.sqlite`, lấy lại từ cùng
  revision, 1.000/1.000 ID và SHA-256 khớp checkpoint baseline. Mẫu HTML trong tests
  giữ nguyên bytes và hash nguồn. Snapshot là artifact local, không đưa toàn bộ vào Git.
- Báo cáo máy đọc được: `LEGAL_PARSER_CHUNKER_QUALITY_AUDIT_V03.json`. Mỗi mã có số
  document duy nhất, tỷ lệ trong nhóm, ID/hash, source block và đoạn HTML thật. Các mã
  có thể cùng xuất hiện trên một document, nên không cộng số mã để suy ra tổng documents.
- `source_alignment` reparse HTML đã pin rồi so với text/spans của artifact mới. Nó chứng
  minh tính nhất quán của pipeline với parser hiện tại, **không** chứng minh parser đã đọc
  chính xác toàn bộ HTML hoặc hiểu đúng quy phạm.

## 790 văn bản quarantine: nguyên nhân trước/sau

| Cổng | Trước | Sau | Phần của mẫu |
| --- | ---: | ---: | ---: |
| Parser needs review | 532 | 532 | 53,2% |
| Chunk validation needs review | 176 | 176 | 17,6% |
| Parser rejected | 82 | 82 | 8,2% |
| Tổng quarantine | 790 | 790 | 79,0% |

### Parser review: 532 documents

| Warning code | Trước | Sau | Tỷ lệ trong 532 trước | Chẩn đoán |
| --- | ---: | ---: | ---: | --- |
| `table_parse_uncertain` | 430 | 430 | 80,8% | Parser giữ hàng/ô nhưng không biết chắc bảng là trình bày hay dữ liệu quy phạm. |
| `multiple_document_scopes_detected` | 180 | 188 | 33,8% | Có quy định/quy chế đính kèm; scope cần duyệt. Tăng 8 nhờ phát hiện tiêu đề dài. |
| `no_article_detected` | 61 | 61 | 11,5% | Một phần HTML chỉ có tiêu đề hoặc văn bản không chia Điều; không được đoán cấu trúc. |
| `duplicate_article_number_within_scope` | 48 | 41 | 9,0% | 7 văn bản được tách đúng scope; 41 còn lại cần xem HTML/quan hệ. |
| `inferred_quote_boundary_before_new_amendment` | 21 | 21 | 3,9% | Quote trước chỉ dẫn sửa đổi mới không có ranh giới đủ rõ. |
| `quoted_point_parent_unresolved` | 18 | 18 | 3,4% | Có điểm được trích dẫn trực tiếp, không có khoản trích dẫn làm cha. |
| `unclosed_amendment_quote` | 13 | 13 | 2,4% | Quote chưa đóng rõ trong nguồn hoặc parser chưa xác định được. |

**HTML đối chiếu:** ID `0b4449c0-7697-11f1-8932-e3b9843b9274` có bảng đầu trang
không viền chứa cơ quan ban hành và bảng sau đó chứa `Hệ số nhuận bút`, `0,3`.
Cùng một document có cả bảng trình bày lẫn bảng số liệu; vì vậy bỏ mọi warning bảng
theo `border=0`/class sẽ làm mất cổng kiểm tra quan trọng. ID `101074` chỉ có một
block tiêu đề “Quyết định ban hành Quy định việc đánh giá, nghiệm thu...” trong HTML
496 ký tự; không có Điều để chunker tự dựng. ID `119330` chứa đoạn quote
`“c) Tiền ăn ... tối đa không quá 15 ngày ...”` sau chỉ dẫn sửa đổi điểm c;
không có quoted clause tương ứng, nên quan hệ cha vẫn unresolved.

### Chunk review: 176 documents

| Code | Documents | Tỷ lệ trong 176 | Chẩn đoán |
| --- | ---: | ---: | --- |
| `CHUNK_REQUIRES_REVIEW` | 143 | 81,2% | Mã tổng hợp, đồng xuất hiện với cấu trúc chưa phân loại. |
| `UNKNOWN_NODE_IN_CLAUSE` | 143 | 81,2% | Đoạn trong Khoản chưa chắc là phần tiếp nối hay nhánh mới. |
| `TOKEN_LIMIT_NO_SAFE_LEGAL_BOUNDARY` | 49 | 27,8% | Đơn vị dài, không có ranh giới pháp lý đủ an toàn để chia theo tokenizer. |
| `UNRESOLVED_STRUCTURE` | 45 | 25,6% | Nội dung chưa phân loại được giữ trong technical chunk. |
| `POINT_WITH_REQUIRED_CONTEXT_EXCEEDS_TOKEN_LIMIT` | 13 | 7,4% | Điểm và context bắt buộc cùng vượt 256 tokens; không truncate. |

**HTML đối chiếu:** ID `100019` có `I. Đối tượng áp dụng`, `II. Mức hỗ trợ`,
`III. Thủ tục thực hiện` xen giữa các Khoản. ID `100164` có bullet mức phụ cấp
`20,3`, `18,6`, `17,6` và điều kiện `không quá 22 người`, cùng đoạn chuyển tiếp
`Riêng năm 2015`. Chunker giữ các chuỗi này trong `source_text` nhưng vẫn để
document ở `chunk_needs_review`; nối bullet/tiêu đề bằng suy đoán có thể đổi nghĩa.
Mã token limit là chẩn đoán ở cấp chunk, không có source block đơn lẻ; đoạn HTML
minh họa trong JSON là ngữ cảnh, không được coi là chứng minh đúng điểm cắt.

### Parser rejected: 82 documents

82/82 có `empty_source_content` (100% nhóm). HTML của ID `103512` là trang với
`<body> </body>` không có chữ có nghĩa. Đây là vấn đề dữ liệu nguồn trong snapshot;
không có căn cứ để tạo chunk. Không có lỗi pipeline exception trong mẫu này.

## Sửa lỗi có bằng chứng

1. **Attached regulation có tiêu đề dài.** HTML ID `103223` chứa `QUY ĐỊNH CƯỚC
   VẬN TẢI ...`, ngay sau là `(Kèm theo Quyết định số 06/2016/QĐ-UBND ...)`, rồi
   Điều 1 của phần đính kèm. Parser v0.4 chỉ nhận `QUY ĐỊNH` đứng riêng và cụm
   `ban hành kèm theo`, nên báo Điều 1 trùng trong `main`. v0.4.1 nhận tiêu đề
   bắt đầu bằng `QUY ĐỊNH`/`QUY CHẾ`/`ĐIỀU LỆ` khi có chỉ dẫn đính kèm gần đó;
   các Điều chuyển sang scope đính kèm. 7/48 duplicate warnings biến mất; 8
   scope warnings mới xuất hiện (7 chuyển từ duplicate, 1 là ID `77054` đã có
   warning khác). Tất cả vẫn review. Regression dùng HTML bytes/hash của ID
   `103223` và đòi hai Điều 1 khác scope, đồng thời đòi status `NEEDS_REVIEW`.
2. **Parent context integrity.** Validator trước đây kiểm child source text/spans,
   chưa kiểm text của parent. Test cố tình đổi `20,3` thành `20,8` trong parent
   của HTML ID `100164`; trước sửa không phát hiện, sau sửa trả
   `PARENT_SOURCE_TEXT_MISMATCH` và giữ `NEEDS_REVIEW`. Validator nay còn kiểm
   block/span/node/scope của parent. Chunker version tăng để tránh lẫn artifact.
3. **Manifest provenance.** `run_manifest.json` từng ghi cứng Parser v0.4 dù
   1.000 `documents.jsonl` records và fingerprint thuộc v0.4.1. Regression
   tái hiện mismatch; pipeline nay dùng `PARSER_VERSION` cho cả fingerprint và
   manifest. Manifest v0.3 của lần chạy được ghi lại atomically sau khi xác
   nhận cả 1.000 records có Parser v0.4.1 và fingerprint khớp checkpoint.
   Công cụ so sánh nay fail closed nếu manifest/parser version lệch document
   records. Không sửa source, chunks, trạng thái hay metrics.
4. **Không nới cổng review.** Regression trên HTML số liệu `0b4449...`, quoted
   point `119330`, đoạn La Mã `100019` và bullets `100164` xác nhận các nguồn
   này còn bị chặn, dữ liệu và phủ định/số liệu không bị bỏ.

## Kết quả chạy lại và kiểm tra artifact

| Chỉ số | v0.2.1 | v0.3 |
| --- | ---: | ---: |
| Metadata rows quét | 171.556 | 171.556 |
| Content rows quét / join theo ID | 1.000 / 1.000 | 1.000 / 1.000 |
| Conflict ID trong 1.000 content rows | 0 | 0 |
| Chunked / parser review / chunk review / reject | 210 / 532 / 176 / 82 | 210 / 532 / 176 / 82 |
| Parent contexts / child chunks | 661 / 997 | 661 / 997 |
| Checkpoint skipped khi resume 100 → 1.000 | 100 | 100 |
| Parser xử lý trong lượt resume | 900 | 900 |
| Thời gian lượt resume | 194,563 s | 184,421 s |
| Tốc độ parser lượt resume | 4,63 doc/s | 4,88 doc/s |
| Pipeline exceptions | 0 | 0 |

ID, source SHA-256 và dataset revision trùng ở 1.000/1.000 documents. Không có
document đổi terminal status. Reparse snapshot v0.3 rồi kiểm 210 documents đã
chunk, 997 children và 661 parents: 0 source text/span/block mismatch. Export
audit v0.3 trả `issues={}` và 0 chunk production-citable. Đây là self-consistency,
không phải semantic accuracy. Các JSONL mẫu nằm ở
`backend/.tmp-legal-corpus-v03-final/{documents,parent_contexts,retrieval_chunks,quarantine,errors}.jsonl`;
`metrics.json`, `metrics_sample_100.json` và `chunk_quality_report.json` cùng thư mục.
Mẫu giới hạn 1.000 content rows, không chứng minh join/missing-ID cho toàn dataset.
Lượt chạy dùng tokenizer/word segmentation đã pin để kiểm input length, không tải
model weights hay tạo vectors: 744 logical chunks được token-check, 750 segment
candidates đều ≤256 tokens; 253 logical chunks chưa xác minh token count và các
case vượt ngưỡng không có ranh giới an toàn vẫn bị chặn. Đây không phải benchmark model.

Lượt v0.3 có fingerprint mới; checkpoint khác version bị từ chối trong test.
SQLite và JSONL v0.2.1/v0.3 nằm ở hai thư mục khác nhau. Baseline từng đo peak
process-tree working set khoảng 2.795 MiB; lượt v0.3 có quan sát tức thời khoảng
1.099 MiB trong giai đoạn 100 records, **không có peak RSS được ghi tự động**.
Không dùng chênh lệch thời gian trên hai lượt để kết luận cải thiện throughput.

## Kiểm thử thực tế

- `python -m pytest -v`: 295 passed, 1 warning từ Starlette TestClient
  (Streamlit optional extra đã được cài trong môi trường chạy này).
- `python -m ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py`:
  pass. `python -m pip check`: không có broken requirements. `git diff --check`: exit 0.
- Streamlit `AppTest` tự động chuyển từ document `chunked` sang
  `chunk_needs_review`, 0 exception; thông báo quarantine trên trường hợp sau
  là chủ ý. Form không được submit thay người duyệt. Test UI sẽ skip nếu optional
  Streamlit extra chưa được cài.
- `scripts.legal_source_snapshot` HF smoke: lấy 10 content rows trên cùng pinned
  revision vào SQLite. Regression kiểm local snapshot revision/conflicting ID.
- Regression HTML thật dùng SHA-256 của 5 documents: bảng số liệu, attached scope,
  unclassified prose, bullets và quoted point. Chưa có reviewer độc lập nào ký
  duyệt semantic accuracy.

## Local Legal Chunk Inspector trên Windows

Từ PowerShell trong `backend`:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m pip install -r requirements-legal-inspector.txt
.\.venv\Scripts\python.exe -m streamlit run scripts\legal_chunk_inspector.py --server.address 127.0.0.1 --server.port 8501 -- --output-dir .tmp-legal-corpus-v03-final --source-db .tmp-legal-corpus-v02-final\source_snapshots.sqlite --reviews-file .tmp-legal-corpus-v03-final\human_chunk_reviews.jsonl
```

Inspector đọc checkpoint SQLite ở chế độ read-only. Nó so hash của HTML với
checkpoint và snapshot trước khi hiển thị, cho chọn document/status, xem HTML
nguyên bản, parser blocks có highlight, chunks, parent contexts, source spans,
metadata và warnings/quarantine. HTML hiện tối đa 200.000 ký tự trên màn hình;
nút tải cung cấp đầy đủ bytes nguồn. Với document `chunk_needs_review`, UI
reparse và tạo **technical preview** bằng version hiện tại; preview không được
ghi vào corpus. Document parser review/reject không được chunk tự động.

Form human review ghi `human_chunk_reviews.jsonl` độc lập với corpus: reviewer,
document/chunk ID, source hash, dataset/parser/chunker version, sáu đánh giá
`pass/fail/uncertain/not_applicable`, ghi chú và timestamp. Schema chỉ có
`observation_only`; nhấn lưu không đổi eligibility, legal status hay corpus
approval. Không tạo review giả trong lần audit này.

Nếu thiếu snapshot, cài optional dependencies từ `requirements-legal-corpus.txt`
và tạo lại bằng PowerShell:

```powershell
.\.venv\Scripts\python.exe -m scripts.legal_source_snapshot --source huggingface --dataset th1nhng0/vietnamese-legal-documents --revision 8977887f17be2defae4c5171d55562e1cde7d695 --max-documents 1000 --output .tmp-legal-corpus-v02-final\source_snapshots.sqlite
```

Nếu báo hash mismatch, kiểm tra lại
revision và source DB; không bỏ qua kiểm tra. Nếu document không có chunk,
xem quarantine codes và parser warnings trước. Có thể tái tạo báo cáo JSON bằng
`python -m scripts.legal_quality_audit_v03 --before ... --after ... --source-db ... --output ...`.

## Blockers và bước tiếp theo

- 430 table warnings, 143 unclassified clause cases, 49 token-limit cases,
  41 duplicate article warnings còn unresolved. Cần phân mẫu có chủ đích và
  hai người đánh giá HTML/chunk độc lập trước khi sửa hoặc mở eligibility.
- Chưa có human-approved gold; số review được ghi bởi người trong lượt này là 0.
  Reviewer ID của Inspector là tự khai trên máy local, chưa có xác thực hay
  adjudication. Không thể tính semantic fidelity/precision từ chính
  parser/chunker output.
- Chưa xác minh hiệu lực từng văn bản, chưa duyệt legal corpus. Không tạo
  embeddings, không index production, không viết Supabase hay migration.
- `DATABASE.md` ghi vector design “Approved (D-16)” nhưng D-16 trong
  `DECISION_LOG.md` là OCR Gemini Vision; `AGENTS.md` coi vector design là đề
  xuất. Theo thứ tự ưu tiên nguồn, không coi vector schema/embedding là đã duyệt.
