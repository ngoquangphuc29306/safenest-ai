# Full-Clause Risk Screening — thiết kế

**Ngày:** 2026-11-02 · **Trạng thái:** Duyệt có điều chỉnh (vòng 2), chờ review lại · **Phạm vi:** AI Engine, Phase 1 (thay đổi sau G4)
**Thay thế một phần:** `2026-11-02-phase1-evidence-grounded-risk-design.md` mục 3 (trần 3 điều khoản), 6.1, 6.6 (trạng thái), 8.2, 11
**Branch:** `feature/ai-reasoning-improvements`

## 1. Mục đích

Đến G4, Gemini chỉ được gọi cho tối đa 3 điều khoản mỗi report, chọn theo ưu tiên, và chỉ khi điều khoản có ít nhất một topic ứng viên. Hệ quả là các điều khoản còn lại không được Gemini xem xét, nhưng report không nói rõ điều đó. Ví dụ, một điều khoản tăng giá diễn đạt ngoài từ khóa, khi v1 không gợi ý topic nào, sẽ không bao giờ được xem xét.

Yêu cầu sản phẩm mới: **mọi điều khoản đủ điều kiện đều được sàng lọc**. Giới hạn chi phí được chuyển thành **budget theo report**, không còn là “Top-3”. Khi chưa sàng lọc được, report phải nói rõ là **chưa sàng lọc đầy đủ** và lý do. Report không được để một lần chạy fallback tất định trông giống một lần sàng lọc thành công.

## 2. Quyết định đã duyệt (người dùng, 2026-11-02)

- Chọn **Option A — sàng lọc từng điều khoản, có budget theo report**. Không làm batching (B) hay lọc trước (C) trong MVP.
- Sàng lọc mọi điều khoản đủ điều kiện, kể cả điều khoản không có topic.
- Bỏ ước lượng bytes/4 làm điều kiện loại cứng. `count_tokens()` là bước kiểm tra token bắt buộc trước khi generate.
- Budget khởi điểm cho mỗi report: **60 request**, **60.000 input token**. Mỗi request tối đa **2.048 input token**.
- Giữ nguyên RPM/TPM/concurrency của `GeminiRuntime`. Budget output token theo report phải được định nghĩa rõ.
- Không âm thầm bỏ qua hợp đồng vượt `MAX_CLAUSES`.
- Worker chạy bất đồng bộ và frontend polling (`SYSTEM_ARCHITECTURE.md` §5.3).
- Giữ nguyên Risk Catalog, validators, provenance của exact quote và fallback tất định.
- **Phạm vi budget (vòng 2):** `ScreeningBudget` chỉ áp dụng cho Gemini Risk Selection. OCR, Query Generator v1 và Embedding/Retrieval giữ budget riêng như hiện có.
- **Budget là cấu hình khởi điểm, không phải giới hạn sản phẩm:** 60 request, 60.000 input token, 30.720 output token mỗi report. Budget luôn hữu hạn và cấu hình được. Khi phải đánh đổi, ưu tiên độ phủ và chất lượng hơn tối ưu chi phí.
- **Ba điều chỉnh vòng 2:**
  1. Quote phải nằm trong **vùng được chọn** của chính cửa sổ Gemini vừa xem, sau đó mới bind trên toàn điều khoản (5.1b). Tiêu đề chỉ là bối cảnh, không phải vùng chọn.
  2. `complete` chỉ là **độ phủ kỹ thuật**, không phải tính đúng ngữ nghĩa hay kết luận hợp đồng an toàn (5.5a).
  3. Chia cửa sổ phải **kết thúc chắc chắn**, không lặp vô hạn do overlap, không mất và không cắt đơn vị câu, và mọi lần `count_tokens` đều được tính vào budget (5.1c).
- Fallback tất định không được coi là một lần Gemini sàng lọc thành công.
- **Ba điều chỉnh bắt buộc:**
  1. Tách `screening_status: complete | incomplete` khỏi kết quả rủi ro. Một điều khoản có thể vừa có risk vừa `incomplete`.
  2. Chỉ cần **một** Gemini item bị loại là điều khoản `incomplete`. Các item hợp lệ khác vẫn giữ. Timeout, fallback, hết budget và cửa sổ chưa xử lý đều cho `incomplete`.
  3. Phải có test cho việc chia cửa sổ (windowing), bao gồm giữ phủ định, điều kiện, ngoại lệ, dẫn chiếu xuyên cửa sổ và provenance. Overlap một đơn vị **không** đảm bảo đủ ngữ nghĩa, và giới hạn này phải được ghi lại.

## 3. Mục tiêu, phi mục tiêu, phản mục tiêu

**Mục tiêu**
- Mọi điều khoản không bị chặn đều được xếp hàng chờ sàng lọc, kể cả khi v1 không tìm được topic.
- Mỗi điều khoản có trạng thái sàng lọc rõ ràng (`complete` / `incomplete`) kèm lý do, tách khỏi danh sách rủi ro.
- Report có số liệu độ phủ: bao nhiêu điều khoản đã được sàng lọc đầy đủ trên tổng số.
- Chi phí bị chặn bởi budget theo report. Khi hết budget, hệ thống dừng gọi API và đánh dấu các điều khoản còn lại là `incomplete`, không âm thầm bỏ qua.
- Điều khoản dài được chia thành cửa sổ gồm các đơn vị câu trọn vẹn. Phần hiển thị cho sinh viên vẫn tuân theo các bất biến đã có.

**Phi mục tiêu (MVP)**
- Batching nhiều điều khoản trong một lần gọi; lọc trước bằng một lần gọi phân loại.
- Gọi song song bên trong một report (xem 6.6).
- Prompt caching; tăng giới hạn 2.048 token mỗi request.
- Nâng `MAX_CLAUSES`.

**Phản mục tiêu** (thất bại dù test vẫn xanh)
- Một điều khoản không được Gemini xem xét lại mang trạng thái `complete`, hoặc hiển thị “Không phát hiện điểm cần chú ý”.
- Fallback hoặc hết budget mà người dùng không thể biết.
- Cắt một đơn vị câu để vừa token, làm mất phủ định, điều kiện hoặc ngoại lệ.
- Vượt budget theo report.

## 4. Các hướng đã cân nhắc

| Hướng | Chi phí | Độ trễ | Recall | Độ phức tạp | Kết luận |
|---|---|---|---|---|---|
| **A. Từng điều khoản + budget theo report** | Khoảng 2 request mỗi điều khoản hoặc cửa sổ | Khoảng 3 phút cho 20 điều khoản ở 15 RPM | Cao nhất; trạng thái theo từng điều khoản rõ ràng | Thấp; dùng lại code đã có | **Chọn** |
| B. Gộp nhiều điều khoản mỗi lần gọi | Thấp hơn 3–5 lần | Thấp | Model dễ lướt; “không phát hiện” khó tin | Cao (chia output, lỗi lan cả lô) | Hoãn; có thể thêm sau như tối ưu |
| C. Lọc trước bằng một lượt phân loại | Thấp nhất | Thấp | Lượt lọc trở thành nút thắt recall | Trung bình | Loại vì mâu thuẫn với yêu cầu phủ đủ |

## 5. Kiến trúc và luồng xử lý

