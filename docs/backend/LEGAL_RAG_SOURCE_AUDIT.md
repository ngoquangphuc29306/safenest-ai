# Legal RAG — Source & Citation Eligibility Audit (chỉ đọc)

Phạm vi: Supabase Cloud (project có 16 migration `mvp_*`; xác định qua số liệu khớp: 20 văn bản, 5.548 chunks,
1.688 contexts, 5.548 embeddings, 1 namespace). Không ghi dữ liệu, không gọi Gemini, không tạo review.
Đối chiếu nguồn chính thức: tải PDF Công báo (`congbao.chinhphu.vn`) về thư mục tạm, trích xuất bằng PyMuPDF.

## 1. Nguyên nhân gốc: có HAI lớp chặn độc lập

**Lớp 1 — `independent_citation_eligible=false` (5.548/5.548).** Do chính sách `legal-rag-eligibility-v2`
(`legal_corpus_activation.py`), không phải do dữ liệu hỏng. Mã chặn lưu trong
`payload.request.activation_decision.citation_blocked_reason_codes`:

| Mã chặn | Chunks | Văn bản | Ý nghĩa |
|---|---|---|---|
| `PARENT_EXPANSION_REQUIRED` | 4.520 | 19 | Khoản/điểm không được trích đứng một mình; phải kèm ngữ cảnh cha |
| `CONTEXT_REVIEW:UNKNOWN_CONTEXT_REVIEW` | 2.431 | 20 | Parser gắn cờ review ngữ cảnh, mã chưa được định nghĩa → fail closed |
| `AMENDMENT_CONTEXT_REQUIRED` | 1.201 | 15 | Điều/khoản liên quan văn bản sửa đổi |
| `REVIEW:UNKNOWN_CONTEXT_REVIEW` | 1.133 | 20 | như trên, mức chunk |
| `HEADING_ONLY_CONTEXT` | 878 | 20 | Chunk chỉ là tiêu đề |
| `NON_PROVISION_UNIT` | 807 | 20 | Không phải điều/khoản/điểm |
| `AMENDED_PROVISION_REQUIRES_VERSION_BUNDLE` | 794 | 6 | Điều bị sửa đổi; cần bộ phiên bản hợp nhất |
| `AMENDMENT_CONTEXT_REQUIRES_VERSION_BUNDLE` | 414 | 14 | |
| `CONTEXT_REVIEW:PARSER_NODE_REVIEW` / `REVIEW:PARSER_NODE_REVIEW` | 330 / 107 | 13 | |
| `QUOTED_PROVISION_NOT_CONSOLIDATED` | 279 | 12 | Đoạn trích trong văn bản sửa đổi |
| `AMENDMENT_INSTRUCTION_NOT_STANDALONE` | 135 | 14 | |
| còn lại (`OVERSIZE_UNSPLITTABLE`, `CONTEXT_DEPENDENCY_REVIEW`) | ≤ 5 | ≤ 4 | |

2.025 chunks chỉ có **đúng một** mã chặn (thường là `PARENT_EXPANSION_REQUIRED`) và `review_status=CLEAR`.
Ví dụ Điều 328 BLDS 2015 và các khoản của Điều 172 Luật Nhà ở 2023: mã duy nhất là `PARENT_EXPANSION_REQUIRED`,
`review_required=false`. Không chunk nào đạt `independent_citation_eligible=true`. Có 413 chunks không cần ngữ cảnh cha, không cần xử lý sửa đổi và không bị review
(`requires_parent_expansion=false`, `requires_amendment_context=false`, `review_required=false`); chúng bị chặn chỉ vì là
tiêu đề (`HEADING_ONLY_CONTEXT`, 413) hoặc không phải điều/khoản/điểm (`NON_PROVISION_UNIT`, 367) — đúng thiết kế, không phải điều luật.

**Lớp 2 — Report Bridge loại bỏ MỌI tham chiếu pháp luật, bất kể eligibility.** Tại sao 24 đoạn truy xuất mà báo cáo
không hiển thị nguồn:
- `validate_reference_context` (`legal_retrieval.py`) cho phép đoạn "đã kiểm tra nguồn" làm *reference context chưa xác minh*
  mà không cần `independent_citation_eligible` → AI core giữ ≤ 24 đoạn (`MAX_REFERENCE_CONTEXTS`).
- `report_bridge.py` ghi rõ: *"`legal_references` is never produced and `cited_law_keywords` is empty"*; chỉ thêm giới hạn
  `TEXT_REFERENCES_OMITTED` ("AI đã tìm thấy N đoạn ... chưa xác minh; các đoạn này không được đưa vào báo cáo").
