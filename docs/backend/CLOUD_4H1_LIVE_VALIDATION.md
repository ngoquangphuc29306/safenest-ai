# Cloud-4H.1 — Một lần live validation cuối (2026-11-10)

Review `1cc9cc6e-30c2-4062-8cb5-6d602f561947` · contract `94fda77f-…` · job `75ba9bba-…`. Đúng 1 PDF đã che, 1 contract, 1 review, 1 job, 1 chu kỳ worker, không `--loop`, không retry.
Không commit/deploy, không migration/RLS, không sửa Legal RAG/`independent_citation_eligible`/`.env`/model/quota. Telemetry ở `<thư mục riêng tư>\telemetry` (giữ 7 ngày, không chứa nội dung hợp đồng).

**Phân loại: `READY_WITH_DOCUMENTED_LIMITATIONS`.**

## 1. Preflight và phê duyệt
- PDF SHA-256 `a050a775296f…`, 2 trang, chỉ ảnh, không metadata, đã che (xem lại ở Cloud-4G.2). Project `fntb…`, 16 migration, 0 job mở, không có worker/API/dev server nào chạy; 4 model khả dụng (`models.get`).
- Config cha/con khớp: screening 24, RPM 15, TPM 50.000, timeout truy xuất 20 s (≤ cận 20,75 s), `candidate_attempts=1`; con báo `effective_settings.match=true`. Worker chạy mã Cloud-4H.1.
- Chủ dự án phê duyệt riêng lần chạy này và xác nhận quota ≥ 15 RPM / ≥ 50.000 TPM mỗi model (xác nhận là bằng chứng quota duy nhất). Không có lỗi 429.

## 2. So sánh Cloud-4G.2 và lần chạy mới (một mẫu mỗi lần)

| Chỉ số | Cloud-4G.2 | Cloud-4H.1 live |
|---|---|---|
| Worker (khởi động → thoát) | 313 s | **167,6 s** |
| Review (bắt đầu → hoàn tất) | 290 s | 161 s |
| Phân tích AI (`llm_generation`) | 237,4 s | 144,5 s |
| OCR | 2/2 trang, ~19 s | 2/2 trang, ~8 s |
| Điều khoản tách được | 8 | 8 |
| Ledger | 8/8 complete | **6/8 complete, 2 incomplete** (Điều 3 `items_rejected`, Điều 6 `provider_error`: `provider_invalid_response`) |
| Gemini request | 48 | 46 (OCR 2, sinh truy vấn 8+8, embedding 6+6, suy luận 8+8) |
| Request sàng lọc | 16 (budget 24) | 16 (budget 24) |
| Lỗi/retry Gemini | 3×HTTP 504, 2 retry | **0 lỗi, 0 retry** |
| Chờ limiter (tổng các lời gọi) | 49,8 s | 131,5 s (xem mục 4) |
| Đọc DB qua broker | 15 (14 ok, 1 `unknown` 9,9 s) | **18/18 thành công**; dense chậm nhất 3,2 s; 0 `retrieval_error` |
| Đoạn tham khảo | 6 (2 liên quan yếu: Điều 329, 448) | **7, 0 đoạn yếu**; cha loại 2 đoạn có mã `object_mismatch` (329) và `transaction_mismatch` (448) |
| Preamble | `substantive` | `unclassified` |
| `input_quality` / trạng thái | degraded / needs_attention | degraded / needs_attention |
| `independent_citation_eligible` | 0 chunk | 0 chunk |

## 3. Chất lượng
- **Đoạn tham khảo (7), đều đối chiếu Công báo:** BLDS Điều 481 và 477 (khớp từng chữ, Điều 477 chỉ khác dòng đầu trang); Luật KDBĐS Điều 18 khoản 2 điểm g và d; Luật KDBĐS Điều 19 khoản 1 điểm g (nguyên văn trong Điều 19; điểm g thuộc khoản 1); Luật Nhà ở Điều 172 khoản 4 (nguyên văn); Luật Nhà ở Điều 171 (khớp, chỉ khác tiêu đề và dòng đầu trang Công báo; chip "cấu trúc chờ rà soát" vì `review_required`).
  Gắn đúng: Điều 4 hợp đồng (cọc) → 481, 18.2.g; Điều 5 → 18.2.d, 477; Điều 6 (chấm dứt) → LNO 172.4, KDBĐS 19.1.g, LNO 171 — đều là quy định về thuê nhà/chấm dứt thuê. **Không còn Điều 329 hay 448.** Mọi đoạn `applicability=not_verified`, `legal_references=[]`, `source_url` theo metadata (`thuvienphapluat.vn`).
- **Điều 6 lần này có tài liệu tham khảo** (lần trước mất do một lần đọc DB gần 10 s).
- **Không đầy đủ, nêu rõ:** 2 điều incomplete, cả hai hiển thị trên UI. Điều 6 `provider_invalid_response` (model trả phản hồi không hợp lệ): trong 3 lần chạy live có 2 lần có điều incomplete, nên đây là độ không ổn định của model, không phải do thay đổi này. Điều 3 `items_rejected`: guardrail loại một gợi ý AI không đối chiếu được — đúng thiết kế.
- **Preamble:** từ `substantive` còn `unclassified` — có thể do sửa đổi (không còn từ "đồng ý" kích hoạt), nhưng OCR không tất định và văn bản OCR không được lưu nên **không chứng minh được nhân quả** và **không biết dòng nào vẫn không nhận diện được**. Báo cáo vẫn degraded (hướng an toàn).
- Không bịa căn cứ pháp luật: `legal_references` rỗng, không có trích dẫn ngoài đoạn luật nguyên văn từ Legal RAG.

