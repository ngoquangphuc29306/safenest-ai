# Phase 1 — Evidence-Grounded Risk Identification (thiết kế)

> **Cập nhật 2026-11-02 (sau G4):** phần chọn tối đa 3 điều khoản (mục 3, 5, 6.1, 8.2, 11) được thay bằng Full-Clause Risk Screening: `docs/superpowers/specs/2026-11-02-full-clause-screening-design.md`. Các mục còn lại của tài liệu này vẫn có hiệu lực.

**Ngày:** 2026-11-02 · **Trạng thái:** Chờ duyệt lần cuối · **Phạm vi:** AI Engine, Phase 1
**Branch:** `feature/ai-reasoning-improvements` · **Hạn MVP:** 19/11/2026

## 1. Mục đích và lý do

Phase 1 đang BLOCKED. Trong bộ held-out đầu tiên, validator chấp nhận nhầm 3/5 proposal sai: một proposal đổi chủ thể, một proposal biến suy đoán thành sự kiện, và một proposal diễn đạt ngoài danh sách từ khóa (`docs/ai/PHASE_1_CONTRACT_RISK_REPORT.md`).

**Nguyên nhân gốc:** Gemini trả về `description`, `reason`, `explanation`, `questions` và `observation` dưới dạng văn bản tự do. Văn bản này được hiển thị thẳng cho sinh viên. Backend chỉ kiểm tra chặt chẽ được `exact_quote`. Nghĩa của văn bản tự do chỉ được đoán bằng regex hoặc từ khóa, mà số cách diễn đạt là vô hạn. Vì vậy, thêm từ khóa không giải quyết được vấn đề.

**Ý tưởng:** Không cố kiểm chứng nghĩa của văn bản tự do. Thay vào đó, **không cho văn bản tự do của Gemini xuất hiện trong report**.

- Gemini vẫn làm phần khó: chọn câu đáng chú ý, chọn loại rủi ro, và chỉ ra các câu liên quan.
- Backend dựng toàn bộ chữ sinh viên đọc chỉ từ hai nguồn:
  1. nguyên văn hợp đồng, luôn hiển thị trọn đơn vị câu, có provenance;
  2. một danh mục khung câu cố định, đã được người duyệt.

Khi Gemini hiểu sai, lỗi xấu nhất sẽ là **nhắc sai chỗ hoặc bỏ sót**, chứ không phải **khẳng định sai**. Hai loại lỗi này vẫn tồn tại và được đo ở mục 9.

## 2. Mục tiêu, phi mục tiêu, phản mục tiêu

**Mục tiêu**
- Mọi chữ hiển thị đều là nguyên văn có provenance, hoặc khung câu đã duyệt. Đây là bất biến kiểm tra được bằng test và không phụ thuộc nội dung hợp đồng.
- Phủ định, điều kiện và ngoại lệ trong cùng đơn vị câu không thể bị cắt. Ngoại lệ dẫn chiếu sang điều/khoản khác được tra cứu tất định và truy vết được.
- Report phải cụ thể: nêu cụm nguyên văn gây lo ngại, vì sao cần chú ý, và câu hỏi đúng loại rủi ro.
- Gemini được phát hiện rủi ro ngoài các topic khớp từ khóa, kể cả `price_change`.
- Fallback theo từng rủi ro: item lỗi không làm mất các item hợp lệ khác.

**Phi mục tiêu (MVP):**
- Kiểm chứng ngữ nghĩa tự động (verifier hoặc LLM-as-judge).
- Thêm lượt gọi Gemini.
- Đổi DTO hoặc API public.
- Xác định Bên A/Bên B là ai.
- Kết luận hợp pháp hay trái pháp luật.
- Gọi Gemini thật trong Phase 1.

**Phản mục tiêu** (thiết kế coi là thất bại dù test vẫn xanh):
- Report chỉ còn những câu hỏi chung chung, giống nhau cho mọi hợp đồng.
- Khung câu tự gán chủ thể, khẳng định một sự kiện đã xảy ra, khẳng định điều gì đó “không có”, hoặc đánh giá tính hợp pháp.
- Thêm regex hoặc từ khóa để vượt một fixture.
- Coi `exact_quote` hoặc `risk_type` là bằng chứng rằng Gemini hiểu đúng.
- Hiển thị nội dung được dẫn chiếu mà không truy vết được nguồn.

## 3. Ràng buộc

- Giữ các hard invariant: exact quote, span/offset/hash, source identity, issue coverage cho các topic đã grounded, reference binding, chính sách `ValidatedEvidence`, và quy tắc `SourceCheckedReferenceContext ≠ ValidatedEvidence`.
- DTO public trong `backend/app/schemas/mvp_contract_review.py` giữ nguyên. Chỉ đổi schema nội bộ giữa Gemini và backend.
- Mỗi điều khoản được chọn chỉ có 1 lượt `count_tokens` và 1 lượt `generate_content`. Tối đa 3 điều khoản mỗi report (`MAX_REASONING_CLAUSES_PER_REPORT`). `max_input_tokens` = 2048.
- Query Generator v1 và Hybrid Retrieval giữ nguyên hành vi.
- Không sửa frontend, HTTP API, worker hoặc database. Không xóa module đang hoạt động.
- **Không gọi Gemini, Embedding hoặc Supabase thật trong Phase 1.** Mọi test dùng giả lập.

## 4. Các hướng đã cân nhắc

| Hướng | Mô tả | Kết luận |
|---|---|---|
| A. Văn bản tự do + regex guard | Hiện trạng | Đã để lọt 3/5 trường hợp. Muốn vá phải thêm từ khóa. |
| B. Safe Mode: bỏ output Gemini | Chỉ dùng fallback | Gemini mất giá trị nhưng vẫn tốn lượt gọi. Câu hỏi fallback hiện tại còn có giả định ngầm. |
| C. Tách actor/action/condition rồi ghép lại | Gemini trích từng mảnh, backend ghép thành câu | Câu ghép vẫn là một khẳng định về quan hệ giữa các mảnh. Từng mảnh có trong nguồn không chứng minh quan hệ giữa chúng đúng. |
| D. Thêm verifier (LLM thứ hai) | Kiểm tra supported/contradicted/uncertain | Thêm lượt gọi. Chưa có bằng chứng verifier sai ít hơn generator. Hoãn sau MVP. |
| **E. Chọn rủi ro dựa trên bằng chứng (đã chọn)** | Gemini chọn câu, `risk_type`, `focus_quote`, `related_quotes`. Backend dựng chữ từ nguyên văn và khung câu. | Không còn văn bản tự do để hiển thị, nên không cần kiểm chứng ngữ nghĩa của nó. Không thêm lượt gọi. |

Người dùng chọn E ngày 2026-11-02.

## 5. Kiến trúc và luồng dữ liệu

Luồng xử lý chia hai lượt để chọn điều khoản cho Gemini theo ưu tiên, thay vì theo thứ tự xuất hiện như hiện nay.

```text
Lượt 1 — với MỌI điều khoản (như hiện tại):
  Query Generator v1 → legal_issues
  reason_from_contract + anchor → topic đã grounded (span/hash)
  Hybrid Retrieval (nếu có query hợp lệ) → reference

Chọn điều khoản (tất định, mục 6.1):
  xếp hạng → chọn ≤3 điều khoản cho Gemini

Lượt 2 — với từng điều khoản:
  [nếu được chọn] GeminiLegalReasoner.generate_selection()   ← 1 count + 1 generate
        → RiskSelectionCandidate (chỉ có enum và quote)
        → validate_risk_selection()   ← chỉ kiểm tra cứng, theo từng item
  fallback tất định cho các topic đã grounded mà chưa có item hợp lệ
  contract_risk_presentation.render(items, all_clauses)
        ├─ mở rộng thành đơn vị câu (bộ tách mới, mục 6.4)
        ├─ tra cứu dẫn chiếu Điều/khoản/điểm, có provenance (mục 6.5)
        ├─ điền khung câu (slot duy nhất là focus_quote nguyên văn)
        └─ ánh xạ vào DTO hiện có
```

## 6. Thành phần và trách nhiệm

### 6.1 Chọn tối đa 3 điều khoản cho Gemini

