# AI Engine — Final RAG output contract validation

## Nguyên nhân rejection trong live retest

Raw proposal private của `raglive20261101b` có Pydantic structure hợp lệ. Legal note dùng `reference_index=1` trỏ đúng excerpt đã gửi; `exact_quote` là một chuỗi con chính xác của excerpt đó. Lỗi `reasoning_reference_quote_invalid` xuất hiện vì validator cũ còn yêu cầu lặp toàn bộ `exact_quote` trong trường `observation`. Gemini viết `observation` dưới dạng diễn giải, nên không đạt điều kiện lặp văn bản. Không có chứng cứ về quote bịa, sai index, identifier hay số liệu bịa trong note này.

## Output contract sau sửa

- `exact_quote` phải khớp nguyên văn excerpt tại `reference_index` hợp lệ. Backend tiếp tục lấy document ID, source hash, scope, span và trạng thái nguồn từ reference đã gửi; Gemini không được tự cấp metadata hoặc quyền citation.
- `observation` là diễn giải tiếng Việt, không phải bản sao quote. Validator tiếp tục từ chối legal identifier, số liệu và tiền đề pháp lý không được excerpt hỗ trợ.
- Guard tất định mới kiểm tra các thay đổi phạm vi có thể phát hiện: đổi chủ thể hoặc hành động, biến cấm đoán thành quyền, bỏ thời hạn thuê, bỏ ngoại lệ hoặc đích dẫn chiếu của ngoại lệ, thêm mốc thời gian không có nguồn, và khẳng định áp dụng chung khi nguồn có giới hạn. Quote cũng bị từ chối nếu cắt mất một điều kiện trong cùng câu nguồn. Các cách diễn đạt tương đương được phép ở những cue được hỗ trợ, chẳng hạn “chủ nhà” thay cho “bên cho thuê”.
- Observation được chấp nhận vẫn là `source_checked_reference`, mang nhãn **“Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng.”** Report gắn `LEGAL_OBSERVATION_REQUIRES_HUMAN_REVIEW`; điều này không nâng context thành `ValidatedEvidence` hay phê duyệt tính đúng đắn pháp lý.

## Replay và giới hạn diễn giải

**Replay offline** dùng đúng raw proposal, clause, issues và hai excerpts đã gửi trong live retest. Kết quả: 3 contract risks qua source grounding; 1 legal observation qua kiểm tra cấu trúc, quote, reference binding và các guard tất định mới. Không có Gemini, Embedding hoặc Supabase request mới. Raw response gốc không bị sửa.

Với note về quyền đơn phương chấm dứt, diễn giải vẫn nêu chủ thể bên cho thuê, giới hạn **trong thời hạn thuê**, trạng thái **không được**, hành động chấm dứt/thu hồi, và ngoại lệ dẫn tới **khoản 2**. Cụm phụ “theo thỏa thuận trong hợp đồng” của quote không được diễn giải lặp nguyên văn; mức độ tương đương và phạm vi áp dụng của nó cần human review. Quote khớp nguồn chỉ chứng minh grounding của đoạn trích, không chứng minh quy định có hiệu lực hoặc áp dụng cho hợp đồng cụ thể.

Trường hợp tiếp tục bị từ chối gồm quote không có trong excerpt hoặc cắt mất qualifier ở cùng câu; index ngoài danh sách đã gửi; chủ thể/hành động không có trong quote; bỏ điều kiện thời gian, ngoại lệ hoặc mốc dẫn chiếu; khẳng định áp dụng chung; identifier, số liệu hoặc tiền đề không được nguồn hỗ trợ. Guard tất định không thể chứng minh đầy đủ tính đúng đắn ngữ nghĩa của mọi paraphrase; quyết định human review vẫn để trống.

## Bộ chọn excerpt và kiểm thử

Replay trên saved source-checked references chọn **2 excerpts substantive**, loại heading cấu trúc, giữ Top-K=2 và toàn bộ provenance gốc. Raw proposal live được kiểm tra với **cặp excerpts thực sự đã gửi lúc live**, trong đó excerpt đầu là heading Điều và excerpt thứ hai là đoạn substantive. Không chuyển raw proposal sang cặp reference mới vì index đã thay đổi.

Targeted tests: **38 passed**, gồm raw proposal private và các ca tổng hợp về qualifier, unsupported claim, provenance, actor paraphrase và human-review flag. Full backend suite: **811 passed, 1 cảnh báo deprecation từ Starlette/TestClient**. Ruff, `pip check` và `git diff --check`: **PASS**; Git chỉ báo cảnh báo chuyển line ending CRLF ở các file local khác.

Trong phạm vi output contract, rejection kỹ thuật đã được xử lý offline. Demo vẫn cần human review cho tính hữu ích và đúng đắn pháp lý; một lần live trên cặp excerpts mới chưa được thực hiện hoặc suy diễn từ replay này. Các OCR/retrieval blockers khác không nằm trong kết luận này.
