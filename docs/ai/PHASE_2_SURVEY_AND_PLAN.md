# Phase 2 — Legal Evidence Optional & Source Sufficiency: khảo sát và kế hoạch tối thiểu

**Trạng thái: KHẢO SÁT + ĐỀ XUẤT. Chưa triển khai gì.** Mọi mục “đề xuất” dưới đây chưa được nhóm duyệt.
**Ngày:** 2026-11-03 · **Branch:** `feature/ai-reasoning-improvements` (sau commit checkpoint `6e0c8f8`).
**Phạm vi khảo sát:** chỉ đọc code và tài liệu, cộng một lần thăm dò offline bằng test double (không mạng, không ghi vào repo).
Không sửa production code, không gọi Gemini/Embedding/Supabase, không đổi schema/DB, không commit/push, không bắt đầu Phase 3–4.
Deliverable cuối của Phase 2 theo kế hoạch (`PHASE_2_OPTIONAL_LEGAL_EVIDENCE.md`) **chưa được tạo**; tài liệu này không thay thế nó.

## 1. Kết luận ngắn

1. **Không cần xây lại RAG.** Chuỗi Query Generator v1 → Hybrid Retrieval → rewrite tối đa 1 lần → Source-Checked Context → Legal Notes đã có đủ thành phần, có test offline, và phân biệt `ValidatedEvidence` với `SourceCheckedReferenceContext` ở cả kiểu dữ liệu lẫn DTO (`basis`, `legal_status`).
2. **Có một lỗ hổng P0 chứng minh được:** report contract-only chỉ được giữ khi retrieval ném đúng 2 loại lỗi (`GeminiEmbeddingError`, `LegalVectorStoreError`). Một dòng kết quả sai định dạng, thiếu khóa, `None` hoặc lỗi `httpx` lọt ra ngoài sẽ **làm mất toàn bộ report** (mục 4). Đường lỗi đã bắt cũng **chưa có test nào**.
3. **Không có deadline/circuit breaker cho cả giai đoạn retrieval:** tối đa 30 query × 2 lượt (gốc + rewrite) chạy tuần tự, mỗi RPC lỗi còn tự thử lại 3 lần. Khi Supabase hoặc Embedding chậm/hỏng, thời gian chờ có thể kéo dài theo số query (chưa đo; mục 5.2).
4. **Deterministic parent/exception lookup: không cần trước demo (P1).** *Parent* đã có (ngữ cảnh điều chứa đoạn, bắt buộc khi cần, fail-closed). *Exception* (dẫn chiếu “trừ … theo khoản N Điều M”) chưa có tra cứu, nhưng đường hiển thị mới giữ nguyên văn mệnh đề ngoại lệ trong trích dẫn và luôn kèm câu “chưa xác minh hiệu lực và phạm vi áp dụng”. Rủi ro còn lại là người đọc không biết nội dung khoản được dẫn chiếu *không* có trong report (mục 6).
5. **Chưa thể kiểm chứng gì trên dữ liệu thật:** manifest của namespace đã duyệt (`backend/.tmp-legal-ingestion/full-run-manifest.json`) **không có trong workspace này**, tài liệu bàn giao ingestion mà `migrations/README.md` dẫn tới **không tồn tại**, và không có phê duyệt gọi live. Toàn bộ nhận định về chất lượng retrieval là từ code và test giả lập.

## 2. Bản đồ thành phần và mức hoàn thành

