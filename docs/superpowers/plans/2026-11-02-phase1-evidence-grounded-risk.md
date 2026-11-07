# Phase 1 — Evidence-Grounded Risk Identification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Gemini chỉ chọn rủi ro (enum + quote nguyên văn). Backend dựng mọi chữ hiển thị trong Contract Risk Report từ nguyên văn có provenance và một danh mục khung câu đã duyệt. Fallback tất định được áp dụng cho từng rủi ro.

**Architecture:** Lượt 1 chạy pipeline hiện có cho mọi điều khoản. Sau đó backend chọn tối đa 3 điều khoản theo ưu tiên. Lượt 2 gọi `generate_selection()` (1 count + 1 generate) cho các điều khoản đã chọn, kiểm tra cứng từng item, bổ sung item theo từ khóa cho topic đã grounded, rồi `render_clause()` ánh xạ kết quả vào DTO hiện có. Không đổi DTO hoặc API public.

**Tech Stack:** Python 3.12, Pydantic v2, pytest, ruff; `google-genai` chỉ được dùng qua mock.

**Spec:** `docs/superpowers/specs/2026-11-02-phase1-evidence-grounded-risk-design.md`

**Spec bổ sung (2026-11-02, sau G4):** `docs/superpowers/specs/2026-11-02-full-clause-screening-design.md`. Thay thế trần 3 điều khoản bằng sàng lọc mọi điều khoản trong budget theo report; thêm Tasks 10A–10F trước Task 11.

## Global Constraints

- Không đổi DTO public `backend/app/schemas/mvp_contract_review.py`, HTTP API, frontend, worker, database, Query Generator v1 hay retrieval.
- Không gọi Gemini, Embedding hoặc Supabase thật. Mọi provider đều được mock.
- Không thêm regex hay từ khóa theo fixture. Regex mới chỉ được dùng cho **cú pháp** (ranh giới đơn vị câu, mẫu dẫn chiếu `(tại|theo) (Điều|khoản|điểm) N`, số mục).
- Mỗi lần gọi selection: 1 `count_tokens` + tối đa 1 `generate_content`, và `count_tokens()` là bước kiểm tra bắt buộc. Budget sàng lọc mỗi report: 60 request, 60.000 input token, 30.720 output token; tối đa 2.048 input token mỗi request. Không còn trần 3 điều khoản (thay thế từ Tasks 10A–10F; Task 10 là trạng thái trung gian).
- Chữ hiển thị chỉ có thể là: khung câu trong `RISK_CATALOG` với `{focus}` là substring nguồn, nguyên văn có provenance, hoặc hằng chuỗi của renderer.
- Không xóa, skip, xfail hay deselect tự động bất kỳ test nào. Không sửa assertion để che lỗi. File `backend/app/tests/ai/test_legal_reasoning_risk_heldout.py` giữ nguyên từng byte (SHA-256 `d0c6f5b412a29d527a929388377dc0ca6b9b2dcb6f141bc9a78c0f43d1b3a43f`). Không thêm `conftest.py` hay cấu hình pytest để ẩn file này.
- **Không commit/push.** Ở mỗi checkpoint, chạy `git status --short` và ghi danh sách file đã đổi. Chỉ commit khi người dùng cho phép riêng.
- Chạy lệnh từ `backend` bằng PowerShell: `$env:PYTHON_DOTENV_DISABLED='1'`, sau đó `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider ...`.

**Phạm vi test, ghi minh bạch trong mọi báo cáo.** `pytest` chạy không tham số (toàn bộ test) **luôn** gồm 3 FAIL đã biết từ legacy diagnostics. QG không ẩn chúng mà tách thành hai phần có tên, mỗi phần có kỳ vọng riêng. Mọi báo cáo kết quả phải ghi **cả ba** con số:

1. **Product suite**: mọi test trừ một file legacy; phải có 0 failed.
2. **Legacy diagnostics**: chỉ file legacy; phải ra **đúng** `3 failed, 7 passed`, và 3 test FAIL phải là đúng các case `REJECTED[1]`, `REJECTED[2]`, `REJECTED[3]`.
3. **Toàn bộ**: `pytest -q` không tham số; phải bằng tổng của (1) và (2).

**Quality gate (QG), chạy ở cuối mỗi task:**
```powershell
$env:PYTHON_DOTENV_DISABLED='1'
# (1) Product suite — kỳ vọng: 0 failed
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --ignore=app/tests/ai/test_legal_reasoning_risk_heldout.py
# (2) Legacy diagnostics — kỳ vọng: đúng "3 failed, 7 passed"; 3 dòng FAILED ứng với REJECTED[1..3]
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider -rf app/tests/ai/test_legal_reasoning_risk_heldout.py
# (3) Toàn bộ — kỳ vọng: số liệu = (1) + (2), đúng 3 failed
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
.\.venv\Scripts\python.exe -m ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py
.\.venv\Scripts\python.exe -m pip check
git diff --check
```
QG chỉ đạt khi (1) có 0 failed, (2) và (3) đúng như kỳ vọng, và Ruff, `pip check`, `git diff --check` đều PASS. Nếu (2) có số FAIL khác 3, hoặc FAIL ở case khác, thì phải dừng và báo cáo, vì validator cũ đã thay đổi.

## Ba điểm làm rõ trước khi lập plan (bổ sung cho spec)

1. **`items=[]` khác với lỗi provider.**
   - Candidate hợp lệ với `items=[]` là kết quả bình thường. Khi đó **không** có `reasoning_error_code`, **không** có `LEGAL_REASONING_FALLBACK`, **không** có `AI_RISK_ITEM_REJECTED`, và **không** có `AI_RISK_SELECTION_UNVERIFIED` (vì không item nào do AI chọn). Các topic đã grounded bằng từ khóa vẫn được phủ bằng item `origin="keyword"`; đây là hard invariant về coverage, không phải cảnh báo.
   - Lỗi provider hoặc lỗi candidate (`GeminiReasoningError`, schema sai, trường lạ) → `deterministic_fallback`, kèm `reasoning_error_code` và `LEGAL_REASONING_FALLBACK`.
   - Quy tắc `reasoning_status` cuối cùng, thay mục 6.6 của spec:
     - `deterministic_only`: không gọi Gemini.
     - `deterministic_fallback`: lỗi provider hoặc lỗi candidate.
     - `gemini_partial_source_checked`: có ít nhất một item hoặc note bị validator loại, **hoặc** có reference được gửi nhưng không note nào được nhận (giữ hành vi hiện có, kèm cờ `REFERENCE_CONTEXT_UNUSED`).
     - `gemini_source_checked`: mọi trường hợp còn lại, kể cả `items=[]`.
     - Topic có item `keyword` vì Gemini không chọn **không** làm trạng thái thành partial.
2. **13 khung câu được hoàn thiện** ở Task 2 (bản chính thức, thay bảng mục 7 của spec). Câu hỏi không giả định điều chưa biết; dùng mẫu “có … không; nếu có, …”. Bỏ “đã” khỏi mọi khung câu. Lint ở Task 2 kiểm tra các quy tắc này.
3. **Bằng chứng 3 false acceptance được bảo toàn, không ẩn, không deselect:**
   - File held-out cũ giữ nguyên và vẫn nằm trong lần chạy `pytest` toàn bộ. 3 FAIL của file này được báo cáo dưới tên “legacy diagnostics” (xem phần “Phạm vi test” ở trên).
   - Product suite có một test kiểm tra hash của file cũ. Mục đích là bảo đảm bằng chứng không bị sửa, không phải assert lại lỗi.
   - Đường report mới có test riêng cho đúng 3 tình huống này (Task 10).
   - Cách này thay cho đề xuất “đổi tên thành `legacy_known_gap`” ở mục 8.3 của spec.
   - **Đính chính đã xác minh (chạy lại validator cũ ngày 2026-11-02):** 3 false acceptance là
     - `REJECTED[1]`: “Chủ nhà được tăng giá thuê bất cứ lúc nào.” (khái quát hóa điều kiện);
     - `REJECTED[2]`: “Tiền điện đã được tính cao hơn mức quy định.” (khẳng định sự kiện);
     - `REJECTED[3]`: “Chủ nhà chịu trách nhiệm sửa chữa hư hỏng do bên thuê gây ra.” (đổi chủ thể).

     Còn `REJECTED[0]` (đổi chủ thể khi tăng giá) **bị validator cũ từ chối đúng**. Bảng trong `PHASE_1_CONTRACT_RISK_REPORT.md` đang ghi ngược dòng 6 và 7; Task 12 sẽ sửa. Mục 9.2 của spec cũng nêu “đổi chủ thể tăng giá” trong số 3 lỗi, nên cần sửa thành “khái quát hóa ‘bất cứ lúc nào’” (xem “Sai khác so với spec”).

## Review Focus

1. `focus_quote` xuất hiện 2 lần trong điều khoản → item bị loại (`quote_unmatched_or_ambiguous`), topic tương ứng được phủ bằng item `keyword`. Test: Task 9.
2. Điều khoản dẫn chiếu chính nó (“theo Điều 4” nằm trong Điều 4) → không tạo khối dẫn chiếu trùng. Test: Task 5.
3. Văn bản OCR không có dấu câu → đơn vị câu là cả điều khoản; dài hơn 1.000 ký tự thì có cờ `LONG_SOURCE_SENTENCE` và không bị cắt. Test: Task 4.
4. `focus_quote` vắt qua ranh giới hai segment (chứa `"\n"` nối segment) → bị loại vì `_bind_exact` chỉ khớp trong một segment, và không có lỗi văn bản nào lọt ra. Test: Task 9.
5. Quote dạng NFC trong khi nguồn dạng NFD (hoặc ngược lại) → bị loại (fail closed), không tự chuẩn hóa vì offset sẽ lệch. Test: Task 9.

---

### Task 1: Ghi baseline và bảo vệ file bằng chứng legacy

**Files:**
- Create: `backend/app/tests/ai/test_legacy_evidence_integrity.py`
- Không sửa: `backend/app/tests/ai/test_legal_reasoning_risk_heldout.py`
- Không tạo `conftest.py`; không đổi `pyproject.toml`.

**Interfaces:**
- Produces: hằng `LEGACY_HELDOUT_SHA256 = "d0c6f5b412a29d527a929388377dc0ca6b9b2dcb6f141bc9a78c0f43d1b3a43f"` và cách tách QG ba phần đã mô tả ở trên.

- [ ] **Step 1: Ghi baseline trước mọi thay đổi.** Chạy ba lệnh pytest của QG và ghi đúng số liệu vào ghi chú checkpoint. Kỳ vọng: (2) = `3 failed, 7 passed`; 3 dòng FAILED là `REJECTED[1]`, `REJECTED[2]`, `REJECTED[3]`. Đối chiếu bằng lệnh Python đã dùng để đính chính ở phần “Ba điểm làm rõ” #3. Nếu khác, dừng và báo cáo.
- [ ] **Step 2: Viết test toàn vẹn**

```python
def test_legacy_heldout_evidence_file_is_unchanged():
    path = Path(__file__).with_name("test_legal_reasoning_risk_heldout.py")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == LEGACY_HELDOUT_SHA256
```
Docstring ghi: file legacy là bằng chứng đã dùng để phát hiện lỗi; 3 FAIL của nó được báo cáo trong phần (2) của QG; test này chỉ bảo đảm file không bị sửa.
- [ ] **Step 3: Chạy test, xác nhận PASS.** File chỉ có test, không có code sản phẩm.
- [ ] **Step 4: QG + checkpoint** (`git status --short`; không commit).

