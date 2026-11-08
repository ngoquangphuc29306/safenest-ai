# AI × Backend — Phase III-F: Report Bridge

Ngày: 2026-11-04. Nền `9908543` + thay đổi chưa commit của III-A…E (giữ nguyên). Chưa commit/push.
Không Gemini/Supabase live, không apply migration, không sửa AI core / `AI_PIPELINE.md` / report schema / policy / quote verifier / migration 0014–0017 / worker / API, không bật flag, không `RealLegalRagAIAdapter`, không đọc `.mcp.json`.

## 1. Files changed (chưa commit)
| File | |
|---|---|
| `backend/app/services/report_bridge.py` | **mới**: `bridge_risk_report`, `build_candidate`, `ReportBridgeError`, `BridgeResult`, `BridgeOmissions`, các bảng ánh xạ và câu chữ `TEXT_*` |
| `backend/app/tests/test_report_bridge.py` | **mới**: 77 test (fixture dùng chính `render_clause` của AI core + validator thật của backend) |
Không file nào khác thay đổi trong lượt này.

## 2. Hợp đồng đầu vào/đầu ra (đọc từ code, không đoán theo tên)
**Vào** — `MvpContractRiskReport` (`schemas/mvp_contract_review.py`, frozen, `extra=forbid`): `contract_id`, `ocr_run_id`, `status ∈ {ready_for_human_review, needs_review, insufficient_information}`, `items ≤ 20` (`MvpContractRiskItem`), `review_flags`, `screening_status/coverage`, và các chuỗi cố định (`legal_status`, `attention_legend`, `disclaimer`). Mỗi item = **một điều khoản**: `source_text`, `source_segments` (trang, offset, hash), `potential_risks[]` (`issue_code ∈ RiskTopic`, `description`, `reason`, `source_spans[]`), `issue_explanation`, `unclear_points`, `student_questions`, `attention_level ∈ {clarify_before_signing, human_review_needed}`, `legal_references/reference_contexts/legal_observations` (nguồn RAG), `screening_*`, `review_flags`, telemetry.
**Ra** — `LLMCandidateReport` (`schemas/reviews.py`): `document_summary` (10–1000), `findings ≤ 30` (mỗi finding: `category`, `severity`, `title` 5–200, `quote_candidate_text ≤ 1000`, `quote_candidate_page ≥ 1`, `explanation` 20–2000, `cited_law_keywords`, `recommended_questions/actions ≤ 5 × ≤ 300`, `limitations`), `overall_summary` (20–1500), `overall_limitations`; kèm `AnalysisEvidence` (`input_quality`, `pages`, `evidence_sufficient`, `assessed_risk`, `uncertain_pages`) → `PipelineOutput`. Backend tự gán `finding_id`, `quote_status` (qua `verify_quote`), `legal_references`, `UNVERIFIED_BASIS`, `overall_risk_level` (từ `evidence`, không từ candidate), `disclaimer`.

