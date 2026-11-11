# Cloud-5.6 — Ánh xạ kết cục lỗi của một review (W1-T4)

Mỗi dòng dưới đây được kiểm chứng bằng worker thật (database và storage giả) trong `backend/app/tests/test_review_failure_mapping.py`. Không có mã lỗi API mới: chỉ dùng `DOCUMENT_UNREADABLE`, `SCHEMA_VALIDATION_FAILED`, `LLM_TIMEOUT`, `PIPELINE_ERROR`, `REVIEW_CANCELLED`.

| Tình huống | Worker làm gì | Trạng thái / mã trả về | Người dùng thấy | Người vận hành thấy trong log (không có nội dung hợp đồng) |
|---|---|---|---|---|
| Tài liệu không đọc được hoặc bị từ chối đầu vào (kể cả quá nhiều trang / trang quá lớn, nếu giới hạn W1-T1 được duyệt) | `finish_review_job` | `needs_attention` / `DOCUMENT_UNREADABLE`, không có báo cáo | "Không đọc được nội dung… hoặc có quá nhiều trang hay trang quá lớn… thử tệp rõ nét hơn hoặc ngắn hơn"; **không có** nút xem báo cáo | dòng cảnh báo `review_document_rejected reason=… pages=… limit=…` (chỉ số đếm) |
| OCR của nhà cung cấp lỗi, không thể thử lại | `finish_review_job` | `failed` / `PIPELINE_ERROR` | "Đã xảy ra lỗi trong quá trình xử lý." | `PIPELINE_DIAGNOSTIC` phase `pipeline`: lớp lỗi, `category` OCR (ví dụ `provider_invalid_response`) |
| OCR lỗi tạm thời / phụ thuộc không khả dụng (truy xuất, Supabase, mạng) | `retry_review_job` | (thử lại) `PIPELINE_ERROR` | "Đang chờ xử lý, kể cả khi hệ thống đang chờ thử lại" | phase `retry` |
| Nhà cung cấp AI hết thời gian | `retry_review_job` | (thử lại) `LLM_TIMEOUT` | như trên; nếu hết lượt thì `failed`: "Hệ thống AI không phản hồi kịp" | phase `retry` |
| Quá nhiều điều khoản / mảnh văn bản | `finish_review_job` | `failed` / `PIPELINE_ERROR` | "Đã xảy ra lỗi trong quá trình xử lý." (giới hạn sản phẩm 20 điều khoản) | `category=contract_clause_limit_exceeded`, `facts` ví dụ `{clauses, fragments, limit}` |
| Bất biến Coverage Ledger bị vi phạm | `finish_review_job` | `failed` / `PIPELINE_ERROR` | như trên | chuỗi `ValueError("Invalid trusted pipeline metadata")` → `category` là mã bất biến (ví dụ `uncertain_page_mismatch`) + `facts` đếm trang/điều khoản |
| Báo cáo ứng viên không qua kiểm tra | `finish_review_job` | `failed` / `SCHEMA_VALIDATION_FAILED` | "Kết quả của hệ thống không đạt kiểm tra định dạng nên không được hiển thị." | phase `candidate_validation` |
| Worker mất lease, hoặc hợp đồng bị xóa | **không ghi gì** (`StaleExecution`) | database tự nhận lại job hoặc, hết lượt, đặt `failed` / `PIPELINE_ERROR` | review đứng ở "Đang xử lý" tới khi lease hết hạn (≈ 22 phút) | `review_result_obsolete` nếu kết thúc muộn |
| JSON không hợp lệ của **một** điều khoản | không phải kết cục của job | báo cáo vẫn có; điều khoản đó `incomplete` (`provider_error`) | Coverage Ledger ghi rõ điều khoản chưa sàng lọc đầy đủ | sự kiện telemetry `screening_invalid_response` với mã trường (không có nội dung) |

## Quy tắc về dữ liệu trong chẩn đoán
- Chỉ được có: tên lớp lỗi, mã (`category`, `code`), vị trí mã (`tệp:dòng:hàm`), tên model/trường Pydantic và loại lỗi, và `facts` = tối đa 12 số nguyên không âm (≤ 1.000.000) hoặc boolean, tên theo `[a-z_]`.
- Không bao giờ: thông điệp ngoại lệ, đầu vào, nội dung hợp đồng, offset nguồn, phản hồi của nhà cung cấp, token, khóa. Tiến trình con chỉ gửi mô tả; parent lọc lại bằng `failure_diagnostics.clean`.
- Kiểm chứng bằng dữ liệu thù địch: chuỗi, số âm, số rất lớn, số thực, khóa sai tên/quá dài/Unicode, dữ liệu lồng nhau, quá nhiều khóa.

## Giới hạn đã biết
- `DOCUMENT_UNREADABLE` dùng chung cho "không đọc được" và "tài liệu vượt giới hạn xử lý". Người dùng không phân biệt được hai nguyên nhân; chỉ nhật ký phân biệt. Tách mã cần thay đổi hợp đồng API (cần phê duyệt).
- Hợp đồng bị `needs_attention` không có báo cáo vẫn dùng chữ mô tả chung của `needs_attention` ("…có nội dung bạn cần xem kỹ…"); chữ lỗi bên dưới nói rõ nguyên nhân.
- Thời gian theo giai đoạn (OCR, truy xuất, sàng lọc) chỉ có trong telemetry riêng tư khi bật `SAFENEST_AI_TELEMETRY_DIR`, không nằm trong `PIPELINE_DIAGNOSTIC`.
