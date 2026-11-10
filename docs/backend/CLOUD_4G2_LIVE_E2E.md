# Cloud-4G.2 — Một review live có kiểm soát (2026-11-09)

Review `ab7102a3-db55-4d13-bbe9-900130bd585f` · contract `50c95d5d-2d23-4a54-b584-feadd364dafb` · job `7a427d29-…`. Đúng 1 PDF, 1 contract, 1 review, 1 job, 1 chu kỳ worker.
Không commit, không migration/RLS, không sửa dữ liệu Legal RAG. Telemetry giữ 7 ngày tại `<thư mục riêng tư>\telemetry`.

**Kết luận: `CLOUD_4G_LIVE_E2E_VERIFIED`**, kèm các hạn chế ở mục 8 (không che giấu: báo cáo `needs_attention`; một điều khoản mất bước truy xuất do DB quá 10 s; hai đoạn tham khảo liên quan yếu).

## 1. Preflight (trước khi tải lên)
| Mục | Kết quả |
|---|---|
| PDF | SHA-256 `a050a775296f5839297ce7f0957a98144f96d521d49762d1983bacb75b30d0cf`, 626.042 byte, **2 trang** 768×1024, chỉ ảnh (0 ký tự văn bản), không metadata. Đã xem lại cả hai trang: thông tin cá nhân (họ tên, ngày sinh, CMND/CCCD, địa chỉ, điện thoại, chữ ký) bị che đen; còn lại là nội dung điều khoản, số tiền, tên ngân hàng (không có số tài khoản) |
| Project | `fntb…`, 16 migration, 20 văn bản / 5.548 chunks, 0 chunk `independent_citation_eligible` |
| Hàng đợi / worker | `open_jobs=0` trước khi tạo; không có tiến trình worker/API nào |
| Config cha/con | `expected_settings`: screening 24, RPM 15, TPM 50.000, concurrency 2; con báo `effective_settings.match=true` |
| Model | `gemini-3.1-flash-lite` (OCR + sinh truy vấn), `gemini-3.5-flash-lite` (suy luận), `gemini-embedding-2`: `models.get` đều khả dụng |
| Quota | **Không xác minh được qua API** (Gemini không có endpoint quota). Chủ dự án xác nhận quota ≥ 15 RPM và ≥ 50.000 TPM mỗi model; xác nhận này là bằng chứng quota duy nhất. Không có dấu hiệu vượt giới hạn (không có lỗi 429) |
| Telemetry | bật, thư mục riêng (ACL do launcher đặt), giữ 7 ngày |

## 2. Thực hiện
Một lần bấm "bắt đầu" trên UI thật: `POST /contracts` 201 ×1, `POST /contracts/:id/reviews` 202 ×1. DB: đúng 1 job `queued`, review `schema_version 1.1`, `max_attempts 1`.
Worker `--allow-real-ai` một chu kỳ (không `--loop`), `REVIEW_MAX_ATTEMPTS=1`, một lần sinh ứng viên: 14:30:32 → 14:35:45 UTC (313 s), exit 0, job `succeeded`.

## 3. Kết quả lưu trữ
`status=needs_attention`, `input_quality=degraded`, `error_code=null`, schema 1.1, 5 finding, rủi ro tổng thể `undetermined`, **6 `reference_passages`**, `legal_references=[]` ở cả 5 finding.
Vì sao `needs_attention`: phần mở đầu hợp đồng được phân loại `substantive` (không phân tích) nên chất lượng bị hạ xuống `degraded` — như Cloud-4D; **không phải** do điều khoản chưa hoàn tất.

## 4. OCR, điều khoản, độ hoàn chỉnh screening
- OCR: 2 trang (2 request, 8,9 s + 10,3 s), cấu trúc `article_headings`, **8 điều khoản**, 0 vùng không chắc chắn.
- Ledger: 8/8 `complete`, **0 incomplete**, 0 `provider_error`, 0 `items_rejected`, 0 `budget_exhausted`. 5 điều `risk_accepted` (Điều 2–6), 3 `no_risk_selected` (Điều 1, 7, 8).
- Screening: 8 lượt gọi suy luận × (đếm token + sinh) = **16 request trên budget 24** (budget không bị chạm). Khác Cloud-4D (Điều 5 `items_rejected`, Điều 6 `provider_error`): lần này không có — kết quả mô hình không tất định, không nên kết luận là đã "sửa".
- Một quan sát AI bị loại theo guardrail (finding 4: "AI đã soạn 2 nhận xét … không được đưa vào báo cáo"); guardrail không đổi.

