# Cloud-4G — Hiển thị tài liệu pháp luật tham khảo (offline)

Không gọi Gemini, không chạy worker, không tạo review Cloud, không migration/RLS, không sửa dữ liệu Legal RAG hay `independent_citation_eligible`.
Chưa commit. **Chưa có E2E live trên Cloud.**

## 1. Quyết định thiết kế (cần team duyệt)

- Trường mới `reference_passages` là trường **bổ sung, tùy chọn** trong `schema_version "1.1"`, không phải `legal_references` và không phải 1.2.
  Cloud có CHECK `schema_version IN ('1.0','1.1')` (migration 0019): một schema 1.2 cần migration mới → **dừng và xin duyệt**; phương án này tránh nó.
- Tương thích ngược được chứng minh: so sánh `contract_review-1.1.json` và OpenAPI cũ/mới chỉ có **thêm** (545 dòng thêm, 0 dòng xóa); test mở lại
  báo cáo v1.1 lưu trước đó (không có trường) vẫn hợp lệ; v1.0 không bao giờ có trường này.
- Đề xuất ghi tại `docs/api/API_CONTRACT.md` §8.4b, **đánh dấu PROPOSAL chưa được nhóm duyệt** (theo AGENTS.md).

## 2. Dữ liệu đi từ Supabase Legal RAG đến frontend

1. **Truy xuất (tiến trình AI con, như cũ):** `HybridRetrievalService` đọc qua broker của tiến trình cha. Chỉ truy vấn được ánh xạ vào điều khoản (cổng
   `_bind_legacy_query`) mới được truy xuất; kết quả "relevant" mới thành `reference_contexts` của điều khoản.
2. **Broker (cha):** `RetrievalBroker` nay **ghi lại** các hàng bằng chứng nó tự trả về (`served_evidence()`, tối đa 600 hàng/loại). Con không thể thêm hàng.
3. **Bản nháp (con):** `reference_draft.draft_from_report` chọn ≤ 3 đoạn/điều khoản, ≤ 15 đoạn/báo cáo, chỉ những đoạn qua cổng liên quan **theo từng đoạn**
   (≥ 2 thuật ngữ chung và ≥ 20% thuật ngữ truy vấn). Chỉ gửi **mã định danh** (`chunk_id`, `document_id`, `source_sha256`, `scope_id`, `clause_id`) qua IPC.
4. **Xác minh lại (cha):** `bounded_ai.resolve_references` → `reference_passages.resolve_reference_passages` chạy lại `expand_candidate` +
   `validate_reference_context` (danh tính, namespace, hash snapshot, độ khớp nguồn, ngữ cảnh cha) trên hàng do cha đã phục vụ, rồi đọc mọi trường hiển thị từ
   các hàng đó. Loại bỏ nếu: hàng không do cha phục vụ; sai/lệch danh tính; văn bản bị sửa; thiếu `document_number`/`title`/`source_url` https; văn bản
   không `effective`; là phụ lục, sửa đổi, trích dẫn sửa đổi, chỉ tiêu đề. Không bao giờ ném lỗi: thiếu thì chỉ không hiển thị.
5. **Lắp báo cáo (cha):** `review_reports._with_coverage` → `attach_reference_passages` gắn mỗi đoạn vào điều khoản và finding thông qua Coverage Ledger **đã
   được xác nhận** (`finding_id`, `contract_article_number`), đánh số `ref-N`, và sửa câu giới hạn của finding cho đúng sự thật. Digest của báo cáo bao gồm các đoạn.
6. **API:** `GET /reviews/{id}` trả `report.reference_passages`; **frontend** `parseReview` kiểm tra từng đoạn (`applicability=not_verified`, https…), bỏ đoạn sai,
   `ReportScreen` hiển thị trong từng finding và, với điều khoản không có finding, trong mục riêng.

## 3. Hiển thị trung thực