### Bảng ánh xạ trường → trường
| Backend | Nguồn / quy tắc | Loại |
|---|---|---|
| `findings[i]` | mỗi `item` **có ≥1 `potential_risk`**, đúng thứ tự AI; không sắp xếp lại | biến đổi có quy tắc |
| `category` | `issue_code` qua `CATEGORY_BY_ISSUE_CODE` (10 mã `RiskTopic`); các mã khác nhau trong một finding ⇒ `other`; mã lạ ⇒ lỗi `unsupported_mapping` | bảng tường minh |
| `severity` | **AI không cung cấp.** `attention_level` ánh xạ sang `informational` cho cả hai mức (`DEFAULT_SEVERITY_BY_ATTENTION`); mức AI được giữ bằng chữ trong `limitations`. Có thể truyền bảng riêng (owner) — được kiểm tra | **chặn bịa; cần owner nếu muốn chia mức** |
| `title` | `"Điều khoản cần làm rõ: " + ≤3 nhãn catalog của AI` (lấy từ phần trước dấu `:` của `description`), nhãn thừa ⇒ `" và N mục khác"` | bridge ghép từ chữ của AI |
| `quote_candidate_text/page` | nguyên văn `item.source_text` nếu ≤1000 ký tự, một trang và có trong `pages[trang]` (so sánh sau chuẩn hóa NFC + gộp khoảng trắng); không thì span nguồn đầu tiên ≤1000 của risk đầu tiên (kèm ghi chú "một phần"); không có span nào vừa ⇒ `None/None` (kèm ghi chú). **Không bao giờ cắt, nối hay sửa chữ** | trực tiếp, có kiểm tra |
| `explanation` | `issue_explanation` + với mỗi risk theo thứ tự AI: `description + reason`, rút về `description`, hoặc bỏ cả khối nếu quá 2000 ký tự; ghi số lượng vào `limitations` | AI wording, greedy xác định |
| `recommended_questions` | `student_questions`: giữ **nguyên từng câu**, ≤5, mỗi câu ≤300 | trực tiếp, loại nguyên khối + thông báo |
| `recommended_actions` | `unclear_points` (cùng quy tắc) | như trên |
| `cited_law_keywords` | `[]` luôn (không có resolver trong runtime MVP) | cố định |
| `limitations` (finding) | câu mức lưu ý (chữ của bridge), tình trạng nguồn pháp luật, chưa sàng lọc đầy đủ, ghi chú trích dẫn, các số lượng bị loại, cờ AI hợp lệ | bridge |
| `document_summary` | **AI không có tóm tắt nội dung**: câu *cấu trúc* "AI đã sàng lọc N điều khoản…; K điều khoản có điểm…" (N lấy từ `screening_coverage` nếu có, nếu không từ số item) | không bịa nội dung |
| `overall_summary` | câu theo `status` của AI + "K trong N điều khoản…" + lời khuyên cố định | bridge |
| `overall_limitations` | câu cố định (mức lưu ý, nguồn chưa xác minh, không đánh giá rủi ro tổng thể) + số điều khoản không nêu được điểm / chưa sàng lọc đầy đủ + cờ cấp báo cáo | bridge |
| `evidence.input_quality / pages / uncertain_pages` | **tham số của người gọi** (kết quả trích xuất tin cậy); bridge chỉ kiểm tra | không suy ra |
| `evidence.assessed_risk`, `evidence_sufficient` | luôn `UNDETERMINED`, `False` ⇒ rủi ro tổng thể của backend luôn `undetermined` | cố định |
| (định danh) | `report.contract_id` phải bằng `contract_id` tin cậy của người gọi, sai ⇒ `identity_mismatch` | kiểm tra |

**AI core không cung cấp:** severity, category (chỉ có chủ đề), overall risk, tóm tắt nội dung, tiêu đề, trang của trích dẫn cho điều khoản dài. **Backend yêu cầu nhưng không suy ra an toàn:** severity, overall risk, document_summary (nội dung). **Bị chặn/đánh dấu chưa xác minh:** mọi `legal_references`, `reference_contexts`, `legal_observations` (không đưa vào báo cáo, chỉ đếm).

## 3. Quyết định ánh xạ và lý do
- **Một finding cho mỗi điều khoản** (không phải mỗi risk): đúng nhóm của AI, ≤20 finding < 30 nên không bao giờ phải cắt; category/severity chỉ tính một lần.
- **Điều khoản không có risk** không thành finding (mức lưu ý `human_review_needed` ở đó nghĩa là "không gắn được chủ đề", không phải cảnh báo). Chúng **không biến mất**: được đếm vào `overall_limitations` ("N điều khoản không nêu được điểm cần chú ý…", "M điều khoản chưa được sàng lọc đầy đủ…") để vắng mặt không bị đọc thành "sạch".
- **Severity = `informational`** vì `attention_level` được AI mô tả rõ là không phải mức độ trái pháp luật; chia `low/medium/high` là suy diễn. Đây là **quyết định owner còn mở** — bridge cho phép truyền bảng riêng nhưng mặc định không bịa.
- **Overall risk không bao giờ được nâng/hạ**: cố định `undetermined`.