```text
Lượt 1 (không đổi): mọi điều khoản → v1 → grounding từ khóa → retrieval → PreparedClause

Xếp hàng sàng lọc:
  thứ tự = select order cũ: (-unmatched_v1_count, -len(candidate_topics), order)
  rồi tới các điều khoản không có topic, theo thứ tự trong văn bản
  điều khoản bị chặn (query_generation_blockers) → incomplete: source_blocked, không gọi API

Lượt 2, tuần tự theo hàng đợi, có ScreeningBudget dùng chung cho cả report:
  với mỗi điều khoản:
    windows = plan_windows(clause)                     # đơn vị câu trọn vẹn, overlap 1 đơn vị
    với mỗi window:
      nếu budget không đủ cho một lượt (count + generate) → dừng: budget_exhausted
      count = count_tokens(prompt của window)          # bước kiểm tra bắt buộc
      nếu count > 2048 → tách window (đệ quy); nếu một đơn vị đơn lẻ vẫn vượt → unit_too_long
      nếu count > input còn lại của report             → dừng: budget_exhausted
      generate → validate_risk_selection (bind trên TOÀN điều khoản)
    gom picks của mọi window → keyword picks cho topic chưa phủ → render_clause (không đổi)
    screening_status = complete chỉ khi mọi window đều có generate hợp lệ và không item nào bị loại
```

### 5.1 Đơn vị và cửa sổ (`plan_windows`)

- **Chia điều khoản:** chia `clause.source_text` thành các đơn vị liền kề bằng `display_unit` (bộ tách bảo thủ đã có). Không bao giờ chia bên trong một đơn vị.
- **Tiêu đề:** phần tiêu đề (`title_end`) được gắn vào **mọi** cửa sổ dưới dạng bối cảnh chỉ đọc (`"heading"`), không phải nội dung để chọn quote.
- **Ghép và chia cửa sổ:** theo thuật toán ở 5.1c. Kích thước ước lượng chỉ dùng để **đề xuất** cửa sổ; quyết định cuối cùng là `count_tokens()`. Một đơn vị đơn lẻ vượt trần thì không sàng lọc được (`unit_too_long`) và **không** bị cắt.
- **Điều khoản ngắn** vừa một cửa sổ thì dùng đúng prompt hiện tại.
- **Payload của cửa sổ:** chỉ gồm các đoạn văn bản của cửa sổ, mỗi đoạn kèm trang và block của segment tương ứng. Một cửa sổ có thể trải qua nhiều segment (nhiều trang).
- **Bind quote:** xem 5.1b. Quote được kiểm tra trong vùng chọn của cửa sổ trước, rồi mới bind bằng `_bind_exact` trên toàn điều khoản.
- **Trùng lặp ở phần overlap:** pick trùng (cùng đơn vị, cùng `risk_type`) giữa hai cửa sổ được renderer khử trùng như hiện nay.

### 5.1b Vùng chọn quote của cửa sổ

Mỗi cửa sổ có hai phần, được đánh dấu riêng trong payload gửi cho Gemini:
- **Bối cảnh** (`heading`): phần tiêu đề của điều khoản (`[0, title_end)`). Gemini đọc nhưng **không được** chọn quote từ đây.
- **Vùng chọn** (`selectable`): khoảng `[sel_start, sel_end)` trên `clause.source_text`, gồm các đơn vị thân điều khoản của cửa sổ, **tính cả** đơn vị overlap.

Quy tắc này áp dụng cho **mọi** điều khoản, kể cả điều khoản vừa một cửa sổ: tiêu đề không bao giờ là vùng chọn. Điều này nhất quán với G1-fix (tiêu đề không phải bằng chứng). Điều khoản không tách được tiêu đề (`title_end == 0`) có vùng chọn là toàn văn bản.

`validate_risk_selection(clause, candidate, references, *, selectable: tuple[int, int] | None = None)`. Khi có `selectable`, mỗi `focus_quote` và `related_quote` phải qua **đủ** các kiểm tra sau; không qua thì item bị loại:
1. Xuất hiện **đúng một lần** bên trong `clause.source_text[sel_start:sel_end]`, và toàn bộ quote nằm trong vùng chọn. Nếu không → `quote_outside_window`.
2. Xuất hiện **đúng một lần** trong toàn điều khoản, trong một segment có hash (`_bind_exact`, như hiện nay). Nếu không → `quote_unmatched_or_ambiguous` / `quote_source_hash_missing`.
3. Vị trí bind được trên toàn điều khoản **trùng** với vị trí tìm thấy trong vùng chọn. Nếu không → `quote_outside_window`.
4. Quote nằm trong `[0, title_end)` → `quote_in_heading`.

`selectable=None` giữ hành vi hiện tại, dùng cho test cũ và đường không chia cửa sổ trước 10E. Từ 10E, service **luôn** truyền `selectable`. Lý do loại được ghi trong `SelectionValidation.rejections` (nội bộ) để test và trace dùng. Mọi lý do đều làm điều khoản `incomplete: items_rejected`.

### 5.1c Thuật toán chia cửa sổ: kết thúc, độ phủ và budget

Đầu vào: danh sách đơn vị thân `U[0..k)` (liền kề, không chồng nhau, phủ đúng `[title_end, len(text))`), trần mỗi request `L`, `ScreeningBudget`.

1. **Đề xuất ban đầu** (chưa tốn request): ghép tham lam theo kích thước ước lượng, thành các khoảng chỉ số `[a, b)` với `b > a`.
   - Cửa sổ kế tiếp bắt đầu ở `b - 1` (overlap 1 đơn vị) **chỉ khi** `b - a ≥ 2`; nếu không thì bắt đầu ở `b`.
   - Vì vậy điểm bắt đầu luôn **tăng ngặt**, và số cửa sổ đề xuất ≤ k.
2. **Hàng đợi xử lý (LIFO)** chứa các khoảng `[a, b)`. Với mỗi khoảng lấy ra:
   - Nếu budget không đủ cho `count + generate` → dừng toàn bộ điều khoản. Mọi khoảng còn lại, kể cả khoảng đang xét, là **lá chưa xử lý** (`budget_exhausted`).
   - `count_tokens(prompt của [a, b))`. Mỗi lần đếm luôn trừ **1 request** khỏi budget, kể cả khi kết quả dẫn tới chia nhỏ hoặc lỗi.
   - `count ≤ L` và `admit` đồng ý → generate. Khoảng này là một **lá đã xử lý**.
   - `count > L` và `b - a == 1` → **lá `unit_too_long`**. Không cắt đơn vị.
   - `count > L` và `b - a ≥ 2` → chia, với `m = ⌈(a + b) / 2⌉`:
     - `b - a ≥ 3`: hai con `[a, m)` và `[m - 1, b)` (overlap 1 đơn vị).
     - `b - a == 2`: hai con `[a, a + 1)` và `[a + 1, b)` (**không** overlap).
     - Đẩy con phải trước, con trái sau, để xử lý theo thứ tự văn bản.
3. **Bảo đảm** (đều được test):
   - **Kết thúc:** mỗi con ngắn hơn ngặt so với cha. Với `n = b - a ≥ 3`, hai con dài `⌈n/2⌉` và `⌊n/2⌋ + 1`, đều `< n`; với `n = 2`, mỗi con dài 1. Độ dài là số nguyên ≥ 1, nên quá trình kết thúc.
   - **Cận số lần đếm:** gọi `f(n)` là số lần đếm tối đa trên một đề xuất dài `n`. Ta có `f(1) = 1`, `f(2) = 3`, và `f(n) = 1 + f(⌈n/2⌉) + f(⌊n/2⌋ + 1)` với `n ≥ 3`. Quy nạp cho `f(n) ≤ 4n - 5` khi `n ≥ 2`: hai con có tổng độ dài `n + 1` và mỗi con dài ≥ 2, nên `f(n) ≤ 1 + 4(n + 1) - 10 = 4n - 5`. Ví dụ `f(6) = 19`. Tổng trên mọi đề xuất ≤ `4 · Σ độ dài đề xuất ≤ 8k`. Budget request còn chặn thêm một lần nữa.
   - **Không lặp vô hạn do overlap:** chỉ thêm overlap khi cả hai con vẫn ngắn hơn cha (nhánh `b - a == 2` không overlap).
   - **Độ phủ:** hợp của các con bằng đúng cha, nên hợp của các lá bằng hợp của các đề xuất, tức `U[0..k)`. Không mất đơn vị nào.
   - **Không cắt:** cửa sổ luôn là khoảng chỉ số đơn vị; chỉ `unit_too_long` mới dừng ở mức một đơn vị.