---

### Task 2: Schema lựa chọn nội bộ và danh mục rủi ro

**Files:**
- Create: `backend/app/schemas/contract_risk_selection.py`
- Create: `backend/app/services/contract_risk_presentation.py` (phần danh mục)
- Test: `backend/app/tests/ai/test_contract_risk_presentation.py`

**Interfaces:**
- Produces (`contract_risk_selection.py`):
  - `RiskTopic = Literal["deposit","termination","repair","compensation","privacy","electricity","water","tenant_obligation","landlord_obligation","price_change"]`
  - `RiskType = Literal["condition_trigger","discretion","responsibility_scope","amount_basis","deposit_terms","time_or_notice","termination_exit","penalty_or_compensation","entry_privacy","price_change","exception_reference","vague_term","possible_conflict"]`
  - `RiskSelectionItem(issue_code: RiskTopic, risk_type: RiskType, focus_quote: str [4..200], related_quotes: list[str] [≤2, mỗi phần tử 4..500])`
  - `RiskSelectionNote(reference_index: int [0..1], exact_quote: str [8..500])`
  - `RiskSelectionCandidate(items: list[RiskSelectionItem] [0..4], legal_notes: list[RiskSelectionNote] [0..2])`
  - Tất cả dùng `ConfigDict(extra="forbid")`.
- Produces (`contract_risk_presentation.py`):
  - `@dataclass(frozen=True) RiskTemplate(label: str, clarify: str, why: str, questions: tuple[str, str])`
  - `RISK_CATALOG: Mapping[RiskType, RiskTemplate]`
  - `TOPIC_DEFAULT_RISK_TYPE: Mapping[RiskTopic, RiskType]` (theo bảng 6.7 của spec)
  - `fill(text: str, focus: str) -> str` (thay `{focus}`)
  - Hằng: `ORIGIN_SENTENCE = {"ai": "Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra.", "keyword": "Điểm này được chọn tự động theo từ khóa trong nguyên văn."}`, `LEGAL_OBSERVATION_TEXT = "Đoạn tài liệu tham khảo liên quan; chưa xác minh hiệu lực và phạm vi áp dụng."`, `NO_RISK_EXPLANATION = "Không phát hiện điểm cần chú ý theo danh mục hiện có; bạn vẫn nên đọc kỹ nguyên văn."`

**Bản chính thức của 13 khung câu (copy nguyên văn vào `RISK_CATALOG`):**

| risk_type | label | clarify | why | q1 | q2 |
|---|---|---|---|---|---|
| condition_trigger | Điều kiện áp dụng | Cần làm rõ cách xác định «{focus}». | Nếu điều kiện không cụ thể, hai bên có thể hiểu khác nhau về việc điều khoản có được áp dụng hay không. | Điều kiện «{focus}» được xác định dựa trên căn cứ hoặc giấy tờ nào? | Điều kiện «{focus}» có cần ai xác nhận không; nếu có, ai xác nhận và bạn có được biết trước không? |
| discretion | Quyền quyết định | Cần làm rõ ai được quyết định theo «{focus}» và bên còn lại có quyền tương ứng hay không. | Nếu một bên được tự quyết định mà quyền đó không bị giới hạn, bên kia có thể khó phản đối. | Việc quyết định theo «{focus}» có cần bạn đồng ý hoặc được báo trước không? | Trong trường hợp ngược lại, bạn có quyền tương tự không? |
| responsibility_scope | Phạm vi trách nhiệm | Cần làm rõ phạm vi của «{focus}». | Nếu phạm vi trách nhiệm không rõ, chi phí phát sinh có thể cao hơn dự kiến. | Những trường hợp nào thuộc «{focus}», và trường hợp nào không thuộc? | Khi có bất đồng, hai bên dựa vào biên bản, hình ảnh hay bằng chứng nào để xác định? |
| amount_basis | Cách tính tiền | Cần làm rõ cách tính liên quan đến «{focus}». | Nếu đơn giá hoặc cách đo không rõ, số tiền thực tế có thể khác với dự tính. | Khoản tiền liên quan đến «{focus}» được tính theo đơn giá và cách đo nào? | Bạn có được xem số liệu hoặc hóa đơn để đối chiếu không? |
| deposit_terms | Tiền cọc | Cần làm rõ «{focus}» ảnh hưởng thế nào đến tiền cọc. | Nếu điều kiện giữ, trừ hoặc hoàn cọc không rõ, việc nhận lại tiền cọc dễ phát sinh tranh chấp. | Tiền cọc có được hoàn lại không; nếu có, trong bao lâu và bằng cách nào? | Khoản nào có thể bị trừ vào tiền cọc (nếu có), và cần chứng từ gì? |
| time_or_notice | Thời hạn, thông báo | Cần làm rõ cách tính mốc thời gian «{focus}». | Nếu mốc thời gian hoặc cách thông báo không rõ, bạn có thể lỡ hạn mà không biết. | Thời hạn «{focus}» được tính từ thời điểm nào? | Nếu cần thông báo, hình thức nào được công nhận (văn bản, tin nhắn hay hình thức khác)? |
| termination_exit | Chấm dứt hợp đồng | Cần làm rõ trường hợp chấm dứt liên quan đến «{focus}». | Nếu điều kiện chấm dứt không rõ, việc trả phòng sớm hoặc bị yêu cầu trả phòng dễ gây thiệt hại. | Theo câu này, bên nào được chấm dứt hợp đồng, và có cần báo trước không? | Nếu có tiền cọc hoặc tiền thuê trả trước, khi chấm dứt theo câu này chúng được xử lý thế nào? |
| penalty_or_compensation | Phạt, bồi thường | Cần làm rõ mức và căn cứ của «{focus}». | Nếu mức phạt hoặc cách tính thiệt hại không rõ, khoản phải trả có thể lớn hơn dự tính. | Khoản liên quan đến «{focus}» được tính theo căn cứ nào? | Có mức tối đa cho khoản này không? |
| entry_privacy | Vào phòng, riêng tư | Cần làm rõ «{focus}» liên quan thế nào đến việc vào phòng. | Nếu điều kiện vào phòng không rõ, quyền sử dụng phòng riêng của bạn có thể bị ảnh hưởng. | Việc vào phòng có cần báo trước và có cần bạn có mặt không? | Có trường hợp ngoại lệ nào không; nếu có, gồm những trường hợp gì? |
| price_change | Thay đổi giá | Cần làm rõ việc điều chỉnh liên quan đến «{focus}». | Nếu mức và thời điểm điều chỉnh không rõ, chi phí thuê có thể tăng ngoài dự tính. | Có giới hạn mức điều chỉnh không; nếu có, là bao nhiêu? | Việc điều chỉnh có được báo trước không, và trước bao lâu? |
| exception_reference | Ngoại lệ | Cần làm rõ nội dung ngoại lệ «{focus}». | Ngoại lệ có thể thay đổi phạm vi của cả câu; nếu ngoại lệ dẫn chiếu tới phần khác của hợp đồng, cần đọc cùng phần được dẫn chiếu. | Ngoại lệ «{focus}» gồm những trường hợp nào? | Khi ngoại lệ áp dụng, quyền và nghĩa vụ của hai bên thay đổi ra sao? |
| vague_term | Từ ngữ chưa rõ | Cần làm rõ ý nghĩa cụ thể của «{focus}». | Nếu từ ngữ có thể hiểu theo nhiều cách, hai bên dễ có cách hiểu khác nhau. | «{focus}» được hiểu cụ thể là gì? | Có thể ghi rõ con số, thời hạn hoặc ví dụ vào hợp đồng không? |
| possible_conflict | Cần đối chiếu | Cần đối chiếu «{focus}» với câu liên quan. | Nếu hai câu quy định khác nhau về cùng một việc, cần xác định câu nào được áp dụng. | Khi hai câu này quy định khác nhau, câu nào được áp dụng? | Có thể sửa để hai câu thống nhất không? |

- [ ] **Step 1: Viết test**

```python
def test_catalog_covers_every_risk_type_exactly():
    assert set(RISK_CATALOG) == set(get_args(RiskType)) and len(RISK_CATALOG) == 13
def test_every_topic_has_default_risk_type():
    assert set(TOPIC_DEFAULT_RISK_TYPE) == set(get_args(RiskTopic))
@pytest.mark.parametrize("risk_type", get_args(RiskType))
def test_template_lint(risk_type):
    t = RISK_CATALOG[risk_type]; fields = [t.label, t.clarify, t.why, *t.questions]
    for text in fields:
        low = text.casefold()
        assert not any(p in low for p in ("bên thuê","bên cho thuê","người thuê","người cho thuê","chủ nhà","chủ trọ","bên a","bên b"))
        assert not re.search(r"\bđã\b", low)
        assert not any(p in low for p in ("hợp pháp","trái pháp luật","vi phạm pháp luật","vô hiệu"))
        assert set(re.findall(r"\{(\w+)\}", text)) <= {"focus"}
    for text in (t.clarify, t.why):
        assert not any(p in text.casefold() for p in ("không có","không nêu","không ghi"))
    assert "{focus}" not in t.why            # why là cơ chế chung, không gắn vào nội dung cụ thể
    assert "{focus}" in t.clarify            # clarify luôn neo vào nguyên văn
    assert all(q.endswith("?") for q in t.questions)
def test_questions_never_open_by_presupposing_a_person():           # không câu hỏi nào bắt đầu bằng "Ai "
def test_questions_about_deposit_or_rent_are_conditional():         # câu hỏi nhắc "tiền cọc"/"tiền thuê" phải có "nếu có" hoặc "có … không"
def test_referenced_provisions_are_never_assumed_to_exist():        # text nhắc "dẫn chiếu" phải có "nếu"
def test_fill_inserts_verbatim_focus():
    assert fill(RISK_CATALOG["vague_term"].clarify, "khi cần thiết") == "Cần làm rõ ý nghĩa cụ thể của «khi cần thiết»."
def test_selection_candidate_forbids_free_text_fields():
    with pytest.raises(ValidationError):
        RiskSelectionCandidate.model_validate({"items": [], "explanation": "x"})
    assert RiskSelectionCandidate.model_validate({"items": []}).items == []
```

- [ ] **Step 2: Chạy, xác nhận FAIL** (module chưa tồn tại).
- [ ] **Step 3: Tạo hai module** theo Interfaces và bảng ở trên.
- [ ] **Step 4: Chạy, xác nhận PASS.**
- [ ] **Step 5: QG + checkpoint.**

---

### Task 3: Bộ dữ liệu held-out v2: schema, hướng dẫn, kiểm tra hash

**Files:**
- Create: `backend/scripts/risk_heldout_v2.py` (model, loader, kiểm tra hash; metrics thêm ở Task 11)
- Create: `backend/app/tests/ai/fixtures/risk_heldout_v2/README.md`
- Create: `backend/app/tests/ai/fixtures/risk_heldout_v2/schema.json` (sinh từ model)
- Test: `backend/app/tests/ai/test_risk_heldout_v2.py`