| # | Thành phần | Nơi cài đặt | Mức hoàn thành | Bằng chứng / ghi chú |
|---|---|---|---|---|
| 1 | Tách điều khoản, nối trang | `contract_legal_retrieval.extract_contract_clauses` | Xong (Phase 1 đã hậu kiểm, `MAX_CLAUSES=20`) | test offline |
| 2 | Query Generator v1 + ràng buộc nguồn | `GeminiLegalQueryGenerator`, `_prepare_clause`, `_bind_legacy_query` | Xong. Query chỉ chạy khi **chủ đề của chính query** khớp issue có trong nguyên văn | `MAX_QUERIES_TOTAL=30`; lỗi `QueryGenerationError` được map thành cờ. **Lỗi khác từ `generate()` chưa thăm dò** |
| 3 | Hybrid Retrieval (dense + lexical + exact, RRF) | `HybridRetrievalService.retrieve`, `fuse_candidates` | Xong; fail-closed khi lệch danh tính nguồn | `test_legal_retrieval.py` (dense/lexical/exact, RRF, mismatch) |
| 3a | Exact lookup theo số văn bản/điều/khoản/điểm | `retrieve(document_number=…)`, RPC `legal_rag_exact_lookup` | **Có sẵn nhưng không được dùng** bởi luồng review (`_retrieve_query` chỉ truyền text) | grep: không có nơi gọi trong `mvp_contract_review` |
| 4 | Bounded Self-Correction | `_retrieve_query`, `_grade_documents`, `_rewrite_once` | Xong: tối đa 1 rewrite, cụm neo lấy từ nguyên văn; **chấm relevance bằng trùng từ vựng** (≥2 từ và ≥20% từ của query) | test `…retry_then_insufficient_information`, `…no_safe_source_anchor…` |
| 5 | Mở rộng ngữ cảnh + kiểm nguồn | `expand_candidate` | Xong: kiểm namespace/model/hash/scope/parent; chặn amendment | `test_stored_context_expansion_checks_source_and_parent` |
| 6 | `ValidatedEvidence` | `validate_expanded_evidence` | Xong, **rất hẹp**: yêu cầu đủ điều kiện trích dẫn độc lập. Lần live gần nhất trên Điều 6: 80 candidate, 10 context, **0 `ValidatedEvidence`** | `AI_ENGINE_RAG_MVP_FINAL.md` |
| 7 | Source-Checked Context | `validate_reference_context` | Xong: chấp nhận ngữ cảnh đã kiểm nguồn nhưng **không cấp quyền trích dẫn** | cùng báo cáo: 5 context PASS |
| 8 | Chọn excerpt cho Gemini | `_rank_reasoning_references` | Xong: ≤2 excerpt, ≤2.000 ký tự, bỏ tiêu đề/cấu trúc | 3 test |
| 9 | Legal Notes | `validate_risk_selection` | Xong: kiểm `reference_index`, `exact_quote ∈ excerpt`, phạm vi qualifier; **câu hiển thị cố định** `LEGAL_OBSERVATION_TEXT` | `test_risk_selection_validation.py` |
| 10 | Tách `legal_references` / `reference_contexts` / `legal_observations` | `MvpContractRiskItem` | Xong | DTO |
| 11 | Parent context | `ParentContext`, `legal_rag_contexts`, `MISSING_REQUIRED_PARENT_CONTEXT` | Xong | test + migration 0004 |
| 12 | Exception/cross-reference lookup | — | **Chưa có** trong luồng sản phẩm. Kiểm tra “exception chưa thấy nội dung” (`_UNSEEN_EXCEPTION`) chỉ nằm trong `validate_gemini_reasoning`, hàm này chỉ còn script và test legacy gọi | grep |
| 13 | Retry/timeout lớp Supabase | `SupabaseLegalVectorRepository._rpc` | Xong: 3 lần, backoff, không lộ chi tiết lỗi | log có cấu trúc, mã lỗi sạch |

## 3. Source sufficiency, exact quote, reference index, provenance, scope/version

