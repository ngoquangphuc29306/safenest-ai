# Legal Reasoning MVP readiness

**Phạm vi:** AI Engine nội bộ. Không phải HTTP report theo `AI_INTERFACE_CONTRACT.md` và chưa được human review về tính đúng đắn pháp lý.

## Tích hợp đã có

- `MvpContractReviewService` tái sử dụng clause extraction, Generator v1 và Hybrid Retrieval. Bước self-correction chỉ chấm điểm mức liên quan theo heuristic và truy xuất lại tối đa một lần với cụm từ lấy nguyên văn từ clause.
- `legal_reasoning_mvp.py` tạo giải thích dễ hiểu, rủi ro tiềm ẩn, lý do và câu hỏi nên hỏi chủ trọ. Mỗi rủi ro gắn với một source span chính xác (trang, block, offsets, source hash); nhãn issue không khớp nguồn không tạo rủi ro.
- `MvpContractRiskItem` tách `potential_risks` có basis `contract_text` khỏi `legal_references` và `legal_context_status`. Chỉ kết quả đã qua `validate_expanded_evidence()` mới vào danh sách tài liệu tham khảo; mọi tài liệu vẫn mang nhãn **“Chưa xác minh hiệu lực pháp lý”**. Không có evidence thì báo chỉ có nhận xét dựa trên hợp đồng, không tạo quy định pháp luật.
- Generator v1 không có liên kết query → issue. Nếu có issue suggestion không khớp nguồn, các query cấp clause bị chặn và ghi `QUERY_ISSUE_BINDING_UNRESOLVED`; rủi ro của issue đã khớp nguồn vẫn được giữ để người dùng hỏi rõ.
- Reasoning và report builder dùng mẫu câu xác định, không gọi thêm Gemini. Ngân sách mới: **0 AI requests, 0 tokens** ngoài Generator v1 và embedding/retrieval hiện có.

## Kiểm thử offline

- Mock end-to-end: nhiều issues, nguồn truy xuất được kiểm chứng, không có nguồn, candidate chưa được kiểm chứng, OCR blocker, issue vừa khớp vừa không khớp nguồn, và tối đa một lần retrieval lại.
- Test source span nhiều trang xác nhận page/block/offset/hash của rủi ro; test issue không khớp nguồn xác nhận không tạo rủi ro.
- Targeted AI Engine: **15 passed**. Full backend: **776 passed**, một cảnh báo deprecation của Starlette/TestClient. Ruff toàn backend, `pip check` và `git diff --check` đều đạt. Tất cả kiểm thử dùng mock; **0 Gemini, 0 Embedding API, 0 Supabase calls**.

## Giới hạn

- Risk statements là gợi ý cần làm rõ từ nguyên văn, không phải kết luận điều khoản trái pháp luật. Quy tắc nhận diện dựa vào cụm từ nguồn và có thể bỏ sót cách diễn đạt khác; whole-clause completeness chưa được xác nhận.
- Heuristic document grading chưa phải đánh giá pháp lý. `ValidatedEvidence` chứng minh nguồn truy xuất đủ điều kiện kỹ thuật, chưa xác nhận hiệu lực hoặc phạm vi áp dụng của văn bản.
- DTO này thuộc AI Engine nội bộ; việc chuyển sang Tier 2 review report công khai cần bước mapping và validation riêng. Chưa có kiểm chứng live trong nhiệm vụ này.