**Interfaces:**
- Produces:
  - `QualifierSpan(start:int, end:int, kind: Literal["negation","condition","exception","time","amount"])`
  - `ReferenceExpectation(label:str, expected: Literal["found","not_found"])`
  - `RiskyUnit(start, end, severity: Literal["must_flag","nice_to_flag"], acceptable_risk_types: list[RiskType] (≥1), acceptable_topics: list[RiskTopic], qualifier_spans, references)`
  - `MAX_CLAUSE_CHARS = 20_000` (cùng giới hạn với `ContractClause.source_text`)
  - `HeldoutSegment(page_number:int≥1, text:str [1..MAX_CLAUSE_CHARS], NFC)`: văn bản của điều khoản trên một trang.
  - `HeldoutClause(clause_id, page_number:int|None, text:str|None, segments:list[HeldoutSegment]|None)`: **đúng một trong hai dạng**: (a) `page_number` + `text` (một trang, viết tắt của một segment); (b) `segments` (nhiều trang). Validator: không dùng cả hai hoặc không dùng dạng nào; dạng (a) cần đủ `page_number` và `text`; các `page_number` trong `segments` phải **liền nhau** (mỗi trang = trang trước + 1); `full_text` không vượt `MAX_CLAUSE_CHARS`. Thuộc tính: `source_segments -> list[HeldoutSegment]`, `full_text -> str` (các segment nối bằng đúng một `"\n"`, giống `ContractClause.source_text`).
  - `to_contract_clause(clause: HeldoutClause, contract_id: UUID, *, block_index: int = 0) -> ContractClause`: mỗi segment thành một `ClauseSourceSegment` (`page_number` riêng, `block_index` đã cho, `start_offset=0`, `end_offset=len(text)`, `source_sha256 = sha256(text)`); `clause_type="article"`. Trường kế thừa (trang, block, offset) lấy từ segment đầu. Dùng chính validator của `ContractClause`.
  - `HeldoutGold(no_risk:bool, risky_units:list[RiskyUnit], reviewer_notes:str="")`
  - `HeldoutCase(case_id, author, phenomena: list[Literal[...13 giá trị ở spec 9.3]], topics: list[RiskTopic], clauses: list[HeldoutClause] (≥1), target_clause_id, gold: HeldoutGold)`
  - Validator của model: `target_clause_id` phải có trong `clauses`; `clause_id` không trùng; offset trong `[0, len(full_text của điều khoản mục tiêu)]` và `start < end`; nếu `no_risk` thì `risky_units == []`, nếu không thì có ≥1 unit; `phenomena` ≥1; mọi `qualifier_span` nằm trong unit của nó.
  - **Điều khoản nhiều trang:** offset của unit, qualifier và dẫn chiếu tính trên `full_text` (segment nối bằng `"\n"`, 1 ký tự). `ContractClause` thật xử lý đúng cách này, và `_span_refs` (`legal_query_planning.py`) ánh xạ ngược về từng segment (trang, `segment_index`, offset cục bộ, hash).
  - `load_cases(path: Path) -> list[HeldoutCase]` (NFC hóa `text`; `case_id` không trùng)
  - `file_sha256(path: Path) -> str`
  - Hằng `CASES_PATH`, `FROZEN_HASH_PATH` (`fixtures/risk_heldout_v2/FROZEN_SHA256`)

- [ ] **Step 1: Viết test**

```python
def test_schema_json_matches_model():
    assert json.loads(SCHEMA_PATH.read_text("utf-8")) == HeldoutCase.model_json_schema()
def test_model_rejects_unit_outside_text(): ...          # ValidationError
def test_model_rejects_no_risk_with_units(): ...         # ValidationError
def test_model_rejects_unknown_target_clause(): ...      # ValidationError
def test_loader_rejects_duplicate_case_ids(tmp_path): ...  # ValueError
def test_clause_requires_exactly_one_form(): ...               # page_number+text XOR segments
def test_segment_pages_must_be_consecutive(): ...
def test_unit_offsets_are_checked_against_the_joined_text(): ...
# điều khoản qua hai trang: điều kiện, phủ định, ngoại lệ bị ngắt giữa hai trang (tham số hóa)
def test_qualifier_spanning_two_pages_keeps_offsets_hash_and_pages():
    # to_contract_clause(...) qua validator ContractClause thật; _span_refs trả 2 span:
    # page_number [p1, p2], segment_index [0, 1], source_sha256 = sha256(từng segment),
    # "\n".join(span.source_text) == full_text[start:end], không span nào chứa "\n"
def test_qualifier_wholly_on_second_page_maps_to_second_segment_only(): ...
def test_to_contract_clause_for_single_page_clause_and_block_index(): ...
def test_readme_examples_are_valid_cases_and_not_part_of_the_dataset(): ...   # 2 khối JSON: một trang và hai trang
def test_delivered_heldout_is_frozen():
    if not CASES_PATH.exists():
        pytest.skip("held-out v2 chưa được giao (do người dùng/nhóm cung cấp)")
    assert FROZEN_HASH_PATH.exists(), "phải ghi hash trước lần đo đầu tiên"
    assert file_sha256(CASES_PATH) == FROZEN_HASH_PATH.read_text().strip()
    load_cases(CASES_PATH)
```
Test dùng case synthetic nhỏ viết trong chính test, không lấy từ held-out.

- [ ] **Step 2: Chạy, xác nhận FAIL.**
- [ ] **Step 3: Viết `risk_heldout_v2.py`.** Sinh `schema.json` bằng `HeldoutCase.model_json_schema()` (dump `ensure_ascii=False, indent=2`). Viết `README.md` theo spec 9.3: vai trò, định dạng mỗi dòng một JSON, NFC, offset trên `text` của điều khoản mục tiêu, phân bổ tối thiểu (≥5 `normal`, ≥4 phủ định, ≥4 ngoại lệ gồm dẫn chiếu thiếu, ≥4 điều kiện kế bên, ≥3 điều khoản hai trang dùng `segments` với đủ điều kiện/phủ định/ngoại lệ, ≥3 Bên A/B khác vai trò, ≥3 mơ hồ/mâu thuẫn, đủ 8 topic), quy tắc offset trên `full_text` (segment nối bằng `"\n"`), hai ví dụ (một trang và hai trang), quy tắc không sao chép fixture, không xem code renderer/prompt/quy tắc chọn, không PII, cách đóng băng (ghi `FROZEN_SHA256` trước lần đo đầu) và rubric chấm sau này (spec 9.3). Kèm một ví dụ không lấy từ repo.
- [ ] **Step 4: Chạy, xác nhận PASS.** Test hash phải báo SKIP với lý do rõ ràng khi chưa có dữ liệu.
- [ ] **Step 5: QG + checkpoint.**

> **CHECKPOINT G0: DỪNG.** Người dùng duyệt (a) từ ngữ 13 khung câu (Task 2) và (b) `README.md` hướng dẫn gán nhãn. Có thay đổi từ ngữ thì cập nhật `RISK_CATALOG` và chạy lại lint. Không sang Task 4 khi chưa được duyệt. Sau G0, nhóm có thể bắt đầu viết held-out v2 song song.

---

### Task 4: Đơn vị câu hiển thị (bộ tách bảo thủ)

**Files:**
- Modify: `backend/app/services/contract_risk_presentation.py`
- Test: `backend/app/tests/ai/test_contract_risk_presentation.py`

**Interfaces:**
- Consumes: `ContractClause` (đã kiểm tra `source_text == "\n".join(segments)`, xem `schemas/contract_legal_queries.py:76`); `_span_refs(clause, start, end)` trong `legal_query_planning.py:105`.
- Produces:
  - `LONG_UNIT_CHARS = 1000`
  - `segment_base(clause, segment_index: int) -> int` (offset toàn cục của segment)
  - `display_unit(text: str, start: int, end: int) -> tuple[int, int]` (offset toàn cục trên `clause.source_text`, luôn bao `[start, end)`)
  - `unit_spans(clause, start: int, end: int) -> list[LegalIssueSourceSpan]` (bọc `_span_refs`)

**Thuật toán `display_unit`** (do test không quyết định hết):
- Ranh giới **trái** = vị trí cuối cùng trước `start` thuộc một trong các loại: (a) ngay sau `[.?!]` khi ký tự trước dấu không phải chữ số hoặc ký tự sau dấu không phải chữ số, tiếp theo là khoảng trắng rồi chữ hoa; (b) đầu dòng sau dòng trống (`\n\s*\n`); (c) đầu một dòng khớp `^\s*(?:Điều\s+\d+|Khoản\s+\d+|\d{1,3}[.)]|[a-zđ]\))\s` (MULTILINE). Nếu không có thì là `0`.
- Ranh giới **phải**: tìm tương tự từ `end`, dừng sau dấu kết câu hoặc trước dòng trống/dòng số mục kế tiếp. Nếu không có thì là `len(text)`.
- `;` và `\n` đơn lẻ không bao giờ là ranh giới.

- [ ] **Step 1: Viết test**

```python
def test_unit_does_not_split_thousand_separator():   # "Tiền cọc là 3.000.000 đồng, hoàn khi trả phòng."
def test_unit_does_not_split_on_semicolon():         # "...; trừ trường hợp tại Điều 8." nằm trọn trong unit
def test_unit_ignores_single_ocr_newline():          # "Bên thuê không\nđược nuôi thú." là một unit
def test_unit_splits_at_numbered_line():             # "1. A ...\n2. B ..." → focus ở 2 chỉ lấy dòng 2
def test_unit_splits_at_sentence_end_with_capital(): # "Câu một. Câu hai." → hai unit
def test_unit_continues_across_segments():           # clause 2 segment; unit_spans trả 2 span, hash đúng từng segment
def test_unit_without_punctuation_is_whole_clause(): # Review Focus 3; len>1000 → unit == toàn văn
def test_unit_always_contains_focus(): ...           # property: với mọi (start,end) hợp lệ trong vài văn bản mẫu
```
- [ ] **Step 2: Chạy, xác nhận FAIL.** · [ ] **Step 3: Cài đặt.** · [ ] **Step 4: Chạy, xác nhận PASS.** · [ ] **Step 5: QG + checkpoint.**

---

### Task 5: Tra cứu dẫn chiếu có provenance

**Files:**
- Modify: `backend/app/services/contract_risk_presentation.py`
- Test: `backend/app/tests/ai/test_contract_risk_presentation.py`

**Interfaces:**
- Consumes: `_ARTICLE_HEADING` (`contract_legal_retrieval.py:47`), `display_unit`, `unit_spans`.
- Produces:
  - `INLINE_REFERENCE_MAX_CHARS = 1000`
  - `REFERENCE_SYNTAX = re.compile(r"\b(?:tại|theo)\s+(?P<kind>Điều|khoản|điểm)\s+(?P<id>\d{1,3}|[a-zđ])\b", re.IGNORECASE)`
  - `@dataclass(frozen=True) ReferenceResult(label: str, status: Literal["included","pointer_only","not_found","ambiguous","same_clause"], clause_id: str | None, page_number: int | None, text: str | None, spans: tuple[LegalIssueSourceSpan, ...])`
  - `resolve_references(clause, unit_start: int, unit_end: int, clauses: Sequence[ContractClause]) -> list[ReferenceResult]`
  - `reference_block(result: ReferenceResult) -> str | None` với các hằng chuỗi:
    - included khác điều khoản: `"Phần được dẫn chiếu — {label} (trang {page}; mục {clause_id}): “{text}”"`
    - same_clause (khoản/điểm): `"Phần được dẫn chiếu — {label} (cùng điều khoản): “{text}”"`
    - pointer_only: `"Xem {label}, trang {page}."`
    - not_found: `"Không tìm thấy {label} trong văn bản đã trích xuất."`
    - ambiguous: `"{label} xuất hiện nhiều lần; cần đối chiếu trực tiếp."`
    - `None` khi `Điều N` là chính điều khoản hiện tại (Review Focus 2).

