# Cloud-4I — Độ tin cậy sàng lọc AI trước release (2026-11-10)

**Verdict: `CLOUD_4I_PARTIAL`.** Nguyên nhân Điều 6 đã được khoanh vùng bằng bằng chứng nhưng **chưa xác định được ràng buộc cụ thể bị vi phạm** (phản hồi thô không được lưu ở đâu cả). Theo đúng yêu cầu "chỉ sửa khi tái hiện được", tôi **không sửa hành vi**; chỉ thêm diagnostic không chứa nội dung để lần chạy thật kế tiếp trả lời dứt điểm. Chỉ offline: không gọi Gemini, không chạy worker, không tạo review, không migration/RLS, không sửa corpus/model/quota/`.env`, không commit/push.

## 1. Nguyên nhân có bằng chứng

### Điều 6 — `provider_invalid_response`
Mã (`gemini_legal_reasoning.generate_selection`): lỗi này **chỉ** phát sinh khi `finish_reason == STOP` rồi `RiskSelectionCandidate.model_validate_json(text)` thất bại. Mọi finish reason khác (MAX_TOKENS, SAFETY…) ra mã `generation_not_complete`; lỗi HTTP ra mã provider khác.

Telemetry ba lần chạy live (cùng PDF):
| Lần chạy | Input Điều 6 | Output | Kết quả |
|---|---:|---:|---|
| Cloud-4G.2 (không có tài liệu tham khảo vì một lần đọc DB lỗi) | 733 token | 145 | complete |
| Cloud-4H.1 (có tài liệu tham khảo) | 1.026 | 450 | `provider_invalid_response` |
| Cloud-4H.3b (có tài liệu tham khảo) | 1.026 | 450 | `provider_invalid_response` |

**Đã loại trừ:** MAX_TOKENS (450 < 1.024 và finish phải là STOP), safety/finish reason, lỗi HTTP/timeout, lỗi mapping Ledger (Ledger ghi đúng `incomplete`).
**Còn lại:** phản hồi rỗng, JSON hỏng, hoặc sai schema Pydantic.
**Tương quan mạnh, chưa phải nguyên nhân đã xác minh:** lỗi chỉ xuất hiện khi prompt có tài liệu tham khảo, và lặp lại y hệt (cùng 1.026 → 450 token). Schema gửi cho Gemini không mang các giới hạn mà Pydantic áp sau đó (≤ 4 `items`, `focus_quote` ≤ 200 ký tự, ≤ 2 `related_quotes`, ≤ 2 `legal_notes`, `exact_quote` 8–500 ký tự, `reference_index` 0–1), và prompt cũng không nêu các giới hạn này. Giả thuyết hợp lý nhất là một giới hạn ở `legal_notes` hoặc số `items` bị vượt — **chưa chứng minh**.

### Điều 3 — HTTP 503
Lỗi tạm thời của Gemini ở lần sinh duy nhất. Sàng lọc cố ý `max_attempts=1` (docstring: "no SDK or application retry"); ngân sách tính theo 2–3 request mỗi cửa sổ.

### Preamble — `unclassified`
Không xác định được từ bằng chứng hiện có: văn bản OCR không được lưu, telemetry không có hình dạng dòng.

## 2. Tệp đã thay đổi
| Tệp | Thay đổi |
|---|---|
| `backend/app/integrations/ai/gemini_legal_reasoning.py` | `invalid_response_codes()` + sự kiện telemetry `screening_invalid_response` (mã dạng `empty_response`, `json_invalid`, `items.too_long`, `legal_notes.exact_quote.string_too_long`; chỉ tên trường cố định và loại lỗi Pydantic, không có giá trị, không có khóa lạ) |
| `backend/app/services/coverage_preamble.py` | `preamble_line_shapes()`: đếm dòng theo bộ nhận diện; dòng không khớp chỉ mô tả bằng nhóm độ dài, có chữ số, có dấu hai chấm |
| `backend/app/integrations/ai/real_legal_rag_adapter.py` | ghi sự kiện `preamble_shape` |
| `backend/app/tests/ai/test_cloud4i_screening_diagnostics.py` | mới, 27 test |

**Không đổi:** prompt, schema gửi Gemini, giới hạn Pydantic, `max_output_tokens`, số request, retry, ngân sách 24, phân loại preamble, Ledger, API contract.

