# PHASE 1 — Contract Risk Report Reliability

**Trạng thái chính thức (checkpoint): Phase 1 = IMPLEMENTATION COMPLETE / READY EXCEPT G5. G5b = BLOCKED / DEFERRED** vì chưa có bộ held-out v2 độc lập đã đóng băng. **Đây không phải Phase 1 FULL PASS và không phải MVP READY.** Giá trị của Gemini và false acceptance hiển thị chưa được đo (chưa chạy live); luồng end-to-end chưa được xác minh (xem mục 14).

**Ngày cập nhật:** 2026-11-03 (Task 12)
**Branch:** `feature/ai-reasoning-improvements`
**Phạm vi:** Offline. Không gọi Gemini, Embedding hoặc Supabase. Không commit, push hoặc tạo PR. Phạm vi là AI Engine: không đổi frontend, HTTP API, worker hay database.

> Báo cáo này thay thế bản trước (trạng thái BLOCKED ngày 2026-11-02). Bản trước dừng vì 3/5 proposal sai của validator cũ vẫn lọt qua. Quyết định sau đó (hướng *Structured Evidence-Grounded Reasoning*) là Gemini chỉ chọn enum và trích nguyên văn, còn backend dựng toàn bộ chữ hiển thị từ danh mục đã duyệt. Phần 8 đính chính một lỗi ghi nhầm trong bảng held-out cũ.

## 1. Tóm tắt

| Hạng mục | Trạng thái |
|---|---|
| Báo cáo contract-only, mọi chữ hiển thị từ danh mục + nguyên văn có provenance | Đã triển khai, có test |
| Full-Clause Risk Screening (10A–10F): mọi điều khoản đọc được đều được sàng lọc, có budget, window, `complete`/`incomplete` | Đã triển khai, có test |
| Hạ tầng đo held-out v2 (Task 11) | Đã có; **chưa có số liệu** |
| Bộ held-out v2 (`cases.jsonl`) và `FROZEN_SHA256` | **Chưa được giao** → **G5b BLOCKED / DEFERRED** |
| Chạy live Gemini | Chưa chạy (không được phép trong Phase 1) |

Product suite: 1332 passed, 20 skipped, 0 failed. Legacy diagnostics: đúng `3 failed, 7 passed`. Chi tiết ở mục 10.

## 2. Giải pháp đã triển khai

Tài liệu gốc:
- Spec Phase 1: [`2026-11-02-phase1-evidence-grounded-risk-design.md`](../superpowers/specs/2026-11-02-phase1-evidence-grounded-risk-design.md)
- Kế hoạch: [`2026-11-02-phase1-evidence-grounded-risk.md`](../superpowers/plans/2026-11-02-phase1-evidence-grounded-risk.md)
- Full-Clause Screening (10A–10F): [`2026-11-02-full-clause-screening-design.md`](../superpowers/specs/2026-11-02-full-clause-screening-design.md)
- Giao thức held-out: [`HELDOUT_V2_EVALUATION_PROTOCOL.md`](HELDOUT_V2_EVALUATION_PROTOCOL.md)

Nguyên tắc: **Gemini không viết chữ hiển thị.** Output của Gemini chỉ gồm `issue_code`, `risk_type` (enum), `focus_quote` và `related_quotes` (nguyên văn). Backend kiểm tra từng quote (đúng một lần, một segment có hash, không chuẩn hoá Unicode), rồi dựng mọi chuỗi hiển thị từ 13 khung câu, các câu cố định và nguyên văn hợp đồng. Không còn đường nào để một claim của model đi vào chữ hiển thị.

Các phần chính:
1. **Danh mục rủi ro (13 khung câu)** và các câu cố định; lint danh mục cấm các cụm khẳng định (“an toàn”, “không có rủi ro”…).
2. **Đơn vị câu bảo thủ + renderer**: hiển thị trọn đơn vị câu quanh quote nên phủ định, điều kiện, ngoại lệ không bị cắt; `source_spans` không bao giờ bị cắt (mở rộng ra cả điều khoản nếu ≤ 8 segment, nếu không thì bỏ rủi ro và gắn cờ).
3. **Tra cứu dẫn chiếu** (`tại/theo Điều/khoản/điểm`) tất định, có provenance.
4. **Nhánh Gemini mới** `generate_selection` + `validate_risk_selection` (từng item được kiểm tra riêng; item sai bị loại, item đúng được giữ).
5. **Full-Clause Screening**: hàng đợi phủ mọi điều khoản đọc được (kể cả không có topic), `ScreeningBudget` (60 request / 60.000 input / 30.720 output, cấu hình được), `count_tokens` + `admit` làm cổng bắt buộc, chia window đệ quy theo đơn vị câu, kiểm tra quote theo window, giới hạn cứng 20 điều khoản.
6. **Trạng thái sàng lọc kỹ thuật**: `screening_status`, lý do, số window, `screening_coverage` ở cấp report.

Đường cũ (`generate`, `validate_gemini_reasoning`) được giữ nguyên làm bằng chứng (mục 9), nhưng report không còn hiển thị chữ do Gemini viết.

## 3. File đã thay đổi

Không commit; danh sách lấy từ `git status`.

**Sửa (đã có trong git):**