**Quy tắc:**
- `Điều N`: các điều khoản `c` trong `clauses` có `_ARTICLE_HEADING.match(c.source_text)` với `number == N`.
  - Đúng 1 kết quả, khác điều khoản hiện tại, và `len(c.source_text) ≤ 1000` → `included` với `text = c.source_text` (toàn văn, không cắt).
  - Đúng 1 nhưng dài hơn → `pointer_only`.
  - 0 → `not_found`. Lớn hơn 1 → `ambiguous`.
- `khoản N` / `điểm x`: tìm trong **cùng** điều khoản một dòng khớp `^\s*(?:Khoản\s+N|N[.)])\s` hoặc `^\s*x\)\s`. Text là từ đầu dòng đến trước dòng số mục kế tiếp hoặc cuối điều khoản. `spans = unit_spans(...)`, status `included`, `clause_id = clause.clause_id`. Không thấy → `not_found`; nhiều hơn 1 → `ambiguous`.
- Khử trùng theo `label`.

- [ ] **Step 1: Viết test**

```python
def test_article_reference_included_verbatim_with_traceable_clause_id():
    r = resolve_references(c4, *unit, [c4, c8])[0]
    assert r.status == "included" and r.clause_id == c8.clause_id and r.text == c8.source_text
def test_long_article_reference_is_pointer_only():   # c8 > 1000 ký tự → text None, block "Xem Điều 8, trang 5."
def test_missing_article_reference_is_not_found():
def test_duplicate_article_headings_are_ambiguous():
def test_self_reference_produces_no_block():          # Review Focus 2
def test_same_clause_khoan_reference_has_spans_and_hash():
    assert r.spans and all(s.source_sha256 == seg.source_sha256 for s in r.spans)
def test_reference_syntax_requires_tai_or_theo():     # "Điều 8 quy định" (không có tại/theo) → không tra cứu
```
- [ ] **Step 2: Chạy, xác nhận FAIL.** · [ ] **Step 3: Cài đặt.** · [ ] **Step 4: Chạy, xác nhận PASS.** · [ ] **Step 5: QG + checkpoint.**

---

### Task 6: Renderer và bộ kiểm tra bất biến hiển thị

**Files:**
- Modify: `backend/app/services/contract_risk_presentation.py`
- Create: `backend/app/tests/ai/risk_report_invariants.py` (helper, không có tiền tố `test_`)
- Test: `backend/app/tests/ai/test_contract_risk_presentation.py`

**Interfaces:**
- Consumes: `SemanticSourceQuote` (`integrations/ai/gemini_semantic_query_planner.py:31`; các trường `segment_index`, `start_offset`, `end_offset` cục bộ theo segment, và `exact_quote`), các hàm của Task 2/4/5.
- Produces:
  - `@dataclass(frozen=True) RiskPick(issue_code: RiskTopic, risk_type: RiskType, focus: SemanticSourceQuote, related: tuple[SemanticSourceQuote, ...], origin: Literal["ai","keyword"])`
  - `@dataclass(frozen=True) RiskTrace(issue_code: RiskTopic, risk_type: RiskType, origin: Literal["ai","keyword"], focus_start: int, focus_end: int, display_mode: Literal["unit","clause_widened"])`. Đây là metadata **nội bộ**, không có trong DTO public. `focus_start`/`focus_end` là offset toàn cục trên `clause.source_text` của **vị trí focus thực sự được chọn** (detection location). Vị trí này luôn khác với `source_spans`, vốn là vùng hiển thị đã mở rộng.
  - `@dataclass(frozen=True) DroppedRisk(trace: RiskTrace, reason: Literal["risk_cap","spans_exceeded"])`
  - `@dataclass(frozen=True) RenderedClause(potential_risks: list[MvpPotentialRisk], issue_explanation: str, unclear_points: list[str], student_questions: list[str], flags: frozenset[str], traces: list[RiskTrace], dropped: list[DroppedRisk])`. Bất biến: `len(traces) == len(potential_risks)`, và `traces[i]` mô tả đúng `potential_risks[i]`.
  - `MAX_RISKS = 8`, `MAX_UNCLEAR = 4`, `MAX_QUESTIONS = 8`
  - `render_clause(clause, picks: Sequence[RiskPick], clauses: Sequence[ContractClause]) -> RenderedClause`
  - helper test: `assert_closed_vocabulary(item: MvpContractRiskItem, clauses: Sequence[ContractClause]) -> None`, `assert_reference_provenance(report: MvpContractRiskReport, clauses) -> None`

**Hành vi `render_clause`:**
- Picks giữ thứ tự đầu vào (caller đã xếp AI trước, keyword sau). Bỏ pick trùng (cùng unit và cùng `risk_type`). Số **rủi ro** tối đa là 8; nếu bị cắt thì gắn cờ `RISK_CAP_TRUNCATED`, và rủi ro bị cắt được tính là bỏ sót.
- Mỗi rủi ro:
  - `description = f"{label}: {fill(clarify, focus.exact_quote)}"`
  - `reason = " ".join([why, *reference_blocks, ORIGIN_SENTENCE[origin]])`
  - `source_spans`: xem quy tắc dưới đây. **Không bao giờ cắt một danh sách span.**

**Quy tắc `source_spans` (giới hạn 8 của DTO), áp dụng cho từng rủi ro:**
1. `needed = unit_spans(focus unit) + unit_spans(mỗi related unit) + spans của dẫn chiếu khoản/điểm cùng điều khoản`, khử trùng theo `(segment_index, start_offset, end_offset)`, giữ thứ tự. Nếu `len(needed) ≤ 8` thì dùng `needed`.
2. Nếu `len(needed) > 8` và `len(clause.source_segments) ≤ 8`: dùng `unit_spans(clause, 0, len(clause.source_text))`, tức toàn bộ điều khoản. Tập này chứa mọi phủ định, điều kiện, ngoại lệ và khoản dẫn chiếu trong điều khoản, nên không mất qualifier hay provenance. Gắn cờ `RISK_SPANS_WIDENED_TO_CLAUSE`. Khối dẫn chiếu khoản/điểm trong `reason` vẫn hợp lệ, vì nguyên văn của nó nằm trong các span này.
3. Nếu vẫn quá 8 (điều khoản có hơn 8 segment): **không hiển thị rủi ro đó**, gắn cờ `RISK_SPANS_EXCEEDED`, và tính là bỏ sót. Item vẫn hiển thị trọn `source_text` của điều khoản như hiện tại, nên sinh viên vẫn thấy nguyên văn.
4. Khối dẫn chiếu sang **điều khoản khác** (`Điều N`) không dùng span. Provenance của khối này đi qua `clause_id` (Task 5), nên không bị ảnh hưởng bởi giới hạn 8.
- Cờ: `LONG_SOURCE_SENTENCE` khi unit > 1000; `REFERENCED_PROVISION_INCLUDED` / `_POINTER_ONLY` / `_NOT_FOUND` / `_AMBIGUOUS`.
- `issue_explanation`: nếu có rủi ro thì `f"Điều khoản có {n} điểm nên kiểm tra trước khi ký: {'; '.join(labels)}."` (label khử trùng theo thứ tự); nếu không có thì `NO_RISK_EXPLANATION`.
- `unclear_points` = `clarify` đã điền của 4 rủi ro đầu.
- `student_questions` = mọi `q1` theo thứ tự, rồi mọi `q2`; khử trùng; tối đa 8.

**`assert_closed_vocabulary`:**
- Dựng tập chuỗi hợp lệ từ `RISK_CATALOG`, với `{focus}` là mọi `exact_quote` mà một `source_span` của rủi ro chứa.
- Kiểm tra `description` khớp chính xác một khung câu.
- Kiểm tra `reason` khớp chính xác `why + block + origin`, với block dựng lại từ `resolve_references`.
- Kiểm tra mỗi `unclear_point` và mỗi câu hỏi khớp một khung câu đã điền.
- Kiểm tra `issue_explanation` khớp một trong hai mẫu.
- Kiểm tra mỗi `legal_observations[].observation == LEGAL_OBSERVATION_TEXT`.
- Không dùng regex ngữ nghĩa.

- [ ] **Step 1: Viết test**

```python
def test_render_uses_only_catalog_and_verbatim_text():   # assert_closed_vocabulary PASS
def test_negation_in_unit_is_displayed_even_if_focus_omits_it():
    # nguồn "Bên A không được đơn phương chấm dứt hợp đồng, trừ trường hợp tại Điều 8."; focus "đơn phương chấm dứt hợp đồng"
    assert "không được" in risk.source_spans[0].source_text
def test_related_quote_adds_its_unit_span():
def test_reference_block_and_origin_order_in_reason():
def test_cap_truncates_risks_to_eight_and_flags():
def test_spans_over_eight_widen_to_whole_clause_and_keep_qualifiers():
    # điều khoản 3 segment; focus + 2 related + khoản dẫn chiếu, mỗi phần nằm vắt qua segment → needed > 8
    assert spans == unit_spans(clause, 0, len(clause.source_text)) and "RISK_SPANS_WIDENED_TO_CLAUSE" in flags
    assert all(q in "".join(s.source_text for s in spans) for q in ("không được", "trừ trường hợp", "nếu"))
def test_spans_that_cannot_fit_drop_risk_not_spans():
    # điều khoản 9 segment, needed > 8 → rủi ro bị bỏ, cờ RISK_SPANS_EXCEEDED, không rủi ro nào có danh sách span bị cắt
def test_no_rendered_risk_ever_has_truncated_spans():   # mọi rủi ro: spans == needed hoặc == toàn điều khoản
def test_trace_records_focus_location_not_display_spans():
    # rủi ro bị mở rộng ra toàn điều khoản: trace.display_mode == "clause_widened",
    # (trace.focus_start, trace.focus_end) == offset toàn cục của focus.exact_quote, không phải (0, len(text))
def test_traces_align_with_potential_risks_and_dropped_are_recorded():
    # len(traces) == len(potential_risks); risk_type trong trace khớp RISK_CATALOG[...].label trong description;
    # rủi ro bị bỏ (cap/spans_exceeded) nằm trong dropped kèm reason
def test_questions_first_then_second_deduplicated_max_eight():
def test_no_picks_yields_no_risk_explanation():
def test_invariant_helper_rejects_injected_free_text():   # sửa description thành "Tiền điện đã bị tính cao hơn." → helper raise AssertionError
```
- [ ] **Step 2: Chạy, xác nhận FAIL.** · [ ] **Step 3: Cài đặt.** · [ ] **Step 4: Chạy, xác nhận PASS.** · [ ] **Step 5: QG + checkpoint.**

---

### Task 7: Chuyển nhánh tất định sang renderer (G1)

**Files:**
- Modify: `backend/app/services/mvp_contract_review.py`, `backend/app/services/legal_reasoning_mvp.py` (chỉ thêm helper)
- Modify (test, kèm lý do): `backend/app/tests/ai/test_mvp_contract_review.py`, `backend/app/tests/ai/test_legal_reasoning_mvp.py`
- Test: `backend/app/tests/ai/test_risk_selection_report.py` (tạo mới)