## 3. Kết quả test
- Mới **27/27**: phản hồi rỗng; JSON hỏng; văn bản tự do; sai schema (quá số item, quote quá dài, thiếu trường, enum sai, khóa lạ, quá số ghi chú, chỉ số tham chiếu sai); MAX_TOKENS ra mã khác và không bị parse; HTTP 503 và timeout được phân loại, đúng 1 lần sinh; phản hồi hợp lệ không sinh diagnostic; điều khoản lỗi là `incomplete` còn điều khoản khác không bị ảnh hưởng; mã diagnostic không chứa nội dung và qua được bộ lọc telemetry; hình dạng preamble.
  "Điều khoản dài" đã có sẵn ở `test_clause_screening.py` / `test_gemini_risk_selection.py`; tôi không viết lại.
- Toàn bộ backend: **3.733 đạt, 20 bỏ qua, 3 lỗi** — đúng ba lỗi baseline `test_legal_reasoning_risk_heldout` (có trên `HEAD` sạch). Không có regression mới.
- `ruff`, `git diff --check` sạch.

## 4. Ảnh hưởng chất lượng
Không. Báo cáo sinh ra giống hệt trước (không đổi prompt hay validation). Ledger với hợp đồng mẫu dự kiến vẫn 6/8 hoặc 7/8 tùy lỗi 5xx; Điều 6 dự kiến vẫn incomplete cho tới khi biết mã diagnostic.

## 5. Đề xuất chưa triển khai (cần chủ dự án duyệt)
**A. Sửa Điều 6 — sau khi có mã diagnostic.** Tùy mã:
- `legal_notes.*`: ghi chú pháp luật là tùy chọn và hiện không được hiển thị khi nguồn chưa xác minh; có thể loại riêng ghi chú sai mà giữ `items` hợp lệ (vẫn qua toàn bộ kiểm tra trích dẫn). Đây là thay đổi guardrail có chủ đích, cần duyệt.
- `items.too_long` / `*.string_too_long`: nêu giới hạn trong prompt. Đổi prompt ảnh hưởng mọi điều khoản ⇒ cần một lần chạy kiểm chứng.
- Thêm `maxItems`/`maxLength` vào schema gửi Gemini: **không khuyến nghị khi chưa thử** — schema OCR của dự án đã phải bỏ các từ khóa này; từ khóa không được hỗ trợ có thể làm mọi lời sàng lọc lỗi 400.

**B. Retry sàng lọc cho lỗi tạm thời.** Tối đa 2 lần sinh, chỉ với 408/5xx/timeout/lỗi mạng (không retry `provider_invalid_response`), mỗi lần qua limiter và `ScreeningBudget`.
- Request tối đa tăng thêm: +1 mỗi cửa sổ ⇒ hợp đồng 8 điều khoản: 16 → tối đa 24, **chạm đúng trần 24**; nếu có thêm lần đếm lại do bỏ tài liệu tham khảo thì điều khoản cuối có thể thành `unprocessed`. Slot inference 3.5-flash-lite: 8 → tối đa 16 > 15 RPM ⇒ có thể chờ limiter tới 60 s.
- Cần sửa `cap` trong `clause_screening` và kế toán `ScreeningBudget`; chưa làm vì đổi chính sách request cần phê duyệt.

**C. Preamble.** Chờ sự kiện `preamble_shape` từ lần chạy thật rồi mới quyết định có thêm mẫu dòng hay không. Không hạ validation.

## 6. Rủi ro / chi phí
- Thay đổi lần này: 0 request thêm, 0 token thêm; thêm tối đa 2 dòng telemetry mỗi review.
- Diagnostic chỉ ghi khi bật `SAFENEST_AI_TELEMETRY_DIR`.
- Rủi ro tồn tại như Cloud-4H.3b: 2/8 incomplete, không theo dõi RPD, một worker, embedding 1 attempt.

## 7. Khuyến nghị release
- **Đã sửa:** không có lỗi hành vi nào. **Đã thêm:** khả năng chẩn đoán cho Điều 6 và preamble.
- **Chưa tái hiện được:** ràng buộc cụ thể làm hỏng Điều 6; dòng preamble không khớp.
- **Số request inference:** không đổi.
- **Có cần live verification nữa không:** không cần để release bản này (không đổi hành vi). Lần review thật đầu tiên có bật telemetry sẽ tự cho mã diagnostic — có thể là chính buổi demo thử.
- **Có thể commit và deploy demo với giới hạn hiện tại:** có, với điều kiện trình bày rõ báo cáo ở trạng thái `needs_attention` và có điều khoản "chưa sàng lọc xong". Hệ thống không báo sai: điều khoản lỗi luôn hiển thị là incomplete.
