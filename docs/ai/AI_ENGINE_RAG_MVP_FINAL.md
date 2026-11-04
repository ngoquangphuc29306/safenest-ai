# AI Engine RAG MVP — source-checked reference path

## Kết quả và nguyên nhân

Lượt Điều 6 đã lưu ghi 80 retrieved candidates, 10 expanded contexts và 0 `ValidatedEvidence`. `validate_expanded_evidence()` chỉ cấp evidence khi toàn bộ citation blockers rỗng và `independent_citation_eligible` là true. Đây là điều kiện để dùng làm citation độc lập, nghiêm ngặt hơn điều kiện tham khảo. Artifact cũ chỉ lưu số đếm và báo cáo, **không lưu 10 expanded records hoặc blocked reason codes**. Vì vậy chưa thể phân loại chính xác từng context cũ theo eligibility, provenance, hash, expansion hay lỗi triển khai. Số context cũ **được xác nhận đủ điều kiện tham khảo: 0**; số có thể đủ điều kiện nếu kiểm lại bản lưu nguồn: **chưa xác định**. Không nâng các records chỉ có số đếm thành nguồn hợp lệ.

## Thay đổi AI Engine

- `validate_reference_context()` nhận `ContextExpandedCandidate` do `HybridRetrievalService.expand()` tạo sau khi đối chiếu chunk, document, parent context, canonical text, source spans, snapshot và namespace. Hàm kiểm tra lại decision identity, fragment identity, context hash và các blocker liên quan integrity. Citation/review blockers có thể vẫn tồn tại; amendment chưa giải quyết và mọi lỗi source đều chặn. `ValidatedEvidence` và policy citation hiện hành giữ nguyên.
- `MvpContractReviewService` chấm relevance trên các context đã qua kiểm tra nguồn, dùng tối đa hai excerpt dài không quá 2.000 ký tự cho một Gemini reasoning request, giữ tối đa một lần rewrite/retrieval. Báo cáo tách `reference_contexts` khỏi `legal_references` evidence-grade; mỗi legal observation gắn source identity và basis tương ứng.
- `GeminiLegalReasoner` nhận context thực và yêu cầu tóm tắt thông tin liên quan bằng tiếng Việt, dùng exact quote và reference index. Backend kiểm tra index, quote, số, identifier và source provenance. Tài liệu tham khảo hiển thị **“Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng.”** Không có context hợp lệ thì reasoning chỉ nhận điều khoản; provider lỗi hoặc output không hợp lệ thì fallback deterministic, không sinh luật hoặc citation giả.

## Kiểm thử và giới hạn

Synthetic offline tests kiểm tra source fidelity, namespace/hash/identity mismatch, trường hợp không đủ citation eligibility nhưng đủ điều kiện tham khảo, đường truyền context tới reasoner, fallback không có nguồn, legal note có provenance, identifier giả và tiếng Việt. Nếu Gemini không dùng context đã đưa vào, báo cáo đánh dấu `REFERENCE_CONTEXT_UNUSED` và giữ trạng thái partial. **34 targeted tests** và **788 backend tests** PASS; Ruff, `pip check`, `git diff --check` PASS. Full suite có một warning deprecation từ Starlette/TestClient. Lượt live mới **chưa thực hiện**. Vì artifact cũ không chứa expanded records, hiện chưa có số đo thực tế cho số context tham khảo của Điều 6 sau khi sửa.

Để chạy Live E2E cuối: xác nhận development project/namespace và model settings hiện có; đặt ngân sách cho một clause, query generation, tối đa một query + một rewrite, hai lượt Embedding token-count/embed, một reasoning token-count/generation, timeout và không retry; duyệt riêng lượt API. Sau khi chạy, ghi per-context reason codes ở dạng không chứa nội dung hợp đồng hoặc tài liệu, và giữ output/source excerpts trong private review directory. Chỉ báo cáo tài liệu tham khảo khi source check thực sự PASS; legal correctness, hiệu lực và phạm vi áp dụng vẫn cần người đánh giá.