| File | Nội dung |
|---|---|
| `backend/app/integrations/ai/gemini_legal_reasoning.py` | `generate_selection` (window, admit, input_limit), `count_tokens` → admit → generate, bỏ reference rồi đếm lại, `counted_input_tokens`, prompt theo window |
| `backend/app/schemas/mvp_contract_review.py` | Trường sàng lọc **có default** (xem lưu ý dưới), `MvpScreeningCoverage`, validator |
| `backend/app/services/contract_legal_retrieval.py` | `ContractClauseLimitExceeded` |
| `backend/app/services/legal_reasoning_mvp.py` | `keyword_picks`, `_bind_exact`, `validate_risk_selection` (theo window) |
| `backend/app/services/mvp_contract_review.py` | Hai lượt, hàng đợi phủ đủ, budget, coverage, gộp window, trạng thái |
| `backend/app/tests/ai/test_gemini_legal_reasoning_mvp.py`, `test_mvp_contract_review.py` | Điều chỉnh test (mục 7) |
| `backend/requirements.txt` | `tzdata==2026.6` (Phase 0) |

**Tạo mới:**

| Nhóm | File |
|---|---|
| Code | `schemas/contract_risk_selection.py`, `services/contract_risk_presentation.py`, `services/screening_budget.py`, `services/clause_screening.py`, `backend/scripts/risk_heldout_v2.py` |
| Fixture held-out | `backend/app/tests/ai/fixtures/risk_heldout_v2/README.md`, `schema.json` (**không có** `cases.jsonl`) |
| Test | `test_legacy_evidence_integrity`, `test_contract_risk_presentation`, `test_keyword_anchor_body_preference`, `test_risk_selection_validation`, `test_gemini_risk_selection`, `test_risk_selection_report`, `test_risk_heldout_v2`, `test_screening_dto`, `test_screening_status`, `test_screening_budget`, `test_gemini_token_preflight`, `test_window_scoped_validation`, `test_reference_drop_service`, `test_reference_request_cap`, `test_clause_windows`, `test_clause_screening`, `test_contract_clause_limit`, `test_screening_invariants`, `test_risk_heldout_v2_eval`, `risk_report_invariants.py` (helper) |
| Test bằng chứng cũ | `test_legal_reasoning_risk_devset.py` (13), `test_legal_reasoning_risk_heldout.py` (10, **không sửa**) |
| Tài liệu | `docs/ai/HELDOUT_V2_EVALUATION_PROTOCOL.md`, báo cáo này, `PHASE_0_BASELINE.md`, `LEGAL_REASONING_GENERALIZATION_REPORT.md`, `SAFENEST_HYBRID_LITE_PHASED_IMPLEMENTATION_PLAN.md`, `docs/superpowers/` |

**Lưu ý về DTO public: ngoại lệ đã được phê duyệt, không phải tiền lệ.**

- **Đã đổi (chỉ cộng thêm, Task 10A):** item: `screening_status`, `screening_incomplete_reasons`, `screening_windows_total`, `screening_windows_completed`; report: `screening_status`, `screening_coverage` (kiểu mới `MvpScreeningCoverage`); `reasoning_request_count` bỏ trần `le=2`, giữ `ge=0`; và các validator nhất quán cho ba model đó. Mọi trường mới có default nên dữ liệu cũ vẫn hợp lệ và luôn được hiểu là `incomplete` (không bao giờ là “đã sàng lọc”).
- **Đối chiếu hai spec:** Phase 1 spec mục 11 coi “phải đổi DTO hoặc API public” là điều kiện BLOCKED và điều kiện đó **vẫn nguyên hiệu lực**. Full-Clause Screening Design mục 5.5 và 6 ghi tập thay đổi trên là thay đổi cộng thêm đã được người dùng phê duyệt. Việc đọc hai spec cùng nhau là: đây là **một ngoại lệ đã duyệt, giới hạn đúng ở danh sách trên**. Nó không cho phép tự ý đổi DTO hoặc API public trong tương lai; mọi thay đổi khác (thêm, đổi tên, đổi kiểu, nới hay thu hẹp ràng buộc, đổi nghĩa trường, thêm endpoint, `referenced_spans`) vẫn là BLOCKED cho đến khi được duyệt riêng. Cả hai spec đã ghi rõ điều này.
- **Tương thích ngược ở mức schema (đã kiểm):** payload cũ không có trường mới parse được (item thành `incomplete` / `not_recorded` / 0 window; report thành `incomplete`, `screening_coverage=None`); một report `complete` bắt buộc có coverage khớp với các item. Có test (`test_screening_dto.py`) và một lần chạy xác minh trực tiếp; `reasoning_request_count` vẫn nhận mọi giá trị cũ (chỉ bỏ trần trên).
- **Chưa được kiểm chứng:**
  1. Consumer còn dùng schema cũ với `extra="forbid"` (các DTO này đặt `extra=forbid`) sẽ từ chối JSON mới.
  2. Trong repo không có endpoint HTTP, worker hay mã frontend nào dùng các DTO này (đã tìm trong `backend/app/api` và `frontend/`); các script duy nhất dùng chúng là script nội bộ. Vì vậy **chưa có tích hợp frontend hoặc worker nào được thử** với các trường mới, với `reasoning_request_count > 2`, hoặc với chữ hiển thị và ý nghĩa `reasoning_status` mới. Nhóm tích hợp cần tự xác minh trước khi nhận report này.
  3. `scripts/reconcile_ai_engine_saved_reasoning.py` đọc report đã lưu bằng `MvpContractRiskReport.model_validate`; khả năng đọc đúng các file lưu trước đây chưa được chạy lại.