Nhãn cố định: "Tài liệu tham khảo — chưa xác minh tính áp dụng", chip "Chưa xác minh tính áp dụng", "Nội dung khớp bản lưu của hệ thống" (chỉ nghĩa là khớp
snapshot đã lưu), chip "Cấu trúc đoạn này đang chờ rà soát" khi `review_required`. Hiển thị: tên văn bản, loại + số hiệu, Điều/Khoản/Điểm, tiêu đề Điều, đoạn trích
(≤ 1.500 ký tự, đánh dấu rút gọn), ngày hiệu lực, liên kết `source_url` từ metadata (mở tab mới, `noopener`). Mục "Văn bản pháp luật được dẫn kèm" vẫn ghi
"không có" — tham khảo không bị đánh đồng với căn cứ đã xác minh. `legal_references` luôn `[]`.

## 4. Bằng chứng không hardcode

- Không có `contract_id`/`review_id`/số Điều 4/5/6 nào trong mã: test `test_the_code_names_no_trial_contract_review_or_clause` quét các tệp liên quan (kể cả frontend)
  tìm `84aaa89e`, `d60a08a1`, `1f631059`, so sánh theo id và `Điều 4/5/6`.
- Cùng mã chạy với **hai hợp đồng khác nhau và hai luật khác nhau** (BLDS Điều 328 cho hợp đồng cọc; Luật Nhà ở Điều 172 cho hợp đồng khác) — điều khoản chỉ nhận đoạn
  luật khớp truy vấn của chính nó; điều khoản khác không nhận gì.
- Giới hạn áp dụng như nhau cho mọi điều khoản (3/điều khoản, 15/báo cáo).

## 5. Tệp đã sửa/thêm

Backend: `schemas/reviews.py` (ReferencePassage, trường tùy chọn của v1.1), `schemas/reference_passages.py` (mới), `services/reference_passages.py` (mới),
`services/reference_draft.py` (mới), `services/review_reports.py`, `integrations/ai/adapter.py`, `integrations/ai/extraction_adapter.py`,
`integrations/ai/real_legal_rag_adapter.py`, `integrations/ai/legal_rag_boundary.py`, `workers/bounded_ai.py`.
Frontend: `types.ts`, `lib/api/referencePassages.ts` (mới), `lib/api/reviewApi.ts`, `ReferencePassages.tsx` (mới), `ReportScreen.tsx`, `reportText.ts`, `report.css`,
`devReferencePassages.ts` (mới), `devPreviewData.ts`.
Tests/fixtures: `tests/test_reference_passages.py` (27 test), `tests/fixtures/legal_real/*.md` (văn bản luật nguyên văn đã đối chiếu Công báo),
`tests/ai/legal_parser/activation_fixtures.py` và `tests/ai/legal_rag_world.py` (tham số `metadata`), `frontend/tests/lib/reference-passages.test.ts` (6 test).
Tài liệu/artifact: `docs/api/API_CONTRACT.md` §8.4b, `docs/api/schemas/backend-mvp.openapi.json`, `docs/ai/schemas/contract_review-1.1.json` (chỉ thêm),
`docs/api/examples/review-v1.1.reference-passages.synthetic.json`.

## 6. Ví dụ (fixture offline, văn bản luật thật)

Hợp đồng tổng hợp có điều khoản cọc + BLDS Điều 328 → báo cáo v1.1, `legal_references: []`, một đoạn tham khảo (rút gọn excerpt):

```json
{ "passage_id": "ref-1", "finding_id": "finding-1", "contract_article_number": 1,
  "document_number": "91/2015/QH13", "document_title": "Bộ luật Dân sự", "document_type": "Bộ luật",
  "article_number": "328", "article_heading": "Điều 328. Đặt cọc",
  "excerpt": "1. Đặt cọc là việc một bên (sau đây gọi là bên đặt cọc) giao cho bên kia …",
  "source_url": "https://thuvienphapluat.vn/van-ban/Quyen-dan-su/Bo-luat-dan-su-2015-296215.aspx",
  "effective_from": "2017-01-01", "source_check": "source_snapshot_checked", "applicability": "not_verified",
  "structure_review_pending": false }
```
finding.limitations: "AI đã tìm thấy 3 đoạn … chưa xác minh; 1 đoạn đã qua kiểm tra nguồn được đính kèm … (chưa xác minh tính áp dụng), các đoạn còn lại không được đưa vào báo cáo."
Đầy đủ (2 ví dụ): `docs/api/examples/review-v1.1.reference-passages.synthetic.json`. Hợp đồng chấm dứt + Luật Nhà ở Điều 172 → 2 đoạn (khoản 1, khoản 2) gắn Điều 2 của hợp đồng.

