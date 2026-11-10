# Cloud-4E — Phân tích độ trễ AI Review và đề xuất tối ưu

Đối tượng: review `84aaa89e-f154-4fef-a023-191387419668` (Cloud-4D, PDF ảnh đã che thông tin, 2 trang, 8 điều).
Nguồn bằng chứng: bảng `review_component_calls`/`review_runs` (đọc, chỉ metadata), `contract_reviews.result_json`
(chỉ trường coverage/ledger), log worker, mã nguồn backend, một kiểm tra offline (không gọi Gemini, không chạy worker).
Không có review mới, không có thay đổi backend nào được áp dụng.

Ký hiệu: **ĐO** = có telemetry; **CODE** = suy ra trực tiếp từ mã; **UNKNOWN** = không có dữ liệu.

## 1. Phân rã độ trễ (có bằng chứng)

| Đoạn (UTC 2026-11-08) | Thời lượng | Nguồn |
|---|---|---|
| Worker khởi động → review bắt đầu (15:04:18.9 → 27.0) | 8,1 s | ĐO (log + provenance) |
| Review bắt đầu → `pdf_extraction` (tải file, workspace, kiểm tra ACL, spawn child) | 17,3 s | ĐO; phần ACL là CODE (~1,2 s/lần gọi PowerShell) |
| PyMuPDF + render + OCR 2 trang (7,68 s + 3,85 s) | 13,6 s | ĐO |
| Tách điều khoản, dựng service trong child | 5,3 s | ĐO (khoảng trống) |
| **`llm_generation` (một span gộp toàn bộ suy luận)** | **193,56 s** | ĐO |
| ├ Pass 1 (sinh truy vấn + retrieval, tuần tự theo điều) đến lần đọc DB cuối 15:07:09.7 | ≥ 126,5 s | ĐO |
| │  ├ 18 lần đọc DB qua broker (tổng thời lượng) | ≈ 33 s (lần đầu 7,56 s) | ĐO |
| │  └ Phần còn lại: sinh truy vấn, embedding, chờ rate-limit | ≈ 93 s | ĐO tổng, **cơ cấu UNKNOWN** |
| └ Pass 2 (sàng lọc rủi ro từng điều, tuần tự) + phần pass 1 còn lại | ≤ 67,2 s | ĐO |
| Validation + hoàn tất review | 1,4 s | ĐO |
| Dọn dẹp worker sau khi review xong | 11,7 s | ĐO |
| **Tổng worker** | **251,2 s** | ĐO |

Trả lời 10 câu hỏi:

1. **Số request Gemini chính xác: UNKNOWN.** Runtime có phát sự kiện `gemini_request` (mức INFO) nhưng log của child
   không được thu lại; provenance chỉ có 1 span gộp. Ước lượng tối thiểu theo CODE: OCR 2; embedding 12
   (6 truy vấn × `count_tokens` + `embed`); sinh truy vấn ~16 (8 điều × count + generate, có thể tới 32 nếu retry);
   sàng lọc ≥ 16 (2–3 request/cửa sổ). Tổng ước lượng ≥ 46.
2. **Tuần tự hay song song: tuần tự** (CODE): pass 1 lặp từng điều, pass 2 lặp từng điều/cửa sổ; 3 nhánh đọc DB
   (dense, lexical, load_evidence) cũng nối tiếp.
3. **Cơ cấu 193 s:** đọc DB ≈ 33 s (ĐO). Thời gian sinh nội dung, retry, chờ rate-limit, validation: **UNKNOWN**
   (thời gian chờ của limiter hiện không được đo ở đâu cả).
4. **Kích thước prompt/context: UNKNOWN** cho từng request. Giới hạn theo CODE: query ≤ 2048 token vào/384 ra;
   sàng lọc ≤ 2048 token vào, model đọc tối đa 2 đoạn luật ≤ 2000 ký tự.
5. **Embedding lặp lại: UNKNOWN** (không có hash truy vấn trong telemetry). Cache SQLite embedding không bật.
6. **Vì sao 18 "retrieval":** mỗi op provenance là **một lần đọc DB qua broker**, không phải một embedding (CODE:
   `legal_rag_boundary._serve`). Nhóm 3 op/lần = `search` + `lexical_search` + `load_evidence` → **6 lượt truy xuất**
   cho 8 điều (tối đa cho phép 24 + rewrite). Embedding không có op provenance riêng.