## 5. Gemini theo operation (telemetry, 48 request)
| Model | Operation | Request | Lỗi | Thời gian provider | Chờ limiter |
|---|---|---|---|---|---|
| 3.1-flash-lite | ocr | 2 | 0 | 29,0 s | 0 |
| 3.1-flash-lite | legal_query_count_tokens | 8 | 0 | 2,0 s | 0 |
| 3.1-flash-lite | legal_query_generation | 10 | **3 (`provider_unavailable`)** | **120,7 s** | 0 |
| gemini-embedding-2 | count_tokens / embedding | 6 / 6 | 0 | 2,0 / 6,7 s | 0 |
| 3.5-flash-lite | risk_selection_count_tokens / generation | 8 / 8 | 0 | 1,4 / 10,4 s | **49,8 s** |
| **Tổng** | | **48** | 3 | **172,3 s** | **49,8 s** |

Retry: 2 (chỉ ở sinh truy vấn). Không có 429. 12 truy vấn được sinh (4 điều × 3), 6 embedding, 4 vòng truy xuất hoàn tất (160 candidate, 20 được mở rộng; đọc DB 20,1 s + 8,5 s), tổng 15 lần đọc DB do broker phục vụ (14 thành công, 1 `unknown`).

## 6. Độ trễ (một mẫu — không kết luận p50/p95)
Worker 313 s: khởi động 8 s → trích PDF 1,5 s → OCR ~19 s → **phân tích 237 s** → xác thực 0,3 s → hoàn tất 14:35:31 → dọn dẹp ~14 s.
Trong 269 s (telemetry của tiến trình con): pass 1 (sinh truy vấn + truy xuất) **175 s**, pass 2 (sàng lọc) **62 s**. Nguyên nhân:
1. **Sinh truy vấn: ~121 s provider** — 3 lỗi `provider_unavailable` (Gemini 503) kèm retry; riêng điều khoản đầu mất 60 s. Đây là yếu tố chi phối lần này, **không phải** rate limit.
2. **Chờ limiter 49,8 s** — toàn bộ ở điều khoản sàng lọc cuối (51,5 s): 16 request (đếm token + sinh) của model suy luận vượt cửa sổ 15 RPM. Xác nhận giả thuyết Cloud-4E rằng `count_tokens` bị tính vào limiter.
3. Truy xuất DB ~29 s (có một lần đọc bị bỏ sau 9,9 s).
Không có tối ưu nào được áp dụng; số liệu chỉ để định hướng.

## 7. Tài liệu tham khảo (6 chấp nhận, 0 bị loại bởi cha)
Sự kiện cha: `candidates=6, expanded=6, reasons=[shown:6]` — mọi đoạn con nêu đều qua kiểm tra lại. Các điều khoản còn lại không có đoạn:
- **Điều 3** (finding 2): 3 truy vấn được sinh nhưng không có truy xuất (`retrieved=0`). Nguyên nhân là suy luận từ telemetry, chưa được ghi trực tiếp: nhiều khả năng cổng gắn truy vấn vào nguồn của điều khoản đã chặn (như Cloud-4B), vì số embedding (6) khớp với 4 vòng hoàn tất + 2 vòng của Điều 6.
- **Điều 6** (finding 5): truy xuất bị gián đoạn — provenance có một lần đọc DB kết thúc `unknown` sau 9,9 s (sát hạn 10 s của broker; suy luận, mã lỗi không được ghi), nên điều này không có đoạn tham khảo (`retrieved=0`, 2 embedding đã tốn). Hạn chế thật: tìm kiếm dense chính xác trên Cloud mất 7–10 s, sát hạn của broker.
- Điều 1, 2, 7, 8: không có truy vấn (model không đề xuất).

