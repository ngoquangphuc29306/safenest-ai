# Coverage Ledger và Report Schema v1.1 — thiết kế

**Ngày:** 2026-11-06 · **Trạng thái:** Hướng B đã được owner duyệt (2026-11-06); U1–U9 được owner duyệt kèm điều chỉnh (2026-11-07, mục 12) · **Phạm vi:** backend + AI adapter, schema báo cáo review
**Branch:** `feat/ai-legal-rag-integration` (không đổi branch; chưa commit)
**Nguồn:** brainstorming Case B (`docs/backend/SAFENEST_AI_MVP_FAST_TRACK_REPORT.md` mục 10.4 và 10.11), vòng brainstorming S1/S2/S3 và vòng chốt B.

## 1. Mục đích

Case B (hợp đồng tổng hợp có 5 điều khoản rủi ro) cho thấy báo cáo hiện tại có thể **im lặng bỏ qua** một điều khoản: điều khoản đặt cọc không có thẻ rủi ro, và báo cáo chỉ nói chung "N điều khoản chưa được sàng lọc đầy đủ", không nêu điều nào, không phân biệt "đã sàng lọc, không chọn rủi ro" với "mô hình chọn nhưng bị loại" hay "chưa sàng lọc".

Mục tiêu: mỗi điều khoản **đã tách được** từ văn bản OCR có đúng một mục trạng thái trong một **Coverage Ledger** tách riêng khỏi Risk Findings, để người đọc và hệ thống biết điều khoản nào đã, chưa, hoặc chưa trọn vẹn được sàng lọc.

### Mục tiêu
- Ledger riêng, bắt buộc trong schema v1.1, nằm trong báo cáo (nên được digest hiện có ràng buộc).
- Phân biệt rõ năm tình huống (mục 4), gồm kết quả hỗn hợp trong một điều khoản.
- Phần đầu tài liệu (trước Điều 1) có phân loại bảo thủ, không bị ẩn.
- Báo cáo v1.0 đã lưu vẫn đọc được nguyên vẹn.

### Không phải mục tiêu (hoãn)
Danh mục cụm từ cảnh báo đỏ; AI xem lại lần hai; chấm điểm severity tự động; đổi điều kiện đủ để trích dẫn của Legal RAG; nạp lại corpus; tối ưu hiệu năng/HNSW; thiết kế lại frontend.

### Phản mục tiêu (nếu xảy ra là thất bại dù test đạt)
- Một điều khoản không có thẻ cảnh báo bị diễn đạt là "an toàn", "hợp pháp" hay "đã kiểm tra pháp lý".
- Ledger tuyên bố OCR đã đọc đủ toàn bộ hợp đồng.
- Mục coverage trình bày như một phát hiện rủi ro, hoặc severity bị nâng.
- Chuỗi do LLM sinh ra trở thành định danh, trạng thái hay trích dẫn trong ledger.
- Điều khoản bị mất mà tổng số mục vẫn "khớp".

## 2. Ràng buộc đã kiểm trong repo