7. **Cắt ngắn reference context:** `MVP_REFERENCE_CONTEXT_TRUNCATED` chỉ bật khi một điều có > 24 đoạn đã kiểm tra
   nguồn (giới hạn hiển thị DTO); không ảnh hưởng input của model (model luôn đọc ≤ 2 đoạn). Với 6 lượt × ≤ 5 đoạn,
   không điều nào trong run này có thể vượt 24 theo cơ chế đó. Cờ theo từng điều không được lưu → không xác nhận được
   cờ có xuất hiện hay không (UNKNOWN).
8. **Điều 5 `items_rejected`:** ≥ 1 rủi ro do AI chọn bị `validate_risk_selection` loại (không đối chiếu được với
   văn bản trong cửa sổ hoặc không hợp lệ theo catalog). Phần còn lại vẫn có finding, trích dẫn `verified`.
   Lý do loại cụ thể: **UNKNOWN** (`leaf.rejections` không được lưu). Đây là guardrail hoạt động đúng, không phải lỗi.
9. **Điều 6 `provider_error`:** ít nhất 1 cửa sổ trả về `status="error"`. Theo CODE nhãn này gom cả lỗi API, timeout,
   phản hồi JSON không hợp lệ và `reasoning_validation_failed`. Mã lỗi thật: **UNKNOWN** (không được lưu). Trích dẫn
   của điều này ở trạng thái `uncertain`.
10. **`input_quality=degraded`:** hai nguyên nhân độc lập, đều ĐO + CODE (`coverage_ledger.quality_floor`):
    (a) phần mở đầu được phân loại `substantive` (không thuộc `none/title_only/party_details`);
    (b) 2 điều `incomplete` (Điều 5, 6). Không có span OCR không chắc chắn (`uncertain_spans=0`).
    Chỉ sửa (b) thì báo cáo **vẫn degraded** do (a).

## 2. Nguyên nhân gốc của 252 s

- **Kiến trúc tuần tự hai pass** với ~46+ request Gemini nối tiếp và 18 lần đọc DB nối tiếp.
- **Bộ giới hạn RPM 15/model dạng sliding window, dùng chung trong process** (`get_gemini_runtime` là singleton) và
  **tính cả request `count_tokens`**. Nếu model sinh truy vấn trùng model sàng lọc (`gemini-3.5-flash-lite`;
  model của query generator lấy từ `.env`, chưa xác nhận → UNKNOWN), có ≥ 32 request trên một model ⇒ cận dưới
  ≈ 120 s chỉ do limiter (request thứ 16 chờ đến t0+60 s, thứ 31 đến t0+120 s). Phần không phải DB đo được ≈ 160 s,
  nên đây là **giả thuyết mạnh nhất nhưng chưa đo được**.
- **Chi phí khởi động/dọn dẹp ~37 s** (8,1 + 17,3 + 11,7), phần lớn do kiểm tra ACL bằng PowerShell trên Windows
  (đã chẩn đoán ở Cloud-4) — chỉ ở môi trường dev Windows.
- Đọc DB ≈ 33 s: dense search dùng `approximate=False` (quét chính xác), qua broker IPC rồi RPC lên Cloud.

**Phát hiện phụ quan trọng (đã kiểm chứng offline):** child process AI chỉ nhận env tối thiểu
(`ai_child_entrypoint.child_environment`), nên `SAFENEST_SCREENING_MAX_REQUESTS=12` mà owner duyệt **không đến được
child** — child dùng mặc định **60**. Kiểm tra offline: parent đọc 12, `ScreeningLimits.from_environ(child_env)` = 60.
Khớp với ledger: 8/8 điều được sàng lọc, không có `budget_exhausted` (với giới hạn 12 thì tối đa ~6 điều).
`GEMINI_RUNTIME_*` cũng không đến child, nhưng giá trị mặc định trùng giá trị launcher (15/50000/2) nên không đổi
hành vi trong run này. Đây là sai lệch giữa cấu hình được duyệt và cấu hình thực thi — cần sửa trước mọi tối ưu.

## 3. Nguyên nhân lỗi Điều 5/6