## 4. Hiệu năng
Thời gian trong 144,5 s phân tích: sinh truy vấn song song 61,0 s + chuẩn bị/truy xuất ≈ 22 s + sàng lọc 60,9 s (trong đó **50,9 s** chờ limiter ở điều khoản cuối).
- **Query generation 61 s:** 6/8 điều xong trong 1–1,7 s mỗi điều; **hai điều (52,6 s và 53,2 s) chờ limiter**. `gemini-3.1-flash-lite` nhận OCR 2 + đếm token 8 + sinh 8 = **18 request > RPM 15**, nên 3 request cuối phải đợi cửa sổ 60 s. Hai luồng cùng chờ (chồng thời gian), nên tổng limiter "131,5 s" cộng dồn các lời gọi; thời gian tường thực của chờ ≈ 50 s ở pass 1 + 50 s ở pass 2.
- **Retrieval:** embedding 7,3 s + tìm kiếm 17,6 s + mở rộng 4,7 s; không timeout; dense ≤ 3,2 s. Timeout 20 s **không bị thử thách** (không có lần đọc chậm).
- **Điều gì giải thích 313 s → 168 s:** chủ yếu **phản hồi Gemini** (lần trước 3 lỗi 504 ≈ 87 s mỗi lần ~29 s; lần này 0 lỗi). Bộ lọc, cache văn bản, telemetry không đổi số request. Đóng góp của song song hóa không tách ra được từ hai mẫu (trước đó các lời chờ 504 nối tiếp; nay chờ limiter chồng nhau); cache văn bản ước tính vài giây; "không có lần đọc bị bỏ" có thể do may mắn.
- **Điều có thể kết luận:** sinh truy vấn chạy 2 luồng, số request giữ nguyên (46 ≤ 48), telemetry mới hoạt động (`query_generation_parallel`, `clause_generate`, `broker_read`). **Điều không thể kết luận:** mức cải thiện latency do code, p50/p95.
- **Nút thắt còn lại: limiter ≈ 100 s trong 161 s** (RPM 15 áp cho 18 và 16 request mỗi model). Gần như toàn bộ thời gian còn lại là chờ không tạo giá trị.

## 5. Frontend thật (Chrome đã đăng nhập, Supabase Cloud, 9/9)
Màn trạng thái "Báo cáo cần bạn xem kỹ" (dừng polling), 5 finding, 7 đoạn tham khảo phân bố `[0,0,2,2,3]` đúng finding, mỗi đoạn có tên văn bản, loại + số hiệu, Điều/Khoản/Điểm, trích đoạn, link https mở tab mới, chip "Chưa xác minh tính áp dụng"; mục "Văn bản pháp luật được dẫn kèm" vẫn "không có"; Coverage Ledger 8 mục với 2 mục incomplete hiển thị; không tràn ngang ở 390/360/768; không lỗi runtime; không dữ liệu mock; chỉ `GET /me` và `GET /reviews/:id`.
**Link:** `thuvienphapluat.vn` bị Cloudflare chặn khi tự động hóa (xem Cloud-4G.2), chưa bấm thử bằng trình duyệt thường.

## 6. Bất biến sau chạy
Review 4 (+1), contract 5 (+1), 0 job mở, job `succeeded`, 5.548 chunks / 20 văn bản / 16 migration không đổi, 0 chunk eligible. Provenance: `pdf_extraction`, `ocr`×2, `llm_generation`, `retrieval`×18 (đều thành công), `backend_validation`. API, dev server, Chrome đã tắt; không còn worker.

## 7. Vấn đề còn tồn tại
1. Chờ limiter ≈ 100 s (RPM 15 cho 18/16 request mỗi model).
2. 2/3 lần live có điều incomplete do model (`provider_invalid_response` hoặc guardrail).
3. Preamble vẫn không được xác nhận hành chính; nguyên nhân chưa biết (không có hình dạng dòng trong telemetry).
4. Link nguồn chưa bấm thử bằng trình duyệt thường; không có allowlist host.
5. Chưa có trần cứng tổng request/chi phí.
6. Mẫu = 1 mỗi lần chạy; Gemini thay đổi giữa hai lần.

## 8. Bước duy nhất nên làm trước deployment
**Chủ dự án xác nhận quota thật theo từng model (RPM/TPM) trong Google AI Studio/Cloud Console**, rồi đặt giới hạn runtime tương ứng (`GEMINI_RUNTIME_MODEL_LIMITS_JSON`) thay cho mức bảo thủ 15 RPM. Nếu quota thật cao hơn, ≈ 100 s chờ không đổi nghĩa gì sẽ biến mất mà **không thêm request nào**; đó là thay đổi cấu hình, không phải mã, và cần một lần chạy kiểm chứng riêng. Các mục 2–3 ở mục 7 chấp nhận được cho bản demo vì báo cáo nêu rõ trạng thái `needs_attention`.