| # | Sự thật | Nguồn |
|---|---|---|
| F1 | `StrictModel` có `extra="forbid"`; `ContractReviewReport.schema_version: Literal["1.0"]`; `ContractReviewResponse.report` dùng đúng model đó | `app/schemas/reviews.py` |
| F2 | `contract_reviews.schema_version` có `CHECK ='1.0'`; CHECK của `result_json` yêu cầu `result_json->>'schema_version'` bằng cột đó và `findings` ≤30, bỏ qua khóa khác | `migrations/0005…:11,29-34` |
| F3 | `create_contract_review` nhận 6 tham số và chèn literal `'1.0'`; repository gọi bằng tham số có tên | `0005…:223-257`, `app/repositories/reviews.py` |
| F4 | `finish_review_job` kiểm `artifact_digest = sha256(canonical_review_json(p_report))` (đệ quy tổng quát theo khóa); chấp nhận report chỉ khi cuộc gọi `backend_validation` trỏ tới candidate `llm_generation`/`mock` đã `succeeded` | `0014…:133-143,307-345` |
| F5 | Claim task (`claim_review_job_v2` bọc ở 0014) không mang `schema_version`; `ReviewTask` là Pydantic mặc định (khóa thừa bị bỏ qua) | `0005…:304`, `app/workers/contracts.py:30` |
| F6 | `_assemble_report` gán `finding_id=f"finding-{index}"`, không lọc, không đổi thứ tự; validation ứng viên là toàn-bộ-hoặc-không (`_validated_candidate` ném lỗi) | `app/services/review_reports.py` |
| F7 | Bridge chỉ tạo finding cho item có `potential_risks`; chỉ đếm phần còn lại; `BridgeResult.finding_clause_ids` có nhưng `PipelineOutput` không mang nó; `LLMCandidateFinding` không có `clause_id` | `app/services/report_bridge.py`, `app/integrations/ai/adapter.py` |
| F8 | DTO AI core: `screening_status` + `screening_incomplete_reasons` (8 giá trị: `no_reasoner, source_blocked, budget_exhausted, provider_error, unit_too_long, items_rejected, no_selectable_text, not_recorded`); không có số lượng mục bị loại | `app/schemas/mvp_contract_review.py` |
| F9 | `clause_id` = sha256 xác định của `contract_id` và các segment; clause mang `page_number, block_index, start_offset, end_offset` trong **tọa độ khối**; `evidence.pages[p]` = `"\n".join(block.text)` nên tọa độ khối ≠ tọa độ chuỗi trang | `contract_legal_retrieval.py`, `extraction_evidence.py` |
| F10 | Bộ tách bỏ mọi khối trước khối chứa Điều 1 và phần đầu khối đó; `analysed_completely` hạ chất lượng nếu Điều 1 không ở khối 0, offset 0 | `contract_legal_retrieval.py:216-221`, `real_legal_rag_adapter.py` |
| F11 | Giao thức child→parent đóng: `{event}`, `{retrieval_request}`, `{candidate,evidence}`, `{error[,diagnostic]}`; `MAX_PIPE_BYTES=16 MiB`; parent đọc `evidence` từng trường | `app/workers/bounded_ai.py` |
| F12 | `review_response` (get và list ≤101 mục/trang) nhúng nguyên `result_json` | `0005…:205-210` |
| F13 | Không có consumer frontend của report; hợp đồng nằm ở `API_CONTRACT.md`, `REVIEW_API_PROPOSAL.md` (DTO chưa được nhóm duyệt), `docs/api/schemas/backend-mvp.openapi.json`, `docs/ai/schemas/contract_review-1.0.json`, `docs/api/examples/…`, đều có test so khớp | `docs/api`, `app/tests/test_mvp_openapi.py`, `test_exported_ai_schema.py` |
| F14 | Cloud chưa có bảng backend (chỉ Legal RAG), nên 0019 có thể nằm trong gói nền tảng đầu tiên | báo cáo H5-B.1a |

**Giả thuyết còn phải kiểm khi thực thi:** PostgREST phân giải đúng hàm mới có tham số mặc định khi mã API cũ gọi 6 tham số có tên; tên thật của CHECK `schema_version` trong DB (truy vấn `pg_constraint`, không đoán); regex `_ARTICLE_HEADING` trên chuỗi trang ghép bằng `\n` cho cùng kết quả vị trí như trên từng khối; trần kích thước ledger xấu nhất (đã đo ở Milestone 1: ~185 KiB).

## 3. Các phương án đã cân nhắc

| Phương án | Kết quả |
|---|---|
| S1: chỉ làm giàu limitations tổng | loại: người đọc không thấy điều khoản nào bị bỏ |
| S2/A1: mục coverage thành `Finding` đặc biệt, giữ v1.0 | loại: lẫn rủi ro với coverage, cấu trúc chỉ bằng quy ước chuỗi, owner không muốn |
| A2: thêm `coverage` tùy chọn vào v1.0 | loại: model cấm khóa thừa; đổi hình dạng mà không đổi phiên bản |
| **B: v1.1 với Coverage Ledger riêng** | **được chọn** (chưa có client đọc report, Cloud chưa có bảng backend, digest bảo vệ miễn phí) |