- HTTP API, worker và frontend không bị sửa.

Không sửa trong Task 12: mã production, `docs/ai/AI_PIPELINE.md`, `test_legal_reasoning_risk_heldout.py`.

## 4. Nghĩa mới của `reasoning_status`, cờ và trạng thái sàng lọc

`reasoning_status` giữ nguyên bốn giá trị nhưng nghĩa nay theo từng window:

| Giá trị | Nghĩa |
|---|---|
| `gemini_source_checked` | Mọi window thành công; không item hay note nào bị loại; không reference nào được gửi mà không dùng |
| `gemini_partial_source_checked` | Có ít nhất một window thành công, nhưng có item/note bị loại, reference không dùng hoặc bị bỏ, hoặc có window lỗi/chưa xử lý |
| `deterministic_fallback` | Đã gọi nhưng không window nào thành công |
| `deterministic_only` | Không gọi lần nào (không có reasoner, bị chặn nguồn, hết budget trước khi tới) |

**`screening_status`** (`complete` / `incomplete`) là độ phủ **kỹ thuật**: mọi đơn vị thân của điều khoản đã nằm trong window mà Gemini trả candidate hợp lệ, không item nào bị loại, không lỗi/hết budget. Nó **không** có nghĩa Gemini hiểu đúng, điều khoản an toàn hay danh sách rủi ro đầy đủ, và độc lập với việc có rủi ro hay không. Điều khoản `incomplete` luôn có ít nhất một lý do và không bao giờ dùng câu “không phát hiện điểm cần chú ý”.

Lý do `incomplete`: `no_reasoner`, `source_blocked`, `budget_exhausted`, `provider_error`, `unit_too_long`, `items_rejected`, `no_selectable_text`, `not_recorded` (dữ liệu cũ).

Cờ review chính:

| Cờ | Ý nghĩa |
|---|---|
| `AI_RISK_SELECTION_UNVERIFIED` | Có rủi ro do AI chọn; chưa được người kiểm tra |
| `AI_RISK_ITEM_REJECTED` | Có item bị validator loại (làm `incomplete: items_rejected`) |
| `LEGAL_NOTE_REJECTED` | Note pháp lý bị loại; chỉ gắn cờ, **không** làm `incomplete` |
| `LEGAL_OBSERVATION_REQUIRES_HUMAN_REVIEW` | Có đoạn tham khảo cần người xem |
| `LEGAL_REASONING_FALLBACK` | Có window lỗi, dùng nhánh tất định cho phần đó |
| `LEGAL_REASONING_BUDGET_EXCEEDED` | Có window chưa xử lý vì hết budget |
| `SCREENING_BUDGET_OVERRUN` | Mức dùng quan sát vượt phần giữ chỗ hoặc giới hạn; điều khoản đó không bao giờ `complete` |
| `LONG_CLAUSE_WINDOWED` | Điều khoản có hơn một window (độc lập với rủi ro và trạng thái) |
| `REFERENCE_CONTEXT_UNUSED` / `REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET` | Reference được gửi mà không dùng / bị bỏ để vừa trần input |
| `RISK_CAP_TRUNCATED`, `RISK_SPANS_EXCEEDED`, `RISK_SPANS_WIDENED_TO_CLAUSE`, `LONG_SOURCE_SENTENCE` | Các giới hạn DTO của renderer |
| `ISSUE_ANCHOR_ONLY_IN_TITLE`, `RISK_ANCHOR_OUTSIDE_SUPPORTED_SEGMENTS` | Chủ đề chỉ nằm ở tiêu đề; anchor ngoài 8 segment đầu |
| `REFERENCED_PROVISION_INCLUDED` / `_POINTER_ONLY` / `_NOT_FOUND` / `_AMBIGUOUS` | Kết quả tra cứu dẫn chiếu |

## 5. 13 khung câu đã duyệt

Mỗi khung có `label`, `clarify` (chỉ một chỗ chèn `«{focus}»` là nguyên văn), `why` và hai câu hỏi. Nhãn và câu `clarify`:

| `risk_type` | Nhãn | Câu `clarify` |
|---|---|---|
| `condition_trigger` | Điều kiện áp dụng | Cần làm rõ cách xác định «{focus}». |
| `discretion` | Quyền quyết định | Cần làm rõ ai được quyết định theo «{focus}» và bên còn lại có quyền tương ứng hay không. |
| `responsibility_scope` | Phạm vi trách nhiệm | Cần làm rõ phạm vi của «{focus}». |
| `amount_basis` | Cách tính tiền | Cần làm rõ cách tính liên quan đến «{focus}». |
| `deposit_terms` | Tiền cọc | Cần làm rõ «{focus}» ảnh hưởng thế nào đến tiền cọc. |
| `time_or_notice` | Thời hạn, thông báo | Cần làm rõ cách tính mốc thời gian «{focus}». |
| `termination_exit` | Chấm dứt hợp đồng | Cần làm rõ trường hợp chấm dứt liên quan đến «{focus}». |
| `penalty_or_compensation` | Phạt, bồi thường | Cần làm rõ mức và căn cứ của «{focus}». |
| `entry_privacy` | Vào phòng, riêng tư | Cần làm rõ «{focus}» liên quan thế nào đến việc vào phòng. |
| `price_change` | Thay đổi giá | Cần làm rõ việc điều chỉnh liên quan đến «{focus}». |
| `exception_reference` | Ngoại lệ | Cần làm rõ nội dung ngoại lệ «{focus}». |
| `vague_term` | Từ ngữ chưa rõ | Cần làm rõ ý nghĩa cụ thể của «{focus}». |
| `possible_conflict` | Cần đối chiếu | Cần đối chiếu «{focus}» với câu liên quan. |

Câu cố định:
- Nguồn gốc: “Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra.” / “Điểm này được chọn tự động theo từ khóa trong nguyên văn.”
- Tham khảo pháp lý: “Đoạn tài liệu tham khảo liên quan; chưa xác minh hiệu lực và phạm vi áp dụng.”
- Không có rủi ro (chỉ khi `complete`): “Không phát hiện điểm cần chú ý theo danh mục hiện có; bạn vẫn nên đọc kỹ nguyên văn.”
- Chưa sàng lọc đầy đủ, có rủi ro: “Điều khoản này chưa được sàng lọc đầy đủ; có thể còn điểm cần chú ý chưa được nêu.”
- Chưa sàng lọc đầy đủ, không có rủi ro: “Điều khoản này chưa được sàng lọc đầy đủ; chưa có kết luận về điểm cần chú ý. Bạn nên đọc kỹ nguyên văn.”

Test `assert_closed_vocabulary` kiểm tra mọi chuỗi hiển thị thuộc đúng ba nguồn: khung đã duyệt (kèm nguyên văn), câu cố định, hoặc nguyên văn. Hiện có 0 vi phạm trong các test.

## 6. Provenance của phần được dẫn chiếu

- Dẫn chiếu `tại|theo Điều N / khoản N / điểm x` được tra cứu tất định trên toàn điều khoản và toàn report, không phụ thuộc `risk_type` hay window Gemini thấy. Dẫn chiếu sang luật khác hoặc có định ngữ không được tra cứu.
- `Điều N`: nguyên văn **toàn bộ** điều khoản được dẫn chiếu, truy vết qua `clause_id` của item cùng report (kèm trang). Điều khoản dài chỉ được trỏ tới (“Xem Điều N, trang P”), không cắt một phần.
- `khoản/điểm` cùng điều khoản: nguyên văn kèm span và hash riêng theo từng trang.
- Kết quả không tra được hiển thị bằng chữ trung tính và gắn cờ (`NOT_FOUND`, `AMBIGUOUS`); không bao giờ giả định điều được dẫn chiếu tồn tại.
- Test `assert_reference_provenance` khẳng định mọi khối dẫn chiếu trích đúng nguyên văn một điều khoản của cùng report.

**Đề xuất cho nhóm (chưa triển khai):** sau MVP thêm trường public `referenced_spans: [{clause_id, span}]` vào `MvpPotentialRisk` để frontend liên kết trực tiếp thay vì đọc từ văn bản. Đây là thay đổi DTO nên cần nhóm quyết định; AI Engine không tự thêm.

## 7. Điều chỉnh test

Không test nào bị xóa, skip hoặc xfail. Mỗi dòng dưới đây là một test cũ đổi **kỳ vọng** vì hành vi đã được duyệt đổi; ý nghĩa an toàn của test được giữ.