- Hợp đồng API (`API_CONTRACT.md` §5.5, `reviews.LegalReference`) chỉ cho phép tham chiếu đã được **backend resolver** xác
  nhận với bản ghi `legal_documents` có `legal_status='verified_active'`, kèm `legal_document_id` (UUID) và
  `source_url`. Cloud **không có** bảng `legal_documents`/`legal_chunks` (chỉ `legal_rag_*`); `LegalResolver` yêu cầu
  manifest `ReviewedCitation` + `approved_source_hosts` + `is_applicable` và trả `MISSING_POLICY` khi thiếu. Chưa có manifest nào.
- Frontend (`ReportScreen.tsx`) chỉ vẽ `finding.legal_references`; không có trường cho reference context.

Kết luận: ngay cả khi sửa lớp 1, báo cáo vẫn không hiển thị nguồn cho tới khi có kênh hiển thị riêng (mục 5) hoặc manifest
resolver (mục 6).

## 2. Chất lượng và độ đầy đủ metadata

| Trường | Kết quả |
|---|---|
| `document_number`, `document_type`, `issuing_authority`, `issued_at`, `effective_from`, `legal_status`, `title` | Có đủ ở cả 20 văn bản |
| `source_url` | Có ở 20/20, **nhưng tất cả trỏ tới `thuvienphapluat.vn`** (cơ sở dữ liệu thương mại), không phải `vbpl.vn`/`congbao.chinhphu.vn`/`chinhphu.vn`/`quochoi.vn` |
| `verified_at` | 2026-10-29 cho cả 20 (một giá trị, không có người/phương pháp xác minh) |
| `conversion_status` | `verified` ×20; `is_consolidated=false` ×20 (không phải văn bản hợp nhất) |
| `corpus_amended_by` / `effective_date_amended_by` | Có cho văn bản bị sửa (27/2023, 29/2023, 95/2024, 105/2025, 106/2025, 282/2025); ví dụ 27/2023: hiệu lực 2024-08-01, `effective_from_as_issued` 2025-01-01, bị 43/2024 sửa — khớp thực tế |
| Điều/khoản/điểm | `article_number`, `clause_number`, `point_label`, `hierarchy_path`, `source_spans` đều có và nhất quán |
| Provenance chunk | `source_sha256`, `canonical_sha256`, `markdown_body_sha256`, `parser_version` (`legal-markdown-parser-v0.2.6`), `source_path` (`source/*.md`) |
| Chunk-level `legal_effect_verification` | **`UNVERIFIED` ×5.548**; `legal_treatment` = `SOURCE_ONLY` (5.134) hoặc `NOT_VERIFIED_AS_CONSOLIDATED_LAW` (414); `production_citation_eligible=false` ×5.548 |
| Bằng chứng phê duyệt | `approval_id=safenest-owner-verified-corpus-activation-v1`, `evidence_refs[0]="user-request:SAFENEST AI — VERIFIED LEGAL CORPUS ACTIVATION"` (tham chiếu tới *yêu cầu của chủ dự án*, không phải hồ sơ xác minh độc lập) |
| Phụ lục | `1279/QĐ-BCT:appendix` và `:decision` là văn bản `derived` |

Ghi chú về nguồn: chủ dự án xác nhận (2026-11-09) rằng `thuvienphapluat.vn` là trang chính chủ của Chính phủ và các văn bản
thu thập từ nguồn chính thức. Kiểm toán viên (Claude) ghi nhận đó là xác nhận của chủ dự án, nhưng theo hiểu biết của mình đây là
trang của một đơn vị thương mại, không phải cổng của Chính phủ; chưa kiểm tra lại theo yêu cầu của chủ dự án. Hệ quả cho
`approved_source_hosts` của resolver: chỉ thêm host này khi có quyết định ghi lại (D-12) và lý do; liên kết hiển thị nên ưu tiên
`congbao.chinhphu.vn`/`vbpl.vn`, nơi nội dung đã được đối chiếu ở mục 4.

Hạn chế: không có URL nguồn chính thức, không có hash của tệp chính thức gốc (chỉ có hash của bản Markdown đã chuyển
đổi), không có định danh người xác minh. Tệp `verification-approval-v1.json` và `version-links.json` mà code đọc **không có
trong checkout này** (`backend/data/legal-corpus/` không tồn tại), nên chưa kiểm tra được nội dung manifest.

## 3. Ba mức xác minh — hiện trạng