4. **Kế toán:**
   - `screening_windows_total` = số **lá** (đã xử lý, `unit_too_long`, hoặc chưa xử lý vì hết budget).
   - `screening_windows_completed` = số lá đã generate với candidate hợp lệ.
   - Lần đếm trên các nút cha đã bị chia vẫn nằm trong `requests_used` và `reasoning_request_count`, nhưng **không** nằm trong `input_tokens_used`, vì input token chỉ được trừ khi có generate thật.
5. **Bất biến độ phủ của `complete`:** mọi đơn vị `U[i]` thuộc vùng chọn của **ít nhất một** lá đã xử lý thành công.

Trần ước lượng ban đầu là một tham số nội bộ (đề xuất: 60% của `L` sau khi trừ phần prompt cố định). Tham số này chỉ ảnh hưởng số lần chia, không ảnh hưởng tính đúng.

### 5.2 Dẫn chiếu xuyên cửa sổ

Dẫn chiếu `Điều N` / `khoản N` / `điểm x` được tra cứu **tất định trên toàn điều khoản và toàn report** bằng `resolve_references`. Bước tra cứu này không phụ thuộc vào việc Gemini thấy cửa sổ nào. Vì vậy, nếu rủi ro nằm ở cửa sổ 3 và `khoản 1` được dẫn chiếu nằm ở cửa sổ 1, khối dẫn chiếu vẫn có đủ nguyên văn và span.

### 5.2b Reference pháp lý và cửa sổ

- Reference (tối đa 2) chỉ được gửi ở **cửa sổ đầu tiên** của điều khoản. Vì vậy `legal_notes` chỉ đến từ một lần gọi, không bị trùng giữa các cửa sổ, và “reference gửi nhưng không dùng” (`REFERENCE_CONTEXT_UNUSED`) chỉ được đánh giá trên cửa sổ đó.
- Nếu `count_tokens()` của cửa sổ đầu vượt 2.048 **vì có reference**: bỏ reference khỏi điều khoản đó rồi đếm lại; gắn cờ `REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET` (cờ đã có). Legal evidence là tùy chọn, nên reference không được phép làm điều khoản bị `unit_too_long`.
- Lần đếm phải làm lại cũng tính vào budget request.

### 5.3 Giới hạn đã biết của windowing (bắt buộc ghi nhận)

Overlap một đơn vị **không** đảm bảo Gemini thấy đủ ngữ nghĩa. Cụ thể:

1. Một điều kiện, phủ định hoặc ngoại lệ nằm cách quote **hơn một đơn vị** và ở cửa sổ khác thì Gemini không thấy. Gemini có thể chọn rủi ro mà không biết có ngoại lệ đó.
2. `related_quotes` chỉ có thể nằm trong cửa sổ Gemini thấy.
3. Hai câu mâu thuẫn nằm ở hai cửa sổ không kề nhau sẽ không được nhận diện là `possible_conflict`.

4. Một `possible_conflict` cần `related_quote` nằm trong **vùng chọn của cùng cửa sổ** (5.1b), nên mâu thuẫn giữa hai cửa sổ không kề nhau không thể biểu diễn được, kể cả khi Gemini đã thấy chúng ở hai lần gọi khác nhau.
5. Khi chia cửa sổ, đơn vị overlap được Gemini thấy hai lần. Hai lần gọi có thể đưa ra lựa chọn khác nhau; renderer chỉ khử trùng khi trùng cả đơn vị lẫn `risk_type`.

**Biện pháp giảm thiểu (không phải bảo đảm):**
- Chữ hiển thị vẫn chỉ gồm khung catalog và nguyên văn, nên giới hạn này **không** tạo ra khẳng định sai. Nó chỉ có thể làm hệ thống nhắc thiếu ngữ cảnh hoặc bỏ sót.
- Item luôn mang toàn bộ `source_text` của điều khoản.
- Điều khoản có hơn một cửa sổ được gắn cờ `LONG_CLAUSE_WINDOWED`, để người đọc biết cần đọc toàn điều khoản.
- Giới hạn này được đo riêng trên held-out (Task 11, hiện tượng `condition_cross_window`).

### 5.4 Budget theo report (`ScreeningBudget`)

**Phạm vi:** budget này chỉ áp dụng cho **Gemini risk selection** (lượt 2). Các lượt gọi khác có giới hạn riêng, đã có từ trước, và không đổi:
- Query Generator v1: tối đa 1 lần cho mỗi điều khoản, 1 count + 1 generate;
- truy vấn retrieval/embedding: `MAX_QUERIES_TOTAL = 30`.

Trần thực tế của một report vì vậy là 60 (selection) + tối đa 40 (v1, 20 điều khoản) + embedding cho tối đa 30 truy vấn. **Người dùng đã duyệt phạm vi này (vòng 2).** Các con số là cấu hình khởi điểm; ưu tiên độ phủ và chất lượng hơn tối ưu chi phí.

| Giới hạn | Mặc định | Cách tính |
|---|---|---|
| `max_requests` | 60 | Mỗi lần `count_tokens` và mỗi lần `generate` tính 1. Chỉ bắt đầu một cửa sổ khi còn ít nhất 2 request. |
| `max_input_tokens` | 60.000 | Trừ bằng kết quả `count_tokens()` của prompt **trước** khi generate. Không generate nếu số còn lại không đủ. |
| `max_input_tokens_per_request` | 2.048 | Trần cứng là `reasoning_input_token_limit` của service (mặc định 2.048), được truyền vào cổng kiểm tra ở 5.4b. Reasoner vẫn tự chặn theo `GeminiReasoningSettings.max_input_tokens`; trần có hiệu lực là giá trị nhỏ hơn. |
| `max_output_tokens` (report) | 30.720 | Mỗi lần generate **giữ chỗ** `max_output_tokens` của request (1.024). Không generate nếu phần giữ chỗ vượt số còn lại. Sau khi có kết quả, trừ theo số dùng thật nếu có, nếu không thì giữ nguyên phần đã giữ chỗ. |

- Cấu hình qua env (`SAFENEST_SCREENING_MAX_REQUESTS`, `..._MAX_INPUT_TOKENS`, `..._MAX_OUTPUT_TOKENS`), có kiểm tra giá trị hợp lệ. Giá trị mặc định như trên.
- Request thất bại (timeout, lỗi provider) **vẫn tính** vào budget theo số request thực tế mà `GeminiReasoningError.request_count` báo.
- **Không retry** trong cùng report.
- Khi hết budget: các điều khoản và cửa sổ còn lại là `incomplete` với lý do `budget_exhausted`. Điều khoản đang dở cũng `incomplete`, nhưng giữ các pick hợp lệ từ những cửa sổ đã xong.

### 5.4b Chia count và generate (thay đổi giao kèo của reasoner)

Hiện tại `_request_json` gọi `count_tokens` rồi `generate_content` liền nhau, nên service không thể dừng ở giữa khi budget còn lại không đủ. Thay đổi tối thiểu, **có thay đổi giao kèo**:

- `generate_selection(clause, topics, references, *, window=None, admit=None)`. Sau bước đếm và **trước** khi generate, reasoner gọi `admit(counted_input_tokens) -> bool`.
  - `admit` trả `False` → raise `GeminiReasoningError("screening_budget_exhausted", request_count=1, counted_input_tokens=count)`. Không generate.
  - `admit` có thể đặt thêm trần cho từng request (mục 5.4).
- `GeminiReasoningError` có thêm thuộc tính `counted_input_tokens: int | None`, được điền ở **mọi** lỗi xảy ra sau bước đếm (`input_token_budget`, `generation_not_complete`, lỗi provider ở bước generate, `provider_invalid_response`). Nhờ vậy service luôn trừ đúng input token, kể cả khi generate thất bại.
- `RiskSelectionResult` không đổi. `generate()` cũ không đổi.
- Fake reasoner trong test phải nhận thêm `window` và `admit` (keyword). Test của 10D kiểm tra `admit` luôn được gọi trước generate.

**Quan hệ với `GeminiRuntime`:** budget là giới hạn **chi phí theo report**. RPM/TPM/concurrency của runtime là giới hạn **tốc độ theo process**. Hai giới hạn độc lập; runtime có thể làm chậm nhưng không thay budget. Ước tính ở mặc định 15 RPM: 20 điều khoản ngắn ≈ 40 request ≈ 2,7 phút trở lên. Vì worker chạy bất đồng bộ (§5.3 kiến trúc) nên mức này chấp nhận được.

### 5.5 Trạng thái sàng lọc (tách khỏi rủi ro)

Thêm các trường **mới, có default** vào DTO public (`schemas/mvp_contract_review.py`):

```python
ScreeningIncompleteReason = Literal[
    "no_reasoner",          # service chạy không có Gemini (baseline, cấu hình tắt)
    "source_blocked",       # điều khoản có query_generation_blockers (OCR không chắc, ranh giới không rõ)
    "budget_exhausted",     # hết budget report trước hoặc giữa điều khoản
    "provider_error",       # timeout / lỗi provider / output sai schema / generation_not_complete
    "unit_too_long",        # một đơn vị câu đơn lẻ vượt 2.048 token
    "items_rejected",       # ít nhất một Gemini item bị validator loại
    "no_selectable_text",   # (bổ sung 10A) thân điều khoản rỗng / không có đơn vị chọn được (vd. chỉ có tiêu đề): không bao giờ `complete`
    "not_recorded",         # (bổ sung 10A) dữ liệu cũ chưa có trạng thái sàng lọc; là default của item
]

class MvpContractRiskItem:  # các trường mới
    screening_status: Literal["complete", "incomplete"] = "incomplete"
    screening_incomplete_reasons: list[ScreeningIncompleteReason] = []
    screening_windows_total: int = 0
    screening_windows_completed: int = 0

class MvpScreeningCoverage(BaseModel):  # mới
    total_clauses: int
    eligible_clauses: int          # không bị source_blocked
    complete_clauses: int
    incomplete_clauses: int
    incomplete_by_reason: dict[ScreeningIncompleteReason, int]
    requests_used: int
    input_tokens_used: int
    output_tokens_used: int
    requests_limit: int
    input_tokens_limit: int
    output_tokens_limit: int

class MvpContractRiskReport:  # trường mới
    screening_status: Literal["complete", "incomplete"] = "incomplete"  # complete ⇔ mọi điều khoản complete
    screening_coverage: MvpScreeningCoverage | None = None
```

> **Phạm vi thay đổi DTO (đối chiếu spec Phase 1 mục 11):** các khai báo trên là ngoại lệ **cộng thêm** đã được phê duyệt cho Task 10A, không phải quyền thay đổi DTO hoặc API public trong tương lai. Xem mục 6.

#### 5.5a `complete` nghĩa là gì, và không nghĩa là gì

**Định nghĩa:** `complete` = **độ phủ kỹ thuật**. Mọi đơn vị thân của điều khoản đã nằm trong vùng chọn của ít nhất một cửa sổ mà Gemini đã trả về candidate hợp lệ về schema, không item rủi ro nào bị loại, trong giới hạn budget.

`complete` **không** có nghĩa là:
- Gemini đã hiểu đúng ngữ nghĩa, hoặc đã thấy mọi quan hệ trong điều khoản;
- điều khoản an toàn, hợp lệ hay không có rủi ro;
- các rủi ro đã nêu là đầy đủ.

Cụ thể, với điều khoản nhiều cửa sổ, `complete` vẫn chịu các giới hạn ở 5.3: phủ định, điều kiện hoặc ngoại lệ ở cửa sổ khác có thể không được Gemini thấy, và `possible_conflict` giữa các cửa sổ không kề nhau không biểu diễn được. Vì vậy:
- `LONG_CLAUSE_WINDOWED` được gắn khi và chỉ khi điều khoản có hơn một cửa sổ, **độc lập** với `screening_status` và với việc có rủi ro hay không.
- `screening_status`, `screening_incomplete_reasons` và `LONG_CLAUSE_WINDOWED` được tính **độc lập** với `potential_risks`. Không trường nào được suy ra từ việc có hay không có rủi ro, và ngược lại.
- Không chữ hiển thị nào được nói “an toàn”, “đã kiểm tra đầy đủ” hay “không có rủi ro”. Lint catalog cấm các cụm này.

**Quy tắc `complete` của một điều khoản (đủ tất cả):**
- có reasoner, điều khoản không bị chặn;
- **mọi lá** cửa sổ (5.1c) đều đã generate và trả về candidate hợp lệ về schema; không có lá `unit_too_long` hay lá chưa xử lý;
- bất biến độ phủ 5.1c-5 thỏa;
- **không** Gemini risk item nào bị validator loại (`rejected_items == 0`), kể cả lý do `quote_outside_window` / `quote_in_heading`;
- không hết budget giữa chừng.

**Mọi trường hợp khác là `incomplete`**, kèm **tất cả** các lý do phù hợp. Note pháp lý bị loại **không** làm sàng lọc rủi ro thành `incomplete`, vì đó là phần tài liệu tham khảo; trường hợp này gắn cờ `LEGAL_NOTE_REJECTED` (quyết định của tôi, xem 9).

**`reasoning_status` giữ nguyên enum.** Ánh xạ khi có nhiều cửa sổ:
- `gemini_source_checked`: mọi cửa sổ thành công, không item hoặc note nào bị loại, không có reference nào được gửi mà không được dùng.
- `gemini_partial_source_checked`: có ít nhất một cửa sổ thành công, nhưng có item hoặc note bị loại, hoặc có cửa sổ thất bại hay hết budget.
- `deterministic_fallback`: đã gọi nhưng không cửa sổ nào thành công.
- `deterministic_only`: không gọi lần nào (không có reasoner, bị chặn, hết budget trước khi tới điều khoản).

`reasoning_error_code` là mã lỗi đầu tiên. `reasoning_input_tokens` / `reasoning_output_tokens` / `reasoning_request_count` là tổng của mọi cửa sổ. Ràng buộc `reasoning_request_count le=2` được **bỏ**, chỉ giữ `ge=0`: giới hạn thực tế do `ScreeningBudget` kiểm tra vì budget cấu hình được và có thể lớn hơn 60. Đây là nới lỏng, dữ liệu cũ vẫn hợp lệ.

### 5.6 Ngữ nghĩa hiển thị (chữ cố định, đưa vào catalog)