| Hạng mục | Hiện trạng | Đánh giá |
|---|---|---|
| **Source sufficiency** | Chỉ có “relevance” từ vựng. Không có khái niệm “đoạn này đã đủ để trả lời” (ví dụ đoạn chỉ nêu nguyên tắc mà thiếu ngoại lệ). `relevant` ≠ đủ nguồn | Chấp nhận được cho MVP **nếu** ngôn ngữ hiển thị không hàm ý đủ nguồn. Câu cố định hiện nay đã làm vậy. Đo chất lượng thật thuộc Phase 3 |
| **Exact quote** | `exact_quote in reference.excerpt` (chuỗi con; không bắt buộc duy nhất, không trả offset) + kiểm qualifier trong câu bao quanh (ngoại lệ, “nếu/khi”, thời hạn, “trong thời hạn thuê”) | Đủ cho “trích dẫn có thật”. Không chứng minh quote **liên quan đến rủi ro cụ thể**; note là “đoạn tham khảo liên quan đến điều khoản”, không gắn với một risk |
| **Reference index** | `0 ≤ index < len(references)` (≤2 sau khi chọn); lỗi → bỏ note, đếm `rejected_notes`, cờ `LEGAL_NOTE_REJECTED` | Tốt. Note bị loại **không** làm rơi risk hay report |
| **Provenance** | Mỗi reference/observation có `document_id`, `source_sha256`, `scope_id`; `MvpReferenceContext` có thêm `namespace_id`, `chunk_id`, `source_span` | Đủ để truy ngược nguồn. **Thiếu thông tin cho con người**: không có tên/số văn bản, ngày hiệu lực hay phiên bản corpus trong DTO |
| **Scope/version** | Kiểm lúc mở rộng: namespace, model, revision, chiều vector, chính sách, hash phê duyệt, scope, hash nguồn. Văn bản có `amendment_roles` bị chặn khỏi cả hai đường | Chặt. Lưu ý nhỏ: `target_documents` được khóa theo `document_number`, hai phiên bản cùng số sẽ ghi đè nhau; không ảnh hưởng hiện tại vì resolver không được dựng trong `build_mvp_contract_review_service` (amendment luôn bị chặn) |
| **Quyết định D-12** | “Mỗi report ghi phiên bản corpus đã dùng” | **Chưa thấy** trường corpus/namespace version ở cấp report (chỉ `namespace_id` trong `MvpReferenceContext`). Cần quyết định có thêm không (đổi DTO → cần phê duyệt riêng) |
| **ValidatedEvidence vs Source-Checked** | Hai kiểu riêng, hàm riêng, `basis` và `legal_status` khác nhau; Source-Checked không cấp quyền trích dẫn | Phân biệt đúng. Lưu ý: `report.status = "ready_for_human_review"` đặt khi có **một trong hai** loại; nên giữ tên nhưng cần chú thích ở UI rằng đó không phải “đã xác minh” (P1, thuộc Phase 4) |

Thực tế vận hành: vì `ValidatedEvidence` hiếm hoặc bằng 0, **đường hiển thị pháp lý chủ yếu sẽ là Source-Checked Context**. Demo phải trình bày đúng như vậy.

## 4. Bằng chứng: report contract-only có bền khi retrieval lỗi không?

Thăm dò offline: `MvpContractReviewService` thật + test double (`Generator`, `Retrieval` từ `test_mvp_contract_review.py`), cho `retrieve()`/`expand()` ném từng loại lỗi. Không mạng. Script nằm ngoài repo (phụ lục A).

| Tình huống | Kết quả quan sát | Nhận xét |
|---|---|---|
| `GeminiEmbeddingError("provider_timeout")` | **Giữ report**; 1 risk, `retrieval_status=insufficient_information`, cờ `RETRIEVAL_SERVICE_UNAVAILABLE`, attempt `abstain` | Đúng thiết kế |
| `LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")` | Giữ report, như trên | Đúng |
| `LegalVectorStoreError("DATABASE_EVIDENCE_READ_FAILED")` (ở `expand`) | Giữ report | Đúng |
| Dòng sai định dạng → `fuse_candidates` ném `ValueError("invalid retrieval payload")` | **MẤT TOÀN BỘ REPORT** (`ValueError`) | Lỗ hổng |
| Thiếu khóa `chunks` trong kết quả `load_evidence` → `KeyError` | **MẤT TOÀN BỘ REPORT** | Lỗ hổng |
| RPC trả `None` → `TypeError` | **MẤT TOÀN BỘ REPORT** | Lỗ hổng |
| `httpx.ReadTimeout` thoát ra ngoài | **MẤT TOÀN BỘ REPORT** | Lỗ hổng |

Nguyên nhân: `_retrieve_query` chỉ có `except (GeminiEmbeddingError, LegalVectorStoreError)`. `fuse_candidates` cố ý fail-closed bằng `ValueError` khi một dòng lệch danh tính; hành vi đó đúng cho *kết quả của query đó* nhưng hiện nó lan ra làm hỏng cả hợp đồng. Một dòng corpus hỏng sẽ phá mọi hợp đồng chạm tới nó.

