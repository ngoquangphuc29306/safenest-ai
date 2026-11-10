# Cloud-4H.3b — Xác minh live limiter và đánh giá release (2026-11-10)

**Verdict: `READY_WITH_DOCUMENTED_LIMITATIONS`.** Limiter Cloud-4H.2 hoạt động đúng trên Gemini thật: 46 request, chờ limiter 0 s, không có lỗi 429. Chất lượng báo cáo giữ nguyên dạng Cloud-4H.1, kể cả hai giới hạn cũ (2/8 điều khoản incomplete, preamble `unclassified`).
Một mẫu duy nhất. Không commit/push/deploy, không migration/RLS, không sửa corpus/`independent_citation_eligible`/API schema/`backend/.env`.

## 1. Preflight và phê duyệt
PDF đã che SHA-256 `a050a775296f…` (2 trang); đúng project (hai review trước và namespace Legal RAG có mặt); 0 job mở; 0 worker/API; `models.get` 4 model OK; cha = con (`verify_child_settings` ok); 112/112 test nhóm liên quan; `ruff`, `git diff --check` sạch; không thấy secret.
Cấu hình: OCR 2 attempts, review 1 attempt, embedding 1 attempt, screening 24, Flash Lite 15 RPM / 50.000 TPM, embedding 100 / 30.000, `countTokens` 60 RPM, timeout truy xuất 20 s, concurrency 2, telemetry 7 ngày.
Chủ dự án phê duyệt riêng: chấp nhận chi phí, OCR tối đa 2 attempts.

## 2. Lần chạy
Review `a6f4219d-8e27-4a42-921f-905275d06b3e`: 1 `POST contracts` (201), 1 `POST reviews` (202), 1 job, 1 chu kỳ worker 03:02:39 → 03:04:55 UTC (exit 0), không `--loop`, không retry job. Kết quả `needs_attention`, schema 1.1.

## 3. Limiter (Phase 2)
| Model | Endpoint | Bucket | Giới hạn | Request | Đỉnh / 60 s | Chờ limiter |
|---|---|---|---|---:|---:|---:|
| gemini-3.1-flash-lite | generateContent (OCR 2 + sinh truy vấn 8) | model | 15 / 50.000 | 10 | 10 | 0 s |
| gemini-3.1-flash-lite | countTokens | count_tokens | 60 | 8 | — | 0 s |
| gemini-3.5-flash-lite | generateContent (sàng lọc) | model | 15 / 50.000 | 8 | 8 | 0 s |
| gemini-3.5-flash-lite | countTokens | count_tokens | 60 | 8 | — | 0 s |
| gemini-embedding-2 | embedContent | model | 100 / 30.000 | 6 | 6 | 0 s |
| gemini-embedding-2 | countTokens | count_tokens | 60 | 6 | — | 0 s |

- Tổng 46 request (24 inference/embedding + 22 `countTokens`); token inference dùng xa dưới TPM (≈ 6.200 và 8.800).
- **HTTP 429: 0.** Lỗi duy nhất: 1 × HTTP 503 ở một lần sàng lọc (Điều 3), không retry theo thiết kế.
- OCR: 2 trang, mỗi trang 1 attempt (5,9 s và 6,0 s) ⇒ **đường retry OCR không được kích hoạt, chưa kiểm chứng live.**
- Bằng chứng gián tiếp cho giả định `countTokens`: 3.1-flash-lite nhận 18 request trong ~16 s (10 inference + 8 đếm), vượt 15 nếu Google tính chung, mà không có 429. Một mẫu, phù hợp với giả định chứ không chứng minh.
- Rò rỉ: log worker 4 dòng, không có nội dung hợp đồng; 115 dòng telemetry chỉ chứa định danh/số (không chuỗi có khoảng trắng, không khóa).

## 4. Chất lượng (Phase 3)
- OCR đủ 2/2 trang; tách 8 điều khoản; Ledger 8 mục: **6 complete, 2 incomplete**:
  - Điều 3: `provider_error` / `provider_unavailable` (HTTP 503 của Gemini, sàng lọc 1 attempt).
  - Điều 6: `provider_error` / `provider_invalid_response` — **cùng điều khoản, cùng mã như Cloud-4H.1** ⇒ có vẻ lặp lại theo điều khoản chứ không ngẫu nhiên; nguyên nhân chưa điều tra.