| Trạng thái điều khoản | Có risk | `issue_explanation` |
|---|---|---|
| complete | có | `"Điều khoản có {n} điểm nên kiểm tra trước khi ký: …"` (không đổi) |
| complete | không | `NO_RISK_EXPLANATION` (không đổi): “Không phát hiện điểm cần chú ý theo danh mục hiện có; bạn vẫn nên đọc kỹ nguyên văn.” |
| incomplete | có | Câu có `{n}` như trên, **cộng** câu cố định mới: `INCOMPLETE_SCREENING_NOTE` = “Điều khoản này chưa được sàng lọc đầy đủ; có thể còn điểm cần chú ý chưa được nêu.” |
| incomplete | không | **Không** dùng `NO_RISK_EXPLANATION`. Dùng `INCOMPLETE_NO_RISK_EXPLANATION` = “Điều khoản này chưa được sàng lọc đầy đủ; chưa có kết luận về điểm cần chú ý. Bạn nên đọc kỹ nguyên văn.” |

- Report-level: frontend (do nhóm phụ trách) dùng `screening_coverage` để hiển thị “Đã sàng lọc đầy đủ X/N điều khoản”. AI Engine chỉ cung cấp số liệu và chữ cố định ở trên. Không có chữ nào khẳng định hợp đồng “an toàn”.
- `attention_level`: điều khoản `incomplete` mà không có risk sẽ dùng `human_review_needed` (giống hành vi hiện có khi không có risk).
- `assert_closed_vocabulary` mở rộng để chấp nhận hai câu cố định mới **chỉ** khi `screening_status == "incomplete"`, và từ chối `NO_RISK_EXPLANATION` trên điều khoản `incomplete`.

### 5.7 Vượt `MAX_CLAUSES`

Hiện trạng (đã kiểm tra):
- `extract_contract_clauses` raise `ValueError("contract clause limit exceeded")` khi vượt 20 điều khoản (`contract_legal_retrieval.py:269`).
- `review_clauses_traced` gộp hai lỗi khác nhau, vượt số điều khoản và lệch `contract_id`, vào cùng một `ValueError("MVP review clause identity or budget mismatch")` (`mvp_contract_review.py:433`).

Không có chỗ nào âm thầm bỏ qua. Thay đổi:
- thêm `ContractClauseLimitExceeded(ValueError)` với `code = "contract_clause_limit_exceeded"`, raise ở **cả hai** nơi trên, giữ nguyên thông điệp cũ ở `extract_contract_clauses`;
- tách lỗi lệch `contract_id` thành một `ValueError` riêng, giữ thông điệp cũ;
- thêm test khóa cả hai hành vi.

Worker của nhóm bắt `ContractClauseLimitExceeded` để chuyển review sang `failed`.

Không cắt danh sách điều khoản, và không tạo report một phần.

### 5.8 Thứ tự và tính tuần tự

- Sàng lọc **tuần tự** theo hàng đợi ở mục 5. Cách này cho kết quả budget tất định, dễ test, và chính `GeminiRuntime` đã giới hạn concurrency.
- Song song hóa bên trong report được hoãn: nó phải giữ chỗ budget nguyên tử và không đổi được độ trễ tối thiểu do RPM quyết định.

## 6. Tác động

| Hạng mục | Tác động |
|---|---|
| Public DTO | Thêm trường có default (tương thích ngược): `screening_status`, `screening_incomplete_reasons`, `screening_windows_*` trên item; `screening_status`, `screening_coverage` trên report. Bỏ trần `le=2` của `reasoning_request_count` (giữ `ge=0`; trần do `ScreeningBudget`). Report chưa được trả qua HTTP API nào; chỉ service và script dùng. **Ngoại lệ đã duyệt, không phải tiền lệ:** danh sách trường ở trên là toàn bộ phạm vi được duyệt cho Task 10A. Spec Phase 1 mục 11 vẫn coi mọi thay đổi DTO hoặc API public khác là BLOCKED. **Tương thích ngược ở mức schema (đã kiểm):** payload cũ thiếu các trường mới vẫn parse được và được hiểu là `incomplete` / `not_recorded` / `screening_coverage=None`; một report không có coverage không thể là `complete` (`test_screening_dto.py`). **Chưa kiểm chứng:** (1) một consumer còn dùng schema cũ với `extra="forbid"` (các DTO này đặt `extra=forbid`) sẽ từ chối JSON mới; (2) trong repo không có endpoint HTTP, worker hay mã frontend nào dùng các DTO này nên chưa có tích hợp nào được thử; (3) hành vi của frontend và worker với các trường mới, với `reasoning_request_count > 2`, và với chữ hiển thị / ý nghĩa `reasoning_status` mới chưa được kiểm. |
| HTTP API, worker, frontend | Không sửa. Ghi đề xuất ánh xạ cho nhóm: `screening_coverage` → hiển thị độ phủ; `contract_clause_limit_exceeded` → review `failed`. |
| Query Generator v1, retrieval | Không đổi. |
| `gemini_legal_reasoning.py` | `build_selection_prompt` nhận thêm `window` (tùy chọn) để chỉ gửi phần văn bản của cửa sổ, kèm tiêu đề. **Giao kèo `generate_selection` thay đổi** như 5.4b: thêm `window` và `admit`; `GeminiReasoningError.counted_input_tokens`. Vẫn 1 count + tối đa 1 generate mỗi lần gọi. |
| `contract_risk_presentation.py` | Thêm `plan_windows`, `clause_units` và hai câu cố định mới. `render_clause` nhận thêm `screening_complete: bool` để chọn câu giải thích. |
| `legal_reasoning_mvp.py` | `validate_risk_selection` thêm `selectable` (5.1b) và `SelectionValidation.rejections` (nội bộ). Mặc định `None` giữ hành vi cũ. Picks được gom từ nhiều cửa sổ. |
| `mvp_contract_review.py` | Thêm `ScreeningBudget`. Bỏ trần 3 điều khoản (`max_reasoning_clauses` không còn là trần; giữ tham số để tương thích nhưng không giới hạn số điều khoản, xem 9). Bỏ ước lượng bytes/4 khỏi eligibility. Thêm hàng đợi, vòng lặp cửa sổ, trạng thái và độ phủ. |
| Test hiện có | Các test về chọn Top-3 / `LEGAL_REASONING_BUDGET_EXCEEDED` / ước lượng bytes/4 phải đổi kỳ vọng theo budget report. Danh sách cụ thể ở plan; mỗi thay đổi ghi lý do; không xóa, skip hay xfail. |
| Task 11 (đo held-out) | Thêm chỉ số độ phủ: `screened_complete / total`, phân theo lý do. Nhánh tất định luôn `incomplete: no_reasoner`, nên nó **không** bao giờ được tính là đã sàng lọc. Thêm hiện tượng `condition_cross_window` vào schema held-out; mở rộng README. |
| Task 12–13 | Báo cáo Phase 1 phải ghi độ phủ sàng lọc và giới hạn windowing. Giá trị của full screening chỉ đo được khi có lần chạy live được duyệt. |
| Chi phí live (ước tính) | ≤60 request, ≤60k input, ≤30,7k output token mỗi report (trần cứng). Điển hình với 20 điều khoản ngắn: khoảng 40 request, khoảng 30k input, khoảng 4k output. |

## 7. Migration plan (chèn vào plan trước Task 11)

Mỗi bước theo TDD và kết thúc bằng quality gate ba phần. Không commit nếu không được phép.

| Bước | Nội dung | Gate |
|---|---|---|
| **10A** | DTO: thêm các trường và `MvpScreeningCoverage`, nới `reasoning_request_count`. Test tương thích: report cũ (không có trường mới) vẫn parse được; default là `incomplete`. | DTO tests; `test_mvp_contract_review` không đổi kỳ vọng. |
| **10B** | Trạng thái sàng lọc trên đường hiện tại (chưa có windowing, chưa có budget mới): `complete` / `incomplete` cùng lý do; hai câu cố định mới; `render_clause(screening_complete=…)`; invariant helper mở rộng. | Có test cho từng lý do; `NO_RISK_EXPLANATION` không bao giờ xuất hiện trên điều khoản `incomplete`. |