Khoảng trống test: `grep` toàn repo cho `RETRIEVAL_SERVICE_UNAVAILABLE` chỉ thấy code sản phẩm; **không test nào** kiểm đường lỗi retrieval của `MvpContractReviewService` (kể cả hai loại lỗi đã được bắt).

Các tình huống khác (đọc code và test hiện có, không thăm dò thêm): không có candidate → giữ report (`insufficient_information`); có candidate nhưng không qua kiểm nguồn → `candidates_not_validated`; note bị loại → cờ `LEGAL_NOTE_REJECTED`, risk giữ nguyên; reasoner lỗi → fallback giữ risk theo từ khóa (Phase 1); lỗi `generate()` ngoài `QueryGenerationError` → **chưa thăm dò**.

Rò claim sai qua “shared explanation”: đã đóng ở Phase 1 (diễn giải sinh từ danh mục 13 khung câu, `LEGAL_OBSERVATION_TEXT` cố định, `legal_context_explanation` cố định). Phase 2 chỉ cần một test hồi quy khẳng định điều đó khi note bị loại.

## 5. Rủi ro khác

### 5.1 Nhất quán tài liệu (chỉ nêu, không tự sửa)

- `AGENTS.md` ghi D-16 (2026-10-27) là quyết định embedding BKAI 768 chiều; `DECISION_LOG.md` D-16 là **Gemini Vision OCR**; `LEGAL_VECTOR_STORAGE.md` nói BKAI **chưa được duyệt**; code, migration 0004 và namespace đã duyệt dùng **`gemini-embedding-2`, 768 chiều**. Cần nhóm xác nhận quyết định embedding đang dùng và nơi ghi nó. Tôi coi “Gemini Embedding 2” là hiện trạng triển khai, không phải quyết định đã duyệt.
- `backend/migrations/README.md` dẫn tới `docs/ai/LEGAL_INGESTION_PHASE3C.md` — **file không tồn tại**.
- Manifest namespace đã duyệt không có trong workspace; không xác minh được corpus gồm văn bản nào, phiên bản/hiệu lực nào.

### 5.2 Thời gian và chi phí retrieval (ước tính, chưa đo)

Giai đoạn retrieval chạy **trước** sàng lọc, tuần tự, không có ngân sách thời gian chung. Cận trên số lượt: 30 query (`MAX_QUERIES_TOTAL`), mỗi query ≤ 2 lượt (gốc + 1 rewrite), mỗi lượt gồm 1 lần embed (có count_tokens) và 2–3 RPC; mỗi RPC lỗi tự thử lại tối đa 3 lần (backoff ≈ 0,25–0,75 s rồi 0,5–1,5 s, chưa tính timeout của client). Khi dịch vụ hỏng, mỗi query phải tự phát hiện lại lỗi. Không có circuit breaker. Chưa biết timeout của Supabase client hay của worker (phần của đồng đội), nên chưa thể nêu số giây thực. Chính sách rate limit cho review cũng chưa được chốt (`AGENTS.md`).

### 5.3 Quy tắc tổng quát hóa

Các bảng cụm neo/chủ đề (`_ANCHORS`, `_QUERY_TOPICS`) là cơ chế nhận diện chủ đề đã được các phase trước chấp nhận; chúng không thuộc phạm vi Phase 2 và không nên mở rộng ở đây. Bất kỳ phát hiện dẫn chiếu ngoại lệ nào (mục 6) chỉ được dùng regex cho **cú pháp tham chiếu** (“khoản N Điều M”), không để quyết định ngữ nghĩa.

## 6. Có cần deterministic parent/exception lookup trước demo không?

**Khuyến nghị: không (P1). Đã có parent; hoãn exception.**

