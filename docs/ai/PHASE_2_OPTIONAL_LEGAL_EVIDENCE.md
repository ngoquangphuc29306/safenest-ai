# Phase 2 — Legal Evidence Optional & Source Sufficiency: kết quả triển khai (Tasks 2A–2D)

**Trạng thái chính thức (checkpoint): Phase 2 = IMPLEMENTATION COMPLETE / OFFLINE VERIFIED. Live verification = PENDING. D-12 và D-16 chưa giải quyết. Không phải MVP READY.**
**Ngày:** 2026-11-03 · **Branch:** `feature/ai-reasoning-improvements` · Chưa commit.
Căn cứ: [khảo sát](PHASE_2_SURVEY_AND_PLAN.md) đã được chấp nhận có điều kiện (Q1, Q2 và các ràng buộc ở mục 5).

## 1. Đã thay đổi

Hai file production: `backend/app/services/mvp_contract_review.py` (2A/2B) và `backend/app/services/legal_retrieval.py` (+1 dòng, sửa lỗi ở mục 3). Không đổi DTO, schema, database, migration, `AI_PIPELINE.md`, frontend/worker.

| Việc | Nội dung |
|---|---|
| 2A. Khoanh vùng lỗi theo từng query | `_retrieve_query` bắt **liệt kê**: lỗi dịch vụ `GeminiEmbeddingError`, `LegalVectorStoreError`, `httpx.HTTPError`; lỗi dữ liệu `ValueError` (gồm `pydantic.ValidationError`), `KeyError`, `TypeError`. Lỗi lập trình (ví dụ `AttributeError`) **vẫn nổi lên**. Query lỗi ghi attempt `abstain`; cờ `RETRIEVAL_SERVICE_UNAVAILABLE` (dịch vụ) hoặc `RETRIEVAL_DATA_INVALID` (dữ liệu). Log chỉ gồm `category` và tên loại lỗi, không có nội dung lỗi |
| 2B. Dừng sau 2 lỗi dịch vụ liên tiếp | `RetrievalHealth` dùng chung trong một hợp đồng, `MAX_CONSECUTIVE_SERVICE_FAILURES = 2`. Query hoàn tất (kể cả không có kết quả) **reset** bộ đếm; lỗi dữ liệu **không tính và không reset**. Khi mở, query chưa chạy ghi `budget_blocked` kèm cờ `RETRIEVAL_CIRCUIT_OPEN`, ở cả điều khoản hiện tại và các điều khoản sau. Phạm vi **một hợp đồng** (không giữ trạng thái giữa các hợp đồng) |
| 2C. Test bất biến cấp dịch vụ | Mục 3 |
| 2D. Tài liệu này | |

Giá trị `outcome` của DTO không đổi (`budget_blocked` có sẵn); các cờ mới là chuỗi tự do trong `review_flags`.

## 2. Hành vi sau thay đổi (bảng 7 tình huống của khảo sát)

| Tình huống | Trước | Sau |
|---|---|---|
| Embedding timeout | giữ report | giữ report (không đổi) |
| Store hết retry | giữ report | giữ report (không đổi) |
| Store lỗi đọc evidence (ở `expand`) | giữ report | giữ report (không đổi) |
| Dòng sai định dạng (`ValueError` từ `fuse_candidates`) | **mất report** | giữ report, `RETRIEVAL_DATA_INVALID` |
| Thiếu khóa (`KeyError`) | **mất report** | giữ report, `RETRIEVAL_DATA_INVALID` |
| RPC trả `None` (`TypeError`) | **mất report** | giữ report, `RETRIEVAL_DATA_INVALID` |
| `httpx.ReadTimeout` lọt ra | **mất report** | giữ report, `RETRIEVAL_SERVICE_UNAVAILABLE` |

Khi một query bị loại vì lỗi, report vẫn giữ nguyên các risk, câu hỏi, giải thích do danh mục sinh; không có reference; `legal_context_status = no_validated_reference`; thông điệp lỗi không xuất hiện trong report.

## 3. Kiểm thử

**TDD:** `test_retrieval_containment.py` viết trước và quan sát **đỏ** (9 failed / 5 passed trước khi sửa: 5 test đã xanh là các lỗi `GeminiEmbeddingError`/`LegalVectorStoreError`, tức hành vi cũ), rồi xanh (14 passed) sau khi sửa.
`test_phase2_contract_only_invariants.py` là **test đặc tả hành vi đã có** ở cấp dịch vụ: chúng xanh ngay vì Phase 1 đã cài đặt các bất biến này; giá trị của chúng là khóa hành vi lại, không phải chứng minh sửa lỗi.