Phần lõi (hàm tính ledger, bất biến, test) độc lập với khâu serialize; do đó Milestone 1 không phụ thuộc DB.

## 4. Mô hình trạng thái (theo điều khoản đã tách)

Mỗi `ContractClause` đã tách có đúng một mục. Trạng thái là hàm toàn phần của các trường có kiểu, không phải máy trạng thái theo thời gian.

- `outcome ∈ {risk_accepted, risk_rejected, no_risk_selected, not_screened}`
  - `risk_accepted`: item có ≥1 `potential_risks` (kể cả khi còn mục khác bị loại).
  - `risk_rejected`: không có rủi ro nào được nhận và `items_rejected` ∈ lý do.
  - `no_risk_selected`: không rủi ro, sàng lọc `complete`.
  - `not_screened`: không rủi ro, `incomplete` vì lý do khác `items_rejected` (không có lượt nào phủ nó).
- `completion ∈ {complete, incomplete}` khớp `screening_status`.
- `incomplete_reasons`: toàn bộ 8 giá trị F8 cộng `presentation_excluded` (bridge phải bỏ phần phát biểu rủi ro của chính điều khoản đó: `essential_content_lost > 0` hoặc `risks_not_shown > 0` của finding tương ứng; việc bỏ câu hỏi/hành động phụ không tính); khử trùng, thứ tự enum cố định, tối đa 9, không cắt.
- `source ∈ {clear, ocr_uncertain}`: `ocr_uncertain` khi clause có `uncertainty_spans` **hoặc nằm trên trang có span OCR không chắc** (mức trang, cùng quy tắc với `verify_quote`; quyết định đóng gate cuối 2026-11-07: không bao giờ trình bày điều khoản trên trang không chắc là "clear").
- Ngữ nghĩa mục bị loại là boolean (F8): `selection_rejected ⇔ items_rejected ∈ reasons`, không lưu riêng.

### Bất biến
- **J1** Mỗi điều khoản đã tách có đúng một mục theo `clause_id`; mục sắp theo vị trí (trang, khối, offset), không chồng nhau, nằm trong `evidence.pages`; số mục ≤20 (`MAX_CLAUSES`).
- **J2** `risk_accepted` ⇔ `finding_id` khác null ⇔ đúng một finding; số finding = số mục `risk_accepted`; quote của finding nằm trong phạm vi điều khoản được liên kết.
- **J3** `no_risk_selected` ⇒ `complete` và không có lý do.
- **J4** `risk_rejected` ⇒ `items_rejected` ∈ lý do và `finding_id = null`.
- **J5** `not_screened` ⇒ `finding_id = null` và có ≥1 lý do.
- **J6** `risk_accepted` được phép `incomplete`; mọi lý do được giữ.
- **J7** `incomplete` ⇔ danh sách lý do khác rỗng.
- **J8** Ledger tồn tại ⇔ báo cáo v1.1 ⇔ báo cáo đã chấp nhận (validation toàn-bộ-hoặc-không; không có báo cáo thì không có ledger).
- **J9** Phần đầu tài liệu được phân loại theo mục 6; `analysed` luôn `false`.
- **J10** Mọi trường ledger là enum đóng, số đếm, định danh xác định hoặc span nguyên văn; không chuỗi tự do do LLM sinh; `legal_verification = "not_performed"` là hằng cấp report; **không có trạng thái pháp lý theo điều khoản**.
- **J11** `input_quality = acceptable` chỉ khi: mọi mục `complete`, không `not_screened`, phần đầu thuộc `none/title_only/party_details`, không có khoảng trống số điều, và trích xuất không `degraded`. (`ocr_uncertain` đứng riêng không ép `degraded`; quyết định này nằm ở `input_quality` của trích xuất.)
- **J12** Số tổng trong `summary` bằng đúng số mục tương ứng.