| Câu hỏi | Trả lời |
|---|---|
| Parent lookup | **Đã có** và bắt buộc: chunk có `parent_context_id` thì phải tìm được context cùng namespace/document/hash/scope, nếu không thì chặn (`MISSING_REQUIRED_PARENT_CONTEXT`) |
| Exception lookup | Chưa có. Trích dẫn giữ nguyên mệnh đề ngoại lệ (kiểm bởi `_validate_reference_quote_scope`) nên người đọc **thấy** có ngoại lệ. Thiếu: không có thông báo rằng nội dung khoản được dẫn chiếu không nằm trong report |
| Vì sao chưa nên làm trước demo | (a) `ValidatedEvidence` ≈ 0 và chủ yếu chỉ có Source-Checked: thêm tra cứu làm tăng số đoạn hiển thị mà chưa có đo đạc chất lượng; (b) quan hệ dẫn chiếu phải xác định đúng văn bản/phạm vi/phiên bản, chuỗi dẫn chiếu có thể sang văn bản khác hoặc bị sửa đổi (đang bị chặn); (c) sai ở đây tạo ra nội dung pháp lý *trông có nguồn* nhưng sai điều; (d) không có corpus/manifest để kiểm thử thật |
| Nếu vẫn muốn giảm rủi ro hiển thị | Phương án nhỏ hơn lookup: thêm **một câu cố định** “Đoạn này dẫn chiếu tới quy định khác chưa kèm theo báo cáo” khi trích dẫn chứa tham chiếu cú pháp tới khoản/điều/điểm. Fail-open (không phát hiện chỉ mất thông báo). Chưa nằm trong P0; cần quyết định vì thêm văn bản hiển thị mới và có thể cần cờ mới (xem Q4) |
| Điều kiện nếu sau này làm lookup (P1) | Chỉ 1 bước; cùng `document_id` + `scope_id` + `source_sha256` với đoạn gốc; dùng RPC `exact_lookup` có sẵn rồi lọc lại theo `document_id`; khớp mơ hồ hoặc đích có `amendment_roles` → “thiếu nguồn”, không đoán; đi qua `expand` + `validate_reference_context` như mọi đoạn khác; ngân sách +1 RPC cho mỗi tham chiếu, tối đa 2 |

## 7. Phân loại P0 / P1

**P0 — bắt buộc cho demo 19/11 (không đổi schema, không đổi DTO):**

| ID | Việc | Độ phức tạp | Ghi chú |
|---|---|---|---|
| P0-1 | Khoanh vùng lỗi retrieval theo từng query: mọi lỗi không mong đợi trong `_retrieve_query` → attempt `abstain`, cờ `RETRIEVAL_SERVICE_UNAVAILABLE`, ghi **tên loại lỗi** (không ghi nội dung), report contract-only vẫn trọn vẹn | **S** (≈ 0,5 ngày) | Phải tách “lỗi dữ liệu corpus” (fail-closed cho query đó) với “lỗi lập trình”; không nuốt im lặng — có log. Xem Q1 |
| P0-2 | Giới hạn thời gian/lỗi cho cả giai đoạn retrieval của một hợp đồng: sau N lỗi dịch vụ liên tiếp, các query còn lại ghi `budget_blocked` với cờ riêng và không gọi nữa | **S–M** (≈ 0,5–1 ngày) | Cần trạng thái dùng chung giữa các điều khoản (một đối tượng nhỏ truyền vào `_prepare_clause`). Xem Q2 |
| P0-3 | Bộ test bất biến Phase 2 (mục 8) | **M** (≈ 1 ngày) | Toàn bộ bằng test double, không mạng |
| P0-4 | Deliverable `PHASE_2_OPTIONAL_LEGAL_EVIDENCE.md`: hiện trạng, giới hạn, bảng PASS/FAIL/SKIP | **S** (≈ 0,5 ngày) | Nêu rõ chưa có live |

**P1 — có thể hoãn:**