Xem câu 8–9. Tóm tắt: Điều 5 là guardrail loại bỏ gợi ý AI không đối chiếu được (an toàn, đúng thiết kế);
Điều 6 là lỗi ở một cửa sổ sàng lọc, mã lỗi không được lưu. Không có retry cho sàng lọc (`max_attempts=1`, có chủ ý).
Không thể phân biệt lỗi do rate-limit/timeout/JSON hỏng khi chưa có telemetry.

## 4. Đánh giá phương án (Phase 2)

| Phương án | Cơ chế hiện tại → thay đổi | Lợi ích độ trễ | Rủi ro chất lượng/coverage | Chi phí | Độ khó |
|---|---|---|---|---|---|
| Song song có giới hạn (2–3) theo điều | Tuần tự → pool giới hạn, giữ thứ tự kết quả | Lớn nếu limiter không chặn; **≈ 0 nếu limiter là nút thắt** | Thấp (logic mỗi điều giữ nguyên); ngân sách sàng lọc cần khóa an toàn luồng | Không đổi | Trung bình |
| Lập lịch theo rate-limit: tách bucket `count_tokens` khỏi bucket generate | 1 bucket/model → 2 bucket | Có thể giảm một nửa áp lực limiter (≈ −40…−60 s nếu giả thuyết đúng) | Không đổi (vẫn đếm token trước khi gửi) | Không đổi | Thấp; **cần xác minh quota countTokens thật của Google** |
| Đặt RPM theo quota thật của tài khoản | 15 mặc định → giá trị tier thật | Lớn nếu limiter là nút thắt | Không | Không đổi/tăng tốc độ tiêu | Thấp (cấu hình), cần owner xác nhận tier |
| Batch sinh truy vấn (nhiều điều/1 request) | 1 request/điều → 1 request/vài điều | −10…−15 request | **Trung bình–cao**: đổi prompt, bám nguồn từng điều khó hơn | Giảm | Cao, cần eval lại |
| Gộp sàng lọc nhiều điều | 1 điều/cửa sổ → nhiều điều | Lớn | **Cao**: validation theo cửa sổ, giới hạn 2048 token | Giảm | Cao — không khuyến nghị |
| Dedup truy vấn / tái dùng embedding | Không cache → cache theo hash trong 1 review | Nhỏ, chưa biết có trùng | Không | Giảm | Thấp — chỉ làm sau khi đo trùng lặp |
| Song song 3 nhánh đọc DB + giữ kết nối | Nối tiếp → `search` ∥ `lexical` ∥ `exact` | −10…−15 s | Không (fusion giữ nguyên) | Không | Trung bình (broker 1 kênh IPC) |
| Ít LLM call hơn (bỏ count_tokens) | — | — | Vi phạm guardrail | — | **Loại bỏ** |
| Tối ưu ACL Windows (cache kết quả theo root) | PowerShell mỗi lần kiểm tra → 1 lần/root/process | −20…−30 s (chỉ Windows dev) | Không đổi kết quả kiểm tra nếu cache có điều kiện vô hiệu | Không | Thấp |
| Chọn model theo độ phức tạp | 1 model → nhỏ cho điều ngắn | Chưa ước lượng được | Trung bình, cần eval | Giảm | Trung bình; **cần duyệt đổi model** |

Không phương án nào giảm số điều khoản được phân tích.

## 5. Top 3 (Phase 3) và ước lượng cải thiện

Điều kiện tiên quyết (không phải tối ưu, nhưng bắt buộc trước khi benchmark):
- **P0-a** chuyển cấu hình giới hạn (screening, runtime RPM/TPM/concurrency) từ parent vào child một cách tường minh.
- **P0-b** telemetry theo request trong child: model, operation, latency, **thời gian chờ limiter**, token, mã lỗi,
  gom về metadata của span `llm_generation` (không chứa nội dung hợp đồng); lưu mã lỗi/lý do loại theo điều.

Top 3:
1. **Lập lịch theo rate-limit** (bucket riêng cho `count_tokens` + RPM đúng quota). Ước lượng: −40…−90 s
   nếu limiter là nút thắt; ≈ 0 nếu không. Độ bất định cao cho đến khi có P0-b.