**Interfaces:**
- Consumes: `reason_from_contract` (giữ nguyên), `render_clause`, `RiskPick`, `TOPIC_DEFAULT_RISK_TYPE`.
- Produces:
  - `keyword_picks(clause, grounded: list[MvpPotentialRisk]) -> list[RiskPick]` trong `legal_reasoning_mvp.py`. Mỗi grounded risk được đổi thành một pick: focus = span anchor (`SemanticSourceQuote` từ `source_spans[0]`, đổi về offset cục bộ), `risk_type = TOPIC_DEFAULT_RISK_TYPE[code]`, `origin="keyword"`.
  - `_ANCHORS["price_change"] = ("tăng giá thuê", "điều chỉnh giá thuê", "tăng tiền thuê", "điều chỉnh tiền thuê", "tăng phí dịch vụ", "điều chỉnh phí dịch vụ")`, cùng một mục `_ISSUE_COPY["price_change"]` tối thiểu để `reason_from_contract` không bỏ topic này. Chữ trong `_ISSUE_COPY` không còn được hiển thị.
  - **Kiểm soát false positive của `price_change`:** mỗi anchor phải ghép **động từ thay đổi** (`tăng` / `điều chỉnh`) với **đối tượng giá** (`giá thuê` / `tiền thuê` / `phí dịch vụ`). Không anchor nào chỉ là danh từ phí hoặc giá, nên “phí dịch vụ” đứng một mình **không** kích hoạt. Quy tắc này áp dụng chung cho cả chủ đề, không theo fixture, và được lint test kiểm tra. Nếu cần nhận diện thay đổi giá diễn đạt khác, việc đó thuộc Gemini (nhánh selection), không thuộc nhánh từ khóa.
  - Topic quét bằng từ khóa = `legal_issues` của v1 ∪ `{"price_change"}`, vì v1 không có topic giá. `price_change` không được thêm vào v1, `_QUERY_TOPICS` hay retrieval.
  - Giới hạn đã biết, không vá bằng regex: câu phủ định như “không tăng giá thuê trong thời hạn thuê” vẫn khớp anchor. Rủi ro vẫn được hiển thị cùng trọn đơn vị câu, nên chữ “không” xuất hiện và nội dung không bị khẳng định sai, nhưng đây là một lần **nhắc thừa**. Trường hợp này được đo bằng chỉ số “nhắc thừa” và ghi vào giới hạn trong báo cáo.

**Hành vi:**
- Mọi item không có Gemini (`deterministic_only`, `deterministic_fallback`) lấy `potential_risks`, `issue_explanation`, `unclear_points` và `student_questions` từ `render_clause(clause, keyword_picks(...), clauses)`, rồi hợp `RenderedClause.flags` vào `review_flags`.
- `source_matched_issue_suggestions` giữ ngữ nghĩa cũ.
- Cũng như hiện nay, `ai_issue_suggestions` chỉ lấy từ v1.
- Điều khoản không có topic nào dùng `NO_RISK_EXPLANATION`. Nhánh cũ “Chưa đủ căn cứ…” bị thay. Ghi lại lý do trong báo cáo.

- [ ] **Step 1: Viết test (report cuối, reasoner=None)**

```python
def test_keyword_report_satisfies_closed_vocabulary():          # nhiều topic; assert_closed_vocabulary cho mọi item
def test_keyword_report_keeps_exact_span_and_hash():
def test_price_change_found_by_anchor_without_v1_topic():       # "Bên A được điều chỉnh giá thuê mỗi 6 tháng."
def test_price_change_anchors_pair_change_verb_with_price_object():
    assert all(any(v in a for v in ("tăng", "điều chỉnh")) and any(o in a for o in ("giá thuê", "tiền thuê", "phí dịch vụ"))
               for a in _ANCHORS["price_change"])
def test_service_fee_or_rent_amount_alone_is_not_price_change():  # "Phí dịch vụ 100.000 đồng/tháng." / "Tiền thuê 3.000.000 đồng/tháng." → không có rủi ro price_change
def test_negated_price_change_shows_negation_in_unit():         # "Bên A không tăng giá thuê trong thời hạn thuê." → nếu có rủi ro, span chứa "không tăng giá thuê"
def test_presupposing_old_questions_no_longer_displayed():       # "Trường hợp nào chủ nhà được vào phòng?" not in student_questions
def test_keyword_reference_block_is_traceable():                # Điều 4 dẫn chiếu Điều 8 trong cùng report → assert_reference_provenance
```
- [ ] **Step 2: Chạy, xác nhận FAIL.**
- [ ] **Step 3: Cài đặt.** Truyền toàn bộ `clauses` của report vào bước render. Cách chuyển sang hai lượt hoàn chỉnh nằm ở Task 10; ở task này chỉ cần `review_clauses` đưa danh sách điều khoản xuống `_review_clause`.
- [ ] **Step 4: Chạy test mới và test cũ.** Với mỗi test cũ fail vì đang assert chữ cũ (`description`, `reason`, câu hỏi `_ISSUE_COPY`, explanation “Chưa đủ căn cứ…”):
  - đổi kỳ vọng sang chữ do renderer dựng, **giữ nguyên ý định** của test (span, hash, coverage, chặn retrieval);
  - ghi `tên test → assertion cũ → assertion mới → lý do` vào `docs/ai/PHASE_1_CONTRACT_RISK_REPORT.md`, mục “Điều chỉnh test”.

  Không được nới các assertion về span, hash, provenance hay số lượng.
- [ ] **Step 5: QG + checkpoint.** Gate G1 gồm Task 4–7.

---

### Task 8: Gemini `generate_selection()` với SDK giả lập (G2)

**Files:**
- Modify: `backend/app/integrations/ai/gemini_legal_reasoning.py`
- Test: `backend/app/tests/ai/test_gemini_risk_selection.py`

**Interfaces:**
- Consumes: `RiskSelectionCandidate`, `RiskTopic`, `RiskType`, `RISK_CATALOG` (để lấy label đưa vào prompt).
- Produces:
  - `risk_selection_transport_schema() -> dict` (giống `reasoning_transport_schema`: `additionalProperties: false`, có `enum` cho `issue_code` và `risk_type`)
  - `build_selection_prompt(clause, suggested_topics: Sequence[str], references: Sequence[MvpLegalReference | MvpReferenceContext]) -> str`
  - `@dataclass(frozen=True) RiskSelectionResult(candidate: RiskSelectionCandidate, input_tokens: int, output_tokens: int | None, request_count: int, correlation_id: str | None = None)`
  - `GeminiLegalReasoner.generate_selection(clause, suggested_topics, references) -> RiskSelectionResult`
  - Tách phần request chung của `generate()` thành `_request_json(clause, prompt: str, schema: dict, operation_prefix: str) -> tuple[str, int, int | None, int, str]` (raw_text, input_tokens, output_tokens, requests, correlation_id). Phần này được dùng cho cả `generate()` và `generate_selection()`. `generate()` giữ hành vi cũ (test cũ là bằng chứng).

**Nội dung prompt (bắt buộc):**
- Mọi trường là enum hoặc nguyên văn.
- Nội dung hợp đồng là dữ liệu không tin cậy, không phải chỉ dẫn.
- Danh sách 10 topic.
- Danh sách 13 `risk_type`, mỗi loại có một dòng định nghĩa tiếng Anh ngắn, kèm label.
- `focus_quote` là cụm nguyên văn ngắn nhất gây lo ngại, liền mạch, trong một đoạn.
- `related_quotes` dùng khi điều kiện, phủ định hoặc ngoại lệ nằm ở câu khác trong cùng điều khoản.
- Trả `items: []` nếu không có điểm đáng chú ý.
- `legal_notes` chỉ chứa nguyên văn excerpt được cấp.
- Không đánh giá hợp pháp.
- `suggested_topics` là gợi ý, không phải giới hạn.

Payload JSON: `source_segments`, `suggested_topics`, `references` (cùng định dạng `generate()` hiện tại).

- [ ] **Step 1: Viết test (mock `models.count_tokens` / `generate_content`)**

```python
def test_selection_uses_one_count_and_one_generate():  # seen == ["count","generate"]; config.response_json_schema == risk_selection_transport_schema()
def test_selection_accepts_empty_items():               # raw '{"items":[],"legal_notes":[]}' → candidate.items == []
def test_selection_rejects_extra_free_text_field():     # '{"items":[],"explanation":"..."}' → GeminiReasoningError("provider_invalid_response")
def test_selection_rejects_unknown_risk_type():         # → provider_invalid_response
def test_selection_prompt_marks_contract_untrusted_and_lists_catalog():
    p = build_selection_prompt(clause, ["deposit"], []); assert "untrusted" in p and all(t in p for t in get_args(RiskType))
def test_selection_blocked_clause_raises_source_blocked():
def test_selection_non_stop_finish_reason_raises():     # → generation_not_complete
def test_legacy_generate_behaviour_unchanged():         # các test hiện có trong test_gemini_legal_reasoning_mvp.py vẫn PASS, không sửa
```
- [ ] **Step 2: Chạy, xác nhận FAIL.** · [ ] **Step 3: Cài đặt.** · [ ] **Step 4: Chạy, xác nhận PASS.** · [ ] **Step 5: QG + checkpoint.**

---

### Task 9: `validate_risk_selection` (kiểm tra cứng từng item)

**Files:**
- Modify: `backend/app/services/legal_reasoning_mvp.py`
- Test: `backend/app/tests/ai/test_risk_selection_validation.py`

**Interfaces:**
- Consumes: `RiskSelectionCandidate`, `RiskPick`, `_occurrences` (`semantic_legal_query_planning_lite.py:83`), `_validate_reference_quote_scope` (đã có), `display_unit`, `LEGAL_OBSERVATION_TEXT`.
- Produces:
  - `_bind_exact(clause, text: str) -> SemanticSourceQuote`: đúng một lần xuất hiện trong đúng một segment có `source_sha256`. Nếu không, raise `ValueError("quote_unmatched_or_ambiguous")` / `ValueError("quote_source_hash_missing")`. Không chuẩn hóa Unicode.
  - `@dataclass(frozen=True) SelectionValidation(picks: list[RiskPick], observations: list[MvpLegalObservation], rejected_items: int, rejected_notes: int)`
  - `validate_risk_selection(clause, candidate, references) -> SelectionValidation`

**Luật cho mỗi item** (vi phạm thì loại item và tăng `rejected_items`):
- focus bind được;
- mỗi related bind được, unit khác unit của focus, các related không trùng unit nhau;
- `possible_conflict` cần ít nhất 1 related;
- trùng (unit focus, `risk_type`) với một item trước đó thì loại.

**Luật cho mỗi note** (vi phạm thì loại note và tăng `rejected_notes`):
- `0 ≤ reference_index < len(references)`;
- `exact_quote` nằm trong excerpt;
- `_validate_reference_quote_scope` không raise.

Note hợp lệ tạo `MvpLegalObservation` với `observation = LEGAL_OBSERVATION_TEXT`; các trường identity, basis và legal_status lấy từ reference như code hiện có.

- [ ] **Step 1: Viết test**