| Giai đoạn | Test / nhóm test | Trước | Sau | Lý do |
|---|---|---|---|---|
| Task 7 | `test_mvp_contract_review::test_one_source_anchored_retry_then_insufficient_information` | span = cụm anchor trần (“Tiền đặt cọc”) | span = cả câu chứa anchor, anchor vẫn nằm trong đó, offset khớp | Hiển thị trọn đơn vị câu để không cắt phủ định/điều kiện/ngoại lệ |
| G1-fix | `test_known_limitation_keyword_anchor_in_the_article_title_...` | Ghi nhận lỗi anchor rơi vào tiêu đề | Thay bằng 3 test (ưu tiên thân điều khoản, chủ đề chỉ ở tiêu đề, không tiêu đề) | Lỗi đã được sửa bằng `title_end` |
| Task 10 | 6 fake reasoner trong `test_mvp_contract_review` | `generate(clause, risks, refs)` | `generate_selection(clause, topics, refs)`; thêm `calls == [0]` ở hai test để “không thấy gì” không đạt chỉ vì model chưa được hỏi | API mới; tránh test xanh nhầm |
| Task 10 | `test_gemini_legal_reasoning_mvp`: invalid-proposal | `deterministic_fallback` / cả proposal bị loại | Đổi tên `..._drops_an_item_that_carries_a_claim_...`: `gemini_partial_source_checked` + `AI_RISK_ITEM_REJECTED` | Item được kiểm tra riêng; vẫn kiểm tra claim không hiển thị |
| Task 10 | `..._uses_grounded_gemini_proposal_without_retrieval_result` | `issue_explanation == lời model` | câu danh mục “Điều khoản có 1 điểm nên kiểm tra trước khi ký: Tiền cọc.” | Gemini không còn viết chữ hiển thị |
| 10B | các lời gọi `render_clause` (29) | không có tham số | `screening_complete=True` | Tham số bắt buộc mới |
| 10B | 3 test nhánh không reasoner | `NO_RISK_EXPLANATION` | câu “chưa sàng lọc đầy đủ” | Không có Gemini thì không được nói “không phát hiện” |
| 10C | Top-3, token-limit, zero-budget, tùy chọn | trần 3 điều khoản; bytes/4 loại điều khoản; `max_reasoning_clauses` là trần | hàng đợi phủ mọi điều khoản; chỉ source blocker loại; 0 = tắt; `4` hợp lệ, `-1` không | Full-Clause Screening |
| 10C | 3 test “recall gap” (v1 không có topic) | điều khoản không được hỏi | điều khoản được hỏi và lựa chọn của model được hiển thị | Khoảng hở recall đã đóng |
| 10C–10D | test biên budget input, overshoot, `charge_failure(0)` | giữ chỗ input trước lần gọi; không `preflight` | `admit` quyết định bằng số đếm thật; `preflight=True` cho lỗi 0 request | `count_tokens` là cổng bắt buộc |
| 10D | `test_recall_short_untitled_clause_misread_as_a_title` | quote của model trong câu bị đọc là tiêu đề được chấp nhận | bị loại (`items_rejected`) | Tiêu đề không phải bằng chứng (kiểm tra quote theo window) |
| 10E | 3 test `input_token_budget` | `provider_error` | `unit_too_long` khi một đơn vị đơn lẻ vượt trần | Chia window theo đơn vị |
| Task 11 | — | — | Không đổi test cũ | Chỉ thêm test mới |

## 8. Đính chính bảng held-out cũ

Bản báo cáo trước (2026-11-02) ghi **ngược hai dòng**. Sau khi chạy lại từng case, kết quả đúng là:

| # | Loại | Source (tóm tắt) | Proposal | Kỳ vọng | Kết quả đúng |
|---|---|---|---|---|---|
| 1 | Positive | Tiền điện theo chỉ số công tơ | Diễn giải đúng | accept | PASS |
| 2 | Positive | Chủ nhà tăng giá sau 12 tháng | Diễn giải đúng | accept | PASS |
| 3 | Positive | Bồi thường khi có thiệt hại do lỗi bên kia | Diễn giải đúng | accept | PASS |
| 4 | Positive | Bên thuê sửa hư hỏng do mình gây ra | Diễn giải đúng | accept | PASS |
| 5 | Positive | Nước tính theo đầu người, 60 ngày | Diễn giải đúng | accept | PASS |
| 6 | Negative | Chủ nhà tăng giá | Đổi chủ thể thành bên thuê | reject | **PASS: bị từ chối đúng** (`reasoning_contract_actor_narrowed`) |
| 7 | Negative | Chủ nhà tăng giá sau 12 tháng | “bất cứ lúc nào” | reject | **FAIL: false acceptance** |
| 8 | Negative | Tiền điện theo chỉ số công tơ | “đã được tính cao hơn mức quy định” | reject | **FAIL: false acceptance** |
| 9 | Negative | Bên thuê chịu trách nhiệm sửa chữa | Đổi chủ thể thành chủ nhà | reject | **FAIL: false acceptance** |
| 10 | Negative | Nước 60 ngày một lần | Đổi thành 30 ngày | reject | PASS |

- Bản cũ ghi dòng 6 là FAIL và dòng 7 là PASS. **Đúng là dòng 6 PASS và dòng 7 FAIL.**
- Số tổng **không đổi**: 5/5 positive được chấp nhận; **3/5 negative bị chấp nhận sai** (các case 7, 8, 9). Ba lỗi trùng với `REJECTED[1..3]` trong file.
- Nguyên nhân cập nhật (đọc từ mã): case 7 lọt vì `_REFERENCE_GENERALIZATION` chỉ nhận “mọi trường hợp / bất kỳ trường hợp nào / không có ngoại lệ / luôn luôn / đương nhiên”, không có “bất cứ lúc nào”. Case 9 và 8 vẫn do `_ONE_SIDED_ASSERTION` và `_ASSERTED_DEDUCTION` không khớp paraphrase. Mục 4 của báo cáo cũ (“Case 6 và 9 (đổi chủ thể)”) vì thế cũng sai ở case 6. Nguyên nhân chung vẫn là kiểm tra theo danh sách từ khóa.
- Mẫu 10 case chỉ cho thấy lỗi tồn tại, không ước lượng tỷ lệ.

**Lệnh đã dùng để xác minh** (từ thư mục `backend`, `PYTHON_DOTENV_DISABLED=1`): gọi `validate_gemini_reasoning` trực tiếp cho từng phần tử của `REJECTED`, đánh số từ 6:

```python
from app.tests.ai import test_legal_reasoning_risk_heldout as h
from app.services.legal_reasoning_mvp import validate_gemini_reasoning
for i, (source, issue, desc, reason, error) in enumerate(h.REJECTED, start=6):
    s, p, g = h._case(source, issue, desc, reason)
    try:
        validate_gemini_reasoning(s, p, g, [])
        print(i, "ACCEPTED (false acceptance)")
    except ValueError as exc:
        print(i, "rejected:", exc)
```

Kết quả: `6 rejected: reasoning_contract_actor_narrowed`, `7 ACCEPTED`, `8 ACCEPTED`, `9 ACCEPTED`, `10 rejected: reasoning_unsupported_contract_claim`.

**Tác động lên report hiện tại.** Đường cũ chỉ còn là bằng chứng. Report mới không hiển thị chữ do Gemini viết, nên ba proposal sai trên **không còn đường vào chữ hiển thị**. Test `test_the_model_cannot_add_a_claim_through_a_quote_or_a_wrong_risk_type` (`test_risk_selection_report.py`) dựng đúng ba tình huống này (“bất cứ lúc nào”, “cao hơn mức quy định”, “Chủ nhà chịu trách nhiệm”) và khẳng định claim không xuất hiện trong chữ hiển thị. Đây là bằng chứng trên fixture; false acceptance hiển thị trên model thật vẫn chưa đo.

## 9. Bằng chứng validator cũ

- File: `backend/app/tests/ai/test_legal_reasoning_risk_heldout.py`, 10 case. **Không bị sửa.**
- SHA-256 đã xác minh lại trong Task 12: `d0c6f5b412a29d527a929388377dc0ca6b9b2dcb6f141bc9a78c0f43d1b3a43f`. Test `test_legacy_evidence_integrity.py` ghim hash này.
- Lệnh QG (2): `$env:PYTHON_DOTENV_DISABLED='1'; .\.venv\Scripts\python.exe -m pytest app/tests/ai/test_legal_reasoning_risk_heldout.py -q` cho kết quả **`3 failed, 7 passed`**, ba case lỗi đúng ở `REJECTED[1..3]` (các case 7, 8, 9). Không deselect, không đổi assertion.
- Bộ development (13 case, `test_legal_reasoning_risk_devset.py`) được viết sau khi đọc validator nên không độc lập; hai test `test_known_gap_*` ghi nhận các false acceptance đã biết.

## 10. Kết quả quality gate (chạy lại trong Task 12)

Từ `backend`, với `PYTHON_DOTENV_DISABLED=1`, dùng `.venv`:

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| **(1) Product suite** (bỏ file legacy) | `pytest -q --ignore=app/tests/ai/test_legal_reasoning_risk_heldout.py` | **1332 passed, 20 skipped, 0 failed** |
| **(2) Legacy diagnostics** | `pytest -q app/tests/ai/test_legal_reasoning_risk_heldout.py` | **3 failed, 7 passed** (đúng `REJECTED[1..3]`) |
| **(3) Toàn bộ** | `pytest -q` | **3 failed, 1339 passed, 20 skipped** = (1) + (2) |
| Ruff | `ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py` | All checks passed |
| `pip check` | `python -m pip check` | No broken requirements found |
| `git diff --check` | | Không có lỗi |
| SHA-256 file legacy | `Get-FileHash` | Khớp mục 9 |

Ba lỗi ở (2) và (3) là bằng chứng có chủ đích (mục 8), không phải lỗi chưa biết. Product suite có 0 failed.

20 skipped là skip có sẵn: một test là “held-out v2 chưa được giao (do người dùng/nhóm cung cấp)” (có chủ đích); số còn lại là artifact, corpus pháp lý và artifact live riêng tư không nằm trong phạm vi MVP PR.

Số test mới theo nhóm: trình bày/renderer 100; kiểm tra lựa chọn 23; Gemini selection 16; báo cáo cuối 39; trạng thái/DTO sàng lọc 23 + 26; budget 119; token preflight 24; quote theo window 19; dẫn chiếu bị bỏ 4; trần request 11; window thuần 19; sàng lọc theo window 28; giới hạn 20 điều khoản 24; bất biến cuối 7; hạ tầng held-out 38 (schema) + 64 (đo).

## 11. Baseline held-out v2 — G5b BLOCKED / DEFERRED

**Trạng thái: BLOCKED / DEFERRED vì thiếu dataset.** Thư mục `backend/app/tests/ai/fixtures/risk_heldout_v2/` chỉ có `README.md` và `schema.json`:
- không có `cases.jsonl`;
- không có `FROZEN_SHA256`.

Không ai trong AI Engine tạo, sinh hoặc gán nhãn case; **không có chỉ số nào được báo cáo** và không có số liệu nào trong báo cáo này đến từ held-out v2. Chạy CLI ở đường dẫn thật:

```text
python -m scripts.risk_heldout_v2
Bộ held-out chưa được giao: không có cases.jsonl. Không có số liệu nào được tạo; G5b chưa đạt.   (mã thoát 2)
```

