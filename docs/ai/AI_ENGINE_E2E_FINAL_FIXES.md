# AI Engine E2E — fixes cuối cho artifacts 2.0/2.2

## Kết quả chẩn đoán

Trong saved run, query được chấp nhận là query về điều kiện và thủ tục đơn phương chấm dứt hợp đồng. Có 24 reference fragments nguồn đã qua Source-Checked, nhưng thứ tự trả về đặt hai heading cấu trúc (`Chương X`, `Mục 3...`) lên đầu; coordinator lấy hai fragments đầu làm giới hạn reasoning. Hai excerpts này không có nội dung quy phạm để hỗ trợ nhận xét pháp luật. Input reasoning chỉ 594 tokens, thấp hơn giới hạn 2.048; không có mã lỗi validation và report ghi 0 legal observations. Vì raw Gemini proposal không được lưu, kết luận chắc chắn duy nhất là hai excerpts đã gửi không hữu ích; bằng chứng phù hợp với việc Gemini không đề xuất legal note, không phải validator loại note. Không có bằng chứng prompt/context token budget làm mất phần nội dung.

Replay ban đầu chỉ loại heading `Chương`/`Mục`, chưa nhận diện heading Điều dạng standalone. Live retest sau đó xác nhận excerpt đầu vẫn là heading Điều, excerpt thứ hai là nội dung substantive; Gemini đã trích quote từ excerpt thứ hai. Bộ lọc được mở rộng để loại heading Điều, và replay offline tiếp theo chọn hai excerpts substantive. Xem [báo cáo retest cuối](AI_ENGINE_FINAL_RAG_RETEST.md) cho kết quả đầy đủ. Toàn bộ Source-Checked references vẫn giữ trong report. Nếu không có fragment đủ liên quan, reasoner nhận danh sách rỗng và hệ thống không ép tạo legal observation.

## Sửa đổi

- `backend/app/services/mvp_contract_review.py`: xếp hạng excerpt theo term overlap/coverage với query của lần retrieval được chấp nhận; loại heading cấu trúc; chỉ gửi tối đa hai excerpt có liên quan. Không thay đổi `ValidatedEvidence`, source-check hoặc quyền citation.
- `backend/app/services/contract_legal_retrieval.py`: nhận diện trường hợp một heading Điều ngắn, đứng riêng ở cuối trang, nối với nội dung tiếp đầu trang kế tiếp khi trang liền kề, coverage hoàn chỉnh và boundary OCR không uncertain. Từ chối heading ở trang kế tiếp và các đoạn có predicate nội dung rõ ràng. `_join_clauses()` giữ từng `ClauseSourceSegment`, page/block offsets, hash và provenance; uncertainty nội bộ vẫn được dịch offset và giữ blocker.
- Không tự mở rộng quote, không sửa nguyên văn, không nới validator. Không thay đổi artifacts gốc.

## Replay và kiểm thử

Replay `multipage_e2e_20261101_ocr.json` offline tạo 4 clauses thay vì 5 fragments: Điều 2 có hai segments tương ứng trang 1–2. Hash và offsets vẫn gắn riêng theo từng segment. Các OCR uncertainty trong phần thân Điều 2 được giữ, nên clause tiếp tục mang cờ OCR review và không được xem là hoàn toàn đủ điều kiện chỉ vì đã ghép.

| Trường hợp | Kết quả |
|---|---|
| Relevant excerpt được chọn thay cho heading | PASS |
| Toàn bộ context không liên quan | PASS — không được nhận làm accepted context hoặc gửi cho reasoner |
| Legal note không có reference hợp lệ | PASS — kiểm thử validator hiện có từ chối `reference_index` ngoài input |
| Heading Điều 2 nối qua hai trang | PASS |
| Hash, offsets, block/page provenance và uncertainty | PASS |
| Self-correction tối đa một lần | PASS — kiểm thử hiện có xác nhận một rewrite |
| Targeted tests | 57 passed |
| Full backend suite | 794 passed; 1 Starlette/TestClient deprecation warning |
| Ruff / `pip check` / `git diff --check` | PASS / PASS / PASS (chỉ cảnh báo line-ending CRLF) |

Các test dùng fixture tổng hợp/mocked; replay artifacts là phép kiểm tra offline. Không gọi Gemini, Embedding API hoặc Supabase.

## Demo readiness

Nên có một live retest reasoning giới hạn trên cùng clause sau khi triển khai fix để xác nhận Gemini thật tạo được legal observation khi nhận excerpts substantive. Đây là xác nhận live mới, không phải điều kiện để dùng contract-based risk output. Không tự thực hiện live call trong nhiệm vụ này.

Ảnh hưởng trực tiếp còn lại: OCR của hợp đồng degraded và một số clauses bị chặn; Gemini legal observations chưa có human approval; `ValidatedEvidence` hiện là 0 nên mọi RAG note nếu có vẫn phải hiện nhãn chưa xác minh hiệu lực/phạm vi. Không tuyên bố legal completeness/correctness từ replay hoặc test.