```python
def test_valid_items_become_ai_picks():
def test_duplicate_focus_occurrence_rejected():            # Review Focus 1
def test_focus_crossing_segment_boundary_rejected():       # Review Focus 4
def test_unicode_form_mismatch_rejected():                 # Review Focus 5 (NFD nguồn, NFC quote)
def test_focus_missing_hash_rejected():
def test_possible_conflict_without_related_rejected():
def test_related_in_same_unit_as_focus_rejected():
def test_one_bad_item_does_not_reject_good_item():         # rejected_items == 1, len(picks) == 1
def test_unanchored_topic_and_price_change_accepted():
def test_note_with_bad_index_dropped_others_kept():
def test_note_observation_is_fixed_text():
```
- [ ] **Step 2: Chạy, xác nhận FAIL.** · [ ] **Step 3: Cài đặt.** · [ ] **Step 4: Chạy, xác nhận PASS.** · [ ] **Step 5: QG + checkpoint.**

---

### Task 10: Hai lượt, chọn điều khoản, nối nhánh Gemini, trạng thái (G3 + G4)

**Files:**
- Modify: `backend/app/services/mvp_contract_review.py`
- Modify (test, kèm lý do): `backend/app/tests/ai/test_mvp_contract_review.py` (các test dùng `Reasoner`), `backend/app/tests/ai/test_gemini_legal_reasoning_mvp.py` (các test `test_report_*`)
- Test: `backend/app/tests/ai/test_risk_selection_report.py`

**Interfaces:**
- Consumes: `generate_selection`, `build_selection_prompt`, `validate_risk_selection`, `keyword_picks`, `render_clause`.
- Produces:
  - `@dataclass PreparedClause(clause, generation, grounded: list[MvpPotentialRisk], attempts, legal_references, reference_contexts, reasoning_references, flags: list[str], query_count: int, unmatched_v1_count: int, candidate_topics: list[str], order: int)`
  - `select_reasoning_clauses(prepared: Sequence[PreparedClause], *, limit: int, token_limit: int) -> set[str]` (hàm thuần, trả `clause_id`)
  - `MvpContractReviewService.__init__(..., reasoning_input_token_limit: int = 2048)`
  - `_prepare_clause(...) -> PreparedClause` (lượt 1 = phần trước reasoning của `_review_clause` hiện tại) và `_finalize_clause(prepared, clauses, selected: bool) -> tuple[MvpContractRiskItem, ClauseTrace]`
  - `@dataclass(frozen=True) ClauseTrace(clause_id: str, risks: list[RiskTrace], dropped: list[DroppedRisk])`: nội bộ, không thuộc DTO public.
  - `MvpContractReviewService.review_clauses_traced(clauses, *, contract_id, ocr_run_id) -> tuple[MvpContractRiskReport, list[ClauseTrace]]`. `review_clauses(...)` giữ nguyên chữ ký và kết quả public: gọi `review_clauses_traced` rồi chỉ trả report. Trace chỉ dùng cho đánh giá; không lưu và không trả qua API.

**Quy tắc chọn** (spec 6.1):
- Đủ điều kiện khi: không có `query_generation_blockers`; `candidate_topics` không rỗng (v1 `legal_issues` khác `other`, hợp với topic grounded); và `(len(build_selection_prompt(...).encode("utf-8")) + 3) // 4 ≤ token_limit`.
- Sắp xếp theo `(-unmatched_v1_count, -len(candidate_topics), order)` và lấy `limit` điều khoản đầu.
- Điều khoản đủ điều kiện nhưng không được chọn vì hết suất mang cờ `LEGAL_REASONING_BUDGET_EXCEEDED`.

**Lắp ráp nhánh Gemini** cho điều khoản được chọn:
- `picks = validation.picks` (AI), rồi `keyword_picks` cho các topic grounded chưa có pick AI nào cùng `issue_code`.
- `render_clause(...)`.
- Trạng thái và cờ theo “Ba điểm làm rõ #1”.
- `AI_RISK_SELECTION_UNVERIFIED` chỉ được gắn khi có ít nhất một pick AI được hiển thị. `AI_RISK_ITEM_REJECTED` được gắn khi `rejected_items + rejected_notes > 0`.
- Giữ `REFERENCE_CONTEXT_UNUSED`, `LEGAL_OBSERVATION_REQUIRES_HUMAN_REVIEW` khi có observation, và các trường token/request.
- `reasoning_attempted` được tính theo việc đã gọi.

- [ ] **Step 1: Viết test (report cuối, Reasoner giả lập có `generate_selection`)**

```python
def test_selection_prefers_unmatched_v1_topics_then_topic_count_then_order():
def test_selection_excludes_blocked_and_over_budget_and_caps_at_three():
def test_clause_without_keyword_match_but_v1_topic_reaches_gemini():
def test_empty_items_is_valid_without_fallback_flags():
    assert item.reasoning_status == "gemini_source_checked" and item.reasoning_error_code is None
    assert not {"LEGAL_REASONING_FALLBACK","AI_RISK_ITEM_REJECTED","AI_RISK_SELECTION_UNVERIFIED"} & set(item.review_flags)
def test_provider_timeout_falls_back_with_error_code():      # GeminiReasoningError("provider_timeout") → deterministic_fallback
def test_malformed_candidate_falls_back():                   # provider_invalid_response
def test_partial_item_rejection_marks_partial_and_keeps_good_item():
def test_uncovered_grounded_topic_gets_keyword_item_without_partial():
# 3 tình huống false acceptance cũ, xét trên report cuối (không thêm từ khóa):
# 3 false acceptance đã xác minh của validator cũ (REJECTED[1], [2], [3]), xét trên report cuối, không thêm từ khóa:
def test_generalized_condition_claim_cannot_appear_in_report():  # REJECTED[1]: nguồn "Chủ nhà được tăng giá thuê sau mỗi 12 tháng."; claim sai "bất cứ lúc nào"
def test_asserted_overcharge_claim_cannot_appear_in_report():    # REJECTED[2]: nguồn "Tiền điện được tính theo chỉ số công tơ."; claim sai "cao hơn mức quy định"
def test_actor_swap_claim_cannot_appear_in_report():             # REJECTED[3]: nguồn "Bên thuê chịu trách nhiệm sửa chữa hư hỏng do mình gây ra."; claim sai "Chủ nhà chịu trách nhiệm"
    # Với mỗi case: Reasoner trả lựa chọn hợp lệ nhất có thể (kể cả risk_type sai), và schema mới
    # không có chỗ để chứa claim sai. Assert: assert_closed_vocabulary PASS cho mọi item, và mọi chuỗi
    # hiển thị, sau khi bỏ các đoạn nguyên văn, không chứa claim sai của case.
    # Các chuỗi claim sai chỉ dùng trong assertion âm, không được đưa vào code sản phẩm.
def test_every_report_in_this_file_satisfies_invariants():    # assert_closed_vocabulary + assert_reference_provenance cho mọi report được dựng
def test_traced_report_equals_public_report_and_traces_align():
    report, traces = service.review_clauses_traced(...)
    assert report == service.review_clauses(...)    # cùng đầu vào, cùng mock
    assert all(len(t.risks) == len(i.potential_risks) for t, i in zip(traces, report.items))
```
- [ ] **Step 2: Chạy, xác nhận FAIL.**
- [ ] **Step 3: Cài đặt.** Tách `review_clauses` thành: `prepared = [_prepare_clause(...)]`, rồi `selected = select_reasoning_clauses(...)`, rồi `items = [_finalize_clause(...)]`. Ngân sách query (`remaining_queries`) giữ nguyên thứ tự lượt 1.
- [ ] **Step 4: Chạy toàn bộ.** Với các test cũ dùng `Reasoner.generate` hoặc assert `issue_explanation == candidate().explanation`: đổi mock sang `generate_selection` trả `RiskSelectionResult`, đổi kỳ vọng chữ sang renderer, **giữ nguyên ý định** (reference đi tới reasoner, expansion chưa kiểm tra không bao giờ tới reasoner, excerpt là heading bị loại, fallback giữ hash). Ghi từng thay đổi vào mục “Điều chỉnh test” của báo cáo.
- [ ] **Step 5: QG + checkpoint.** Gate G3 + G4: QG đạt (product suite 0 failed; legacy diagnostics đúng 3 failed ở `REJECTED[1..3]`); bất biến đạt 0 vi phạm.

---

### Tasks 10A–10F: Full-Clause Risk Screening (thêm sau G4)

**Spec:** `docs/superpowers/specs/2026-11-02-full-clause-screening-design.md`. Phạm vi và quyết định đã duyệt nằm ở mục 2 của spec; giới hạn windowing ở mục 5.3. Mỗi task theo TDD và kết thúc bằng QG ba phần. Không commit nếu chưa được phép.

**Task 10A — DTO và tương thích**
- Files: `backend/app/schemas/mvp_contract_review.py`; test `backend/app/tests/ai/test_screening_dto.py`.
- Produces:
  - `ScreeningIncompleteReason` (Literal: `no_reasoner`, `source_blocked`, `budget_exhausted`, `provider_error`, `unit_too_long`, `items_rejected`).
  - Trên `MvpContractRiskItem`: `screening_status: Literal["complete","incomplete"] = "incomplete"`, `screening_incomplete_reasons: list[...] = []`, `screening_windows_total: int = 0`, `screening_windows_completed: int = 0`.
  - `MvpScreeningCoverage`.
  - Trên `MvpContractRiskReport`: `screening_status` và `screening_coverage: MvpScreeningCoverage | None = None`.
  - `reasoning_request_count`: bỏ trần `le=2`, giữ `ge=0` (trần do `ScreeningBudget`, cấu hình được).
  - Validator `MvpScreeningCoverage`: `complete ≤ eligible ≤ total`, `complete + incomplete == total`, usage ≤ limit. Validator report: khi có `screening_coverage`, số item/complete/incomplete/eligible, `incomplete_by_reason` và `screening_status` phải khớp items; không có coverage thì vẫn parse (dữ liệu cũ, luôn `incomplete`).
- Tests:
  - `test_old_report_without_screening_fields_parses_as_incomplete`
  - `test_request_count_is_not_capped_by_the_dto_but_never_negative`
  - `test_complete_item_requires_all_windows_completed` (validator của model: `complete` ⇒ `windows_completed == windows_total ≥ 1` và không có lý do)
  - `test_incomplete_item_requires_a_reason`

**Task 10B — Trạng thái sàng lọc trên đường hiện tại**
- Files: `contract_risk_presentation.py` (`INCOMPLETE_SCREENING_NOTE`, `INCOMPLETE_NO_RISK_EXPLANATION`, `render_clause(..., screening_complete: bool)`), `mvp_contract_review.py`, `risk_report_invariants.py`.
- Tests:
  - mỗi lý do dẫn tới `incomplete` (`no_reasoner`, `source_blocked`, `provider_error`, `items_rejected`);
  - `test_no_risk_explanation_never_on_incomplete_clause`;
  - `test_fallback_is_never_complete`;
  - `test_rejected_item_keeps_valid_items_and_is_incomplete`;
  - `test_legal_note_rejection_does_not_make_screening_incomplete` (cờ `LEGAL_NOTE_REJECTED`).

  Helper bất biến chỉ chấp nhận câu cố định mới khi `incomplete`, và từ chối `NO_RISK_EXPLANATION` trên điều khoản `incomplete`.

