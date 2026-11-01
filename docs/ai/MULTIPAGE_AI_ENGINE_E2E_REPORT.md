# Multi-page AI Engine E2E — 2.0/2.2

**Trạng thái:** Live E2E đã chạy sau phê duyệt riêng của API owner, trên đúng hai ảnh private. Có 10/38 Gemini requests và Supabase retrieval đọc thật. Báo cáo có phân tích điều khoản dựa trên hợp đồng; phần thông tin pháp luật tham khảo chưa được Gemini sử dụng trong legal observations.

## Preflight và đầu vào

- Hai JPEG private được kiểm tra trực quan: ảnh mở đầu có tiêu đề hợp đồng và Điều 1; ảnh tiếp theo có số trang in **2**, tiếp nối Điều 2 rồi đến Điều 3. Mapping dùng cho phép thử là trang 1 → trang 2 theo nội dung trang, không suy ra từ tên file. Không thấy ảnh 2.1 trong private fixtures.
- `ContractImageBatch` có `order_confirmed=True`, `expected_page_count=2`, mỗi trang mang SHA-256 và private reference riêng. Manifest offline có hash và contract ID trong `backend/tests/fixtures/contracts/review_output/2.0-2.2/preparation.json` (Git-ignored). Không đưa nội dung ảnh, OCR hoặc thông tin cá nhân vào tài liệu này.
- Namespace DEVELOPMENT được đối chiếu với manifest và project row lúc live: host `fntbymywgrjrdghqmixp.supabase.co`, Embedding 2, 768 chiều. OCR dùng `gemini-3.1-flash-lite`; Query/Reasoning dùng `gemini-3.5-flash-lite`. Không in credential.
- Lần khởi chạy đầu dừng ở preflight cấu hình Reasoning model trước mọi API call. Runner được sửa để dùng model 3.5 đã phê duyệt, đồng thời chặn biến model có giá trị khác. Lần chạy sau dùng cùng ngân sách đã duyệt.

## Runner và ngân sách đề nghị

`backend/scripts/run_multipage_ai_engine_e2e.py` mặc định chỉ chuẩn bị offline. Cờ `--execute-live-authorized` mở live run sau phê duyệt. Runner dùng OCR mới cho cả hai trang, lưu OCR/clauses vào private directory trước khi phân tích; nếu có hơn 5 clauses/fragments, dừng trước query generation. Các clauses có blockers được giữ nguyên trong report. Trần 5 đã bao phủ fragment đầu trang 2 chưa ghép được với Điều 2 ở cuối trang 1.

| Giới hạn | Giá trị |
|---|---:|
| Trang OCR / clauses tối đa | 2 / 5 |
| Query retrieval mỗi clause / rewrite | 1 / tối đa 1 |
| Clauses gọi Gemini Reasoning / context Top-K | 3 / 2 |
| Gemini requests tối đa | 38 = 2 OCR + 10 query + 20 embedding + 6 reasoning |
| OCR output / query input-output / reasoning input-output | 8.192 / 2.048–384 / 2.048–1.024 tokens |
| Timeout / SDK và application retries | 30.000 ms / 0 |
| Ước tính token-cap Standard / cost reservation cap | khoảng 0,0827 USD / 0,12 USD |

Ước tính dùng [bảng giá Gemini Developer API Standard](https://ai.google.dev/gemini-api/docs/pricing): OCR 3.1 Flash-Lite 0,25 USD/triệu input và 1,50 USD/triệu output; Query/Reasoning 3.5 Flash-Lite 0,30 và 2,50 USD/triệu; Embedding 2 text 0,20 USD/triệu. Count-token được dự trù như một request có input tương ứng để bảo thủ. Input ảnh OCR chưa có token count thực tế, nên 0,12 USD là **trần dự toán của runner**, không phải cam kết về hóa đơn Google; chi phí Supabase không nằm trong dự toán. Ledger JSONL được flush và fsync trước từng Gemini request. Không có retry tự động; Supabase repository cũng đặt một attempt.

## Kết quả live

| Chỉ số | Kết quả |
|---|---:|
| Trang OCR thành công / thất bại | 2 / 0 |
| OCR uncertainty spans / chất lượng | 19 / `degraded`; provider không cho confidence số |
| Clause fragments phát hiện / đủ điều kiện thử Query Generator | 5 / 2 |
| Clauses có query generation thật / có retrieval thật / Gemini Reasoning thật | 2 / 1 / 1 |
| Queries sinh / thực sự truy xuất / bị giới hạn query cap | 3 / 1 / 2 |
| Retrieved candidates / expanded contexts | 40 / 5 |
| Source-Checked Context PASS / FAIL | 5 / 0 |
| `ValidatedEvidence` / legal observations | 0 / 0 |
| Gemini risks / exact spans đối chiếu OCR thành công | 3 / 3 |
| Gemini requests / trần | 10 / 38 |
| Input-token events / output-token events | 4.993 / 2.818 |
| Chi phí Gemini Standard ước tính từ generation và embedding | 0,006019 USD |

Hai trang OCR có hash khớp đúng hai ảnh đầu vào. Ba fragments đầu có OCR/boundary/continuation blockers; Điều 2 bị tách qua ranh giới hai trang và **không được tự ghép**. Một clause đủ điều kiện bị Query Generator từ chối vì đề xuất legal identifier không có trong nguồn. Clause còn lại sinh 3 queries: 1 đi retrieval, 2 ghi `budget_blocked`; Gemini Reasoning trả `uncertain` và tạo 3 rủi ro dựa trên hợp đồng. Cả 3 exact spans khớp OCR source segments, offsets và hashes; human semantic correctness và whole-clause completeness vẫn để trống.

Năm expanded contexts đều PASS kiểm tra nguồn tối thiểu, tạo 24 reference fragments trong report; tối đa 2 excerpts được đưa cho Gemini Reasoning. Không context nào đạt `ValidatedEvidence`. Một context có blocker `HEADING_ONLY_CONTEXT`; artifact chỉ ghi tổng hợp blocker, chưa đủ chi tiết để xác định từng điều kiện citation của bốn context còn lại. Gemini không tạo legal observation từ context; report gắn `REFERENCE_CONTEXT_UNUSED` và trạng thái reasoning partial. Nội dung giải thích hợp đồng vượt qua validator tiếng Việt hiện có, nhưng chưa được human review. Vì vậy lượt này chứng minh đường **Vector DB → source check → Gemini input** hoạt động; chưa chứng minh phần tóm tắt pháp luật RAG hữu ích cho người dùng.

Token input events gồm cả `count_tokens` và generation của cùng prompt, nên không phải tổng billable độc lập. Nếu tính thêm toàn bộ input token của các lượt `count_tokens`, dự toán tăng khoảng 0,000385 USD; chi phí Supabase không tính. Không có retry tự động hoặc Gemini/Supabase ghi dữ liệu.

Private artifacts gồm `multipage_e2e_20261101_ocr.json`, `..._clauses.json`, `..._request_ledger.jsonl`, `..._result.json`, `..._evaluation_summary.json` và `..._human_review.json` trong `backend/tests/fixtures/contracts/review_output/2.0-2.2/`. Review decisions đều trống. Không đưa nguyên văn hợp đồng hoặc thông tin cá nhân vào tài liệu này.

## Kiểm tra offline

Preflight runner và synthetic test xác nhận mapping trang rõ ràng, hash đúng file và offline mode không gọi dịch vụ. Full backend suite **790 passed**, một cảnh báo Starlette/TestClient; Ruff, `pip check` và `git diff --check` đạt. Sau sửa cấu hình runner trước live, targeted preflight test tiếp tục PASS.
