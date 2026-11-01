# AI Engine live MVP readiness

**Trạng thái:** Luồng nội bộ đã gọi Gemini Query Generator v1, Gemini Embedding 2, Supabase Hybrid Retrieval và Gemini Legal Reasoning thật trên một Điều 6 thuộc bộ development đã xác minh nguồn. Báo cáo hiện có **2 rủi ro dựa trên hợp đồng** được Gemini đề xuất và backend đối chiếu exact quote; trạng thái `gemini_partial_source_checked`, cần người đánh giá nội dung. Retrieval chưa cung cấp `ValidatedEvidence`, nên **không có nhận xét hoặc citation pháp luật** trong kết quả.

## Triển khai

- `gemini_legal_reasoning.py`: JSON Schema nhỏ, Developer API v1beta, một token preflight và một generation cho mỗi clause, SDK/application retries bằng 0, cấu hình model qua environment. Candidate được Pydantic kiểm tra; Gemini không cấp source hash, offset, citation ID hoặc document ID.
- `legal_reasoning_mvp.py` và `mvp_contract_review.py`: bind exact quote duy nhất vào source segment và hash, kiểm tra qualifier bằng validator hiện có, chặn tiền giả định pháp lý và số không có trong nguồn, chỉ nhận legal note nếu quote xuất hiện trong `ValidatedEvidence`. Lỗi provider/output dùng fallback deterministic với mã lỗi an toàn. `uncertain` có thể giữ riêng các rủi ro được source-grounded dưới cờ cần review; không tự phê duyệt tính đúng đắn hoặc độ đầy đủ.
- Generator v1 giữ nguyên taxonomy. Query được phép đi retrieval khi chủ đề của **chính query** khớp issue có nguồn; query không khớp bị chặn. Một live run chỉ lấy tối đa một query và tối đa một lần rewrite/retrieval lại; query còn lại được đánh dấu chưa truy xuất.
- `run_ai_engine_live_mvp.py` dùng đúng clause, OCR run và source hashes đã human review, manifest/namespace DEVELOPMENT được kiểm tra hash, model Embedding 2 đúng 768 chiều. Runner kiểm tra Supabase host/namespace row, chỉ dùng RPC và bảng đọc. Giới hạn mỗi run: tối đa **8 Gemini requests**, một clause, một retrieval query, một rewrite, 2048/384 query tokens và 2048/1024 reasoning tokens, SDK/runtime retry 0, ngân sách chi phí Gemini ước tính tối đa **0,02 USD**. Giá ước tính dựa trên [Google Developer API Standard pricing](https://ai.google.dev/gemini-api/docs/pricing), không gồm chi phí Supabase.

## Bằng chứng live

| Lượt | Gemini requests | Kết quả |
|---|---:|---|
| 1 | 2 | HTTP generation thành công; output không qua validation Generator v1, không retrieval. |
| 2 | 4 | Generator v1 tạo 3 query, nhưng chốt query cấp clause cũ chặn cả ba khi một số issue tags không khớp nguồn. Reasoning trả `uncertain`. |
| 3 | 2 | Generator v1 trả legal identifier không có nguồn, bị chặn đúng; không retrieval. |
| Replay của response Gemini thật từ lượt 2 | 6 | 2 lần Embedding 2 token preflight và 2 lần embed; 2 lượt Supabase retrieval, tổng 80 candidates, 10 expanded contexts, **0 `ValidatedEvidence`**. Gemini reasoning generation thành công, trả `uncertain`; 2 risk quotes bind duy nhất vào OCR sau revalidation offline. |

Tổng cộng **14 Gemini requests** trong bốn lượt, không có retry tự động. Telemetry ghi 4.354 input-token events và 1.250 output-token events; input của `count_tokens` và generation có thể lặp lại cùng prompt, vì vậy đây không phải tổng billable tokens độc lập. Chi phí Gemini ước tính từ runtime là **0,004409 USD** theo giá Standard; giá thực tế phụ thuộc tier và cách tính `count_tokens`. Mỗi lượt có trần riêng; số 0,02 USD không phải trần cộng dồn cho cả bốn lượt. Không chạy lại OCR. Không ghi dữ liệu vào Supabase.

Raw output, report và ledger của từng lượt nằm trong private Git-ignored `backend/tests/fixtures/contracts/review_output/3.0-3.1-3.2/`. Bản đối chiếu cuối là `ai_engine_live_mvp_dieu6_20261101_replay_live_reconciled_result.json`; `reasoning_human_review.json` để trống quyết định. Replay dùng response Gemini thật đã lưu và **0 API calls thêm** cho bước reconciliation.

## Mức sẵn sàng và giới hạn

- AI Engine hiện giải thích điều khoản và nêu câu hỏi cần làm rõ bằng Gemini thật, có source spans; Gemini candidate vẫn là **partial**, chưa được human review về ngữ nghĩa hoặc whole-clause completeness.
- Hybrid Retrieval hoạt động trên project DEVELOPMENT và trả candidates, nhưng không có nguồn vượt qua eligibility gate hiện hành. Không nâng candidates thành tài liệu tham khảo hoặc kết luận pháp lý. Trạng thái pháp luật vẫn là **“Chưa xác minh hiệu lực pháp lý”**.
- Generator v1 có biến động giữa các lượt: một output không hợp lệ, một output hợp lệ và một output có legal identifier bị chặn. Đây là giới hạn demo cần quan sát; không lặp request tự động để tìm output thuận lợi.
- DTO này thuộc AI Engine nội bộ. Frontend, review API, worker, authentication và report persistence nằm ngoài nhiệm vụ.

## Kiểm tra offline

Mocked tests kiểm tra JSON Schema/Pydantic, source quote và hash, citation index giả, fallback, partial reasoning, một lần rewrite và query cap. **35 targeted tests** và **784 backend tests** đạt; có một cảnh báo deprecation của Starlette/TestClient. Ruff toàn backend, `pip check` và `git diff --check` đều đạt. Các test dùng mock; số liệu live ở bảng trên đến từ các API thật.