| ID | Việc | Độ phức tạp | Lý do hoãn |
|---|---|---|---|
| P1-1 | Tra cứu parent/exception 1 bước (mục 6) hoặc câu cố định “có dẫn chiếu chưa kèm theo” | M (1–2 ngày) | Chưa có corpus/đo đạc; rủi ro hiển thị đã được giảm bởi qualifier + câu miễn trừ |
| P1-2 | Source sufficiency tốt hơn grading từ vựng | M–L | Cần dữ liệu đánh giá của Phase 3; tránh thêm regex |
| P1-3 | Thông tin cho con người trong DTO (tên/số văn bản, ngày hiệu lực, corpus version — D-12) | S–M | **Đổi DTO**: cần phê duyệt riêng; ngoại lệ DTO của Phase 1 không phải giấy phép |
| P1-4 | Thăm dò/ bao phủ lỗi `generate()` ngoài `QueryGenerationError` | S | Thuộc chuỗi Query Generator; nên làm cùng P0-1 nếu thăm dò cho thấy hở |
| P1-5 | Chạy retrieval song song theo điều khoản để giảm độ trễ | M | Đổi mô hình đồng thời; chưa có số đo cho thấy cần |
| P1-6 | Dọn tài liệu: D-16/embedding, file `LEGAL_INGESTION_PHASE3C.md` thiếu | S | Cần nhóm quyết định; không sửa `AI_PIPELINE.md` |
| P1-7 | Một lần chạy live có giới hạn trên namespace development | M | Cần phê duyệt riêng và manifest; thuộc Phase 3 |

## 8. Kế hoạch triển khai tối thiểu (tái sử dụng code hiện có)

Nguyên tắc: một thay đổi nhỏ trong `mvp_contract_review.py`, test mới, không file production mới, không đổi DTO/schema/DB/frontend/worker. TDD: viết test đỏ trước.

| Bước | Nội dung | File | Test |
|---|---|---|---|
| 2A | Test đặc tả ranh giới retrieval (7 tình huống ở mục 4 + loại bỏ trùng) → đỏ → sửa `_retrieve_query` (P0-1) | `mvp_contract_review.py` (~15 dòng); test mới `test_retrieval_containment.py` | Với mỗi lỗi: report còn, số risk bằng báo cáo không-retrieval, không reference, cờ đúng, **không** chứa thông điệp lỗi |
| 2B | Bộ đếm lỗi dịch vụ dùng chung theo hợp đồng + dừng sớm (P0-2) | `mvp_contract_review.py` (`_prepare_clause`, `review_clauses_diagnosed`) | N lỗi → các query sau không gọi retrieval (đếm lời gọi bằng double); các điều khoản sau vẫn có risk theo từ khóa |
| 2C | Test bất biến theo danh sách của kế hoạch: *không reference*; *reference sai* (index ngoài khoảng, quote không có trong excerpt, quote bỏ qualifier); *điều khoản được dẫn chiếu vắng* (`MISSING_REQUIRED_PARENT_CONTEXT`); *trùng chunk giữa hai văn bản* (fail-closed, kết hợp 2A không mất report); *cha–con đúng*; *scope/namespace lệch* (`SOURCE_IDENTITY_MISMATCH`); *retrieval lỗi/fallback*; *note bị loại không đổi phần contract-only* (so sánh item có/không reference) | thêm vào test hiện có hoặc `test_phase2_contract_only_invariants.py` | Hầu hết các cấu phần đã có test riêng lẻ; việc mới là test **ở mức dịch vụ** |
| 2D | Viết `PHASE_2_OPTIONAL_LEGAL_EVIDENCE.md` + chạy quality gate 3 con số (product / legacy `3 failed, 7 passed` / full) | docs | PASS/FAIL/SKIP rõ |
| 2E *(chỉ nếu được duyệt)* | Câu cố định cho dẫn chiếu chưa kèm theo hoặc lookup 1 bước (P1-1) | tùy phương án | tùy phương án |

Tổng ước tính 2A–2D: **khoảng 2,5–3 ngày làm việc**, nằm trong khung 09–11/11 của kế hoạch. Rủi ro lịch: nếu P0-2 cần đổi chữ ký hàm công khai hoặc cần DTO cờ mới.

## 9. Quyết định cần người kiểm duyệt