> **10B (đã làm, 2026-11-03):** trên đường một request/điều khoản hiện tại, `no_reasoner` và `source_blocked` có thể cùng xuất hiện; điều khoản không được chọn khi có reasoner gắn tạm `budget_exhausted` (trần số điều khoản, 10C thay bằng ScreeningBudget); `no_selectable_text` dùng `has_selectable_text` (phần sau `title_end` rỗng). `render_clause(..., screening_complete=)` bắt buộc; coverage cấp report chờ 10C nên report vẫn `incomplete` (chưa có `screening_coverage`).

> **10C (đã làm, 2026-11-03):** `ScreeningLimits`/`ScreeningBudget` nằm ở `services/screening_budget.py` (module riêng, nhỏ; env `SAFENEST_SCREENING_MAX_REQUESTS|MAX_INPUT_TOKENS|MAX_OUTPUT_TOKENS`). `select_reasoning_clauses`/`is_reasoning_eligible` (Top-3, bytes/4) bị thay bằng `screening_queue`: chỉ source blocker loại một điều khoản; thứ tự `(-unmatched_v1, -số topic, thứ tự report)` chỉ quyết định ai được gọi trước. `max_reasoning_clauses` không còn là trần (`0` = tắt sàng lọc, lý do `no_reasoner`). `budget_exhausted` chỉ dùng khi hết budget. Report có `screening_coverage` và `screening_status` thật.
> **Giới hạn chuyển tiếp trước 10D (không có `count_tokens` preflight/`admit`):** budget được giữ chỗ trường hợp xấu nhất TRƯỚC mỗi lần gọi (2 request; `reasoning_input_token_limit` làm trần input mỗi request; `output_reserve_per_request` =1.024 output) rồi trừ mức dùng thật SAU lần gọi. Input token của một lần gọi lỗi chưa được provider báo, nên bị tính bằng trần mỗi request. Do đó request và output được bảo đảm không vượt, còn input chỉ được bảo đảm nếu reasoner giữ đúng trần mỗi request của chính nó (reasoner mặc định có `max_input_tokens=2048`, bằng mặc định của service). Nếu một reasoner vi phạm trần này, mức dùng bị kẹp ở giới hạn và report có cờ `SCREENING_BUDGET_OVERRUN` thay vì giấu. Cổng `admit` chính xác theo từng prompt là việc của 10D.
> **Sửa sau review 10C (overrun không bao giờ là `complete`):** một lần gọi có mức dùng quan sát được vượt phần giữ chỗ (`request_count > 2`, `input_tokens` > trần mỗi request, `output_tokens` > phần giữ chỗ output) hoặc làm một giới hạn bị vượt là *violation*. Khi đó: (1) điều khoản của lần gọi đó là `incomplete` với lý do `budget_exhausted`, cờ `SCREENING_BUDGET_OVERRUN`; các risk hợp lệ, exact quote và provenance vẫn được giữ, câu giải thích vẫn là câu cố định của điều khoản `incomplete`; (2) mọi lần gọi tiếp theo bị chặn (`can_start()` sai), các điều khoản còn lại trong hàng đợi là `budget_exhausted` và không được gọi; (3) report `incomplete`. Lần gọi lỗi báo `request_count > 2` cũng là violation. Không thêm lý do mới vào DTO: dùng `budget_exhausted`.
> **Hợp đồng accounting (đề xuất cho 10D):** các trường usage trên DTO (`screening_coverage.*_used`) là **giá trị đã tính phí, kẹp ở giới hạn**; DTO không biểu diễn được usage > limit và 10C không nới DTO. Giá trị quan sát thật được giữ riêng trong `ScreeningUsage` (`review_clauses_diagnosed`, nội bộ cho test/đánh giá) và ở các trường `reasoning_*` của từng item. Ở 10D, `admit(counted_input_tokens)` chặn trước khi generate nên input không còn vượt được; `GeminiReasoningError.counted_input_tokens` thay mức tính thận trọng cho lần gọi lỗi; nếu muốn hiện `observed > limit` ra DTO thì cần quyết định riêng (thêm trường hoặc cờ), không làm âm thầm.
> **10D (đã làm, 2026-11-03):** `generate_selection(clause, topics, references, *, window=None, admit=None, input_limit=None)`.
> `count_tokens` là nguồn quyết định input: sau lần đếm (và lần đếm lại nếu bỏ reference) reasoner gọi `admit(counted)`; trả `False`
> hoặc ném lỗi thì **không generate** (`screening_budget_exhausted` / `screening_admit_failed`, `request_count`, `counted_input_tokens`).
> `input_limit` là trần mỗi request của service; trần có hiệu lực = nhỏ hơn của nó và `max_input_tokens` của reasoner. Nếu prompt vượt
> trần vì có reference thì bỏ reference, đếm lại (request thứ 3 của lần gọi), cờ `REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET`,
> `RiskSelectionResult.references_dropped=True`; quote của note pháp lý được kiểm tra với danh sách reference rỗng.
> `GeminiReasoningError.counted_input_tokens` có ở mọi lỗi sau khi đếm thành công. Reasoner từ chối (`usage_inconsistent`) một lần
> thành công mà số request ghi nhận < 2.
> **Accounting từng nhánh** (`ScreeningBudget`): thành công = `request_count` thật (>=2, <= trần 2 hoặc 3 khi có reference),
> input = max(count, prompt_token_count quan sát), output = số quan sát (hoặc phần giữ chỗ nếu thiếu); lỗi ở count/admit = chỉ tính request, 0 input,
> 0 output; lỗi sau khi bắt đầu generate = request + input đã đếm (hoặc trần mỗi request nếu chưa biết) + phần giữ chỗ output;
> lỗi preflight (`operation="preflight"`, 0 request) = miễn phí; 0 request ngoài preflight, counted mà không có request, usage không hợp
> lệ = `inconsistent_usage`/`invalid_usage`: tính như một lần gọi trọn vẹn và dừng cả hàng đợi. `admit` từ chối đóng budget (các điều khoản
> còn lại `budget_exhausted`, không gọi). `can_start` chỉ còn kiểm tra thứ biết trước khi đếm (request, còn input, phần giữ chỗ output).
> **Kiểm tra quote theo vùng chọn:** `validate_risk_selection(..., selectable=SelectionWindow)`; service luôn truyền `default_window`
> (thân điều khoản sau `title_end`). Lý do loại được ghi trong `SelectionValidation.rejections`: `quote_in_heading`, `quote_outside_window`,
> `quote_unmatched_or_ambiguous` (không duy nhất trong toàn điều khoản), `quote_source_hash_missing`, `quote_has_edge_whitespace`.
> **Hệ quả đã biết:** điều khoản ngắn bị `title_end` đọc nhầm câu đầu là tiêu đề thì quote của model trong câu đó bị loại (không còn "được cứu"
> như trước 10D); điều khoản `incomplete: items_rejected`. Đo ở Task 11.