2. **Song song có giới hạn theo điều** (concurrency 2–3, cả pass 1 và pass 2, kết quả sắp lại theo thứ tự gốc).
   Ước lượng: −40…−70 s nếu latency từng request (không phải limiter) chiếm phần lớn.
3. **Cache ACL Windows + song song nhánh đọc DB.** Ước lượng: −30…−45 s, độ bất định thấp (ACL đã đo ở Cloud-4).

Ước lượng tổng: 252 s → khoảng **110–180 s** chắc chắn hơn; đạt **60–120 s** chỉ khả thi nếu P0-b cho thấy
limiter/latency tuần tự là nút thắt và quota thật cho phép RPM cao hơn. Đây là ước lượng từ **một mẫu**, không
phải kết luận p50/p95.

## 6. Rủi ro chất lượng

- Song song: race trên `ScreeningBudget`/`RetrievalHealth` (bộ đếm lỗi liên tiếp), thứ tự ưu tiên sàng lọc khi ngân
  sách cạn phải giữ nguyên ngữ nghĩa `screening_queue`.
- Tăng RPM: tăng tốc độ tiêu chi phí; **vẫn chưa có hard cap tổng request/chi phí**.
- Sửa P0-a làm giới hạn 12 có hiệu lực thật ⇒ với giới hạn 12, 2 điều sẽ `budget_exhausted` (coverage giảm). Owner cần
  chọn giới hạn sàng lọc phù hợp (≥ 24 cho hợp đồng 8 điều) thay vì ngầm dùng 60.
- Không nới `independent_citation_eligible=false`, không bỏ validation, không cắt điều khoản.

## 7. Kế hoạch benchmark/regression

- Bộ mẫu: PDF ảnh đã che (Cloud-4D) + PDF text tổng hợp + 1–2 hợp đồng tổng hợp dài hơn (≥ 15 điều). Không dùng ảnh gốc.
- Mỗi cấu hình (before/after) chạy **≥ 5 lần/mẫu** mới báo p50; p95 chỉ khi ≥ 20 lần. Ít hơn thì báo từng giá trị.
- Chỉ số: tổng thời gian và từng đoạn (bảng mục 1); số request theo model/operation; token vào/ra; tổng thời gian chờ
  limiter; OCR coverage; số điều complete/incomplete và lý do; ledger đủ 8/8; số item bị loại; số provider_error theo
  mã; schema 1.1 hợp lệ; findings và trích dẫn so khớp với baseline (khác biệt phải được giải thích).
- Regression offline (không gọi Gemini): test với provider giả có độ trễ và limiter giả lập clock để chứng minh
  thứ tự kết quả, ngân sách, coverage giống hệt bản tuần tự; test child nhận đúng giới hạn.
- Mỗi lần chạy live phải được owner duyệt riêng (số lần, model, giới hạn).

## 8. Thay đổi cần phê duyệt (chưa áp dụng)

| # | Thay đổi | File dự kiến | Ảnh hưởng hành vi |
|---|---|---|---|
| A | Truyền `ScreeningLimits` và giới hạn runtime từ parent vào `LiveServiceFactory` (pickled), child không đọc env | `real_legal_rag_adapter.py`, `mvp_contract_review.py`, `runtime.py` | Có: giới hạn được duyệt sẽ có hiệu lực thật |
| B | Telemetry request + thời gian chờ limiter, gom vào metadata `llm_generation`; lưu mã lỗi/lý do loại theo điều | `runtime.py`, `real_legal_rag_adapter.py`, provenance | Thêm dữ liệu; cần kiểm tra schema metadata provenance (có thể cần migration) |
| C | Bucket limiter riêng cho `*_count_tokens` | `runtime.py` | Có; cần xác minh quota countTokens của Google |
| D | Song song có giới hạn theo điều | `mvp_contract_review.py`, `screening_budget.py` | Có |
| E | Cache kết quả kiểm tra ACL theo root trong process | `workspace_security.py` | Có (Windows) |
| F | Song song nhánh đọc DB | `legal_retrieval.py`, broker | Có |
| — | RPM theo quota thật, giới hạn sàng lọc mới | cấu hình launcher | Owner quyết định |

Đề xuất thứ tự: A → B (offline, có test) → một lần chạy live đo baseline có telemetry → C/D/E/F theo dữ liệu.