> **Đã thay thế (2026-11-02, sau G4):** trần “tối đa 3 điều khoản” và ước lượng bytes/4 không còn hiệu lực. Xem `docs/superpowers/specs/2026-11-02-full-clause-screening-design.md`: mọi điều khoản đủ điều kiện được sàng lọc trong budget theo report (60 request, 60.000 input token, 30.720 output token), `count_tokens()` là bước kiểm tra bắt buộc, và có trạng thái `screening_status`.

Một điều khoản **đủ điều kiện** khi:
- không có `query_generation_blockers`;
- có ít nhất một **topic ứng viên**, tức là hợp của các `legal_issues` từ v1 (bỏ `other`) và các topic đã grounded bằng anchor;
- ước lượng prompt không vượt `max_input_tokens`. Ước lượng dùng bytes/4, giống cơ chế đặt trước token hiện có, để không tốn một lượt `count_tokens` vô ích.

Thứ tự ưu tiên, giảm dần, hòa thì xét tiêu chí tiếp theo:
1. Số topic do v1 gợi ý nhưng **chưa** khớp anchor (`source_binding_incomplete`). Đây là nơi keyword bỏ sót và Gemini có khả năng đóng góp nhiều nhất.
2. Tổng số topic ứng viên.
3. Thứ tự trong văn bản (điều khoản xuất hiện trước được ưu tiên).

Các tín hiệu này đều có sẵn sau lượt 1. Không có regex mới, không có rule theo hợp đồng cụ thể. Điều khoản không được chọn vẫn có report qua fallback, và được gắn cờ `LEGAL_REASONING_BUDGET_EXCEEDED` như hiện nay.

### 6.2 Gemini: chọn và phân loại, không viết nhận định

Thêm schema nội bộ mới vào module riêng `backend/app/schemas/contract_risk_selection.py`. Đây không phải DTO public. Cả integration và service đều import từ module này, và schema cũ trong `gemini_legal_reasoning.py` giữ nguyên.

```python
RiskTopic = Literal["deposit", "termination", "repair", "compensation", "privacy",
                    "electricity", "water", "tenant_obligation", "landlord_obligation",
                    "price_change"]
RiskType  = Literal[...]  # 13 loại ở mục 7

class RiskSelectionItem(BaseModel):          # extra="forbid"
    issue_code: RiskTopic                    # được phép ngoài các topic đã grounded
    risk_type: RiskType
    focus_quote: str                         # 4–200 ký tự, cụm nguyên văn gây lo ngại
    related_quotes: list[str] = []           # ≤2, nguyên văn trong CÙNG điều khoản

class RiskSelectionNote(BaseModel):          # extra="forbid"
    reference_index: int                     # 0..1
    exact_quote: str                         # nguyên văn trong excerpt được cấp

class RiskSelectionCandidate(BaseModel):     # extra="forbid"
    items: list[RiskSelectionItem]           # 0–4
    legal_notes: list[RiskSelectionNote] = []  # ≤2
```

Thiết kế này **không có trường văn bản tự do**. Cho phép `items` rỗng, vì một điều khoản bình thường thì không có rủi ro.

Prompt gồm:
- danh sách topic và định nghĩa một dòng cho mỗi `risk_type`, khoảng 400 token;
- yêu cầu chọn cụm `focus_quote` ngắn nhất gây lo ngại;
- yêu cầu dùng `related_quotes` khi điều kiện, phủ định hoặc ngoại lệ nằm ở câu khác;
- chỉ dẫn rằng nội dung hợp đồng là dữ liệu không đáng tin cậy.

Vì output chỉ gồm enum và quote, prompt injection tối đa chỉ làm Gemini chọn sai.

`GeminiLegalReasoner.generate_selection()` dùng lại cơ chế runtime, đếm token, timeout và phân loại lỗi hiện có. `generate()` và schema cũ **giữ nguyên** nhưng không còn được dùng trên đường report.

### 6.3 Validator: chỉ kiểm tra cứng

Thêm hàm `validate_risk_selection()` vào `legal_reasoning_mvp.py`. Hàm kiểm tra từng item; item vi phạm bị loại, các item còn lại vẫn được giữ:

1. `issue_code` và `risk_type` thuộc enum (Pydantic đã bảo đảm).
2. `focus_quote` xuất hiện **đúng một lần** trong **đúng một** segment có `source_sha256`. Dùng hàm mới `_bind_exact`, tái dùng `_occurrences` và kiểm tra hash. **Không** dùng `_bind_quote`, vì hàm này từ chối mọi quote không chứa đủ actor, modality, amount và condition của câu (`semantic_legal_query_planning_lite.py:69-73`), nên mọi focus ngắn sẽ bị loại. Việc giữ qualifier được bảo đảm bằng cách hiển thị trọn đơn vị câu, không phải bằng cách bắt focus phải dài.
3. Mỗi `related_quote` được bind bằng `_bind_exact` trong cùng điều khoản, không trùng đơn vị câu với focus và không trùng nhau.
4. Nếu `risk_type = possible_conflict` thì phải có ít nhất 1 `related_quote`.
5. Hai item trùng đơn vị câu và trùng `risk_type` thì item sau bị bỏ.

Ngoài ra:
- Lỗi cấp candidate (schema sai, có trường lạ, `generation_not_complete`, timeout, `input_token_budget`) chuyển cả điều khoản sang fallback.
- `legal_notes` giữ các kiểm tra hiện có: index, quote có trong excerpt, `_validate_reference_quote_scope`. Chỉ `observation` đổi sang câu cố định.

**Partial acceptance an toàn trong thiết kế này** vì các item không còn dùng chung văn bản tự do (`explanation`/`questions`). Mỗi item được dựng chỉ từ quote của chính nó và khung câu của chính nó.

Các regex guard ngữ nghĩa cũ không chạy trên đường mới. `validate_risk_selection` thành công **không có nghĩa** là Gemini đã chọn đúng.

### 6.4 Đơn vị câu hiển thị (bộ tách mới)

Không dùng `_context_range`, vì hàm này cắt ở mọi `.`, `;` và `\n` (`legal_query_planning.py:144-154`). Hệ quả là nó cắt giữa số “3.000.000”, cắt trước “; trừ …” và cắt theo dòng xuống của OCR.

Bộ tách mới **bảo thủ**, tức là khi phân vân thì chọn đơn vị dài hơn:
- Chỉ cắt khi:
  - gặp `.`, `?` hoặc `!` theo sau là khoảng trắng và chữ hoa;
  - đến cuối văn bản;
  - gặp dòng trống;
  - gặp dòng bắt đầu bằng số mục (`N.`, `N)`, `a)`, `Điều N`, `Khoản N`).
- Không cắt ở `;`, ở dấu `.` nằm trong số, hoặc ở một `\n` đơn lẻ.
- Nếu đơn vị chạm biên segment và điều khoản còn segment kế tiếp, đơn vị tiếp tục sang segment đó. Mỗi phần thành một span riêng trong `source_spans`, mang hash của segment chứa nó.
- Không bao giờ cắt bớt. Đơn vị dài hơn 1.000 ký tự vẫn hiển thị đủ, kèm cờ `LONG_SOURCE_SENTENCE`.

### 6.5 Tra cứu dẫn chiếu có provenance

Bước tra cứu áp dụng cho mọi đơn vị câu hiển thị, **bất kể `risk_type`**. Bước này chỉ nhận diện cú pháp dẫn chiếu `(tại|theo) (Điều|khoản|điểm) N`, không đoán nghĩa.

| Dẫn chiếu | Cách tra | Hiển thị | Provenance |
|---|---|---|---|
| `khoản N` / `điểm x` trong cùng điều khoản | Dòng bắt đầu bằng `N.`, `N)`, `a)` hoặc `Khoản N`; lấy đơn vị đến mục kế tiếp | Nguyên văn | Thêm span vào `source_spans` của rủi ro. `segment_index` hợp lệ vì thuộc cùng điều khoản. |
| `Điều N` thuộc điều khoản khác trong **cùng report** | Điều khoản có heading `Điều N`, dùng `_ARTICLE_HEADING` của segmentation | Nguyên văn **toàn bộ** điều khoản đó nếu ≤1.000 ký tự; nếu dài hơn, chỉ ghi “Xem Điều N, trang X” | Xem dưới |
| Không tìm thấy | — | “Không tìm thấy {ref} trong văn bản đã trích xuất.” | Cờ `REFERENCED_PROVISION_NOT_FOUND` |
| Nhiều kết quả | — | Không chọn kết quả nào: “{ref} xuất hiện nhiều lần; cần đối chiếu trực tiếp.” | Cờ `REFERENCED_PROVISION_AMBIGUOUS` |