**Phạm vi:** ledger chỉ nói về điều khoản đã tách. `scope="extracted_clauses"`; câu phạm vi hiển thị ("Báo cáo chỉ đánh giá các điều khoản hệ thống tách được từ văn bản OCR; không bảo đảm OCR đã đọc đủ toàn bộ hợp đồng") là văn bản UI/limitation, xem mục 12.

## 5. Ranh giới tin cậy và kênh mang

- Ledger được dựng trong child, **xác định**, từ (a) trích xuất OCR và (b) các trường có kiểu của `MvpContractRiskReport`; không đọc chuỗi tự do của LLM.
- Kênh mang: trường riêng `PipelineOutput.coverage_draft: CoverageDraft | None = None` và khóa `coverage` trong thông điệp cuối của child. **Không** dùng `AnalysisEvidence` (nó chứa dữ kiện trích xuất tin cậy; ledger trộn thêm kết quả bị mô hình ảnh hưởng).
- Giao thức đóng mới: `{candidate, evidence}` (giữ nguyên, dùng cho v1.0) và `{candidate, evidence, coverage}`. Mọi khóa khác vẫn là vi phạm giao thức.
- **Tọa độ:** ledger ghi cả tọa độ khối (truy vết) và tọa độ chuỗi trang (`page_start/page_end` trong `evidence.pages[page]`), vì parent chỉ có chuỗi trang (F9). Child tính `page_start = Σ(len(block_k)+1, k<block_index) + start_offset`.
- **Parent tự kiểm được:** enum đóng và giới hạn; phạm vi trong chuỗi trang, đúng thứ tự, không chồng; khi có quote, `pages[page][page_start:page_end]` và `verify_quote` khớp nguyên văn; số lượng, tính duy nhất, tổng `summary`; ánh xạ `finding_ordinal` → `finding_id` (ordinal đúng `0..n-1`, mỗi giá trị một lần, `n = len(findings)`) và quote của finding nằm trong phạm vi điều khoản liên kết; `article_number` và khoảng trống số điều tính lại từ `evidence.pages` bằng `_ARTICLE_HEADING`; phần đầu tài liệu và loại của nó tính lại độc lập và phải **bằng** loại child báo; `source=ocr_uncertain` **khi và chỉ khi** có segment nằm trên trang thuộc `uncertain_pages`, và `uncertain_spans > 0` khi và chỉ khi có trang không chắc; **mỗi tiêu đề điều thấy trên trang phải là neo của một mục** (bộ tách bắt đầu clause tại mọi tiêu đề), nên child bỏ một clause có tiêu đề sẽ bị bắt (`clause_missing`); quy tắc chất lượng J11.
- **Parent không kiểm được:** clause không có tiêu đề điều bị child bỏ đi; việc child đổi kết quả của một clause cùng với finding của nó (cả hai đều từ child); việc tách điều khoản có phản ánh đúng hợp đồng không, OCR có đủ không, các lý do sàng lọc do child báo, `no_risk_selected` có đúng thực tế không. Báo cáo không tuyên bố điều ngược lại.
- Vi phạm bất kỳ bất biến nào ⇒ thất bại đóng theo đường "metadata pipeline không hợp lệ" hiện có (`PIPELINE_ERROR`, không sinh lại vì tính xác định), không bao giờ lưu ledger sai.

## 6. Phần đầu tài liệu

Phần đầu = văn bản trước tiêu đề điều đầu tiên (tính trên chuỗi trang). Phân loại theo **hình dạng** văn bản, không phải đánh giá pháp lý, bảo thủ (phải có bằng chứng dương cho loại vô hại; mặc định đi về phía không bị ẩn):