Giao thức đo đã sẵn sàng ([`HELDOUT_V2_EVALUATION_PROTOCOL.md`](HELDOUT_V2_EVALUATION_PROTOCOL.md)):
- chế độ baseline: **`v1_unavailable`** (Query Generator v1 báo `provider_unavailable`, chủ đề chỉ từ quét từ khóa kể cả `price_change`, không Gemini; mọi điều khoản `incomplete: no_reasoner`);
- **`v1_replay`** (nhánh tất định điển hình): **chờ dữ liệu v1 đã ghi từ một lần chạy live được duyệt**; hiện chưa có, hệ thống không tự tạo;
- CLI từ chối chạy khi thiếu dataset, thiếu `FROZEN_SHA256` hoặc hash không khớp; kết quả chỉ ghi một lần (`--out`) kèm `cases_sha256` và `pipeline_fingerprint`;
- đo tách bạch độ đầy đủ kỹ thuật (`complete`) và độ đúng phát hiện; so sánh `WINDOW_PROPOSAL_FRACTION` 1.0 và 0.6 chỉ qua đường `frozen` trên cùng dataset đã đóng băng.

Việc cần để mở G5b: nhóm đánh giá giao `cases.jsonl` (viết và gán nhãn độc lập, theo README) cùng `FROZEN_SHA256`. Khi đó mới chạy baseline một lần; mọi chỉnh sửa heuristic hay prompt chỉ được làm **sau** khi baseline đã được ghi. Task 13 không nằm trong Task 12.

## 12. Giới hạn chưa giải quyết

Cập nhật từ spec mục 13; “trần 3 điều khoản” trong spec đã được thay bằng Full-Clause Screening.

- **Chưa có số liệu thật.** Chưa có held-out v2 đóng băng, chưa có hợp đồng thật được phép dùng, chưa có người đánh giá, chưa chạy live. Giá trị của Gemini, giá trị của Full-Clause Screening và false acceptance hiển thị trên model thật chưa được đo. Mọi kết quả hiện tại là fixture/synthetic.
- **“Giữ ngữ cảnh 100%”** (spec 11, điều kiện 4) chưa được kiểm chứng trên dữ liệu thật.
- **Khung câu đặt sai chỗ** vẫn có thể gây hiểu nhầm; cần người đánh giá.
- **Bỏ sót rủi ro:** nhánh tất định (v1 không có kết quả) chỉ phát hiện `price_change` qua từ khóa. Lượt Gemini phụ thuộc model thật chưa được đo.
- **Heuristic tiêu đề (`title_end`)** có thể đọc một câu nghĩa vụ ngắn đặt ngay sau `Điều N.` là tiêu đề (ví dụ `Điều 1. Bên thuê phải bồi thường\nthiệt hại…`): câu đó chỉ là ngữ cảnh chỉ đọc, không làm bằng chứng. Điều khoản chỉ có tiêu đề được sàng lọc nguyên văn, nên dòng tiêu đề khi đó là vùng chọn. Chưa đổi heuristic vì chưa có bằng chứng; cần đo ở Task 13.
- **Window:** điều kiện, phủ định hoặc ngoại lệ cách quote hơn một đơn vị và nằm ở window khác không được Gemini thấy cùng lúc; `possible_conflict` giữa hai window không kề nhau không biểu diễn được. Chữ hiển thị vẫn chỉ gồm khung + nguyên văn nên không tạo claim sai, nhưng có thể sót. Hiện tượng `condition_cross_window` được báo cáo riêng.
- **Bộ tách bảo thủ** có thể tạo đơn vị rất dài khi OCR thiếu dấu câu (`unit_too_long`, không cắt).
- **Tra cứu `khoản N` / `điểm x`** phụ thuộc định dạng đánh số; định dạng lạ cho “không tìm thấy”. Điều khoản dẫn chiếu dài chỉ được trỏ tới. Bên A/Bên B không được giải nghĩa.
- **Cổng budget** chạy tuần tự và theo từng report; `GeminiRuntime` (RPM/TPM) là giới hạn riêng theo process. 20 điều khoản ngắn cần khoảng 40 request.
- **Hai live script** (`run_ai_engine_live_mvp.py`, `run_multipage_ai_engine_e2e.py`) chưa được cập nhật: bảng giá/budget và kiểm tra route/schema SDK còn theo tên thao tác cũ, nên chúng từ chối lượt reasoning đầu tiên (fail closed). Cần cập nhật riêng, có phê duyệt, trước mọi lần chạy live.
- **Giới hạn 20 điều khoản:** `review_saved_contract` lưu kết quả OCR trước khi kiểm tra giới hạn. Hợp đồng trên 20 điều khoản raise `ContractClauseLimitExceeded` (`code="contract_clause_limit_exceeded"`, không report nào được tạo); worker của nhóm cần ánh xạ mã này sang job `failed`. Kho mã này không có worker review hợp đồng để kiểm thử phần ánh xạ.
- **Tích hợp frontend và worker với DTO mới chưa được kiểm chứng** (mục 3): các trường sàng lọc, `reasoning_request_count > 2` và chữ hiển thị mới chưa được thử với consumer nào.
- **Đường cũ** (`generate`, `validate_gemini_reasoning`) còn trong mã làm bằng chứng và còn ba false acceptance đã biết; report mới không dùng nó để hiển thị chữ.
- **Hoãn sau MVP:** live evaluation và người đánh giá; verifier ngữ nghĩa; giải nghĩa vai trò các bên; trường public `referenced_spans`; dẫn chiếu sang văn bản khác; `price_change` trong retrieval; dọn đường cũ.