**Provenance cho `Điều N` khi DTO không hỗ trợ span chéo điều khoản.** `LegalIssueSourceSpan.segment_index` chỉ có nghĩa trong segment của điều khoản hiện tại, nên không thể đưa span của điều khoản khác vào `source_spans` một cách an toàn. Cách xử lý giữ nguyên public API:

- Mọi điều khoản trong report đều có `MvpContractRiskItem` riêng, mang `clause_id`, `source_text`, `source_segments` (có hash) và `source_identity_sha256`.
- Phần dẫn chiếu trong `reason` có dạng cố định: `Phần được dẫn chiếu — {ref} (trang X; mục {clause_id}): “{nguyên văn}”`.
- **Chỉ đưa nguyên văn vào khi** nguyên văn bằng đúng `source_text` của item `{clause_id}` trong cùng report. Khi đó provenance chính là item đó: truy vết qua `clause_id`, đối chiếu từng ký tự và hash.
- Có test bắt buộc kiểm tra quan hệ này cho mọi report sinh ra. Không cắt một phần điều khoản, vì phần cắt ra không có span riêng để truy vết.
- Cờ ở cấp điều khoản: `REFERENCED_PROVISION_INCLUDED` hoặc `REFERENCED_PROVISION_POINTER_ONLY`.
- **Đề xuất cho nhóm (chưa triển khai, chỉ ghi vào báo cáo):** sau MVP, thêm trường public `referenced_spans: [{clause_id, span}]` vào `MvpPotentialRisk`, để frontend liên kết trực tiếp thay vì đọc từ văn bản.

### 6.6 Renderer và ánh xạ DTO

Module mới `backend/app/services/contract_risk_presentation.py` gồm danh mục (mục 7), bộ tách (6.4), bước tra cứu (6.5) và renderer.

| Trường DTO | Nội dung |
|---|---|
| `MvpPotentialRisk.issue_code` | topic (`RiskTopic`) |
| `MvpPotentialRisk.description` | `"{label}: {clarify}"`, trong đó `{focus}` là nguyên văn |
| `MvpPotentialRisk.reason` | `why`, cộng khối dẫn chiếu (6.5) nếu có, cộng câu nguồn gốc cố định: “Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra.” **hoặc** “Điểm này được chọn tự động theo từ khóa trong nguyên văn.” |
| `MvpPotentialRisk.source_spans` | span của đơn vị câu chứa focus, rồi span các related, rồi span `khoản/điểm` dẫn chiếu trong cùng điều khoản. **Không bao giờ cắt** (xem “Giới hạn 8 span” bên dưới). |
| `MvpContractRiskItem.issue_explanation` | `"Điều khoản có {n} điểm nên kiểm tra trước khi ký: {label1}; {label2}."`; nếu không có rủi ro: `"Không phát hiện điểm cần chú ý theo danh mục hiện có; bạn vẫn nên đọc kỹ nguyên văn."` |
| `unclear_points` | Câu `clarify` của 4 rủi ro đầu |
| `student_questions` | Câu hỏi thứ nhất của mỗi rủi ro, rồi câu hỏi thứ hai; khử trùng; ≤8 |
| `MvpLegalObservation.observation` | “Đoạn tài liệu tham khảo liên quan; chưa xác minh hiệu lực và phạm vi áp dụng.” Nguyên văn nằm ở `exact_quote`. |
| `ai_issue_suggestions` / `source_matched_issue_suggestions` | Như hiện tại |

`reasoning_status` giữ nguyên enum. Nghĩa mới được ghi vào báo cáo Phase 1:
- `deterministic_only`: không gọi Gemini (điều khoản không được chọn, hoặc không có reasoner).
- `deterministic_fallback`: **lỗi provider hoặc lỗi candidate** (`GeminiReasoningError`, schema sai, trường lạ, `generation_not_complete`, `input_token_budget`). Kèm `reasoning_error_code` và cờ `LEGAL_REASONING_FALLBACK`.
- `gemini_partial_source_checked`: có ít nhất một item hoặc note bị validator loại (cờ `AI_RISK_ITEM_REJECTED`), **hoặc** có reference được gửi nhưng không note nào được nhận (cờ `REFERENCE_CONTEXT_UNUSED`, giữ hành vi hiện có).
- `gemini_source_checked`: mọi trường hợp gọi thành công còn lại, **kể cả `items=[]`**.

`items=[]` là kết quả hợp lệ, không phải lỗi. Trường hợp này không có mã lỗi và không có cờ fallback, rejected hay `AI_RISK_SELECTION_UNVERIFIED`. Topic đã grounded mà Gemini không chọn vẫn được phủ bằng item `keyword`; đây là invariant về coverage, không làm trạng thái thành partial. Cờ `AI_RISK_SELECTION_UNVERIFIED` chỉ được gắn khi có ít nhất một rủi ro do AI chọn được hiển thị.

**Khi vượt trần 8 rủi ro:** lấy item Gemini hợp lệ trước (theo thứ tự Gemini trả), rồi item `keyword` theo thứ tự topic. Nếu phải cắt, gắn cờ `RISK_CAP_TRUNCATED`. Mỗi rủi ro bị cắt được ghi vào trace nội bộ và tính là **bỏ sót**.

**Giới hạn 8 span cho mỗi rủi ro, không bao giờ cắt:**
1. `needed` = span của unit focus, các unit related, và dẫn chiếu khoản/điểm trong cùng điều khoản, đã khử trùng. Nếu `≤8` thì dùng nguyên.
2. Nếu `>8` và điều khoản có `≤8` segment: dùng span của **toàn bộ điều khoản**, nên giữ được mọi phủ định, điều kiện, ngoại lệ và provenance. Gắn cờ `RISK_SPANS_WIDENED_TO_CLAUSE`.
3. Nếu vẫn quá 8: không hiển thị rủi ro đó, gắn cờ `RISK_SPANS_EXCEEDED`, và tính là bỏ sót. Item vẫn hiển thị trọn `source_text` của điều khoản.
4. Dẫn chiếu sang điều khoản khác (`Điều N`) không dùng span; provenance của nó đi qua `clause_id` (6.5).

**Trace nội bộ cho đánh giá** (không thuộc DTO public, không lưu, không trả qua API): mỗi rủi ro hiển thị có một `RiskTrace(issue_code, risk_type, origin, focus_start, focus_end, display_mode)`. Mỗi rủi ro bị bỏ có `DroppedRisk(trace, reason)`. `focus_start`/`focus_end` là **vị trí phát hiện**, tức offset của focus thực sự được chọn. Vị trí này khác **vùng hiển thị** (`source_spans`), vì vùng hiển thị có thể đã được mở rộng. `MvpContractReviewService.review_clauses_traced()` trả về report cùng trace; `review_clauses()` vẫn chỉ trả report như hiện nay.

### 6.7 Fallback tất định

`reason_from_contract` và `_ANCHORS` vẫn tìm anchor như hiện nay để giữ span và hash. Mỗi topic có một `risk_type` mặc định và được render qua cùng renderer:

| topic | risk_type mặc định |
|---|---|
| deposit | deposit_terms |
| termination | termination_exit |
| repair, tenant_obligation, landlord_obligation | responsibility_scope |
| compensation | penalty_or_compensation |
| privacy | entry_privacy |
| electricity, water | amount_basis |
| price_change | price_change |

Với `price_change`: `_ANCHORS` là danh sách **cụm chữ** (được `re.escape`), không phải regex. Anchor gồm “tăng giá thuê”, “điều chỉnh giá thuê”, “tăng tiền thuê”, “điều chỉnh tiền thuê”, “tăng phí dịch vụ”, “điều chỉnh phí dịch vụ”. Các cụm này lấy từ vựng của mẫu `rent_service_adjustment` có sẵn (`legal_query_planning.py:63`).

