# SAFENEST AI — Human Review fixes

## Ba vấn đề đã xử lý

1. **Chấm dứt hợp đồng:** Gemini vẫn nhận toàn bộ source segments của điều khoản, gồm câu về báo trước và sự thống nhất. Prompt nay yêu cầu đọc câu liền kề, giữ chủ thể trung lập và hỏi liệu thủ tục báo trước có áp dụng cho tình huống vi phạm hay không. Validator từ chối risk thu hẹp “bên nào / bên còn lại” thành một phía; với Điều 4 đã lưu, nó yêu cầu câu hỏi nhắc cả thời hạn báo trước và sự thống nhất. Không mặc định hai quy định luôn áp dụng cùng nhau.
2. **Tiền đặt cọc:** Prompt nêu hao mòn/khấu trừ là điểm cần hỏi khi hợp đồng không ghi. Guard chỉ cho giữ suy luận về hao mòn nếu lời nhận xét là khả năng có điều kiện và có câu hỏi làm rõ; khẳng định hao mòn đã bị khấu trừ bị từ chối. Điều kiện hoàn cọc vẫn được giữ bằng exact source quote.
3. **Ngoại lệ pháp luật:** Khi excerpt chỉ dẫn chiếu ngoại lệ khoản 2 mà không chứa nội dung khoản 2, legal observation phải nói rõ giới hạn đó. Guard từ chối việc mô tả nội dung ngoại lệ không có nguồn, kể cả khi kèm câu “chưa có nội dung”. Reference binding, nhãn “Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng.” và `ValidatedEvidence` policy giữ nguyên.

## File thay đổi

- `backend/app/integrations/ai/gemini_legal_reasoning.py`: hướng dẫn prompt hẹp cho ba vấn đề trên.
- `backend/app/services/legal_reasoning_mvp.py`: guard tất định cho chủ thể, điều kiện chấm dứt, suy luận hao mòn và ngoại lệ được dẫn chiếu.
- `backend/app/tests/ai/test_gemini_legal_reasoning_mvp.py`: regression từ Điều 4 saved artifact, prompt với đầy đủ source, quote/hash/reference, và synthetic cases cho từng lỗi.
- `docs/ai/AI_ENGINE_HUMAN_REVIEW.md` và bản private Git-ignored: cập nhật trạng thái kỹ thuật, giữ quyết định sơ bộ của người review và các ô đánh giá chi tiết chưa chấm.

## Kiểm chứng và giới hạn

Replay **offline** của raw Gemini response cũ hiện bị từ chối do risk gán chủ thể một phía; khi sửa điểm đó, validator phát hiện thiếu câu hỏi về báo trước 30 ngày và sự thống nhất, rồi thiếu nêu giới hạn ngoại lệ khoản 2. Một biến thể **tổng hợp** có wording thận trọng qua validation, giữ source spans, hashes, reference identity và nhãn chưa xác minh. Raw artifact không bị chỉnh sửa. Các test chứng minh hành vi guard, không chứng minh Gemini live sẽ luôn viết đúng.

- Targeted tests: **45 passed**.
- Full backend suite: **816 passed**, 1 cảnh báo deprecation của Starlette/TestClient.
- Ruff, `pip check`, `git diff --check`: **PASS**; Git chỉ cảnh báo line ending CRLF ở các file local khác.

**Cần người đánh giá:** việc hai câu về chấm dứt liên hệ ra sao trong hợp đồng; tính phù hợp của câu hỏi về hao mòn; nội dung ngoại lệ khoản 2, hiệu lực và phạm vi áp dụng của tài liệu pháp luật; tính hữu ích/đúng đắn của output mới. Quyết định Human Review hiện là **“Đủ điều kiện sau khi sửa”**, đánh giá sơ bộ, chưa phê duyệt tính đúng đắn pháp lý.

**Demo:** chưa phát hiện thêm blocker hạ tầng trong phạm vi sửa này. Lượt live trước không đạt các guard mới; do không gọi Gemini trong nhiệm vụ này, chưa xác nhận Gemini thật sẽ tạo một legal observation hợp lệ sau sửa. Fallback contract-only vẫn có khi output bị từ chối, nên phần pháp luật tham khảo trong demo chưa được bảo đảm.