| Mức | Hiện trạng | Bằng chứng |
|---|---|---|
| **Official source verified** (văn bản này đúng là bản chính thức) | **Một phần.** Văn bản chính thức tồn tại và nội dung khớp mẫu đã đối chiếu, nhưng hệ thống chưa lưu URL/hash chính thức; URL đang lưu là bên thứ ba. Việc anh/chị xác nhận nguồn là có thật nhưng chưa được ghi thành bằng chứng có thể kiểm tra | Mục 4 |
| **Citation location verified** (Điều/Khoản/Điểm đúng và trích đúng đoạn) | **Đạt trên mẫu** (4 điều đối chiếu, chunker/parsers gắn Điều–Khoản đúng), chưa đạt cho 100% corpus | Mục 4 |
| **Legal applicability verified** (điều luật áp dụng cho tình huống cụ thể, còn hiệu lực tại thời điểm, không bị sửa) | **Chưa** và không thể tự động. `legal_effect_verification=UNVERIFIED` toàn bộ; 1.201 chunks cần xử lý sửa đổi; không có kiểm tra tính áp dụng theo ngày ký hợp đồng | — |

Lưu ý: `legal_verification_status=VERIFIED` trong `activation_decision` chỉ nghĩa là snapshot nguồn khớp manifest phê duyệt
(hash, số hiệu, ngày hiệu lực, phiên bản parser) — **không** phải kết luận về tính áp dụng pháp lý.

## 4. Đối chiếu với văn bản chính thức (mẫu)

Nguồn: Công báo điện tử Chính phủ, PDF tải từ `congbao.chinhphu.vn`.
So khớp theo chuỗi từ (bỏ dấu câu/markdown, không phân biệt hoa thường):

| Văn bản/điều | Nguồn chính thức | Kết quả |
|---|---|---|
| BLDS 91/2015/QH13, **Điều 328 Đặt cọc** (2 khoản) | Công báo số 1243+1244 (28/12/2015) | Khớp từng chữ |
| Luật Nhà ở 27/2023/QH15, **Điều 172 Đơn phương chấm dứt hợp đồng thuê nhà ở** (4 khoản, 7+3 điểm) | Công báo số 39+40 (08/01/2024) | Khớp từng chữ (khác biệt duy nhất: dòng đầu trang Công báo trong bản trích PDF) |
| Luật Nhà ở, **Điều 116, Điều 117** | Công báo số 37+38 | Khớp từng chữ (Điều 116 chỉ khác dòng đầu trang) |
| Ngày ban hành/hiệu lực BLDS | Trang Công báo: ban hành 24/11/2015, hiệu lực 01/01/2017 | Khớp metadata (`issued_at`, `effective_from`) |

Giới hạn: 4 điều trên 5.548 chunks; chưa đối chiếu 95/2024/NĐ-CP, 133/2026, 347/2026… (văn bản năm 2026 chưa kiểm tra
tồn tại/hiệu lực); chưa đối chiếu tình trạng hiệu lực hiện hành (vbpl.vn) hay tác động của Luật 43/2024 lên từng điều;
một bản trích từ PDF Công báo là bản scan/văn bản gốc **ban hành**, không phải bản hợp nhất.

## 5. Parser/chunker liên kết Điều–Khoản–Điểm

Kiểm tra trực tiếp Điều 172: 1 chunk `article` (`context_only=true`, chỉ tiêu đề) + 4 chunk `clause` (1–4), mỗi chunk
`requires_parent_expansion=true` và có `parent_context_id`; các điểm a–g nằm trong chunk khoản (không tách chunk riêng).
Điều 328: 1 chunk cả điều, có context cha. Phân cấp (`hierarchy_path`: Phần → Chương → Mục → Tiểu mục) và `source_spans`
(block_index/offset) đầy đủ. Hệ quả: thiết kế cố tình coi "khoản cần ngữ cảnh cha" là chưa đủ để trích **độc lập**.

## 6. Đề xuất hiển thị nguồn trên frontend (không nâng mức xác minh)

Thêm vùng riêng **"Văn bản pháp luật tham khảo (chưa xác minh áp dụng)"**, tách hẳn khỏi `legal_references`:
- Dữ liệu: tối đa 24 `reference_contexts` đã `validate_reference_context` (đã đối chiếu snapshot nguồn), mỗi mục gồm
  số hiệu, tên văn bản, Điều/Khoản, đoạn trích ≤ 2.000 ký tự (đã được cắt từ nguồn đã băm), `corpus_version`, **liên kết tới nguồn chính thức**
  (xem điều kiện ở mục 7), nhãn trạng thái "Nguồn đã đối chiếu · Chưa xác minh áp dụng".