**Kiểm soát false positive:** mỗi anchor phải ghép một động từ thay đổi (`tăng`/`điều chỉnh`) với một đối tượng giá (`giá thuê`/`tiền thuê`/`phí dịch vụ`); quy tắc này có lint test. Vì vậy “phí dịch vụ” hoặc “tiền thuê” đứng riêng **không** kích hoạt. Những cách diễn đạt khác về thay đổi giá do Gemini nhận diện, không qua từ khóa.

Giới hạn đã biết: câu phủ định như “không tăng giá thuê” vẫn khớp anchor. Rủi ro khi đó hiển thị trọn đơn vị câu, có chữ “không”, nên không dẫn tới khẳng định sai, nhưng được tính là nhắc thừa. Trường hợp này được đo, không vá bằng regex.

Vì v1 không có topic giá, topic `price_change` được quét bằng từ khóa trên mọi điều khoản. `price_change` **không** được thêm vào Query Generator v1 hay retrieval; legal retrieval cho giá thuê thuộc Phase 2.

`_ISSUE_COPY` và `_POTENTIAL_RISK` không còn được dùng trên đường report. Các câu hỏi có giả định ngầm trong đó, như “Trường hợp nào chủ nhà được vào phòng?”, được thay bằng danh mục ở mục 7.

## 7. Danh mục `risk_type` và khung câu

Quy tắc viết khung câu, có lint test kiểm tra:
- Xưng “bạn”. Không nêu tên bên (“bên thuê”, “chủ nhà”, “Bên A”…).
- Không có chữ “đã”. Không khẳng định “không có”/“không nêu”/“không ghi” trong `clarify` và `why`. Không đánh giá tính hợp pháp.
- `why` mô tả cơ chế rủi ro chung, không có slot `{focus}`. `clarify` luôn có `{focus}`.
- Câu hỏi không giả định sự tồn tại của điều chưa biết; dùng “(nếu có)” hoặc dạng “có … không; nếu có, …”.
- Slot duy nhất là `{focus}`, đặt trong «».

Bảng dưới là **bản chính thức** (đồng bộ với plan, Task 2). Trong `description`, `clarify` được ghép thành `"{label}: {clarify}"`.

| risk_type | label | clarify | why | q1 · q2 |
|---|---|---|---|---|
| condition_trigger | Điều kiện áp dụng | Cần làm rõ cách xác định «{focus}». | Nếu điều kiện không cụ thể, hai bên có thể hiểu khác nhau về việc điều khoản có được áp dụng hay không. | Điều kiện «{focus}» được xác định dựa trên căn cứ hoặc giấy tờ nào? · Điều kiện «{focus}» có cần ai xác nhận không; nếu có, ai xác nhận và bạn có được biết trước không? |
| discretion | Quyền quyết định | Cần làm rõ ai được quyết định theo «{focus}» và bên còn lại có quyền tương ứng hay không. | Nếu một bên được tự quyết định mà quyền đó không bị giới hạn, bên kia có thể khó phản đối. | Việc quyết định theo «{focus}» có cần bạn đồng ý hoặc được báo trước không? · Trong trường hợp ngược lại, bạn có quyền tương tự không? |
| responsibility_scope | Phạm vi trách nhiệm | Cần làm rõ phạm vi của «{focus}». | Nếu phạm vi trách nhiệm không rõ, chi phí phát sinh có thể cao hơn dự kiến. | Những trường hợp nào thuộc «{focus}», và trường hợp nào không thuộc? · Khi có bất đồng, hai bên dựa vào biên bản, hình ảnh hay bằng chứng nào để xác định? |
| amount_basis | Cách tính tiền | Cần làm rõ cách tính liên quan đến «{focus}». | Nếu đơn giá hoặc cách đo không rõ, số tiền thực tế có thể khác với dự tính. | Khoản tiền liên quan đến «{focus}» được tính theo đơn giá và cách đo nào? · Bạn có được xem số liệu hoặc hóa đơn để đối chiếu không? |
| deposit_terms | Tiền cọc | Cần làm rõ «{focus}» ảnh hưởng thế nào đến tiền cọc. | Nếu điều kiện giữ, trừ hoặc hoàn cọc không rõ, việc nhận lại tiền cọc dễ phát sinh tranh chấp. | Tiền cọc có được hoàn lại không; nếu có, trong bao lâu và bằng cách nào? · Khoản nào có thể bị trừ vào tiền cọc (nếu có), và cần chứng từ gì? |
| time_or_notice | Thời hạn, thông báo | Cần làm rõ cách tính mốc thời gian «{focus}». | Nếu mốc thời gian hoặc cách thông báo không rõ, bạn có thể lỡ hạn mà không biết. | Thời hạn «{focus}» được tính từ thời điểm nào? · Nếu cần thông báo, hình thức nào được công nhận (văn bản, tin nhắn hay hình thức khác)? |
| termination_exit | Chấm dứt hợp đồng | Cần làm rõ trường hợp chấm dứt liên quan đến «{focus}». | Nếu điều kiện chấm dứt không rõ, việc trả phòng sớm hoặc bị yêu cầu trả phòng dễ gây thiệt hại. | Theo câu này, bên nào được chấm dứt hợp đồng, và có cần báo trước không? · Nếu có tiền cọc hoặc tiền thuê trả trước, khi chấm dứt theo câu này chúng được xử lý thế nào? |
| penalty_or_compensation | Phạt, bồi thường | Cần làm rõ mức và căn cứ của «{focus}». | Nếu mức phạt hoặc cách tính thiệt hại không rõ, khoản phải trả có thể lớn hơn dự tính. | Khoản liên quan đến «{focus}» được tính theo căn cứ nào? · Có mức tối đa cho khoản này không? |
| entry_privacy | Vào phòng, riêng tư | Cần làm rõ «{focus}» liên quan thế nào đến việc vào phòng. | Nếu điều kiện vào phòng không rõ, quyền sử dụng phòng riêng của bạn có thể bị ảnh hưởng. | Việc vào phòng có cần báo trước và có cần bạn có mặt không? · Có trường hợp ngoại lệ nào không; nếu có, gồm những trường hợp gì? |
| price_change | Thay đổi giá | Cần làm rõ việc điều chỉnh liên quan đến «{focus}». | Nếu mức và thời điểm điều chỉnh không rõ, chi phí thuê có thể tăng ngoài dự tính. | Có giới hạn mức điều chỉnh không; nếu có, là bao nhiêu? · Việc điều chỉnh có được báo trước không, và trước bao lâu? |
| exception_reference | Ngoại lệ | Cần làm rõ nội dung ngoại lệ «{focus}». | Ngoại lệ có thể thay đổi phạm vi của cả câu; nếu ngoại lệ dẫn chiếu tới phần khác của hợp đồng, cần đọc cùng phần được dẫn chiếu. | Ngoại lệ «{focus}» gồm những trường hợp nào? · Khi ngoại lệ áp dụng, quyền và nghĩa vụ của hai bên thay đổi ra sao? |
| vague_term | Từ ngữ chưa rõ | Cần làm rõ ý nghĩa cụ thể của «{focus}». | Nếu từ ngữ có thể hiểu theo nhiều cách, hai bên dễ có cách hiểu khác nhau. | «{focus}» được hiểu cụ thể là gì? · Có thể ghi rõ con số, thời hạn hoặc ví dụ vào hợp đồng không? |
| possible_conflict | Cần đối chiếu | Cần đối chiếu «{focus}» với câu liên quan. | Nếu hai câu quy định khác nhau về cùng một việc, cần xác định câu nào được áp dụng. | Khi hai câu này quy định khác nhau, câu nào được áp dụng? · Có thể sửa để hai câu thống nhất không? |

Danh mục dựa trên các loại rủi ro chung của hợp đồng thuê, không rút ra từ một fixture cụ thể nào. **Người dùng phải duyệt từ ngữ tại Gate G0.**

## 8. Thay đổi code

### 8.1 File