| # | Câu hỏi | Đề xuất của tôi |
|---|---|---|
| Q1 | P0-1: bắt `Exception` rộng ở ranh giới từng query, hay liệt kê (`ValueError`, `KeyError`, `TypeError`, `httpx.HTTPError`, `pydantic.ValidationError`)? | Liệt kê loại lỗi dữ liệu + lỗi truyền tải; để lỗi lập trình thực sự (ví dụ `AttributeError`) vẫn nổi lên trong test. Mọi trường hợp đều log loại lỗi |
| Q2 | P0-2: ngưỡng dừng sớm — 1 hay N lỗi liên tiếp? Có thêm deadline theo giây không? | 2 lỗi dịch vụ liên tiếp (không tính lỗi dữ liệu của một query); chưa thêm deadline vì timeout thực do worker/client quyết định |
| Q3 | Query bị bỏ do dừng sớm ghi `budget_blocked` (giá trị sẵn có) hay cần giá trị outcome mới? | Dùng `budget_blocked` + một cờ riêng; tránh đổi `Literal` của DTO |
| Q4 | Có cần câu cố định “dẫn chiếu chưa kèm theo” trước demo không (mục 6)? | Không cần cho P0; quyết định sau khi xem ví dụ thực tế ở Phase 3 |
| Q5 | Có thêm trường cho con người (tên/số văn bản, hiệu lực, corpus version) vào DTO? | Hoãn; nếu thêm, xin phê duyệt DTO riêng và làm cùng Phase 4 vì frontend phải hiển thị |
| Q6 | Nhóm xác nhận quyết định embedding đang dùng (Gemini Embedding 2) và nơi ghi (xung đột D-16) | Cần quyết định của nhóm; tôi không sửa tài liệu quyết định |
| Q7 | Có cho phép **một** lần live retrieval có giới hạn (cần manifest) để kiểm chứng giả định “Source-Checked là đường chính”? | Để Phase 3, khi đã có kế hoạch live cụ thể |
| Q8 | Chính sách rate limit cho review và quota retrieval | Chờ nhóm chốt; Phase 2 chỉ giới hạn số query (đã có) |

## 10. Blocker và giới hạn kiểm chứng

**Blocker (không chặn P0, có chặn kết luận về chất lượng):**
1. Không có phê duyệt gọi live; manifest namespace đã duyệt không có trong workspace → không chạy được preflight của runner live và không biết corpus.
2. Quyết định embedding/D-16 mâu thuẫn giữa các tài liệu (mục 5.1).
3. Tài liệu bàn giao ingestion thiếu.
4. G5b vẫn BLOCKED/DEFERRED (Phase 1); mọi kết luận về chất lượng phát hiện rủi ro nằm ngoài Phase 2.
5. Đổi DTO (tên văn bản, corpus version) cần phê duyệt riêng.

**Chưa kiểm chứng:** hành vi với Supabase/Embedding thật; thời gian chạy thật của giai đoạn retrieval; chất lượng retrieval trên hợp đồng thật; lỗi từ `generate()` ngoài `QueryGenerationError`; tích hợp worker/frontend; nội dung và hiệu lực của corpus. Chưa chạy lại bộ kiểm tra đầy đủ cho tài liệu này (chỉ đọc code và một lần thăm dò offline); quality gate ở checkpoint Phase 1 vẫn là mốc gần nhất: product 1332 passed / 20 skipped, legacy 3 failed + 7 passed (có chủ đích).

## Phụ lục A — cách tái hiện lần thăm dò (ngoài repo)

Chạy từ `backend` bằng `.venv`, `PYTHON_DOTENV_DISABLED=1`. Dùng `Generator`, `Retrieval`, `extraction` có sẵn trong `app/tests/ai/test_mvp_contract_review.py`; lớp con `Failing(Retrieval)` ném lỗi trong `retrieve()` hoặc `expand()`; gọi `MvpContractReviewService(Generator(["deposit"], ["Tiền đặt cọc được hoàn trả trong trường hợp nào?"]), Failing(...)).review_extraction(extraction(TEXT))` cho từng lỗi: `GeminiEmbeddingError("provider_timeout")`, `LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")`, `LegalVectorStoreError("DATABASE_EVIDENCE_READ_FAILED")`, `ValueError` thật từ `fuse_candidates("ns", {"dense": [{"chunk_id": "x", "payload": {}}]})`, `KeyError("chunks")`, `TypeError`, `httpx.ReadTimeout`. Kết quả ở mục 4. Bước 2A sẽ biến các tình huống này thành test chính thức.