- `none`: Điều 1 bắt đầu ngay đầu văn bản.
- `title_only`: ≤3 dòng ≤100 ký tự, không chữ số, không `:`/`.`/`;`, và **mọi từ** thuộc danh sách từ tiêu đề cố định (hợp đồng, thuê, phòng, trọ, nhà, quốc hiệu, tiêu ngữ…; so sánh không dấu) — bằng chứng dương, không chỉ là vắng động từ.
- `party_details`: **toàn bộ dòng** khớp ngữ pháp bản ghi danh tính: `nhãn: giá trị` (Bên A/B, họ tên, CMND/CCCD, sinh năm, địa chỉ, điện thoại, đại diện…), mỗi trường tách bằng dấu phẩy là tên viết hoa, số định danh/điện thoại/ngày, email, hoặc địa chỉ (từ địa danh, chữ hoa, chữ số); hoặc dòng mở đầu cố định ("Chúng tôi gồm:", "Hôm nay, ngày … tháng … năm …[, tại <địa chỉ>]"). Nhãn ở đầu dòng mà phần sau không khớp thì không phải `party_details`.
- `substantive`: có động từ quyền/nghĩa vụ, số tiền, thời hạn hay cam kết.
- `unclassified`: còn lại, gồm mọi dòng bắt đầu bằng "Căn cứ" (U4) và văn bản không dấu không khớp ngữ pháp trên.
- Nhiều khối: lấy loại nặng nhất `substantive > unclassified > party_details > title_only`.

Hệ quả: `title_only`/`party_details` (khi được nhận diện chắc chắn) không hạ `input_quality`. `substantive`/`unclassified` hạ chất lượng và được báo là văn bản chưa sàng lọc. **Không loại nào được lặp lại nội dung trong ledger (U2):** ledger chỉ lưu loại, vị trí đã kiểm (`pages`, `end_page_offset`) và mã lý do; người đọc xem nguyên văn ở tài liệu gốc. Đánh đổi riêng tư: không sao chép văn bản (có thể chứa dữ liệu cá nhân hay điều khoản riêng) vào `result_json`, đổi lại báo cáo không tự hiển thị đoạn đó. Không có đường nào gọi phần đầu là "đã sàng lọc". Nếu tài liệu không có tiêu đề điều nào: `structure="no_article_headings"`, hành vi hạ chất lượng hiện tại được giữ.

## 7. Schema và dữ liệu

Hình dạng ledger (đề xuất; tên trường là quyết định thiết kế, mục 12):

```
coverage = {
  ledger_version: "1", scope: "extracted_clauses", legal_verification: "not_performed",
  extraction: {pages, clauses_extracted, structure, uncertain_spans, numbering_gap_count, numbering_gaps[≤20],
               preamble: {classification, pages, end_page_offset, analysed: false}},
  summary: {risk_accepted, risk_rejected, no_risk_selected, not_screened, incomplete_clauses, ocr_uncertain_clauses},
  items[≤20]: {clause_id, article_number|null, segments[1..50]: [{page,page_start,page_end,block_index,block_start,block_end}],
               outcome, completion, incomplete_reasons[≤9], source, finding_id|null,
               quote|null, quote_scope: clause|first_segment|none}
}
```

- Mọi segment của clause được ghi (U6): `segments[0]` là neo, nhưng không trường nào khẳng định một span trang phủ cả clause. `quote` có mặt khi mục cần chú ý (không `complete`, hoặc `ocr_uncertain`, hoặc `risk_rejected`/`not_screened`); `quote_scope` cho biết quote là cả clause (clause một segment, ≤1000 ký tự), chỉ segment đầu (clause nhiều segment hoặc dài, segment đầu ≤1000 ký tự), hay không có (`none`, quote null). Văn bản không bao giờ bị cắt hay nối qua trang. Mục `risk_accepted` đầy đủ dùng quote của finding; mục sạch chỉ có vị trí.
- Kiểm quote ở parent với clause nhiều segment: quote của mục phải bằng đúng lát `pages[seg.page][seg.page_start:seg.page_end]` của segment mà `quote_scope` chỉ định; quote của finding liên kết phải nằm trọn trong lát của **một** segment bất kỳ của clause (quote không bao giờ vắt qua trang vì `verify_quote` kiểm theo từng trang).
- Model: `ContractReviewReport` giữ nguyên là v1.0; `ContractReviewReportV1_1` là **lớp con** của nó, ghi đè `schema_version: Literal["1.1"]` và thêm `coverage` bắt buộc (mã dùng kiểu `ContractReviewReport` như trích dẫn không phải sửa). `ContractReviewResponse.report` là union phân biệt theo `schema_version`; một lớp `ContractReviewResponseV1_0` đóng băng chỉ để giữ nguyên byte artifact 1.0 (lựa chọn của tôi, ít xáo trộn nhất so với tách lớp nền).
- Hàng v1.0 đã lưu **không bị ghi lại** (digest ràng buộc).
- Artifact: giữ `contract_review-1.0.json`, thêm `contract_review-1.1.json`; OpenAPI hiển thị `oneOf`.