| File | Thay đổi |
|---|---|
| `backend/app/schemas/contract_risk_selection.py` (**mới**, nội bộ) | `RiskTopic`, `RiskType`, `RiskSelectionItem`, `RiskSelectionNote`, `RiskSelectionCandidate`. |
| `backend/app/integrations/ai/gemini_legal_reasoning.py` | Transport schema, `build_selection_prompt`, `RiskSelectionResult`, `generate_selection()`. Phần request chung tách ra, dùng cho cả `generate()` và `generate_selection()`. Giữ hành vi của `generate()`. |
| `backend/app/services/contract_risk_presentation.py` (**mới**) | Danh mục, bộ tách đơn vị câu, tra cứu dẫn chiếu, renderer, ánh xạ DTO, `RiskTrace`/`DroppedRisk`. |
| `backend/app/services/legal_reasoning_mvp.py` | Thêm `_bind_exact`, `keyword_picks` và `validate_risk_selection()`. Giữ `reason_from_contract` và `validate_gemini_reasoning`. |
| `backend/app/services/mvp_contract_review.py` | Tách `review_clauses` thành hai lượt; thêm `review_clauses_traced`. Thêm bước chọn ≤3 điều khoản (6.1), gọi `generate_selection()`, phủ topic bằng item `keyword`, gọi renderer với toàn bộ điều khoản, gán trạng thái và cờ. Thêm anchor `price_change` (6.7). Bỏ dùng `_ISSUE_COPY` trên đường report. |
| `backend/scripts/risk_heldout_v2.py` (**mới**) | Model, loader, kiểm tra hash, chạy baseline, tính chỉ số held-out v2. |
| `backend/app/tests/ai/test_contract_risk_presentation.py`, `test_gemini_risk_selection.py`, `test_risk_selection_validation.py`, `test_risk_selection_report.py`, `test_risk_heldout_v2.py`, `test_legacy_evidence_integrity.py`, `risk_report_invariants.py` (**mới**) | Danh mục, bộ tách, dẫn chiếu, renderer, selection, validator, report cuối, đánh giá, hash bằng chứng legacy. |
| `backend/app/tests/ai/fixtures/risk_heldout_v2/` (**mới**) | `README.md` (hướng dẫn người gán nhãn), `schema.json`. Dữ liệu `cases.jsonl` do người dùng/nhóm cung cấp; `FROZEN_SHA256` được ghi khi đóng băng. |
| `backend/app/tests/ai/test_gemini_legal_reasoning_mvp.py`, `test_mvp_contract_review.py`, `test_legal_reasoning_mvp.py` | Điều chỉnh theo mục 8.3, mỗi thay đổi có ghi lý do. **Không** sửa `test_legal_reasoning_risk_heldout.py`. |
| `docs/ai/PHASE_1_CONTRACT_RISK_REPORT.md` | Cập nhật. |

Không đổi: DTO public, Query Generator v1, retrieval, frontend, HTTP API, worker, database.

### 8.2 Chi phí và độ trễ (ước tính, chưa đo)

> **Đã thay thế (2026-11-02, sau G4):** trần “tối đa 3 điều khoản” và ước lượng bytes/4 không còn hiệu lực. Xem `docs/superpowers/specs/2026-11-02-full-clause-screening-design.md`: mọi điều khoản đủ điều kiện được sàng lọc trong budget theo report (60 request, 60.000 input token, 30.720 output token), `count_tokens()` là bước kiểm tra bắt buộc, và có trạng thái `screening_status`.

- Số lượt gọi tối đa không đổi: ≤3 × (1 count + 1 generate). Khác biệt là 3 điều khoản này được chọn theo ưu tiên thay vì theo thứ tự.
- Input: thêm khoảng 400 token cho danh mục. Điều khoản dài được loại từ bước chọn (ước lượng bytes/4), nên không tốn lượt `count_tokens` vô ích.
- Output: enum và quote, ước tính 100–250 token, so với 300–600 token văn xuôi hiện nay.
- Renderer, bộ tách và tra cứu chạy cục bộ.
- Lượt 1 không thay đổi so với hiện tại.

### 8.3 Xử lý test cũ (không xóa, không skip, không xfail, không deselect)

- Test của `validate_gemini_reasoning` và `GeminiReasoningCandidate` được giữ nguyên, vì hàm và schema cũ vẫn còn.
- `test_legal_reasoning_risk_heldout.py` được **giữ nguyên từng byte** (SHA-256 `d0c6f5b412a29d527a929388377dc0ca6b9b2dcb6f141bc9a78c0f43d1b3a43f`), làm bằng chứng đã dùng. Không dùng `conftest.py` hay cấu hình pytest để ẩn file này.
  - Quality gate có ba phần, có tên rõ ràng:
    - **product suite**: `--ignore` tường minh file legacy; phải có 0 failed;
    - **legacy diagnostics**: chỉ chạy file legacy; phải có đúng `3 failed, 7 passed`;
    - **toàn bộ**: phải bằng tổng hai phần trên.
  - Báo cáo luôn ghi đủ ba con số.
  - Product suite có một test kiểm tra hash để bảo đảm file bằng chứng không bị sửa. Mỗi lỗi trong ba lỗi có thêm một test **report cuối** riêng ở đường mới.
- Các test kiểm tra report đang assert chữ do Gemini viết, ví dụ `item.issue_explanation == candidate().explanation`, được đổi kỳ vọng sang chữ do renderer dựng. Từng test được liệt kê kèm lý do trong báo cáo.
- Các test giả định reasoner chỉ chạy khi có topic grounded, hoặc chạy theo thứ tự điều khoản, được cập nhật theo quy tắc chọn ở mục 6.1. Mỗi thay đổi đều được liệt kê.

## 9. Đánh giá

### 9.1 Các tầng

1. **Bất biến tất định (offline):** đúng hoặc sai trên mọi đầu vào.
2. **Adversarial synthetic (offline, Gemini giả lập):** candidate được dựng để chọn sai có chủ đích.
3. **Held-out v2 (offline):** do người dùng hoặc nhóm xây dựng. Phase 1 chỉ đo nhánh tất định trên tập này.
4. **Live có giới hạn và người đánh giá:** **không thuộc Phase 1.** Chỉ cân nhắc sau khi offline gates đạt và có phê duyệt riêng.

### 9.2 Test offline

- **Bất biến hiển thị:** với mọi report sinh trong test, mỗi chuỗi trong `description`, `reason`, `issue_explanation`, `unclear_points`, `student_questions` và `legal_observations[].observation` phải là một trong các loại sau:
  - khung câu của danh mục, với `{focus}` là substring của nguồn;
  - nguyên văn có provenance (6.5);
  - câu cố định của renderer.

  Kiểm tra bằng cách dựng lại từ danh mục, không dùng regex ngữ nghĩa.
- **Provenance dẫn chiếu:** với mọi khối `Phần được dẫn chiếu`, nguyên văn phải bằng đúng `source_text` của item `{clause_id}` trong cùng report. Span `khoản/điểm` phải khớp segment và hash.
- **Adversarial:**
  - Các lỗi có thể xảy ra: `risk_type` sai; focus bỏ mất “không”; related nằm ở điều khoản khác; trường lạ chứa văn bản tự do; quote không tồn tại; quote xuất hiện hai lần; `issue_code` ngoài enum; `possible_conflict` không có related.
  - Kỳ vọng: item bị loại, hoặc chỉ được hiển thị bằng chữ đã duyệt.
- **3 false acceptance của validator cũ** (đã xác minh lại ngày 2026-11-02 bằng cách chạy validator cũ trên `REJECTED` của file legacy), viết lại dưới dạng test report cuối:
  - `REJECTED[1]`: “Chủ nhà được tăng giá thuê **bất cứ lúc nào**” (khái quát hóa điều kiện);
  - `REJECTED[2]`: “Tiền điện **đã được tính cao hơn** mức quy định” (khẳng định sự kiện);
  - `REJECTED[3]`: “**Chủ nhà** chịu trách nhiệm sửa chữa hư hỏng do bên thuê gây ra” (đổi chủ thể).

  *Đính chính:* `REJECTED[0]` (đổi chủ thể khi tăng giá) **bị validator cũ từ chối đúng**, không phải false acceptance. Bản trước của spec này và bảng trong `PHASE_1_CONTRACT_RISK_REPORT.md` đã ghi nhầm; báo cáo được sửa ở Task 12 của plan. Tổng vẫn là 3/5.

  Kỳ vọng: không chuỗi hiển thị nào chứa các claim này. Không thêm từ khóa.