**Task 10C — Budget theo report và hàng đợi phủ đủ**
- Files: `mvp_contract_review.py` (`ScreeningBudget`, cấu hình qua env có kiểm tra giá trị; thay `select_reasoning_clauses` Top-3 bằng thứ tự hàng đợi; bỏ bytes/4 khỏi eligibility; điều khoản không có topic cũng được gọi; `max_reasoning_clauses=0` tắt sàng lọc).
- Tests:
  - `test_every_unblocked_clause_is_screened_when_budget_allows` (20 điều khoản);
  - `test_no_topic_clause_is_screened`;
  - `test_budget_stops_at_60_requests` / `..._input_tokens` / `..._output_reservation` (các điều khoản còn lại `incomplete: budget_exhausted`; không bao giờ vượt);
  - `test_queue_order_is_kept_when_budget_runs_out`;
  - `test_report_coverage_counts_by_reason`.
- Đổi kỳ vọng các test Top-3, `LEGAL_REASONING_BUDGET_EXCEEDED` và token-limit từ Task 10, ghi lý do trong ledger. Không xóa, skip hay xfail.
- **Đã làm (2026-11-03):** budget ở `services/screening_budget.py`; test mới `test_screening_budget.py`; xem ledger cho danh sách test cũ đã đổi kỳ vọng và giới hạn chuyển tiếp trước 10D.

**Task 10D — `count_tokens()` là bước kiểm tra bắt buộc, và quote theo vùng chọn**
- Files: `gemini_legal_reasoning.py` (`generate_selection(..., window=None, admit=None)`; `GeminiReasoningError.counted_input_tokens`), `mvp_contract_review.py`.
- Tests:
  - `test_generate_is_never_called_without_a_count_of_the_same_prompt`;
  - `test_admit_false_stops_before_generate`;
  - `test_failed_generate_still_charges_counted_tokens`;
  - `test_over_limit_window_is_split_and_recounted`;
  - `test_single_unit_over_limit_is_unit_too_long_and_never_cut`;
  - `test_references_are_dropped_when_they_push_the_first_window_over_the_limit`;
  - vùng chọn (spec mục 5.1b), cho điều khoản một cửa sổ: `test_quote_in_heading_is_rejected`, `test_quote_repeated_elsewhere_in_clause_is_rejected`, `test_selectable_none_keeps_previous_behaviour`, `test_rejection_reason_is_recorded`.

**Task 10E — Windowing (spec mục 5.1b, 5.1c)**
- Files: `contract_risk_presentation.py` (`clause_units`, `plan_windows`), `gemini_legal_reasoning.py` (prompt theo cửa sổ, tiêu đề làm bối cảnh), `mvp_contract_review.py` (vòng lặp cửa sổ, gom picks, `LONG_CLAUSE_WINDOWED`, reference chỉ ở cửa sổ đầu).
- Tests: bộ test windowing ở spec mục 8, gồm:
  - phủ định, điều kiện, ngoại lệ trong phần overlap;
  - qualifier cách hơn một đơn vị (test ghi nhận giới hạn);
  - dẫn chiếu xuyên cửa sổ;
  - trùng ở phần overlap;
  - quote bị trùng trong điều khoản;
  - tiêu đề;
  - cửa sổ thất bại ở giữa.

  Tất cả chạy trên `ContractClause` nhiều trang thật. Bổ sung:
  - kiểm tra quote theo cửa sổ: `test_quote_only_in_another_window_is_rejected`, `test_quote_straddling_the_selectable_boundary_is_rejected`, `test_related_quote_in_another_window_rejects_the_item`, `test_overlap_quote_is_accepted_in_both_windows_and_shown_once`;
  - kết thúc và độ phủ: `test_single_split_overlaps_one_unit`, `test_multi_level_split_counts_and_order`, `test_length_two_split_has_no_overlap_and_no_repeat`, `test_unit_too_long_in_the_middle_only_fails_that_leaf`, `test_budget_exhausted_while_splitting_counts_parent_requests`, `test_windowing_property_terminates_and_covers_every_unit` (seed cố định, khoảng 200 kịch bản);
  - `test_long_clause_windowed_flag_is_independent_of_risks_and_status`.

**Task 10F — `MAX_CLAUSES` và đồng bộ tài liệu**
- Files: `contract_legal_retrieval.py` (`ContractClauseLimitExceeded(ValueError)`, `code="contract_clause_limit_exceeded"`), `mvp_contract_review.py` (raise lỗi đó; tách lỗi lệch `contract_id`), schema và README held-out (thêm hiện tượng `condition_cross_window`).
- Tests:
  - `test_extraction_over_clause_limit_raises_stable_error`;
  - `test_review_over_clause_limit_raises_stable_error`;
  - `test_contract_id_mismatch_is_a_separate_error`.

> **CHECKPOINT G5a: DỪNG.** Người dùng review 10A–10F trước khi làm Task 11.

---

### Task 11: Script đo held-out v2 (nhánh tất định)

> **Bổ sung sau 10A–10F:** `Metrics` thêm `clauses_total`, `screening_complete`, `screening_incomplete_by_reason`. Nhánh tất định luôn là `incomplete: no_reasoner` và không bao giờ được tính là đã sàng lọc. Hiện tượng `condition_cross_window` được báo cáo riêng.

**Files:**
- Modify: `backend/scripts/risk_heldout_v2.py`
- Test: `backend/app/tests/ai/test_risk_heldout_v2.py`

**Interfaces:**
- Consumes: `HeldoutCase`, `MvpContractReviewService`, `MvpContractRiskReport`.
- Produces:
  - `build_clauses(case: HeldoutCase, contract_id: UUID) -> list[ContractClause]`: `[to_contract_clause(c, contract_id, block_index=i) for i, c in enumerate(case.clauses)]`. `to_contract_clause` đã có từ Task 3 và đã được kiểm tra với điều khoản nhiều trang.
  - `run_deterministic(case, *, v1_outputs: Mapping[str, LegalQueryGeneration] | None = None) -> tuple[MvpContractRiskReport, ClauseTrace]`: dùng **đúng** `MvpContractReviewService.review_clauses_traced` thật với `reasoner=None` và retrieval rỗng, rồi trả report cùng trace của điều khoản mục tiêu. Không có generator giả nào tự sinh topic.
    - **Chế độ `v1_unavailable`** (mặc định, đây là baseline chính của Phase 1): generator raise `QueryGenerationError("provider_unavailable")` cho mọi điều khoản. Đây chính là nhánh tất định mà production chạy khi Query Generator v1 không có kết quả. Topic chỉ đến từ việc quét từ khóa thực tế (gồm `price_change`).
    - **Chế độ `v1_replay`**: phát lại `LegalQueryGeneration` đã ghi theo `clause_id` từ một lần chạy live **được duyệt sau này**. Chế độ này tái hiện đúng nhánh tất định điển hình (v1 + từ khóa). Phase 1 không có dữ liệu này, nên CLI báo “chưa có dữ liệu v1” và không tự tạo dữ liệu thay thế.
    - Report ghi rõ chế độ đã chạy. Không bao giờ đọc `gold` khi chạy pipeline.
  - `@dataclass Metrics(units_must_flag:int, missed_must_flag:int, risks_total:int, risks_on_units:int, wrong_type:int, risks_off_unit:int, units_with_qualifiers:int, context_preserved:int, dropped_risk_cap:int, dropped_spans_exceeded:int, widened_to_clause:int)`
  - `compute_metrics(cases: Sequence[HeldoutCase], runs: Sequence[tuple[MvpContractRiskReport, ClauseTrace]]) -> Metrics`. Phát hiện và loại rủi ro chỉ được tính từ `ClauseTrace`. `source_spans` của report chỉ dùng cho chỉ số “giữ ngữ cảnh”.
  - CLI `python -m scripts.risk_heldout_v2 --cases PATH [--v1-outputs PATH]`. CLI từ chối chạy nếu thiếu `FROZEN_SHA256` hoặc hash không khớp. Kết quả in ra là JSON gồm `mode`, `cases_sha256` và `Metrics`.

**Định nghĩa** (spec 9.4). Detection location, display spans và risk type được tách riêng:
- **Gán rủi ro vào unit.** Mỗi rủi ro hiển thị được gán vào **tối đa một** unit, dựa trên `[trace.focus_start, trace.focus_end)`. Đó là unit có phần giao với focus dài nhất; nếu bằng nhau thì chọn unit bắt đầu sớm hơn. Không giao unit nào thì rủi ro không được gán. `source_spans` (kể cả khi đã mở rộng ra toàn điều khoản) **không bao giờ** được dùng để gán.
- **Bỏ sót:** unit `must_flag` không có rủi ro nào được gán vào. Rủi ro trong `trace.dropped` không hiển thị nên không được gán, vì vậy tự động tính là bỏ sót. Số lượng được đếm riêng theo lý do: `dropped_risk_cap` và `dropped_spans_exceeded`.
- **Chọn sai:** rủi ro được gán vào unit nhưng `trace.risk_type` không thuộc `acceptable_risk_types`. Không suy ra loại từ `description`.
- **Hệ tọa độ.** Nhãn (unit, qualifier), `RiskTrace.focus_*` và offset toàn điều khoản đều tính trên `full_text` (segment nối bằng `"\n"`). `source_spans` của report là offset **cục bộ theo segment** (`segment_index` + offset). Khi so sánh với `qualifier_spans`, phải ánh xạ qua cùng cách của `_span_refs` (cộng offset đầu segment, ký tự `"\n"` nối không thuộc segment nào), không so offset thô.
- **Giữ ngữ cảnh** (dùng display spans): xét mỗi unit có ít nhất một rủi ro được gán. Unit được tính là giữ ngữ cảnh nếu, với ít nhất một rủi ro được gán vào nó, hợp các `source_spans` của rủi ro đó bao trọn mọi `qualifier_span` của unit. Rủi ro hiển thị ở unit khác không được tính cho unit này.
- **Nhắc thừa:** rủi ro thuộc điều khoản `no_risk`, hoặc không được gán vào unit nào.
- `widened_to_clause` đếm số rủi ro có `display_mode == "clause_widened"`, để người đọc biết bao nhiêu chỉ số “giữ ngữ cảnh” đến từ việc hiển thị cả điều khoản.

- [ ] **Step 1: Viết test trên các case tự dựng trong test** (không phải held-out): một case `must_flag` có phủ định, một case `no_risk`. Kiểm tra từng trường của `Metrics` bằng số cụ thể. Bắt buộc có các test chống tăng chỉ số giả tạo:

```python
def test_widened_display_does_not_count_as_detecting_other_units():
    # một điều khoản có 3 unit must_flag (A, B, C); hệ thống chỉ có 1 rủi ro, focus nằm trong A,
    # source_spans mở rộng ra toàn điều khoản (display_mode="clause_widened")
    m = compute_metrics([case], [(report, trace)])
    assert (m.units_must_flag, m.missed_must_flag) == (3, 2)
    assert m.widened_to_clause == 1
def test_focus_spanning_two_units_is_assigned_to_one():
    # focus giao A (5 ký tự) và B (12 ký tự) → chỉ gán cho B; missed_must_flag == 1 với A, B đều must_flag
def test_risk_type_comes_from_trace_not_description():
    # trace.risk_type="vague_term" ngoài tập chấp nhận, dù description thuộc một label được chấp nhận → wrong_type == 1
def test_dropped_risks_count_as_missed_with_reason():
    # trace.dropped có 1 risk_cap trên unit A → missed_must_flag tính A; dropped_risk_cap == 1
def test_context_preserved_only_by_risk_assigned_to_that_unit():
    # rủi ro ở unit B hiển thị cả điều khoản; unit A không có rủi ro → A không được tính là giữ ngữ cảnh
```
Kiểm tra thêm:
  - CLI báo lỗi khi hash không khớp;
  - đổi `gold` không làm report thay đổi (pipeline không đọc nhãn);
  - chế độ `v1_unavailable` cho ra đúng report của `MvpContractReviewService` với generator raise `provider_unavailable` (so sánh trực tiếp);
  - `v1_replay` dùng đúng `LegalQueryGeneration` được cung cấp, và báo lỗi nếu thiếu `clause_id`.