| # | Điều hợp đồng | Văn bản | Vị trí | Đối chiếu Công báo |
|---|---|---|---|---|
| ref-1 | Điều 4 (đặt cọc) | BLDS 91/2015/QH13 | Điều 329 Ký cược | khớp từng chữ |
| ref-2 | Điều 4 | BLDS | Điều 481 Trả tiền thuê | khớp từng chữ |
| ref-3 | Điều 4 | Luật KDBĐS 29/2023/QH15 | Điều 18 khoản 2 điểm g | nằm nguyên văn trong Điều 18 chính thức; điểm g thuộc khoản 2 |
| ref-4 | Điều 5 (quyền/nghĩa vụ) | Luật KDBĐS | Điều 18 khoản 2 điểm d | nguyên văn; đúng khoản/điểm |
| ref-5 | Điều 5 | BLDS | Điều 477 | khớp (chỉ khác dòng đầu trang Công báo) |
| ref-6 | Điều 5 | BLDS | Điều 448 Sửa chữa vật trong thời hạn bảo hành | khớp từng chữ |

Mọi đoạn: `applicability=not_verified`, `source_check=source_snapshot_checked`, `structure_review_pending=false`, `source_url` = metadata của văn bản (`thuvienphapluat.vn`).
Nguồn đối chiếu: Công báo `datafiles.chinhphu.vn` (luat29.pdf) và `congbao.chinhphu.vn` (BLDS).
**Chất lượng liên quan:** cổng liên quan theo từ ngữ cho qua hai đoạn yếu — Điều 448 là quy định bảo hành hợp đồng **mua bán**, Điều 329 là **ký cược động sản** — chúng đúng nguyên văn và được gắn nhãn tham khảo, nhưng không sát một hợp đồng thuê nhà.
**Liên kết:** URL đúng chuỗi lưu trong metadata. Mở bằng `curl` và Chrome tự động đều nhận 403 / trang "Just a moment…" (Cloudflare chặn bot) nên **chưa chứng minh được liên kết mở được**; cần anh/chị bấm thử bằng trình duyệt thường.
`independent_citation_eligible`: 0 chunk trước và sau (không đổi). Không có trích dẫn bịa: không có `legal_references`, mọi đoạn là văn bản luật nguyên văn từ Legal RAG.

## 8. Frontend (Chrome đã đăng nhập, Cloud thật, 9/9)
Màn hình trạng thái "Báo cáo cần bạn xem kỹ" (ngừng polling), báo cáo 5 finding, 6 đoạn tham khảo phân bố `[0,0,3,3,0]` đúng finding 3 và 4, mỗi đoạn có tên văn bản, loại + số hiệu, vị trí, trích đoạn, link mở tab mới, nhãn "Chưa xác minh tính áp dụng"; mục "Văn bản pháp luật được dẫn kèm" vẫn "không có"; Coverage Ledger 8 mục 0 incomplete; không tràn ngang ở 390/360/768; không lỗi runtime. Ảnh chụp: `tmp\live4g_refs.png`.

## 9. Bất biến sau chạy
Review 3 (+1), contract 4 (+1), 0 job mở, job `succeeded`, 5.548 chunks / 20 văn bản không đổi, 0 chunk eligible, 16 migration. Provenance: `pdf_extraction`, `ocr`×2, `llm_generation`, `retrieval` (14 thành công + 1 `unknown`), `backend_validation` đều ghi nhận.

## 10. Việc nên làm tiếp (chưa làm, cần duyệt)
1. Tăng `LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS` (hiện 10 s, giới hạn trên là phase bound của repository) hoặc tối ưu `legal_rag_search` (dense chính xác 7–10 s) để tránh mất truy xuất.
2. Thắt chặt cổng liên quan (ví dụ dùng loại hợp đồng/ngữ cảnh "thuê") để bỏ Điều 448/329 — cần eval trước.
3. Tách `count_tokens` khỏi limiter RPM (49,8 s chờ) sau khi xác minh quota/semantics của Google; xử lý `provider_unavailable` (503) của sinh truy vấn (retry/backoff).
4. Giải quyết `substantive` preamble để báo cáo không `degraded` chỉ vì phần mở đầu.