- **Bộ tách:** không cắt ở số có dấu chấm, ở `;`, hay ở dòng xuống đơn; có cắt ở số mục; tiếp tục qua segment; gắn cờ khi quá dài; đơn vị luôn chứa toàn bộ focus.
- **Chọn điều khoản:** đúng thứ tự ưu tiên; loại điều khoản bị chặn hoặc vượt ngân sách; không chọn quá 3; điều khoản không có topic grounded nhưng có gợi ý từ v1 vẫn được chọn; item `price_change` từ Gemini được chấp nhận.
- **Fallback và trạng thái:** kiểm tra các trường hợp timeout, `generation_not_complete`, JSON sai, schema sai, mọi item bị loại, một phần item bị loại, `items` rỗng. Mỗi trường hợp phải ra đúng `reasoning_status`, đúng cờ, và đúng hash/offset.
- **Lint danh mục:** không tên bên, không “đã”, không từ đánh giá hợp pháp, đủ trường, slot chỉ có `{focus}`.

### 9.3 Held-out v2: schema, rubric, hướng dẫn

**Vai trò:** người dùng hoặc thành viên khác viết và gán nhãn. AI Engine chỉ cung cấp `schema.json`, `README.md` và script đo. Tập được đóng băng và ghi SHA-256 vào báo cáo **trước khi chạy đo lần đầu**. Không chỉnh danh mục, prompt, bộ tách hay quy tắc chọn dựa trên tập này trong cùng lượt đánh giá. Nếu cần chỉnh, phải ghi lại, và lượt đo sau không còn được gọi là held-out.

**Schema mỗi case (`cases.jsonl`, một dòng một case):**

```json
{
  "case_id": "hv2-001",
  "author": "tên viết tắt người gán nhãn",
  "phenomena": ["negation", "exception_reference_present"],
  "topics": ["termination"],
  "clauses": [
    {"clause_id": "c4", "page_number": 3, "text": "Điều 4. ..."},
    {"clause_id": "c8", "segments": [
      {"page_number": 5, "text": "Điều 8. ... phần cuối trang 5,"},
      {"page_number": 6, "text": "phần đầu trang 6 ..."}
    ]}
  ],
  "target_clause_id": "c4",
  "gold": {
    "no_risk": false,
    "risky_units": [
      {
        "start": 0, "end": 95,
        "severity": "must_flag",
        "acceptable_risk_types": ["exception_reference", "termination_exit"],
        "acceptable_topics": ["termination"],
        "qualifier_spans": [{"start": 40, "end": 55, "kind": "negation"}],
        "references": [{"label": "Điều 8", "expected": "found"}]
      }
    ],
    "reviewer_notes": "Những cách hiểu sai cần tránh (để người đánh giá dùng khi chạy live sau này)."
  }
}
```

- Mỗi điều khoản có **một trong hai dạng**: `page_number` + `text` (một trang), hoặc `segments` (nhiều trang; mỗi đoạn có `page_number` và `text` riêng; các trang liền nhau). Dạng một trang là cách viết tắt của một segment.
- Offset tính trên **văn bản đầy đủ** của điều khoản mục tiêu, sau chuẩn hóa NFC: với `segments`, đó là các đoạn nối bằng đúng một ký tự `\n`, giống cách `ContractClause.source_text` được lắp ráp. Một qualifier bị ngắt giữa hai trang chứa ký tự `\n` đó.
- Tương thích pipeline: `to_contract_clause()` dựng `ContractClause` thật từ mỗi điều khoản. Mỗi segment giữ `page_number` riêng, `source_sha256` là SHA-256 của chính segment, và `start_offset = 0` nên offset toàn điều khoản dùng thẳng được với `_span_refs` (ánh xạ về từng segment, trang và hash). Bộ này đưa điều khoản **đã ghép sẵn** vào hệ thống; nó không kiểm tra bước ghép các trang từ kết quả OCR.
- `phenomena` ∈ {`normal`, `negation`, `exception_inline`, `exception_reference_present`, `exception_reference_absent`, `condition_adjacent`, `condition_cross_page`, `symmetric_right`, `party_labels_custom`, `multiple_periods`, `vague_term`, `conflict`, `paraphrase`}.
- `severity` ∈ {`must_flag`, `nice_to_flag`}.
- `kind` ∈ {`negation`, `condition`, `exception`, `time`, `amount`}.

**Hướng dẫn cho người gán nhãn (`README.md`):**
- Khoảng 30 case, trong đó ít nhất 5 case `normal` (`no_risk: true`), ít nhất 4 case có phủ định, ít nhất 4 case có ngoại lệ (cả trong câu và dẫn chiếu, gồm cả trường hợp **không** có điều được dẫn chiếu), ít nhất 4 case có điều kiện ở câu kế bên, ít nhất 3 case điều khoản kéo dài qua hai trang (dùng `segments`; điều kiện, phủ định hoặc ngoại lệ ở trang sau hoặc bị ngắt giữa hai trang, đủ cả ba loại), ít nhất 3 case dùng Bên A/Bên B với vai trò khác nhau, ít nhất 3 case có từ ngữ mơ hồ hoặc mâu thuẫn. Phủ các topic: cọc, điện/nước, sửa chữa, chấm dứt, bồi thường, vào phòng, tăng giá, nghĩa vụ chung.
- Tự viết theo cách diễn đạt đa dạng: số viết bằng chữ và bằng số, đơn vị khác nhau, câu dài có nhiều mệnh đề. **Không** sao chép fixture có sẵn trong repo hay ví dụ trong tài liệu này.
- Người gán nhãn được xem danh mục ở mục 7 để chọn `acceptable_risk_types`, nhưng không xem code renderer, prompt hay quy tắc chọn.
- Không chứa dữ liệu cá nhân thật.

**Script đo:** `test_risk_heldout_v2.py` kiểm tra schema và so hash với hash đã ghi. Nếu chưa có `cases.jsonl`, test skip với lý do rõ ràng là chưa được giao. Đây là skip có chủ đích và được ghi vào báo cáo. `scripts/risk_heldout_v2.py` tính các chỉ số ở 9.4 cho **nhánh tất định thực tế**: gọi đúng `MvpContractReviewService.review_clauses_traced` với `reasoner=None`, retrieval rỗng, và **không dùng generator giả tự sinh topic**.
- **`v1_unavailable`** (baseline chính của Phase 1): generator báo lỗi `provider_unavailable`. Đây chính là nhánh mà production chạy khi Query Generator v1 không có kết quả; topic chỉ đến từ việc quét từ khóa.
- **`v1_replay`**: phát lại output v1 đã ghi từ một lần chạy live được duyệt sau này, để tái hiện nhánh điển hình (v1 + từ khóa). Phase 1 chưa có dữ liệu này, nên báo cáo ghi rõ là chưa đo.

Kết quả luôn ghi tên chế độ đã chạy. Pipeline không bao giờ đọc `gold`.

**Rubric cho người đánh giá** (dùng cho lần chạy live sau Phase 1). Với mỗi rủi ro trong report:
1. Có nằm trên một `risky_unit` không?
2. `risk_type` có thuộc tập chấp nhận không?
3. Chữ hiển thị có gây hiểu sai không: `không` / `nhẹ` (nhắc sai chỗ nhưng không sai sự thật) / `nghiêm trọng` (người đọc dễ hiểu sai quyền, nghĩa vụ, hoặc hiểu rằng một sự kiện đã xảy ra)?
4. Ghi chú.

### 9.4 Chỉ số