| File | Test | Nội dung |
|---|---|---|
| `test_retrieval_containment.py` | 14 | 4 lỗi dịch vụ + 4 lỗi dữ liệu (report còn nguyên so với baseline không retrieval, cờ đúng, không lộ thông điệp lỗi); lỗi lập trình không bị che; dừng sau 2 lỗi liên tiếp (2 lời gọi, các query sau `budget_blocked`, cả điều khoản sau); query rỗng reset bộ đếm; lỗi dữ liệu không tính; lỗi dữ liệu không reset; log không chứa nội dung lỗi |
| `test_phase2_contract_only_invariants.py` | 11 | nguồn bị chặn (`MISSING_REQUIRED_PARENT_CONTEXT`, `SOURCE_IDENTITY_MISMATCH`, `MISSING_SOURCE_ROW`, `SOURCE_EVIDENCE_INVALID`) không thành reference và không đổi phần contract-only; Source-Checked **không** thành `ValidatedEvidence` (kiểu, `basis`, số đếm, câu trạng thái); note bị loại (index sai, quote không có trong excerpt, quote bỏ mệnh đề ngoại lệ) không đổi phần contract-only và không rò quote bịa; quote giữ mệnh đề ngoại lệ được nhận và chỉ có câu cố định; index vi phạm schema → fallback contract-only; retrieval hỏng vẫn cho model sàng lọc với 0 reference |

**Kiểm tra mục tiêu sau review:** `validate_expanded_evidence`, `validate_reference_context` và `_grade_documents` nằm ngoài khối bắt lỗi của `_retrieve_query`. `test_retrieval_malformed_context.py` (validator thật, không monkeypatch, có đối chiếu dương) đưa vào các fragment sai với `context_sha256` **tính đúng từ chính fragments** (và khớp hash trong decision), nên mỗi lần từ chối là do nội dung chứ không do lệch hash; test lệch hash nằm riêng. Các ca: fragment rỗng, `text` không phải chuỗi/null/trắng, `source_span` âm/thiếu/sai kiểu, văn bản lạ, một fragment tốt cộng một xấu. Kết quả: không ca nào làm validator hay `_grade_documents` ném lỗi; mọi ca đều bị từ chối (fail-closed, không nhận một phần) và báo cáo contract-only còn nguyên, **trừ một phát hiện**:

> **Lỗi đã sửa (được duyệt):** khi hash nhất quán, `validate_expanded_evidence()` từng cấp `ValidatedEvidence` cho fragment có `text` chỉ gồm khoảng trắng, trong khi `validate_reference_context()` từ chối. Ảnh hưởng chỉ tiềm ẩn (`_grade_documents()` chấm context đó `irrelevant`, nên không reference nào vào report). Sửa tối thiểu một điều kiện trong `backend/app/services/legal_retrieval.py`: `or any(not fragment.text.strip() for fragment in fragments)`, nhất quán với `validate_reference_context()`. TDD: sau khi gỡ `xfail(strict=True)`, 2 test đỏ (`[text-blank]` và `test_blank_fragment_text_should_not_become_validated_evidence`), sau sửa 22/22 xanh. Đủ 9 ca malformed (gồm “một tốt một xấu”), ca lệch hash riêng và đối chứng dương đều được kiểm với validator thật.

Lý do cấu trúc cho phần còn lại: `ContextExpandedCandidate` luôn đã qua Pydantic và `expand_candidate` bắt `KeyError/TypeError/ValueError/ValidationError` từ dữ liệu DB; các validator tự bắt `ValidationError`; hàm chấm chỉ đọc `text` đã được kiểm kiểu. Đối tượng dựng bằng `model_construct` không phải dữ liệu dự kiến và không được thử.

Các mục “khoản/điều được dẫn chiếu vắng”, “scope lệch”, “cha–con đúng”, “trùng chunk giữa hai văn bản” được phủ ở cấp thấp bởi test sẵn có (`test_legal_retrieval.py`: `test_stored_context_expansion_checks_source_and_parent`, `test_rrf_rejects_source_and_eligibility_mismatch`) và ở cấp dịch vụ bởi các mã chặn nói trên. Trùng `chunk_id` giữa hai văn bản không thể xảy ra trong DB (PK `(namespace_id, chunk_id)`); `fuse_candidates` vẫn fail-closed và nay không làm mất report.

### Quality gate (từ `backend`, `PYTHON_DOTENV_DISABLED=1`)

| Nhóm | Kết quả |
|---|---|
| Product suite (bỏ file legacy) | 1379 passed, 0 failed (mục 6) |
| Legacy diagnostics | 3 failed, 7 passed — **có chủ đích** (`REJECTED[1..3]`), file không đổi (SHA-256 `d0c6f5b4…`) |
| Ruff · `pip check` · `git diff --check` | PASS |

## 4. Giới hạn và những gì chưa xác minh