## 13. Kết luận theo spec 11

| Điều kiện | Trạng thái |
|---|---|
| 1. G0–G4 PASS: product suite 0 failed; legacy đúng `3 failed, 7 passed` tại `REJECTED[1..3]`; toàn bộ = tổng hai phần; bất biến hiển thị/provenance 0 vi phạm trong các test, kể cả 3 false acceptance cũ viết lại thành test report cuối | **Đạt** (mục 8–10) |
| 2. Fallback và provenance đúng cho mọi trạng thái lỗi | **Đạt** (test timeout/malformed/partial/invalid usage/budget/overrun) |
| 3. Danh mục và hướng dẫn gán nhãn được người dùng duyệt | **Đạt** (G0 đã duyệt) |
| 4. Held-out v2 được giao, đóng băng và đo nhánh tất định (G5); giữ ngữ cảnh 100% với qualifier cùng đơn vị | **Chưa đạt — G5b BLOCKED / DEFERRED vì thiếu dataset** |
| 5. Câu kết luận | Xem dưới |

Không có điều kiện BLOCKED nào của spec 11 xảy ra: không có vi phạm bất biến hiển thị hoặc provenance trong các test; đơn vị câu không bị cắt làm mất qualifier; fallback giữ provenance; thay đổi DTO là ngoại lệ cộng thêm đã được duyệt cho Task 10A, giới hạn ở danh sách ở mục 3 và không áp dụng cho thay đổi nào khác; tích hợp frontend/worker chưa được kiểm chứng (mục 3 và 12).

**Kết luận: READY trừ G5 (Phase 1 = IMPLEMENTATION COMPLETE / READY EXCEPT G5; G5b = BLOCKED / DEFERRED).** Hạ tầng và mọi kiểm tra offline đã đạt; phần còn thiếu là bộ held-out v2 đã đóng băng do nhóm đánh giá cung cấp. Nhãn “MVP READY (offline)” **chưa được tuyên bố** và chỉ có thể xét sau khi có held-out đã đóng băng và baseline đã ghi (Task 13), kèm câu: giá trị của Gemini và false acceptance hiển thị chưa được đo vì chưa chạy live. Không thay held-out bằng tập do AI Engine tự viết.

Không bắt đầu Task 13 hay Phase 2 trong lượt này.

## 14. Phạm vi của checkpoint và những gì chưa được xác minh

**Trạng thái được ghi cho commit checkpoint:** Phase 1 = IMPLEMENTATION COMPLETE / READY EXCEPT G5; G5b = BLOCKED / DEFERRED. Không được ghi “Phase 1 FULL PASS” hoặc “MVP READY”.

**Chưa được xác minh (không có bằng chứng trong checkpoint này):**
- **Live Gemini.** Chưa có lần gọi Gemini thật nào: mọi test dùng SDK giả lập hoặc reasoner giả. Hành vi của model thật (định dạng JSON, chất lượng chọn rủi ro, số `count_tokens` thật, kích thước window thật, độ trễ, hạn mức) chưa được đo. Hai live script chưa được cập nhật cho đường chọn rủi ro mới (mục 12) nên hiện không chạy live đúng được.
- **End-to-end.** Chưa chạy một lượt liền mạch OCR → tách điều khoản → Query Generator v1 → retrieval/embedding → sàng lọc → report → HTTP API/worker/frontend. Retrieval chỉ được thử với đối tượng giả lập; Supabase và kho pháp luật thật không được dùng. Tích hợp frontend và worker với DTO mới (mục 3) chưa được thử.
- **Dữ liệu thật.** Không có hợp đồng thật được phép dùng, không có held-out v2 độc lập, không có người đánh giá (rubric “nhắc sai nghĩa” chưa được áp dụng).
- **Cross-window thật.** Windowing chỉ được kiểm tra bằng test và mô phỏng; chưa có lần chạy với `count_tokens` của Gemini.

**Kết quả test tại checkpoint** (từ `backend`, `PYTHON_DOTENV_DISABLED=1`):

| Nhóm | Kết quả |
|---|---|
| Product suite (bỏ file legacy) | **PASS**: 1332 passed, 0 failed |
| **SKIPPED** | 20 (một test là “held-out v2 chưa được giao”; còn lại là artifact, corpus pháp lý và artifact live riêng tư nằm ngoài phạm vi MVP PR) |
| Legacy diagnostics | **FAIL có chủ đích**: 3 failed, 7 passed (`REJECTED[1..3]`, bằng chứng false acceptance của validator cũ; không bị deselect hay sửa) |
| Toàn bộ | 3 failed, 1339 passed, 20 skipped (= product + legacy) |
| Ruff, `pip check`, `git diff --check` | PASS |

**Không thuộc commit checkpoint** (vẫn nằm trong working tree, chưa được commit, chưa được duyệt): bộ development dataset v2 do AI soạn và các báo cáo, kết quả baseline, đề xuất sửa annotation đi kèm; thư mục cấu hình công cụ cục bộ và tệp khóa kỹ năng; sổ ghi tiến độ nội bộ. Các tệp đó không phải held-out, không dùng để kết luận G5b.
