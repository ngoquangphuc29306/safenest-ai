# SAFENEST AI — Human Review Summary

Tài liệu này là bản tổng hợp đã ẩn danh từ multi-page E2E và lần kiểm tra reasoning. Trích dẫn hợp đồng chi tiết nằm trong artifact private, Git-ignored: `backend/tests/fixtures/contracts/review_output/2.0-2.2/AI_ENGINE_HUMAN_REVIEW_PRIVATE.md`.

## Phạm vi bằng chứng

- Multi-page Live E2E trên hai trang: 5 clause fragments, trong đó 1 clause có retrieval; 40 candidates, 5 source-checked contexts và 0 `ValidatedEvidence`.
- Raw Gemini proposal được lấy từ final reasoning retest đã lưu. Live retest trả về 3 risk suggestions và 1 legal note; candidate có trạng thái `uncertain`.
- Kết quả sửa output contract được tạo bằng **offline replay** của raw response đã lưu. Đây không phải một live run mới. Ba rủi ro giữ liên kết tới source spans; một legal observation vượt qua các kiểm tra kỹ thuật mới và mang nhãn nguồn chưa xác minh.

## Nội dung cần reviewer đánh giá

| Chủ đề | Nhận xét AI đã đề xuất | Điểm cần kiểm tra |
|---|---|---|
| Chấm dứt hợp đồng | Vi phạm điều khoản có thể dẫn tới đơn phương chấm dứt; AI nêu chưa phân biệt mức độ vi phạm | Kiểm tra chủ thể hai bên và điều kiện/thủ tục chấm dứt ở câu lân cận |
| Bồi thường | Bồi thường khi vi phạm gây tổn thất; AI nêu cách xác định tổn thất chưa rõ | Giữ điều kiện “gây tổn thất”; xem toàn hợp đồng trước khi kết luận thiếu cách tính |
| Tiền đặt cọc | Hoàn cọc gắn với việc trả phòng ở tình trạng ban đầu | Nhận xét về hao mòn tự nhiên/khấu trừ là suy luận cần kiểm tra |
| Thông tin pháp luật tham khảo | Tài liệu retrieval có đoạn quy định về việc bên cho thuê chấm dứt/thu hồi nhà trong thời hạn thuê cùng một ngoại lệ | Ngoại lệ được dẫn chiếu nhưng không nằm trong excerpt; tình trạng hiệu lực và phạm vi áp dụng chưa xác minh |

Raw proposal hỏi sinh viên về tiêu chí trả phòng ở trạng thái ban đầu, hao mòn tự nhiên có bị trừ cọc không, và thời hạn/thủ tục hoàn cọc. Bản private chứa nguyên văn đã ẩn danh, các source quote và diễn giải chi tiết để reviewer đối chiếu.

## Đánh giá kỹ thuật đã quan sát

- Live retest: 1 token-count request và 1 generation; Gemini trả proposal, nhưng output contract cũ từ chối legal note vì yêu cầu observation lặp nguyên văn quote.
- Offline replay sau khi sửa: exact quote, reference index và provenance khớp nguồn; observation được nhận về mặt kỹ thuật dưới dạng `source_checked_reference`.
- Điều kiện và ngoại lệ trong legal paraphrase cần human review. Quote khớp nguồn không xác minh tính đúng pháp lý hoặc khả năng áp dụng.
- Mọi nhận xét pháp luật giữ trạng thái **Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng**. Không có nội dung nào được reviewer phê duyệt trong các artifacts.

**Cập nhật kỹ thuật sau Human Review:** Validator mới từ chối raw proposal cũ khi risk thu hẹp chủ thể hai phía thành một phía. Nếu sửa điểm đó nhưng vẫn thiếu câu hỏi về báo trước 30 ngày và sự thống nhất, validator tiếp tục từ chối. Legal note chỉ dẫn chiếu ngoại lệ khoản 2 cũng bị từ chối nếu không nói rõ excerpt thiếu nội dung ngoại lệ. Một biến thể tổng hợp thận trọng qua kiểm tra offline; đây không phải output Gemini mới hay quyết định Human Review. Kết quả replay trước đây ở trên được giữ như bằng chứng lịch sử của output contract tại thời điểm đó.

## Bảng quyết định reviewer

Chọn: **Đúng / Cần sửa / Sai / Chưa đủ căn cứ**. Các ô được để trống.

| Hạng mục | Quyết định | Ghi chú |
|---|---|---|
| Risk chấm dứt giữ đủ chủ thể và điều kiện |  |  |
| Risk bồi thường giữ điều kiện phát sinh tổn thất |  |  |
| Risk hoàn cọc không biến suy luận thành sự kiện |  |  |
| Câu hỏi sinh viên hữu ích và trung lập |  |  |
| Legal observation diễn giải đúng phạm vi nguồn |  |  |
| Trạng thái xác minh pháp luật được ghi rõ |  |  |

## Kết luận sơ bộ từ người review

**Quyết định demo:** Đủ điều kiện sau khi sửa.

**Điều kiện cần xử lý:** kiểm tra điều kiện và thủ tục chấm dứt hợp đồng; phân biệt suy luận về hao mòn tự nhiên với sự kiện; không kết luận phạm vi áp dụng pháp luật khi chưa có nội dung ngoại lệ khoản 2.

**Trạng thái:** đánh giá sơ bộ; chưa phê duyệt tính đúng đắn pháp lý. Các ô đánh giá từng hạng mục ở trên vẫn để trống vì người review chưa đưa ra quyết định riêng cho từng mục.

**Reviewer / ngày:** chưa được cung cấp.