> **10E (đã làm, 2026-11-03):** `services/clause_screening.py` (`screen_clause`, `Leaf`, `ClauseScreening`) + các hàm thuần trong
> `contract_risk_presentation.py` (`clause_units`, `propose_windows`, `split_window`, `WindowQueue`).
> - Đơn vị thân bắt đầu ở ký tự không phải khoảng trắng đầu tiên sau tiêu đề; điều khoản không tách được tiêu đề (kể cả chỉ có tiêu đề hoặc một câu)
>   có đơn vị là toàn văn bản (dấu `Điều N.` không phải một đơn vị). Heuristic `title_end` **không đổi**.
> - Đề xuất ban đầu theo ước lượng bytes/4 (chỉ để đề xuất, hệ số `WINDOW_PROPOSAL_FRACTION = 1.0`, thiết kế gợi ý 0.6); `count_tokens` quyết định.
>   Quá trần -> `WindowQueue.split` (3 đơn vị trở lên: hai con chung 1 đơn vị; đúng 2: hai đơn vị riêng); một đơn vị đơn lẻ quá trần -> lá
>   `unit_too_long`, không cắt. Đơn vị đã biết quá dài thì mọi window chứa nó được chia/đóng mà không tốn request.
> - Prompt của window chỉ chứa **phần cắt** của từng segment nằm trong window (kèm trang/block) + `read_only_heading`; không gửi segment ngoài window.
>   Reference chỉ ở window đầu tiên; bỏ reference và đếm lại như 10D (cap 3 request).
> - Quote được kiểm tra theo window của chính lá đó (10D). Pick của mọi lá thành công được gộp; renderer khử trùng theo `(display_unit, risk_type)`.
> - `screening_windows_total` = số lá (kể cả chưa xử lý do hết budget và `unit_too_long`); `completed` = số lá có candidate hợp lệ;
>   `LONG_CLAUSE_WINDOWED` khi có hơn một lá. `reasoning_request_count` của item = mọi request của điều khoản (kể cả lần đếm của window cha đã chia), trừ lần bị `admit` từ chối.
> - `complete` chỉ khi mọi lá thành công, không item bị loại, không overrun và các lá phủ đủ mọi đơn vị (kiểm tra phòng thủ).
> - Giới hạn đã biết: overlap một đơn vị; điều kiện/phủ định/ngoại lệ cách quote hơn một đơn vị ở window khác không được Gemini thấy cùng lúc; điều khoản bị `title_end`
>   đọc nhầm một câu nghĩa vụ ngắn là tiêu đề (vd. `Điều 1. Bên thuê phải bồi thường\nthiệt hại ...`) thì câu đó chỉ là ngữ cảnh, không thể làm bằng chứng.

> **10F (đã làm, 2026-11-03):** `ContractClauseLimitExceeded(ValueError)` ở `contract_legal_retrieval.py` (`code = category = "contract_clause_limit_exceeded"`,
> thông điệp cũ `contract clause limit exceeded`, không chứa nội dung hợp đồng). Được raise ở `extract_contract_clauses` (khi có điều khoản thứ 21)
> và ở đầu `review_clauses_diagnosed` (trước kiểm tra danh tính, trước Query Generator, retrieval, Gemini và ScreeningBudget); không cắt xuống 20 và không
> dựng report. Lệch `contract_id` là `ValueError("MVP review clause identity or budget mismatch")` riêng, không phải lỗi giới hạn.
> **Worker/job status:** kho mã này không có worker hay job-status cho review hợp đồng (chỉ có `DocumentExtractionError.category` cho extraction
> và worker ingestion pháp lý). AI Engine cung cấp tín hiệu ổn định để worker của nhóm ánh xạ: `ContractClauseLimitExceeded.code` -> job `failed`,
> không lưu report. Không có trạng thái chia sẻ giữa các lần gọi: retry cho cùng đầu vào cho cùng kết quả, báo lỗi giới hạn lần nào cũng như nhau.
> **Hai live script:** vẫn truyền `max_reasoning_clauses` (1 và 3) như trần số điều khoản; giờ chỉ là công tắc bật/tắt. Chưa sửa vì cả hai còn bảng giá/ngân sách theo tên
> thao tác cũ (`legal_reasoning_*`) và kiểm tra route/schema SDK cũ; thao tác mới `risk_selection_*` không có trong bảng nên hook `reserve` của chính script từ chối
> lượt reasoning đầu tiên (fail closed, không vượt chi phí). Cần cập nhật riêng, có phê duyệt, trước mọi lần chạy live.
> Held-out v2: thêm hiện tượng `condition_cross_window` vào schema, README và model.
| **10C** | `ScreeningBudget` + hàng đợi phủ đủ (bỏ Top-3, bỏ bytes/4); điều khoản không có topic cũng được gọi; độ phủ report-level. | Test: 20 điều khoản đều được gọi khi đủ budget; hết budget đúng ở request 60 / token 60k / output 30.720, các điều khoản còn lại `incomplete: budget_exhausted`; không bao giờ vượt budget; thứ tự ưu tiên được giữ. |
| **10D** | `count_tokens()` là bước kiểm tra bắt buộc qua `admit` (5.4b); `counted_input_tokens` trên lỗi; bỏ reference khi chúng làm vượt trần (5.2b); lỗi provider được trừ đúng budget. Kiểm tra quote theo vùng chọn (5.1b) với `selectable` cho điều khoản một cửa sổ (tiêu đề không được chọn). | Test SDK giả lập: chưa đếm thì không generate; `admit` từ chối thì không generate; test âm của 5.1b cho trường hợp một cửa sổ. |
| **10E** | Windowing: `clause_units`, đề xuất ban đầu và hàng đợi chia (5.1c), prompt theo cửa sổ với `heading`/`selectable`, gom picks, `LONG_CLAUSE_WINDOWED`, kế toán lá. | Bộ test windowing và test kết thúc/độ phủ ở mục 8. |
| **10F** | `MAX_CLAUSES`: `ContractClauseLimitExceeded` ở cả hai nơi, tách lỗi lệch `contract_id`, test khóa hành vi. Cập nhật spec/plan/README held-out; thêm `condition_cross_window`. | Full QG. |

Sau 10F mới làm Task 11 (đã cập nhật chỉ số độ phủ).

## 8. Acceptance criteria và quality gates

**Bất biến tự động** (0 vi phạm trên mọi test):
1. `assert_closed_vocabulary` và `assert_reference_provenance` PASS cho mọi report được dựng trong test của 10B–10F.
2. Không điều khoản `incomplete` nào có `NO_RISK_EXPLANATION`. Mọi điều khoản `incomplete` đều có ít nhất một lý do. Mọi điều khoản `complete` đều có `screening_windows_completed == screening_windows_total ≥ 1` và `rejected_items == 0`.
3. Báo cáo budget: `requests_used ≤ 60`, `input_tokens_used ≤ 60.000`, `output_tokens_used ≤ 30.720` trên mọi test, kể cả khi provider lỗi giữa chừng.
4. Không lần generate nào xảy ra mà không có `count_tokens` của **đúng** prompt đó ngay trước (kiểm tra bằng SDK giả lập ghi lại thứ tự gọi).
5. Fallback tất định (`no_reasoner`, `provider_error`) không bao giờ cho `complete`.
6. Mọi quote được hiển thị nằm trong vùng chọn của cửa sổ đã sinh ra nó, và không nằm trong tiêu đề.
7. Mọi điều khoản `complete` thỏa bất biến độ phủ 5.1c-5. `LONG_CLAUSE_WINDOWED` ⇔ `screening_windows_total > 1`, độc lập với rủi ro và trạng thái.
8. `requests_used` = số lần đếm + số lần generate đã gọi (kể cả đếm trên nút cha bị chia và đếm lại khi bỏ reference).