## 4. Xung đột với policy ngôn từ của backend (phát hiện bằng thực nghiệm)
Chạy chính `validate_candidate_policy` trên chữ của AI core:
1. **Bốn chuỗi cố định của AI bị policy từ chối** nếu sao chép: `LEGAL_STATUS_UNVERIFIED` ("Chưa xác minh hiệu lực pháp lý"), `REFERENCE_STATUS_UNVERIFIED`, `attention_legend` ("…không phải đánh giá mức độ trái pháp luật hay kết luận pháp lý") và `attention_basis` (biến thể có risk, "…không phải mức độ vi phạm pháp luật"). Policy coi các cụm "hiệu lực pháp lý / trái pháp luật / vi phạm pháp luật" là nhận định pháp lý dù được phủ định. ⇒ **bridge không sao chép chúng**; dùng câu `TEXT_*` do bridge soạn (đều được test chạy qua policy). `legal_context_explanation`: 2 trong 3 biến thể (`validated_reference_available`, `source_checked_reference_available`) bị policy từ chối, biến thể `no_validated_reference` được chấp nhận (đã kiểm); bridge không sao chép biến thể nào mà dùng câu cố định theo số đoạn tham khảo (có/không).
2. **13/13 mẫu catalog rủi ro** của AI (nhãn, câu làm rõ, lý do, 2 câu hỏi), `ORIGIN_SENTENCE`, `NO_RISK_EXPLANATION`, ghi chú sàng lọc chưa đầy đủ đều **được** policy chấp nhận (có test cho từng loại).
3. **Rủi ro vận hành thật:** AI chèn cụm trích **nguyên văn từ hợp đồng** vào `description`, câu hỏi và `unclear_points`. Nếu hợp đồng có cụm như "đảm bảo hoàn lại tiền cọc trong mọi trường hợp" hoặc "hợp đồng này vô hiệu nếu … vi phạm pháp luật", policy từ chối **cả candidate** (đã tái hiện), regeneration tạo lại đúng bản đó ⇒ review `failed/SCHEMA_VALIDATION_FAILED`. Cách xử lý: bridge hỏi chính policy của backend từng đoạn văn; đoạn bị từ chối được **loại nguyên khối** (không sửa), đếm vào `BridgeOmissions.policy_excluded`, và finding ghi "N nội dung gợi ý bị loại khỏi báo cáo vì chứa cụm từ trích từ hợp đồng…". Trích dẫn hợp đồng vẫn nằm trong kênh `quote_candidate_text` (policy không kiểm kênh này) nên người dùng vẫn thấy nguyên văn. *Đây là giảm thiểu, không phải giải pháp:* phần lời gợi ý của AI cho điều khoản đó bị mất.

## 5. Chính sách nguồn pháp luật (MVP)
- `legal_references = []` luôn: bridge không có đường nào tạo `LegalReference`, UUID, URL hay trích dẫn; `cited_law_keywords = []` nên backend không gọi resolver mà tự gắn `UNVERIFIED_BASIS` cho mọi finding và cho báo cáo. Không có xung đột với schema hay validator: danh sách rỗng là hợp lệ.
- Nội dung RAG không bị che giấu: mỗi finding ghi số đoạn tham khảo đã tìm thấy nhưng chưa xác minh và không được đưa vào báo cáo (`reference_passages`), cùng số nhận xét dựa trên chúng (`legal_observations`). Văn bản của đoạn tham khảo **không** được tái đăng (có test).
- Điểm truy xuất/điểm số không được dùng như bằng chứng hiệu lực.
- Hiển thị nguồn chưa xác minh cho người dùng: cần thay đổi hợp đồng riêng (đã quyết định ở các phase trước).

## 6. Xử lý trích dẫn (Task 3)
- Bridge kiểm tra trước, dùng đúng `normalized()` của `review_quotes` (NFC + gộp khoảng trắng): chuỗi trích có nằm trong `pages[trang]` không. Có ⇒ gửi **nguyên văn gốc** (không chuẩn hóa chữ gửi đi). Trang thiếu hoặc không chứa chuỗi ⇒ `ReportBridgeError("invalid_quote")` — **từ chối, không sửa, không hạ xuống `None` âm thầm** (dữ liệu không nhất quán giữa báo cáo AI và bằng chứng trích xuất).
- Việc *xác minh* vẫn hoàn toàn do `verify_quote` của backend: quote chỉ `verified` khi đủ câu/ngữ cảnh (kể cả ngoại lệ, điều kiện); đoạn thiếu ngữ cảnh hoặc trang `uncertain_pages` ⇒ `uncertain` — bridge không nâng cấp, không giả vờ đã xác minh.
- Điều khoản trùng văn bản hai lần trên một trang: giữ nguyên chuỗi và trang (backend không chọn thay một lần xuất hiện); điều khoản nhiều trang hoặc >1000 ký tự: dùng span đầu tiên bó theo nguồn và ghi "chỉ là một phần"; không có span vừa: không có trích dẫn và ghi "xem nguyên văn".
- Offset AI cung cấp (`start_offset/end_offset` trong khối) không dùng cho backend (backend xác minh bằng nội dung trang, không bằng offset); chúng đã được AI core kiểm độ dài khớp văn bản.
- Điều kiện để pass: trang trong `pages` phải chứa văn bản các khối mà AI đã dùng — **adapter thật phải dựng `pages` từ chính các khối OCR đó** (blocker).