- Preamble `unclassified`, `input_quality=degraded` (như 4H.1; dòng không nhận diện được vẫn chưa biết).
- Legal RAG: 6 lượt truy xuất, 18/18 lần đọc DB thành công (chậm nhất 2,6 s), 0 `retrieval_error`.
- 7 đoạn tham khảo, **giống hệt từng trường với Cloud-4H.1** (trích đoạn, vị trí, URL) — bộ đó đã đối chiếu Công báo ở 4H.1. Điều 329 và 448 tiếp tục bị loại (`object_mismatch`, `transaction_mismatch`). `legal_references=[]` ở mọi finding, `applicability=not_verified`.
- Frontend thật (Chrome đã đăng nhập, Supabase Cloud): **9/9** — màn trạng thái, 5 finding, 7 đoạn phân bố `[0,0,2,2,3]`, Ledger 8 mục với 2 incomplete hiển thị, không tràn ngang 390/360/768, không lỗi runtime, chỉ `GET /me` và `GET /reviews/:id`.

## 5. So sánh với Cloud-4H.1 (mỗi bên một mẫu)
| Chỉ số | Cloud-4H.1 | Cloud-4H.3b |
|---|---:|---:|
| Worker | 167,6 s | **136,0 s** |
| Review (bắt đầu → xong) | 161 s | 129,5 s |
| Gemini request | 46 | 46 |
| Chờ limiter cộng dồn | 131,5 s | **0 s** |
| Sinh truy vấn (8 điều, 2 luồng) | 61,0 s | **6,1 s** |
| Thời gian provider sàng lọc | ≈ 10 s | 82,5 s (một lời gọi 31 s kết thúc bằng 503) |
| Lỗi Gemini | 0 | 1 × 503 |
| HTTP 429 | 0 | 0 |
| Đoạn tham khảo | 7 | 7 (giống hệt) |
| Ledger complete | 6/8 | 6/8 |
| Preamble / trạng thái | unclassified / needs_attention | như cũ |

**Phần do code:** ≈ 100 s chờ limiter trên đường tới hạn biến mất (đo trực tiếp: `limiter_wait_ms = 0` ở cả 46 dòng; sinh truy vấn 61 s → 6 s).
**Phần do Gemini:** lần này model suy luận chậm hơn nhiều (≈ +70 s provider ở sàng lọc), nên tổng chỉ giảm 32 s. Với Gemini nhanh như lần 4H.1, ước tính ≈ 60–70 s; chưa quan sát được.

## 6. Giới hạn còn lại
1. 2/8 điều khoản incomplete; Điều 6 lặp lại `provider_invalid_response` hai lần liên tiếp.
2. Sàng lọc và embedding 1 attempt: lỗi 5xx ở sàng lọc ⇒ điều khoản incomplete; ở embedding ⇒ có thể hỏng cả review.
3. Retry OCR chưa kích hoạt live.
4. Preamble không được xác nhận; báo cáo luôn `degraded` / `needs_attention` với hợp đồng mẫu.
5. Không theo dõi RPD (≈ 50 review/ngày theo quota 500), không trần cứng chi phí.
6. Limiter theo process: chỉ an toàn với một worker.
7. Link `thuvienphapluat.vn` chưa bấm thử bằng trình duyệt thường.
8. Trên Cloud còn dữ liệu thử: 7 contract, 6 review (1 `failed`).

## 7. Checklist release (chưa thực hiện bước nào)
**Git**
- [ ] Nhánh hiện tại `integration/frontend`; theo AGENTS.md cần nhánh riêng từ `dev`, PR vào `dev` theo template, không tự merge.
- [ ] Stage riêng từng nhóm; loại `.claude/`, `.mcp.json`, `.gitignore` (thay đổi không thuộc nhiệm vụ) — xác nhận với chủ dự án.
- [ ] Rà staged diff tìm secret/`.env`; chạy `pytest`, `ruff`, `pip check`, `git diff --check`; frontend `tsc`, `eslint`, `vitest`, `build`.
- [ ] Ghi 3 lỗi baseline `test_legal_reasoning_risk_heldout` vào mô tả PR.

**Cấu hình deploy**
- [ ] `GEMINI_RUNTIME_MODEL_LIMITS_JSON={"gemini-embedding-2":{"rpm":100,"tpm":30000}}`, `GEMINI_RUNTIME_COUNT_TOKENS_RPM=60`, RPM/TPM mặc định 15/50.000.
- [ ] `GEMINI_OCR_MAX_ATTEMPTS=2`; quyết định số attempt cho embedding và job.
- [ ] Đúng một worker; telemetry tắt hoặc trỏ tới thư mục riêng tư.
- [ ] Chốt số review/ngày tối đa theo RPD.

**Smoke sau deploy**
- [ ] `/health`; đăng nhập; upload PDF đã che; một review tới `needs_attention`/`completed`; mở báo cáo, Ledger, đoạn tham khảo trên di động.
- [ ] Không có 429 trong log; job mở = 0.

## 8. Bước nên làm trước khi deploy
Điều tra `provider_invalid_response` ở Điều 6 (offline, từ telemetry và test giả lập phản hồi): đây là lỗi duy nhất lặp lại đúng chỗ qua hai lần chạy, và nó quyết định Ledger 6/8 hay 7/8.