**Test windowing bắt buộc** (điều chỉnh #3), trên `ContractClause` nhiều segment thật:
- **Phủ định**, **điều kiện**, **ngoại lệ** nằm ở đơn vị kề quote nhưng thuộc cửa sổ trước hoặc sau (trong phần overlap): Gemini giả lập nhìn thấy chúng (kiểm tra payload của cửa sổ). Phần hiển thị chứa trọn đơn vị của quote, và provenance (trang, segment, hash, offset) đúng.
- Qualifier nằm **cách hơn một đơn vị** ở cửa sổ khác: test khẳng định **giới hạn** — payload của cửa sổ chứa quote **không** có qualifier đó. Điều khoản mang `LONG_CLAUSE_WINDOWED`. Chữ hiển thị vẫn chỉ gồm catalog và nguyên văn. Đây là test ghi nhận giới hạn, không phải test cho hành vi mong muốn.
- **Dẫn chiếu xuyên cửa sổ:** risk ở cửa sổ sau dẫn chiếu `khoản 1` ở cửa sổ đầu, và dẫn chiếu `Điều N` ở điều khoản khác. Khối dẫn chiếu vẫn có đủ nguyên văn và span (`assert_reference_provenance`).
- **Overlap:** cùng một quote được chọn ở hai cửa sổ kề nhau chỉ hiển thị một lần. Quote duy nhất trong cửa sổ nhưng trùng ở nơi khác trong điều khoản → item bị loại → `incomplete: items_rejected`.
- **Không cắt đơn vị:** một đơn vị đơn lẻ vượt 2.048 token → `unit_too_long`, và không có span nào bị cắt.
- **Tiêu đề** có mặt trong mọi cửa sổ, nhưng quote nằm trong tiêu đề vẫn tuân theo quy tắc tiêu đề hiện có (G1-fix).
- **Cửa sổ thất bại ở giữa:** cửa sổ 1 OK, cửa sổ 2 timeout, cửa sổ 3 không chạy vì hết budget → picks từ cửa sổ 1 được giữ; `incomplete` với `provider_error` và `budget_exhausted`; `screening_windows_completed == 1`.

**Test kiểm tra quote theo cửa sổ (5.1b)** — mỗi trường hợp phải làm item bị loại và điều khoản `incomplete: items_rejected`, các item hợp lệ khác vẫn giữ:
- quote chỉ tồn tại ở **cửa sổ khác** (có thật trong điều khoản, đúng một lần, hash hợp lệ) → `quote_outside_window`;
- quote nằm trong **tiêu đề** (kể cả điều khoản một cửa sổ) → `quote_in_heading`;
- quote xuất hiện một lần trong vùng chọn nhưng **nhiều lần trong toàn điều khoản** → `quote_unmatched_or_ambiguous`;
- quote **nằm ngoài cửa sổ nhưng có hash hợp lệ** và vắt qua biên vùng chọn (một phần trong, một phần ngoài) → `quote_outside_window`;
- `related_quote` ở cửa sổ khác dù `focus_quote` hợp lệ → loại cả item;
- quote trong phần overlap được chấp nhận ở **cả hai** cửa sổ kề nhau (dương tính), và chỉ hiển thị một lần.

**Test kết thúc và độ phủ của chia cửa sổ (5.1c)**, với `count_tokens` giả lập theo kịch bản:
- vượt trần một lần → chia một lần → hai lá OK; overlap đúng 1 đơn vị;
- vượt trần nhiều tầng (8 đơn vị, trần ép chia tới 1 đơn vị) → số lần đếm đúng như tính tay; mọi đơn vị được phủ; thứ tự xử lý theo văn bản;
- khoảng dài 2 bị chia → hai con **không** overlap, không lặp lại (ghi lại chuỗi khoảng được đếm);
- một đơn vị đơn lẻ vượt trần ở giữa → chỉ lá đó `unit_too_long`, các lá khác vẫn chạy; điều khoản `incomplete`; không span nào bị cắt;
- hết budget giữa lúc chia → các lá còn lại tính là chưa xử lý; `requests_used` gồm mọi lần đếm của nút cha;
- **property test** với seed cố định (khoảng 200 kịch bản: độ dài đơn vị và trần ngẫu nhiên, budget đủ lớn): luôn kết thúc; số lần đếm trên mỗi đề xuất dài `n` ≤ `4n - 5` (n ≥ 2), tổng ≤ `8k`; có một kịch bản ép đúng giá trị biên `f(6) = 19`; hợp của các lá = `U[0..k)`; mọi lá là khoảng chỉ số con của cha; điểm bắt đầu của đề xuất ban đầu tăng ngặt.

**Quality gate** (không đổi so với plan): Product suite 0 failed; Legacy diagnostics đúng `3 failed, 7 passed` tại `REJECTED[1..3]`; Full = tổng của hai phần trên; Ruff, `pip check`, `git diff --check` PASS; hash file legacy không đổi.

**Phase 1 MVP READY (offline), cập nhật:** ngoài các tiêu chí cũ, cần 10A–10F PASS cùng các bất biến 1–5 và bộ test windowing ở trên. Kết luận phải ghi rõ: “Độ phủ sàng lọc và giá trị của Gemini chưa được đo trên dữ liệu thật vì chưa chạy live.”

## 9. Quyết định của tôi (người dùng có thể đổi)

- Note pháp lý bị loại **không** làm điều khoản `incomplete`, chỉ gắn `LEGAL_NOTE_REJECTED`. Lý do: phạm vi sàng lọc là rủi ro hợp đồng, còn legal evidence là phần tùy chọn.
- Budget output theo report là 30.720 (= 30 lượt generate × 1.024), dùng cơ chế giữ chỗ trước.
- Tham số `max_reasoning_clauses` được giữ trong constructor để tương thích, nhưng không còn là trần số điều khoản. Giá trị `0` vẫn có nghĩa là tắt sàng lọc Gemini (dùng trong test).
- Sàng lọc tuần tự trong report; song song hóa được hoãn.
- Tiêu đề được gắn vào mọi cửa sổ làm bối cảnh.
- Giao kèo count/generate qua cổng `admit` và `counted_input_tokens` (5.4b), thay vì tách thành hai phương thức.
- Reference chỉ được gửi ở cửa sổ đầu; bỏ reference khi chúng làm prompt vượt trần (5.2b).
- `ContractClauseLimitExceeded` là subclass của `ValueError`, nên code đang bắt `ValueError` vẫn chạy (5.7).
- Trần mỗi request có hiệu lực là giá trị nhỏ hơn giữa `reasoning_input_token_limit` của service và `max_input_tokens` của reasoner.
- Mặc định của `screening_status` là `"incomplete"`, để dữ liệu cũ hoặc thiếu trường không bao giờ được hiểu là đã sàng lọc.
- Tiêu đề không phải vùng chọn quote cho **mọi** điều khoản, kể cả điều khoản một cửa sổ (5.1b).
- Chia cửa sổ theo hàng đợi LIFO, chia đôi; overlap 1 đơn vị chỉ khi khoảng dài ≥ 3 (5.1c).
- Lần đếm trên nút cha bị chia chỉ tính vào request, không tính vào input token (vì không generate).

## 10. Rủi ro còn lại và việc hoãn

- **Giới hạn windowing** ở 5.3; chỉ đo được trên held-out có hiện tượng `condition_cross_window`.
- **Chi phí cố định của prompt:** catalog chiếm khoảng 1.100 token trong giới hạn 2.048, nên mỗi cửa sổ chỉ còn khoảng 900 token cho văn bản. Điều khoản dài sẽ cần nhiều cửa sổ. Cân nhắc sau MVP: prompt caching, hoặc nâng giới hạn mỗi request.
- **Độ trễ** khoảng 3 phút mỗi report ở 15 RPM; phụ thuộc cấu hình runtime và quota thật.
- **Budget theo process**, chưa phải quota dùng chung giữa nhiều worker (giống ghi chú rate limit hiện có).
- **Hoãn:** batching (B), lọc trước (C), song song hóa trong report, nâng `MAX_CLAUSES`, prompt caching.