## 7. Kết quả kiểm tra

- Backend: `test_reference_passages.py` 27/27 (hợp đồng nhiều điều khoản; điều khoản có/không có tài liệu; thiếu metadata; văn bản không còn hiệu lực; đoạn không
  liên quan; hàng bị sửa; danh tính giả mạo; heading-only; giới hạn; báo cáo v1.0; báo cáo v1.1 cũ; phân biệt tham khảo với căn cứ đã xác minh; ví dụ công bố hợp lệ).
  `ruff check` sạch. Toàn bộ backend: 3411 đạt, 157 lỗi, 20 bỏ qua (29 phút). 156/157 lỗi trùng đúng với baseline trên HEAD sạch (chủ yếu
  "Workspace root ACL…" và lỗi 500 do môi trường Windows). Lỗi còn lại, `test_retrieval_ipc::test_a_hung_database_call_is_abandoned…`, là ràng buộc thời gian
  (`elapsed < 20 s`, đo được 21,1 s khi cả bộ test chạy), đạt khi chạy riêng, đạt trong baseline; chưa loại trừ được ảnh hưởng của tải/thời gian khởi động tiến trình con.
- Frontend: `tsc -b` sạch, `eslint .` sạch, `npm run build` đạt, 128/128 test node (6 mới).
- Kiểm tra giao diện offline (Chrome headless, dev preview, DTO tổng hợp): 7/7 — hiển thị 2+1 đoạn, nhãn "chưa xác minh", liên kết https từ metadata, mục
  `legal_references` vẫn "không có", không tràn ngang ở 390/360/768, không lỗi runtime. Đây **không** phải kiểm thử với backend thật.

## 8. Giới hạn và rủi ro

- Chỉ kiểm thử offline với fake repository/provider/Gemini. Chưa kiểm chứng: dữ liệu thật trên Cloud (hàng `legal_rag_*` thật qua PostgREST), tiến trình con thật qua spawn
  (các test spawn trên máy này lỗi sẵn do kiểm tra quyền thư mục Windows), hành vi của model thật.
- Nhiều chunk thật có `review_required`/`UNKNOWN_CONTEXT_REVIEW` (≈ 2.431): vẫn được hiển thị với chip "đang chờ rà soát"; chunk có `requires_amendment_context` (1.201)
  không được hiển thị. Số đoạn hiển thị phụ thuộc cổng liên quan từ ngữ (không phải ngữ nghĩa): có thể bỏ sót đoạn đúng.
- Liên kết nguồn hiện là `thuvienphapluat.vn` (xem `LEGAL_RAG_SOURCE_AUDIT.md`; chủ dự án đã xác nhận). Không có allowlist host; nếu muốn ưu tiên Công báo cần thêm
  `official_source_url` vào metadata (không làm trong phase này).
- Thêm tối đa ~15 đoạn × 1.5 KB vào mỗi báo cáo (≤ ~25 KB JSON); không ảnh hưởng chi phí Gemini.

## 9. Cần duyệt trước khi chạy live

1. Duyệt đề xuất §8.4b (trường bổ sung tùy chọn trong 1.1) — hoặc chọn schema 1.2 (cần migration 0020 sửa CHECK; chưa làm).
2. Triển khai bản worker mới trước khi bật lại review (worker cũ vẫn sinh báo cáo hợp lệ, không có đoạn tham khảo).
3. Một lần chạy live: số review (đề xuất 1), model/giới hạn như Cloud-4D/4F (`SAFENEST_SCREENING_MAX_REQUESTS` nay có hiệu lực thật trong tiến trình con; đề xuất 24),
   bật telemetry (`SAFENEST_AI_TELEMETRY_DIR`); chấp nhận không có giới hạn cứng tổng request/chi phí.
4. Tiêu chí đạt: báo cáo có `reference_passages` với `applicability=not_verified`, mọi `source_url` mở được, `legal_references=[]`, UI hiển thị đúng; nếu không tìm
   được đoạn phù hợp thì báo cáo vẫn hợp lệ và không có mục tham khảo.