| Chỉ số | Định nghĩa | Phase 1 đo bằng |
|---|---|---|
| Vi phạm bất biến hiển thị | Số chuỗi ngoài ba nguồn cho phép | Test tự động (mọi tầng) |
| Vi phạm provenance dẫn chiếu | Khối dẫn chiếu không truy vết được | Test tự động |
| Bỏ sót | Unit `must_flag` không có rủi ro nào **được gán** vào / tổng unit `must_flag`. Rủi ro bị bỏ (trần 8 rủi ro, quá 8 span) không được gán, và được đếm riêng theo lý do | Held-out v2, nhánh tất định |
| Chọn sai `risk_type` | Rủi ro được gán vào unit có `trace.risk_type` ngoài `acceptable_risk_types` / số rủi ro được gán. Không suy ra loại từ `description` | Held-out v2, nhánh tất định |
| Giữ ngữ cảnh | Trong các unit có rủi ro được gán: tỷ lệ unit mà `source_spans` của ít nhất một rủi ro gán vào nó bao trọn mọi `qualifier_spans` của unit | Held-out v2, nhánh tất định |
| Nhắc thừa | Rủi ro thuộc điều khoản `no_risk`, hoặc không được gán vào unit nào / tổng rủi ro | Held-out v2, nhánh tất định |
| Mở rộng ra toàn điều khoản | Số rủi ro có `display_mode = clause_widened` (để diễn giải đúng chỉ số “Giữ ngữ cảnh”) | Held-out v2, nhánh tất định |

**Tách vị trí phát hiện khỏi vùng hiển thị** (để chỉ số không bị tăng giả tạo):
- Mỗi rủi ro được gán vào **tối đa một** unit, dựa trên **vị trí phát hiện** `[trace.focus_start, trace.focus_end)`. Đó là unit giao với focus dài nhất; nếu bằng nhau thì chọn unit bắt đầu sớm hơn.
- `source_spans` (vùng hiển thị, có thể đã mở rộng ra toàn điều khoản) **không bao giờ** được dùng để tính phát hiện; chúng chỉ dùng cho “Giữ ngữ cảnh”.
- `risk_type` lấy từ `RiskTrace`, không suy ra từ chữ hiển thị.
- Vì vậy một rủi ro hiển thị cả điều khoản không thể được tính là đã phát hiện các unit khác trong điều khoản đó. Plan Task 11 có unit test cho trường hợp 3 unit `must_flag` mà hệ thống chỉ phát hiện 1.
| False acceptance hiển thị | Rủi ro bị chấm `nghiêm trọng` theo rubric | **Chưa đo trong Phase 1** (cần live và người đánh giá) |

Với khoảng 30 case, báo cáo số đếm và tỷ lệ kèm cỡ mẫu, không suy rộng. Số liệu nhánh tất định là baseline. Sau này Gemini phải tốt hơn baseline thì mới chứng minh được giá trị của lượt gọi.

## 10. Kế hoạch triển khai

Mỗi bước kết thúc bằng targeted AI tests, full backend pytest, Ruff, `pip check` và `git diff --check`, tất cả PASS. Không gọi API thật ở bất kỳ bước nào.

| Bước | Nội dung | Gate |
|---|---|---|
| S0 | Đưa danh mục (mục 7) vào code. Tạo `schema.json` và `README.md` cho held-out v2. | **G0:** người dùng duyệt từ ngữ danh mục và hướng dẫn gán nhãn; lint danh mục PASS. |
| S1 | `contract_risk_presentation.py`: bộ tách, tra cứu dẫn chiếu có provenance, renderer. Chuyển fallback sang renderer, thêm anchor `price_change`. | **G1:** test bất biến hiển thị, bộ tách, dẫn chiếu và provenance PASS trên nhánh tất định. |
| S2 | `RiskSelection*`, transport schema, `generate_selection()` và prompt; test với SDK giả lập. | **G2:** đúng 1 count + 1 generate; trường lạ bị loại; `items` rỗng hợp lệ; cấu hình timeout và token không đổi. |
| S3 | `validate_risk_selection()`, tách `review_clauses` thành hai lượt, chọn điều khoản, fallback theo topic, trạng thái và cờ. | **G3:** test adversarial, test chọn điều khoản, 3 tình huống cũ dưới dạng report cuối, timeout/malformed/partial; bất biến hiển thị PASS với Gemini giả lập. |
| S4 | `legal_observations` dùng câu cố định; đối chiếu test cũ theo 8.3. | **G4:** full suite xanh; mọi thay đổi kỳ vọng được liệt kê kèm lý do. |
| S5 | Khi người dùng giao `cases.jsonl`: đóng băng, ghi hash, chạy đo nhánh tất định. | **G5:** hash được ghi trước lần chạy đầu; số liệu 9.4 được ghi lại. |
| S6 | Cập nhật `PHASE_1_CONTRACT_RISK_REPORT.md` và đưa ra kết luận. | Mục 11. |

S0–S4 không phụ thuộc held-out v2, nên có thể làm song song với việc nhóm viết tập.

## 11. Tiêu chí Phase 1

> **Bổ sung 2026-11-02:** tiêu chí MVP READY (offline) còn yêu cầu 10A–10F và các bất biến sàng lọc trong `docs/superpowers/specs/2026-11-02-full-clause-screening-design.md` mục 8.

**Contract Risk MVP READY (offline)** khi **tất cả** các điều kiện sau đúng:
1. G0–G4 PASS: product suite có 0 failed; legacy diagnostics ra đúng `3 failed, 7 passed` tại `REJECTED[1..3]`; số liệu toàn bộ bằng tổng hai phần. Bất biến hiển thị và provenance dẫn chiếu có 0 vi phạm trên mọi test, kể cả test adversarial và 3 false acceptance cũ được viết lại thành test report cuối.
2. Fallback và provenance đúng cho mọi trạng thái lỗi ở 9.2.
3. Danh mục và hướng dẫn gán nhãn đã được người dùng duyệt.
4. Held-out v2 đã được giao, đóng băng và đo nhánh tất định (G5). Giữ ngữ cảnh đạt 100% với qualifier trong cùng đơn vị câu. Các chỉ số khác được báo cáo trung thực, không có ngưỡng đạt/trượt trong Phase 1.
5. Kết luận ghi rõ: **“MVP READY (offline). Giá trị của Gemini và false acceptance hiển thị chưa được đo vì chưa chạy live.”**

Nếu held-out v2 chưa được giao đúng hạn, kết luận là **“READY trừ G5”** và nêu rõ phần còn thiếu. Không thay held-out bằng tập do AI Engine tự viết.

**Semantic Reliability FULLY VERIFIED** không bắt buộc trước ngày 19/11. Mức này cần chạy live, có người đánh giá theo rubric, dùng hợp đồng thật được phép, và có số liệu false acceptance/false rejection kèm khoảng tin cậy.

**BLOCKED** nếu xảy ra bất kỳ điều nào sau đây:
- có vi phạm bất biến hiển thị hoặc provenance;
- đơn vị câu bị cắt làm mất qualifier;
- fallback làm mất provenance;
- phải đổi DTO hoặc API public.

> **Đối chiếu với Full-Clause Screening (2026-11-03, chỉ tài liệu):** điều kiện BLOCKED “phải đổi DTO hoặc API public” **vẫn nguyên hiệu lực**. Thiết kế Full-Clause Screening (`docs/superpowers/specs/2026-11-02-full-clause-screening-design.md`, mục 5.5 và 6) đã được người dùng phê duyệt một tập thay đổi **cộng thêm** vào DTO ở Task 10A, và chỉ tập này: item: `screening_status`, `screening_incomplete_reasons`, `screening_windows_total`, `screening_windows_completed`; report: `screening_status`, `screening_coverage` (kiểu mới `MvpScreeningCoverage`); `reasoning_request_count` bỏ trần `le=2`, giữ `ge=0`; và các validator nhất quán cho ba model đó. Mọi trường mới có default; dữ liệu cũ luôn được hiểu là `incomplete`.
>
> Đây là **ngoại lệ đã duyệt một lần, giới hạn đúng ở danh sách trên**, không phải giấy phép chung và không tạo tiền lệ. Mọi thay đổi DTO hoặc API public khác — thêm, đổi tên hoặc đổi kiểu một trường, nới hay thu hẹp ràng buộc, đổi nghĩa một trường, thêm endpoint, hoặc thêm `referenced_spans` — vẫn là BLOCKED cho đến khi được phê duyệt riêng. Các tiêu chí nghiệm thu khác của mục này không đổi.

## 12. Quyết định

**Người dùng quyết định (2026-11-02):**
- Chọn hướng E.
- Gemini được phát hiện rủi ro ngoài các topic khớp từ khóa. Thêm `price_change`. Chọn tối đa 3 điều khoản theo ưu tiên.
- Held-out v2 khoảng 30 điều khoản do người dùng hoặc nhóm viết và gán nhãn. AI Engine chỉ chuẩn bị schema, rubric và hướng dẫn.
- Không gọi Gemini thật trong Phase 1. Live evaluation chỉ được cân nhắc sau khi offline gates đạt.
- Mọi nội dung được dẫn chiếu phải truy vết được nguồn, và không đổi public API.