## 7. Giới hạn số finding (Task 2)
Báo cáo AI hợp lệ có tối đa 20 item (<30), nên không thể vượt. Phòng thủ: `build_candidate` từ chối `> 30` với `too_many_findings` (test dựng 31 finding trực tiếp). Báo cáo AI bị dựng vòng qua validator (`model_construct`, 21 item) bị `malformed_input` nhờ kiểm tra lại. Không bao giờ cắt hay gộp; không tăng giới hạn backend.

## 8. Phân loại lỗi (Task 5)
`ReportBridgeError.code` (message = code, không kèm văn bản): `malformed_input` (không phải/không hợp lệ `MvpContractRiskReport`, cờ chứa văn bản tự do, `pages` sai kiểu), `missing_required` (thiếu `pages`/`input_quality`/`contract_id`), `invalid_enum` (severity/quality sai), `unsupported_mapping` (mã chủ đề lạ; `issue_explanation` không dùng được), `invalid_quote`, `too_many_findings`, `candidate_schema` (bản dựng không qua schema backend), `identity_mismatch`. "Unsupported legal references" không phải lỗi: nguồn RAG luôn được loại và đếm theo chính sách ở mục 5. Lỗi mang `clause_id` (định danh của AI core) nhưng không mang chữ hợp đồng, đầu ra nhà cung cấp hay bí mật; `__cause__` luôn rỗng. Không có `except` nuốt lỗi để tạo báo cáo giả; regeneration và validation của backend không bị đụng tới.

## 9. RED/GREEN
- **RED:** `ImportError: cannot import name 'report_bridge'` (module chưa có).
- **GREEN:** 72/73 ngay lần đầu — 1 lỗi là fixture của tôi (5 `unclear_points` vượt trần 4 của chính AI core nên bị chặn đúng); sửa fixture, không sửa mã.
- **RED thứ hai (phát hiện xung đột chính sách):** thêm test cho cụm từ trong hợp đồng bị policy từ chối ⇒ 3 failed; cài `_admissible/_fit/_explanation` ⇒ pass.
- **Bổ sung kiểm tra danh tính** (`contract_id`) ⇒ 77 test.
- **Mutation check** (tắt từng quyết định ⇒ test phải fail; khôi phục byte-for-byte): severity phân mức (1 fail), bảng category (2), kiểm tra trích dẫn (2), overall risk (1), trần finding (1), kiểm tra lại báo cáo (1), lọc cờ (1), sao chép `attention_basis` (19), che giấu nguồn tham khảo (1), trần danh sách (1), loại im lặng (1), giữ item rỗng (1), category hỗn hợp (1), loại văn bản bị policy từ chối (2, ×3 biến thể), kiểm tra `contract_id` (1). (Một mutant gõ sai không áp dụng được đã làm lại.)
- Phủ 20 hạng mục của đề: 1 minimal ✔; 2 nhiều finding ✔; 3 mọi severity ✔; 4 mọi category (10 mã + hỗn hợp + lạ) ✔; 5 trích hợp lệ ✔; 6 thiếu/sai trích ✔; 7 Unicode/OCR whitespace ✔; 8 trùng văn bản ✔; 9 thiếu trường tùy chọn ✔; 10 thiếu trường bắt buộc ✔; 11 rỗng ✔; 12 >30 ✔; 13 enum sai ✔; 14 overall risk ✔; 15 `UNVERIFIED_BASIS` ✔; 16 không có `LegalReference` ✔; 17 xác định ✔; 18 regeneration ✔; 19 không rò dữ liệu ✔; 20 backend chấp nhận ✔.