- **Live: chưa xác minh.** Không có lần gọi Gemini/Embedding/Supabase nào. Mọi kết quả ở trên dùng test double. Hành vi với lỗi thật (loại ngoại lệ thực tế từ SDK/Supabase) chưa được quan sát; một loại ngoại lệ chưa liệt kê vẫn làm mất report (có chủ đích, theo Q1).
- **Manifest namespace đã duyệt:** `backend/.tmp-legal-ingestion/full-run-manifest.json` **không có trong workspace**. Không chạy được preflight của runner live, không biết corpus gồm văn bản/phiên bản nào. Tài liệu `docs/ai/LEGAL_INGESTION_PHASE3C.md` mà `migrations/README.md` dẫn tới không tồn tại.
- **Corpus version (D-12):** quyết định D-12 yêu cầu mỗi report ghi phiên bản corpus. DTO hiện **không có** trường này (chỉ `namespace_id` trong `MvpReferenceContext`; `MvpLegalReference` không có), cũng không có tên/số văn bản hay ngày hiệu lực. Phase 2 **không** đổi DTO nên D-12 **chưa được đáp ứng**; cần phê duyệt DTO riêng.
- **D-16 = PENDING CONFIRMATION.** Tài liệu mâu thuẫn về quyết định embedding (AGENTS.md, DECISION_LOG, LEGAL_VECTOR_STORAGE) trong khi code và migration 0004 dùng `gemini-embedding-2` 768 chiều. Giữ nguyên hiện trạng, không sửa tài liệu quyết định.
- **Chưa đo độ trễ:** bộ ngắt giới hạn số lời gọi sau lỗi, nhưng timeout thực của Supabase client/worker (thuộc đồng đội) chưa biết, và mỗi RPC lỗi vẫn tự thử lại 3 lần trước khi tính là một lỗi.
- **Bộ ngắt chỉ theo số lần lỗi**, không theo thời gian; không có deadline cho cả giai đoạn retrieval.
- **Chưa thăm dò** lỗi từ `generator.generate()` ngoài `QueryGenerationError`.
- **Quan sát về schema:** một `reference_index` ngoài khoảng (>1) làm hỏng schema của cả phản hồi, nên cả lượt chọn rủi ro của model bị bỏ (fallback từ khóa), không chỉ note. Fail-closed, báo cáo vẫn đúng; không thay đổi ở Phase 2.
- **Source sufficiency:** chấm relevance vẫn bằng trùng từ vựng; “relevant” không có nghĩa đủ nguồn. Câu hiển thị cố định không hàm ý đủ nguồn hay hiệu lực.
- Source-Checked là đường pháp lý chủ yếu (lần live trước: 0 `ValidatedEvidence`); demo phải trình bày đúng như vậy.
- Worker/frontend với các cờ mới (`RETRIEVAL_DATA_INVALID`, `RETRIEVAL_CIRCUIT_OPEN`) chưa được thử; cờ là chuỗi tự do trong `review_flags`.

## 5. Không thực hiện (P1, hoãn) và lý do

| ID | Việc | Lý do hoãn |
|---|---|---|
| P1-1 | Parent/exception lookup mở rộng, hoặc câu cố định “có dẫn chiếu chưa kèm theo” | Không có corpus để đo; trích dẫn đã giữ mệnh đề ngoại lệ và kèm câu miễn trừ. `exact_lookup` có sẵn nhưng chưa được dùng. Thêm GraphRAG/reranker/multi-hop bị loại khỏi phạm vi |
| P1-2 | Chấm source sufficiency tốt hơn trùng từ vựng | Cần dữ liệu đánh giá Phase 3 |
| P1-3 | Tên/số văn bản, ngày hiệu lực, corpus version trong DTO (D-12) | Đổi DTO, cần phê duyệt riêng |
| P1-4 | Thăm dò lỗi `generate()` ngoài `QueryGenerationError` | Ngoài phạm vi 2A–2D |
| P1-5 | Retrieval song song, deadline theo thời gian | Cần số đo thật |
| P1-6 | Dọn tài liệu D-16, file bàn giao ingestion thiếu | Cần quyết định của nhóm |
| P1-7 | Một lần chạy live có giới hạn trên namespace development | Cần phê duyệt riêng và manifest; thuộc Phase 3 |

## 6. Kết quả kiểm tra cuối

| Nhóm | Kết quả |
|---|---|
| Product suite (bỏ file legacy) | **PASS:** 1379 passed, 0 failed |
| SKIPPED | 20 (như checkpoint Phase 1; không đổi) |
| Legacy diagnostics | **FAIL có chủ đích:** 3 failed, 7 passed (SHA-256 file `d0c6f5b4…` không đổi) |
| Toàn bộ | 3 failed, 1386 passed, 20 skipped (= product + legacy) |
| Ruff · `pip check` · `git diff --check` | PASS |

So với checkpoint Phase 1 (1332 passed): +47 test mới (14 + 11 + 22), không có regression mới; 3 lỗi còn lại đều là legacy.