**Quyết định của tôi (người dùng có thể đổi):**
- Dùng `_bind_exact` thay cho `_bind_quote` cho focus/related. Dùng bộ tách mới thay cho `_context_range`.
- `Điều N`: chỉ đưa nguyên văn **toàn bộ** điều khoản được dẫn chiếu, truy vết qua `clause_id` của item cùng report. Nếu điều khoản dài, chỉ ghi chỗ cần xem. Không cắt một phần. Đề xuất trường `referenced_spans` cho nhóm sau MVP.
- `price_change` không đưa vào Query Generator v1 hoặc retrieval. Anchor dùng lại mẫu có sẵn.
- Quy tắc ưu tiên ở mục 6.1.
- Câu nguồn gốc cố định trong `reason` của từng rủi ro.
- Thứ tự ưu tiên khi vượt trần DTO, và tính phần bị cắt là bỏ sót.
- Giữ đường cũ (`generate`, `validate_gemini_reasoning`). File held-out legacy được giữ nguyên làm bằng chứng. 3 FAIL của file này được báo cáo minh bạch dưới tên “legacy diagnostics” trong quality gate, không deselect và không đổi assertion. Đường mới có test report cuối riêng.
- `items=[]` là kết quả hợp lệ; trạng thái partial chỉ xuất hiện khi validator loại item/note hoặc reference không được dùng (6.6).
- Không bao giờ cắt `source_spans`: mở rộng ra toàn điều khoản, hoặc bỏ rủi ro (6.6).
- Anchor `price_change` phải ghép động từ thay đổi với đối tượng giá (6.7).
- Chỉ số đánh giá dùng trace nội bộ (vị trí phát hiện và `risk_type`), không dùng vùng hiển thị (9.4).
- Baseline held-out dùng service thật ở chế độ `v1_unavailable`; `v1_replay` chờ dữ liệu live được duyệt (9.3).
- Từ ngữ danh mục ở mục 7 là bản nháp, chờ người dùng duyệt tại G0.

**Để lại cho người xây dựng:** tổ chức nội bộ renderer, tên hàm phụ, cách sinh dữ liệu adversarial, định dạng chi tiết của khối dẫn chiếu trong `reason` (giữ đúng mẫu cố định ở 6.5).

## 13. Rủi ro còn lại và việc hoãn

- **Khung câu đặt sai chỗ** vẫn có thể gây hiểu nhầm. Phải đo bằng người đánh giá, và Phase 1 chưa đo.
- **Bỏ sót rủi ro:** Phase 1 chỉ đo được ở nhánh tất định.
- **Trần 3 điều khoản:** các điều khoản còn lại chỉ có fallback. Quy tắc ưu tiên chỉ giảm nhẹ vấn đề, không loại bỏ nó.
- **Lỗi OCR** được hiển thị đúng như OCR trả về. Các cờ uncertainty hiện có vẫn áp dụng.
- **Bộ tách bảo thủ** có thể tạo đơn vị rất dài khi văn bản OCR thiếu dấu câu.
- **Tra cứu `khoản N` / `điểm x`** phụ thuộc định dạng đánh số. Định dạng lạ sẽ cho kết quả “không tìm thấy”.
- **Điều khoản dẫn chiếu dài** chỉ được trỏ tới, không hiển thị nội dung tại chỗ.
- **Bên A/Bên B** không được giải nghĩa.
- **Độ tự nhiên** bị giới hạn bởi khung câu.
- **Hoãn sau MVP:**
  - live evaluation và người đánh giá;
  - verifier ngữ nghĩa;
  - giải nghĩa vai trò các bên;
  - trường public `referenced_spans`;
  - tra cứu dẫn chiếu sang văn bản khác;
  - `price_change` trong retrieval;
  - dọn đường cũ.

## 14. Ví dụ report (minh họa thiết kế)

**Ví dụ 1: Gemini hiểu sai chủ thể.**
- Nguồn: “Bên thuê chịu trách nhiệm sửa chữa hư hỏng do mình gây ra.”
- Gemini trả `responsibility_scope`, focus “hư hỏng do mình gây ra”. Dù Gemini nghĩ trách nhiệm thuộc chủ nhà, output không có chỗ nào để chứa ý đó.

> **Phạm vi trách nhiệm:** Phạm vi của «hư hỏng do mình gây ra».
> **Nguyên văn (tr. 2):** “Bên thuê chịu trách nhiệm sửa chữa hư hỏng do mình gây ra.”
> **Vì sao cần chú ý:** Nếu phạm vi trách nhiệm không rõ, chi phí phát sinh có thể cao hơn dự kiến. Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra.
> **Câu hỏi:** Những trường hợp nào thuộc «hư hỏng do mình gây ra», trường hợp nào không? · Khi có tranh chấp, hai bên dựa vào biên bản hay bằng chứng nào?

**Ví dụ 2: Phủ định và ngoại lệ dẫn chiếu, có provenance.**
- Nguồn (Điều 4, trang 3): “Trong thời hạn thuê, Bên A không được đơn phương chấm dứt hợp đồng, trừ trường hợp quy định tại Điều 8.”
- Gemini trả `exception_reference`, focus “trừ trường hợp quy định tại Điều 8”.
- Kể cả khi Gemini chọn focus bỏ mất “không được”, report vẫn hiển thị trọn đơn vị câu. Việc tra cứu chạy tất định, không phụ thuộc `risk_type`.

> **Ngoại lệ:** Nội dung ngoại lệ «trừ trường hợp quy định tại Điều 8».
> **Nguyên văn (tr. 3):** “Trong thời hạn thuê, Bên A không được đơn phương chấm dứt hợp đồng, trừ trường hợp quy định tại Điều 8.”
> **Vì sao cần chú ý:** Ngoại lệ có thể thay đổi phạm vi của cả câu; nếu ngoại lệ dẫn chiếu tới phần khác của hợp đồng, cần đọc cùng phần được dẫn chiếu.
> **Phần được dẫn chiếu — Điều 8 (trang 5; mục c8):** “Điều 8. Bên A được chấm dứt hợp đồng khi Bên B chậm thanh toán quá 15 ngày.” Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra.
> **Câu hỏi:** Ngoại lệ này gồm những trường hợp nào? · Khi ngoại lệ áp dụng, quyền và nghĩa vụ của hai bên thay đổi ra sao?

Provenance: chuỗi trong ngoặc kép bằng đúng `source_text` của item `c8` trong cùng report. Có test kiểm tra điều này. Nếu không có Điều 8, report ghi: “Không tìm thấy Điều 8 trong văn bản đã trích xuất.”

**Ví dụ 3: Điều kiện ở câu khác, và Gemini có ý suy đoán.**
- Nguồn: “Tiền điện được tính theo chỉ số công tơ. Đơn giá do Bên A thông báo hằng tháng.”
- Gemini nghi bị tính giá cao, nhưng chỉ có thể trả `amount_basis`, focus “theo chỉ số công tơ”, related “Đơn giá do Bên A thông báo hằng tháng.”

> **Cách tính tiền:** Cách tính theo «theo chỉ số công tơ».
> **Nguyên văn (tr. 2):** “Tiền điện được tính theo chỉ số công tơ.” · **Câu liên quan:** “Đơn giá do Bên A thông báo hằng tháng.”
> **Vì sao cần chú ý:** Nếu đơn giá hoặc cách đo không rõ, số tiền thực tế có thể khác dự tính. Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra.
> **Câu hỏi:** Đơn giá và cách tính cụ thể cho «theo chỉ số công tơ» là gì? · Bạn có thể kiểm tra số liệu hoặc hóa đơn ở đâu?

Report không có câu nào nói tiền điện “đã bị tính cao hơn”. Nếu Gemini chọn nhầm `deposit_terms`, report sẽ hỏi về tiền cọc ở câu tiền điện. Đó là lỗi **nhắc sai chỗ**, được đo bằng chỉ số “chọn sai `risk_type`”, và về sau bằng rubric “gây hiểu sai”.
