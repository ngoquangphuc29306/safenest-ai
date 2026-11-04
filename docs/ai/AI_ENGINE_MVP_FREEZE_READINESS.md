# AI Engine MVP freeze: live smoke test Điều 4

Trạng thái: **`MVP_READY_WITH_LIMITATIONS`**. API owner đã phê duyệt riêng lượt smoke test. Gemini trả output có cấu trúc, nhưng deterministic validator từ chối risk có diễn giải sai chủ thể; không có legal observation nào được đưa vào report từ lượt này.

## Preflight

- Điều 4 từ artifacts private của hợp đồng 2.0/2.2: clause, OCR run, hai page image hashes, source segments, offsets và source identity khớp bản lưu. Query lineage liên kết cùng contract/OCR/clause/source identity; rewrite depth = 0.
- Artifacts gốc ghi nhận Source-Checked Context PASS; selector hiện tại chọn 2 excerpts thực chất (212 và 155 ký tự), cùng chứa chủ đề thuê/chấm dứt, không phải heading đơn lẻ. Provenance và namespace được kiểm tra trong preflight. Trạng thái hiệu lực/phạm vi áp dụng vẫn chưa xác minh.
- Model `gemini-3.5-flash-lite`, Developer API v1beta; giới hạn 2048 input tokens, 1024 output tokens, timeout 30 giây. Runner chỉ một attempt cho mỗi operation, không retry/fallback.
- Preflight riêng tư: `backend/tests/fixtures/contracts/review_output/2.0-2.2/final_rag_retest/freeze20261101a/`. Lần khởi động `freeze20261101b` dừng trước API vì biến model reasoning chưa được cấu hình. Lượt live đã phê duyệt dùng model cố định chỉ trong tiến trình, artifacts riêng tư ở `freeze20261101c/`. Quyết định human review vẫn để trống.

## Ngân sách và kết quả

| Mục | Trạng thái |
|---|---|
| API requests đã dùng | 2: 1 count_tokens + 1 generate_content; 0 retry |
| Ngân sách đã phê duyệt | Tối đa 2 requests; 1 clause; trần 0,005 USD |
| Gemini response | HTTP accepted, `finish_reason=STOP`, 877 input tokens, 908 output tokens; 3 risks, 3 questions, 2 legal notes, candidate `uncertain` |
| Thời gian và chi phí | 5.069 ms; ước tính generation 0,0025331 USD, kể cả count_tokens ở mức bảo thủ 0,0027962 USD |
| Validation | FAIL: `reasoning_contract_actor_narrowed`. Risk chấm dứt trích câu có chủ thể đối xứng nhưng phần diễn giải thu hẹp thành một phía. Đây là output sai được guard từ chối đúng; không nới validator và không retry. |
| RAG legal observations | 2 notes được đề xuất, quote/reference index khớp hai excerpts đã gửi; 0 được chấp nhận vì validation dừng ở risk. Kiểm tra riêng phạm vi diễn giải cho thấy ít nhất một note còn thiếu qualifier; không được coi là nội dung pháp lý đã xác minh. |
| Fallback | AI Engine hiện có `deterministic_fallback` khi reasoning validation thất bại; live runner này chỉ ghi diagnostic, không tạo lại report đầy đủ. |
| Tests | Targeted 30 PASS; full backend 816 PASS; Ruff, `pip check`, `git diff --check` PASS |

## Giới hạn demo và modules cần giữ

Human Review trước đó chỉ đánh giá sơ bộ “Đủ điều kiện sau khi sửa”, chưa phê duyệt tính đúng đắn pháp lý. Gemini có đặt câu hỏi chứa cả mốc 30 ngày và sự thống nhất, cùng câu hỏi về hao mòn tự nhiên; tuy nhiên một risk gán sai chủ thể nên cả proposal không được dùng. Tài liệu tham khảo phải giữ nhãn “Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng.” Contract-only fallback vẫn cần thiết khi observation không đủ căn cứ. Lượt này chứng minh đường API và guard hoạt động, chưa chứng minh legal note ổn định hay độ chính xác pháp lý.

Giữ Gemini OCR, clause segmentation, Query Generator v1, Gemini Embedding 2, Hybrid Retrieval, Self-Correction, Source-Checked Context, Gemini Legal Reasoning, deterministic validators và Risk Report. Planner v1 tiếp tục là mặc định; các prototype v2 hiện có giữ để cleanup riêng.