## 8. Phiên bản qua đường claim/worker (không cần drain)

- `ReviewSettings.schema_version` (env `REVIEW_SCHEMA_VERSION`, mặc định `"1.0"`) → `ReviewRepository.create(..., schema_version)` → `create_contract_review(..., p_schema_version)`. Hàng review là nguồn sự thật duy nhất.
- 0019 bọc `claim_review_job_v2` để task mang `schema_version`; `ReviewTask.schema_version` mặc định `"1.0"`; worker đặt `AnalysisContext.schema_version`; adapter chỉ dựng `coverage_draft` khi `"1.1"`; `_assemble_report` dựng V1_0 hay V1_1 theo phiên bản.
- Review đang chạy ở 1.0 kết thúc ở 1.0.

## 9. Migration 0019 (tiến tới; không sửa 0001–0018)

1. Widen CHECK `schema_version` thành `IN ('1.0','1.1')` (tên constraint lấy từ `pg_constraint` lúc thực thi).
2. `create_contract_review` có thêm `p_schema_version text DEFAULT '1.0'`, kiểm `IN ('1.0','1.1')` (SQLSTATE `22023`), **DROP chữ ký cũ trong cùng giao dịch** (tránh overload mơ hồ trong PostgREST); khẳng định lại `SECURITY DEFINER`, `search_path=''`, grant chỉ cho `service_role`. Nhờ mặc định, mã API cũ vẫn chạy.
3. `CREATE OR REPLACE` bọc `claim_review_job_v2` thêm `'schema_version'` vào task (giữ nguyên hành vi 0014).
4. CHECK phụ tùy chọn: hàng 1.1 có `result_json` thì `jsonb_typeof(result_json->'coverage')='object'`.
5. Không đổi CHECK của `result_json`, `finish_review_job` hay digest.

Kèm `rollbacks/0019_…_rollback.sql` có chốt chặn và `tests/0019_…_smoke.sql` (mẫu như 0017/0018). Thứ tự triển khai: **worker tương thích → migration 0019 → bật `REVIEW_SCHEMA_VERSION=1.1`**. Worker cũ gặp hàng 1.1 sẽ xuất 1.0 và bị CHECK từ chối (an toàn nhưng tốn request): thứ tự là kiểm soát vận hành bắt buộc.

## 10. Hoàn tác

Đặt `REVIEW_SCHEMA_VERSION` về `1.0` (review mới là 1.0; không đụng dữ liệu). Giữ CHECK đã widen và mã đọc hai phiên bản vì báo cáo 1.1 đã lưu là bất biến và phải đọc được. Chỉ thu hẹp CHECK/khôi phục chữ ký cũ bằng `rollbacks/0019_…` khi **cấu hình đã về 1.0 và số hàng 1.1 bằng 0** (script tự kiểm và dừng nếu khác). Không chuyển đổi hàng 1.1 sang 1.0 (phá digest). Cloud: đưa 0019 vào gói nền tảng đầu tiên nên không có trạng thái "1.0 trước, 1.1 sau".

## 11. Kích thước và tương thích

- Ledger tối đa 20 mục; quote ≤1000 ký tự (cùng `QuoteText`); `incomplete_reasons` ≤9; `numbering_gaps` ≤20 (kèm `numbering_gap_count`); xấu nhất đo được ~185 KiB (20 mục × 50 segment × quote 1000 ký tự 3 byte), test khẳng định ≤256 KiB, ≪ `MAX_PIPE_BYTES`.
- `result_json` đi cả vào list (≤101 mục/trang, F12): phần cộng thêm nhỏ so với 30 finding hiện có; mục sạch không mang quote.
- Đọc báo cáo cũ: union phân biệt; hàng 1.0 không có `coverage` hợp lệ; hàng 1.1 bắt buộc có.