- Văn bản cố định (không do AI viết): "Đây là đoạn văn bản pháp luật hệ thống tìm thấy có thể liên quan. Chưa phải kết luận
  pháp lý và chưa được xác minh là áp dụng cho hợp đồng của bạn."
- Không để AI viết lời giải thích gắn với đoạn luật (observations vẫn bị loại, như hiện nay).
- Backend: thêm trường **mới, tùy chọn** vào schema report v1.2 (`reference_passages`) — thay đổi hợp đồng API cần duyệt (D-15);
  `legal_references` giữ nguyên ngữ nghĩa "đã được resolver xác minh".
- Phương án tối thiểu không đổi hợp đồng: giữ nguyên, nhưng đổi `TEXT_REFERENCES_OMITTED` thành danh sách số hiệu/Điều (chuỗi
  cố định, không URL) trong `limitations` — rẻ nhưng nghèo thông tin.

## 7. Điều kiện và bằng chứng trước khi đổi `independent_citation_eligible` (từng chunk)

Không đổi hàng loạt. Một chunk chỉ đủ điều kiện khi đồng thời có:
1. **Nguồn chính thức:** `official_source_url` thuộc allowlist (`vbpl.vn`, `congbao.chinhphu.vn`, `chinhphu.vn`, `quochoi.vn`);
   hash SHA-256 của tệp chính thức đã lưu; ngày truy cập; người xác minh (D-12).
2. **Vị trí trích dẫn:** văn bản chunk khớp văn bản chính thức (so khớp chuỗi từ như mục 4), `source_spans` hợp lệ, Điều/Khoản/Điểm khớp.
3. **Ngữ cảnh cha:** ngữ cảnh cha đã được lắp (`required_parent_context_ids`) và băm; chunk khoản được trích *cùng* tiêu đề Điều.
4. **Không bị sửa đổi/bị thay thế** trong khoảng hiệu lực quan tâm: danh sách văn bản sửa đổi + kết quả resolver
   (`AMENDMENT_*` được giải quyết, không phải bỏ qua), hoặc dùng văn bản hợp nhất chính thức.
5. **Hiệu lực theo thời gian:** `effective_from` ≤ ngày ký hợp đồng; chính sách `is_applicable` được duyệt.
6. **Không còn cờ review:** `UNKNOWN_CONTEXT_REVIEW`/`PARSER_NODE_REVIEW` đã được người review xem và ghi quyết định.
7. **Phê duyệt có hồ sơ:** quyết định theo chunk (hoặc theo điều) có `approval_id`, người duyệt, ngày, hash của bằng chứng — không phải một câu lệnh yêu cầu chung.

## 8. Kế hoạch cải thiện (tối thiểu, an toàn)

Đợt 1 (không ghi dữ liệu Cloud; có thể làm ngay, cần duyệt):
- Giải quyết `UNKNOWN_CONTEXT_REVIEW`: định nghĩa mã trong `known_review` hoặc review thủ công vì đây là lý do lớn nhất ngoài
  `PARENT_EXPANSION_REQUIRED` — kèm test chứng minh không nới guardrail.
- Thêm `official_source_url` + `official_source_sha256` vào manifest phê duyệt (tệp trong repo), kèm script kiểm tra tự động
  so khớp chuỗi từ với PDF chính thức (script đã chạy thử trong audit này).
- Frontend + report v1.2: vùng "tài liệu tham khảo chưa xác minh" (mục 6) dùng `reference_contexts`.

Đợt 2 (ưu tiên đặt cọc / thuê nhà / chấm dứt hợp đồng): lập manifest `ReviewedCitation` cho ~10–20 điều trọng yếu
(BLDS Điều 328, 472–492; Luật Nhà ở Điều 171–172; Luật Kinh doanh BĐS nếu liên quan) với đủ bằng chứng mục 7; chỉ khi đó
mới bật `legal_references` có `source_url` chính thức qua resolver, và chỉ cho các điều đó.

Đợt 3: xử lý sửa đổi (bundle phiên bản hợp nhất) cho 1.201 chunk liên quan; chỉ sau đó cân nhắc thêm chunk.

## 9. Giới hạn của audit

Chỉ đối chiếu 4 điều với bản Công báo **ban hành** (không phải bản hợp nhất/hiện hành). Không tra tình trạng hiệu lực trên vbpl.vn.
Không đọc tệp manifest phê duyệt (không có trong checkout). Số liệu mã chặn lấy từ `payload.request.activation_decision` trong DB;
các cột boolean khớp với payload. Tải tệp chính thức: các tệp PDF nằm ở `…\jobs\2f10f079\tmp\official\` (không commit).