## 10. Kết quả tích hợp offline
`MvpContractRiskReport` tổng hợp → `bridge_risk_report` → `generate_validated_report` (hàm `_generate_validated_report` thật, adapter giả trả `PipelineOutput`) → `ContractReviewReport`. Ví dụ (rút gọn) cho một điều khoản đặt cọc và một điều khoản không có risk:
- Candidate: `category=deposit`, `severity=informational`, `title="Điều khoản cần làm rõ: Tiền cọc"`, trích dẫn = nguyên văn điều khoản, trang 1, `cited_law_keywords=[]`; `overall_limitations` gồm câu mức lưu ý, "không trích dẫn văn bản pháp luật…", "không đánh giá mức rủi ro tổng thể…", "1 điều khoản không nêu được điểm cần chú ý…".
- Kết quả backend: `status=completed`, `attempt=0`; `contract_quote={"page":1,"quote_status":"verified"}`; `legal_references=[]`; limitations có thêm `"Chưa xác minh được căn cứ pháp luật tương ứng trong corpus đã chọn."`; `overall_risk_level="undetermined"`.
- Kiểm thêm trong test: `degraded` ⇒ `needs_attention`; `unreadable` ⇒ không báo cáo; regeneration dùng đúng một lần khi bản đầu hỏng; hai bản hỏng ⇒ `InvalidCandidate`; trang `uncertain` ⇒ quote `uncertain`; không sửa AI core.

## 11. Regression
Python 3.12 offline, môi trường siết ACL (như III-D/E). Ruff, compile, `pip check`, `git diff --check`: sạch.

| Chạy | Kết quả |
|---|---|
| Mốc đề bài (cây sau III-E hoàn thiện) | 3 failed, 2880 passed, 20 skipped |
| **Cây sau Phase III-F** | **3 failed, 2957 passed, 20 skipped** |
| Chênh lệch | **+77 passed** = 77 test của `test_report_bridge.py`; cùng 3 lỗi, cùng 20 skip; không test cũ nào đổi trạng thái |

- 3 lỗi: `test_legal_reasoning_risk_heldout.py::test_heldout_unfaithful_proposals_are_rejected` (3 tham số) — legacy AI đã biết, không sửa.
- 20 skip (15 nhóm): "requires legal corpus … excluded from clean MVP PR", giống hệt các lượt trước; không test III-F nào bị skip.
- Các suite worker, IPC, provenance, report validation, `test_review_*` nằm trong lượt đầy đủ trên, không đổi trạng thái.
- Hai lượt chạy đầy đủ đầu bị ngắt khi phiên kết thúc (không có kết quả) và một lượt bị loại vì mã đổi giữa chừng (thêm kiểm tra `contract_id`); số liệu trên là của lần chạy lại hoàn chỉnh trên mã cuối cùng.
- Hash: các tệp lõi AI giống hệt checkpoint `522f913`; `schemas/reviews.py`, `review_quotes.py`, `review_policy.py`, `review_reports.py`, `adapter.py`, `workers/*`, migration 0014–0017 không đổi trong lượt này.

## 12. Blocker còn lại cho Real AI Adapter
1. **Owner:** quyết định severity (mặc định `informational` cho mọi finding) và có chấp nhận việc loại lời gợi ý chứa cụm "nhạy policy" của hợp đồng (mục 4.3) hay thay đổi policy/chữ của AI.
2. Adapter thật phải cung cấp **`pages` dựng từ cùng khối OCR mà AI đã dùng**, `input_quality`, `uncertain_pages` tin cậy và `contract_id` của context; thiếu hoặc lệch ⇒ bridge từ chối (`invalid_quote`/`identity_mismatch`).
3. Chuỗi `AnalysisEvidence.pages` cho trang dài/nhiều khối: cần kiểm chứng trên dữ liệu OCR thật rằng văn bản điều khoản là chuỗi con của trang (chưa kiểm chứng; bridge sẽ từ chối nếu không).
4. Hiển thị nguồn RAG chưa xác minh (hợp đồng riêng); `document_summary` chỉ là câu cấu trúc — nếu cần tóm tắt nội dung phải là chức năng AI mới.
5. Từ III-E trở về trước: smoke SQL 0017 + số 0017; manifest/namespace thật; `statement_timeout`; khóa Gemini trong child; deadline 60 s so với RAG 23–64 s.

## 13. Việc kế tiếp (chưa làm)
Phase III-G (không bắt đầu): `RealLegalRagAIAdapter` mỏng — chạy pipeline AI trong child với `current_retrieval_repository()`, dựng `pages/input_quality` từ trích xuất, gọi `bridge_risk_report`, trả `PipelineOutput`; kiểm thử bằng provider giả.