## 12. Quyết định cần owner xác nhận (không tự đặt chính sách)

| # | Quyết định | Mặc định trong kế hoạch (đánh dấu để dễ đổi) |
|---|---|---|
| U1 | Câu tiếng Việt hiển thị | **Duyệt:** câu trung tính, tách rõ "phạm vi sàng lọc" với "xác minh pháp lý"; ledger chỉ chứa mã; câu hiển thị ở `coverage_text.py`. Không dùng lọc chuỗi con đơn giản (sẽ chặn nhầm câu miễn trừ hợp lệ như "không có nghĩa là an toàn"): dùng bộ phát hiện khẳng định an toàn/hợp pháp ở mức câu, bỏ qua câu có dấu hiệu phủ định/miễn trừ, có test ví dụ đúng và sai |
| U2 | Lặp lại nguyên văn phần đầu | **Duyệt:** không lặp lại cho mọi loại; chỉ vị trí đã kiểm và mã lý do (đánh đổi riêng tư ở mục 6) |
| U3 | Tiêu đề/thông tin các bên không còn làm `degraded` | **Duyệt** khi nhận diện chắc chắn; phân loại bảo thủ, có test đối kháng; ngưỡng ≤3 dòng, ≤100 ký tự/dòng |
| U4 | Đoạn "Căn cứ …" | **Duyệt:** `unclassified` |
| U5 | Ngữ nghĩa `items_rejected` | **Duyệt:** boolean |
| U6 | Clause nhiều segment | **Duyệt:** neo segment đầu, ghi đủ mọi segment, `quote_scope` phân biệt segment đầu với cả clause |
| U7 | Tên env/trường | **Duyệt** như tài liệu này |
| U8 | Kiểm số trang PDF gốc | **Hoãn** |
| U9 | Cụm đỏ, AI xem lại lần hai | **Hoãn** |

**Cách ly fixture:** mã runtime (`app/schemas`, `app/services`, `app/integrations`, `app/workers`) không import `app.tests` hay fixture; fixture Case B nằm trong gói test (`app/tests/coverage_fixtures.py`), có test kiểm việc cách ly.

## 13. Tiêu chí chấp nhận

- Case B với mô hình hoàn hảo: 5 mục; Điều 1 `no_risk_selected`/`complete`; Điều 2–5 `risk_accepted`; mỗi câu rủi ro nằm trong quote của đúng một finding; không severity cao hơn `informational`; không `legal_references`; mọi finding giữ `UNVERIFIED_BASIS`.
- Điều 2 bị loại: mục `risk_rejected`/`incomplete`/`[items_rejected]`, `finding_id=null`, quote chứa "không hoàn lại tiền cọc"; chuỗi canary của mô hình không xuất hiện ở bất kỳ đâu trong báo cáo đã serialize; `input_quality` không phải `acceptable`.
- Hỗn hợp: một điều khoản có rủi ro được nhận và một mục bị loại ⇒ `risk_accepted`/`incomplete`/`[items_rejected]` kèm `finding_id`.
- OCR thiếu Điều 3: 4 mục, `numbering_gaps=[3]`, **không** có mục Điều 3 bịa ra, chất lượng bị hạ.
- Span OCR không chắc: `source=ocr_uncertain`, vẫn có mặt.
- Mô hình bỏ sót hoàn toàn: `no_risk_selected` với giới hạn đã ghi (test ghi nhận, không tuyên bố bao phủ).
- Báo cáo v1.0 cũ vẫn hợp lệ qua model, API và artifact; báo cáo v1.1 lưu được và qua `finish_review_job` (digest) trên DB disposable, đọc lại qua GET và list.
- Hoàn tác diễn tập được trên DB disposable khi có và khi không có hàng 1.1.