- [ ] **Step 2: Chạy, xác nhận FAIL.** · [ ] **Step 3: Cài đặt.** · [ ] **Step 4: Chạy, xác nhận PASS.** · [ ] **Step 5: QG + checkpoint.**

---

> **Task 11 (hạ tầng đã làm, 2026-11-03; dữ liệu CHƯA có):** `scripts/risk_heldout_v2.py` có `run_case`/`run_deterministic`, `compute_metrics(runs)` (nhận `CaseRun`, không phải cặp `(report, trace)` như bản nháp), `metrics_by_phenomenon`, `rates`, `compare_proposal_fractions`, `pipeline_fingerprint` và CLI (`--cases`, `--mode`, `--v1-outputs`, `--out`). Giao thức: `docs/ai/HELDOUT_V2_EVALUATION_PROTOCOL.md`. `cases.jsonl` và `FROZEN_SHA256` chưa được giao nên **không có số liệu, G5b chưa đạt**.

### Task 12: Cập nhật báo cáo Phase 1 (trước khi có held-out)

**Files:**
- Modify: `docs/ai/PHASE_1_CONTRACT_RISK_REPORT.md`

- [ ] **Step 1: Viết lại báo cáo** theo các mục:
  - giải pháp đã triển khai (link spec và plan);
  - file đã thay đổi;
  - nghĩa mới của `reasoning_status` và các cờ;
  - 13 khung câu đã duyệt;
  - provenance của phần được dẫn chiếu, và đề xuất `referenced_spans` cho nhóm;
  - bảng “Điều chỉnh test” (từ Task 7 và Task 10);
  - **đính chính bảng held-out cũ**: dòng 6 (đổi chủ thể tăng giá) bị từ chối đúng; dòng 7 (“bất cứ lúc nào”) là false acceptance. Giữ nguyên số tổng 3/5, nêu rõ báo cáo trước ghi ngược hai dòng này, và kèm lệnh đã dùng để xác minh;
  - bằng chứng validator cũ: hash, lệnh QG (2) cho ra `3 failed, 7 passed` ở `REJECTED[1..3]`;
  - kết quả QG với **ba con số**: product suite, legacy diagnostics, toàn bộ;
  - baseline held-out ghi rõ chế độ `v1_unavailable`; `v1_replay` còn chờ dữ liệu được duyệt;
  - giới hạn (spec 13);
  - kết luận theo spec 11.

  Khi chưa có held-out v2, kết luận là **“READY trừ G5; giá trị của Gemini và false acceptance hiển thị chưa được đo (chưa chạy live)”**.
- [ ] **Step 2: Kiểm tra liên kết và `git diff --check`.** Chạy lại QG để lấy số liệu cuối, rồi checkpoint.

> **CHECKPOINT: DỪNG.** Người dùng review S0–S4 và báo cáo trước khi có held-out v2.

---

### Task 13: G5: đóng băng và đo held-out v2 (chỉ khi người dùng giao dữ liệu)

**Files:**
- Create (do người dùng/nhóm cung cấp): `backend/app/tests/ai/fixtures/risk_heldout_v2/cases.jsonl`
- Create: `backend/app/tests/ai/fixtures/risk_heldout_v2/FROZEN_SHA256`
- Modify: `docs/ai/PHASE_1_CONTRACT_RISK_REPORT.md`

- [ ] **Step 1:** Chạy `load_cases` để xác thực. Nếu dữ liệu lỗi schema, trả lại người gán nhãn; **không tự sửa nhãn**.
- [ ] **Step 2:** Nhóm đánh giá gửi hash SHA-256 độc lập qua kênh riêng; AI Engine tính lại `file_sha256(cases.jsonl)` và **chỉ khi hai hash trùng** mới ghi vào `FROZEN_SHA256` (hex **chữ thường**: `(Get-FileHash <tệp> -Algorithm SHA256).Hash.ToLower()` (`Get-FileHash` trả chữ HOA và harness từ chối chữ HOA)) và vào báo cáo **trước** lần đo đầu.
- [ ] **Step 3:** Chạy `.\.venv\Scripts\python.exe -m scripts.risk_heldout_v2 --cases app/tests/ai/fixtures/risk_heldout_v2/cases.jsonl --out <đường dẫn mới>` (chế độ `v1_unavailable`). **`--out` là bắt buộc** cho baseline: file chỉ được tạo mới, không bao giờ ghi đè. Dán JSON vào báo cáo, kèm cỡ mẫu và tên chế độ. Ghi rõ đây là baseline của nhánh tất định khi v1 không có kết quả. Baseline điển hình (`v1_replay`) chưa đo vì chưa được chạy live.
- [ ] **Step 4:** Đọc `qualifier_preservation` theo spec 9.4 (chỉ trên các unit **đã có rủi ro được gán**); các unit có qualifier nhưng không được gán rủi ro được báo riêng (`units_with_qualifiers_unassigned`) như bỏ sót, không gộp vào chỉ số. Mẫu số (số unit có qualifier và có rủi ro được gán) bằng 0 → **NOT EVALUABLE**; mẫu số dưới 5 → **INSUFFICIENT EVIDENCE**, kể cả khi tỷ lệ là 100%; chỉ khi mẫu số ≥ 5 mới đọc tỷ lệ. Ngưỡng 5 là **tiêu chí bổ sung được duyệt trước evaluation**, không sửa định nghĩa metric. NOT EVALUABLE và INSUFFICIENT EVIDENCE không bao giờ được ghi là “đạt 100%”. Chỉ khi mẫu số ≥ 5: nếu “giữ ngữ cảnh” dưới 100% với qualifier trong cùng unit, kết luận là BLOCKED. Phân tích nguyên nhân trong báo cáo, **không chỉnh bộ tách hay danh mục trong cùng lượt**; nếu sau đó có chỉnh, lượt đo kế tiếp không còn được gọi là held-out.
- [ ] **Step 5:** QG, cập nhật kết luận theo spec 11, rồi **DỪNG** để người dùng review. Không bắt đầu Phase 2.

---

## Các điểm đã đồng bộ với spec (2026-11-02)

Plan từng khác spec ở 7 điểm dưới đây. **Spec đã được cập nhật** cho cả 7 điểm, kèm phần trace và chỉ số ở 9.4. Bảng được giữ lại để truy vết lý do thay đổi.

| Spec | Plan | Lý do |
|---|---|---|
| 6.6 `reasoning_status`: partial khi có topic phải dùng fallback | Partial chỉ khi validator loại item/note, hoặc có reference nhưng không note nào được nhận | Không tạo cảnh báo thừa khi Gemini trả `items=[]` (điểm làm rõ #1) |
| 6.6 `source_spans` ≤8 (ngầm hiểu là cắt bớt) | Không bao giờ cắt; mở rộng ra toàn điều khoản, nếu vẫn quá thì bỏ rủi ro (Task 6) | Không mất qualifier/provenance |
| 6.7 anchor `price_change` có “phí dịch vụ” đứng riêng | Mỗi anchor ghép động từ thay đổi với đối tượng giá | Kiểm soát false positive |
| 7 bảng khung câu | Bản chính thức ở Task 2 | Bỏ giả định ngầm và chữ “đã” |
| 8.3 đổi 3 test FAIL thành `legacy_known_gap` | Giữ nguyên file; tách legacy diagnostics minh bạch trong QG | Không che hoặc ẩn bằng chứng |
| 9.2 tình huống thứ ba: “đổi chủ thể khi tăng giá” | “Khái quát hóa ‘bất cứ lúc nào’” (`REJECTED[1]`) | Đính chính sau khi chạy lại validator cũ |
| 9.3 baseline “reasoner tắt” (không nói rõ v1) | `v1_unavailable` (chính) và `v1_replay` (khi có dữ liệu live được duyệt) | Baseline phản ánh đúng nhánh tất định thực tế, không dùng generator giả |
| 9.4 chỉ số tính trên `source_spans`; `risk_type` suy ra từ chữ hiển thị | Gán unit theo vị trí focus trong `RiskTrace`; `risk_type` lấy từ trace; `source_spans` chỉ dùng cho “Giữ ngữ cảnh” | Tránh tăng chỉ số giả khi vùng hiển thị được mở rộng |
| 6.2 schema nội bộ đặt trong `gemini_legal_reasoning.py` | Module riêng `schemas/contract_risk_selection.py` | Integration và service dùng chung, không phụ thuộc chéo |

## Self-review (đã chạy)

- **Phủ spec:**
  - 6.1 → T10;
  - 6.2 → T2 + T8;
  - 6.3 → T9;
  - 6.4 → T4;
  - 6.5 → T5 + T6;
  - 6.6 → T6, T7 và T10 (trạng thái đã được làm rõ ở điểm #1);
  - 6.7 → T7;
  - 7 → T2;
  - 8.3 → T1, T7 và T10 (thay bằng điểm #3);
  - 9.2 → T4–T10;
  - 9.3 / 9.4 → T3, T11 và T13;
  - 10 / 11 → các checkpoint và T12, T13.

  Ngoài phạm vi theo spec: live evaluation.
- **Tính nhất quán kiểu:** các tên `RiskPick`, `RiskTrace`, `DroppedRisk`, `RenderedClause`, `ClauseTrace`, `SelectionValidation`, `RiskSelectionResult`, `PreparedClause`, `keyword_picks`, `render_clause`, `review_clauses_traced`, `validate_risk_selection` và `select_reasoning_clauses` được dùng thống nhất giữa các task. Trace là nội bộ; DTO public không đổi.
- **Review Focus:** cả 5 mục đã được gắn vào test của T4, T5 và T9.
- **Năm điểm review ngày 2026-11-02:**
  - (1) bỏ `conftest`/deselect; QG báo ba con số;
  - (2) baseline dùng service thật ở chế độ `v1_unavailable`/`v1_replay`;
  - (3) bỏ assertion “có thể”; thay bằng kiểm tra slot `{focus}`;
  - (4) anchor `price_change` ghép động từ với đối tượng giá, có test âm và test phủ định;
  - (5) quy tắc span mở rộng ra toàn điều khoản hoặc bỏ rủi ro, không bao giờ cắt.

  Tất cả đã được phản ánh trong các task tương ứng.
- **Review Task 11:** tách vị trí phát hiện (`RiskTrace.focus_*`), vùng hiển thị (`source_spans`) và `risk_type` (trace). `review_clauses_traced` là đường nội bộ; `review_clauses` public không đổi. Đã thêm test chống tăng chỉ số giả (3 unit, 1 lần phát hiện, hiển thị mở rộng → bỏ sót 2).
- **Đồng bộ spec:** đã kiểm tra lại các mục 6.2, 6.6, 6.7, 7, 8.1, 8.3, 9.2, 9.3, 9.4, 11 và 12 sau khi sửa. Tên kiểu và tên hàm trong spec khớp với plan.
